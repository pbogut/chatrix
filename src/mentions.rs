use std::ops::Range;

use matrix_sdk::ruma::{
    events::{
        room::message::{FormattedBody, MessageType, RoomMessageEventContentWithoutRelation},
        Mentions,
    },
    matrix_uri::MatrixId,
    MatrixToUri, OwnedUserId, UserId,
};
use pulldown_cmark::{Event, LinkType, Options, Parser, Tag};
use serde_json::{json, Value};

pub fn markup(user: &UserId) -> String {
    let label = user
        .as_str()
        .replace('\\', "\\\\")
        .replace('[', "\\[")
        .replace(']', "\\]");
    format!("[{label}](<{}>)", user.matrix_to_uri())
}

// Match only our explicit user link. A profile URL, code sample or link with
// someone else's name is not a request to notify that person.
fn links(text: &str) -> Vec<(Range<usize>, OwnedUserId)> {
    if !text.contains("](<https://matrix.to/#/") {
        return Vec::new();
    }
    Parser::new_ext(text, Options::ENABLE_TABLES | Options::ENABLE_STRIKETHROUGH)
        .into_offset_iter()
        .filter_map(|(event, range)| {
            let Event::Start(Tag::Link {
                link_type: LinkType::Inline,
                dest_url,
                ..
            }) = event
            else {
                return None;
            };
            let uri = MatrixToUri::parse(&dest_url).ok()?;
            let MatrixId::User(user) = uri.id() else {
                return None;
            };
            (text[range.clone()] == markup(user)).then(|| (range, user.clone()))
        })
        .collect()
}

pub fn spans(text: &str) -> Vec<Value> {
    let mut utf16 = 0;
    let mut previous = 0;
    links(text)
        .into_iter()
        .map(|(range, user)| {
            utf16 += text[previous..range.start].encode_utf16().count();
            let start = utf16;
            utf16 += text[range.clone()].encode_utf16().count();
            previous = range.end;
            json!({"start":start,"end":utf16,"user":user})
        })
        .collect()
}

pub fn command_user(argument: &str) -> anyhow::Result<OwnedUserId> {
    let text = argument.trim();
    if let Some((range, user)) = links(text).pop()
        && range == (0..text.len())
    {
        return Ok(user);
    }
    Ok(UserId::parse(text)?)
}

pub fn apply(content: &mut RoomMessageEventContentWithoutRelation) {
    let (body, formatted) = match &mut content.msgtype {
        MessageType::Text(m) => (&mut m.body, &mut m.formatted),
        MessageType::Emote(m) => (&mut m.body, &mut m.formatted),
        _ => return,
    };
    content.mentions = format_mentions(body, formatted);
}

pub fn format_mentions(
    body: &mut String,
    formatted: &mut Option<FormattedBody>,
) -> Option<Mentions> {
    let links = links(body);
    if links.is_empty() {
        return None;
    }
    let mut plain = String::new();
    let mut html = String::new();
    let mut end = 0;
    let mut mentions = Mentions::new();
    let escaped = |s: &str| {
        s.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
            .replace('"', "&quot;")
    };
    for (range, user) in links {
        plain.push_str(&body[end..range.start]);
        plain.push_str(user.as_str());
        if formatted.is_none() {
            html.push_str(&escaped(&body[end..range.start]).replace('\n', "<br>"));
            html.push_str(&format!(
                "<a href=\"{}\">{}</a>",
                escaped(&user.matrix_to_uri().to_string()),
                escaped(user.as_str())
            ));
        }
        end = range.end;
        mentions.user_ids.insert(user);
    }
    plain.push_str(&body[end..]);
    if formatted.is_none() {
        html.push_str(&escaped(&body[end..]).replace('\n', "<br>"));
        *formatted = Some(FormattedBody::html(html));
    }
    *body = plain;
    Some(mentions)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn mentions_keep_the_matrix_id_and_skip_code() {
        let user = UserId::parse("@bob:[::1]").unwrap();
        let link = markup(&user);
        let text = format!("🌿 {link} `{link}` https://matrix.to/#/@bob:elsewhere");
        assert_eq!(
            spans(&text),
            vec![json!({"start":3,"end":3+link.encode_utf16().count(),"user":user})]
        );
        for markdown in [false, true] {
            let mut msg = if markdown {
                RoomMessageEventContentWithoutRelation::text_markdown(&text)
            } else {
                RoomMessageEventContentWithoutRelation::text_plain(&text)
            };
            apply(&mut msg);
            assert_eq!(msg.msgtype.body(), text.replacen(&link, user.as_str(), 1));
            assert!(msg.mentions.unwrap().user_ids.contains(&user));
        }
    }
}

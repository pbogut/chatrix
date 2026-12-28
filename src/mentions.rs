use std::ops::Range;

use matrix_sdk::ruma::{
    events::{
        room::message::{FormattedBody, MessageType, RoomMessageEventContentWithoutRelation},
        Mentions,
    },
    matrix_uri::MatrixId,
    MatrixToUri, MatrixUri, OwnedUserId, RoomAliasId, UserId,
};
use pulldown_cmark::{Event, LinkType, Options, Parser, Tag, TagEnd};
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

/// Display links only. Bare IDs in a message must not generate `m.mentions`.
pub fn plain_links(text: &str) -> Vec<Value> {
    let mut links = Vec::new();
    let mut offset = 0;
    for token in text.split_inclusive(char::is_whitespace) {
        let word = token.trim_start_matches(['(', '<', '"', '\'', '“', '‘']);
        let value = word.trim_end().trim_end_matches(['.', ',', ';', '!', '?', ')', '>', '"', '\'', '”', '’', ':']);
        let start = offset + token[..token.len() - word.len()].encode_utf16().count();
        offset += token.encode_utf16().count();
        let url = if value.starts_with('@') {
            UserId::parse(value).ok().filter(|id| !id.localpart().is_empty())
                .map(|id| id.matrix_to_uri().to_string())
        } else if value.starts_with('#') {
            RoomAliasId::parse(value).ok().filter(|id| !id.alias().is_empty())
                .map(|id| id.matrix_to_uri().to_string())
        } else if (value.starts_with("https://matrix.to/#/") && MatrixToUri::parse(value).is_ok())
            || (value.starts_with("matrix:") && MatrixUri::parse(value).is_ok())
        {
            Some(value.to_owned())
        } else {
            None
        };
        if let Some(url) = url {
            links.push(json!({"start":start, "end":start + value.encode_utf16().count(), "url":url}));
        }
    }
    links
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

fn mention_ranges(text: &str) -> Vec<Range<usize>> {
    let mut ranges = Vec::new();
    let mut blocked = 0;
    for (event, range) in Parser::new_ext(text, Options::ENABLE_TABLES | Options::ENABLE_STRIKETHROUGH)
        .into_offset_iter()
    {
        match event {
            // Raw HTML can open a code block or quotation across parser events.
            // Don't infer room notifications in a mixed HTML draft.
            Event::Html(_) | Event::InlineHtml(_) => return Vec::new(),
            Event::Start(Tag::BlockQuote(_) | Tag::CodeBlock(_) | Tag::Link { .. } | Tag::Image { .. }) => blocked += 1,
            Event::End(TagEnd::BlockQuote(_) | TagEnd::CodeBlock | TagEnd::Link | TagEnd::Image) => blocked -= 1,
            Event::Text(_) if blocked == 0 => ranges.push(range),
            _ => {}
        }
    }
    ranges
}

/// Candidate positions in the editor's UTF-16 coordinates. Text alone never
/// authorizes a notification: intersect these with explicit inline tokens.
pub fn room_positions(text: &str) -> Vec<usize> {
    if !text.contains("@room") {
        return Vec::new();
    }
    let mut positions = Vec::new();
    let mut utf16 = 0;
    let mut previous = 0;
    for range in mention_ranges(text) {
        for (i, _) in text[range.clone()].match_indices("@room") {
            let start = range.start + i;
            let before = text[..start].chars().next_back();
            let after = text[start + "@room".len()..].trim_start_matches(['*', '_', '~']);
            // Exclude addresses, URLs and longer localparts, including
            // when the user types a server after an inserted token.
            let word = text[start..].split_whitespace().next().unwrap();
            if word.split_once(':').is_some_and(|(local, server)| !server.is_empty()
                && local["@room".len()..].chars().all(|c| c.is_ascii_alphanumeric() || "._=/-+".contains(c)))
                || before.is_some_and(|c| !c.is_whitespace() && !"([\"'*_~".contains(c))
                || after.starts_with(':') && after[1..].starts_with(|c: char| !c.is_whitespace())
                || after.starts_with(|c: char| !c.is_whitespace() && !")]\"',.!?:;*_~".contains(c))
            {
                continue;
            }
            utf16 += text[previous..start].encode_utf16().count();
            previous = start;
            positions.push(utf16);
        }
    }
    positions
}

/// Matrix transmits one flag for the entire message, without token offsets.
/// If several occurrences could have been selected, leave them plain until
/// the author explicitly chooses one again.
pub fn edit_mentions(body: &str, html: Option<&str>, mentions: &Mentions) -> (Option<String>, Vec<usize>) {
    let mut draft = None;
    if let Some(html) = html && !mentions.user_ids.is_empty() {
        // A reply may include the original author in user_ids without a
        // mention in the text. Require the actual link sent by the composer.
        let ranges = mention_ranges(body);
        let mut replacements = Vec::new();
        for user in &mentions.user_ids {
            let id = user.as_str();
            if !html.contains(&format!("href=\"{}\">{id}</a>", user.matrix_to_uri())) {
                continue;
            }
            let mut candidates = ranges.iter().flat_map(|range| {
                body[range.clone()].match_indices(id).map(|(i, _)| range.start + i)
            });
            if let Some(start) = candidates.next() && candidates.next().is_none() {
                replacements.push((start..start + id.len(), user));
            }
        }
        replacements.sort_by_key(|(range, _)| range.start);
        if !replacements.is_empty() {
            let mut text = body.to_owned();
            let mut end = text.len();
            for (range, user) in replacements.into_iter().rev() {
                if range.end <= end {
                    end = range.start;
                    text.replace_range(range, &markup(user));
                }
            }
            draft = Some(text);
        }
    }
    let positions = if mentions.room {
        room_positions(draft.as_deref().unwrap_or(body))
    } else {
        Vec::new()
    };
    (draft, if positions.len() == 1 { positions } else { Vec::new() })
}

pub fn intentional_room(draft: &str, body: &str, tokens: &[usize]) -> bool {
    // A command can strip its prefix before Markdown is parsed. Check the
    // resulting text, retaining offsets relative to the original input.
    if tokens.is_empty() || !body.contains("@room") {
        return false;
    }
    let argument = draft.trim_start().split_once(char::is_whitespace).map(|(_, arg)| arg.trim_start());
    let shared = if draft.ends_with(body) {
        body
    } else if let Some(arg) = argument.filter(|arg| body.ends_with(arg)) {
        arg
    } else {
        return false;
    };
    let draft_start = draft[..draft.len() - shared.len()].encode_utf16().count();
    let body_start = body[..body.len() - shared.len()].encode_utf16().count();
    room_positions(body).into_iter().any(|pos| pos >= body_start && tokens.contains(&(pos - body_start + draft_start)))
}

fn effect_links(draft: &str, body: &str) -> Vec<(Range<usize>, OwnedUserId)> {
    let Some(prefix) = draft.strip_suffix(body) else { return vec![] };
    let mut selected = links(body);
    if !selected.is_empty() {
        // Stripping the command and whitespace can turn indented code into
        // a link. Require the same canonical link at the original byte offset.
        let original = links(draft);
        selected.retain(|(range, _)| {
            original.binary_search_by_key(&(prefix.len() + range.start), |(r, _)| r.start).is_ok()
        });
    }
    selected
}

pub fn apply(content: &mut RoomMessageEventContentWithoutRelation, sender: &UserId, notify_room: bool, draft: &str) {
    content.mentions = Some(match &mut content.msgtype {
        MessageType::Text(m) => format_mentions(&mut m.body, &mut m.formatted, sender, notify_room),
        MessageType::Emote(m) => format_mentions(&mut m.body, &mut m.formatted, sender, notify_room),
        msg @ MessageType::_Custom(_) if crate::backend::is_effect(msg.msgtype()) => {
            let mut mentions = Mentions::new();
            mentions.room = notify_room;
            let selected = effect_links(draft, msg.body());
            if !selected.is_empty() {
                // Element effects are plain text. Ruma's custom body is read-only.
                let body = render_links(msg.body(), selected, sender, &mut mentions, None);
                *msg = MessageType::new(msg.msgtype(), body, msg.data().into_owned())
                    .expect("rebuilding an existing custom message type is infallible");
            }
            mentions
        }
        MessageType::_Custom(_) if notify_room => Mentions::with_room_mention(),
        MessageType::_Custom(_) => Mentions::new(),
        _ => return,
    });
}

pub fn format_mentions(
    body: &mut String,
    formatted: &mut Option<FormattedBody>,
    sender: &UserId,
    notify_room: bool,
) -> Mentions {
    // Even an empty object disables the legacy text-matching push rules.
    let mut mentions = Mentions::new();
    mentions.room = notify_room;
    let links = links(body);
    if links.is_empty() {
        return mentions;
    }
    let mut html = formatted.is_none().then(String::new);
    *body = render_links(body, links, sender, &mut mentions, html.as_mut());
    if let Some(html) = html {
        *formatted = Some(FormattedBody::html(html));
    }
    mentions
}

fn render_links(
    body: &str,
    links: Vec<(Range<usize>, OwnedUserId)>,
    sender: &UserId,
    mentions: &mut Mentions,
    mut html: Option<&mut String>,
) -> String {
    let mut plain = String::new();
    let mut end = 0;
    let escaped = |s: &str| {
        s.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
            .replace('"', "&quot;")
    };
    for (range, user) in links {
        plain.push_str(&body[end..range.start]);
        plain.push_str(user.as_str());
        if let Some(html) = html.as_deref_mut() {
            html.push_str(&escaped(&body[end..range.start]).replace('\n', "<br>"));
            html.push_str(&format!(
                "<a href=\"{}\">{}</a>",
                escaped(&user.matrix_to_uri().to_string()),
                escaped(user.as_str())
            ));
        }
        end = range.end;
        if user != sender {
            mentions.user_ids.insert(user);
        }
    }
    plain.push_str(&body[end..]);
    if let Some(html) = html {
        html.push_str(&escaped(&body[end..]).replace('\n', "<br>"));
    }
    plain
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn plain_links_keep_utf16_offsets_and_skip_embedded_ids() {
        let text = "🍃 (@bob:example.org),\n#room:example.org! a@bob:example.org https://example.org/@alice:elsewhere @room @bad:host:bad";
        assert_eq!(
            plain_links(text),
            vec![
                json!({"start":4,"end":20,"url":"https://matrix.to/#/@bob:example.org"}),
                json!({"start":23,"end":40,"url":"https://matrix.to/#/%23room:example.org"}),
            ]
        );
    }

    #[test]
    fn plain_permalinks_preserve_routing_and_ipv6() {
        let matrix = "matrix:u/bob:example.org";
        let via = "https://matrix.to/#/%21room:example.org?via=example.org&via=other.test";
        let text = format!("@bob:[::1]: {matrix} <{via}> matrix:unknown");
        let found = plain_links(&text);
        assert_eq!(found.len(), 3);
        assert_eq!(found[0]["end"], 10);
        assert_eq!(found[1]["url"], matrix);
        assert_eq!(found[2]["url"], via);
    }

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
            apply(&mut msg, matrix_sdk::ruma::user_id!("@me:test"), false, &text);
            assert_eq!(msg.msgtype.body(), text.replacen(&link, user.as_str(), 1));
            assert!(msg.mentions.unwrap().user_ids.contains(&user));
        }
    }

    #[test]
    fn room_tokens_require_a_standalone_unquoted_match_at_the_selected_offset() {
        for sample in [
            "`@room`", "```\n@room\n```", "    @room", "> @room", "> nested\n@room",
            "@room:host", "@roommate:test", "@room_bot:test", "**@room_bot:test**", "@room.bot:test", "mail@room", "https://example.org/@room",
            "[@room](https://example.org)", "**@room**:example.org", "<code> @room </code>", "@Room", "@here",
        ] {
            assert!(room_positions(sample).is_empty(), "{sample}");
        }
        let text = "🍃 @room `@room` **@room**!";
        assert_eq!(room_positions(text), [3, 19]);
        assert!(!intentional_room(text, text, &[]));
        assert!(!intentional_room(text, text, &[10]));
        assert!(intentional_room(text, text, &[19]));
        assert!(!intentional_room("/me > @room", "> @room", &[6]));
        assert!(intentional_room("/me @room", "@room", &[4]));
        assert!(intentional_room("/shrug @room", "¯\\_(ツ)_/¯ @room", &[7]));
    }

    #[test]
    fn other_custom_messages_do_not_interpret_member_links() {
        let body = markup(matrix_sdk::ruma::user_id!("@bob:test"));
        let custom = MessageType::new("example.custom", body.clone(), Default::default()).unwrap();
        let mut content = RoomMessageEventContentWithoutRelation::new(custom);
        apply(&mut content, matrix_sdk::ruma::user_id!("@alice:test"), false, &body);
        assert_eq!(content.msgtype.body(), body);
        assert_eq!(json!(content)["m.mentions"], json!({}));
    }

    #[test]
    fn explicit_room_and_member_mentions_coexist_and_exclude_self() {
        let sender = matrix_sdk::ruma::user_id!("@me:test");
        let user = matrix_sdk::ruma::user_id!("@room:test");
        let mut plain = RoomMessageEventContentWithoutRelation::text_plain("@room");
        apply(&mut plain, sender, false, "@room");
        assert_eq!(json!(plain)["m.mentions"], json!({}));
        let draft = format!("@room {} {}", markup(user), markup(sender));
        let mut both = RoomMessageEventContentWithoutRelation::text_plain(&draft);
        apply(&mut both, sender, true, &draft);
        assert_eq!(json!(both)["m.mentions"], json!({"user_ids":[user], "room":true}));
        assert_eq!(both.msgtype.body(), "@room @room:test @me:test");
        let mentions = both.mentions.as_ref().unwrap();
        let html = format!("<strong><a href=\"{}\">{user}</a></strong>", user.matrix_to_uri());
        let (text, positions) = edit_mentions("🍃 **@room:test**: @room `@room:test`", Some(&html), mentions);
        let prefix = format!("🍃 **{}**: ", markup(user));
        assert_eq!(text, Some(format!("{prefix}@room `@room:test`")));
        assert_eq!(positions, [prefix.encode_utf16().count()]);
        assert_eq!(edit_mentions("`@room:test`", Some("<code>@room:test</code>"), mentions), (None, vec![]));
        assert_eq!(edit_mentions("@room and @room", None, mentions), (None, vec![]));
        assert_eq!(edit_mentions("`@room` @room", None, mentions), (None, vec![8]));
        assert_eq!(edit_mentions("@room", None, &Mentions::new()), (None, vec![]));
    }
}

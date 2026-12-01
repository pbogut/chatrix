use super::{Backend, State};
use linkify::{LinkFinder, LinkKind};
use matrix_sdk::{
    Client,
    ruma::html::{Html, NodeRef},
};
use serde_json::{Value, json};

pub(super) const ACCOUNT_EVENT: &str = "org.matrix.preview_urls";

pub(super) async fn account_setting(client: &Client) -> anyhow::Result<Option<bool>> {
    let data = client
        .account()
        .account_data_raw(ACCOUNT_EVENT.into())
        .await?;
    Ok(data
        .and_then(|r| r.get_field::<Value>("disable").ok().flatten())
        .and_then(|v| v.as_bool())
        .map(|disabled| !disabled))
}

pub(super) async fn server_support(client: &Client) -> anyhow::Result<bool> {
    use matrix_sdk::ruma::api::client::discovery::get_capabilities::v3::Request;
    let capabilities = client.send(Request::new()).await?.capabilities;
    Ok(capabilities
        .get("io.element.msc4452.preview_url")
        .is_none_or(|c| c["enabled"] != false))
}

pub(super) fn links(plain: &str, formatted: Option<&str>) -> Vec<String> {
    let mut links = Vec::new();
    fn add(text: &str, links: &mut Vec<String>) {
        if let Ok(url) = reqwest::Url::parse(text)
            && matches!(url.scheme(), "http" | "https")
            && url.has_host()
            && !matches!(url.host_str(), Some("matrix.to" | "app.element.io"))
            && url.password().is_none()
            && url.username().is_empty()
            && !links.iter().any(|link| link == url.as_str())
        {
            links.push(url.into());
        }
    }
    fn text_links(text: &str, links: &mut Vec<String>) {
        for link in LinkFinder::new()
            .links(text)
            .filter(|l| *l.kind() == LinkKind::Url)
        {
            add(link.as_str(), links);
        }
    }
    fn visit(node: NodeRef, links: &mut Vec<String>) {
        if let Some(el) = node.as_element() {
            let attrs = el.attrs.borrow();
            if matches!(
                el.name.local.as_ref(),
                "pre" | "code" | "blockquote" | "mx-reply"
            ) || attrs
                .iter()
                .any(|a| a.name.local.as_ref() == "data-mx-spoiler")
            {
                return;
            }
            if el.name.local.as_ref() == "a" {
                if let Some(href) = attrs.iter().find(|a| a.name.local.as_ref() == "href") {
                    add(href.value.as_ref(), links);
                }
                return;
            }
        } else if let Some(text) = node.as_text() {
            text_links(&text.borrow(), links);
            return;
        }
        for child in node.children() {
            visit(child, links);
        }
    }
    if let Some(source) = formatted {
        if source.contains("://") {
            for node in Html::parse(source).children() {
                visit(node, &mut links);
            }
        }
    } else {
        if plain.contains("://") {
            for line in plain.lines().filter(|l| !l.trim_start().starts_with('>')) {
                text_links(line, &mut links);
            }
        }
    }
    links
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preview_only_visible_message_links() {
        let html = r#"<mx-reply>https://reply.test</mx-reply><a href="https://garden.test/iris">Iris</a>
            <code>https://code.test</code><span data-mx-spoiler=""><a href="https://spoiler.test">Secret</a></span>
            https://garden.test/iris <a href="https://matrix.to/#/!x:y">Room</a>"#;
        assert_eq!(
            links("https://fallback.test", Some(html)),
            ["https://garden.test/iris"]
        );
        assert_eq!(
            links("> https://quoted.test\nhttps://herbs.test/mint", None),
            ["https://herbs.test/mint"]
        );
    }
}

impl State {
    pub fn url_preview_settings(&self) -> Value {
        json!({
            "available":self.setting_defaults.url_previews_feature != Some(false),
            "supported":self.url_preview_server,
            "enabled":self.url_previews_enabled(),
            "overridden":self.appearance.url_previews.is_some(),
            "encrypted":self.appearance.encrypted_url_previews.unwrap_or(false),
            "encryptedOverride":self.appearance.encrypted_url_previews.is_some()
        })
    }

    fn url_previews_enabled(&self) -> bool {
        self.appearance
            .url_previews
            .or(self.account_url_previews)
            .or(self.setting_defaults.url_previews)
            .unwrap_or(true)
    }
}

impl Backend {
    pub fn link_previews(
        &self,
        room: &str,
        event: &str,
        thread: Option<&str>,
        expanded: bool,
    ) -> Value {
        let s = self.state.read().unwrap();
        if s.selection.room != room
            || s.setting_defaults.url_previews_feature == Some(false)
            || s.url_preview_server != Some(true)
            || !s.url_previews_enabled()
        {
            return Value::Null;
        }
        let Some(info) = s.rooms.iter().find(|r| r.id == room) else {
            return Value::Null;
        };
        let rows = match thread {
            None => &s.rows,
            Some(root) => match &s.conversation {
                Some(c) if c.root == root => &c.rows,
                _ => return Value::Null,
            },
        };
        let Some(row) = rows
            .iter()
            .rev()
            .find(|r| r.event_id.as_deref() == Some(event))
        else {
            return Value::Null;
        };
        if (row.was_encrypted || info.access.encrypted != Some(false))
            && s.appearance.encrypted_url_previews != Some(true)
            || s.hidden_by_policy(room, &row.sender, Some(event))
        {
            return Value::Null;
        }
        let cards: Vec<_> = row
            .preview_urls
            .iter()
            .take(if expanded { usize::MAX } else { 2 })
            .filter_map(|url| {
                self.media
                    .link_preview(url, row.timestamp?, s.connection == "online")
            })
            .collect();
        json!({"total":row.preview_urls.len(),"cards":cards})
    }
}

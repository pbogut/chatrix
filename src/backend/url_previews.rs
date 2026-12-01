use super::{Backend, Row, State};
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
    Ok(capabilities.preview_url.enabled
        && capabilities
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
    pub fn url_preview_settings(&self, room: Option<&str>) -> Value {
        json!({
            "available":self.setting_defaults.url_previews_feature != Some(false),
            "supported":self.url_preview_server,
            "enabled":self.url_previews_enabled(),
            "roomOverride":room.and_then(|id| self.appearance.room_url_previews.get(id)),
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
    pub(super) fn preview_row(
        &self,
        room: &str,
        event: &str,
        thread: Option<&str>,
    ) -> Option<&Row> {
        if self.selection.room != room
            || self.setting_defaults.url_previews_feature == Some(false)
            || self.url_preview_server != Some(true)
            || !self
                .appearance
                .room_url_previews
                .get(room)
                .copied()
                .unwrap_or_else(|| self.url_previews_enabled())
        {
            return None;
        }
        let info = self.rooms.iter().find(|r| r.id == room)?;
        let rows = match thread {
            None => &self.rows,
            Some(root) => match &self.conversation {
                Some(c) if c.root == root => &c.rows,
                _ => return None,
            },
        };
        let row = rows
            .iter()
            .rev()
            .find(|r| r.event_id.as_deref() == Some(event))?;
        let encrypted = row.was_encrypted || info.access.encrypted != Some(false);
        if row.preview_urls.is_empty()
            || (encrypted
                && (!self.url_previews_enabled()
                    || self.appearance.encrypted_url_previews != Some(true)))
            || self.hidden_by_policy(room, &row.sender, Some(event))
        {
            return None;
        }
        Some(row)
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
        let Some(row) = s.preview_row(room, event, thread) else {
            return Value::Null;
        };
        if s.appearance.hidden_link_previews.contains(event) {
            return json!({"hidden":true, "total":row.preview_urls.len(),"cards":[]});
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
        json!({"hidden":false,"total":row.preview_urls.len(),"cards":cards})
    }
}

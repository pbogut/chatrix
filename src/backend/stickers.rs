use crate::{media::AttachmentTarget, widget_viewer::loadable_url};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, Room,
    widget::{ClientProperties, WidgetSettings},
};
use reqwest::Url;
use serde_json::Value;

#[derive(Clone, PartialEq)]
pub struct Picker {
    pub id: String,
    pub name: String,
    url: String,
    data: Value,
}

impl Picker {
    pub(super) async fn first(client: &Client, refresh: bool) -> Result<Option<Self>> {
        let account = client.account();
        let data = if refresh {
            account.fetch_account_data("m.widgets".into()).await?
        } else {
            account.account_data_raw("m.widgets".into()).await?
        };
        let widgets = data
            .map(|r| r.deserialize_as_unchecked::<Value>())
            .transpose()?
            .unwrap_or_default();
        Ok(widgets.as_object().and_then(|items| {
            items.iter().find_map(|(key, widget)| {
                let content = &widget["content"];
                if content["type"] != "m.stickerpicker" {
                    return None;
                }
                Some(Self {
                    id: widget["id"].as_str().unwrap_or(key).into(),
                    name: content["name"].as_str().unwrap_or("Sticker picker").into(),
                    url: content["url"].as_str()?.into(),
                    data: content["data"].clone(),
                })
            })
        }))
    }

    pub fn origin(&self) -> Option<String> {
        Url::parse(&self.url)
            .ok()
            .filter(loadable_url)
            .map(|u| u.origin().ascii_serialization())
    }

    pub async fn check(&self, client: &Client) -> Result<()> {
        ensure!(
            Self::first(client, true).await?.as_ref() == Some(self),
            "sticker picker changed; open it again"
        );
        Ok(())
    }

    pub(super) async fn load(&self, room: &Room, dark: bool) -> Result<(Url, WidgetSettings)> {
        self.check(&room.client()).await?;
        let settings = WidgetSettings::new(self.id.clone(), false, &self.url)?;
        ensure!(
            loadable_url(settings.raw_url()),
            "unsupported sticker picker URL"
        );
        let client = ClientProperties::new(
            "chatrix",
            None,
            Some(if dark { "dark" } else { "light" }.into()),
        );
        let mut url = settings.generate_webview_url(room, client).await?;
        ensure!(
            settings.raw_url().origin() == url.origin(),
            "sticker picker origin changed"
        );
        if !url.query_pairs().any(|(k, _)| k == "widgetId") {
            url.query_pairs_mut().append_pair("widgetId", &self.id);
        }
        Ok((url, settings))
    }
}

pub(crate) fn sticker_content(content: &mut Value, target: &AttachmentTarget) -> Result<()> {
    use matrix_sdk::ruma::{OwnedMxcUri, events::sticker::StickerEventContent};
    let url = content["url"]
        .as_str()
        .context("sticker needs a Matrix media URL")?;
    let url: OwnedMxcUri = url.into();
    url.validate().context("invalid sticker media URL")?;
    let object = content.as_object_mut().context("missing sticker content")?;
    object.remove("m.relates_to");
    serde_json::from_value::<StickerEventContent>(content.clone()).context("invalid sticker")?;
    if let Some(root) = &target.thread {
        content["m.relates_to"] = serde_json::json!({"rel_type":"m.thread", "event_id":root,
            "is_falling_back":true, "m.in_reply_to":{"event_id":root}});
    }
    Ok(())
}

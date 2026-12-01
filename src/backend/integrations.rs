use crate::{config::IntegrationManagerConfig, widget_viewer::loadable_url};
use anyhow::Result;
use matrix_sdk::Client;
use reqwest::Url;
use serde_json::Value;

pub struct Manager {
    api: Url,
    ui: Url,
}

impl Manager {
    fn new(api: &str, ui: &str) -> Option<Self> {
        let api = Url::parse(api).ok()?;
        let ui = Url::parse(ui).ok()?;
        (loadable_url(&api) && loadable_url(&ui)).then_some(Self { api, ui })
    }

    pub fn ui_host(&self) -> &str {
        self.ui.authority()
    }

    pub fn api_host(&self) -> &str {
        self.api.authority()
    }
}

pub(super) async fn primary(
    client: &Client,
    config: &IntegrationManagerConfig,
) -> Result<Option<Manager>> {
    let widgets = client
        .account()
        .account_data_raw("m.widgets".into())
        .await?
        .map(|r| r.deserialize_as_unchecked::<Value>())
        .transpose()?
        .unwrap_or_default();
    if let Some(widgets) = widgets.as_object() {
        let account = widgets
            .values()
            .filter_map(|widget| {
                let content = &widget["content"];
                if content["type"] != "m.integration_manager" {
                    return None;
                }
                let manager = Manager::new(
                    content["data"]["api_url"].as_str()?,
                    content["url"].as_str()?,
                )?;
                let id = widget["id"]
                    .as_str()
                    .or(widget["state_key"].as_str())
                    .unwrap_or("");
                Some((id.to_lowercase(), manager))
            })
            .min_by(|(a, _), (b, _)| a.cmp(b));
        if let Some((_, manager)) = account {
            return Ok(Some(manager));
        }
    }
    for offer in client.cached_integration_managers().await? {
        if let Some(api) = offer["api_url"].as_str()
            && let Some(manager) = Manager::new(api, offer["ui_url"].as_str().unwrap_or(api))
        {
            return Ok(Some(manager));
        }
    }
    Ok(config
        .integrations_rest_url
        .as_deref()
        .zip(config.integrations_ui_url.as_deref())
        .and_then(|(api, ui)| Manager::new(api, ui)))
}

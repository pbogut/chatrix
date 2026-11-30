use anyhow::{Context, Result, bail};
use matrix_sdk::{Client, ruma::serde::Raw};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

pub const EVENT: &str = "im.vector.web.settings";

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum MessageLayout {
    #[default]
    Group,
    Bubble,
    Irc,
}

#[derive(Clone, Copy, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum ImageSize {
    #[default]
    Normal,
    Large,
}

#[derive(Default)]
pub struct AccountPreferences {
    pub image_size: ImageSize,
    pub layout: MessageLayout,
    pub timestamps: bool,
    pub twelve_hour: bool,
}

impl AccountPreferences {
    fn from_content(content: &Map<String, Value>) -> Self {
        let read = |key: &str| content.get(key).cloned().unwrap_or_default();
        Self {
            image_size: serde_json::from_value(read("Images.size")).unwrap_or_default(),
            layout: serde_json::from_value(read("layout")).unwrap_or_default(),
            timestamps: read("alwaysShowTimestamps").as_bool().unwrap_or_default(),
            twelve_hour: read("showTwelveHourTimestamps")
                .as_bool()
                .unwrap_or_default(),
        }
    }

    pub async fn cached(client: &Client) -> Result<Self> {
        let raw = client.account().account_data_raw(EVENT.into()).await?;
        let data = raw
            .map(|r| r.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        Ok(Self::from_content(&data))
    }

    pub async fn change(client: &Client, key: &str, value: &str) -> Result<Self> {
        let next = match (key, value) {
            ("Images.size" | "alwaysShowTimestamps" | "showTwelveHourTimestamps", "") => None,
            ("Images.size", value) => {
                Some(json!(serde_json::from_value::<ImageSize>(value.into())?))
            }
            ("alwaysShowTimestamps" | "showTwelveHourTimestamps", value) => {
                Some(json!(value.parse::<bool>()?))
            }
            _ => bail!("unknown account preference"),
        };
        // Element keeps unrelated keys in this same event. Read the current
        // server copy even when local sync hasn't seen the previous save yet.
        let account = client.account();
        let mut data: Map<String, Value> = account
            .fetch_account_data(EVENT.into())
            .await?
            .map(|r| r.deserialize_as_unchecked())
            .transpose()
            .context("invalid Element settings")?
            .unwrap_or_default();
        if let Some(value) = next {
            data.insert(key.into(), value);
        } else {
            data.remove(key);
        }
        account
            .set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked())
            .await?;
        Ok(Self::from_content(&data))
    }
}

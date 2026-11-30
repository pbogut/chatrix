use std::{fs, path::Path, time::Duration};

use anyhow::{Result, bail, ensure};
use matrix_sdk::{
    Client, deserialized_responses::RawAnySyncOrStrippedTimelineEvent, ruma::serde::Raw,
    sync::SyncResponse,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub fn event_type(device: &str) -> String {
    format!("org.matrix.msc3890.local_notification_settings.{device}")
}

pub async fn device_enabled(client: &Client, id: &str) -> Result<Option<bool>> {
    let data = client
        .account()
        .account_data_raw(event_type(id).into())
        .await?;
    Ok(data
        .map(|r| r.get_field::<bool>("is_silenced"))
        .transpose()?
        .map(|v| !v.unwrap_or(false)))
}

/// An absent choice registers this device without changing an existing preference.
pub async fn set_device_enabled(
    client: &Client,
    device: &str,
    choice: Option<bool>,
) -> Result<bool> {
    let account = client.account();
    let kind = event_type(device);
    let stored = account.fetch_account_data(kind.as_str().into()).await?;
    ensure!(
        stored.is_some() || client.device_id().is_some_and(|d| d.as_str() == device),
        "this session does not support a remote notification switch"
    );
    let mut content = match stored {
        Some(raw) => {
            let current = !raw.get_field::<bool>("is_silenced")?.unwrap_or(false);
            if choice.is_none_or(|value| value == current) {
                return Ok(current);
            }
            raw.deserialize_as_unchecked::<serde_json::Map<String, Value>>()?
        }
        None => Default::default(),
    };
    let enabled = choice.unwrap_or(true);
    content.insert("is_silenced".into(), (!enabled).into());
    account
        .set_account_data_raw(kind.into(), Raw::new(&content)?.cast_unchecked())
        .await?;
    Ok(enabled)
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(default)]
pub struct NotificationSettings {
    #[serde(
        rename = "notificationsEnabled",
        skip_serializing_if = "Option::is_none"
    )]
    pub enabled: Option<bool>,
    #[serde(rename = "notificationBodyEnabled")]
    pub show_body: bool,
    #[serde(rename = "audioNotificationsEnabled")]
    pub sound: bool,
}

impl Default for NotificationSettings {
    fn default() -> Self {
        Self {
            enabled: None,
            show_body: true,
            sound: true,
        }
    }
}

impl NotificationSettings {
    pub fn load(directory: &Path) -> Result<Self> {
        match fs::read(directory.join("notifications.json")) {
            Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(e) => Err(e.into()),
        }
    }

    pub fn change(directory: &Path, key: &str, value: Option<bool>) -> Result<Self> {
        let mut settings = Self::load(directory)?;
        match key {
            "notificationsEnabled" => settings.enabled = value,
            "notificationBodyEnabled" => settings.show_body = value.unwrap_or(true),
            "audioNotificationsEnabled" => settings.sound = value.unwrap_or(true),
            _ => bail!("unknown desktop notification setting"),
        }
        crate::config::write_file(
            &directory.join("notifications.json"),
            &serde_json::to_vec(&settings)?,
        )?;
        Ok(settings)
    }
}

pub struct Notice {
    pub room: String,
    pub body: String,
    pub sound: bool,
}

pub fn play_default_sound() -> Result<()> {
    use rodio::{OutputStreamBuilder, Sink, Source, source::SineWave};
    let mut output = OutputStreamBuilder::open_default_stream()?;
    output.log_on_drop(false);
    let sink = Sink::connect_new(output.mixer());
    let duration = Duration::from_millis(220);
    let tone = SineWave::new(740.0)
        .take_duration(duration)
        .fade_in(Duration::from_millis(8))
        .fade_out(duration)
        .amplify(0.16);
    sink.append(tone);
    // Let the last samples reach the device before releasing the stream.
    sink.append(rodio::source::Zero::new(1, 48000).take_duration(Duration::from_millis(100)));
    sink.sleep_until_end();
    Ok(())
}

pub fn collect(sync: &SyncResponse, user: &str, previews: bool) -> Vec<Notice> {
    let mut notices = Vec::new();
    for (room, batch) in &sync.notifications {
        for item in batch {
            if !item.actions.iter().any(|a| a.should_notify()) {
                continue;
            }
            let RawAnySyncOrStrippedTimelineEvent::Sync(raw) = &item.event else {
                continue;
            };
            if raw.get_field::<String>("sender").ok().flatten().as_deref() == Some(user) {
                continue;
            }
            let kind = raw.get_field::<String>("type").ok().flatten();
            let body = match kind.as_deref() {
                Some("m.room.message") if previews => {
                    let content = raw
                        .get_field::<Value>("content")
                        .ok()
                        .flatten()
                        .unwrap_or_default();
                    content["body"]
                        .as_str()
                        .unwrap_or("New message")
                        .chars()
                        .take(256)
                        .collect()
                }
                Some("m.room.message" | "m.room.encrypted") => "New message".into(),
                _ => "New room activity".into(),
            };
            notices.push(Notice {
                room: room.to_string(),
                body,
                sound: item.actions.iter().any(|a| a.sound().is_some()),
            });
        }
    }
    notices
}

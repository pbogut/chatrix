use std::{fs, path::Path};

use anyhow::{Result, bail};
use matrix_sdk::{deserialized_responses::RawAnySyncOrStrippedTimelineEvent, sync::SyncResponse};
use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(default)]
pub struct NotificationSettings {
    #[serde(rename = "notificationsEnabled")]
    pub enabled: bool,
    #[serde(rename = "notificationBodyEnabled")]
    pub show_body: bool,
}

impl Default for NotificationSettings {
    fn default() -> Self {
        Self {
            enabled: false,
            show_body: true,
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

    pub fn change(directory: &Path, key: &str, value: bool) -> Result<Self> {
        let mut settings = Self::load(directory)?;
        match key {
            "notificationsEnabled" => settings.enabled = value,
            "notificationBodyEnabled" => settings.show_body = value,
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
            });
        }
    }
    notices
}

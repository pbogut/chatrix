use std::{fs, path::Path, time::Duration};

use anyhow::{Context, Result, bail, ensure};
use matrix_sdk::ruma::{OwnedMxcUri, RoomId};
use matrix_sdk::{
    Client, deserialized_responses::RawAnySyncOrStrippedTimelineEvent, ruma::serde::Raw,
    sync::SyncResponse,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
#[cfg(target_os = "linux")]
pub mod autostart;

pub fn event_type(device: &str) -> String {
    format!("org.matrix.msc3890.local_notification_settings.{device}")
}

pub async fn supports_notifications() -> bool {
    #[cfg(target_os = "linux")]
    {
        use ashpd::zbus::{Connection, fdo::DBusProxy, names::BusName};
        const SERVICE: &str = "org.freedesktop.Notifications";
        let Ok(connection) = Connection::session().await else { return false };
        let Ok(bus) = DBusProxy::new(&connection).await else { return false };
        bus.name_has_owner(BusName::try_from(SERVICE).unwrap()).await.unwrap_or(false)
            || bus.list_activatable_names().await.is_ok_and(|names| names.iter().any(|name| name.as_str() == SERVICE))
    }
    #[cfg(not(target_os = "linux"))]
    { cfg!(any(target_os = "macos", target_os = "windows")) }
}

#[derive(Clone, Copy, Default, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Language {
    #[default]
    En,
    Pl,
}

/// Window preferences outlive sign-out and apply to the signed-out window.
#[derive(Clone, Copy, Default, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct WindowSettings {
    language: Option<Language>,
    #[serde(rename = "debug_scroll_panel")]
    pub debug_scroll_panel: Option<bool>,
    #[serde(rename = "debug_timeline_panel")]
    pub debug_timeline_panel: Option<bool>,
    #[serde(rename = "debug_registration")]
    pub debug_registration: Option<bool>,
    #[serde(rename = "debug_animation")]
    pub debug_animation: Option<bool>,
    warn_before_exit: Option<bool>,
    always_show_menu_bar: Option<bool>,
    hardware_acceleration: Option<bool>,
    minimize_to_tray: Option<bool>,
}

impl WindowSettings {
    pub fn language(self, configured: Option<Language>) -> Language {
        self.language.or(configured).unwrap_or_default()
    }

    pub fn language_setting(self, configured: Option<Language>) -> Value {
        serde_json::json!({
            "type":"enum", "choices":[Language::En, Language::Pl], "scopes":["device", "config"],
            "default":Language::default(), "device":self.language, "config":configured,
            "effective":self.language(configured),
        })
    }

    pub fn warn_before_exit(self) -> bool { self.warn_before_exit.unwrap_or(true) }
    pub fn always_show_menu_bar(self) -> bool { self.always_show_menu_bar.unwrap_or(false) }
    pub fn hardware_acceleration(self) -> bool { self.hardware_acceleration.unwrap_or(true) }
    pub fn minimize_to_tray(self) -> bool { self.minimize_to_tray.unwrap_or(true) }

    pub fn add_settings(self, settings: &mut Value) {
        for (key, value) in [
            ("debug_scroll_panel", self.debug_scroll_panel),
            ("debug_timeline_panel", self.debug_timeline_panel),
            ("debug_registration", self.debug_registration),
            ("debug_animation", self.debug_animation),
        ] {
            settings[key] = serde_json::json!({
                "type":"boolean", "scopes":["device"], "default":false,
                "device":value, "effective":value.unwrap_or(false),
            });
        }
        let defaults = Self::default();
        for (name, value, default) in [
            ("Electron.warnBeforeExit", self.warn_before_exit, defaults.warn_before_exit()),
            #[cfg(not(target_os = "macos"))]
            ("Electron.alwaysShowMenuBar", self.always_show_menu_bar, defaults.always_show_menu_bar()),
            #[cfg(target_os = "linux")]
            ("Electron.enableHardwareAcceleration", self.hardware_acceleration, defaults.hardware_acceleration()),
            #[cfg(target_os = "linux")]
            ("Electron.showTrayIcon", self.minimize_to_tray, defaults.minimize_to_tray()),
        ] {
            settings[name] = serde_json::json!({
                "type":"boolean", "scopes":["platform"], "default":default,
                "platform":value, "effective":value.unwrap_or(default),
            });
        }
    }

    fn read(directory: &Path) -> Result<serde_json::Map<String, Value>> {
        match fs::read(directory.join("window.json")) {
            Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Default::default()),
            Err(e) => Err(e.into()),
        }
    }

    pub fn load(directory: &Path) -> Result<Self> {
        Ok(serde_json::from_value(Value::Object(Self::read(directory)?))?)
    }

    pub fn change(directory: &Path, key: &str, value: Option<bool>) -> Result<Self> {
        let field = match key {
            "debug_scroll_panel" | "debug_timeline_panel" | "debug_registration" | "debug_animation" => key,
            "Electron.warnBeforeExit" => "warnBeforeExit",
            "Electron.alwaysShowMenuBar" if !cfg!(target_os = "macos") => "alwaysShowMenuBar",
            "Electron.enableHardwareAcceleration" if cfg!(target_os = "linux") => "hardwareAcceleration",
            "Electron.showTrayIcon" if cfg!(target_os = "linux") => "minimizeToTray",
            _ => bail!("unknown window preference"),
        };
        Self::write(directory, field, value.map(Value::Bool))
    }

    pub fn change_language(directory: &Path, value: Option<Language>) -> Result<Self> {
        Self::write(directory, "language", value.map(|language| serde_json::json!(language)))
    }

    fn write(directory: &Path, field: &str, value: Option<Value>) -> Result<Self> {
        let mut data = Self::read(directory)?;
        if let Some(value) = value {
            data.insert(field.into(), value);
        } else {
            data.remove(field);
        }
        let bytes = serde_json::to_vec(&data)?;
        let next = serde_json::from_value(Value::Object(data))?;
        crate::config::write_file(&directory.join("window.json"), &bytes)?;
        Ok(next)
    }
}

#[derive(Clone, Copy, Deserialize)]
pub struct DeviceNotifications {
    is_silenced: Option<bool>,
}

impl DeviceNotifications {
    pub fn choice(self) -> Option<bool> {
        self.is_silenced.map(|muted| !muted)
    }

    pub fn enabled(self) -> bool {
        self.choice().unwrap_or(true)
    }
}

pub async fn device_enabled(client: &Client, id: &str) -> Result<Option<bool>> {
    let data = client
        .account()
        .account_data_raw(event_type(id).into())
        .await?;
    Ok(data
        .map(|r| r.deserialize_as_unchecked::<DeviceNotifications>())
        .transpose()?
        .map(DeviceNotifications::enabled))
}

pub enum DeviceNotificationChange {
    Register,
    Set(Option<bool>),
}

pub async fn set_device_enabled(
    client: &Client,
    device: &str,
    change: DeviceNotificationChange,
) -> Result<DeviceNotifications> {
    let account = client.account();
    let kind = event_type(device);
    let stored = account.fetch_account_data(kind.as_str().into()).await?;
    ensure!(
        stored.is_some() || client.device_id().is_some_and(|d| d.as_str() == device),
        "this session does not support a remote notification switch"
    );
    let choice = match change {
        DeviceNotificationChange::Register => {
            if let Some(raw) = stored {
                return Ok(raw.deserialize_as_unchecked()?);
            }
            Some(true)
        }
        DeviceNotificationChange::Set(choice) => choice,
    };
    let mut content = stored
        .map(|raw| raw.deserialize_as_unchecked::<serde_json::Map<String, Value>>())
        .transpose()?
        .unwrap_or_default();
    let settings = DeviceNotifications { is_silenced: choice.map(|enabled| !enabled) };
    if let Some(muted) = settings.is_silenced {
        content.insert("is_silenced".into(), muted.into());
    } else {
        content.remove("is_silenced");
    }
    account
        .set_account_data_raw(kind.into(), Raw::new(&content)?.cast_unchecked())
        .await?;
    Ok(settings)
}

#[derive(Clone, Copy, Default, Deserialize, Serialize)]
#[serde(default)]
pub struct NotificationSettings {
    #[serde(
        rename = "notificationsEnabled",
        skip_serializing_if = "Option::is_none"
    )]
    pub enabled: Option<bool>,
    #[serde(rename = "notifications_hidden")]
    pub prompt_hidden: bool,
    #[serde(rename = "notificationBodyEnabled", skip_serializing_if = "Option::is_none")]
    pub show_body: Option<bool>,
    #[serde(rename = "audioNotificationsEnabled", skip_serializing_if = "Option::is_none")]
    pub sound: Option<bool>,
    #[serde(
        rename = "feature_notification_settings2",
        skip_serializing_if = "Option::is_none"
    )]
    pub grouped: Option<bool>,
}

impl NotificationSettings {
    pub fn show_body(&self) -> bool {
        self.show_body.unwrap_or(true)
    }

    pub fn sound(&self) -> bool {
        self.sound.unwrap_or(true)
    }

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
            "notificationsEnabled" => {
                settings.enabled = value;
                settings.prompt_hidden = true;
            }
            "notifications_hidden" => settings.prompt_hidden = true,
            "notificationBodyEnabled" => settings.show_body = value,
            "audioNotificationsEnabled" => settings.sound = value,
            "feature_notification_settings2" => settings.grouped = value,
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
    /// Device tests have no room and do not navigate on activation.
    pub room: Option<String>,
    pub body: String,
    pub sound: bool,
}

async fn room_sound(client: &Client, room: &RoomId) -> Result<Option<Value>> {
    let Some(room) = client.get_room(room) else {
        return Ok(None);
    };
    let event = crate::preferences::EVENT;
    let local = room
        .account_data(event.into())
        .await?
        .map(|raw| raw.get_field::<Value>("content"))
        .transpose()?
        .flatten();
    effective_sound(
        client,
        local.as_ref().and_then(|v| v.get("notificationSound")),
    )
    .await
}

async fn effective_sound(client: &Client, local: Option<&Value>) -> Result<Option<Value>> {
    if let Some(sound) = local.filter(|v| !v.is_null()) {
        return Ok(Some(sound.clone()));
    }
    Ok(client
        .account()
        .account_data_raw(crate::preferences::EVENT.into())
        .await?
        .map(|raw| raw.get_field::<Value>("notificationSound"))
        .transpose()?
        .flatten())
}

pub enum SoundEdit {
    Read,
    Reset,
    Save {
        session: String,
        path: std::path::PathBuf,
    },
}

pub async fn edit_room_sound(room: &matrix_sdk::Room, edit: SoundEdit) -> Result<Value> {
    use matrix_sdk::ruma::api::{client::config::get_room_account_data, error::ErrorKind};
    use serde_json::{Map, json};
    let client = room.client();
    let saving = !matches!(edit, SoundEdit::Read);
    let uploaded = match edit {
        SoundEdit::Save { path, .. } => Some(upload_sound(&client, path).await?),
        _ => None,
    };
    let event = crate::preferences::EVENT;
    let req = get_room_account_data::v3::Request::new(
        client.user_id().context("sign in first")?.to_owned(),
        room.room_id().to_owned(),
        event.into(),
    );
    let mut settings: Map<String, Value> = match client.send(req).await {
        Ok(response) => response.account_data.deserialize_as_unchecked()?,
        Err(e) if matches!(e.client_api_error_kind(), Some(ErrorKind::NotFound)) => Map::new(),
        Err(e) => return Err(e.into()),
    };
    if saving {
        if let Some(sound) = uploaded {
            settings.insert("notificationSound".into(), sound);
        } else {
            settings.remove("notificationSound");
        }
        room.set_account_data_raw(event.into(), Raw::new(&settings)?.cast_unchecked())
            .await?;
    }
    let own = settings.get("notificationSound").filter(|v| !v.is_null());
    let effective = effective_sound(&client, own).await?;
    let name = effective
        .as_ref()
        .and_then(|s| s["name"].as_str().or_else(|| s["url"].as_str()));
    Ok(json!({"name":name,"overridden":own.is_some()}))
}

async fn upload_sound(client: &Client, path: std::path::PathBuf) -> Result<Value> {
    let (name, mime, bytes) = tokio::task::spawn_blocking(move || -> Result<_> {
        use std::io::{Read, Seek};
        let name = path
            .file_name()
            .context("missing filename")?
            .to_string_lossy()
            .into_owned();
        let mut mime = mime_guess::from_path(&path).first_or_octet_stream();
        if mime.essence_str() == "video/ogg" {
            mime = "audio/ogg".parse()?;
        }
        ensure!(mime.type_() == mime::AUDIO, "choose an audio file");
        let mut file = fs::File::open(path)?;
        let metadata = file.metadata()?;
        ensure!(metadata.is_file(), "choose a regular file");
        ensure!(metadata.len() <= 32 * 1024 * 1024, "sound exceeds 32 MiB");
        rodio::Decoder::try_from(file.try_clone()?).context("unsupported audio file")?;
        file.rewind()?;
        let mut bytes = Vec::new();
        file.take(32 * 1024 * 1024 + 1).read_to_end(&mut bytes)?;
        ensure!(bytes.len() <= 32 * 1024 * 1024, "sound exceeds 32 MiB");
        Ok((name, mime, bytes))
    })
    .await??;
    let size = bytes.len();
    let uri = client.media().upload(&mime, bytes, None).await?.content_uri;
    Ok(serde_json::json!({"name":name,"type":mime.essence_str(),"size":size,"url":uri}))
}

pub async fn sound_bytes(client: &Client, room: Option<&RoomId>) -> Result<Option<Vec<u8>>> {
    use matrix_sdk::{
        media::{MediaFormat, MediaRequestParameters},
        ruma::events::room::MediaSource,
    };
    let sound = match room {
        Some(room) => room_sound(client, room).await?,
        None => effective_sound(client, None).await?,
    };
    let Some(url) = sound.as_ref().and_then(|s| s["url"].as_str()) else {
        return Ok(None);
    };
    let uri: OwnedMxcUri = url.into();
    uri.validate()?;
    let request = MediaRequestParameters {
        source: MediaSource::Plain(uri),
        format: MediaFormat::File,
    };
    Ok(Some(
        client.media().get_media_content(&request, true).await?,
    ))
}

pub fn play_sound(bytes: Option<Vec<u8>>) -> Result<()> {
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
    let custom = bytes.and_then(|data| rodio::Decoder::try_from(std::io::Cursor::new(data)).ok());
    if let Some(custom) = custom {
        sink.append(custom);
    } else {
        sink.append(tone);
    }
    // Let the last samples reach the device before releasing the stream.
    sink.append(rodio::source::Zero::new(1, 48000).take_duration(Duration::from_millis(100)));
    sink.sleep_until_end();
    Ok(())
}

pub fn collect(sync: &SyncResponse, user: &str, previews: bool, ignored: &[String]) -> Vec<Notice> {
    let mut notices = Vec::new();
    for (room, batch) in &sync.notifications {
        for item in batch {
            if !item.actions.iter().any(|a| a.should_notify()) {
                continue;
            }
            let sender = match &item.event {
                RawAnySyncOrStrippedTimelineEvent::Sync(raw) => raw.get_field::<String>("sender"),
                RawAnySyncOrStrippedTimelineEvent::Stripped(raw) => raw.get_field::<String>("sender"),
            };
            if sender.ok().flatten().is_some_and(|id| id == user || ignored.contains(&id)) {
                continue;
            }
            let raw = match &item.event {
                RawAnySyncOrStrippedTimelineEvent::Sync(raw) => raw,
                RawAnySyncOrStrippedTimelineEvent::Stripped(raw) => {
                    if raw.get_field::<String>("type").ok().flatten().as_deref()
                        != Some("m.room.member")
                        || raw
                            .get_field::<String>("state_key")
                            .ok()
                            .flatten()
                            .as_deref()
                            != Some(user)
                        || !raw
                            .get_field::<Value>("content")
                            .ok()
                            .flatten()
                            .is_some_and(|v| v["membership"] == "invite")
                    {
                        continue;
                    }
                    notices.push(Notice {
                        room: Some(room.to_string()),
                        body: "You were invited to a room".into(),
                        sound: item.actions.iter().any(|a| a.sound().is_some()),
                    });
                    continue;
                }
            };
            let kind = raw.get_field::<String>("type").ok().flatten();
            let body = match kind.as_deref() {
                Some("m.room.message") if previews => {
                    let content = raw
                        .get_field::<Value>("content")
                        .ok()
                        .flatten()
                        .unwrap_or_default();
                    crate::spoilers::preview(&content, "New message")
                        .chars()
                        .take(256)
                        .collect()
                }
                Some("m.room.message" | "m.room.encrypted") => "New message".into(),
                _ => "New room activity".into(),
            };
            notices.push(Notice {
                room: Some(room.to_string()),
                body,
                sound: item.actions.iter().any(|a| a.sound().is_some()),
            });
        }
    }
    notices
}

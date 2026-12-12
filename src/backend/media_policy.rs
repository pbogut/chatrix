use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, Room, RoomState,
    ruma::{
        RoomId,
        api::{client::config::get_room_account_data, error::ErrorKind},
        events::{media_preview_config::{InviteAvatars, MediaPreviews}, room::join_rules::JoinRule},
        serde::Raw,
    },
};
use serde_json::{Map, Value, json};

use crate::preferences::SettingFlags;

pub(super) const EVENT: &str = "io.element.msc4278.media_preview_config";
const EVENT_OVERRIDES: &[u8] = b"chatrix.showMediaEventIds";

pub(super) async fn event_overrides(client: &Client) -> Result<Option<SettingFlags>> {
    Ok(client
        .state_store()
        .get_custom_value(EVENT_OVERRIDES)
        .await?
        .map(|bytes| serde_json::from_slice(&bytes))
        .transpose()?)
}

pub(super) async fn save_event_overrides(client: &Client, choices: Option<&SettingFlags>) -> Result<()> {
    let store = client.state_store();
    if let Some(choices) = choices {
        store.set_custom_value_no_read(EVENT_OVERRIDES, serde_json::to_vec(choices)?).await?;
    } else {
        store.remove_custom_value(EVENT_OVERRIDES).await?;
    }
    Ok(())
}

pub(super) async fn set_event_override(
    client: &Client,
    event: &str,
    visible: Option<bool>,
) -> Result<Option<SettingFlags>> {
    let mut overrides = event_overrides(client).await?.unwrap_or_default();
    if let Some(visible) = visible {
        overrides.insert(event.into(), visible);
    } else {
        overrides.remove(event);
    }
    let overrides = (!overrides.is_empty()).then_some(overrides);
    save_event_overrides(client, overrides.as_ref()).await?;
    Ok(overrides)
}

#[derive(Clone, Default, PartialEq, serde::Serialize)]
pub(crate) struct Policy {
    #[serde(skip_serializing_if = "Option::is_none")]
    invite_avatars: Option<InviteAvatars>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub media_previews: Option<MediaPreviews>,
}

impl Policy {
    // Ignore unsupported values independently, including on older servers.
    fn read(content: &Value) -> Self {
        Self {
            invite_avatars: match content["invite_avatars"].as_str() {
                Some("on") => Some(InviteAvatars::On),
                Some("off") => Some(InviteAvatars::Off),
                _ => None,
            },
            media_previews: match content["media_previews"].as_str() {
                Some("on") => Some(MediaPreviews::On),
                Some("off") => Some(MediaPreviews::Off),
                Some("private") => Some(MediaPreviews::Private),
                _ => None,
            },
        }
    }

    pub fn hide_invite_avatars(&self) -> bool {
        self.invite_avatars == Some(InviteAvatars::Off)
    }

    fn inherit(&self, parent: &Self) -> Self {
        Self {
            invite_avatars: self.invite_avatars.clone().or_else(|| parent.invite_avatars.clone()),
            media_previews: self.media_previews.clone().or_else(|| parent.media_previews.clone()),
        }
    }

    pub fn setting(&self, room: Option<&Self>, guest: bool) -> Value {
        let default = Self { invite_avatars: Some(InviteAvatars::On), media_previews: Some(MediaPreviews::On) };
        let global = self.inherit(&default);
        let mut scopes = vec!["account"];
        if room.is_some() { scopes.push("personal"); }
        let empty = Self::default();
        json!({
            "type":"mediaPolicy", "scopes":scopes, "default":default,
            "account":(self != &empty).then_some(self), "personal":room.filter(|p| *p != &empty),
            "global":global, "effective":room.unwrap_or(&empty).inherit(&global),
            "locked":guest, "lockReason":"Sign in to change media previews.",
        })
    }
}

pub(super) async fn account_policy(client: &Client) -> Result<Policy> {
    let content = client
        .account()
        .account_data_raw(EVENT.into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked::<Value>())
        .transpose()?
        .unwrap_or_default();
    Ok(Policy::read(&content))
}

pub(super) async fn room_policy(
    room: &Room,
    account: Option<&MediaPreviews>,
) -> Result<(bool, Policy)> {
    let local = room
        .account_data(EVENT.into())
        .await?
        .and_then(|event| event.get_field::<Value>("content").ok().flatten())
        .map(|content| Policy::read(&content))
        .unwrap_or_default();
    let show = match local.media_previews.as_ref().or(account) {
        Some(MediaPreviews::Off) => false,
        Some(MediaPreviews::Private) => matches!(
            room.join_rule(),
            Some(JoinRule::Invite | JoinRule::Knock | JoinRule::Restricted(_))
        ),
        _ => true,
    };
    Ok((show, local))
}

pub(super) async fn set_invite_avatars(client: &Client, value: &str) -> Result<()> {
    ensure!(
        matches!(value, "" | "off" | "on"),
        "unknown invitation avatar setting"
    );
    set_fields(client, "", &[("invite_avatars", value)]).await
}

pub(super) async fn set_previews(client: &Client, room: &str, value: &str) -> Result<()> {
    ensure!(
        matches!(value, "" | "off" | "on") || (room.is_empty() && value == "private"),
        "unknown media preview setting"
    );
    set_fields(client, room, &[("media_previews", value)]).await
}

pub(super) async fn replace_policy(client: &Client, room: &str, value: &str) -> Result<()> {
    let content: Value = serde_json::from_str(value)?;
    ensure!(content.is_null() || content == json!(Policy::read(&content)),
        "Use on or off for invite_avatars and on, private or off for media_previews");
    set_fields(client, room, &[
        ("invite_avatars", content["invite_avatars"].as_str().unwrap_or_default()),
        ("media_previews", content["media_previews"].as_str().unwrap_or_default()),
    ]).await
}

async fn set_fields(client: &Client, room: &str, fields: &[(&str, &str)]) -> Result<()> {
    let room = if room.is_empty() {
        None
    } else {
        Some(
            client
                .get_room(&RoomId::parse(room)?)
                .filter(|r| r.state() == RoomState::Joined && !r.is_space())
                .context("join the room first")?,
        )
    };
    let mut content: Map<String, Value> = if let Some(room) = &room {
        room_account_content(room, EVENT).await?
    } else {
        client
            .account()
            .fetch_account_data(EVENT.into())
            .await?
            .map(|r| r.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default()
    };
    for &(key, value) in fields {
        if value.is_empty() {
            content.remove(key);
        } else {
            content.insert(key.into(), value.into());
        }
    }
    let raw = Raw::new(&content)?;
    if let Some(room) = room {
        room.set_account_data_raw(EVENT.into(), raw.cast_unchecked())
            .await?;
    } else {
        client
            .account()
            .set_account_data_raw(EVENT.into(), raw.cast_unchecked())
            .await?;
    }
    Ok(())
}

pub(super) async fn room_account_content(room: &Room, event: &str) -> Result<Map<String, Value>> {
    let req = get_room_account_data::v3::Request::new(
        room.own_user_id().to_owned(), room.room_id().to_owned(), event.into(),
    );
    match room.client().send(req).await {
        Ok(response) => Ok(response.account_data.deserialize_as_unchecked()?),
        Err(e) if matches!(e.client_api_error_kind(), Some(ErrorKind::NotFound)) => Ok(Map::new()),
        Err(e) => Err(e.into()),
    }
}

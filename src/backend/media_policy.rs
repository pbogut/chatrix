use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, Room, RoomState,
    ruma::{
        RoomId,
        api::{client::config::get_room_account_data, error::ErrorKind},
        events::{media_preview_config::MediaPreviews, room::join_rules::JoinRule},
        serde::Raw,
    },
};
use serde_json::{Map, Value};

pub(super) const EVENT: &str = "io.element.msc4278.media_preview_config";
const EVENT_OVERRIDES: &[u8] = b"chatrix.showMediaEventIds";
pub(super) type EventOverrides = std::collections::BTreeMap<String, bool>;

pub(super) async fn event_overrides(client: &Client) -> Result<EventOverrides> {
    Ok(client
        .state_store()
        .get_custom_value(EVENT_OVERRIDES)
        .await?
        .map(|bytes| serde_json::from_slice(&bytes))
        .transpose()?
        .unwrap_or_default())
}

pub(super) async fn set_event_override(
    client: &Client,
    event: &str,
    visible: Option<bool>,
) -> Result<EventOverrides> {
    let mut overrides = event_overrides(client).await?;
    if let Some(visible) = visible {
        overrides.insert(event.into(), visible);
    } else {
        overrides.remove(event);
    }
    client
        .state_store()
        .set_custom_value_no_read(EVENT_OVERRIDES, serde_json::to_vec(&overrides)?)
        .await?;
    Ok(overrides)
}

fn previews(content: &Value) -> Option<MediaPreviews> {
    match content["media_previews"].as_str()? {
        "on" => Some(MediaPreviews::On),
        "off" => Some(MediaPreviews::Off),
        "private" => Some(MediaPreviews::Private),
        _ => None,
    }
}

pub(super) async fn account_policy(client: &Client) -> Result<(bool, Option<MediaPreviews>)> {
    let content = client
        .account()
        .account_data_raw(EVENT.into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked::<Value>())
        .transpose()?
        .unwrap_or_default();
    Ok((content["invite_avatars"] == "off", previews(&content)))
}

pub(super) async fn room_policy(
    room: &Room,
    account: Option<&MediaPreviews>,
) -> Result<(bool, Option<MediaPreviews>)> {
    let local = room
        .account_data(EVENT.into())
        .await?
        .and_then(|event| event.get_field::<Value>("content").ok().flatten())
        .and_then(|content| previews(&content));
    let show = match local.as_ref().or(account) {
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
    set_field(client, "", "invite_avatars", value).await
}

pub(super) async fn set_previews(client: &Client, room: &str, value: &str) -> Result<()> {
    ensure!(
        matches!(value, "" | "off" | "on") || (room.is_empty() && value == "private"),
        "unknown media preview setting"
    );
    set_field(client, room, "media_previews", value).await
}

async fn set_field(client: &Client, room: &str, key: &str, value: &str) -> Result<()> {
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
    if value.is_empty() {
        content.remove(key);
    } else {
        content.insert(key.into(), value.into());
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

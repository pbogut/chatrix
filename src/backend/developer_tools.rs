use super::widgets::{self, LAYOUT, PINNED};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, RoomState,
    ruma::{
        OwnedEventId, RoomId,
        api::client::{
            room::get_room_event,
            state::{get_state_event_for_key, get_state_events},
        },
    },
};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::time::Instant;

pub enum Tool {
    Servers,
    ExplorerOverrides {
        scope: String,
        key: String,
        input: String,
    },
    State,
    StateEvent(OwnedEventId),
    EditState {
        kind: String,
        key: String,
        expected: OwnedEventId,
        content: Value,
    },
}

const BADGES: &str = "Notifications.alwaysShowBadgeCounts";
const SOUND: &str = "notificationSound";

// Until the first sync started after a PUT, the SDK may still return the
// previous im.vector.web.settings. Keep only the fields we display.
#[derive(Default)]
pub(super) struct PendingOverrides(BTreeMap<Option<matrix_sdk::ruma::OwnedRoomId>, (Instant, Value)>);

impl PendingOverrides {
    pub(super) fn acknowledge(&mut self, requested: Instant) -> bool {
        let before = self.0.len();
        self.0.retain(|_, (saved, _)| *saved >= requested);
        self.0.len() != before
    }
}

fn validate_sound(sound: &Value) -> Result<()> {
    if sound == false {
        return Ok(());
    }
    let url = sound["url"].as_str().context("enter a Matrix sound URL")?;
    let uri: matrix_sdk::ruma::OwnedMxcUri = url.into();
    ensure!(uri.is_valid(), "expected a Matrix sound URL");
    ensure!(sound["name"].as_str().is_some_and(|s| !s.trim().is_empty()), "enter a sound name");
    ensure!(sound["type"].as_str().and_then(|s| s.parse::<mime::Mime>().ok())
        .is_some_and(|m| m.type_() == mime::AUDIO), "expected an audio MIME type");
    ensure!(sound["size"].is_u64(), "expected a nonnegative byte count");
    Ok(())
}

pub(super) async fn run(client: &Client, id: &str, tool: Tool, guest: bool, backend: &super::Backend) -> Result<Value> {
    let room = client
        .get_room(&RoomId::parse(id)?)
        .filter(|room| room.state() == RoomState::Joined)
        .context("join the room first")?;
    let id = room.room_id().to_owned();
    match tool {
        Tool::ExplorerOverrides { scope, key, input } => {
            use crate::preferences::{EVENT, cached_settings, save_settings, server_settings};
            use matrix_sdk::ruma::serde::Raw;
            ensure!(
                matches!(scope.as_str(), "read" | "account" | "personal"),
                "unsupported account setting scope"
            );
            let widgets_enabled = !guest && backend.state.read().unwrap().setting_defaults.widgets != Some(false);
            // Opening the explorer must work offline. Fetch fresh content only
            // when merging an edit, so we keep other clients' fields.
            let (account, personal) = if scope == "read" {
                let (account, personal) = cached_settings(&room).await?;
                let state = backend.state.read().unwrap();
                let pending = &state.pending_explorer_overrides.0;
                (pending.get(&None).map_or(account, |(_, value)| value.clone()),
                 pending.get(&Some(id)).map_or(personal, |(_, value)| value.clone()))
            } else {
                ensure!(!guest, "sign in to edit account settings");
                let value: Value = serde_json::from_str(&input)?;
                match key.as_str() {
                    BADGES => ensure!(value.is_null() || value.is_boolean(), "expected a boolean or null"),
                    SOUND if !value.is_null() => validate_sound(&value)?,
                    SOUND => (),
                    PINNED | LAYOUT => {
                        ensure!(widgets_enabled, "widget settings are unavailable");
                        if !value.is_null() { widgets::validate_placements(&key, &value)?; }
                    }
                    _ => anyhow::bail!("unknown account setting"),
                }
                let mut account = server_settings(client).await?;
                let mut personal = super::media_policy::room_account_content(&room, EVENT).await?;
                let content = if scope == "account" {
                    &mut account
                } else {
                    &mut personal
                };
                if value.is_null() {
                    content.remove(&key);
                } else {
                    content.insert(key, value);
                }
                if scope == "account" {
                    save_settings(client, &account).await?;
                } else {
                    room.set_account_data_raw(EVENT.into(), Raw::new(&personal)?.cast_unchecked())
                        .await?;
                }
                let local = scope == "personal";
                let saved = if local { &personal } else { &account };
                let values = json!({BADGES:saved.get(BADGES), SOUND:saved.get(SOUND),
                    PINNED:saved.get(PINNED), LAYOUT:saved.get(LAYOUT)});
                backend.state.write().unwrap().pending_explorer_overrides.0
                    .insert(local.then_some(id), (Instant::now(), values));
                (Value::Object(account), Value::Object(personal))
            };
            // Element's pinned renderer does not use this flag. Keep the stored
            // setting interoperable without changing notification badge rules.
            let mut settings = widgets::placement_settings(&account, &personal, widgets_enabled);
            for (key, kind) in [(BADGES, "boolean"), (SOUND, "sound")] {
                let global = account.get(key).filter(|v| !v.is_null()).unwrap_or(&Value::Bool(false));
                settings[key] = json!({
                    "type":kind, "scopes":["personal","account"], "default":false,
                    "account":account[key], "personal":personal[key], "global":global,
                    "effective":personal.get(key).filter(|v| !v.is_null()).unwrap_or(global),
                    "locked":guest, "lockReason":"Sign in to edit notification settings.",
                });
            }
            Ok(settings)
        }
        Tool::Servers => {
            room.sync_members().await?;
            let mut servers = BTreeMap::new();
            for user in room.joined_user_ids().await? {
                *servers
                    .entry(user.server_name().to_owned())
                    .or_insert(0_u64) += 1;
            }
            Ok(json!(servers))
        }
        Tool::State => {
            let events = client
                .send(get_state_events::v3::Request::new(id))
                .await?
                .room_state;
            let mut types = BTreeMap::<String, BTreeMap<String, Value>>::new();
            for raw in events {
                let event: Value = raw.deserialize_as()?;
                let (Some(kind), Some(key), Some(event_id)) = (
                    event["type"].as_str(),
                    event["state_key"].as_str(),
                    event["event_id"].as_str(),
                ) else {
                    continue;
                };
                let empty = event["content"].as_object().is_some_and(|c| c.is_empty());
                types
                    .entry(kind.into())
                    .or_default()
                    .insert(key.into(), json!({"id":event_id,"empty":empty}));
            }
            Ok(json!(types))
        }
        Tool::StateEvent(event) => {
            let result = client
                .send(get_room_event::v3::Request::new(id, event))
                .await?;
            let source: Value = result.event.deserialize_as()?;
            ensure!(source["state_key"].is_string(), "this is not a state event");
            let kind = source["type"].as_str().context("event type missing")?;
            let editable = room
                .power_levels()
                .await
                .is_ok_and(|levels| levels.user_can_send_state(room.own_user_id(), kind.into()));
            Ok(json!({"source":source,"editable":editable}))
        }
        Tool::EditState {
            kind,
            key,
            expected,
            content,
        } => {
            ensure!(content.is_object(), "Event content must be a JSON object");
            let mut request =
                get_state_event_for_key::v3::Request::new(id, kind.as_str().into(), key.clone());
            request.format = get_state_event_for_key::v3::StateEventFormat::Event;
            let current: Value = client.send(request).await?.into_event().deserialize_as()?;
            ensure!(
                current["event_id"] == expected.as_str()
                    && current["type"] == kind
                    && current["state_key"] == key,
                "Room state changed or could not be verified. Refresh room state before editing."
            );
            let sent = super::source_editor::send_state(&room, &kind, &key, content).await?;
            Ok(json!(sent))
        }
    }
}

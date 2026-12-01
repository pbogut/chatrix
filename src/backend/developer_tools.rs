use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, RoomMemberships, RoomState,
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

pub enum Tool {
    Servers,
    State,
    StateEvent(OwnedEventId),
    EditState {
        kind: String,
        key: String,
        expected: OwnedEventId,
        content: Value,
    },
}

pub(super) async fn run(client: &Client, id: &str, tool: Tool) -> Result<Value> {
    let room = client
        .get_room(&RoomId::parse(id)?)
        .filter(|room| room.state() == RoomState::Joined)
        .context("join the room first")?;
    let id = room.room_id().to_owned();
    match tool {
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

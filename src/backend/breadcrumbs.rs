use anyhow::{Result, ensure};
use matrix_sdk::{
    Client, RoomState,
    ruma::{RoomId, serde::Raw},
};
use serde_json::{Map, Value, json};

use super::{Actor, Event, State};

pub(super) const EVENT: &str = "im.vector.setting.breadcrumbs";
pub(super) const LEGACY: &str = "im.vector.riot.breadcrumb_rooms";

fn newest_first<'a>(ids: impl Iterator<Item = &'a String>) -> Vec<String> {
    let mut rooms = Vec::new();
    for id in ids {
        if !rooms.contains(id) {
            rooms.push(id.clone());
            if rooms.len() == 20 {
                break;
            }
        }
    }
    rooms
}

#[derive(Default)]
pub(super) struct History {
    rooms: Vec<String>,
    inherited: bool,
}

pub(super) async fn cached(client: &Client) -> Result<History> {
    let account = client.account();
    for (event, field) in [(EVENT, "recent_rooms"), (LEGACY, "rooms")] {
        if let Some(raw) = account.account_data_raw(event.into()).await?
            && let Some(entries) = raw.get_field::<Vec<String>>(field)?
        {
            return Ok(History { rooms:newest_first(entries.iter()), inherited:event == LEGACY });
        }
    }
    Ok(History { rooms:Vec::new(), inherited:true })
}

// Follow only reciprocal upgrade links to joined rooms.
fn replacement(client: &Client, id: &str) -> String {
    let mut current = RoomId::parse(id).ok().and_then(|id| client.get_room(&id));
    let mut seen = std::collections::HashSet::new();
    let mut latest = id.to_owned();
    while let Some(room) = current {
        if !seen.insert(room.room_id().to_owned()) {
            break;
        }
        latest = room.room_id().to_string();
        current = room
            .successor_room()
            .and_then(|next| client.get_room(&next.room_id))
            .filter(|next| {
                next.state() == RoomState::Joined
                    && next
                        .predecessor_room()
                        .is_some_and(|p| p.room_id == room.room_id())
            });
    }
    latest
}

async fn server_data(client: &Client) -> Result<Map<String, Value>> {
    Ok(client.account()
        .fetch_account_data(EVENT.into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default())
}

async fn publish(client: &Client, visits: &[String]) -> Result<Vec<String>> {
    let account = client.account();
    let mut data = server_data(client).await?;
    let previous: Vec<String> = match data.get("recent_rooms") {
        Some(entries) if !entries.is_null() => serde_json::from_value(entries.clone())?,
        _ => account
            .fetch_account_data(LEGACY.into())
            .await?
            .map(|raw| raw.get_field("rooms"))
            .transpose()?
            .flatten()
            .unwrap_or_default(),
    };
    let upgraded = visits
        .iter()
        .chain(&previous)
        .map(|id| replacement(client, id))
        .collect::<Vec<_>>();
    let rooms = newest_first(upgraded.iter());
    if data.get("recent_rooms") != Some(&json!(rooms)) {
        data.insert("recent_rooms".into(), json!(rooms));
        account
            .set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked())
            .await?;
    }
    Ok(rooms)
}

impl State {
    pub(super) fn visit_setting(&self) -> Value {
        let visits = &self.recently_viewed;
        json!({
            "type":"roomIds", "scopes":["account"], "default":[],
            "account":(!visits.inherited).then_some(&visits.rooms), "effective":self.viewed_rooms(),
            "locked":self.guest || !self.selection.pending_visits.is_empty(),
            "lockReason":"Sign in and wait for pending room visits to sync before editing.",
        })
    }

    pub fn viewed_rooms(&self) -> Vec<String> {
        newest_first(
            self.selection
                .pending_visits
                .iter()
                .chain(&self.recently_viewed.rooms),
        )
    }
}

impl Actor {
    pub(super) async fn replace_visits(&self, client: &Client, value: &str) -> Result<()> {
        ensure!(self.publishing_visits.is_none()
            && self.handle.state.read().unwrap().selection.pending_visits.is_empty(),
            "wait for pending room visits to sync");
        let rooms = (!value.is_empty()).then(|| crate::preferences::room_ids(value, 20)).transpose()?;
        let mut data = server_data(client).await?;
        if let Some(rooms) = rooms {
            data.insert("recent_rooms".into(), json!(rooms));
        } else {
            data.remove("recent_rooms");
        }
        client.account().set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked()).await?;
        Ok(())
    }

    pub(super) fn record_visit(&mut self, id: &str) -> Result<()> {
        let id = id.to_owned();
        self.handle.edit(|s| {
            s.selection.pending_visits =
                newest_first(std::iter::once(&id).chain(&s.selection.pending_visits));
        });
        self.save_selection()?;
        self.publish_visits();
        Ok(())
    }

    pub(super) fn publish_visits(&mut self) {
        let state = self.handle.state.read().unwrap();
        if self.publishing_visits.is_some()
            || state.guest
            || state.connection != "online"
            || state.selection.pending_visits.is_empty()
        {
            return;
        }
        let visits = state.selection.pending_visits.clone();
        let device = state.device.clone();
        let client = self.account.as_ref().unwrap().client.clone();
        let tx = self.handle.tx.clone();
        self.publishing_visits = Some(tokio::spawn(async move {
            let result = publish(&client, &visits).await;
            let _ = tx.send(Event::VisitsSaved(device, visits, result));
        }));
    }

    pub(super) fn visits_saved(
        &mut self,
        visits: Vec<String>,
        result: Result<Vec<String>>,
    ) -> Result<()> {
        self.publishing_visits = None;
        let rooms = result?;
        self.handle.edit(|s| {
            s.recently_viewed = History { rooms, inherited:false };
            // A new visit can arrive during the request. Replay the bounded list
            // against the server copy rather than losing a re-visit of the same room.
            if s.selection.pending_visits == visits {
                s.selection.pending_visits.clear();
            }
        });
        self.save_selection()?;
        self.publish_visits();
        Ok(())
    }
}

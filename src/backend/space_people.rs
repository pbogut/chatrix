use std::collections::{BTreeSet, HashSet};

use anyhow::{Context, Result, ensure};
use matrix_sdk::{Client, Room, RoomMemberships, RoomState, ruma::RoomId};
use serde::Serialize;
use serde_json::Value;

use super::{Actor, Event};

const KEY: &str = "Spaces.showPeopleInSpace";

#[derive(Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SpacePeople {
    pub enabled: bool,
    inherited: bool,
    dm_partners: BTreeSet<String>,
}

impl SpacePeople {
    pub(super) fn setting(space: Option<&Self>, fallback: bool) -> Value {
        serde_json::json!({
            "type":"boolean", "scopes":["personal"], "default":true, "global":fallback,
            "personal":space.filter(|s| !s.inherited).map(|s| s.enabled),
            "effective":space.map_or(fallback, |s| s.enabled),
            "locked":space.is_none(),
            "lockReason":"Open a joined space's timeline to edit its People preference.",
        })
    }

    pub(super) async fn read(
        room: &Room,
        default: bool,
        dm_partners: &HashSet<String>,
    ) -> Result<Self> {
        let value = room
            .account_data(crate::preferences::EVENT.into())
            .await?
            .map(|raw| raw.get_field::<Value>("content"))
            .transpose()?
            .flatten()
            .and_then(|content| content[KEY].as_bool());
        let members = room
            .client()
            .state_store()
            .get_user_ids(room.room_id(), RoomMemberships::ACTIVE)
            .await?;
        Ok(Self {
            enabled: value.unwrap_or(default),
            inherited: value.is_none(),
            dm_partners: members
                .into_iter()
                .filter(|id| dm_partners.contains(id.as_str()))
                .map(|id| id.to_string())
                .collect(),
        })
    }

    pub(super) async fn save(client: &Client, space: &str, enabled: Option<bool>) -> Result<()> {
        let room = client
            .get_room(&RoomId::parse(space)?)
            .context("unknown space")?;
        ensure!(
            room.state() == RoomState::Joined && room.is_space(),
            "join the space first"
        );
        let event = crate::preferences::EVENT;
        let mut settings = super::media_policy::room_account_content(&room, event).await?;
        if let Some(value) = enabled {
            settings.insert(KEY.into(), value.into());
        } else {
            settings.remove(KEY);
        }
        room.set_account_data_raw(
            event.into(),
            matrix_sdk::ruma::serde::Raw::new(&settings)?.cast_unchecked(),
        )
        .await?;
        Ok(())
    }
}

impl Actor {
    // Lazy-loaded sync may not include a DM partner who hasn't spoken in the space.
    // Fetch missing member lists off the command loop so switching spaces works offline.
    pub(super) fn load_space_members(&mut self, client: &Client) {
        if self
            .space_members
            .as_ref()
            .is_some_and(|task| !task.is_finished())
        {
            return;
        }
        let state = self.handle.state.read().unwrap();
        let Some(selected) = state.rooms.iter().find(|r| r.id == state.selection.space) else {
            return;
        };
        if state.connection != "online"
            || !selected.space_people.as_ref().is_some_and(|p| p.enabled)
        {
            return;
        }
        let spaces: std::collections::HashMap<_, _> = state
            .rooms
            .iter()
            .filter(|r| r.space)
            .map(|r| (r.id.as_str(), r))
            .collect();
        let mut pending = vec![selected];
        let mut seen = HashSet::new();
        let mut missing = Vec::new();
        while let Some(space) = pending.pop() {
            if !seen.insert(&space.id) {
                continue;
            }
            pending.extend(
                space
                    .children
                    .iter()
                    .filter_map(|id| spaces.get(id.as_str()).copied()),
            );
            if let Ok(id) = RoomId::parse(&space.id)
                && let Some(room) = client.get_room(&id)
                && !room.are_members_synced()
            {
                missing.push(room);
            }
        }
        if missing.is_empty() {
            return;
        }
        let device = state.device.clone();
        let tx = self.handle.tx.clone();
        self.space_members = Some(tokio::spawn(async move {
            let mut changed = false;
            for room in missing {
                changed |= room.sync_members().await.is_ok();
            }
            if changed {
                let _ = tx.send(Event::SpaceMembers(device));
            }
        }));
    }
}

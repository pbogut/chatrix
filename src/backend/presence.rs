use std::collections::HashMap;

use matrix_sdk::{
    RoomMemberships,
    ruma::{OwnedUserId, UserId, events::presence::PresenceEvent, serde::Raw},
};
use serde::Serialize;

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Presence {
    Online,
    Unavailable,
    Offline,
    Busy,
}

pub(super) async fn is_pair(room: &matrix_sdk::Room, peer: &UserId) -> bool {
    if peer == room.own_user_id() || room.joined_members_count() < 2 {
        return false;
    }
    if room.joined_members_count() > 2 && room.service_members().is_none() {
        return false;
    }
    room.human_member_ids_no_sync(RoomMemberships::JOIN)
        .await
        .is_ok_and(|ids| {
            ids.len() == 2
                && ids.iter().any(|id| id == peer)
                && ids.iter().any(|id| id == room.own_user_id())
        })
}

pub(super) type Updates = HashMap<OwnedUserId, Presence>;

pub(super) fn parse(events: Vec<Raw<PresenceEvent>>) -> Updates {
    events
        .into_iter()
        .filter_map(|raw| {
            let event = raw.deserialize().ok()?;
            let status = match event.content.presence.as_str() {
                "busy" | "org.matrix.msc3026.busy" => Presence::Busy,
                "online" => Presence::Online,
                _ if event.content.currently_active == Some(true) => Presence::Online,
                "unavailable" => Presence::Unavailable,
                "offline" => Presence::Offline,
                _ => return None,
            };
            Some((event.sender, status))
        })
        .collect()
}

pub(super) fn apply(rooms: &mut [super::Room], updates: Updates) {
    if updates.is_empty() {
        return;
    }
    for room in rooms {
        if let Some(value) = &mut room.dm_presence
            && let Some(peer) = &room.dm_partner
            && let Some(update) = updates.get(peer.as_str())
        {
            *value = *update;
        }
    }
}

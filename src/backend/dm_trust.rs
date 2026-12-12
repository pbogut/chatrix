use anyhow::Result;
use futures_util::{StreamExt, stream};
use matrix_sdk::{Client, Room, RoomMemberships, ruma::events::room::history_visibility::HistoryVisibility};
use serde::Serialize;

#[derive(Clone, Copy, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Trust {
    Verified,
    Untrusted,
}

// Keys may arrive after the sync that announced the device list change.
pub(super) async fn changes(client: &Client) -> stream::BoxStream<'static, ()> {
    let encryption = client.encryption();
    let (Ok(identities), Ok(devices)) = (
        encryption.user_identities_stream().await,
        encryption.devices_stream().await,
    ) else {
        return stream::empty().boxed();
    };
    stream::select(identities.map(|_| ()), devices.map(|_| ())).boxed()
}

pub(super) async fn read(room: &Room) -> Result<Option<Trust>> {
    if room.direct_targets_length() == 0 || !room.are_members_synced() {
        return Ok(None);
    }
    // Element includes invitees unless history starts when a member joins.
    let filter = if room.history_visibility_or_default() == HistoryVisibility::Joined {
        RoomMemberships::JOIN
    } else {
        RoomMemberships::ACTIVE
    };
    let members = room.members_no_sync(filter).await?;
    let client = room.client();
    let encryption = client.encryption();
    let mut verified = !members.is_empty();
    for member in &members {
        let user = member.user_id();
        if user == room.own_user_id() {
            if members.len() != 1 {
                continue;
            }
        } else {
            let identity = encryption.get_user_identity(user).await?;
            if identity.as_ref().is_some_and(|i| i.has_verification_violation()) {
                return Ok(Some(Trust::Untrusted));
            }
            if !identity.is_some_and(|i| i.is_verified()) {
                verified = false;
                continue;
            }
        }
        let devices = encryption.get_user_devices(user).await?;
        if devices.keys().next().is_none() || devices.devices().any(|d| !d.is_verified()) {
            return Ok(Some(Trust::Untrusted));
        }
    }
    Ok(verified.then_some(Trust::Verified))
}

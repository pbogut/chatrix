use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomMemberships, RoomState,
    ruma::{
        OwnedUserId, RoomId, RoomVersionId,
        api::client::{discovery::get_capabilities::v3::RoomVersionStability, room::upgrade_room},
        events::StateEventType,
        room::JoinRule,
    },
};
use serde_json::{Value, json};

use super::rooms::link_content;

async fn parent_links(room: &Room) -> Result<Vec<(Room, Value, bool)>> {
    let mut links = Vec::new();
    for parent in room
        .client()
        .joined_rooms()
        .into_iter()
        .filter(|r| r.is_space())
    {
        let content =
            link_content(&parent, StateEventType::SpaceChild, room.room_id().as_str()).await?;
        if content["via"].as_array().is_some_and(|via| !via.is_empty()) {
            let editable = parent
                .power_levels_or_default()
                .await
                .user_can_send_state(parent.own_user_id(), StateEventType::SpaceChild);
            links.push((parent, content, editable));
        }
    }
    Ok(links)
}

async fn replace_space_links(room: &Room, replacement: &RoomId) -> Result<()> {
    let mut failures = Vec::new();
    for (parent, mut old, editable) in parent_links(room).await? {
        if !editable {
            continue;
        }
        let result = async {
            let new =
                link_content(&parent, StateEventType::SpaceChild, replacement.as_str()).await?;
            if !new["via"].as_array().is_some_and(|via| !via.is_empty()) {
                old["via"] = json!([room.own_user_id().server_name()]);
                parent
                    .send_state_event_raw("m.space.child", replacement.as_str(), old)
                    .await?;
            }
            parent
                .send_state_event_raw("m.space.child", room.room_id().as_str(), json!({}))
                .await?;
            Ok::<(), anyhow::Error>(())
        }
        .await;
        if let Err(e) = result {
            failures.push(format!("{}: {e}", parent.room_id()));
        }
    }
    ensure!(failures.is_empty(), "{}", failures.join("; "));
    Ok(())
}

async fn invite_to_replacement(
    room: &Room,
    replacement: &RoomId,
    users: &[OwnedUserId],
) -> Result<()> {
    let client = room.client();
    let next = tokio::time::timeout(
        std::time::Duration::from_secs(30),
        client.await_room_remote_echo(replacement),
    )
    .await
    .context("the replacement room has not synced yet")?;
    let mut failures = Vec::new();
    for user in users {
        if let Err(error) = next.invite_user_by_id(user).await {
            failures.push(format!("{user}: {error}"));
        }
    }
    ensure!(failures.is_empty(), "{}", failures.join("; "));
    Ok(())
}

pub(super) async fn version_page(
    room: &Room,
    action: &str,
    target: &str,
    invite: bool,
    required_version: Option<RoomVersionId>,
    creators: &[OwnedUserId],
) -> Result<Value> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to manage its version"
    );
    let client = room.client();
    let create = room
        .create_content()
        .context("still waiting for room state")?;
    let versions = client.homeserver_capabilities().room_versions().await?;
    let recommended = required_version.is_some()
        || (create.room_version != versions.default
            && versions.available.get(&create.room_version) != Some(&RoomVersionStability::Stable));
    let next_version = required_version.as_ref().unwrap_or(&versions.default);
    ensure!(
        required_version.is_none() || versions.available.contains_key(next_version),
        "your server does not offer room version {next_version}"
    );
    let can_upgrade = room
        .power_levels_or_default()
        .await
        .user_can_send_state(room.own_user_id(), StateEventType::RoomTombstone);
    let mut successor = room.successor_room().map(|r| r.room_id);
    if matches!(action, "reviewCommand" | "upgradeCommand") {
        ensure!(can_upgrade, "your role cannot upgrade this room");
        ensure!(successor.is_none(), "this room already has a replacement");
        ensure!(creators.is_empty() || next_version.rules().is_some_and(|r| r.authorization.additional_room_creators),
            "room version {next_version} does not support additional creators");
    }
    let offer_invites = matches!(
        room.join_rule().unwrap_or(JoinRule::Invite),
        JoinRule::Invite | JoinRule::Knock
    );
    let mut invite_error = None;
    let cannot_relink = action == "reviewAccess"
        && target == "restricted"
        && parent_links(room)
            .await?
            .iter()
            .any(|(_, _, editable)| !editable);
    let upgrading = matches!(action, "upgrade" | "upgradeAccess" | "upgradeCommand");
    if upgrading {
        ensure!(
            recommended && can_upgrade && successor.is_none(),
            "this room cannot be upgraded"
        );
        ensure!(
            required_version.is_some() || target == next_version.as_str(),
            "the recommended version changed; reopen Advanced"
        );
        let invitees: Vec<_> = if invite && offer_invites {
            room.members(RoomMemberships::JOIN | RoomMemberships::INVITE)
                .await?
                .into_iter()
                .map(|m| m.user_id().to_owned())
                .filter(|id| id != room.own_user_id())
                .collect()
        } else {
            Vec::new()
        };
        let mut request =
            upgrade_room::v3::Request::new(room.room_id().to_owned(), next_version.clone());
        request.additional_creators = creators.to_vec();
        let next = client.send(request).await?.replacement_room;
        if !invitees.is_empty() {
            invite_error = invite_to_replacement(room, &next, &invitees)
                .await
                .err()
                .map(|e| e.to_string());
        }
        successor = Some(next);
    }
    let mut link_error = None;
    if upgrading || action == "relink" {
        let next = successor.as_deref().context("no replacement room")?;
        link_error = replace_space_links(room, next)
            .await
            .err()
            .map(|e| e.to_string());
    }
    let predecessor = create.predecessor.map(|previous| {
        // Older room versions include a tombstone event ID. A space opens
        // its child list; a replacement chat can jump back to that event.
        #[allow(deprecated)]
        if !room.is_space()
            && let Some(event) = previous.event_id
        {
            previous.room_id.matrix_to_event_uri(event)
        } else {
            previous.room_id.matrix_to_uri()
        }
    });
    Ok(json!({
        "id":room.room_id(), "version":create.room_version, "federated":create.federate,
        "target":next_version, "recommended":recommended, "canUpgrade":can_upgrade,
        "offerInvites":offer_invites, "inviteError":invite_error,
        "cannotRelink":cannot_relink,
        "predecessor":predecessor.map(|link| link.to_string()), "successor":successor, "linkError":link_error
    }))
}

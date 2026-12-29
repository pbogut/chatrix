use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomState,
    ruma::{
        OwnedUserId, RoomId, RoomVersionId,
        api::{
            client::{
                discovery::get_capabilities::v3::{self as capabilities, RoomVersionStability},
                membership::get_member_events,
                room::upgrade_room,
                state::get_state_event_for_key,
            },
            error::ErrorKind,
        },
        events::{
            StateEventType,
            room::{member::MembershipState, tombstone::PossiblyRedactedRoomTombstoneEventContent},
        },
        room::JoinRule,
    },
};
use serde_json::{Value, json};

use super::rooms::link_content;

fn once(room: &Room) -> matrix_sdk::config::RequestConfig {
    room.client()
        .request_config()
        .disable_retry()
        .disable_retry_after_refresh()
}

async fn current_state<T: serde::de::DeserializeOwned>(
    room: &Room,
    kind: StateEventType,
    key: &str,
) -> Result<Option<T>> {
    let request =
        get_state_event_for_key::v3::Request::new(room.room_id().to_owned(), kind, key.to_owned());
    match room.client().send(request).await {
        Ok(response) => Ok(Some(response.into_content().deserialize_as_unchecked()?)),
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => Ok(None),
        Err(e) => Err(e.into()),
    }
}

fn linked(content: &Value) -> bool {
    content["via"].as_array().is_some_and(|via| !via.is_empty())
}

async fn parent_links(room: &Room) -> Result<Vec<Room>> {
    let mut links = Vec::new();
    for parent in room
        .client()
        .joined_rooms()
        .into_iter()
        .filter(|r| r.is_space())
    {
        let content =
            link_content(&parent, StateEventType::SpaceChild, room.room_id().as_str()).await?;
        if linked(&content) {
            links.push(parent);
        }
    }
    Ok(links)
}

async fn can_link(parent: &Room) -> Result<bool> {
    let (_, power) = super::roles::read_levels(parent).await?;
    Ok(power.user_can_send_state(parent.own_user_id(), StateEventType::SpaceChild))
}

async fn replace_space_links(room: &Room, replacement: &RoomId, retry: bool) -> Result<()> {
    let mut failures = Vec::new();
    for parent in parent_links(room).await? {
        let result = async {
            // A retry can precede sync of the first successful link write.
            let child = |id| current_state::<Value>(&parent, StateEventType::SpaceChild, id);
            let mut old = child(room.room_id().as_str()).await?.unwrap_or_default();
            if !linked(&old) {
                return Ok(());
            }
            if !can_link(&parent).await? {
                ensure!(!retry, "you cannot update this space");
                return Ok(());
            }
            let new = child(replacement.as_str()).await?.unwrap_or_default();
            // Invitations can take long enough for the upgrade to be withdrawn.
            // A new room's creation event may not have reached sync yet.
            let create = get_state_event_for_key::v3::Request::new(
                replacement.to_owned(),
                StateEventType::RoomCreate,
                String::new(),
            );
            let create: Value = room
                .client()
                .send(create)
                .await?
                .into_content()
                .deserialize_as_unchecked()?;
            ensure!(
                create["predecessor"]["room_id"] == room.room_id().as_str(),
                "replacement predecessor changed"
            );
            check_replacement(room, replacement).await?;
            let once = once(&parent);
            if !linked(&new) {
                old["via"] = json!([room.own_user_id().server_name()]);
                parent
                    .send_state_event_raw("m.space.child", replacement.as_str(), old)
                    .with_request_config(once)
                    .await?;
                check_replacement(room, replacement).await?;
            }
            parent
                .send_state_event_raw("m.space.child", room.room_id().as_str(), json!({}))
                .with_request_config(once)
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
        if let Err(error) = next
            .invite_user_by_id_with_config(user, None, Some(once(&next)))
            .await
        {
            failures.push(format!("{user}: {error}"));
        }
    }
    ensure!(failures.is_empty(), "{}", failures.join("; "));
    Ok(())
}

async fn check_replacement(room: &Room, expected: &RoomId) -> Result<()> {
    let event = current_state::<PossiblyRedactedRoomTombstoneEventContent>(
        room,
        StateEventType::RoomTombstone,
        "",
    )
    .await?;
    ensure!(
        room.state() == RoomState::Joined
            && expected != room.room_id()
            && event.and_then(|e| e.replacement_room).as_deref() == Some(expected),
        "room replacement changed"
    );
    Ok(())
}

pub(super) async fn open_replacement(room: &Room, expected: &RoomId) -> Result<Room> {
    check_replacement(room, expected).await?;
    let client = room.client();
    if let Some(joined) = client
        .get_room(expected)
        .filter(|r| r.state() == RoomState::Joined)
    {
        return Ok(joined);
    }
    Ok(client
        .join_room_by_id_with_config(expected, Some(once(room)))
        .await?)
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
    if action == "permission" {
        let (_, power) = super::roles::read_levels(room).await?;
        return Ok(json!(power.user_can_send_state(
            room.own_user_id(),
            StateEventType::RoomTombstone
        )));
    }
    let client = room.client();
    let create = room
        .create_content()
        .context("still waiting for room state")?;
    let upgrading = matches!(action, "upgrade" | "upgradeAccess" | "upgradeCommand");
    let versions = if action == "refresh" || upgrading {
        // The SDK cache shares in-flight refresh failures across visits.
        client
            .send(capabilities::Request::new())
            .await?
            .capabilities
            .room_versions
    } else {
        client.homeserver_capabilities().room_versions().await?
    };
    let recommended = required_version.is_some()
        || (create.room_version != versions.default
            && versions.available.get(&create.room_version) != Some(&RoomVersionStability::Stable));
    let next_version = required_version.as_ref().unwrap_or(&versions.default);
    ensure!(
        required_version.is_none() || versions.available.contains_key(next_version),
        "your server does not offer room version {next_version}"
    );
    let live = action == "refresh" || upgrading || action == "relink";
    let join = if live {
        super::rooms::current_join_rule(room).await?
    } else {
        room.join_rule().unwrap_or(JoinRule::Invite)
    };
    let offer_invites = matches!(join, JoinRule::Invite | JoinRule::Knock);
    let mut invitees = Vec::new();
    if upgrading && invite && offer_invites {
        // A cached member list can still include withdrawn invitations.
        let request = get_member_events::v3::Request::new(room.room_id().to_owned());
        for raw in client.send(request).await?.chunk {
            let event = raw.deserialize()?;
            if matches!(
                event.membership(),
                MembershipState::Join | MembershipState::Invite
            ) && event.state_key() != room.own_user_id()
            {
                invitees.push(event.state_key().to_owned());
            }
        }
    }
    // Check after the potentially slow member lookup, including while the
    // sync containing a revocation or replacement is still in flight.
    if upgrading {
        // A former member can still read powers and the tombstone.
        super::membership::check_current(room, room.own_user_id(), &MembershipState::Join).await?;
    }
    let (power, tombstone) = if live {
        let (_, power) = super::roles::read_levels(room).await?;
        (
            power,
            current_state::<PossiblyRedactedRoomTombstoneEventContent>(
                room,
                StateEventType::RoomTombstone,
                "",
            )
            .await?,
        )
    } else {
        (
            room.power_levels_or_default().await,
            room.tombstone_content(),
        )
    };
    let tombstoned = tombstone.is_some() || room.is_tombstoned();
    let can_upgrade =
        !tombstoned && power.user_can_send_state(room.own_user_id(), StateEventType::RoomTombstone);
    let mut successor = tombstone
        .and_then(|t| t.replacement_room)
        .filter(|id| id != room.room_id());
    if matches!(action, "reviewCommand" | "upgradeCommand") {
        ensure!(can_upgrade, "your role cannot upgrade this room");
        ensure!(successor.is_none(), "this room already has a replacement");
        ensure!(
            creators.is_empty()
                || next_version
                    .rules()
                    .is_some_and(|r| r.authorization.additional_room_creators),
            "room version {next_version} does not support additional creators"
        );
    }
    let mut invite_error = None;
    let mut cannot_relink = false;
    if action == "reviewAccess" && target == "restricted" {
        for parent in parent_links(room).await? {
            if !can_link(&parent).await? {
                cannot_relink = true;
                break;
            }
        }
    }
    if upgrading {
        ensure!(
            action != "upgradeAccess"
                || power.user_can_send_state(room.own_user_id(), StateEventType::RoomJoinRules),
            "your role cannot change the join rule"
        );
        ensure!(
            recommended && can_upgrade && successor.is_none(),
            "this room cannot be upgraded"
        );
        ensure!(
            required_version.is_some() || target == next_version.as_str(),
            "the recommended version changed; select Refresh information in Advanced"
        );
        let mut request =
            upgrade_room::v3::Request::new(room.room_id().to_owned(), next_version.clone());
        request.additional_creators = creators.to_vec();
        let next = client
            .send(request)
            .with_request_config(once(room))
            .await?
            .replacement_room;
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
        if action == "relink" {
            ensure!(
                next.as_str() == target
                    && super::room_access::joined_replacement(room, next).is_some(),
                "open the matching replacement before updating space links"
            );
        }
        link_error = replace_space_links(room, next, action == "relink")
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
        "target":next_version, "recommended":recommended, "canUpgrade":can_upgrade, "tombstoned":tombstoned,
        "offerInvites":offer_invites, "inviteError":invite_error,
        "cannotRelink":cannot_relink,
        "predecessor":predecessor.map(|link| link.to_string()), "successor":successor, "linkError":link_error
    }))
}

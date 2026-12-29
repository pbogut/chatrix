use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomState,
    ruma::{
        SpaceChildOrder,
        api::{client::state::get_state_event_for_key::v3 as state, error::ErrorKind},
        events::{
            StateEventType, room::member::MembershipState, space::child::SpaceChildEventContent,
        },
    },
};
use serde::Deserialize;
use serde_json::{Value, json};

use super::{membership, roles};

impl super::Backend {
    pub fn child_event(&self, parent: &str, child: &str) -> String {
        let state = self.state.read().unwrap();
        state
            .rooms
            .iter()
            .find(|r| r.id == parent)
            .and_then(|r| r.child_links.get(child))
            .map(|link| link.event_id.clone())
            .unwrap_or_default()
    }
}

fn linked(kind: &StateEventType, content: &Value) -> bool {
    if kind == &StateEventType::SpaceChild {
        return SpaceChildEventContent::deserialize(content).is_ok_and(|link| !link.via.is_empty());
    }
    content["via"].as_array().is_some_and(|v| !v.is_empty())
}

// A blank input can only clear an order the form actually displayed.
// Keep explicit empty keys and values ignored by Ruma on an unchanged retry.
pub(super) fn has_visible_order(content: &Value) -> bool {
    content["order"]
        .as_str()
        .is_some_and(|s| !s.is_empty() && SpaceChildOrder::parse(s).is_ok())
}

/// Read the full state event so an edit cannot replace another device's link,
/// even if its display fields look identical.
pub(super) async fn current(
    room: &Room,
    kind: StateEventType,
    key: &str,
) -> Result<Option<(String, Value)>> {
    let mut request = state::Request::new(room.room_id().to_owned(), kind.clone(), key.to_owned());
    request.format = state::StateEventFormat::Event;
    let event = match room.client().send(request).await {
        Ok(response) => response.into_event(),
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => return Ok(None),
        Err(e) => return Err(e.into()),
    };
    let content: Value = event.get_field("content")?.context("missing space link")?;
    if !linked(&kind, &content) {
        return Ok(None);
    }
    let id = event
        .get_field("event_id")?
        .context("missing space link ID")?;
    Ok(Some((id, content)))
}

async fn may_write(room: &Room, kind: StateEventType) -> Result<bool> {
    let user = room.own_user_id();
    membership::check_current(room, user, &MembershipState::Join).await?;
    let (_, levels) = roles::read_levels(room).await?;
    Ok(levels.user_can_send_state(user, kind))
}

pub(super) async fn check_manager(space: &Room) -> Result<()> {
    ensure!(
        may_write(space, StateEventType::SpaceChild).await?,
        "your role cannot change this space's children"
    );
    Ok(())
}

// Routing and authorization can take long enough for a different link to
// arrive. Never retry a PUT without repeating the checks.
pub(super) async fn write(
    room: &Room,
    kind: StateEventType,
    key: &str,
    expected: &str,
    content: Value,
    require_joined: Option<&Room>,
) -> Result<String> {
    let latest = current(room, kind.clone(), key).await?;
    ensure!(
        latest.as_ref().map_or("", |(id, _)| id) == expected,
        "space link changed; review the link again"
    );
    // Synapse authorizes the target room only. A member can still read
    // historical state in the other room after being kicked.
    if let Some(other) = require_joined {
        membership::check_current(other, other.own_user_id(), &MembershipState::Join).await?;
        ensure!(other.state() == RoomState::Joined, "membership changed");
    }
    // Retry just the backlink when the forward PUT already succeeded.
    if kind == StateEventType::SpaceChild
        && let Some((id, previous)) = latest
        && content.get("via").is_some()
        && previous["suggested"].as_bool().unwrap_or(false) == content["suggested"]
        && previous["order"] == content["order"]
    {
        return Ok(id);
    }
    let once = room
        .client()
        .request_config()
        .disable_retry()
        .disable_retry_after_refresh();
    let response = room
        .send_state_event_raw(&kind.to_string(), key, content)
        .with_request_config(once)
        .await?;
    Ok(response.event_id.to_string())
}

/// The space write has already succeeded. Only maintain the backlink for
/// joined children where this account can independently change m.space.parent.
pub(super) async fn update_parent(space: &Room, room: &Room, child: Option<&str>) -> Result<()> {
    if room.state() != RoomState::Joined {
        return Ok(());
    }
    let key = space.room_id().as_str();
    let attach = child.is_some();
    let previous = current(room, StateEventType::SpaceParent, key).await?;
    if previous.is_some() == attach {
        return Ok(());
    }
    let content = if attach {
        let via = space
            .route()
            .await
            .context("find routing servers for parent space")?;
        ensure!(
            !via.is_empty(),
            "no routing server available for parent space"
        );
        json!({"via": via})
    } else {
        json!({})
    };
    if may_write(room, StateEventType::SpaceParent).await? {
        let forward = current(space, StateEventType::SpaceChild, room.room_id().as_str()).await?;
        ensure!(
            forward.as_ref().map(|(id, _)| id.as_str()) == child,
            "space child changed during parent update"
        );
        let expected = previous.as_ref().map_or("", |(id, _)| id.as_str());
        write(
            room,
            StateEventType::SpaceParent,
            key,
            expected,
            content,
            Some(space),
        )
        .await?;
    }
    Ok(())
}

#[test]
fn blank_order_only_clears_a_displayed_key() {
    for order in [json!(""), json!(42), json!("A".repeat(51)), json!("\n")] {
        assert!(!has_visible_order(&json!({"order":order})));
    }
    assert!(!has_visible_order(&json!({})));
    assert!(has_visible_order(&json!({"order":"A".repeat(50)})));
}

#[test]
fn malformed_children_are_absent_just_as_in_the_room_list() {
    let child = StateEventType::SpaceChild;
    for content in [json!({}), json!({"via":[]}), json!({"via":[42]})] {
        assert!(!linked(&child, &content));
    }
    assert!(linked(&child, &json!({"via":["chatrix.test"]})));
}

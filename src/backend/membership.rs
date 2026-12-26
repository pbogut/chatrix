use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, Room, RoomMemberships, RoomState,
    ruma::{
        EventId, RoomId, UserId,
        api::client::{membership::kick_user, state::get_state_event_for_key},
        events::{
            AnyStateEventContent, StateEventType,
            room::member::{MembershipState, RoomMemberEventContent},
        },
        room::JoinRule,
        serde::Raw,
    },
};
use serde_json::{Value, json};

pub(super) async fn review(room: &Room, banned: bool, handle: &super::Backend) -> Result<Value> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to view membership"
    );
    if !banned {
        ensure!(
            handle.ask_to_join_enabled
                && !room.is_space()
                && room.join_rule() == Some(JoinRule::Knock),
            "join requests are unavailable"
        );
    }
    let powers = room.power_levels_or_default().await;
    let own = room.own_user_id();
    let filter = if banned {
        RoomMemberships::BAN
    } else {
        RoomMemberships::KNOCK
    };
    let members = room.members(filter).await?;
    let (dark, zone, language, pending) = {
        let state = handle.state.read().unwrap();
        let dark = state.appearance.dark(
            state.system_dark,
            &state.preferences,
            &state.setting_defaults,
        );
        let language = state.window_settings.language(state.configured_language());
        (
            dark,
            state.appearance.timezone(),
            language,
            state.pending_knocks.clone(),
        )
    };
    let now = chrono::Utc::now();
    let mut rows = Vec::new();
    for m in members {
        let id = m.user_id();
        let event = m.event();
        let mut row = json!({
            "id":id, "name":m.name(), "sender":event.sender(), "reason":event.reason(), "event":event.event_id(),
            "avatar":handle.media.avatar(m.avatar_url().map(ToOwned::to_owned)), "timestamp":event.origin_server_ts(),
        });
        if banned {
            row["unban"] = json!(powers.user_can_unban_user(own, id));
            row["targetHasLowerPower"] = json!(powers.for_user(id) < powers.for_user(own));
        } else {
            row["time"] = json!(event.origin_server_ts().and_then(|ts| {
                crate::timezone::request_time(u64::from(ts.0) as i64, now, zone, language)
            }));
            let event = event.event_id().context("missing request event ID")?;
            row["fallback"] = crate::appearance::avatar_fallback(id.as_str(), m.name(), dark);
            row["pending"] = json!(pending.contains_key(event.as_str()));
            row["approve"] = json!(powers.user_can_invite(own));
            row["deny"] = json!(powers.user_can_kick_user(own, id));
        }
        rows.push(row);
    }
    Ok(Value::Array(rows))
}

pub(super) async fn respond(
    handle: &super::Backend,
    client: Option<Client>,
    room: String,
    user: String,
    event: String,
    action: String,
) -> Result<Value> {
    let client = client.context("sign in first")?;
    let room = client
        .get_room(&RoomId::parse(room)?)
        .context("room not found")?;
    let device = client.device_id().context("session changed")?.as_str();
    ensure!(
        handle.ask_to_join_enabled && !room.is_space(),
        "join requests are unavailable"
    );
    // The settings view can be destroyed and reopened before the POST finishes.
    let active = |s: &super::State| s.device == device && s.user == room.own_user_id().as_str();
    let mut started = false;
    handle.edit(|state| {
        if active(state)
            && let std::collections::hash_map::Entry::Vacant(slot) =
                state.pending_knocks.entry(event.clone())
        {
            slot.insert(None);
            started = true;
            state.room_state_revision += 1;
        }
    });
    ensure!(started, "request already pending or session changed");
    let result = decide(handle, &room, &user, &event, &action).await;
    handle.edit(|state| {
        if active(state) {
            if result.is_ok() {
                state
                    .pending_knocks
                    .insert(event, Some(std::time::Instant::now()));
            } else {
                state.pending_knocks.remove(&event);
            }
            state.room_state_revision += 1;
        }
    });
    result.map(|()| Value::Null)
}

pub(super) async fn decide(
    handle: &super::Backend,
    room: &Room,
    user: &str,
    event: &str,
    action: &str,
) -> Result<()> {
    let user = UserId::parse(user)?;
    let event = EventId::parse(event)?;
    let member = room
        .get_member(&user)
        .await?
        .context("request no longer exists")?;
    ensure!(
        room.state() == RoomState::Joined && member.event().event_id() == Some(event.as_ref()),
        "membership changed; review the current request"
    );
    let own = room.own_user_id();
    check_current(room, own, &MembershipState::Join).await?;
    let (_, power) = super::roles::read_levels(room).await?;
    // Synapse can still accept an invite after knocking has been turned off.
    // Check the rule after the reviewer's membership and power, but leave the
    // requester's event last: a stale kick could remove a newly joined member.
    if action != "unban" {
        ensure!(
            super::rooms::current_join_rule(room).await? == JoinRule::Knock,
            "join rule changed; review the room settings"
        );
    }
    // A leave followed by another knock or ban can look identical in a content-only
    // lookup. Verify the event reviewed in settings immediately before acting.
    let mut request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomMember,
        user.to_string(),
    );
    request.format = get_state_event_for_key::v3::StateEventFormat::Event;
    let current = room.client().send(request).await?.into_event();
    ensure!(
        current.get_field::<String>("event_id")?.as_deref() == Some(event.as_str())
            && current.get_field::<String>("state_key")?.as_deref() == Some(user.as_str())
            && current
                .get_field::<RoomMemberEventContent>("content")?
                .is_some_and(|content| {
                    &content.membership == member.membership()
                        && content.reason.as_deref() == member.event().reason()
                }),
        "membership changed; review the current request"
    );
    if action != "unban" {
        ensure!(
            room.join_rule() == Some(JoinRule::Knock),
            "join rule changed; review the room settings"
        );
    }
    {
        let state = handle.state.read().unwrap();
        ensure!(
            state.user == own.as_str()
                && room
                    .client()
                    .device_id()
                    .is_some_and(|d| d.as_str() == state.device),
            "session changed"
        );
    }
    // A retry must pass the same checks again. Neither endpoint accepts the
    // event ID, and the SDK's convenience methods retry transient failures.
    let client = room.client();
    let once = client
        .request_config()
        .disable_retry()
        .disable_retry_after_refresh();
    match (action, member.membership()) {
        ("approve", MembershipState::Knock) if power.user_can_invite(own) => {
            room.invite_user_by_id_with_config(&user, None, Some(once))
                .await?;
        }
        ("deny", MembershipState::Knock) if power.user_can_kick_user(own, &user) => {
            client
                .send(kick_user::v3::Request::new(room.room_id().to_owned(), user))
                .with_request_config(once)
                .await?;
        }
        ("unban", MembershipState::Ban) if power.user_can_unban_user(own, &user) => {
            room.unban_user(&user, None).await?
        }
        _ => anyhow::bail!("this membership or your role does not permit that action"),
    };
    Ok(())
}

// Sync may still show a pending request or invitation after the person joins.
pub(super) async fn check_current(
    room: &Room,
    user: &UserId,
    expected: &MembershipState,
) -> Result<Raw<AnyStateEventContent>> {
    let request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomMember,
        user.to_string(),
    );
    let current = room.client().send(request).await?.into_content();
    ensure!(
        current.get_field::<MembershipState>("membership")?.as_ref() == Some(expected),
        "membership changed; review the current request"
    );
    Ok(current)
}

use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomMemberships, RoomState,
    ruma::{
        EventId, UserId,
        api::client::state::get_state_event_for_key,
        events::{AnyStateEventContent, StateEventType, room::member::MembershipState},
        serde::Raw,
    },
};
use serde_json::{Value, json};

pub(super) async fn review(
    room: &Room,
    banned: bool,
    media: &crate::media::Media,
) -> Result<Value> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to view membership"
    );
    let powers = room.power_levels_or_default().await;
    let own = room.own_user_id();
    let filter = if banned {
        RoomMemberships::BAN
    } else {
        RoomMemberships::KNOCK
    };
    let mut rows = Vec::new();
    for m in room.members(filter).await? {
        let id = m.user_id();
        let event = m.event();
        rows.push(json!({"id":id,"name":m.name(),"sender":event.sender(),"reason":event.reason(),"event":event.event_id(),
            "avatar":media.avatar(m.avatar_url().map(ToOwned::to_owned)), "timestamp":event.origin_server_ts(),
            "approve":!banned && powers.user_can_invite(own),"deny":!banned && powers.user_can_kick_user(own,id),
            "unban":banned && powers.user_can_unban_user(own,id)}));
    }
    Ok(json!(rows))
}

pub(super) async fn decide(room: &Room, user: &str, event: &str, action: &str) -> Result<()> {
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
    check_current(room, &user, member.membership()).await?;
    let power = room.power_levels_or_default().await;
    let own = room.own_user_id();
    match (action, member.membership()) {
        ("approve", MembershipState::Knock) if power.user_can_invite(own) => {
            room.invite_user_by_id(&user).await?
        }
        ("deny", MembershipState::Knock) if power.user_can_kick_user(own, &user) => {
            room.kick_user(&user, None).await?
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

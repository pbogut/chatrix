use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomMemberships, RoomState,
    ruma::{
        Int, UserId,
        api::client::state::get_state_event_for_key,
        events::{
            StateEventType,
            room::power_levels::{RoomPowerLevels, RoomPowerLevelsEventContent, UserPowerLevel},
        },
    },
};
use serde_json::{Value, json};
use std::collections::BTreeMap;

fn number(level: UserPowerLevel) -> Option<Int> {
    match level {
        UserPowerLevel::Int(n) => Some(n),
        _ => None,
    }
}

pub(super) async fn member_roles(room: &Room, change: Option<(String, i64)>) -> Result<Value> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to view its roles"
    );
    let own = room.own_user_id();
    let request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomPowerLevels,
        String::new(),
    );
    let mut content: Value = room
        .client()
        .send(request)
        .await?
        .into_content()
        .deserialize_as_unchecked()?;
    let event: RoomPowerLevelsEventContent = serde_json::from_value(content.clone())?;
    let mut levels = RoomPowerLevels::new(
        event.into(),
        &room
            .clone_info()
            .room_version_rules_or_default()
            .authorization,
        room.creators().unwrap_or_default(),
    );
    let current = levels.for_user(own);
    if let Some((id, value)) = change {
        let target = UserId::parse(id)?;
        let value = Int::try_from(value)?;
        ensure!(
            levels.user_can_change_user_power_level(own, &target) && current >= value,
            "your role does not permit this change"
        );
        ensure!(
            levels.users.contains_key(&target)
                || room
                    .get_member(&target)
                    .await?
                    .is_some_and(|m| *m.membership()
                        == matrix_sdk::ruma::events::room::member::MembershipState::Join),
            "choose a room member"
        );
        // A typed reserialization would drop homeserver-specific fields.
        let users = content
            .as_object_mut()
            .context("invalid power levels")?
            .entry("users")
            .or_insert_with(|| json!({}));
        users
            .as_object_mut()
            .context("invalid user levels")?
            .insert(target.to_string(), json!(value));
        room.send_state_event_raw("m.room.power_levels", "", content)
            .await?;
        levels.users.insert(target, value);
    }
    let mut names = BTreeMap::new();
    for user in levels.users.keys() {
        names.insert(user.clone(), user.localpart().to_owned());
    }
    for member in room.members(RoomMemberships::JOIN).await? {
        names.insert(member.user_id().to_owned(), member.name().to_owned());
    }
    let users = names
        .into_iter()
        .map(|(id, name)| {
            json!({
                "id":id, "name":name, "level":number(levels.for_user(&id)),
                "editable":levels.user_can_change_user_power_level(own, &id)
            })
        })
        .collect::<Vec<_>>();
    Ok(json!({"users":users, "defaultLevel":levels.users_default, "maximum":number(current)}))
}

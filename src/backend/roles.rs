use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomMemberships, RoomState,
    ruma::{
        Int, UserId,
        api::{client::state::get_state_event_for_key, error::ErrorKind},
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

const CALL: &str = "org.matrix.msc3401.call";
const CALL_MEMBER: &str = "org.matrix.msc3401.call.member";

fn call_member_level(levels: &RoomPowerLevels) -> Int {
    levels
        .events
        .get(&"m.room.message".into())
        .copied()
        .unwrap_or(levels.users_default)
}

pub(super) fn calls_enabled(levels: &RoomPowerLevels) -> bool {
    levels.events.get(&CALL_MEMBER.into()) == Some(&call_member_level(levels))
}

pub(super) async fn set_calls(room: &Room, enable: bool) -> Result<()> {
    let (mut raw, levels) = read_levels(room).await?;
    let user = room.own_user_id();
    ensure!(
        levels.user_can_send_state(user, StateEventType::RoomPowerLevels),
        "your role cannot change call permissions"
    );
    let (call, member) = if enable {
        let member = call_member_level(&levels);
        let public =
            room.join_rule() == Some(matrix_sdk::ruma::events::room::join_rules::JoinRule::Public);
        (if public { levels.kick } else { member }, member)
    } else {
        let admin = raw["events"]["m.room.power_levels"]
            .as_i64()
            .or_else(|| raw["state_default"].as_i64())
            .unwrap_or(100);
        let level = Int::try_from(admin)?;
        (level, level)
    };
    raw["events"][CALL] = json!(call);
    raw["events"][CALL_MEMBER] = json!(member);
    room.send_state_event_raw("m.room.power_levels", "", raw)
        .await?;
    Ok(())
}

pub(super) async fn read_levels(room: &Room) -> Result<(Value, RoomPowerLevels)> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to view its roles"
    );
    let request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomPowerLevels,
        String::new(),
    );
    let content: Value = match room.client().send(request).await {
        Ok(r) => r.into_content().deserialize_as_unchecked()?,
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => {
            let initial = room.power_levels_or_default().await;
            serde_json::to_value(RoomPowerLevelsEventContent::try_from(initial)?)?
        }
        Err(e) => return Err(e.into()),
    };
    let event: RoomPowerLevelsEventContent = serde_json::from_value(content.clone())?;
    let levels = RoomPowerLevels::new(
        event.into(),
        &room
            .clone_info()
            .room_version_rules_or_default()
            .authorization,
        room.creators().unwrap_or_default(),
    );
    Ok((content, levels))
}

pub enum RoleChange {
    Member(String, i64),
    AddPrivileged(Vec<String>, i64),
}

fn check_member_level(levels: &RoomPowerLevels, own: &UserId, target: &UserId, value: Int) -> Result<()> {
    ensure!(
        levels.user_can_change_user_power_level(own, target) && levels.for_user(own) >= value,
        "your role does not permit changing {target} to this level"
    );
    Ok(())
}

#[derive(Clone, Copy, PartialEq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProfilePower {
    level: Option<Int>,
    default_level: Int,
    message_level: Option<Int>,
    maximum: Option<Int>,
    pub editable: bool,
}

impl ProfilePower {
    pub fn new(levels: &RoomPowerLevels, own: &UserId, target: &UserId, message_level: Option<Int>) -> Self {
        let level = number(levels.for_user(target));
        Self {
            level,
            default_level: levels.users_default,
            message_level,
            maximum: number(levels.for_user(own)),
            editable: level.is_some() && levels.user_can_change_user_power_level(own, target),
        }
    }

    pub fn message_level(room: &Room, levels: &RoomPowerLevels) -> Option<Int> {
        (!room.is_space() && !room.is_tombstoned()).then(|| super::room_access::message_level(room, levels))
    }

    pub async fn change(self, room: &Room, target: &UserId, value: i64) -> Result<()> {
        let value = Int::try_from(value)?;
        super::membership::check_current(room, target, &matrix_sdk::ruma::events::room::member::MembershipState::Join).await?;
        let (mut content, levels) = read_levels(room).await?;
        let own = room.own_user_id();
        ensure!(self.editable && self == Self::new(&levels, own, target, Self::message_level(room, &levels)),
            "power levels changed; review the member's role again");
        check_member_level(&levels, own, target, value)?;
        user_overrides(&mut content)?.insert(target.to_string(), json!(value));
        room.send_state_event_raw("m.room.power_levels", "", content).await?;
        Ok(())
    }
}

fn user_overrides(content: &mut Value) -> Result<&mut serde_json::Map<String, Value>> {
    content.as_object_mut().context("invalid power levels")?
        .entry("users").or_insert_with(|| json!({}))
        .as_object_mut().context("invalid user levels")
}

pub(super) async fn set_bot_power(room: &Room, user: &UserId, level: Int, ignore_if_greater: bool, confirmed: bool) -> Result<()> {
    let (mut content, levels) = read_levels(room).await?;
    let current = levels.for_user(user);
    if ignore_if_greater && current >= level { return Ok(()); }
    let own = room.own_user_id();
    check_member_level(&levels, own, user, level)?;
    ensure!(user != own || confirmed, "change to your own power level not approved");
    user_overrides(&mut content)?.insert(user.to_string(), json!(level));
    room.send_state_event_raw("m.room.power_levels", "", content).await?;
    Ok(())
}

pub(super) async fn command_role(
    room: &Room,
    target: &UserId,
    level: Option<Int>,
    confirmed: Option<Int>,
) -> Result<Value> {
    use matrix_sdk::ruma::events::room::member::MembershipState;
    let (mut content, levels) = read_levels(room).await?;
    let own = room.own_user_id();
    let effective = level.unwrap_or(levels.users_default);
    check_member_level(&levels, own, target, effective)?;
    let member = room.get_member(target).await?;
    ensure!(member.is_some_and(|m| matches!(m.membership(),
        MembershipState::Join | MembershipState::Invite | MembershipState::Knock
    )), "{target} is not in this room");
    if let Some(reviewed) = confirmed {
        ensure!(own == target && effective == reviewed, "the role changed; enter the command again");
    } else if own == target && (level.is_none() || levels.for_user(own) > effective) {
        return Ok(json!({"title":"Change your own power level?", "selfRole":{
            "room":room.room_id(), "user":own, "level":level, "effective":effective
        }}));
    }
    let users = user_overrides(&mut content)?;
    if let Some(level) = level {
        users.insert(target.to_string(), json!(level));
    } else {
        users.remove(target.as_str());
    }
    room.send_state_event_raw("m.room.power_levels", "", content).await?;
    Ok(Value::Null)
}

pub(super) async fn member_roles(room: &Room, change: Option<RoleChange>) -> Result<Value> {
    ensure!(room.state() == RoomState::Joined, "join the room to view its roles");
    let own = room.own_user_id();
    let levels = if let Some(change) = change {
        let (mut content, mut levels) = read_levels(room).await?;
        let (ids, value, add_privileged) = match change {
            RoleChange::Member(id, value) => (vec![id], value, false),
            RoleChange::AddPrivileged(ids, value) => (ids, value, true),
        };
        ensure!(!ids.is_empty(), "choose at least one member");
        let value = Int::try_from(value)?;
        // A typed reserialization would drop homeserver-specific fields.
        let users = user_overrides(&mut content)?;
        for id in ids {
            let target = UserId::parse(id)?;
            check_member_level(&levels, own, &target, value)?;
            if add_privileged {
                ensure!(
                    levels.for_user(&target) <= levels.users_default,
                    "{target} already has a privileged role"
                );
            }
            if add_privileged || !levels.users.contains_key(&target) {
                ensure!(
                    room.get_member(&target)
                        .await?
                        .is_some_and(|m| *m.membership()
                            == matrix_sdk::ruma::events::room::member::MembershipState::Join),
                    "{target} is not a joined member"
                );
            }
            users.insert(target.to_string(), json!(value));
            levels.users.insert(target, value);
        }
        room.send_state_event_raw("m.room.power_levels", "", content)
            .await?;
        levels
    } else {
        room.power_levels_or_default().await
    };
    let mut names = BTreeMap::new();
    for user in levels.users.keys() {
        names.insert(user.clone(), (user.localpart().to_owned(), false));
    }
    for member in room.members(RoomMemberships::JOIN).await? {
        names.insert(
            member.user_id().to_owned(),
            (member.name().to_owned(), true),
        );
    }
    let users = names
        .into_iter()
        .map(|(id, (name, joined))| {
            json!({
                "id":id, "name":name, "joined":joined, "level":number(levels.for_user(&id)),
                "editable":levels.user_can_change_user_power_level(own, &id)
            })
        })
        .collect::<Vec<_>>();
    Ok(
        json!({"users":users, "defaultLevel":levels.users_default, "maximum":number(levels.for_user(own)),
            "editable":levels.user_can_send_state(own, StateEventType::RoomPowerLevels)}),
    )
}

fn thresholds(room: &Room, levels: &RoomPowerLevels) -> BTreeMap<String, Int> {
    let mut fields = BTreeMap::new();
    for (key, value) in [
        ("users_default", levels.users_default),
        ("state_default", levels.state_default),
        ("invite", levels.invite),
        ("kick", levels.kick),
        ("ban", levels.ban),
    ] {
        fields.insert(key.into(), value);
    }
    let mut events = levels.events.clone();
    let common = [
        "m.room.avatar",
        "m.room.canonical_alias",
        "m.room.name",
        "m.room.topic",
        "m.room.power_levels",
    ];
    let room_state = [
        "m.room.history_visibility",
        "m.room.tombstone",
        "m.room.server_acl",
        "m.room.pinned_events",
        CALL,
        CALL_MEMBER,
        "im.vector.modular.widgets",
        "m.room.encryption",
    ];
    for key in common {
        events.entry(key.into()).or_insert(levels.state_default);
    }
    if room.is_space() {
        events
            .entry("m.space.child".into())
            .or_insert(levels.state_default);
        for key in room_state
            .into_iter()
            .chain(["m.reaction", "m.room.redaction"])
        {
            events.remove(&matrix_sdk::ruma::events::TimelineEventType::from(key));
        }
    } else {
        fields.insert("events_default".into(), levels.events_default);
        fields.insert("redact".into(), levels.redact);
        fields.insert("notifications.room".into(), levels.notifications.room);
        events.remove(&matrix_sdk::ruma::events::TimelineEventType::SpaceChild);
        for key in room_state {
            events
                .entry(key.into())
                .or_insert_with(|| levels.for_state(key.into()));
        }
        if room.encryption_state().is_encrypted() {
            events.remove(&matrix_sdk::ruma::events::TimelineEventType::RoomEncryption);
        }
        for key in ["m.reaction", "m.room.redaction"] {
            events.entry(key.into()).or_insert(levels.events_default);
        }
    }
    for (kind, value) in events {
        fields.insert(format!("event/{kind}"), value);
    }
    fields
}

pub(super) async fn permissions(room: &Room, change: Option<(String, i64)>) -> Result<Value> {
    ensure!(room.state() == RoomState::Joined, "join the room to view its permissions");
    let user = room.own_user_id();
    let levels = if let Some((key, n)) = change {
        let (mut raw, levels) = read_levels(room).await?;
        let value = Int::try_from(n)?;
        let fields = thresholds(room, &levels);
        let old = fields.get(&key).context("unknown permission")?;
        let own = levels.for_user(user);
        ensure!(
            levels.user_can_send_state(user, StateEventType::RoomPowerLevels)
                && own >= *old
                && own >= value,
            "your role cannot set this permission"
        );
        if let Some(kind) = key.strip_prefix("event/") {
            raw["events"][kind] = json!(value);
        } else if key == "notifications.room" {
            raw["notifications"]["room"] = json!(value);
        } else {
            raw[&key] = json!(value);
        }
        room.send_state_event_raw("m.room.power_levels", "", &raw)
            .await?;
        // Editing a default can change several inherited event thresholds.
        read_levels(room).await?.1
    } else {
        room.power_levels_or_default().await
    };
    Ok(
        json!({"fields":thresholds(room, &levels), "editable":levels.user_can_send_state(user, StateEventType::RoomPowerLevels),
        "maximum":number(levels.for_user(user)), "defaultLevel":levels.users_default}),
    )
}

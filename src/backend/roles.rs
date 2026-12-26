use crate::desktop::Language;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomMemberships, RoomState,
    deserialized_responses::RawSyncOrStrippedState,
    ruma::{
        Int, UserId,
        api::{client::state::get_state_event_for_key, error::ErrorKind},
        events::{
            StateEventType,
            room::{
                member::MembershipState,
                power_levels::{
                    RoomPowerLevels, RoomPowerLevelsEventContent, RoomPowerLevelsSource, UserPowerLevel,
                },
            },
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
    let rules = room.clone_info().room_version_rules_or_default().authorization;
    let creators = room.creators().context("room creators unavailable")?;
    let content: Value = match room.client().send(request).await {
        Ok(r) => r.into_content().deserialize_as_unchecked()?,
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => {
            // Only a room without a power event uses the initial levels.
            // Never authorize a write from a cached event after a failed read.
            ensure!(
                room.get_state_event_static::<RoomPowerLevelsEventContent>().await?.is_none(),
                "power levels unavailable; review the room permissions again"
            );
            let initial = RoomPowerLevels::new(RoomPowerLevelsSource::None, &rules, creators);
            let raw = serde_json::to_value(RoomPowerLevelsEventContent::try_from(initial.clone())?)?;
            return Ok((raw, initial));
        }
        Err(e) => return Err(e.into()),
    };
    let event: RoomPowerLevelsEventContent = serde_json::from_value(content.clone())?;
    let levels = RoomPowerLevels::new(event.into(), &rules, creators);
    Ok((content, levels))
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LevelEdit {
    id: String,
    previous: Int,
    level: Int,
    default_level: Int,
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MemberEdit {
    #[serde(flatten)]
    change: LevelEdit,
    maximum: Option<Int>,
    assigned: bool,
    no_admin: bool,
}

impl MemberEdit {
    fn check(&self, content: &Value, levels: &RoomPowerLevels, own: &UserId) -> Result<()> {
        let edit = &self.change;
        let users = content["users"].as_object();
        // Match Element's selector: only an explicit numeric 100 counts,
        // regardless of the default, membership or immutable creator power.
        let no_admin = edit.level != Int::from(100) && !users.is_some_and(|users| {
            users.iter().any(|(id, level)| id != &edit.id && level.as_i64() == Some(100))
        });
        ensure!(
            self.no_admin == no_admin
                && self.maximum == number(levels.for_user(own))
                && self.assigned == content["users"][&edit.id].is_i64()
                && edit.level != edit.previous,
            "power levels changed; review the member's role again"
        );
        Ok(())
    }
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GroupEdit {
    members: Vec<(String, Int)>,
    level: Int,
    default_level: Int,
    maximum: Option<Int>,
}

pub enum RoleChange {
    Member(MemberEdit),
    AddPrivileged(GroupEdit),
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

// Element orders the two override lists by level and then by lowercased
// Matrix ID. Keep All and the member picker in their existing ID order.
fn override_order<'a>(
    levels: &'a RoomPowerLevels,
    content: &Value,
    language: Language,
) -> Result<BTreeMap<&'a str, usize>> {
    let locale = match language {
        Language::En => icu_locale_core::locale!("en"),
        Language::Pl => icu_locale_core::locale!("pl"),
    };
    let collator = icu_collator::Collator::try_new(locale.into(), Default::default())?;
    // The SDK also accepts legacy strings and can infer creator power
    // without an event. Only integer entries in the event are overrides.
    let mut entries = levels
        .users
        .iter()
        .filter(|(id, _)| {
            content["users"][id.as_str()].is_i64() && number(levels.for_user(id)).is_some()
        })
        .map(|(id, level)| (id.as_str(), level, id.as_str().to_lowercase()))
        .collect::<Vec<_>>();
    entries.sort_by(|a, b| a.1.cmp(b.1).then_with(|| collator.compare(&a.2, &b.2)));
    Ok(entries
        .into_iter()
        .enumerate()
        .map(|(i, (id, _, _))| (id, i))
        .collect())
}

pub(super) async fn member_roles(
    room: &Room,
    change: Option<RoleChange>,
    language: Language,
) -> Result<Value> {
    ensure!(room.state() == RoomState::Joined, "join the room to view its roles");
    let own = room.own_user_id();
    // Load display data before a write. A failed list refresh must not make
    // an accepted grant look like a rejection and invite a second submission.
    let members = room.members(RoomMemberships::JOIN).await?;
    let (content, levels) = if let Some(change) = change {
        if let RoleChange::AddPrivileged(edit) = &change {
            // Sync may still list a member who has left. Finish all network
            // checks before reading the power event we will patch.
            for (id, _) in &edit.members {
                let target = UserId::parse(id)?;
                ensure!(target != own, "use your member role to change your own level");
                super::membership::check_current(room, &target, &MembershipState::Join)
                    .await
                    .with_context(|| format!("review membership for {target}"))?;
            }
        }
        super::membership::check_current(room, own, &MembershipState::Join).await?;
        let (mut content, mut levels) = read_levels(room).await?;
        let (ids, value, default, add_privileged) = match change {
            RoleChange::Member(review) => {
                review.check(&content, &levels, own)?;
                let edit = review.change;
                (vec![(edit.id, edit.previous)], edit.level, edit.default_level, false)
            }
            RoleChange::AddPrivileged(edit) => {
                // Granting your own level changes the warning in the review.
                ensure!(
                    edit.maximum == number(levels.for_user(own)),
                    "your power level changed; review the member roles again"
                );
                (edit.members, edit.level, edit.default_level, true)
            }
        };
        ensure!(!ids.is_empty(), "choose at least one member");
        ensure!(levels.users_default == default, "default role changed; review the member roles again");
        // A typed reserialization would drop homeserver-specific fields.
        let users = user_overrides(&mut content)?;
        for (id, previous) in ids {
            let target = UserId::parse(id)?;
            check_member_level(&levels, own, &target, value)?;
            if add_privileged {
                ensure!(
                    levels.for_user(&target) <= levels.users_default,
                    "{target} already has a privileged role"
                );
            }
            ensure!(
                number(levels.for_user(&target)) == Some(previous),
                "power levels changed; review the member's role again"
            );
            if !add_privileged && !levels.users.contains_key(&target) {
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
        room.send_state_event_raw("m.room.power_levels", "", &content)
            .await?;
        (content, levels)
    } else if let Some(RawSyncOrStrippedState::Sync(raw)) =
        room.get_state_event_static::<RoomPowerLevelsEventContent>().await?
    {
        let levels = raw.deserialize()?.power_levels(
            &room.clone_info().room_version_rules_or_default().authorization,
            room.creators().context("room creators unavailable")?,
        );
        (raw.get_field("content")?.unwrap_or_default(), levels)
    } else {
        (Value::Null, room.power_levels_or_default().await)
    };
    let order = override_order(&levels, &content, language)?;
    let mut names = BTreeMap::new();
    for user in levels.users.keys() {
        names.insert(user.clone(), (user.localpart().to_owned(), false));
    }
    for member in members {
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
                "overrideOrder":order.get(id.as_str()),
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

pub(super) async fn permissions(room: &Room, change: Option<LevelEdit>) -> Result<Value> {
    ensure!(room.state() == RoomState::Joined, "join the room to view its permissions");
    let user = room.own_user_id();
    let levels = if let Some(edit) = change {
        super::membership::check_current(room, user, &MembershipState::Join).await?;
        let (mut raw, levels) = read_levels(room).await?;
        let key = edit.id;
        let value = edit.level;
        let fields = thresholds(room, &levels);
        let old = fields.get(&key).context("unknown permission")?;
        ensure!(
            *old == edit.previous && levels.users_default == edit.default_level,
            "power levels changed; review the permission again"
        );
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

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::ruma::{room_version_rules::AuthorizationRules, user_id};

    #[test]
    fn member_review_requires_the_same_admin_warning_before_writing() {
        let owner = user_id!("@owner:example.org");
        let mut content = json!({"users_default":100, "users":{
            "@ash:example.org":125, "@fern:example.org":100, "@legacy:example.org":"100"
        }});
        let event: RoomPowerLevelsEventContent = serde_json::from_value(content.clone()).unwrap();
        let levels = RoomPowerLevels::new(event.into(), &AuthorizationRules::V12, [owner.to_owned()]);
        let mut review: MemberEdit = serde_json::from_value(json!({
            "id":"@fern:example.org", "previous":100, "level":73, "defaultLevel":100,
            "maximum":null, "assigned":true, "noAdmin":false
        })).unwrap();
        assert!(review.check(&content, &levels, owner).is_err());
        review.no_admin = true;
        review.check(&content, &levels, owner).unwrap();
        content["users"]["@ivy:example.org"] = json!(100);
        assert!(review.check(&content, &levels, owner).is_err());
        review.no_admin = false;
        review.check(&content, &levels, owner).unwrap();
        content["users"].as_object_mut().unwrap().remove("@fern:example.org");
        assert!(review.check(&content, &levels, owner).is_err());
        review.assigned = false;
        review.change.level = Int::from(100);
        assert!(review.check(&content, &levels, owner).is_err());
        review.change.previous = Int::from(5);
        content["users"]["@ivy:example.org"] = json!(101);
        review.check(&content, &levels, owner).unwrap();
    }

    #[test]
    fn override_order_uses_integer_assignments_and_never_ranks_v12_creators() {
        let creator = user_id!("@owner:example.org");
        let content = json!({"users_default":5, "users":{
            "@owner:example.org":100, "@legacy:example.org":"50", "@fern:example.org":5,
            "@-ash:example.org":25, "@_ivy:example.org":25, "@Yarrow:example.org":-1, "@elm:example.org":-1
        }});
        let event: RoomPowerLevelsEventContent = serde_json::from_value(content.clone()).unwrap();
        let levels =
            RoomPowerLevels::new(event.into(), &AuthorizationRules::V12, [creator.to_owned()]);
        let order = override_order(&levels, &content, Language::En).unwrap();
        assert_eq!(
            order,
            BTreeMap::from([
                ("@elm:example.org", 0),
                ("@Yarrow:example.org", 1),
                ("@fern:example.org", 2),
                ("@_ivy:example.org", 3),
                ("@-ash:example.org", 4),
            ])
        );
        assert!(check_member_level(&levels, creator, creator, Int::from(0)).is_err());
    }
}

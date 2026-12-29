use crate::desktop::Language;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomMemberships, RoomState,
    deserialized_responses::RawSyncOrStrippedState,
    ruma::{
        Int, OwnedEventId, OwnedRoomId, UserId,
        api::{client::state::get_state_event_for_key, error::ErrorKind},
        events::{
            StateEventType,
            room::{
                encryption::PossiblyRedactedRoomEncryptionEventContent,
                member::MembershipState,
                power_levels::{
                    RoomPowerLevels, RoomPowerLevelsEventContent, RoomPowerLevelsSource, UserPowerLevel,
                },
            },
        },
    },
};
use serde_json::{Value, json};
use std::{collections::BTreeMap, time::Instant};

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
    let (content, levels, _) = server_levels(room, false).await?;
    Ok((content, levels))
}

async fn server_levels(room: &Room, with_id: bool) -> Result<(Value, RoomPowerLevels, Option<OwnedEventId>)> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to view its roles"
    );
    let mut request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomPowerLevels,
        String::new(),
    );
    if with_id {
        request.format = get_state_event_for_key::v3::StateEventFormat::Event;
    }
    let (content, id) = match room.client().send(request).await {
        Ok(r) if with_id => {
            let raw = r.into_event();
            (raw.get_field("content")?.context("missing power levels")?,
             Some(raw.get_field("event_id")?.context("missing power event ID")?))
        }
        Ok(r) => (r.into_content().deserialize_as_unchecked()?, None),
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => {
            // Only a room without a power event uses the initial levels.
            // Never authorize a write from a cached event after a failed read.
            ensure!(
                room.get_state_event_static::<RoomPowerLevelsEventContent>().await?.is_none(),
                "power levels unavailable; review the room permissions again"
            );
            let initial = RoomPowerLevels::new(
                RoomPowerLevelsSource::None,
                &room.clone_info().room_version_rules_or_default().authorization,
                room.creators().context("room creators unavailable")?,
            );
            let raw = serde_json::to_value(RoomPowerLevelsEventContent::try_from(initial.clone())?)?;
            return Ok((raw, initial, None));
        }
        Err(e) => return Err(e.into()),
    };
    let levels = parse_levels(room, &content)?;
    Ok((content, levels, id))
}

fn parse_levels(room: &Room, content: &Value) -> Result<RoomPowerLevels> {
    let event: RoomPowerLevelsEventContent = serde_json::from_value(content.clone())?;
    Ok(RoomPowerLevels::new(
        event.into(),
        &room.clone_info().room_version_rules_or_default().authorization,
        room.creators().context("room creators unavailable")?,
    ))
}

// A room-list revision can come from another room, or from a sync already
// in flight when the server accepted our edit. Both tabs read the last
// server result until the SDK catches up.
#[derive(Default)]
pub(super) struct PendingLevels {
    levels: BTreeMap<OwnedRoomId, SavedLevels>,
    encrypted: BTreeMap<OwnedRoomId, Instant>,
}

struct SavedLevels {
    saved: Instant,
    id: OwnedEventId,
    raw: Value,
    levels: RoomPowerLevels,
}

impl SavedLevels {
    // A long poll that started before the save can already contain our
    // event or its replacement. Event IDs distinguish repeated equal edits.
    fn reached(&self, id: &str, replaces: Option<&str>) -> bool {
        self.id == id || replaces == Some(self.id.as_str())
    }
}

impl PendingLevels {
    pub(super) fn acknowledge(&mut self, requested: Instant) -> bool {
        let before = self.levels.len() + self.encrypted.len();
        self.levels.retain(|_, entry| entry.saved >= requested);
        self.encrypted.retain(|_, saved| *saved >= requested);
        self.levels.len() + self.encrypted.len() != before
    }

    fn remember(&mut self, room: &Room, id: OwnedEventId, raw: &Value, levels: &RoomPowerLevels) {
        self.levels.insert(room.room_id().to_owned(), SavedLevels {
            saved: Instant::now(), id, raw: raw.clone(), levels: levels.clone(),
        });
    }

    async fn read(&mut self, room: &Room, refresh: bool) -> Result<(Value, RoomPowerLevels)> {
        let cached = room.get_state_event_static::<RoomPowerLevelsEventContent>().await?;
        let event = match &cached {
            Some(RawSyncOrStrippedState::Sync(raw)) => Some(raw),
            _ => None,
        };
        let cached_id = event.map(|e| e.get_field::<OwnedEventId>("event_id")).transpose()?.flatten();
        if refresh {
            let (raw, levels, id) = server_levels(room, true).await?;
            // If the SDK already had this exact event, even the currently
            // open long poll can bring a new grant or revocation.
            if id == cached_id {
                self.levels.remove(room.room_id());
            } else if let Some(id) = id {
                self.remember(room, id, &raw, &levels);
            }
            return Ok((raw, levels));
        }
        if let Some(entry) = self.levels.get(room.room_id()) {
            let unsigned = event.map(|e| e.get_field::<Value>("unsigned")).transpose()?.flatten();
            let caught_up = cached_id.is_some_and(|id| entry.reached(
                id.as_str(), unsigned.as_ref().and_then(|u| u["replaces_state"].as_str()),
            ));
            if !caught_up {
                return Ok((entry.raw.clone(), entry.levels.clone()));
            }
            self.levels.remove(room.room_id());
        }
        if let Some(raw) = event {
            let levels = raw.deserialize()?.power_levels(
                &room.clone_info().room_version_rules_or_default().authorization,
                room.creators().context("room creators unavailable")?,
            );
            Ok((raw.get_field("content")?.unwrap_or_default(), levels))
        } else {
            Ok((Value::Null, room.power_levels_or_default().await))
        }
    }

    async fn encrypted(&mut self, room: &Room, live: bool) -> Result<bool> {
        if room.is_space() {
            return Ok(false);
        }
        let id = room.room_id();
        if room.encryption_state().is_encrypted() {
            self.encrypted.remove(id);
            return Ok(true);
        }
        if !live {
            return Ok(self.encrypted.contains_key(id));
        }
        let encrypted = server_encrypted(room).await?;
        if encrypted {
            self.encrypted.insert(id.to_owned(), Instant::now());
        } else {
            ensure!(!self.encrypted.contains_key(id), "room encryption unavailable; refresh permissions");
        }
        Ok(encrypted)
    }
}

// The SDK's latest_encryption_state skips the request when its cached answer
// is NotEncrypted. Another device may have enabled it since the last sync.
pub(super) async fn server_encrypted(room: &Room) -> Result<bool> {
    let request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(), StateEventType::RoomEncryption, String::new(),
    );
    match room.client().send(request).await {
        Ok(response) => {
            let content = response.into_content().deserialize_as_unchecked::<PossiblyRedactedRoomEncryptionEventContent>()?;
            // Sends use the SDK's room info even while sync is delayed. Never
            // leave it at NotEncrypted after learning encryption is enabled.
            let remember = |mut info: matrix_sdk::RoomInfo| {
                if !info.encryption_state().is_encrypted() {
                    info.set_encryption_event(Some(content.clone()));
                    info.mark_encryption_state_synced();
                }
                (info, Default::default())
            };
            if let Err(error) = room.update_and_save_room_info(remember).await {
                // The SDK updates memory only after saving to disk.
                room.update_room_info(remember).await;
                return Err(error.into());
            }
            Ok(true)
        }
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => Ok(false),
        Err(e) => Err(e.into()),
    }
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
    refresh: bool,
    pending: &mut PendingLevels,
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
        let result = room.send_state_event_raw("m.room.power_levels", "", &content)
            .await?;
        pending.remember(room, result.event_id, &content, &levels);
        (content, levels)
    } else {
        pending.read(room, refresh).await?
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

#[derive(Debug, PartialEq, serde::Serialize, serde::Deserialize)]
struct Threshold {
    level: Int,
    inherited: bool,
    // Named actions that would follow an edit of this default.
    affected: Vec<String>,
}

impl Threshold {
    fn saved(level: Int) -> Self {
        Self { level, inherited: false, affected: Vec::new() }
    }
}

fn thresholds(
    space: bool,
    encrypted: bool,
    raw: &Value,
    levels: &RoomPowerLevels,
) -> Result<BTreeMap<String, Threshold>> {
    let mut fields = BTreeMap::<String, Threshold>::new();
    for (key, value) in [
        ("users_default", levels.users_default),
        ("invite", levels.invite),
        ("kick", levels.kick),
        ("ban", levels.ban),
    ] {
        fields.insert(key.into(), Threshold::saved(value));
    }
    let mut state = Threshold::saved(levels.state_default);
    let mut messages = Threshold::saved(levels.events_default);
    // TimelineEventType normalizes aliases. Two different spellings can
    // have independent levels, so keep the literal keys for display and PUT.
    let explicit: BTreeMap<String, Int> = raw.get("events")
        .map(matrix_sdk::ruma::serde::btreemap_deserialize_v1_powerlevel_values)
        .transpose()?.unwrap_or_default();
    let mut events = explicit.into_iter()
        .map(|(kind, value)| (kind, Threshold::saved(value)))
        .collect::<BTreeMap<_, _>>();
    let inherit = |default: &mut Threshold, kind: &str| {
        default.affected.push(kind.to_owned());
        Threshold { inherited: true, ..Threshold::saved(default.level) }
    };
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
        super::widgets::STATE_TYPE,
        "m.room.encryption",
    ];
    for key in common {
        events.entry(key.into()).or_insert_with(|| inherit(&mut state, key));
    }
    if space {
        events
            .entry("m.space.child".into())
            .or_insert_with(|| inherit(&mut state, "m.space.child"));
        for key in room_state
            .into_iter()
            .chain(["m.reaction", "m.room.redaction"])
        {
            events.remove(key);
        }
    } else {
        // The composer has no separate selector unless the type is explicit.
        let message = if encrypted { "m.room.encrypted" } else { "m.room.message" };
        if !events.contains_key(message) {
            messages.affected.push(message.into());
        }
        fields.insert("redact".into(), Threshold::saved(levels.redact));
        // Matrix supplies a fixed 50 here, independent of both event defaults.
        fields.insert("notifications.room".into(), Threshold {
            inherited: raw["notifications"].get("room").is_none(),
            ..Threshold::saved(levels.notifications.room)
        });
        events.remove("m.space.child");
        for key in room_state {
            if encrypted && key == "m.room.encryption" {
                events.remove(key);
            } else {
                events.entry(key.into()).or_insert_with(|| inherit(&mut state, key));
            }
        }
        for key in ["m.reaction", "m.room.redaction"] {
            events.entry(key.into()).or_insert_with(|| inherit(&mut messages, key));
        }
        fields.insert("events_default".into(), messages);
    }
    fields.insert("state_default".into(), state);
    for (kind, entry) in events {
        fields.insert(format!("event/{kind}"), entry);
    }
    Ok(fields)
}

#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PermissionEdit {
    id: String,
    previous: Threshold,
    level: Int,
    default_level: Int,
    maximum: Option<Int>,
}

impl PermissionEdit {
    fn apply(&self, raw: &mut Value, levels: &RoomPowerLevels, user: &UserId, space: bool, encrypted: bool) -> Result<()> {
        let fields = thresholds(space, encrypted, raw, levels)?;
        let old = fields.get(&self.id).context("unknown permission")?;
        let own = levels.for_user(user);
        ensure!(
            old == &self.previous && levels.users_default == self.default_level
                && number(own) == self.maximum,
            "power levels changed; review the permission again"
        );
        ensure!(
            levels.user_can_send_state(user, StateEventType::RoomPowerLevels)
                && own >= old.level && own >= self.level,
            "your role cannot set this permission"
        );
        ensure!(old.inherited || old.level != self.level, "permission already set");
        if let Some(kind) = self.id.strip_prefix("event/") {
            raw["events"][kind] = json!(self.level);
        } else if self.id == "notifications.room" {
            raw["notifications"]["room"] = json!(self.level);
        } else {
            raw[&self.id] = json!(self.level);
        }
        Ok(())
    }
}

pub(super) async fn permissions(
    room: &Room,
    change: Option<PermissionEdit>,
    refresh: bool,
    pending: &mut PendingLevels,
) -> Result<Value> {
    ensure!(room.state() == RoomState::Joined, "join the room to view its permissions");
    let user = room.own_user_id();
    let space = room.is_space();
    let encrypted = pending.encrypted(room, refresh || change.is_some()).await?;
    let (raw, levels) = if let Some(edit) = change {
        super::membership::check_current(room, user, &MembershipState::Join).await?;
        let (mut raw, levels) = read_levels(room).await?;
        edit.apply(&mut raw, &levels, user, space, encrypted)?;
        // Compute the new defaults before sending. A second GET could fail
        // after a successful PUT and invite a duplicate submission.
        let updated = parse_levels(room, &raw)?;
        let result = room.send_state_event_raw("m.room.power_levels", "", &raw).await?;
        pending.remember(room, result.event_id, &raw, &updated);
        (raw, updated)
    } else {
        pending.read(room, refresh).await?
    };
    Ok(
        json!({"fields":thresholds(space, encrypted, &raw, &levels)?, "editable":levels.user_can_send_state(user, StateEventType::RoomPowerLevels),
        "maximum":number(levels.for_user(user)), "defaultLevel":levels.users_default}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::ruma::{room_version_rules::AuthorizationRules, user_id};

    fn powers(raw: &Value) -> RoomPowerLevels {
        let event: RoomPowerLevelsEventContent = serde_json::from_value(raw.clone()).unwrap();
        RoomPowerLevels::new(event.into(), &AuthorizationRules::V11, [])
    }

    #[test]
    fn sync_only_retires_levels_saved_before_the_request() {
        use matrix_sdk::ruma::{event_id, room_id};
        use std::time::Duration;

        let room = room_id!("!garden:example.org");
        let space = room_id!("!lab:example.org");
        let first = Instant::now();
        let second = first + Duration::from_secs(1);
        let mut pending = PendingLevels::default();
        let saved = |saved, level| {
            let raw = json!({"state_default": level});
            SavedLevels { saved, id: event_id!("$saved").to_owned(), levels: powers(&raw), raw }
        };
        pending.levels.insert(room.to_owned(), saved(first, 0));
        pending.levels.insert(space.to_owned(), saved(first, 0));
        assert!(!pending.acknowledge(first));
        pending.levels.insert(room.to_owned(), saved(second, 50));
        pending.encrypted.insert(room.to_owned(), second);
        assert!(pending.acknowledge(second));
        assert!(!pending.levels.contains_key(space));
        assert!(pending.encrypted.contains_key(room));
        let entry = &pending.levels[room];
        assert_eq!(entry.raw["state_default"], 50);
        assert!(!entry.reached("$old", None));
        assert!(entry.reached("$saved", None));
        assert!(entry.reached("$revoked", Some("$saved")));
        assert!(pending.acknowledge(second + Duration::from_secs(1)));
        assert!(pending.levels.is_empty() && pending.encrypted.is_empty());
    }

    #[test]
    fn only_missing_event_levels_follow_their_default() {
        let raw = json!({"events":{
            "m.room.avatar":50, "m.reaction":0, "m.room.message":0, "org.example.flower":50
        }});
        let levels = powers(&raw);
        for space in [false, true] {
            let rows = thresholds(space, false, &raw, &levels).unwrap();
            assert_eq!(rows["event/m.room.topic"].level, Int::from(50));
            assert!(rows["event/m.room.topic"].inherited);
            assert!(rows["event/m.room.power_levels"].inherited);
            assert!(!rows["event/m.room.avatar"].inherited);
            assert!(!rows["event/org.example.flower"].inherited);
            assert_eq!(rows.contains_key("events_default"), !space);
            assert_eq!(rows.contains_key("event/m.space.child"), space);
            assert_eq!(rows.contains_key("event/m.reaction"), !space);
            assert!(!rows.contains_key("event/m.room.encrypted"));
        }
        let rows = thresholds(false, false, &raw, &levels).unwrap();
        assert_eq!(rows["events_default"].affected, ["m.room.redaction"]);
        let encrypted = thresholds(false, true, &raw, &levels).unwrap();
        assert_eq!(encrypted["events_default"].affected, ["m.room.encrypted", "m.room.redaction"]);
        assert!(!encrypted.contains_key("event/m.room.encryption"));
    }

    #[test]
    fn name_and_avatar_inherit_independently_in_rooms_and_spaces() {
        let owner = user_id!("@owner:example.org");
        let bob = user_id!("@bob:example.org");
        for space in [false, true] {
            for (fixed, inherited) in [("m.room.name", "m.room.avatar"), ("m.room.avatar", "m.room.name")] {
                let mut raw = json!({"users":{owner:100, bob:37}, "state_default":37,
                    "events":{"m.room.topic":42}});
                let levels = powers(&raw);
                let mut rows = thresholds(space, false, &raw, &levels).unwrap();
                let id = format!("event/{fixed}");
                let edit = PermissionEdit {
                    previous: rows.remove(&id).unwrap(), id, level: Int::from(37),
                    default_level: Int::from(0), maximum: Some(Int::from(100)),
                };
                assert!(edit.previous.inherited);
                edit.apply(&mut raw, &levels, owner, space, false).unwrap();
                assert_eq!(raw["events"], json!({fixed:37, "m.room.topic":42}));
                raw["state_default"] = json!(38);
                let levels = powers(&raw);
                let rows = thresholds(space, false, &raw, &levels).unwrap();
                assert_eq!(rows[&edit.id], Threshold::saved(Int::from(37)));
                assert!(rows["state_default"].affected.iter().any(|e| e == inherited));
                assert!(!rows["state_default"].affected.iter().any(|e| e == fixed));
                assert!(levels.user_can_send_state(bob, fixed.into()));
                assert!(!levels.user_can_send_state(bob, inherited.into()));
            }
        }
    }

    #[test]
    fn child_review_requires_a_space_and_the_same_source_for_the_level() {
        let owner = user_id!("@owner:example.org");
        let bob = user_id!("@bob:example.org");
        let mut raw = json!({"users":{owner:100, bob:37}, "state_default":37,
            "events":{"m.space.parent":38}});
        let levels = powers(&raw);
        let id = "event/m.space.child";
        let review = PermissionEdit {
            id: id.into(), previous: thresholds(true, false, &raw, &levels).unwrap().remove(id).unwrap(),
            level: Int::from(0), default_level: Int::from(0), maximum: Some(Int::from(100)),
        };
        assert!(review.previous.inherited);
        assert!(review.apply(&mut raw, &levels, owner, false, false).is_err());
        raw["events"]["m.space.child"] = json!(37);
        let explicit = powers(&raw);
        assert!(review.apply(&mut raw, &explicit, owner, true, false).is_err());
        assert_eq!(raw["events"], json!({"m.space.child":37, "m.space.parent":38}));
        assert!(explicit.user_can_send_state(bob, StateEventType::SpaceChild));
        assert!(!explicit.user_can_send_state(bob, StateEventType::SpaceParent));
    }

    #[test]
    fn invite_edits_keep_kick_independent_and_reject_a_replaced_threshold() {
        let owner = user_id!("@owner:example.org");
        let bob = user_id!("@bob:example.org");
        for space in [false, true] {
            let mut raw = json!({"users":{owner:100, bob:37}, "kick":50,
                "events_default":42, "state_default":75, "org.example.keep":{"tags":["lime"]}});
            let levels = powers(&raw);
            let mut rows = thresholds(space, false, &raw, &levels).unwrap();
            assert_eq!(rows["invite"].level, Int::from(0));
            let edit = PermissionEdit {
                id: "invite".into(), previous: rows.remove("invite").unwrap(), level: Int::from(37),
                default_level: Int::from(0), maximum: Some(Int::from(100)),
            };
            raw["kick"] = json!(60);
            let mut expected = raw.clone();
            expected["invite"] = json!(37);
            let updated = powers(&raw);
            edit.apply(&mut raw, &updated, owner, space, false).unwrap();
            assert_eq!(raw, expected);
            let explicit = powers(&raw);
            assert!(explicit.user_can_invite(bob));
            assert!(!explicit.user_can_kick_user(bob, user_id!("@fern:example.org")));
            raw["invite"] = json!(38);
            let newer = powers(&raw);
            assert!(!newer.user_can_invite(bob));
            assert!(edit.apply(&mut raw, &newer, owner, space, false).is_err());
            assert_eq!(raw["invite"], 38);
        }
    }

    #[test]
    fn server_acl_override_is_room_only_and_survives_a_new_state_default() {
        let owner = user_id!("@owner:example.org");
        let bob = user_id!("@bob:example.org");
        let kind = "m.room.server_acl";
        let key = "event/m.room.server_acl";
        let mut raw = json!({"users":{owner:100, bob:37}, "state_default":37, "events_default":0,
            "events":{"org.example.flower":42}});
        let levels = powers(&raw);
        let mut rows = thresholds(false, true, &raw, &levels).unwrap();
        assert!(rows[key].inherited);
        assert_eq!(rows[key].level, Int::from(37));
        assert!(rows["state_default"].affected.iter().any(|e| e == kind));
        let edit = PermissionEdit {
            id: key.into(), previous: rows.remove(key).unwrap(), level: Int::from(37),
            default_level: Int::from(0), maximum: Some(Int::from(100)),
        };
        assert!(!thresholds(true, false, &raw, &levels).unwrap().contains_key(key));
        assert!(edit.apply(&mut raw, &levels, owner, true, false).is_err());
        edit.apply(&mut raw, &levels, owner, false, true).unwrap();
        assert_eq!(raw["events"], json!({kind:37, "org.example.flower":42}));
        raw["state_default"] = json!(38);
        let explicit = powers(&raw);
        let rows = thresholds(false, true, &raw, &explicit).unwrap();
        assert_eq!(rows[key], Threshold::saved(Int::from(37)));
        assert!(!rows["state_default"].affected.iter().any(|e| e == kind));
        assert!(explicit.user_can_send_state(bob, kind.into()));
        assert!(!thresholds(true, false, &raw, &explicit).unwrap().contains_key(key));
        raw["events"].as_object_mut().unwrap().remove(kind);
        assert!(!powers(&raw).user_can_send_state(bob, kind.into()));
    }

    #[test]
    fn pins_and_reactions_use_independent_defaults_even_in_encrypted_rooms() {
        let owner = user_id!("@owner:example.org");
        let bob = user_id!("@bob:example.org");
        let mut raw = json!({"users":{owner:100, bob:37}, "state_default":38, "events_default":37,
            "events":{"m.room.encrypted":50}});
        for (kind, default, level) in [
            ("m.room.pinned_events", "state_default", 38),
            ("m.reaction", "events_default", 37),
        ] {
            let key = format!("event/{kind}");
            let levels = powers(&raw);
            let mut rows = thresholds(false, true, &raw, &levels).unwrap();
            assert!(rows[&key].inherited);
            assert_eq!(rows[&key].level, Int::from(level));
            assert!(rows[default].affected.iter().any(|e| e == kind));
            let edit = PermissionEdit {
                id: key.clone(),
                previous: rows.remove(&key).unwrap(),
                level: Int::from(level),
                default_level: Int::from(0),
                maximum: Some(Int::from(100)),
            };
            edit.apply(&mut raw, &levels, owner, false, true).unwrap();
            raw[default] = json!(100);
            let explicit = powers(&raw);
            let rows = thresholds(false, true, &raw, &explicit).unwrap();
            assert_eq!(rows[&key], Threshold::saved(Int::from(level)));
            assert!(!rows[default].affected.iter().any(|e| e == kind));
            let space = thresholds(true, false, &raw, &explicit).unwrap();
            assert!(!space.contains_key(&key));
        }
        let levels = powers(&raw);
        assert!(!levels.user_can_send_state(bob, StateEventType::RoomPinnedEvents));
        assert!(levels.user_can_send_message(bob, "m.reaction".into()));
        assert!(!levels.user_can_send_message(bob, "m.room.encrypted".into()));
    }

    #[test]
    fn moderator_address_edits_leave_join_rules_independent() {
        let bob = user_id!("@bob:example.org");
        let key = "event/m.room.canonical_alias";
        for space in [false, true] {
            let mut raw = json!({"users":{bob:50}, "state_default":50,
                "events":{"m.room.power_levels":50, "m.room.join_rules":51}});
            let levels = powers(&raw);
            let previous = thresholds(space, !space, &raw, &levels).unwrap().remove(key).unwrap();
            assert!(previous.inherited);
            assert!(levels.user_can_send_state(bob, StateEventType::RoomCanonicalAlias));
            assert!(!levels.user_can_send_state(bob, StateEventType::RoomJoinRules));
            let mut edit = PermissionEdit {
                id: key.into(), previous, level: Int::from(51),
                default_level: Int::from(0), maximum: Some(Int::from(50)),
            };
            let before = raw.clone();
            assert!(edit.apply(&mut raw, &levels, bob, space, !space).is_err());
            assert_eq!(raw, before);
            edit.level = Int::from(49);
            edit.apply(&mut raw, &levels, bob, space, !space).unwrap();
            assert_eq!(raw["events"], json!({"m.room.power_levels":50, "m.room.join_rules":51,
                "m.room.canonical_alias":49}));
            raw["state_default"] = json!(75);
            raw["events"]["m.room.join_rules"] = json!(0);
            raw["users"][bob.as_str()] = json!(48);
            let demoted = powers(&raw);
            assert_eq!(thresholds(space, !space, &raw, &demoted).unwrap()[key], Threshold::saved(Int::from(49)));
            assert!(!demoted.user_can_send_state(bob, StateEventType::RoomCanonicalAlias));
            assert!(demoted.user_can_send_state(bob, StateEventType::RoomJoinRules));
        }
    }

    #[test]
    fn modify_widgets_tracks_state_default_until_an_explicit_override() {
        let kind = super::super::widgets::STATE_TYPE;
        let key = format!("event/{kind}");
        let owner = user_id!("@owner:example.org");
        let bob = user_id!("@bob:example.org");
        let mut raw = json!({"users":{owner:100}, "state_default":17, "events_default":0,
            "events":{"io.element.widgets.layout":50}});
        let levels = powers(&raw);
        let mut rows = thresholds(false, false, &raw, &levels).unwrap();
        assert!(rows[&key].inherited);
        assert_eq!(rows[&key].level, Int::from(17));
        assert!(rows["state_default"].affected.iter().any(|e| e == kind));
        assert!(!levels.user_can_send_state(bob, kind.into()));
        let mut edit = PermissionEdit {
            id: key.clone(), previous: rows.remove(&key).unwrap(), level: Int::from(17),
            default_level: Int::from(0), maximum: Some(Int::from(100)),
        };
        edit.apply(&mut raw, &levels, owner, false, false).unwrap();
        let explicit = powers(&raw);
        assert!(!thresholds(true, false, &raw, &explicit).unwrap().contains_key(&key));
        edit.level = Int::from(0);
        assert!(edit.apply(&mut raw, &explicit, owner, false, false).is_err());
        edit.previous = thresholds(false, true, &raw, &explicit).unwrap().remove(&key).unwrap();
        edit.apply(&mut raw, &explicit, owner, false, true).unwrap();
        assert!(powers(&raw).user_can_send_state(bob, kind.into()));
        assert!(!powers(&raw).user_can_send_state(bob, "io.element.widgets.layout".into()));
        assert_eq!(raw["state_default"], 17);
    }

    #[test]
    fn notify_everyone_distinguishes_the_fallback_from_an_explicit_fifty() {
        let owner = user_id!("@owner:example.org");
        let key = "notifications.room";
        let mut raw = json!({"users":{owner:100}, "state_default":17, "events_default":4});
        for sibling in [false, true] {
            if sibling {
                raw["notifications"] = json!({"org.example.other":27});
            }
            let levels = powers(&raw);
            assert!(!thresholds(true, false, &raw, &levels).unwrap().contains_key(key));
            let previous = thresholds(false, false, &raw, &levels).unwrap().remove(key).unwrap();
            assert_eq!(previous.level, Int::from(50));
            assert!(previous.inherited);
            let mut edit = PermissionEdit {
                id: key.into(), previous, level: Int::from(50),
                default_level: Int::from(0), maximum: Some(Int::from(100)),
            };
            edit.apply(&mut raw, &levels, owner, false, false).unwrap();
            let saved = powers(&raw);
            edit.level = Int::from(37);
            assert!(edit.apply(&mut raw, &saved, owner, false, false).is_err());
            assert_eq!(raw["notifications"]["room"], 50);
        }
        assert_eq!(raw["notifications"], json!({"org.example.other":27, "room":50}));
    }

    #[test]
    fn enabling_encryption_retires_only_the_encryption_permission_review() {
        let editor = user_id!("@editor:example.org");
        let mut raw = json!({"users":{editor:50}, "state_default":37,
            "events":{"m.room.encryption":37, "org.example.flower":42}});
        let levels = powers(&raw);
        let mut rows = thresholds(false, false, &raw, &levels).unwrap();
        let mut review = |key: &str| PermissionEdit {
            id: key.into(), previous: rows.remove(key).unwrap(),
            level: Int::from(50), default_level: Int::from(0), maximum: Some(Int::from(50)),
        };
        let encryption = review("event/m.room.encryption");
        let history = review("event/m.room.history_visibility");
        assert_eq!(encryption.previous.level, history.previous.level);
        assert!(!encryption.previous.inherited && history.previous.inherited);
        let space = thresholds(true, false, &raw, &levels).unwrap();
        assert!(!space.contains_key(&history.id) && !space.contains_key(&encryption.id));
        let before = raw.clone();
        assert!(encryption.apply(&mut raw, &levels, editor, false, true).is_err());
        assert_eq!(raw, before);
        history.apply(&mut raw, &levels, editor, false, true).unwrap();
        assert_eq!(raw["events"], json!({
            "m.room.encryption":37, "org.example.flower":42, "m.room.history_visibility":50
        }));
    }

    #[test]
    fn enabling_encryption_changes_the_review_without_changing_power_levels() {
        let owner = user_id!("@owner:example.org");
        let original = json!({"users":{owner:100}, "events_default":0,
            "events":{"m.room.message":0, "m.reaction":0}, "org.example.keep":{"tags":["lime"]}});
        let levels = powers(&original);
        let review = |encrypted| PermissionEdit {
            id: "events_default".into(),
            previous: thresholds(false, encrypted, &original, &levels).unwrap().remove("events_default").unwrap(),
            level: Int::from(50), default_level: Int::from(0), maximum: Some(Int::from(100)),
        };
        let mut raw = original.clone();
        let stale = review(false).apply(&mut raw, &levels, owner, false, true).unwrap_err();
        assert!(stale.to_string().contains("review the permission again"));
        assert_eq!(raw, original);
        review(true).apply(&mut raw, &levels, owner, false, true).unwrap();
        let mut expected = original;
        expected["events_default"] = json!(50);
        assert_eq!(raw, expected);
    }

    #[test]
    fn equal_override_invalidates_both_event_and_default_reviews() {
        let owner = user_id!("@owner:example.org");
        let mut raw = json!({"users":{owner:100}, "events":{"org.example.flower":37}});
        let levels = powers(&raw);
        let mut rows = thresholds(false, false, &raw, &levels).unwrap();
        let mut review = |key: &str, level| PermissionEdit {
            id: key.into(), previous: rows.remove(key).unwrap(),
            level: Int::from(level), default_level: Int::from(0), maximum: Some(Int::from(100)),
        };
        let topic = review("event/m.room.topic", 50);
        let settings = review("state_default", 0);
        raw["org.example.keep"] = json!({"nested":[true]});
        topic.apply(&mut raw, &levels, owner, false, false).unwrap();
        let expected = json!({"users":{owner:100}, "events":{"org.example.flower":37, "m.room.topic":50},
            "org.example.keep":{"nested":[true]}});
        let latest = powers(&raw);
        for mut edit in [topic, settings] {
            edit.level = Int::from(0);
            assert!(edit.apply(&mut raw, &latest, owner, false, false).is_err());
        }
        assert_eq!(raw, expected);
    }

    #[test]
    fn aliases_are_separate_permission_keys_even_at_the_same_level() {
        let user = user_id!("@editor:example.org");
        let alias = "org.matrix.call.sdp_stream_metadata_changed";
        let stable = "m.call.sdp_stream_metadata_changed";
        let mut raw = json!({"users":{user:50}, "events":{alias:50}});
        let mut rows = thresholds(false, false, &raw, &powers(&raw)).unwrap();
        assert!(!rows.contains_key(&format!("event/{stable}")));
        let id = format!("event/{alias}");
        let edit = PermissionEdit {
            previous: rows.remove(&id).unwrap(), id, level: Int::from(25),
            default_level: Int::from(0), maximum: Some(Int::from(50)),
        };
        raw["events"] = json!({stable:50});
        let levels = powers(&raw);
        assert!(edit.apply(&mut raw, &levels, user, false, false).is_err());
        raw["events"][alias] = json!(50);
        let levels = powers(&raw);
        edit.apply(&mut raw, &levels, user, false, false).unwrap();
        assert_eq!(raw["events"], json!({stable:50, alias:25}));
    }

    #[test]
    fn custom_event_edits_require_current_power_and_an_existing_literal_key() {
        let user = user_id!("@editor:example.org");
        let mut raw = json!({"users":{user:50}, "events":{"org.example.flower":0}});
        let mut edit = PermissionEdit {
            id: "event/org.example.flower".into(), previous: Threshold::saved(Int::from(0)),
            level: Int::from(37), default_level: Int::from(0), maximum: Some(Int::from(50)),
        };
        for change in [
            json!({"events":{"org.example.flower":0, "m.room.power_levels":100}}),
            json!({"users":{user:75}}), json!({"events":{}}), json!({"users_default":5}),
        ] {
            let mut changed = raw.clone();
            changed.as_object_mut().unwrap().extend(change.as_object().unwrap().clone());
            let levels = powers(&changed);
            assert!(edit.apply(&mut changed, &levels, user, true, false).is_err());
        }
        let levels = powers(&raw);
        edit.level = Int::from(51);
        assert!(edit.apply(&mut raw, &levels, user, true, false).is_err());
        edit.level = Int::from(37);
        edit.apply(&mut raw, &levels, user, true, false).unwrap();
        assert_eq!(raw["events"], json!({"org.example.flower":37}));
    }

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

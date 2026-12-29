use anyhow::{Result, bail, ensure};
use matrix_sdk::ruma::{
    OwnedRoomId, RoomVersionId,
    room::{AllowRule, JoinRuleSummary, Restricted},
};
use matrix_sdk::{
    Room, RoomState,
    ruma::events::{
        StateEventType,
        room::{
            guest_access::{GuestAccess, RoomGuestAccessEventContent},
            history_visibility::HistoryVisibility,
            join_rules::JoinRule,
            power_levels::RoomPowerLevels,
        },
    },
};
use serde::Serialize;

pub(super) fn message_level(room: &Room, power: &RoomPowerLevels) -> matrix_sdk::ruma::Int {
    use matrix_sdk::ruma::events::MessageLikeEventType;
    let kind = if RoomAccess::encryption(room) == Some(true) {
        MessageLikeEventType::RoomEncrypted
    } else {
        MessageLikeEventType::RoomMessage
    };
    power.for_message(kind)
}

pub(super) fn can_send_messages(room: &Room, power: &RoomPowerLevels) -> bool {
    !room.is_tombstoned() && power.for_user(room.own_user_id()) >= message_level(room, power)
}

pub(super) fn can_vote(room: &Room, power: &RoomPowerLevels) -> bool {
    let kind = if RoomAccess::encryption(room) == Some(true) {
        matrix_sdk::ruma::events::MessageLikeEventType::RoomEncrypted
    } else {
        "org.matrix.msc3381.poll.response".into()
    };
    power.user_can_send_message(room.own_user_id(), kind)
}

#[derive(Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct Tombstone {
    replacement_room: Option<OwnedRoomId>,
    replaced: bool,
}

// A tombstone alone can point at an unrelated room. Only retire the old
// conversation from navigation when the joined successor links back.
pub(super) fn joined_replacement(room: &Room, id: &matrix_sdk::ruma::RoomId) -> Option<Room> {
    room.client().get_room(id).filter(|next| {
        id != room.room_id() && next.state() == RoomState::Joined
            && next.predecessor_room().is_some_and(|p| p.room_id == room.room_id())
    })
}

impl Tombstone {
    pub(super) fn read(room: &Room) -> Option<Self> {
        room.tombstone_content().map(|event| Self {
            replaced: event.replacement_room.as_ref().is_some_and(|id| joined_replacement(room, id).is_some()),
            replacement_room: event.replacement_room.filter(|id| id != room.room_id()),
        })
    }
}

#[derive(Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RoomAccess {
    join: String,
    history: HistoryVisibility,
    guests: bool,
    pub(crate) encrypted: Option<bool>,
    pub(crate) tombstone: Option<Tombstone>,
    state_encrypted: bool,
    #[serde(flatten)]
    join_versions: JoinRuleVersions,
    pub(crate) allowed_spaces: Vec<OwnedRoomId>,
    can_join_rule: bool,
    can_upgrade: bool,
    can_edit_canonical_alias: bool,
    can_edit_topic: bool,
    pub(crate) can_edit_avatar: bool,
    can_history: bool,
    can_guests: bool,
    can_enable_encryption: bool,
    encryption_force_disabled: bool,
    element_call: Option<bool>,
    can_change_element_call: bool,
}

#[derive(Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct JoinRuleVersions {
    knock_supported: bool,
    restricted_supported: bool,
    knock_upgrade: Option<RoomVersionId>,
    restricted_upgrade: Option<RoomVersionId>,
}

impl JoinRuleVersions {
    pub(super) fn read(
        room: &Room,
        power: &RoomPowerLevels,
        deployment: &crate::config::Deployment,
    ) -> Self {
        let can_edit = |event| power.user_can_send_state(room.own_user_id(), event);
        let version = room.version();
        let rules = version.as_ref().and_then(|v| v.rules());
        let restricted = version != Some(RoomVersionId::V8)
            && rules
                .as_ref()
                .is_some_and(|r| r.authorization.restricted_join_rule);
        let knock = rules.is_some_and(|r| r.authorization.knocking);
        let ask_to_join = deployment.feature_enabled("feature_ask_to_join");
        let offer_upgrade = !room.is_space()
            && version.is_some()
            && room.successor_room().is_none()
            && can_edit(StateEventType::RoomTombstone)
            && can_edit(StateEventType::RoomJoinRules);
        Self {
            knock_supported: ask_to_join && knock,
            restricted_supported: restricted,
            restricted_upgrade: (offer_upgrade && !restricted).then_some(RoomVersionId::V9),
            knock_upgrade: (offer_upgrade && ask_to_join && !knock).then_some(RoomVersionId::V7),
        }
    }

    pub(super) fn required_upgrade(self, rule: &str) -> Option<RoomVersionId> {
        match rule {
            "knock" => self.knock_upgrade,
            "restricted" => self.restricted_upgrade,
            _ => None,
        }
    }
}

impl RoomAccess {
    pub(super) fn encryption(room: &Room) -> Option<bool> {
        let state = room.encryption_state();
        (!state.is_unknown()).then(|| state.is_encrypted())
    }

    pub fn read(
        room: &Room,
        power: &RoomPowerLevels,
        deployment: &crate::config::Deployment,
        encryption_force_disabled: bool,
    ) -> Self {
        let can_edit = |event| power.user_can_send_state(room.own_user_id(), event);
        let rule = room.join_rule().unwrap_or(JoinRule::Invite);
        Self {
            join: rule.as_str().into(),
            allowed_spaces: match JoinRuleSummary::from(rule) {
                JoinRuleSummary::Restricted(r) | JoinRuleSummary::KnockRestricted(r) => {
                    r.allowed_room_ids
                }
                _ => Vec::new(),
            },
            join_versions: JoinRuleVersions::read(room, power, deployment),
            history: room.history_visibility_or_default(),
            guests: room.guest_access() == GuestAccess::CanJoin,
            encrypted: Self::encryption(room),
            tombstone: Tombstone::read(room),
            state_encrypted: room.encryption_state().is_state_encrypted(),
            can_join_rule: can_edit(StateEventType::RoomJoinRules),
            can_upgrade: can_edit(StateEventType::RoomTombstone),
            can_edit_canonical_alias: can_edit(StateEventType::RoomCanonicalAlias),
            can_edit_topic: can_edit(StateEventType::RoomTopic),
            can_edit_avatar: can_edit(StateEventType::RoomAvatar),
            can_history: can_edit(StateEventType::RoomHistoryVisibility),
            can_guests: can_edit(StateEventType::RoomGuestAccess),
            can_enable_encryption: !room.is_space()
                && !encryption_force_disabled
                && can_edit(StateEventType::RoomEncryption),
            encryption_force_disabled,
            element_call: (!room.is_space() && !deployment.element_call.disable)
                .then(|| super::roles::calls_enabled(power)),
            can_change_element_call: can_edit(StateEventType::RoomPowerLevels),
        }
    }

    pub async fn change(
        room: &Room,
        key: &str,
        value: &str,
        deployment: &crate::config::Deployment,
    ) -> Result<()> {
        let policy = room.client().cached_room_encryption_policy().await?;
        let power = if matches!(key, "join" | "restricted" | "history" | "encryption") {
            super::roles::read_levels(room).await?.1
        } else {
            room.power_levels_or_default().await
        };
        let access = Self::read(
            room,
            &power,
            deployment,
            policy["force_disable"] == true,
        );
        let settings = room.privacy_settings();
        match key {
            "read" => room.request_encryption_state().await?,
            "recipients" => {
                ensure!(deployment.setting_defaults.advanced_encryption != Some(false),
                    "recipient settings are disabled by this deployment");
                ensure!(
                    !room.is_space() && access.encrypted == Some(true),
                    "choose an encrypted chat room"
                );
                let choice = match value {
                    "verified" => Some(true),
                    "all" => Some(false),
                    "inherit" => None,
                    _ => bail!("unknown room recipient setting"),
                };
                room.set_trusted_recipient_override(choice).await?;
            }
            "calls" => {
                ensure!(access.element_call.is_some(), "room calls are disabled");
                super::roles::set_calls(room, value.parse()?).await?;
            }
            "encryption" => {
                ensure!(
                    !access.encryption_force_disabled,
                    "your server requires encryption to stay disabled"
                );
                ensure!(
                    access.can_enable_encryption,
                    "your role cannot enable encryption in this room"
                );
                ensure!(
                    access.encrypted == Some(false) && !super::roles::server_encrypted(room).await?,
                    "encryption is already enabled or unavailable"
                );
                let public = super::rooms::current_join_rule(room).await? == JoinRule::Public;
                ensure!(
                    value == if public { "enablePublic" } else { "enable" },
                    "who can join changed; review encryption again"
                );
                room.enable_encryption().await?;
            }
            "join" | "restricted" => {
                ensure!(access.can_join_rule, "your role cannot change who can join");
                let rule = match (key, value) {
                    ("join", "public") => JoinRule::Public,
                    ("join", "invite") => JoinRule::Invite,
                    ("join", "knock") if access.join_versions.knock_supported => JoinRule::Knock,
                    ("restricted", ids)
                        if access.join_versions.restricted_supported
                            || access.join == "restricted" =>
                    {
                        // The first four known spaces are shown in allow-list order.
                        let mut selected: Vec<OwnedRoomId> = serde_json::from_str(ids)?;
                        let mut seen = std::collections::HashSet::new();
                        selected.retain(|id| seen.insert(id.clone()));
                        let client = room.client();
                        for id in &selected {
                            ensure!(
                                access.allowed_spaces.contains(id)
                                    || (id != room.room_id()
                                        && client.get_room(id).is_some_and(
                                            |s| s.is_space() && s.state() == RoomState::Joined
                                        )),
                                "choose a joined space"
                            );
                        }
                        if selected.is_empty() {
                            JoinRule::Invite
                        } else {
                            JoinRule::Restricted(Restricted::new(
                                selected
                                    .into_iter()
                                    .map(AllowRule::room_membership)
                                    .collect(),
                            ))
                        }
                    }
                    _ => bail!("unsupported join rule"),
                };
                if !room.is_space()
                    && rule != JoinRule::Public
                    && access.join == "public"
                    && access.history == HistoryVisibility::WorldReadable
                {
                    ensure!(
                        access.can_history,
                        "your role cannot make room history private"
                    );
                    settings
                        .update_room_history_visibility(HistoryVisibility::Shared)
                        .await?;
                    let (_, power) = super::roles::read_levels(room).await?;
                    ensure!(
                        power.user_can_send_state(room.own_user_id(), StateEventType::RoomJoinRules),
                        "your role cannot change who can join"
                    );
                }
                settings.update_join_rule(rule).await?;
            }
            "history" => {
                ensure!(
                    access.can_history,
                    "your role cannot change history visibility"
                );
                let visibility = match value {
                    "invited" if !room.is_space() => {
                        ensure!(
                            access.encrypted == Some(true)
                                || super::rooms::current_join_rule(room).await? != JoinRule::Public,
                            "members since invited is unavailable in this public room"
                        );
                        HistoryVisibility::Invited
                    }
                    "shared" => HistoryVisibility::Shared,
                    "world_readable"
                        if room.is_space()
                            || (access.join == "public" && access.encrypted == Some(false)) =>
                    {
                        if !room.is_space() {
                            ensure!(
                                !super::roles::server_encrypted(room).await?
                                    && super::rooms::current_join_rule(room).await? == JoinRule::Public,
                                "room access changed; review history visibility again"
                            );
                        }
                        HistoryVisibility::WorldReadable
                    }
                    _ => bail!("this history setting is not available here"),
                };
                settings.update_room_history_visibility(visibility).await?;
            }
            "guests" => {
                ensure!(
                    access.can_guests && access.join == "public",
                    "guest access can only be changed in a public room with sufficient permissions"
                );
                let guests = if value.parse()? {
                    GuestAccess::CanJoin
                } else {
                    GuestAccess::Forbidden
                };
                room.send_state_event(RoomGuestAccessEventContent::new(guests))
                    .await?;
            }
            _ => bail!("unknown access setting"),
        }
        Ok(())
    }
}

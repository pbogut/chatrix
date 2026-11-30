use anyhow::{Result, bail, ensure};
use matrix_sdk::{
    Room,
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

#[derive(Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RoomAccess {
    join: String,
    history: HistoryVisibility,
    guests: bool,
    encrypted: Option<bool>,
    knock_supported: bool,
    can_join_rule: bool,
    can_history: bool,
    can_guests: bool,
}

impl RoomAccess {
    pub fn read(
        room: &Room,
        power: &RoomPowerLevels,
        deployment: &crate::config::Deployment,
    ) -> Self {
        let can_edit = |event| power.user_can_send_state(room.own_user_id(), event);
        let encryption = room.encryption_state();
        Self {
            join: room.join_rule().unwrap_or(JoinRule::Invite).as_str().into(),
            history: room.history_visibility_or_default(),
            guests: room.guest_access() == GuestAccess::CanJoin,
            encrypted: (!encryption.is_unknown()).then(|| encryption.is_encrypted()),
            knock_supported: deployment.feature_enabled("feature_ask_to_join")
                && room
                    .version()
                    .and_then(|v| v.rules())
                    .is_some_and(|r| r.authorization.knocking),
            can_join_rule: can_edit(StateEventType::RoomJoinRules),
            can_history: can_edit(StateEventType::RoomHistoryVisibility),
            can_guests: can_edit(StateEventType::RoomGuestAccess),
        }
    }

    pub async fn change(
        room: &Room,
        key: &str,
        value: &str,
        deployment: &crate::config::Deployment,
    ) -> Result<()> {
        let access = Self::read(room, &room.power_levels_or_default().await, deployment);
        let settings = room.privacy_settings();
        match key {
            "join" => {
                ensure!(access.can_join_rule, "your role cannot change who can join");
                let rule = match value {
                    "public" => JoinRule::Public,
                    "invite" => JoinRule::Invite,
                    "knock" if access.knock_supported => JoinRule::Knock,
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
                }
                settings.update_join_rule(rule).await?;
            }
            "history" => {
                ensure!(
                    access.can_history,
                    "your role cannot change history visibility"
                );
                let visibility = match value {
                    "invited" if !room.is_space() => HistoryVisibility::Invited,
                    "shared" => HistoryVisibility::Shared,
                    "world_readable"
                        if room.is_space()
                            || (access.join == "public" && access.encrypted == Some(false)) =>
                    {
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

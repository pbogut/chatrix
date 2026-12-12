use anyhow::{Result, ensure};
use matrix_sdk::{
    Room,
    deserialized_responses::{MemberEvent, RawAnySyncOrStrippedState},
    room::RoomMember,
    ruma::{
        UserId,
        api::client::state::get_state_event_for_key::v3::{Request, StateEventFormat},
        events::{StateEventType, room::power_levels::RoomPowerLevels},
    },
};
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::HashSet;

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Invitation {
    pub event_id: String,
    name: String,
    sender: String,
    can_revoke: bool,
    #[serde(skip)]
    token: String,
}

fn can_revoke(levels: &RoomPowerLevels, user: &UserId) -> bool {
    levels.for_user(user) > levels.kick
        && levels.user_can_send_state(user, StateEventType::RoomThirdPartyInvite)
}

fn display_name(content: &Value) -> Option<&str> {
    for key in ["key_validity_url", "public_key", "display_name"] {
        if content[key].as_str()?.trim().is_empty() {
            return None;
        }
    }
    content["display_name"].as_str()
}

#[derive(Clone, Serialize)]
pub(super) struct Notice {
    pub revoked: bool,
    pub name: Option<String>,
}

impl Notice {
    pub(super) fn read(event: &matrix_sdk_ui::timeline::EventTimelineItem) -> Option<Self> {
        let raw = event.original_json()?;
        // Empty content revokes an invitation and can fail typed event parsing.
        // Read the name from this event's history, never from current room state.
        let content = raw.get_field::<Value>("content").ok()??;
        if let Some(name) = display_name(&content) {
            return Some(Self {
                revoked: false,
                name: Some(name.into()),
            });
        }
        let name = raw
            .get_field::<Value>("unsigned")
            .ok()
            .flatten()
            .and_then(|unsigned| {
                unsigned["prev_content"]["display_name"]
                    .as_str()
                    .filter(|s| !s.is_empty())
                    .map(str::to_owned)
            });
        Some(Self {
            revoked: true,
            name,
        })
    }
}

pub(super) async fn pending(room: &Room, members: &[RoomMember]) -> Result<Vec<Invitation>> {
    let events = room
        .get_state_events(StateEventType::RoomThirdPartyInvite)
        .await?;
    if events.is_empty() {
        return Ok(Vec::new());
    }
    // Synapse can leave the original state in place after creating a Matrix invitation.
    let redeemed: HashSet<_> = members
        .iter()
        .filter_map(|member| {
            let MemberEvent::Sync(event) = member.event().as_ref() else {
                return None;
            };
            let invite = event.as_original()?.content.third_party_invite.as_ref()?;
            invite.signed.get_field::<String>("token").ok().flatten()
        })
        .collect();
    let can_revoke = can_revoke(&room.power_levels_or_default().await, room.own_user_id());
    let mut pending = Vec::new();
    for event in events {
        let RawAnySyncOrStrippedState::Sync(event) = event else {
            continue;
        };
        let (Some(token), Some(event_id), Some(sender), Some(content)) = (
            event.get_field::<String>("state_key")?,
            event.get_field("event_id")?,
            event.get_field("sender")?,
            event.get_field::<Value>("content")?,
        ) else {
            continue;
        };
        if let Some(name) = display_name(&content)
            && !token.is_empty()
            && !redeemed.contains(&token)
        {
            pending.push(Invitation {
                event_id,
                name: name.into(),
                sender,
                can_revoke,
                token,
            });
        }
    }
    pending.sort_by(|a, b| a.name.cmp(&b.name).then(a.event_id.cmp(&b.event_id)));
    Ok(pending)
}

pub(super) async fn revoke(room: &Room, invite: Invitation) -> Result<()> {
    let (_, levels) = super::roles::read_levels(room).await?;
    ensure!(
        can_revoke(&levels, room.own_user_id()),
        "your role cannot revoke this invitation"
    );
    let mut request = Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomThirdPartyInvite,
        invite.token.clone(),
    );
    request.format = StateEventFormat::Event;
    let current = room.client().send(request).await?.into_event();
    ensure!(
        current.get_field::<String>("event_id")?.as_ref() == Some(&invite.event_id)
            && current
                .get_field::<Value>("content")?
                .as_ref()
                .and_then(display_name)
                .is_some(),
        "invitation changed; review it again"
    );
    room.send_state_event_raw("m.room.third_party_invite", &invite.token, json!({}))
        .await?;
    Ok(())
}

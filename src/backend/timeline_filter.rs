use super::{Actor, Rows, State};
use crate::preferences::{EVENT, TimelineVisibility};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomState,
    ruma::{
        RoomId,
        api::{client::state::get_state_event_for_key, error::ErrorKind},
        serde::Raw,
    },
};
use serde_json::{Map, Value, json};

#[derive(Clone, Copy, Default)]
pub(super) enum Notice {
    #[default]
    Always,
    HiddenState,
    Removed,
    JoinOrLeave,
    Profile {
        name: bool,
        picture: bool,
    },
}

// Named state keys are meaningful for membership, invites, widgets and
// moderation rules. A second key on a singleton is not another room name,
// encryption change, etc.
pub(super) fn hidden_state(kind: &str, key: &str) -> bool {
    match kind {
        "m.room.avatar" | "m.room.canonical_alias" | "m.room.create" | "m.room.encryption"
        | "m.room.guest_access" | "m.room.history_visibility" | "m.room.join_rules"
        | "m.room.name" | "m.room.pinned_events" | "m.room.power_levels" | "m.room.server_acl"
        | "m.room.tombstone" | "m.room.topic" | "io.element.widgets.layout" => !key.is_empty(),
        "m.room.member" | "m.room.third_party_invite" | "im.vector.modular.widgets"
        | "m.call.member" | "org.matrix.msc3401.call.member" | "m.beacon_info"
        | "org.matrix.msc3672.beacon_info" => false,
        _ => !["m.policy.rule.", "m.room.rule.", "org.matrix.mjolnir.rule."].iter().any(|prefix| {
            matches!(kind.strip_prefix(prefix), Some("user" | "room" | "server"))
        }),
    }
}

#[derive(Default, PartialEq)]
pub(super) struct RoomVisibility {
    personal: TimelineVisibility,
    shared: TimelineVisibility,
}

impl RoomVisibility {
    fn effective(&self, state: &State, room: &str) -> TimelineVisibility {
        state
            .appearance
            .timeline
            .or(state
                .appearance
                .room_timelines
                .get(room)
                .copied()
                .unwrap_or_default())
            .or(self.personal)
            .or(state.preferences.timeline)
            .or(self.shared)
            .or(state.setting_defaults.timeline)
    }

    pub(super) async fn read(room: &Room) -> Result<Self> {
        let personal = room.account_data(EVENT.into()).await?.and_then(|event| {
            event
                .get_field::<Map<String, Value>>("content")
                .ok()
                .flatten()
        });
        let shared = super::rooms::link_content(room, EVENT.into(), "").await?;
        Ok(Self {
            personal: personal
                .as_ref()
                .map(TimelineVisibility::from_content)
                .unwrap_or_default(),
            shared: shared
                .as_object()
                .map(TimelineVisibility::from_content)
                .unwrap_or_default(),
        })
    }
}

impl TimelineVisibility {
    pub(super) fn shows(self, notice: Notice, show_hidden: bool) -> bool {
        match notice {
            Notice::Always => true,
            Notice::HiddenState => show_hidden,
            Notice::Removed => self.hide_redactions != Some(true),
            Notice::JoinOrLeave => self.hide_join_leaves != Some(true),
            Notice::Profile { name, picture } => {
                !(name && self.hide_displayname_changes == Some(true)
                    || picture && self.hide_avatar_changes == Some(true))
            }
        }
    }
}

impl State {
    pub(crate) fn timeline_filter(&self) -> TimelineVisibility {
        self.room_visibility.effective(self, &self.selection.room)
    }

    pub(super) fn timeline_rows_mut(&mut self) -> &mut Rows {
        self.filtered_rows.take();
        &mut self.rows
    }

    pub fn timeline_rows(&self) -> &Rows {
        let filter = self.timeline_filter();
        let timezone = self.appearance.timezone();
        if self.appearance.show_hidden_events_in_timeline && timezone.is_none()
            && ![
                filter.hide_redactions,
                filter.hide_join_leaves,
                filter.hide_displayname_changes,
                filter.hide_avatar_changes,
            ]
            .contains(&Some(true))
        {
            return &self.rows;
        }
        self.filtered_rows.get_or_init(|| {
            let visible = self.rows.iter().filter(|r| filter.shows(r.notice, self.appearance.show_hidden_events_in_timeline));
            let Some(zone) = timezone else {
                return visible.cloned().collect();
            };
            // The SDK inserts dividers at system midnight. Rebuild only those
            // virtual rows when this device uses another zone.
            let mut rows = Rows::new();
            let mut last_day = None;
            for row in visible.filter(|r| r.divider != Some("date")) {
                if let Some(day) = row.timestamp.and_then(|ts| crate::timezone::date(ts, zone))
                    && Some(day) != last_day
                {
                    rows.push_back(std::sync::Arc::new(super::Row {
                        id: format!("date:{}", row.id),
                        divider: Some("date"),
                        timestamp: row.timestamp,
                        body: day.to_string(),
                        ..Default::default()
                    }));
                    last_day = Some(day);
                }
                rows.push_back(row.clone());
            }
            rows
        })
    }
}

impl Actor {
    pub(super) async fn room_timeline_settings(
        &self,
        id: &str,
        scope: &str,
        key: &str,
        value: &str,
    ) -> Result<Value> {
        let account = self.account.as_ref().context("sign in first")?;
        let client = &account.client;
        let hidden = if value.is_empty() {
            None
        } else {
            Some(value.parse::<bool>()?)
        };
        if id.is_empty() {
            ensure!(
                matches!(scope, "device" | "read"),
                "choose a room for this override"
            );
            if scope == "device" {
                self.change_device_timeline(&account.directory, "", key, hidden)?;
            }
            let state = self.handle.state.read().unwrap();
            return Ok(
                json!({"device":state.appearance.timeline, "effective":RoomVisibility::default().effective(&state, "")}),
            );
        }
        let room = client
            .get_room(&RoomId::parse(id)?)
            .filter(|r| r.state() == RoomState::Joined && !r.is_space())
            .context("join the room first")?;
        let can_publish = room
            .power_levels_or_default()
            .await
            .user_can_send_state(room.own_user_id(), EVENT.into());
        let mut visibility = RoomVisibility::read(&room).await?;
        if scope == "roomDevice" {
            self.change_device_timeline(&account.directory, id, key, hidden)?;
        } else if scope != "read" {
            let mut content = match scope {
                "personal" => super::media_policy::room_account_content(&room, EVENT).await?,
                "shared" => {
                    ensure!(
                        can_publish,
                        "your role cannot change the room's timeline defaults"
                    );
                    let request = get_state_event_for_key::v3::Request::new(
                        room.room_id().to_owned(),
                        EVENT.into(),
                        String::new(),
                    );
                    match client.send(request).await {
                        Ok(r) => r.into_content().deserialize_as_unchecked()?,
                        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => {
                            Map::new()
                        }
                        Err(e) => return Err(e.into()),
                    }
                }
                _ => anyhow::bail!("unknown timeline setting scope"),
            };
            let mut updated = TimelineVisibility::from_content(&content);
            updated.set(key, hidden)?;
            if let Some(hidden) = hidden {
                content.insert(key.into(), hidden.into());
            } else {
                content.remove(key);
            }
            if scope == "personal" {
                room.set_account_data_raw(EVENT.into(), Raw::new(&content)?.cast_unchecked())
                    .await?;
                visibility.personal = updated;
            } else {
                room.send_state_event_raw(EVENT, "", Value::Object(content))
                    .await?;
                visibility.shared = updated;
            }
        }
        let state = self.handle.state.read().unwrap();
        Ok(
            json!({"personal":visibility.personal,"shared":visibility.shared,"canPublish":can_publish,
            "roomDevice":state.appearance.room_timelines.get(id).copied().unwrap_or_default(),
            "effective":visibility.effective(&state, id)}),
        )
    }

    fn change_device_timeline(
        &self,
        directory: &std::path::Path,
        room: &str,
        key: &str,
        hidden: Option<bool>,
    ) -> Result<()> {
        let appearance =
            crate::appearance::Appearance::change_timeline(directory, room, key, hidden)?;
        self.handle.edit(|s| {
            s.filtered_rows.take();
            s.appearance = appearance;
        });
        Ok(())
    }
}

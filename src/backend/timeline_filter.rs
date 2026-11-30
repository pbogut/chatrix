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
    Removed,
    JoinOrLeave,
    Profile {
        name: bool,
        picture: bool,
    },
}

#[derive(Default, PartialEq)]
pub(super) struct RoomVisibility {
    personal: TimelineVisibility,
    shared: TimelineVisibility,
}

impl RoomVisibility {
    fn effective(&self, state: &State) -> TimelineVisibility {
        self.personal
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
    pub(super) fn shows(self, notice: Notice) -> bool {
        match notice {
            Notice::Always => true,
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
        self.room_visibility.effective(self)
    }

    pub(super) fn timeline_rows_mut(&mut self) -> &mut Rows {
        self.filtered_rows.take();
        &mut self.rows
    }

    pub fn timeline_rows(&self) -> &Rows {
        let filter = self.timeline_filter();
        if ![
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
            self.rows
                .iter()
                .filter(|r| filter.shows(r.notice))
                .cloned()
                .collect()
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
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room = client
            .get_room(&RoomId::parse(id)?)
            .filter(|r| r.state() == RoomState::Joined && !r.is_space())
            .context("join the room first")?;
        let can_publish = room
            .power_levels_or_default()
            .await
            .user_can_send_state(room.own_user_id(), EVENT.into());
        let mut visibility = RoomVisibility::read(&room).await?;
        if scope != "read" {
            ensure!(
                matches!(
                    key,
                    "hideRedactions"
                        | "hideJoinLeaves"
                        | "hideDisplaynameChanges"
                        | "hideAvatarChanges"
                ),
                "unknown timeline setting"
            );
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
            if value.is_empty() {
                content.remove(key);
            } else {
                content.insert(key.into(), value.parse::<bool>()?.into());
            }
            let updated = TimelineVisibility::from_content(&content);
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
            "effective":visibility.effective(&state)}),
        )
    }
}

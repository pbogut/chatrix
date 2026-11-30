use super::{Rows, State};
use crate::preferences::{EVENT, TimelineVisibility};
use anyhow::Result;
use matrix_sdk::Room;
use serde_json::{Map, Value};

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
        self.room_visibility
            .personal
            .or(self.preferences.timeline)
            .or(self.room_visibility.shared)
            .or(self.setting_defaults.timeline)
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

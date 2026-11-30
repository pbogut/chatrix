use super::{Rows, State};
use crate::{config::SettingDefaults, preferences::AccountPreferences};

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

#[derive(Clone, Copy, Default, PartialEq)]
pub(super) struct Filter {
    redactions: bool,
    joins_and_leaves: bool,
    names: bool,
    pictures: bool,
}

impl Filter {
    pub(super) fn effective(account: &AccountPreferences, defaults: &SettingDefaults) -> Self {
        Self {
            redactions: account.hide_redactions.unwrap_or(defaults.hide_redactions),
            joins_and_leaves: account
                .hide_join_leaves
                .unwrap_or(defaults.hide_join_leaves),
            names: account
                .hide_displayname_changes
                .unwrap_or(defaults.hide_displayname_changes),
            pictures: account
                .hide_avatar_changes
                .unwrap_or(defaults.hide_avatar_changes),
        }
    }

    pub(super) fn shows(self, notice: Notice) -> bool {
        match notice {
            Notice::Always => true,
            Notice::Removed => !self.redactions,
            Notice::JoinOrLeave => !self.joins_and_leaves,
            Notice::Profile { name, picture } => !(name && self.names || picture && self.pictures),
        }
    }
}

impl State {
    pub(super) fn timeline_filter(&self) -> Filter {
        Filter::effective(&self.preferences, &self.setting_defaults)
    }

    pub(super) fn timeline_rows_mut(&mut self) -> &mut Rows {
        self.filtered_rows.take();
        &mut self.rows
    }

    pub fn timeline_rows(&self) -> &Rows {
        let filter = self.timeline_filter();
        if filter == Filter::default() {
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

use std::{collections::HashMap, sync::Arc};

use matrix_sdk::ruma::OwnedMxcUri;
use matrix_sdk_ui::timeline::EventTimelineItem;
use serde::Deserialize;

use super::{Row, Rows};
use crate::media::Media;

#[derive(Clone, Default)]
struct Profile {
    name: String,
    avatar: Option<String>,
}

pub(super) struct Change {
    before: Option<Profile>,
    after: Profile,
}

impl Change {
    pub(super) fn read(event: &EventTimelineItem, media: &Media) -> Option<Arc<Self>> {
        #[derive(Deserialize)]
        struct Content {
            membership: String,
            displayname: Option<String>,
            avatar_url: Option<OwnedMxcUri>,
        }
        impl Content {
            fn profile(self, media: &Media) -> Profile {
                Profile {
                    name: self.displayname.unwrap_or_default(),
                    avatar: media.avatar(self.avatar_url),
                }
            }
        }
        #[derive(Deserialize)]
        struct Unsigned {
            prev_content: Option<Content>,
        }
        let json = event.original_json()?;
        // A moderator can change another user's membership. The content of
        // that event isn't the moderator's profile, nor a self-authored rename.
        if json
            .get_field::<String>("state_key")
            .ok()
            .flatten()
            .as_deref()
            != Some(event.sender().as_str())
        {
            return None;
        }
        let content = json.get_field::<Content>("content").ok()??;
        if content.membership != "join" {
            return None;
        }
        let before = json
            .get_field::<Unsigned>("unsigned")
            .ok()
            .flatten()
            .and_then(|u| u.prev_content)
            .map(|p| p.profile(media));
        Some(Arc::new(Self {
            before,
            after: content.profile(media),
        }))
    }
}

/// Reconstruct sender profiles in timeline order, before filtering out
/// membership notices. Timestamps can go backwards on a federated timeline.
pub(super) fn room_rows(rows: &Rows, current: bool) -> impl Iterator<Item = Arc<Row>> + '_ {
    let mut profiles = HashMap::new();
    for row in rows {
        if let Some(change) = &row.profile_change {
            profiles
                .entry(row.sender.as_str())
                .or_insert(change.before.as_ref());
        }
    }
    rows.iter().map(move |row| {
        if let Some(change) = &row.profile_change {
            profiles.insert(&row.sender, Some(&change.after));
        }
        let membership = row.state_event_type.as_deref() == Some("m.room.member");
        if current && !membership {
            return row.clone();
        }
        let Some(profile) = profiles.get(row.sender.as_str()).copied().flatten() else {
            return row.clone();
        };
        let name = if current { &row.name } else { &profile.name };
        if row.avatar == profile.avatar && row.name == *name {
            return row.clone();
        }
        let mut displayed = row.clone();
        let displayed_row = Arc::make_mut(&mut displayed);
        displayed_row.name.clone_from(name);
        displayed_row.avatar.clone_from(&profile.avatar);
        displayed
    })
}

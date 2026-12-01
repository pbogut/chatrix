use std::{collections::HashMap, sync::Arc};

use matrix_sdk::{
    Room,
    event_cache::EventFocusThreadMode,
    ruma::{EventId, OwnedMxcUri, events::StateEvent},
};
use matrix_sdk_ui::timeline::EventTimelineItem;
use serde::Deserialize;

use super::{Row, Rows};
use crate::media::Media;

#[derive(Clone, Default)]
pub(super) struct Profile {
    name: String,
    avatar: Option<String>,
}

pub(super) type ContextProfiles = HashMap<String, Profile>;

pub(super) async fn context_profiles(
    room: &Room,
    target: Option<(&EventId, u16)>,
    media: &Media,
) -> ContextProfiles {
    let Some((target, limit)) = target else {
        return HashMap::new();
    };
    let client = room.client();
    let Some(cache) = client.event_cache() else {
        return HashMap::new();
    };
    // The timeline builder has already opened this cache with the same focus.
    let Ok((focused, _)) = cache
        .event_focused(
            room.room_id(),
            target,
            EventFocusThreadMode::Automatic,
            limit,
        )
        .await
    else {
        return HashMap::new();
    };
    focused
        .context_members()
        .await
        .unwrap_or_default()
        .into_iter()
        .filter_map(|raw| {
            let StateEvent::Original(member) = raw.deserialize().ok()? else {
                return None;
            };
            Some((
                member.state_key.to_string(),
                Profile {
                    name: member.content.displayname.unwrap_or_default(),
                    avatar: media.avatar(member.content.avatar_url),
                },
            ))
        })
        .collect()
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
pub(super) fn room_rows<'a>(
    rows: &'a Rows,
    current: bool,
    context: &'a ContextProfiles,
) -> impl Iterator<Item = Arc<Row>> + 'a {
    let mut profiles = HashMap::new();
    for row in rows {
        if let Some(change) = &row.profile_change {
            profiles
                .entry(row.sender.as_str())
                .or_insert(change.before.as_ref());
        }
    }
    // /context describes the end of the range. If a member changed within
    // that range, their earliest transition supplies the starting profile.
    for (user, profile) in context {
        profiles.entry(user.as_str()).or_insert(Some(profile));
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

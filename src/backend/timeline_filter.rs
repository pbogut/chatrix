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
use std::time::Instant;

#[derive(Clone, Copy, Default)]
pub(super) enum Notice {
    #[default]
    Always,
    HiddenEvent,
    Removed,
    JoinOrLeave,
    Profile {
        name: bool,
        picture: bool,
    },
}

impl Notice {
    pub(super) fn visible(self, filter: TimelineVisibility) -> bool {
        match self {
            Self::Always => true,
            Self::HiddenEvent => false,
            Self::Removed => filter.hide_redactions != Some(true),
            Self::JoinOrLeave => filter.hide_join_leaves != Some(true),
            Self::Profile { name, picture } => {
                !(name && filter.hide_displayname_changes == Some(true)
                    || picture && filter.hide_avatar_changes == Some(true))
            }
        }
    }

    pub(super) fn profile_text(name: bool, picture: bool) -> &'static str {
        match (name, picture) {
            (true, false) => "Changed their display name",
            (false, true) => "Changed their profile picture",
            _ => "Updated their profile",
        }
    }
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

// Account data has no event ID. Matching by value confuses repeated saves
// with older echoes. Trust the cache after a sync started after the PUT.
#[derive(Default)]
pub(super) struct PendingVisibility {
    personal: Option<(Instant, TimelineVisibility)>,
    shared: Option<(Instant, TimelineVisibility)>,
}

impl RoomVisibility {
    pub(super) fn effective(&self, state: &State, room: &str) -> TimelineVisibility {
        // Receipt visibility has personal scopes only, never shared room state.
        let shared = TimelineVisibility {
            hide_read_receipts: None,
            ..self.shared
        };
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
            .or(state.preferences.account_timeline())
            .or(shared)
            .or(state.setting_defaults.timeline)
    }

    async fn read(room: &Room) -> Result<Self> {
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

impl State {
    pub(super) fn acknowledge_visibility(&mut self, requested: Instant) -> bool {
        let mut changed = false;
        self.pending_visibility.retain(|_, pending| {
            for scope in [&mut pending.personal, &mut pending.shared] {
                if scope.is_some_and(|(saved, _)| saved < requested) {
                    *scope = None;
                    changed = true;
                }
            }
            pending.personal.is_some() || pending.shared.is_some()
        });
        changed
    }

    fn apply_pending_visibility(&self, id: &str, current: &mut RoomVisibility) {
        if let Some(pending) = self.pending_visibility.get(id) {
            if let Some((_, saved)) = pending.personal { current.personal = saved; }
            if let Some((_, saved)) = pending.shared { current.shared = saved; }
        }
    }

    pub(super) fn set_room_visibility(&mut self, visibility: RoomVisibility) {
        if self.room_visibility != visibility {
            self.room_visibility = visibility;
            self.filtered_rows.take();
        }
    }

    pub(super) fn count_room_arrivals(
        &mut self,
        client: &matrix_sdk::Client,
        sync: &matrix_sdk::sync::SyncResponse,
    ) {
        use matrix_sdk::ruma::events::{
            AnySyncStateEvent, AnySyncTimelineEvent, SyncStateEvent, TimelineEventType,
            room::member::MembershipChange,
        };
        let Some((id, update)) = sync.rooms.joined.get_key_value(self.selection.room.as_str()) else {
            return;
        };
        if update.timeline.events.is_empty() { return; }
        let Some(room) = client.get_room(id) else { return };
        let rules = room.clone_info().room_version_rules_or_default();
        let filter = self.timeline_filter();
        let count = update.timeline.events.iter().filter(|item| {
            let raw = item.raw();
            if matrix_sdk::serde_helpers::extract_thread_root(raw).is_some() { return false; }
            let Ok(event) = raw.deserialize() else { return false };
            if event.sender() == room.own_user_id()
                || self.ignored_users.iter().any(|id| id == event.sender().as_str())
                || !super::effects::timeline_event(&event, &rules)
            {
                return false;
            }
            if event.is_redacted() { return filter.hide_redactions != Some(true); }
            match &event {
                AnySyncTimelineEvent::State(AnySyncStateEvent::RoomMember(SyncStateEvent::Original(ev))) => match ev.membership_change() {
                    MembershipChange::Joined | MembershipChange::Left | MembershipChange::InvitationAccepted => filter.hide_join_leaves != Some(true),
                    MembershipChange::ProfileChanged { displayname_change, avatar_url_change } =>
                        !(displayname_change.is_some() && filter.hide_displayname_changes == Some(true)
                            || avatar_url_change.is_some() && filter.hide_avatar_changes == Some(true)),
                    _ => true,
                },
                AnySyncTimelineEvent::State(state) if hidden_state(&state.event_type().to_string(), state.state_key()) =>
                    self.appearance.show_hidden_events_in_timeline == Some(true),
                _ if matches!(event.event_type(), TimelineEventType::_Custom(_)) => self.appearance.show_hidden_events_in_timeline == Some(true),
                _ => true,
            }
        }).count();
        self.navigation.received += count as u64;
    }

    pub(super) fn shows_event(&self, filter: TimelineVisibility, row: &super::Row, thread: bool) -> bool {
        // A live poll timeline loads thread events for aggregation. Only a
        // directly targeted question belongs in the main conversation.
        if !thread && !self.navigation.historical && row.thread_root.is_some() {
            return self.navigation.poll.as_ref().is_some_and(|p|
                row.poll.is_some() && row.event_id.as_deref() == Some(p.target()));
        }
        match row.notice {
            Notice::HiddenEvent => self.appearance.show_hidden_events_in_timeline == Some(true)
                && (thread || row.thread_root.is_none())
                && !self.ignored_users.contains(&row.sender),
            notice => notice.visible(filter),
        }
    }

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
        self.filtered_rows.get_or_init(|| {
            let current = self.appearance.current_profiles(&self.preferences, &self.setting_defaults);
            // Keep the SDK's diff indices intact and retain the divider even
            // when its anchor is a membership notice hidden by this account.
            let mut source = self.rows.clone();
            if let Some(watch) = &self.poll_watch {
                watch.correct(&mut source);
            }
            if let Some(poll) = &self.navigation.poll {
                poll.place_end(&mut source, self);
            }
            if let Some(marker) = &self.read_marker {
                marker.place_fallback(&mut source, |r| self.shows_event(filter, r, false));
            }
            let visible = super::sender_profiles::room_rows(&source, current, &self.context_profiles)
                .filter(|r| self.shows_event(filter, r, false));
            // Only visible events establish day boundaries. At the top of a
            // partial page the preceding event may still be on the same day.
            let mut rows = Rows::new();
            let mut last_day = None;
            let mut unread = None;
            for row in visible.filter(|r| r.divider != Some("date")) {
                // The SDK can insert its marker after a midnight divider.
                // Hold it until the first visible incoming event so it comes
                // before that event's date, or disappears at the live edge.
                if row.divider == Some("read") {
                    unread = Some(row);
                    continue;
                }
                let first = rows.is_empty();
                if !row.own && row.event_id.is_some() && let Some(marker) = unread.take() {
                    rows.push_back(marker);
                }
                let day = row.timestamp.and_then(|ts| crate::timezone::date(ts, timezone));
                if let Some(day) = day
                    && Some(day) != last_day
                    && (self.navigation.at_start || !first
                        || row.state_event_type.as_deref() == Some("m.room.create"))
                {
                    rows.push_back(std::sync::Arc::new(super::Row {
                        id: format!("date:{}", row.id),
                        divider: Some("date"),
                        timestamp: row.timestamp,
                        body: day.to_string(),
                        ..Default::default()
                    }));
                }
                last_day = day.or(last_day);
                rows.push_back(row);
            }
            rows
        })
    }
}

impl super::Backend {
    pub(super) async fn read_visibility(&self, room: &Room) -> Result<RoomVisibility> {
        let mut current = RoomVisibility::read(room).await?;
        self.state.read().unwrap().apply_pending_visibility(room.room_id().as_str(), &mut current);
        Ok(current)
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
        ensure!(!account.guest || matches!(scope, "read" | "device" | "roomDevice"),
            "sign in to edit synced timeline settings");
        let hidden = if value.is_empty() {
            None
        } else {
            Some(value.parse::<bool>()?)
        };
        ensure!(
            scope != "shared" || key != "hideReadReceipts",
            "read receipt visibility cannot be set for other members"
        );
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
            .filter(|r| r.state() == RoomState::Joined)
            .context("join the room first")?;
        let can_publish = !account.guest && room
            .power_levels_or_default()
            .await
            .user_can_send_state(room.own_user_id(), EVENT.into());
        let mut visibility = self.handle.read_visibility(&room).await?;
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
            let mut state = self.handle.state.write().unwrap();
            let pending = state.pending_visibility.entry(id.into()).or_default();
            let target = if scope == "personal" { &mut pending.personal } else { &mut pending.shared };
            *target = Some((Instant::now(), updated));
        }
        let state = self.handle.state.read().unwrap();
        Ok(
            json!({"revision":state.room_state_revision,
            "personal":visibility.personal,"shared":visibility.shared,"canPublish":can_publish,
            "device":state.appearance.timeline, "account":state.preferences.timeline,
            "config":state.setting_defaults.timeline,
            "global":RoomVisibility::default().effective(&state, ""),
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::backend::Row;
    use std::sync::Arc;

    fn event(id: &str, day: u64) -> Arc<Row> {
        Arc::new(Row {
            id: id.into(),
            event_id: Some(format!("${id}")),
            timestamp: Some(day * 86_400_000),
            ..Default::default()
        })
    }

    fn divider(kind: &'static str) -> Arc<Row> {
        Arc::new(Row { id: kind.into(), divider: Some(kind), ..Default::default() })
    }

    #[test]
    fn unread_precedes_the_next_visible_date_and_never_ends_a_page() {
        let mut state = State::default();
        let mut hidden = event("hidden", 2);
        Arc::make_mut(&mut hidden).notice = Notice::HiddenEvent;
        state.rows = [divider("date"), event("birch", 1), divider("date"), divider("read"), hidden]
            .into_iter().collect();
        let rows = state.timeline_rows();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].id, "birch");

        state.timeline_rows_mut().extend([divider("date"), event("cedar", 3)]);
        let rows = state.timeline_rows();
        assert_eq!(rows.len(), 4);
        assert_eq!(rows[1].divider, Some("read"));
        assert_eq!(rows[2].divider, Some("date"));
        assert_eq!(rows[2].timestamp, rows[3].timestamp);
        assert_eq!(state.rows.len(), 7);
    }

    #[test]
    fn earlier_messages_decide_whether_the_first_loaded_day_needs_a_label() {
        let mut state = State::default();
        state.rows = [divider("date"), event("cedar", 3)].into_iter().collect();
        assert_eq!(state.timeline_rows()[0].id, "cedar");
        state.timeline_rows_mut().push_front(event("birch", 3));
        assert_eq!(state.timeline_rows().len(), 2);
        state.timeline_rows_mut().push_front(event("alder", 2));
        let rows = state.timeline_rows();
        assert_eq!(rows.len(), 4);
        assert_eq!(rows[1].divider, Some("date"));
        assert_eq!(rows[2].id, "birch");
        assert_eq!(rows[3].id, "cedar");
        let day_id = rows[1].id.clone();
        let mut creation = event("create", 2);
        Arc::make_mut(&mut creation).state_event_type = Some("m.room.create".into());
        state.timeline_rows_mut().push_front(creation);
        let rows = state.timeline_rows();
        assert_eq!(rows[0].divider, Some("date"));
        assert_eq!(rows[3].id, day_id);
    }

    #[test]
    fn delayed_echoes_do_not_undo_later_saves_or_mask_remote_resets() {
        let id = "!garden:example.org";
        let mut state = State::default();
        let hidden = TimelineVisibility { hide_join_leaves: Some(true), ..Default::default() };
        let shown = TimelineVisibility { hide_join_leaves: Some(false), ..Default::default() };
        let start = Instant::now();
        let tick = std::time::Duration::from_secs(1);
        let pending = state.pending_visibility.entry(id.into()).or_default();
        pending.personal = Some((start + tick, hidden));
        pending.shared = Some((start + 3 * tick, shown));
        assert!(!state.acknowledge_visibility(start));
        let mut cached = RoomVisibility { personal: shown, shared: hidden };
        state.apply_pending_visibility(id, &mut cached);
        assert_eq!(cached.personal.hide_join_leaves, Some(true));
        assert_eq!(cached.shared.hide_join_leaves, Some(false));

        // A reset on another device is authoritative only for scopes
        // written before this request began.
        assert!(state.acknowledge_visibility(start + 2 * tick));
        let mut reset = RoomVisibility::default();
        state.apply_pending_visibility(id, &mut reset);
        assert_eq!(reset.personal.hide_join_leaves, None);
        assert_eq!(reset.shared.hide_join_leaves, Some(false));
        assert!(state.acknowledge_visibility(start + 4 * tick));
        assert!(state.pending_visibility.is_empty());
    }
}

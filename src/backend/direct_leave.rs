use super::{Backend, RoomAction};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, Room, RoomState,
    deserialized_responses::RawAnySyncOrStrippedState,
    ruma::{RoomId, UserId, events::StateEventType},
};
use serde::Serialize;
use serde_json::Value;
use std::hash::{DefaultHasher, Hash, Hasher};

const CHANGED: &str = "Membership changed. Review the room again.";

// Only the opaque version crosses the mod boundary. The actor takes the
// expected state from the summary that produced it, never from a later sync.
#[derive(Clone, PartialEq, Serialize)]
#[serde(transparent)]
pub struct LeaveIntent {
    version: String,
    #[serde(skip)]
    room: String,
    #[serde(skip)]
    expected: RoomState,
    #[serde(skip)]
    session: String,
    #[serde(skip)]
    fingerprint: u64,
}

fn fingerprint(event: &Value, own: &UserId, expected: RoomState) -> Option<u64> {
    let membership = match expected {
        RoomState::Joined => "join",
        RoomState::Invited => "invite",
        RoomState::Knocked => "knock",
        _ => return None,
    };
    if event["type"] != "m.room.member"
        || event["state_key"] != own.as_str()
        || event["content"]["membership"] != membership
        || !event["sender"].is_string()
        || (expected == RoomState::Joined && !event["event_id"].is_string())
    {
        return None;
    }
    // Stripped state can omit event IDs and timestamps. Ignore mutable
    // unsigned data such as age, but keep the sender and the entire content.
    let mut hash = DefaultHasher::new();
    for key in [
        "state_key",
        "sender",
        "content",
        "event_id",
        "origin_server_ts",
    ] {
        event[key].hash(&mut hash);
    }
    Some(hash.finish())
}

async fn cached(room: &Room) -> Result<Value> {
    let event = room
        .get_state_event(StateEventType::RoomMember, room.own_user_id().as_str())
        .await?;
    Ok(match event {
        Some(RawAnySyncOrStrippedState::Sync(raw)) => raw.deserialize_as()?,
        Some(RawAnySyncOrStrippedState::Stripped(raw)) => raw.deserialize_as()?,
        None => Value::Null,
    })
}

impl LeaveIntent {
    pub(super) async fn summary(
        room: &Room,
        expected: RoomState,
        session: &str,
    ) -> Result<(Option<Self>, Option<String>)> {
        let event = cached(room).await?;
        let sender = event["sender"].as_str().map(str::to_owned);
        let intent = fingerprint(&event, room.own_user_id(), expected)
            .map(|fingerprint| Self::new(room.room_id(), expected, session, fingerprint));
        Ok((intent, sender))
    }

    fn new(id: &RoomId, expected: RoomState, session: &str, fingerprint: u64) -> Self {
        Self {
            version: matrix_sdk::ruma::TransactionId::new().to_string(),
            room: id.to_string(),
            session: session.to_owned(),
            expected,
            fingerprint,
        }
    }

    fn reuse(&mut self, old: &Self) {
        if self.room == old.room
            && self.session == old.session
            && self.expected == old.expected
            && self.fingerprint == old.fingerprint
        {
            self.version.clone_from(&old.version);
        }
    }

    fn check(&self, event: &Value, own: &UserId) -> Result<()> {
        ensure!(
            fingerprint(event, own, self.expected) == Some(self.fingerprint),
            CHANGED
        );
        Ok(())
    }

    // A verification read can see a withdrawal before normal sync. Retire
    // that decision for every queued caller, even on an identical reinvite.
    fn retire(&self, state: &mut super::State) {
        for row in &mut state.other_rooms {
            if row.leave.as_ref() == Some(self) {
                row.leave = None;
                state.awaiting_leave_sync.insert(row.id.clone());
            }
        }
    }

    fn verify(&self, event: &Value, own: &UserId, state: &mut super::State) -> Result<()> {
        self.check(event, own).inspect_err(|_| self.retire(state))
    }

    fn begin_pending_write(&self, state: &mut super::State) -> Result<()> {
        state.leave_intent(&self.room, Some(&self.version))?;
        self.retire(state);
        Ok(())
    }

    fn recover_pending_write(&self, state: &mut super::State) {
        if state.applying_leave_updates.contains_key(&self.room)
            || !state.awaiting_leave_sync.remove(&self.room)
        {
            return;
        }
        if let Some(row) = state.other_rooms.iter_mut().find(|row| row.id == self.room) {
            let mut fresh = self.clone();
            fresh.version = matrix_sdk::ruma::TransactionId::new().to_string();
            row.leave = Some(fresh);
        }
    }

    pub(super) async fn execute(self, handle: &Backend, client: &Client) -> Result<()> {
        handle.leave_action(&self.room, Some(&self.version))?;
        let Some(room) = client
            .get_room(&RoomId::parse(&self.room)?)
            .filter(|room| room.state() == self.expected)
        else {
            handle.edit(|state| self.retire(state));
            anyhow::bail!(CHANGED);
        };
        if self.expected == RoomState::Joined
            && let Some(pending) = super::leaving::pending_send(&room).await?
        {
            anyhow::bail!(
                "{}",
                pending["message"]
                    .as_str()
                    .unwrap_or("Unsent messages in this room")
            );
        }
        let own = room.own_user_id();
        let current = self
            .server_event(&room)
            .await
            .context("Could not verify membership")?;
        let verify = |event: &Value| {
            self.verify(event, own, &mut handle.state.write().unwrap())
                .inspect_err(|_| {
                    let _ = handle.wake.try_send(());
                })
        };
        verify(&current)?;
        verify(&cached(&room).await?)?;
        handle.leave_action(&self.room, Some(&self.version))?;
        if self.expected == RoomState::Joined {
            room.leave_only_this_room(self.expected).await?;
            return Ok(());
        }
        // A successful HTTP leave can still return an SDK storage error.
        // Consume before dispatch. Never replay the write on an ambiguous
        // failure; only offer a new review after fresh evidence.
        self.begin_pending_write(&mut handle.state.write().unwrap())?;
        if let Err(error) = room.leave_only_this_room(self.expected).await {
            if room.state() == self.expected
                && let Ok(event) = self.server_event(&room).await
                && self.check(&event, own).is_ok()
            {
                handle.edit(|state| self.recover_pending_write(state));
            }
            return Err(error.into());
        }
        Ok(())
    }

    async fn server_event(&self, room: &Room) -> Result<Value> {
        use matrix_sdk::ruma::api::client::{
            filter::{FilterDefinition, RoomEventFilter},
            state::get_state_event_for_key::v3 as state,
            sync::sync_events::v3 as sync,
        };
        let client = room.client();
        let once = client
            .request_config()
            .disable_retry()
            .timeout(std::time::Duration::from_secs(8));
        let id = room.room_id();
        let own = room.own_user_id();
        if self.expected == RoomState::Joined {
            let mut request =
                state::Request::new(id.to_owned(), StateEventType::RoomMember, own.to_string());
            request.format = state::StateEventFormat::Event;
            let response = client.send(request).with_request_config(once).await?;
            return Ok(response.into_event().deserialize_as()?);
        }

        // Invitees and knockers usually can't read /state. Read just this
        // room without advancing the SDK sync token or processing the reply.
        let mut filter = FilterDefinition::ignore_all();
        filter.room.rooms = Some(vec![id.to_owned()]);
        filter.room.ephemeral = RoomEventFilter::ignore_all();
        filter.room.account_data = RoomEventFilter::ignore_all();
        filter.room.state.types = Some(vec!["m.room.member".into()]);
        // Synapse briefly caches identical initial syncs. Give each check
        // a distinct filter while excluding ordinary timeline events.
        filter.room.timeline.types = Some(vec![format!(
            "org.chatrix.leave.{}",
            matrix_sdk::ruma::TransactionId::new()
        )]);
        let mut request = sync::Request::new();
        request.filter = Some(filter.into());
        request.set_presence = matrix_sdk::ruma::presence::PresenceState::Offline;
        let rooms = client.send(request).with_request_config(once).await?.rooms;
        let events = match self.expected {
            RoomState::Invited => rooms.invite.get(id).map(|r| &r.invite_state.events),
            RoomState::Knocked => rooms.knock.get(id).map(|r| &r.knock_state.events),
            _ => anyhow::bail!(CHANGED),
        };
        // A successful sync without the pending membership is evidence of
        // a change. Keep that distinct from a failed verification request.
        let mut member = None;
        for raw in events.into_iter().flatten() {
            let event: Value = raw.deserialize_as()?;
            if event["type"] == "m.room.member" && event["state_key"] == own.as_str() {
                if member.is_some() {
                    return Ok(Value::Null);
                }
                member = Some(event);
            }
        }
        Ok(member.unwrap_or(Value::Null))
    }
}

#[derive(Default)]
pub(super) struct LeaveUpdate {
    sequence: u64,
    membership_changed: bool,
}

fn own_member<T>(event: &matrix_sdk::ruma::serde::Raw<T>, own: &str) -> bool {
    event
        .get_field::<String>("state_key")
        .ok()
        .flatten()
        .as_deref()
        == Some(own)
        && event.get_field::<String>("type").ok().flatten().as_deref() == Some("m.room.member")
}

impl super::State {
    fn invalidate_joined_leaves(
        updates: &std::collections::HashMap<String, LeaveUpdate>,
        joined: &mut [super::Room],
    ) {
        for row in joined {
            if updates
                .get(&row.id)
                .is_some_and(|update| update.membership_changed)
            {
                row.leave = None;
            }
        }
    }

    // Reconcile under the publication lock so a refresh already in flight
    // cannot bring back a version retired by the sync task.
    pub(super) fn reuse_leave_versions(
        &mut self,
        joined: &mut [super::Room],
        other: &mut [super::OtherRoom],
    ) {
        // Only publication acknowledges the rebuild. A failed room read
        // must leave it pending for the next sync, even an empty one.
        self.leave_refresh_needed = false;
        // Local actions such as changing a favourite also rebuild summaries.
        // Don't offer a fresh review from a cache known to be out of date.
        Self::invalidate_joined_leaves(&self.applying_leave_updates, joined);
        for row in other.iter_mut() {
            if self.awaiting_leave_sync.contains(&row.id)
                || self.applying_leave_updates.contains_key(&row.id)
            {
                row.leave = None;
            }
        }
        let previous: std::collections::HashMap<_, _> = self
            .rooms
            .iter()
            .filter_map(|r| r.leave.as_ref())
            .chain(self.visible_other_rooms().filter_map(|r| r.leave.as_ref()))
            .map(|intent| (&intent.room, intent))
            .collect();
        for intent in joined
            .iter_mut()
            .filter_map(|r| r.leave.as_mut())
            .chain(other.iter_mut().filter_map(|r| r.leave.as_mut()))
        {
            if let Some(old) = previous.get(&intent.room) {
                intent.reuse(old);
            }
        }
    }
    // The actor can be busy while sync observes a withdrawal and a new
    // invitation with identical stripped fields. Retire the version now.
    pub(super) fn invalidate_leaves(
        &mut self,
        rooms: &matrix_sdk::ruma::api::client::sync::sync_events::v3::Rooms,
    ) {
        self.leave_sync_sequence += 1;
        use matrix_sdk::ruma::api::client::sync::sync_events::v3::State;
        // A pending row can still be under construction, so include joins
        // even when the previous summary contains no invitation.
        for id in rooms
            .invite
            .keys()
            .chain(rooms.knock.keys())
            .chain(rooms.leave.keys())
        {
            self.applying_leave_updates.insert(
                id.to_string(),
                LeaveUpdate {
                    sequence: self.leave_sync_sequence,
                    membership_changed: true,
                },
            );
        }
        for (id, room) in &rooms.join {
            let update = self
                .applying_leave_updates
                .entry(id.to_string())
                .or_default();
            update.sequence = self.leave_sync_sequence;
            let state = match &room.state {
                State::Before(events) | State::After(events) => events,
                _ => {
                    update.membership_changed = true;
                    continue;
                }
            };
            update.membership_changed |= state.events.iter().any(|e| own_member(e, &self.user))
                || room
                    .timeline
                    .events
                    .iter()
                    .any(|e| own_member(e, &self.user));
        }
        Self::invalidate_joined_leaves(&self.applying_leave_updates, &mut self.rooms);
        for row in &mut self.other_rooms {
            if self.applying_leave_updates.contains_key(&row.id) {
                row.leave = None;
            }
        }
    }

    // Keep the affected IDs across failed attempts. A successful retry
    // may skip a duplicate token and yield an empty room delta.
    pub(super) fn finish_leave_sync(&mut self, through: u64) -> bool {
        // Run on the actor, after any in-flight summary has published.
        // Never release a later update still being processed by the SDK.
        let mut refresh = self.other_rooms.iter().any(|row| {
            self.applying_leave_updates
                .get(&row.id)
                .is_some_and(|update| update.sequence <= through)
        });
        self.applying_leave_updates.retain(|id, update| {
            if update.sequence > through {
                return true;
            }
            refresh |= update.membership_changed;
            refresh |= self.awaiting_leave_sync.remove(id);
            false
        });
        self.leave_refresh_needed |= refresh;
        self.leave_refresh_needed
    }

    fn leave_intent(&self, id: &str, version: Option<&str>) -> Result<&LeaveIntent> {
        let mut matches = self
            .rooms
            .iter()
            .filter(|r| r.id == id)
            .map(|r| &r.leave)
            .chain(
                self.visible_other_rooms()
                    .filter(|r| r.id == id)
                    .map(|r| &r.leave),
            );
        let intent = matches.next().and_then(Option::as_ref).context(CHANGED)?;
        ensure!(
            matches.next().is_none() && version.is_none_or(|v| v == intent.version),
            CHANGED
        );
        Ok(intent)
    }
}

impl Backend {
    // Called synchronously by the bridge, including for one-argument mods.
    pub fn leave_action(&self, id: &str, version: Option<&str>) -> Result<RoomAction> {
        let state = self.state.read().unwrap();
        let intent = state.leave_intent(id, version)?;
        ensure!(
            self.media.session_id().as_deref() == Some(&intent.session),
            "session changed"
        );
        Ok(RoomAction::Leave(intent.clone()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::ruma::api::client::sync::sync_events::v3::Rooms;
    use matrix_sdk::ruma::{room_id, user_id};
    use serde_json::json;

    fn event(kind: &str) -> Value {
        json!({"type":"m.room.member", "sender":"@ivy:test", "state_key":"@bob:test",
            "content":{"membership":kind}, "event_id":"$first"})
    }

    #[test]
    fn queued_intent_rejects_different_memberships_and_rejoins() {
        let own = user_id!("@bob:test");
        for (kind, state) in [
            ("join", RoomState::Joined),
            ("invite", RoomState::Invited),
            ("knock", RoomState::Knocked),
        ] {
            let original = event(kind);
            let intent = LeaveIntent::new(
                room_id!("!one:test"),
                state,
                "session",
                fingerprint(&original, own, state).unwrap(),
            );
            assert!(intent.check(&original, own).is_ok());
            for other in ["join", "invite", "knock", "leave", "ban"] {
                assert_eq!(intent.check(&event(other), own).is_ok(), kind == other);
            }
            let mut replacement = original;
            replacement["event_id"] = json!("$second");
            assert!(intent.check(&replacement, own).is_err());
            assert!(intent.check(&event(kind), user_id!("@ivy:test")).is_err());
        }
    }

    #[test]
    fn stripped_invite_tracks_inviter_and_reason_but_not_age() {
        let own = user_id!("@bob:test");
        let mut invite = event("invite");
        invite.as_object_mut().unwrap().remove("event_id");
        let read = |raw: &Value| fingerprint(raw, own, RoomState::Invited).unwrap();
        let first = read(&invite);
        invite["unsigned"] = json!({"age":400});
        assert_eq!(first, read(&invite));
        invite["sender"] = json!("@fern:test");
        assert_ne!(first, read(&invite));
        invite["sender"] = json!("@ivy:test");
        invite["content"]["reason"] = json!("another invitation");
        assert_ne!(first, read(&invite));
        assert!(fingerprint(&Value::Null, own, RoomState::Invited).is_none());
    }

    #[test]
    fn sync_retires_a_decline_even_if_the_actor_only_sees_an_identical_reinvite() {
        let room = room_id!("!one:test");
        let row = || {
            super::super::OtherRoom::test_invitation(
                room.to_string(),
                LeaveIntent::new(room, RoomState::Invited, "session", 1),
            )
        };
        let mut state = super::super::State::default();
        state.other_rooms.push(row());
        let first = state.other_rooms[0].leave.as_ref().unwrap().version.clone();
        let mut unchanged = [row()];
        state.reuse_leave_versions(&mut [], &mut unchanged);
        assert_eq!(unchanged[0].leave.as_ref().unwrap().version, first);
        let mut refresh = [row()];
        let mut rooms = Rooms::default();
        rooms.leave.insert(room.to_owned(), Default::default());
        state.invalidate_leaves(&rooms);
        assert!(state.other_rooms[0].leave.is_none());
        assert!(state.finish_leave_sync(state.leave_sync_sequence));
        state.reuse_leave_versions(&mut [], &mut refresh);
        assert_ne!(refresh[0].leave.as_ref().unwrap().version, first);
    }

    #[test]
    fn pending_write_consumes_version_even_when_local_storage_fails() {
        let room = room_id!("!one:test");
        let intent = LeaveIntent::new(room, RoomState::Invited, "session", 1);
        let mut state = super::super::State::default();
        state
            .other_rooms
            .push(super::super::OtherRoom::test_invitation(
                room.to_string(),
                intent.clone(),
            ));
        intent.begin_pending_write(&mut state).unwrap();
        assert!(intent.begin_pending_write(&mut state).is_err());
        assert!(state.leave_intent(room.as_str(), None).is_err());
        intent.recover_pending_write(&mut state);
        assert!(intent.begin_pending_write(&mut state).is_err());
        assert!(state.leave_intent(room.as_str(), None).is_ok());
    }

    #[test]
    fn incoming_membership_transitions_invalidate_joined_reviews_before_sdk_processing() {
        let id = room_id!("!one:test");
        let mut state = super::super::State::default();
        state.user = "@bob:test".into();
        let mut rooms = Rooms::default();
        let joined = rooms.join.entry(id.to_owned()).or_default();
        let mut peer = event("join");
        peer["state_key"] = json!("@ivy:test");
        joined
            .timeline
            .events
            .push(serde_json::from_value(peer).unwrap());
        state.invalidate_leaves(&rooms);
        assert!(!state.finish_leave_sync(state.leave_sync_sequence));
        rooms
            .join
            .get_mut(id)
            .unwrap()
            .timeline
            .events
            .push(serde_json::from_value(event("join")).unwrap());
        state.invalidate_leaves(&rooms);
        assert!(state.applying_leave_updates[id.as_str()].membership_changed);
        assert!(state.finish_leave_sync(state.leave_sync_sequence));
        rooms.join.clear();
        rooms.invite.insert(id.to_owned(), Default::default());
        state.invalidate_leaves(&rooms);
        assert!(state.applying_leave_updates[id.as_str()].membership_changed);
    }

    #[test]
    fn join_blocks_an_unpublished_invite_through_failed_sync_and_empty_retry() {
        let room = room_id!("!one:test");
        let mut state = super::super::State::default();
        let mut publishing = [super::super::OtherRoom::test_invitation(
            room.to_string(),
            LeaveIntent::new(room, RoomState::Invited, "session", 1),
        )];
        let earlier = state.leave_sync_sequence;
        let mut rooms = Rooms::default();
        rooms.join.insert(room.to_owned(), Default::default());
        state.invalidate_leaves(&rooms);
        assert!(!state.finish_leave_sync(earlier));
        state.reuse_leave_versions(&mut [], &mut publishing);
        assert!(publishing[0].leave.is_none());
        state.other_rooms = publishing.into();
        state.invalidate_leaves(&Rooms::default());
        assert!(state.finish_leave_sync(state.leave_sync_sequence));
    }

    #[test]
    fn failed_sync_blocks_only_affected_reviews_until_a_successful_empty_retry() {
        let room = room_id!("!one:test");
        let intent = LeaveIntent::new(room, RoomState::Invited, "session", 1);
        let mut state = super::super::State::default();
        state
            .other_rooms
            .push(super::super::OtherRoom::test_invitation(
                room.to_string(),
                intent.clone(),
            ));
        let incoming = |id: &RoomId| {
            let mut rooms = Rooms::default();
            rooms.invite.insert(id.to_owned(), Default::default());
            rooms
        };
        state.invalidate_leaves(&incoming(room_id!("!other:test")));
        assert!(
            state
                .leave_intent(room.as_str(), Some(&intent.version))
                .is_ok()
        );
        assert!(
            intent
                .verify(&Value::Null, user_id!("@bob:test"), &mut state)
                .is_err()
        );
        assert!(state.awaiting_leave_sync.contains(room.as_str()));
        state.invalidate_leaves(&incoming(room));
        assert!(
            state
                .leave_intent(room.as_str(), Some(&intent.version))
                .is_err()
        );
        let row = || {
            super::super::OtherRoom::test_invitation(
                room.to_string(),
                LeaveIntent::new(room, RoomState::Invited, "session", 1),
            )
        };
        let mut stale = [row()];
        state.reuse_leave_versions(&mut [], &mut stale);
        assert!(stale[0].leave.is_none());
        // The SDK failed after persisting the token. No room IDs are
        // delivered on retry, but the actor must still rebuild summaries.
        state.invalidate_leaves(&Rooms::default());
        assert!(state.finish_leave_sync(state.leave_sync_sequence));
        assert!(!state.awaiting_leave_sync.contains(room.as_str()));
        // A failed summary read returns before publication. The next
        // successful sync must retry the rebuild even without a delta.
        assert!(state.finish_leave_sync(state.leave_sync_sequence));
        let mut refreshed = [row()];
        state.reuse_leave_versions(&mut [], &mut refreshed);
        assert!(!state.finish_leave_sync(state.leave_sync_sequence));
        assert_ne!(refreshed[0].leave.as_ref().unwrap().version, intent.version);
        state.other_rooms = refreshed.into();
        state.invalidate_leaves(&incoming(room));
        assert!(state.leave_intent(room.as_str(), None).is_err());
        let mut stale = [row()];
        state.reuse_leave_versions(&mut [], &mut stale);
        assert!(stale[0].leave.is_none());
    }

    #[test]
    fn verification_retires_both_queued_declines_before_sync_resumes() {
        let room = room_id!("!one:test");
        let own = user_id!("@bob:test");
        let mut invite = event("invite");
        invite.as_object_mut().unwrap().remove("event_id");
        let fingerprint = fingerprint(&invite, own, RoomState::Invited).unwrap();
        let row = || {
            super::super::OtherRoom::test_invitation(
                room.to_string(),
                LeaveIntent::new(room, RoomState::Invited, "session", fingerprint),
            )
        };
        let mut state = super::super::State::default();
        state.other_rooms.push(row());
        let first = state.leave_intent(room.as_str(), None).unwrap().clone();
        let second = first.clone();
        assert!(first.verify(&Value::Null, own, &mut state).is_err());
        assert!(second.check(&invite, own).is_ok());
        assert!(
            state
                .leave_intent(room.as_str(), Some(&second.version))
                .is_err()
        );

        let mut refreshed = [row()];
        state.reuse_leave_versions(&mut [], &mut refreshed);
        state.other_rooms = refreshed.into();
        assert!(state.leave_intent(room.as_str(), None).is_err());
        let mut rooms = Rooms::default();
        rooms.invite.insert(room.to_owned(), Default::default());
        state.invalidate_leaves(&rooms);
        assert!(state.finish_leave_sync(state.leave_sync_sequence));
        let mut reinvited = [row()];
        state.reuse_leave_versions(&mut [], &mut reinvited);
        state.other_rooms = reinvited.into();
        assert!(first.verify(&Value::Null, own, &mut state).is_err());
        assert!(
            state
                .leave_intent(room.as_str(), Some(&second.version))
                .is_err()
        );
        assert!(state.leave_intent(room.as_str(), None).is_ok());
    }

    #[test]
    fn version_only_survives_continuous_membership_in_same_room_and_session() {
        let one = room_id!("!one:test");
        let first = LeaveIntent::new(one, RoomState::Invited, "a", 1);
        let refresh = |room: &RoomId, state, session: &str, fingerprint| {
            let mut next = LeaveIntent::new(room, state, session, fingerprint);
            next.reuse(&first);
            next.version
        };
        assert_eq!(first.version, refresh(one, RoomState::Invited, "a", 1));
        assert_ne!(
            first.version,
            refresh(room_id!("!two:test"), RoomState::Invited, "a", 1)
        );
        assert_ne!(first.version, refresh(one, RoomState::Invited, "b", 1));
        assert_ne!(first.version, refresh(one, RoomState::Knocked, "a", 1));
        assert_ne!(first.version, refresh(one, RoomState::Invited, "a", 2));
        assert_ne!(
            first.version,
            LeaveIntent::new(one, RoomState::Invited, "a", 1).version
        );
        assert_eq!(serde_json::to_value(&first).unwrap(), json!(first.version));
    }
}

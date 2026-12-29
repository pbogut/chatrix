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

    pub(super) async fn execute(self, handle: &Backend, client: &Client) -> Result<()> {
        let room = client
            .get_room(&RoomId::parse(&self.room)?)
            .context(CHANGED)?;
        handle.leave_action(&self.room, Some(&self.version))?;
        ensure!(room.state() == self.expected, CHANGED);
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
        self.check(&current, own)?;
        self.check(&cached(&room).await?, own)?;
        handle.leave_action(&self.room, Some(&self.version))?;
        room.leave_only_this_room(self.expected).await?;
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
            RoomState::Invited => &rooms.invite.get(id).context(CHANGED)?.invite_state.events,
            RoomState::Knocked => &rooms.knock.get(id).context(CHANGED)?.knock_state.events,
            _ => anyhow::bail!(CHANGED),
        };
        let mut member = None;
        for raw in events {
            let event: Value = raw.deserialize_as()?;
            if event["type"] == "m.room.member" && event["state_key"] == own.as_str() {
                ensure!(member.is_none(), CHANGED);
                member = Some(event);
            }
        }
        member.context(CHANGED)
    }
}

impl super::State {
    // Reconcile under the publication lock so a refresh already in flight
    // cannot bring back a version retired by the sync task.
    pub(super) fn reuse_leave_versions(
        &self,
        joined: &mut [super::Room],
        other: &mut [super::OtherRoom],
    ) {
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
    pub(super) fn invalidate_pending_leaves(&mut self, sync: &matrix_sdk::sync::SyncResponse) {
        let updates = &sync.rooms;
        for row in &mut self.other_rooms {
            if row.leave.is_some()
                && let Ok(id) = <&RoomId>::try_from(row.id.as_str())
                && (updates.left.contains_key(id)
                    || updates.joined.contains_key(id)
                    || updates.invited.contains_key(id)
                    || updates.knocked.contains_key(id))
            {
                row.leave = None;
            }
        }
    }
}

impl Backend {
    // Called synchronously by the bridge, including for one-argument mods.
    pub fn leave_action(&self, id: &str, version: Option<&str>) -> Result<RoomAction> {
        let state = self.state.read().unwrap();
        let mut matches = state
            .rooms
            .iter()
            .filter(|r| r.id == id)
            .map(|r| &r.leave)
            .chain(
                state
                    .visible_other_rooms()
                    .filter(|r| r.id == id)
                    .map(|r| &r.leave),
            );
        let intent = matches.next().and_then(Option::as_ref).context(CHANGED)?;
        ensure!(
            matches.next().is_none() && version.is_none_or(|v| v == intent.version),
            CHANGED
        );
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
        let mut sync = matrix_sdk::sync::SyncResponse::default();
        sync.rooms.left.insert(room.to_owned(), Default::default());
        state.invalidate_pending_leaves(&sync);
        assert!(state.other_rooms[0].leave.is_none());
        state.reuse_leave_versions(&mut [], &mut refresh);
        assert_ne!(refresh[0].leave.as_ref().unwrap().version, first);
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

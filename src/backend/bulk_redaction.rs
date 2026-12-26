use super::{Backend, Event, RoomListPage, State};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    deserialized_responses::TimelineEvent,
    ruma::{OwnedEventId, OwnedTransactionId, TransactionId},
};
use serde_json::{Value, json};
use std::{collections::HashSet, sync::Arc};

// Keep successful redactions out of a second review while sync catches up.
// The lock covers just this open profile, not the Matrix actor or UI state.
pub(super) type Redactions = Arc<tokio::sync::Mutex<HashSet<OwnedEventId>>>;

pub(super) struct Review {
    room: String,
    id: OwnedTransactionId,
    messages: Vec<OwnedEventId>,
    system: Vec<OwnedEventId>,
}

impl Review {
    fn new(room: &str, user: &str, events: Vec<TimelineEvent>) -> Self {
        let mut messages = Vec::new();
        let mut system = Vec::new();
        for event in events {
            let Some(id) = event.event_id() else { continue };
            if !event.sender().is_some_and(|sender| sender.as_str() == user) {
                continue;
            }
            let raw = event.raw();
            let Ok(Some(kind)) = raw.get_field::<String>("type") else {
                continue;
            };
            // These room events must survive even an explicit request to remove state.
            if matches!(
                kind.as_str(),
                "m.room.redaction" | "m.room.create" | "m.room.server_acl" | "m.room.encryption"
            ) || raw
                .get_field::<Value>("unsigned")
                .ok()
                .flatten()
                .is_some_and(|u| u.get("redacted_because").is_some())
            {
                continue;
            }
            match raw.get_field::<String>("state_key") {
                Ok(Some(_)) => system.push(id.to_owned()),
                Ok(None) => messages.push(id.to_owned()),
                Err(_) => continue,
            }
        }
        Self {
            room: room.into(),
            id: TransactionId::new(),
            messages,
            system,
        }
    }
}

impl State {
    fn can_remove_recent(&self, room: &str) -> bool {
        !self.guest
            && self.selection.room == room
            && !matches!(self.room_list_page, RoomListPage::LinkedRoom(_))
            && self
                .rooms
                .iter()
                .any(|r| r.id == room && !r.space && r.can_redact_others)
    }

    pub(super) fn check_removal_review(&mut self) {
        if let Some(card) = &self.profile
            && let Some(review) = &card.removal
            && !self.can_remove_recent(&review.room)
        {
            self.profile.as_mut().unwrap().removal = None;
        }
    }
}

impl Backend {
    pub async fn recent_messages(
        &self,
        room: String,
        user: String,
        confirmation: Option<(String, bool)>,
    ) -> Result<Value> {
        let (reply, result) = tokio::sync::oneshot::channel();
        self.tx
            .send(Event::RecentMessages {
                room,
                user,
                confirmation,
                reply,
            })
            .map_err(|_| anyhow::anyhow!("Matrix worker stopped"))?;
        result.await?
    }
}

pub(super) async fn execute(
    handle: &Backend,
    room: Room,
    user: String,
    confirmation: Option<(String, bool)>,
) -> Result<Value> {
    let id = room.room_id().as_str();
    let current = || -> Result<_> {
        let state = handle.state.read().unwrap();
        ensure!(
            state.can_remove_recent(id),
            "you cannot remove recent messages in this room"
        );
        let card = state
            .profile
            .as_ref()
            .filter(|p| p.person.id == user)
            .context("profile changed")?;
        Ok((card.lookup.clone(), card.redactions.clone()))
    };
    let (lookup, redactions) = current()?;
    let mut submitted = redactions
        .try_lock()
        .context("message removal already in progress")?;
    let Some((token, preserve)) = confirmation else {
        let client = room.client();
        let (cache, _handle) = client
            .event_cache()
            .context("room history unavailable")?
            .room(room.room_id())
            .await?;
        let mut review = Review::new(id, &user, cache.events().await?);
        review.messages.retain(|event| !submitted.contains(event));
        review.system.retain(|event| !submitted.contains(event));
        let summary = json!({"review":review.id, "messages":review.messages.len(), "system":review.system.len()});
        let mut state = handle.state.write().unwrap();
        ensure!(state.can_remove_recent(id), "room permissions changed");
        let card = state
            .profile
            .as_mut()
            .filter(|p| p.lookup == lookup)
            .context("profile changed")?;
        card.removal = Some(review);
        return Ok(summary);
    };

    // Consume this exact snapshot once. Later messages are never added to it.
    let mut review = {
        let mut state = handle.state.write().unwrap();
        let card = state
            .profile
            .as_mut()
            .filter(|p| p.lookup == lookup)
            .context("profile changed")?;
        card.removal
            .take_if(|r| r.room == id && r.id.as_str() == token)
            .context("review recent messages again")?
    };
    if !preserve {
        review.messages.append(&mut review.system);
    }
    ensure!(!review.messages.is_empty(), "no messages selected");
    let mut removed = 0;
    for event in review.messages {
        let (_, levels) = super::roles::read_levels(&room)
            .await
            .with_context(|| format!("stopped after {removed} removals"))?;
        ensure!(
            levels.user_can_redact_event_of_other(room.own_user_id()),
            "room permissions changed after {removed} removals"
        );
        let (active, _) = current().with_context(|| format!("stopped after {removed} removals"))?;
        ensure!(active == lookup, "profile changed after {removed} removals");
        room.redact(&event, None, None)
            .await
            .with_context(|| format!("stopped after {removed} removals"))?;
        submitted.insert(event);
        removed += 1;
    }
    Ok(json!(removed))
}

#[test]
fn protected_events_never_enter_a_removal_review() {
    use matrix_sdk::ruma::serde::Raw;
    let user = "@ivy:example.org";
    let events = [
        ("m.room.create", true),
        ("m.room.server_acl", true),
        ("m.room.encryption", true),
        ("m.room.redaction", false),
        ("m.room.message", false),
        ("m.room.member", true),
        ("m.room.encrypted", false),
        ("m.room.topic", true),
        ("m.reaction", false),
    ]
    .into_iter()
    .enumerate()
    .map(|(i, (kind, state))| {
        let mut event = json!({
            "type":kind, "event_id":format!("$event{i}"), "sender":user, "content":{},
        });
        if state {
            event["state_key"] = json!("");
        }
        if i == 4 || i == 5 {
            event["unsigned"] = json!({"redacted_because":{}});
        }
        if i == 8 {
            event["sender"] = json!("@fern:example.org");
        }
        TimelineEvent::from_plaintext(Raw::new(&event).unwrap().cast_unchecked())
    })
    .collect();
    let review = Review::new("!room:example.org", user, events);
    assert_eq!(json!(review.messages), json!(["$event6"]));
    assert_eq!(json!(review.system), json!(["$event7"]));
}

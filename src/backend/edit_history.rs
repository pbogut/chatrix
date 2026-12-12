use super::{Backend, Event, RoomListPage, RoomPanel, Row, State};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, deserialized_responses::TimelineEvent,
    room::{IncludeRelations, RelationsOptions},
    ruma::{EventId, events::relation::RelationType},
};
use serde::Deserialize;
use serde_json::{Value, json};

pub enum EditRequest {
    Page(Option<String>),
    Remove(String),
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Target {
    room: String,
    row: String,
    event_id: String,
    can_remove: bool,
    edited_at: Option<u64>,
    revision: u64,
}

impl State {
    fn edited_message(&self, room: &str, row: &str) -> Option<&Row> {
        if self.selection.room != room || matches!(self.room_list_page, RoomListPage::LinkedRoom(_)) {
            return None;
        }
        let rows = if row.starts_with("thread-") {
            if !matches!(self.room_panel, Some(RoomPanel::Threads)) { return None; }
            &self.conversation.as_ref()?.rows
        } else {
            self.timeline_rows()
        };
        let message = rows.iter().find(|r| r.id == row && r.message && r.edited)?;
        (!self.ignored_users.contains(&message.sender)
            && !self.hidden_by_policy(room, &message.sender, message.event_id.as_deref()))
            .then_some(message)
    }

    pub fn edit_history_open(&self) -> bool {
        self.edit_history.is_some()
    }

    pub(super) fn check_edit_history(&mut self) {
        let Some(mut target) = self.edit_history.take() else { return };
        if !self.room_switcher_open && self.profile.is_none()
            && let Some(message) = self.edited_message(&target.room, &target.row)
            && message.event_id.as_ref() == Some(&target.event_id)
        {
            target.edited_at = message.edited_at;
            target.can_remove = !self.guest && self.rooms.iter().find(|room| room.id == target.room)
                .is_some_and(|room| if message.own { room.can_redact_own } else { room.can_redact_others });
            self.edit_history = Some(target);
        }
    }

    pub fn edit_history(&self) -> Value {
        json!(self.edit_history)
    }

    // Redacting an intermediate version leaves the visible timeline row
    // unchanged. Invalidate the open history even in that case.
    pub(super) fn invalidate_edits(&mut self, response: &matrix_sdk::sync::SyncResponse) {
        let Some(target) = self.edit_history.as_mut() else { return };
        if let Some(update) = response.rooms.joined.get(target.room.as_str())
            && update.timeline.events.iter().any(|e|
                e.raw().get_field::<String>("type").ok().flatten().as_deref() == Some("m.room.redaction"))
        {
            target.revision = target.revision.wrapping_add(1);
        }
    }
}

impl Backend {
    pub fn show_message_edits(&self, target: Option<(&str, &str)>) {
        self.edit(|s| {
            s.edit_history = target.and_then(|(room, row)| {
                let message = s.edited_message(room, row)?;
                Some(Target {
                    room: room.to_owned(), row: row.to_owned(),
                    event_id: message.event_id.clone()?, edited_at: message.edited_at, can_remove: false, revision: 0,
                })
            });
        });
    }

    pub async fn message_edits(&self, session: String, room: String, row: String, request: EditRequest) -> Result<Value> {
        let (reply, result) = tokio::sync::oneshot::channel();
        self.tx.send(Event::MessageEdits { session, room, row, request, reply })
            .map_err(|_| anyhow::anyhow!("Matrix worker stopped"))?;
        result.await?
    }
}

fn version(event: &TimelineEvent, original: bool, reply: bool) -> Option<Value> {
    let content = event.raw().get_field::<Value>("content").ok()??;
    let body = if original { &content } else { &content["m.new_content"] };
    if !original {
        use matrix_sdk::ruma::events::room::message::RoomMessageEventContentWithoutRelation;
        // The SDK validates the relation, but not the nested message.
        RoomMessageEventContentWithoutRelation::deserialize(body).ok()?;
    }
    let plain = body["body"].as_str()?;
    let html = crate::spoilers::formatted_preview(body, &[]).map(|(html, _)| html);
    let text = if html.is_some() {
        crate::spoilers::room_list_preview(body, reply)
    } else if reply {
        matrix_sdk::ruma::events::room::message::sanitize::remove_plain_reply_fallback(plain).to_owned()
    } else {
        plain.to_owned()
    };
    Some(json!({
        "eventId": event.event_id()?,
        "timestamp": event.timestamp()?,
        "original": original,
        "body": text,
        "formattedBody": html,
    }))
}

pub(super) async fn execute(handle: &Backend, session: &str, room: Room, row: String, request: EditRequest) -> Result<Value> {
    let removing = matches!(request, EditRequest::Remove(_));
    let current = || -> Result<_> {
        ensure!(handle.media.session_id().as_deref() == Some(session), "account changed");
        let s = handle.state.read().unwrap();
        if removing {
            ensure!(!s.guest, "sign in to remove edits");
        }
        let message = s.edited_message(room.room_id().as_str(), &row)
            .context("edited message is no longer available")?;
        Ok((EventId::parse(message.event_id.as_deref().context("message has not been sent yet")?)?,
            message.sender.clone()))
    };
    // Both endpoints are room-scoped. Reject a conflicting explicit room
    // ID as well: the SDK's replacement validator doesn't compare these.
    let in_room = |event: &TimelineEvent| match event.raw().get_field::<String>("room_id") {
        Ok(Some(id)) => id == room.room_id().as_str(),
        Ok(None) => true,
        Err(_) => false,
    };
    let (id, sender) = current()?;
    let original = room.event(&id, Some(room.client().request_config().disable_retry())).await?;
    ensure!(in_room(&original) && original.event_id().as_deref() == Some(&*id)
        && original.sender().as_deref().is_some_and(|user| user.as_str() == sender)
        && original.raw().get_field::<String>("type")?.as_deref() == Some("m.room.message"),
        "original message is unavailable");
    let reply = original.raw().get_field::<Value>("content")?
        .is_some_and(|c| c["m.relates_to"]["m.in_reply_to"].is_object());
    let base = version(&original, true, reply).context("original message was removed")?;
    let replacement = |edit: &TimelineEvent| {
        if !in_room(edit) { return None; }
        matrix_sdk::check_validity_of_replacement_events(
            original.raw(), original.encryption_info().map(AsRef::as_ref),
            edit.raw(), edit.encryption_info().map(AsRef::as_ref),
        ).ok()?;
        version(edit, false, reply)
    };
    let from = match request {
        EditRequest::Page(from) => from,
        EditRequest::Remove(edit) => {
            let edit = EventId::parse(edit)?;
            ensure!(edit != id, "the original message is not an edit");
            let event = room.event(&edit, Some(room.client().request_config().disable_retry())).await?;
            ensure!(event.event_id().as_deref() == Some(&*edit) && replacement(&event).is_some(),
                "this edit is no longer available");
            let user = room.own_user_id();
            let power = room.power_levels().await?;
            let allowed = if sender == user.as_str() {
                power.user_can_redact_own_event(user)
            } else {
                power.user_can_redact_event_of_other(user)
            };
            ensure!(allowed, "your role cannot remove this edit");
            ensure!(current()? == (id, sender), "edited message changed");
            room.redact(&edit, None, None).await?;
            return Ok(Value::Null);
        }
    };
    // Filtering by the wire event type would lose encrypted replacements.
    let page = room.relations(id.clone(), RelationsOptions {
        include_relations: IncludeRelations::RelationsOfType(RelationType::Replacement),
        from, limit: Some(10u32.into()), ..Default::default()
    }).await?;
    let mut versions: Vec<_> = page.chunk.iter().filter_map(replacement).collect();
    if page.next_batch_token.is_none() {
        versions.push(base);
    }
    ensure!(current()? == (id, sender), "edited message changed");
    Ok(json!({"versions":versions, "next":page.next_batch_token}))
}

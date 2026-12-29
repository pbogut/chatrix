use super::{Backend, Event, Row, State};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, deserialized_responses::TimelineEvent,
    room::{IncludeRelations, RelationsOptions},
    ruma::{EventId, events::relation::RelationType},
    serde_helpers::extract_relation,
};
use serde_json::{Value, json};

pub enum EditRequest {
    Page(Option<String>),
    Remove(String),
    Source { event: String, revision: u64 },
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Target {
    room: String,
    row: String,
    event_id: String,
    can_remove: bool,
    #[serde(skip)]
    can_inspect: bool,
    edited_at: Option<u64>,
    #[serde(skip)]
    edit_id: Option<String>,
    revision: u64,
}

impl State {
    fn edited_message(&self, room: &str, row: &str) -> Option<&Row> {
        self.visible_message(room, row).filter(|message| message.edited)
    }

    pub fn edit_history_open(&self) -> bool {
        self.edit_history.is_some()
    }

    // A fresh /context assigns new row IDs. Only follow the same event in
    // the main timeline. check_edit_history still checks visibility and power.
    pub(super) fn rebind_context_edit_history(&mut self) {
        let Some(mut target) = self.edit_history.take() else { return };
        if self.selection.room == target.room
            && !target.row.starts_with("thread-") && !target.row.starts_with("pin-")
            && let Some(row) = self.timeline_rows().iter()
                .find(|row| row.event_id.as_ref() == Some(&target.event_id))
        {
            target.row = row.id.clone();
            self.edit_revision = self.edit_revision.wrapping_add(1);
            target.revision = self.edit_revision;
        }
        self.edit_history = Some(target);
    }

    pub(super) fn check_edit_history(&mut self) {
        let Some(mut target) = self.edit_history.take() else { return };
        if !self.room_switcher_open && self.profile.is_none()
            && let Some(message) = self.edited_message(&target.room, &target.row)
            && message.event_id.as_ref() == Some(&target.event_id)
        {
            target.edited_at = message.edited_at;
            // Pagination or a late key can change the winner without a
            // sync notification, even at the same origin_server_ts.
            let changed = target.edit_id != message.edit_id;
            target.edit_id.clone_from(&message.edit_id);
            target.can_remove = !self.guest && self.rooms.iter().find(|room| room.id == target.room)
                .is_some_and(|room| if message.own { room.can_redact_own } else { room.can_redact_others });
            let can_inspect = self.appearance.developer_mode(&self.preferences, &self.setting_defaults);
            // Re-enabling developer mode must not revive an earlier request.
            if changed || (target.can_inspect && !can_inspect) {
                self.edit_revision = self.edit_revision.wrapping_add(1);
                target.revision = self.edit_revision;
            }
            target.can_inspect = can_inspect;
            self.edit_history = Some(target);
        }
    }

    pub fn edit_history(&self) -> Value {
        json!(self.edit_history)
    }

    pub fn edit_source_revision(&self, room: &str, row: &str) -> Option<u64> {
        let target = self.edit_history.as_ref()?;
        (target.room == room && target.row == row && target.can_inspect)
            .then_some(target.revision)
    }

    // A late edit or an intermediate redaction can leave the visible
    // version's timestamp unchanged. Refresh the open history anyway.
    pub(super) fn invalidate_edits(&mut self, response: &matrix_sdk::sync::SyncResponse) {
        let Some(target) = self.edit_history.as_mut() else { return };
        if let Some(update) = response.rooms.joined.get(target.room.as_str())
            && update.timeline.events.iter().any(|e|
                e.raw().get_field::<String>("type").ok().flatten().as_deref() == Some("m.room.redaction")
                || matches!(extract_relation(e.raw()), Some((RelationType::Replacement, id))
                    if id.as_str() == target.event_id))
        {
            self.edit_revision = self.edit_revision.wrapping_add(1);
            target.revision = self.edit_revision;
        }
    }
}

impl Backend {
    pub fn show_message_edits(&self, target: Option<(&str, &str)>) {
        self.edit(|s| {
            // A late source response must not reopen over a new dialog for
            // the same row, even if the latest edit hasn't changed.
            s.edit_revision = s.edit_revision.wrapping_add(1);
            s.edit_history = target.and_then(|(room, row)| {
                let message = s.edited_message(room, row)?;
                Some(Target {
                    room: room.to_owned(), row: row.to_owned(),
                    event_id: message.event_id.clone()?, edited_at: message.edited_at,
                    edit_id: message.edit_id.clone(),
                    can_remove: false, can_inspect: false, revision: s.edit_revision,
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
    if !original {
        use matrix_sdk::ruma::events::room::message::{OriginalSyncRoomMessageEvent, Relation};
        // Match the focused timeline: parse both the fallback and m.new_content.
        let message = event.raw().deserialize_as_unchecked::<OriginalSyncRoomMessageEvent>().ok()?;
        if !matches!(message.content.relates_to, Some(Relation::Replacement(_))) {
            return None;
        }
    }
    let content = event.raw().get_field::<Value>("content").ok()??;
    let body = if original { &content } else { &content["m.new_content"] };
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
        "timestamp": event.raw().get_field::<matrix_sdk::ruma::MilliSecondsSinceUnixEpoch>("origin_server_ts").ok()??,
        "original": original,
        "body": text,
        "formattedBody": html,
    }))
}

// Fetch the wire event and decrypt that same response for the app-owned viewer.
async fn source_event(room: &Room, id: &EventId) -> Result<(TimelineEvent, Value)> {
    use matrix_sdk::ruma::{api::client::room::get_room_event, events::room::encrypted::OriginalSyncRoomEncryptedEvent};
    let client = room.client();
    let request = get_room_event::v3::Request::new(room.room_id().to_owned(), id.to_owned());
    let raw = client.send(request).with_request_config(client.request_config().disable_retry()).await?.event;
    let wire: Value = raw.deserialize_as()?;
    ensure!(wire["event_id"] == id.as_str() && wire["room_id"] == room.room_id().as_str(),
        "message source does not match the requested event");
    let mut source = json!({"event":id, "room":room.room_id(), "original":serde_json::to_string_pretty(&wire)?});
    let event = if wire["type"] == "m.room.encrypted" {
        let clear = room.decrypt_event(raw.cast_ref_unchecked::<OriginalSyncRoomEncryptedEvent>(), None).await?;
        ensure!(clear.encryption_info().is_some(), "could not decrypt this version");
        source["encrypted"] = true.into();
        source["decrypted"] = serde_json::to_string_pretty(&clear.raw().deserialize_as::<Value>()?)?.into();
        clear
    } else {
        TimelineEvent::from_plaintext(raw.cast())
    };
    Ok((event, source))
}

pub(super) async fn execute(handle: &Backend, session: &str, room: Room, row: String, request: EditRequest) -> Result<Value> {
    let removing = matches!(request, EditRequest::Remove(_));
    let source_revision = match &request {
        EditRequest::Source { revision, .. } => Some(*revision),
        _ => None,
    };
    let current = || -> Result<_> {
        ensure!(handle.media.session_id().as_deref() == Some(session), "account changed");
        let s = handle.state.read().unwrap();
        if removing {
            ensure!(!s.guest, "sign in to remove edits");
        }
        if source_revision.is_some() {
            ensure!(s.edit_source_revision(room.room_id().as_str(), &row) == source_revision,
                "message edits are no longer available for inspection");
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
    let (original, original_source) = if matches!(&request, EditRequest::Source { event, .. } if event == id.as_str()) {
        let (original, source) = source_event(&room, &id).await?;
        (original, Some(source))
    } else {
        (room.event(&id, Some(room.client().request_config().disable_retry())).await?, None)
    };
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
        EditRequest::Source { event, .. } => {
            let source = if let Some(source) = original_source {
                source
            } else {
                let version_id = EventId::parse(event)?;
                let (edit, source) = source_event(&room, &version_id).await?;
                ensure!(edit.event_id() == Some(&*version_id) && replacement(&edit).is_some(),
                    "this edit is no longer available");
                source
            };
            ensure!(current()? == (id, sender), "edited message changed");
            return Ok(source);
        }
        EditRequest::Remove(edit) => {
            let edit = EventId::parse(edit)?;
            ensure!(edit != id, "the original message is not an edit");
            let event = room.event(&edit, Some(room.client().request_config().disable_retry())).await?;
            ensure!(event.event_id().as_deref() == Some(&*edit) && replacement(&event).is_some(),
                "this edit is no longer available");
            let (_, levels) = super::roles::read_levels(&room).await?;
            ensure!(super::messages::can_redact(&levels, room.own_user_id(), &sender),
                "your role cannot remove this edit");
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

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::ruma::serde::Raw;

    fn edit() -> Value {
        json!({
            "type": "m.room.message", "sender": "@alice:example.org",
            "event_id": "$edit", "origin_server_ts": 1700000000003u64,
            "content": {
                "msgtype": "m.text", "body": "* Cypress",
                "m.relates_to": {"rel_type": "m.replace", "event_id": "$parent"},
                "m.new_content": {"msgtype": "m.text", "body": "Cypress"}
            }
        })
    }

    fn replacement(value: &Value) -> Option<Value> {
        let event = TimelineEvent::from_plaintext(Raw::new(value).unwrap().cast_unchecked());
        version(&event, false, false)
    }

    #[test]
    fn history_requires_a_complete_replacement_message() {
        assert_eq!(replacement(&edit()).unwrap()["body"], "Cypress");
        for path in ["/content", "/content/m.new_content"] {
            for key in ["msgtype", "body"] {
                let mut invalid = edit();
                invalid.pointer_mut(path).unwrap().as_object_mut().unwrap().remove(key);
                assert!(replacement(&invalid).is_none(), "accepted missing {path}/{key}");
            }
        }
        let mut thread = edit();
        thread["content"]["m.relates_to"]["rel_type"] = json!("m.thread");
        assert!(replacement(&thread).is_none());
    }

    #[test]
    fn history_keeps_edit_identity_and_masks_formatted_spoilers() {
        let mut event = edit();
        event["content"]["m.new_content"] = json!({
            "msgtype": "m.text", "body": "Birch Secret", "format": "org.matrix.custom.html",
            "formatted_body": "<b>Birch</b> <span data-mx-spoiler>Secret</span>"
        });
        let row = replacement(&event).unwrap();
        assert_eq!(row["eventId"], "$edit");
        assert_eq!(row["timestamp"], 1700000000003u64);
        assert_eq!(row["body"], "Birch [Spoiler]");
        assert!(row["formattedBody"].as_str().unwrap().contains("<b>Birch</b>"));
        assert!(!row.to_string().contains("Secret"));
    }
}

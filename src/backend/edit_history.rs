use super::{Backend, Event};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, deserialized_responses::TimelineEvent,
    room::{IncludeRelations, RelationsOptions},
    ruma::{EventId, events::relation::RelationType},
};
use serde_json::{Value, json};

impl Backend {
    pub async fn message_edits(&self, session: String, room: String, row: String, from: Option<String>) -> Result<Value> {
        let (reply, result) = tokio::sync::oneshot::channel();
        self.tx.send(Event::MessageEdits { session, room, row, from, reply })
            .map_err(|_| anyhow::anyhow!("Matrix worker stopped"))?;
        result.await?
    }
}

fn version(event: &TimelineEvent, original: bool, reply: bool) -> Option<Value> {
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
        "timestamp": event.timestamp()?,
        "original": original,
        "body": text,
        "formattedBody": html,
    }))
}

pub(super) async fn page(handle: &Backend, session: &str, room: Room, row: String, from: Option<String>) -> Result<Value> {
    let current = || -> Result<_> {
        ensure!(handle.media.session_id().as_deref() == Some(session), "account changed");
        let s = handle.state.read().unwrap();
        ensure!(s.selection.room == room.room_id().as_str(), "room is no longer open");
        let rows = if row.starts_with("thread-") {
            &s.conversation.as_ref().context("thread is no longer open")?.rows
        } else {
            s.timeline_rows()
        };
        let message = rows.iter().find(|r| r.id == row && r.message && r.edited)
            .context("edited message is no longer available")?;
        ensure!(!s.ignored_users.contains(&message.sender) && !s.display_row(message).hidden_by_policy,
            "this message is hidden");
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
    // Filtering by the wire event type would lose encrypted replacements.
    let page = room.relations(id.clone(), RelationsOptions {
        include_relations: IncludeRelations::RelationsOfType(RelationType::Replacement),
        from, limit: Some(10u32.into()), ..Default::default()
    }).await?;
    let mut versions: Vec<_> = page.chunk.iter().filter(|edit| in_room(edit)).filter_map(|edit| {
        matrix_sdk::check_validity_of_replacement_events(
            original.raw(), original.encryption_info().map(AsRef::as_ref),
            edit.raw(), edit.encryption_info().map(AsRef::as_ref),
        ).ok()?;
        version(edit, false, reply)
    }).collect();
    if page.next_batch_token.is_none() {
        versions.push(base);
    }
    ensure!(current()? == (id, sender), "edited message changed");
    Ok(json!({"versions":versions, "next":page.next_batch_token}))
}

// SPDX-License-Identifier: Apache-2.0

use std::time::Duration;

use matrix_sdk_base::{
    apply_redaction, check_validity_of_replacement_events,
    deserialized_responses::{DecryptedRoomEvent, UnsignedEventLocation},
    serde_helpers::{extract_redaction_target, extract_relation},
    timeout::timeout,
};
use ruma::{
    EventId, OwnedEventId, events::relation::RelationType, room_version_rules::RedactionRules,
};
use serde_json::Value;

use super::{
    Event, EventCacheError, EventFocusedCache, EventFocusedCacheState, EventsOrigin, Paginator,
    Result,
};
use crate::event_cache::RoomEventCache;

// Bound each read, including any client retries.
const REFRESH_TIMEOUT: Duration = Duration::from_secs(5);
const RETRY_DELAYS: [u64; 3] = [2, 8, 30];

pub(super) struct ParentRead {
    removed: OwnedEventId,
    running: bool,
}

pub(super) enum RemovedEvent {
    Replacement,
    Other,
}

fn bundled_edit(event: &Event) -> Option<OwnedEventId> {
    let unsigned = event.raw().get_field::<Value>("unsigned").ok()??;
    EventId::parse(unsigned.pointer("/m.relations/m.replace/event_id")?.as_str()?).ok()
}

fn strip_edit(event: &mut Event) {
    if let Ok(mut raw) = event.raw().deserialize_as::<Value>()
        && let Some(relations) =
            raw.pointer_mut("/unsigned/m.relations").and_then(Value::as_object_mut)
        && relations.remove("m.replace").is_some()
    {
        event.replace_raw(ruma::serde::Raw::new(&raw).unwrap().cast_unchecked());
    }
}

fn edit_order(event: &Event) -> Option<(ruma::MilliSecondsSinceUnixEpoch, &EventId)> {
    // TimelineEvent::timestamp clamps clock skew to the local receive time.
    Some((event.raw().get_field("origin_server_ts").ok()??, event.event_id()?))
}

fn decode_edit(original: &Event, replacement: &Value) -> Option<Event> {
    let raw = ruma::serde::Raw::new(replacement).ok()?;
    let Some(info) = original.kind.unsigned_encryption_map()
        .and_then(|map| map.get(&UnsignedEventLocation::RelationsReplace))
    else {
        return Some(Event::from_plaintext(raw.cast_unchecked()));
    };
    Some(Event::from_decrypted(
        DecryptedRoomEvent {
            event: raw.cast_unchecked(),
            encryption_info: info.encryption_info()?.clone(),
            unsigned_encryption_info: None,
        },
        None,
    ))
}

impl EventFocusedCacheState {
    // UI aggregations rank by position before validating the winner. Wait
    // for the original, then insert only eligible edits across *all* pages.
    pub(super) fn page_without_edits(&self, events: &[Event]) -> Vec<Event> {
        events.iter().filter(|event| {
            // Pagination can deliver the edit again with its relation stripped.
            if matches!(event.event_id().and_then(|id| self.redacted.get(id)),
                Some(RemovedEvent::Replacement))
            {
                return false;
            }
            event.kind.is_utd()
                || !matches!(extract_relation(event.raw()), Some((RelationType::Replacement, _)))
        }).cloned().collect()
    }

    pub(super) fn add_page_edits(&mut self, events: &[Event]) {
        for event in events {
            if event.kind.is_utd() {
                continue;
            }
            if let Some((RelationType::Replacement, parent)) = extract_relation(event.raw()) {
                if self.chunk.find_event(&parent).is_none() {
                    self.pending_edits.entry(parent).or_default().push(event.clone());
                } else {
                    self.add_edit(event);
                }
            } else if let Some(id) = event.event_id()
                && let Some(edits) = self.pending_edits.remove(id)
            {
                for edit in edits {
                    self.add_edit(&edit);
                }
            }
        }
        self.add_bundled_edits(events);
    }

    // The UI ranks edits by timeline position. Give a replacement beyond
    // the page its own position after the gap, so loading a page containing
    // an earlier edit cannot move that edit ahead of the bundled one.
    pub(super) fn add_bundled_edits(&mut self, events: &[Event]) {
        for original in events {
            let Ok(Some(unsigned)) = original.raw().get_field::<Value>("unsigned") else {
                continue;
            };
            let Some(replacement) = unsigned.pointer("/m.relations/m.replace") else { continue };
            let Some(edit) = decode_edit(original, replacement) else { continue };
            if let Some((RelationType::Replacement, parent)) = extract_relation(edit.raw())
                && original.event_id() == Some(&parent)
            {
                self.add_edit(&edit);
            }
        }
    }

    fn update_parent(&mut self, id: &EventId, original: Event) {
        let Some((pos, _)) = self.chunk.find_event(id) else { return };
        self.chunk.replace_event_at(pos, original.clone()).expect("just found in this chunk");
        self.add_bundled_edits(&[original]);
    }

    // Keep bundles in the chunk for decryption and predecessor lookups.
    // Readable edits have either been positioned or rejected by add_edit.
    // Passing them to the UI again bypasses the focused cache's validation.
    pub(super) fn prepare_replay(mut event: Event) -> Event {
        if bundled_edit(&event).is_some() {
            strip_edit(&mut event);
        }
        event
    }

    fn valid_edit(&self, original: &Event, edit: &Event) -> bool {
        // The SDK validates the relation, but doesn't parse the replacement
        // message. An unusable edit must not consume a pending parent read.
        use ruma::events::room::message::{OriginalSyncRoomMessageEvent, Relation};

        if edit.raw().get_field::<String>("type").ok().flatten().as_deref() == Some("m.room.message")
            && !edit.raw().deserialize_as_unchecked::<OriginalSyncRoomMessageEvent>()
                .is_ok_and(|msg| matches!(msg.content.relates_to, Some(Relation::Replacement(_))))
        {
            return false;
        }
        !original.raw().deserialize().is_ok_and(|e| e.is_redacted())
            && edit.raw().get_field::<ruma::OwnedRoomId>("room_id")
                .is_ok_and(|room| room.is_none_or(|room| room == self.room.room_id()))
            && check_validity_of_replacement_events(
                original.raw(),
                original.encryption_info().map(AsRef::as_ref),
                edit.raw(),
                edit.encryption_info().map(AsRef::as_ref),
            ).is_ok()
    }

    fn stale_bundle(&self, original: &Event) -> bool {
        let Ok(Some(unsigned)) = original.raw().get_field::<Value>("unsigned") else { return false };
        let Some(replacement) = unsigned.pointer("/m.relations/m.replace") else { return false };
        let Some(id) = replacement.get("event_id").and_then(Value::as_str)
            .and_then(|id| EventId::parse(id).ok()) else { return true };
        self.redacted.contains_key(&id)
            // A historical page can already show a removal that predates sync.
            || self.chunk.find_event(&id).is_some_and(|(_, cached)| {
                cached.raw().deserialize().is_ok_and(|e| e.is_redacted())
            })
            // Keep undecryptable bundles in the chunk for later key delivery.
            || decode_edit(original, replacement).is_some_and(|edit| {
                edit_order(&edit).is_none() || !self.valid_edit(original, &edit)
            })
    }

    pub(super) fn add_edit(&mut self, event: &Event) -> bool {
        let Some((RelationType::Replacement, parent)) = extract_relation(event.raw()) else {
            return false;
        };
        let Some((_, original)) = self.chunk.find_event(&parent) else {
            return false;
        };
        let Some(id) = event.event_id() else { return false };
        if self.redacted.contains_key(id) || self.redacted.contains_key(&parent) {
            return false;
        }
        let Some(order) = edit_order(event) else { return false };
        if original.kind.is_utd() && !event.kind.is_utd() {
            self.pending_edits.entry(parent).or_default().push(event.clone());
            return false;
        }
        if !self.valid_edit(&original, event) {
            return false;
        }
        if let Some((pos, cached)) = self.chunk.find_event(id) {
            if !cached.kind.is_utd() {
                return false;
            }
            // A paged placeholder has no known edit order until decryption.
            self.chunk.remove_events_by_position(vec![pos]).expect("just found in this chunk");
        }
        // A parent lookup can see a later replacement before sync or a late
        // key reveals this one. Match Matrix's m.replace aggregation order:
        // greatest origin_server_ts, then greatest event ID, wins.
        let later = self.chunk.events().find_map(|(pos, other)| {
            (!other.kind.is_utd() && matches!(extract_relation(other.raw()),
                    Some((RelationType::Replacement, id)) if id == parent)
                && edit_order(other).is_some_and(|key| key > order))
            .then_some(pos)
        });
        if let Some(pos) = later {
            self.chunk.insert_event_at(pos, event.clone()).expect("just found in this chunk");
        } else {
            self.chunk.push_live_events(None, std::slice::from_ref(event));
        }
        true
    }
}

impl EventFocusedCache {
    // A quiet room may not get another update after a failed lookup.
    fn retry_refresh(&self) {
        let cache = self.clone();
        matrix_sdk_common::executor::spawn(async move {
            for delay in RETRY_DELAYS {
                matrix_sdk_base::sleep::sleep(Duration::from_secs(delay)).await;
                let _guard = cache.sync_lock.lock().await;
                {
                    let Ok(state) = cache.inner.read().await else { return };
                    if !state.needs_context
                        || state.update_sender.receiver_count() == 0
                        || state
                            .room
                            .get()
                            .is_none_or(|room| room.state() != crate::RoomState::Joined)
                    {
                        return;
                    }
                }
                if cache.refresh_context().await.is_ok() {
                    return;
                }
            }
        });
    }

    pub(super) async fn refresh_context(&self) -> Result<()> {
        let (room, id, count, mode) = {
            let state = self.inner.read().await?;
            (
                state.room.get().ok_or(EventCacheError::ClientDropped)?,
                state.focused_event_id.clone(),
                state.initial_num_context_events,
                state.thread_mode,
            )
        };
        let paginator = Paginator::new(room);
        let result = timeout(Box::pin(paginator.start_from(&id, count.into())), REFRESH_TIMEOUT)
            .await
            .map_err(|_| EventCacheError::PaginationError(crate::Error::Timeout.into()))??;
        let mut state = self.inner.write().await?;
        state.apply_context(&result, paginator.tokens(), mode);
        state.notify_subscribers(EventsOrigin::Sync);
        Ok(())
    }

    pub(in super::super) async fn handle_sync(
        &self,
        room_cache: &RoomEventCache,
        events: &[Event],
        limited: bool,
        rules: &RedactionRules,
    ) -> Result<()> {
        let _guard = self.sync_lock.lock().await;
        // An unseen predecessor can be removed while idle, before the
        // currently bundled edit. Remember explicit redactions even when
        // a sync gap requires a fresh context instead of replaying the batch.
        let redactions: Vec<_> = events.iter().filter_map(|event| {
            event.event_id()?;
            Some((event, extract_redaction_target(event.raw(), rules)?))
        }).collect();
        let mut state = self.inner.write().await?;
        for (_, target) in &redactions {
            let known_edit = state.chunk.find_event(target).is_some_and(|(_, event)| {
                matches!(extract_relation(event.raw()), Some((RelationType::Replacement, _)))
            }) || state.pending_edits.values().flatten().any(|e| e.event_id() == Some(target));
            state.redacted.entry(target.clone()).or_insert(if known_edit {
                RemovedEvent::Replacement
            } else {
                RemovedEvent::Other
            });
        }
        let was_dirty = state.needs_context;
        if limited || was_dirty {
            state.needs_context = true;
            if state.update_sender.receiver_count() == 0 {
                return Ok(());
            }
            drop(state);
            // A limited sync can omit the redaction entirely. Idle caches
            // refresh on their next subscription.
            if let Err(error) = self.refresh_context().await {
                tracing::warn!(?error, "Could not refresh focused context");
                if !was_dirty {
                    self.retry_refresh();
                }
            } else {
                // /context was fetched after this batch. Replaying older
                // edits after its latest bundle would reverse their order.
                return Ok(());
            }
        } else {
            drop(state);
        }
        // Give surviving edits their positions before replaying parents.
        for event in events {
            if matches!(extract_relation(event.raw()), Some((RelationType::Replacement, _)))
            {
                let mut state = self.inner.write().await?;
                if state.add_edit(event) {
                    state.propagate_changes();
                    state.notify_subscribers(EventsOrigin::Sync);
                }
            }
        }
        for (event, target) in redactions {
            self.redact(room_cache, event, &target, rules).await?;
        }
        let mut state = self.inner.write().await?;
        self.schedule_parent_reads(&mut state);
        Ok(())
    }

    // A slow /event must not block sync. Only the read for this particular
    // removal can update the parent. A context reset or parent redaction
    // cancels it by dropping the entry.
    pub(super) fn schedule_parent_reads(&self, state: &mut EventFocusedCacheState) {
        if state.needs_context || state.update_sender.receiver_count() == 0 {
            return;
        }
        for (parent, read) in &mut state.parent_reads {
            if read.running {
                continue;
            }
            read.running = true;
            let cache = self.clone();
            let id = parent.clone();
            let removed = read.removed.clone();
            matrix_sdk_common::executor::spawn(async move {
                cache.recover_parent(&id, &removed).await;
            });
        }
    }

    async fn recover_parent(&self, id: &EventId, removed: &EventId) {
        let current = |state: &EventFocusedCacheState| {
            state.parent_reads.get(id).is_some_and(|read| read.removed == removed)
        };
        for delay in std::iter::once(0).chain(RETRY_DELAYS) {
            if delay != 0 {
                matrix_sdk_base::sleep::sleep(Duration::from_secs(delay)).await;
            }
            let room = {
                let Ok(state) = self.inner.read().await else { return };
                if !current(&state) {
                    return;
                }
                let Some(room) = state.room.get() else { return };
                if state.needs_context || state.update_sender.receiver_count() == 0
                    || room.state() != crate::RoomState::Joined
                {
                    break;
                }
                room
            };
            let Ok(updated) = Self::fetch_parent(&room, id).await else { continue };
            // Commit between complete sync batches, never between locating
            // a bundled target and applying its redaction.
            let _guard = self.sync_lock.lock().await;
            let Ok(mut state) = self.inner.write().await else { return };
            if !current(&state) {
                return;
            }
            if state.needs_context || room.state() != crate::RoomState::Joined {
                break;
            }
            let Some((_, original)) = state.chunk.find_event(id) else { break };
            if updated.event_id() != Some(id)
                || updated.sender() != original.sender()
                || (updated.kind.is_utd() && !original.kind.is_utd())
                || !updated.raw().get_field::<ruma::OwnedRoomId>("room_id")
                    .is_ok_and(|r| r.is_none_or(|r| r == room.room_id()))
                || state.stale_bundle(&updated)
            {
                continue;
            }
            state.parent_reads.remove(id);
            state.update_parent(id, updated);
            state.propagate_changes();
            state.notify_subscribers(EventsOrigin::Sync);
            return;
        }
        // A subsequent sync or subscription can resume after the retry budget.
        if let Ok(mut state) = self.inner.write().await
            && let Some(read) = state.parent_reads.get_mut(id)
            && read.removed == removed
        {
            read.running = false;
        }
    }

    async fn fetch_parent(room: &crate::Room, parent: &EventId) -> Result<Event> {
        let config = room.client().request_config().retry_limit(2);
        timeout(room.event(parent, Some(config)), REFRESH_TIMEOUT)
            .await
            .map_err(|_| EventCacheError::PaginationError(crate::Error::Timeout.into()))?
            .map_err(|err| EventCacheError::PaginationError(err.into()))
    }

    async fn redact(
        &self,
        room_cache: &RoomEventCache,
        event: &Event,
        target: &EventId,
        rules: &RedactionRules,
    ) -> Result<()> {
        // /context only bundles the latest replacement. Its predecessor
        // can be outside both the focused page and the live cache. Ask for
        // just that original again, without holding the cache state lock.
        let bundle = {
            let state = self.inner.read().await?;
            state.chunk.events().find_map(|(_, e)| {
                if bundled_edit(e).as_deref() != Some(target) {
                    return None;
                }
                e.event_id().map(ToOwned::to_owned)
            })
        };
        let local = if let Some(parent) = &bundle {
            // Room sync already applied this batch's redactions.
            room_cache.find_event_relations(parent, Some(vec![RelationType::Replacement]))
                .await.unwrap_or_default()
        } else {
            Vec::new()
        };
        let mut state = self.inner.write().await?;
        state.parent_reads.remove(target);
        state.pending_edits.remove(target);
        for edits in state.pending_edits.values_mut() {
            edits.retain(|e| e.event_id() != Some(target));
        }
        let stored = state.chunk.find_event(target);
        if stored.is_none() && bundle.is_none() {
            return Ok(());
        }
        // Pagination may already have delivered the redaction to the UI.
        // Still update the cached target and replay its parent.
        if !event.event_id().is_some_and(|id| state.chunk.find_event(id).is_some()) {
            state.chunk.push_live_events(None, std::slice::from_ref(event));
        }
        if let Some((pos, old)) = stored {
            if matches!(extract_relation(old.raw()), Some((RelationType::Replacement, _))) {
                // A redacted replacement loses its relation. Replaying it
                // on resubscription would add a spurious message at the end
                // of the page and push the focused row out of view.
                state.chunk.remove_events_by_position(vec![pos]).expect("just found in this chunk");
            } else if let Some(raw) = apply_redaction(old.raw(), event.raw().cast_ref_unchecked(), rules) {
                let mut redacted = old.clone();
                redacted.replace_raw(raw.cast_unchecked());
                state.chunk.replace_event_at(pos, redacted).expect("just found in this chunk");
            }
            // A different bundle may be undecryptable. Replay the original
            // even then, so the removed edit cannot remain on screen.
            if bundle.is_none() {
                state.chunk.refresh_edit_parent(&old);
            }
        }
        if let Some(parent) = bundle
            && let Some((_, mut original)) = state.chunk.find_event(&parent)
        {
            strip_edit(&mut original);
            for edit in &local {
                state.add_edit(edit);
            }
            state.update_parent(&parent, original);
            state.parent_reads.insert(parent, ParentRead { removed: target.to_owned(), running: false });
        }
        state.propagate_changes();
        state.notify_subscribers(EventsOrigin::Sync);
        Ok(())
    }
}

// SPDX-License-Identifier: Apache-2.0

use std::{collections::BTreeMap, time::Duration};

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

// Bound extra reads on the sync path, including any client retries.
const REFRESH_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Clone)]
pub(super) enum Refresh {
    Context,
    // Original event ID to the removed replacement ID.
    Parents(BTreeMap<OwnedEventId, OwnedEventId>),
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

impl EventFocusedCacheState {
    // UI aggregations rank by position before validating the winner. Wait
    // for the original, then insert only eligible edits across *all* pages.
    pub(super) fn page_without_edits(events: &[Event]) -> Vec<Event> {
        events.iter().filter(|event| event.kind.is_utd()
            || !matches!(extract_relation(event.raw()), Some((RelationType::Replacement, _))))
            .cloned().collect()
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
            let raw = ruma::serde::Raw::new(replacement).unwrap();
            let edit = if let Some(info) = original
                .kind
                .unsigned_encryption_map()
                .and_then(|map| map.get(&UnsignedEventLocation::RelationsReplace))
            {
                let Some(encryption_info) = info.encryption_info() else { continue };
                Event::from_decrypted(
                    DecryptedRoomEvent {
                        event: raw.cast_unchecked(),
                        encryption_info: encryption_info.clone(),
                        unsigned_encryption_info: None,
                    },
                    None,
                )
            } else {
                Event::from_plaintext(raw.cast_unchecked())
            };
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

    // Keep the bundle in storage so a later redaction can fetch the next
    // predecessor. Only suppress it when replaying an already positioned edit.
    pub(super) fn prepare_replay(&self, event: &mut Event) {
        if bundled_edit(event).is_some_and(|id| self.chunk.find_event(&id).is_some()) {
            strip_edit(event);
        }
    }

    pub(super) fn add_edit(&mut self, event: &Event) -> bool {
        let Some((RelationType::Replacement, parent)) = extract_relation(event.raw()) else {
            return false;
        };
        let Some((_, original)) = self.chunk.find_event(&parent) else {
            return false;
        };
        let Some(id) = event.event_id() else { return false };
        let Some(order) = edit_order(event) else { return false };
        if original.kind.is_utd() && !event.kind.is_utd() {
            self.pending_edits.entry(parent).or_default().push(event.clone());
            return false;
        }
        if original.raw().deserialize().is_ok_and(|e| e.is_redacted())
            || !event.raw().get_field::<ruma::OwnedRoomId>("room_id")
                .is_ok_and(|room| room.is_none_or(|room| room == self.room.room_id()))
        {
            return false;
        }
        if check_validity_of_replacement_events(
            original.raw(),
            original.encryption_info().map(AsRef::as_ref),
            event.raw(),
            event.encryption_info().map(AsRef::as_ref),
        )
        .is_err()
        {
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
            for delay in [2, 8, 30] {
                matrix_sdk_base::sleep::sleep(Duration::from_secs(delay)).await;
                let _guard = cache.sync_lock.lock().await;
                {
                    let Ok(state) = cache.inner.read().await else { return };
                    if state.refresh.is_none()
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
        let (room, id, count, mode, refresh) = {
            let state = self.inner.read().await?;
            (
                state.room.get().ok_or(EventCacheError::ClientDropped)?,
                state.focused_event_id.clone(),
                state.initial_num_context_events,
                state.thread_mode,
                state.refresh.clone(),
            )
        };
        if let Some(Refresh::Parents(parents)) = refresh {
            let mut failure = None;
            for (id, removed) in parents {
                let updated = match Self::fetch_parent(&room, &id).await {
                    Ok(event) => event,
                    Err(error) => {
                        failure = Some(error);
                        continue;
                    }
                };
                let mut state = self.inner.write().await?;
                let Some((_, original)) = state.chunk.find_event(&id) else { continue };
                if updated.event_id() != Some(&id)
                    || updated.sender() != original.sender()
                    || bundled_edit(&updated).as_deref() == Some(&removed)
                {
                    state.refresh = Some(Refresh::Context);
                    break;
                }
                state.update_parent(&id, updated);
                if let Some(Refresh::Parents(pending)) = &mut state.refresh {
                    pending.remove(&id);
                }
                state.propagate_changes();
                state.notify_subscribers(EventsOrigin::Sync);
            }
            if let Some(error) = failure {
                return Err(error);
            }
            let mut state = self.inner.write().await?;
            if !matches!(state.refresh, Some(Refresh::Context)) {
                state.refresh = None;
                return Ok(());
            }
        }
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
        let was_dirty = self.inner.read().await?.refresh.is_some();
        if limited || was_dirty {
            let mut state = self.inner.write().await?;
            if limited {
                state.refresh = Some(Refresh::Context);
            }
            if state.update_sender.receiver_count() == 0 {
                // This entire batch will be skipped, not just the pending parent.
                state.refresh = Some(Refresh::Context);
                return Ok(());
            }
            let reloading_page = matches!(state.refresh, Some(Refresh::Context));
            drop(state);
            // A limited sync can omit the redaction entirely. Idle caches
            // refresh on their next subscription.
            if let Err(error) = self.refresh_context().await {
                tracing::warn!(?error, "Could not refresh focused context");
                if !was_dirty {
                    self.retry_refresh();
                }
            } else if reloading_page {
                // /context was fetched after this batch. Replaying older
                // edits after its latest bundle would reverse their order.
                return Ok(());
            }
        }
        // A parent read during redaction can already contain the last edit
        // of this batch. Give all edits their sync positions before the read.
        let mut redactions = Vec::new();
        for event in events {
            if event.event_id().is_none() {
                continue;
            }
            if let Some(target) = extract_redaction_target(event.raw(), rules) {
                redactions.push((event, target));
            } else if matches!(extract_relation(event.raw()), Some((RelationType::Replacement, _)))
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
        Ok(())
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
            let mut state = self.inner.write().await?;
            state.pending_edits.remove(target);
            for edits in state.pending_edits.values_mut() {
                edits.retain(|e| e.event_id() != Some(target));
            }
            let bundle = state.chunk.events().find_map(|(_, e)| {
                if bundled_edit(e).as_deref() != Some(target) {
                    return None;
                }
                Some((e.event_id()?.to_owned(), state.room.get()?))
            });
            if bundle.is_some() && state.update_sender.receiver_count() == 0 {
                state.refresh = Some(Refresh::Context);
                return Ok(());
            }
            bundle
        };
        let (fresh, local) = if let Some((parent, room)) = &bundle {
            match Self::fetch_parent(room, parent).await {
                Ok(updated) => (Some(updated), Vec::new()),
                // Room sync has already applied this batch's redactions.
                // Keep known predecessors in case another edit is removed
                // while the HTTP read retries.
                Err(_) => (
                    None,
                    room_cache
                        .find_event_relations(parent, Some(vec![RelationType::Replacement]))
                        .await
                        .unwrap_or_default(),
                ),
            }
        } else {
            (None, Vec::new())
        };
        let mut state = self.inner.write().await?;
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
            if let Some(raw) = apply_redaction(old.raw(), event.raw().cast_ref_unchecked(), rules) {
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
        if let Some((parent, _)) = bundle
            && let Some((_, mut original)) = state.chunk.find_event(&parent)
        {
            if let Some(updated) = fresh.filter(|e| {
                e.event_id() == Some(&parent)
                    && e.sender() == original.sender()
                    && bundled_edit(e).as_deref() != Some(target)
            }) {
                original = updated;
            } else {
                strip_edit(&mut original);
                for edit in &local {
                    if edit.event_id() != Some(target) {
                        state.add_edit(edit);
                    }
                }
                if state.refresh.is_none() {
                    state.refresh = Some(Refresh::Parents(BTreeMap::new()));
                    self.retry_refresh();
                }
                if let Some(Refresh::Parents(pending)) = &mut state.refresh {
                    pending.insert(parent.clone(), target.to_owned());
                }
            }
            state.update_parent(&parent, original);
        }
        state.propagate_changes();
        state.notify_subscribers(EventsOrigin::Sync);
        Ok(())
    }
}

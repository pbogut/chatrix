use anyhow::{Result, ensure};
use futures_util::{StreamExt, TryStreamExt};
use matrix_sdk::{
    Client, RoomState,
    deserialized_responses::TimelineEvent,
    ruma::{
        OwnedEventId, OwnedUserId,
        api::client::search::search_events::v3::{
            Categories, Criteria, OrderBy, Request, SearchKeys,
        },
        events::{
            AnyMessageLikeEvent, AnySyncMessageLikeEvent, AnySyncTimelineEvent, AnyTimelineEvent,
            MessageLikeEvent, SyncMessageLikeEvent, room::message::{Relation, RoomMessageEventContent},
        },
    },
};
use serde_json::{Value, json};
use std::collections::BTreeMap;

pub(super) const CRAWLER_DELAY_KEY: &[u8] = b"chatrix.crawlerSleepTime";
pub(super) const DEFAULT_DELAY_MS: u32 = 3000;

impl super::State {
    pub fn can_show_search_message(&self, room: &str, sender: &str, event: &str) -> bool {
        !self.ignored_users.iter().any(|id| id == sender)
            && !self.hidden_by_policy(room, sender, Some(event))
    }

    pub fn search_room_history(&self, query: &str) -> Value {
        let query = query.trim().to_lowercase();
        let mut items = Vec::new();
        let rows = self.timeline_rows();
        // A short room can already include creation before the first pagination request.
        let at_start = self.navigation.at_start || rows.iter().find(|r| r.event_id.is_some())
            .is_some_and(|r| r.state_event_type.as_deref() == Some("m.room.create"));
        if !query.is_empty() {
            let events: Vec<_> = rows.iter().filter(|row| row.event_id.is_some()).collect();
            let visible = |row: &super::Row| {
                row.event_id.as_deref().is_some_and(|id|
                    self.can_show_search_message(&self.selection.room, &row.sender, id))
            };
            let message = |row: &super::Row| row.message || row.poll.is_some();
            let summary = |row: &super::Row| {
                let text = row.formatted_body.as_deref().map(crate::spoilers::concealed_text);
                json!({
                    "id":row.id, "sender":row.sender, "name":row.name, "avatar":row.avatar,
                    "body":text.as_ref().unwrap_or(&row.body), "timestamp":row.timestamp,
                    "highlighted":row.highlighted, "membership":row.membership,
                })
            };
            let neighbour = |i: usize| events.get(i).filter(|row| {
                visible(row) && (message(row) || row.membership.as_ref().is_some_and(|change|
                    change.target == row.sender && matches!(change.kind, "join" | "leave")))
            }).map(|row| summary(row));
            for (i, row) in events.iter().enumerate().rev() {
                if message(row) && visible(row) && row.body.to_lowercase().contains(&query) {
                    let mut hit = summary(row);
                    hit["before"] = json!(i.checked_sub(1).and_then(neighbour));
                    hit["after"] = json!(neighbour(i + 1));
                    items.push(hit);
                }
            }
        }
        json!({"items":items, "atStart":at_start})
    }
}

pub(super) async fn saved_delay(client: &Client) -> Result<Option<u32>> {
    let bytes = client.state_store().get_custom_value(CRAWLER_DELAY_KEY).await?;
    Ok(bytes.map(|b| serde_json::from_slice(&b)).transpose()?)
}

#[derive(Default, serde::Serialize)]
pub(crate) struct CrawlProgress {
    revision: usize,
    room: Option<String>,
    completed: usize,
    total: usize,
}

pub(super) async fn backfill(
    cache: matrix_sdk::event_cache::EventCache,
    backend: super::Backend,
    delay_ms: tokio::sync::watch::Receiver<u32>,
) {
    let (completed, total) = cache.run_paced_search_backfill(|room, completed, total| {
        backend.edit(|s| {
            let name = s.rooms.iter().find(|r| r.id == room.as_str())
                .map_or_else(|| room.to_string(), |r| r.name.clone());
            s.search_crawl = CrawlProgress { revision: s.search_crawl.revision + 1, room: Some(name), completed, total };
        });
        let mut delay_ms = delay_ms.clone();
        async move {
            let start = tokio::time::Instant::now();
            loop {
                let delay = u64::from((*delay_ms.borrow_and_update()).max(100));
                let deadline = start + std::time::Duration::from_millis(delay);
                match tokio::time::timeout_at(deadline, delay_ms.changed()).await {
                    Ok(Ok(())) => continue,
                    _ => break,
                }
            }
        }
    }).await;
    backend.edit(|s| s.search_crawl = CrawlProgress { revision: s.search_crawl.revision + 1, room: None, completed, total });
}

// Search cards are independent previews, including the neighbours of a hit.
// The fallback of a replacement can contain the unmasked text of the edit.
fn search_body(content: &RoomMessageEventContent) -> String {
    let message = match &content.relates_to {
        Some(Relation::Replacement(edit)) => &edit.new_content.msgtype,
        _ => &content.msgtype,
    };
    let reply = matches!(&content.relates_to, Some(Relation::Reply { .. } | Relation::Thread(_)));
    crate::spoilers::room_list_preview(&json!(message), reply)
}

async fn device_message(
    hit: &TimelineEvent,
    room: &matrix_sdk::Room,
    backend: &super::Backend,
    profiles: &mut BTreeMap<OwnedUserId, (String, Option<String>)>,
) -> Option<(OwnedEventId, Value)> {
    let AnySyncTimelineEvent::MessageLike(AnySyncMessageLikeEvent::RoomMessage(SyncMessageLikeEvent::Original(event))) =
        hit.raw().deserialize().ok()? else { return None };
    let id = match &event.content.relates_to {
        Some(Relation::Replacement(edit)) => &edit.event_id,
        _ => &event.event_id,
    };
    // Read each sender once per room, without asking the server for missing members.
    if !profiles.contains_key(&event.sender) {
        let member = room.get_member_no_sync(&event.sender).await.ok().flatten();
        let name = member.as_ref().map(|m| m.name()).unwrap_or(event.sender.as_str()).to_owned();
        let avatar = backend.media.avatar(member.and_then(|m| m.avatar_url().map(ToOwned::to_owned)));
        profiles.insert(event.sender.clone(), (name, avatar));
    }
    let (name, avatar) = &profiles[&event.sender];
    let room = room.room_id();
    if !backend.state.read().unwrap().can_show_search_message(room.as_str(), event.sender.as_str(), id.as_str()) {
        return None;
    }
    Some((id.clone(), json!({"id":id, "room":room, "body":search_body(&event.content),
        "timestamp":event.origin_server_ts, "sender":event.sender, "name":name, "avatar":avatar})))
}

pub(super) async fn search_device(client: &Client, backend: &super::Backend, query: String, next: String) -> Result<Value> {
    ensure!(!query.trim().is_empty(), "enter a search term");
    let page_number: usize = if next.is_empty() { 0 } else { next.parse()? };
    let mut pages = Box::pin(client.search_messages(query).build());
    for _ in 0..page_number {
        if pages.try_next().await?.is_none() {
            return Ok(json!({"items":[], "next":null}));
        }
    }
    let page = pages.try_next().await?.unwrap_or_default();
    let more = pages.next().await.transpose()?.is_some();
    let cache = client
        .event_cache()
        .ok_or_else(|| anyhow::anyhow!("device history is unavailable"))?;
    let mut rooms = BTreeMap::new();
    for (index, (room, _, id)) in page.into_iter().enumerate() {
        rooms.entry(room).or_insert_with(Vec::new).push((index, id));
    }
    let mut items = BTreeMap::new();
    for (room, hits) in rooms {
        let Some(joined) = client.get_room(&room).filter(|r| r.state() == RoomState::Joined) else { continue };
        let (history, _handle) = cache.room(&room).await?;
        let mut profiles = BTreeMap::new();
        let mut matches = Vec::new();
        for (index, id) in hits {
            if let Some(hit) = history.find_event(&id).await?
                && let Some((id, message)) = device_message(&hit, &joined, backend, &mut profiles).await
            {
                matches.push((index, id, message));
            }
        }
        let mut context = history.cached_event_neighbours(matches.iter().map(|(_, id, _)| id.clone()).collect()).await?;
        for (index, id, mut message) in matches {
            let pair = context.remove(&id).unwrap_or_default();
            for (key, event) in ["before", "after"].into_iter().zip(pair) {
                message[key] = Value::Null;
                if let Some(event) = event
                    && let Some((neighbour, value)) = device_message(&event, &joined, backend, &mut profiles).await
                    // Edits match at their original event, not at the edit's later position.
                    && event.event_id() == Some(neighbour.as_ref())
                {
                    message[key] = value;
                }
            }
            items.insert(index, message);
        }
    }
    let items = items.into_values().collect::<Vec<_>>();
    Ok(json!({"items":items, "next":more.then(|| (page_number + 1).to_string())}))
}

pub(super) async fn search_messages(client: &Client, backend: &super::Backend, query: String, next: String) -> Result<Value> {
    ensure!(!query.trim().is_empty(), "enter a search term");
    let mut criteria = Criteria::new(query);
    criteria.order_by = Some(OrderBy::Recent);
    criteria.keys = Some(vec![SearchKeys::ContentBody]);
    criteria.filter.types = Some(vec!["m.room.message".into()]);
    criteria.filter.limit = Some(20u32.into());
    criteria.event_context.before_limit = 1u32.into();
    criteria.event_context.after_limit = 1u32.into();
    criteria.event_context.include_profile = true;
    let mut categories = Categories::new();
    categories.room_events = Some(criteria);
    let mut request = Request::new(categories);
    request.next_batch = (!next.is_empty()).then_some(next);
    let results = client.send(request).await?.search_categories.room_events;
    let state = backend.state.read().unwrap();
    let mut items = Vec::new();
    for hit in results.results {
        let Some(raw) = hit.result else { continue };
        let Some(room) = raw.get_field::<matrix_sdk::ruma::OwnedRoomId>("room_id").ok().flatten() else {
            continue;
        };
        if !client.get_room(&room).is_some_and(|r| r.state() == RoomState::Joined) {
            continue;
        }
        let summary = |raw: &matrix_sdk::ruma::serde::Raw<AnyTimelineEvent>| {
            let AnyTimelineEvent::MessageLike(AnyMessageLikeEvent::RoomMessage(MessageLikeEvent::Original(event))) =
                raw.deserialize().ok()? else { return None };
            // A replacement may match on both sources. Point both at the
            // timeline message, and don't show the edit as its own neighbour.
            let id = match &event.content.relates_to {
                Some(Relation::Replacement(edit)) => &edit.event_id,
                _ => &event.event_id,
            };
            if event.room_id != room || !state.can_show_search_message(room.as_str(), event.sender.as_str(), id.as_str())
            {
                return None;
            }
            let profile = hit.context.profile_info.get(&event.sender);
            let name = profile.and_then(|p| p.displayname.as_deref());
            let avatar = backend.media.avatar(profile.and_then(|p| p.avatar_url.clone()));
            Some(json!({
                "id":id, "room":room, "sender":event.sender, "name":name.unwrap_or(event.sender.as_str()),
                "body":search_body(&event.content), "timestamp":event.origin_server_ts, "avatar":avatar
            }))
        };
        if let Some(mut item) = summary(&raw) {
            for (key, events) in [("before", &hit.context.events_before), ("after", &hit.context.events_after)] {
                item[key] = events.first().and_then(summary)
                    .filter(|neighbour| neighbour["id"] != item["id"]).unwrap_or(Value::Null);
            }
            items.push(item);
        }
    }
    Ok(json!({"items":items, "next":results.next_batch}))
}

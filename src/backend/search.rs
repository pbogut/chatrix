use anyhow::{Result, ensure};
use futures_util::{StreamExt, TryStreamExt};
use matrix_sdk::{
    Client, RoomState,
    ruma::{
        api::client::search::search_events::v3::{
            Categories, Criteria, OrderBy, Request, SearchKeys,
        },
        events::{
            AnyMessageLikeEvent, AnySyncMessageLikeEvent, AnySyncTimelineEvent, AnyTimelineEvent,
            MessageLikeEvent, room::message::Relation,
        },
    },
};
use serde_json::{Value, json};

pub(super) const CRAWLER_DELAY_KEY: &[u8] = b"chatrix.crawlerSleepTime";
pub(super) const DEFAULT_DELAY_MS: u32 = 3000;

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

pub(super) async fn search_device(client: &Client, query: String, next: String) -> Result<Value> {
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
    let ignored = client.subscribe_to_ignore_user_list_changes().get();
    let mut items = Vec::new();
    for (room, timestamp, id) in page {
        let (history, _handle) = cache.room(&room).await?;
        let Some(hit) = history.find_event(&id).await? else {
            continue;
        };
        let Ok(AnySyncTimelineEvent::MessageLike(AnySyncMessageLikeEvent::RoomMessage(
            matrix_sdk::ruma::events::SyncMessageLikeEvent::Original(event),
        ))) = hit.raw().deserialize()
        else {
            continue;
        };
        if ignored.contains(&event.sender) {
            continue;
        }
        let (id, body) = match &event.content.relates_to {
            Some(Relation::Replacement(edit)) => (&edit.event_id, edit.new_content.msgtype.body()),
            _ => (&id, event.content.body()),
        };
        items.push(json!({"id":id, "room":room, "body":body, "timestamp":timestamp, "sender":event.sender}));
    }
    Ok(json!({"items":items, "next":more.then(|| (page_number + 1).to_string())}))
}

pub(super) async fn search_messages(client: &Client, query: String, next: String) -> Result<Value> {
    ensure!(!query.trim().is_empty(), "enter a search term");
    let mut criteria = Criteria::new(query);
    criteria.order_by = Some(OrderBy::Recent);
    criteria.keys = Some(vec![SearchKeys::ContentBody]);
    criteria.filter.types = Some(vec!["m.room.message".into()]);
    criteria.filter.limit = Some(20u32.into());
    criteria.event_context.before_limit = 0u32.into();
    criteria.event_context.after_limit = 0u32.into();
    let mut categories = Categories::new();
    categories.room_events = Some(criteria);
    let mut request = Request::new(categories);
    request.next_batch = (!next.is_empty()).then_some(next);
    let results = client.send(request).await?.search_categories.room_events;
    let ignored = client.subscribe_to_ignore_user_list_changes().get();
    let mut items = Vec::new();
    for hit in results.results {
        let Some(raw) = hit.result else { continue };
        let Ok(AnyTimelineEvent::MessageLike(AnyMessageLikeEvent::RoomMessage(
            MessageLikeEvent::Original(event),
        ))) = raw.deserialize()
        else {
            continue;
        };
        if ignored.contains(&event.sender)
            || !client
                .get_room(&event.room_id)
                .is_some_and(|r| r.state() == RoomState::Joined)
        {
            continue;
        }
        items.push(json!({
            "id":event.event_id, "room":event.room_id, "sender":event.sender,
            "body":event.content.body(), "timestamp":event.origin_server_ts
        }));
    }
    Ok(json!({"items":items, "next":results.next_batch}))
}

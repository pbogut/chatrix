use anyhow::{Result, ensure};
use matrix_sdk::{
    Client, RoomState,
    ruma::{
        api::client::search::search_events::v3::{
            Categories, Criteria, OrderBy, Request, SearchKeys,
        },
        events::{AnyMessageLikeEvent, AnyTimelineEvent, MessageLikeEvent},
    },
};
use serde_json::{Value, json};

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

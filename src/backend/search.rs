use super::timeline_filter::{Notice, RoomVisibility};
use anyhow::{Result, ensure};
use futures_util::{StreamExt, TryStreamExt};
use matrix_sdk::{
    Client, RoomState,
    deserialized_responses::TimelineEvent,
    room::PushContext,
    ruma::{
        EventId, OwnedEventId, OwnedRoomId, OwnedUserId, RoomId,
        api::client::search::search_events::v3::{
            Categories, Criteria, OrderBy, Request, SearchKeys,
        },
        events::{
            AnySyncMessageLikeEvent, AnySyncStateEvent, AnySyncTimelineEvent, AnyTimelineEvent,
            SyncMessageLikeEvent, SyncStateEvent, room::member::MembershipChange,
            room::message::{Relation, RoomMessageEventContent},
        },
        push::Action,
        room_version_rules::RedactionRules,
        serde::Raw,
    },
    serde_helpers::extract_redaction_target,
    sync::RoomUpdates,
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub(super) const CRAWLER_DELAY_KEY: &[u8] = b"chatrix.crawlerSleepTime";
pub(super) const DEFAULT_DELAY_MS: u32 = 3000;

// Keep targets even if the page containing them is still in flight.
pub(super) type Redactions = BTreeMap<OwnedRoomId, BTreeSet<OwnedEventId>>;

fn redaction_targets(
    rooms: &RoomUpdates,
    rules: impl Fn(&RoomId) -> Option<RedactionRules>,
) -> Vec<(OwnedRoomId, OwnedEventId)> {
    let mut targets = Vec::new();
    for (id, update) in &rooms.joined {
        if update.timeline.events.is_empty() { continue; }
        let Some(rules) = rules(id) else { continue };
        for event in &update.timeline.events {
            if let Some(target) = extract_redaction_target(event.raw(), &rules) {
                targets.push((id.clone(), target));
            }
        }
    }
    targets
}

// Only rooms with filterable neighbours need cached visibility. Drop the
// event IDs and room overrides together when the search closes.
#[derive(Default)]
pub(super) struct ContextFilter {
    visibility: Option<RoomVisibility>,
    notices: BTreeMap<OwnedEventId, Notice>,
}

impl super::Backend {
    // Apply the whole batch before other sync updates can reveal cached
    // results, including when room state also changed.
    pub(super) fn apply_search_redactions(&self, device: &str, client: &Client, rooms: &RoomUpdates) {
        if rooms.joined.is_empty() || self.state.read().unwrap().room_search_request.is_none() {
            return;
        }
        let targets = redaction_targets(rooms, |id| {
            let room = client.get_room(id)?;
            Some(room.clone_info().room_version_rules_or_default().redaction)
        });
        if targets.is_empty() { return; }
        self.edit(|s| {
            if s.device == device && let Some(search) = &mut s.room_search_request {
                search.record_redactions(targets);
            }
        });
    }

    pub(super) async fn refresh_search_context(&self, client: &Client, only: Option<&RoomId>) {
        let rooms = {
            let state = self.state.read().unwrap();
            let Some(request) = &state.room_search_request else { return };
            request.context.keys().filter(|id| only.is_none_or(|room| room == **id)).cloned().collect::<Vec<_>>()
        };
        if rooms.is_empty() { return; }
        let mut updates = Vec::new();
        for id in rooms {
            let Some(room) = client.get_room(&id) else { continue };
            updates.push((id, self.read_visibility(&room).await.ok()));
        }
        self.edit(|s| {
            let Some(request) = &mut s.room_search_request else { return };
            for (id, visibility) in updates {
                if let Some(filter) = request.context.get_mut(&id) {
                    filter.visibility = visibility;
                }
            }
        });
    }
}

impl super::RoomSearchRequest {
    fn record_redactions(&mut self, targets: Vec<(OwnedRoomId, OwnedEventId)>) {
        for (room, target) in targets {
            self.redacted.entry(room).or_default().insert(target);
        }
    }
}

impl super::State {
    pub fn can_show_search_message(&self, room: &str, sender: &str, event: &str, edit: Option<&str>) -> bool {
        if let Some(filter) = self.room_search_request.as_ref().and_then(|r| r.context.get(room))
            && let Some(notice) = filter.notices.get(event)
            && !filter.visibility.as_ref().is_some_and(|v| notice.visible(v.effective(self, room)))
        {
            return false;
        }
        self.search_allowed(room, sender, event, edit)
    }

    fn search_allowed(&self, room: &str, sender: &str, event: &str, edit: Option<&str>) -> bool {
        !self.room_search_request.as_ref().and_then(|r| r.redacted.get(room))
            .is_some_and(|ids| ids.contains(event) || edit.is_some_and(|id| ids.contains(id)))
            && !self.ignored_users.iter().any(|id| id == sender)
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
                    self.search_allowed(&self.selection.room, &row.sender, id, None))
            };
            let message = |row: &super::Row| row.message || row.poll.is_some();
            let summary = |row: &super::Row| {
                let text = row.formatted_body.as_deref().map(crate::spoilers::concealed_text);
                // Search has no reveal control. Keep the banned member out of
                // both the accessible preview and the fallback body.
                let ban = row.membership.as_ref().is_some_and(|change| change.kind == "ban");
                let body = if ban { "Banned a user" } else { text.as_deref().unwrap_or(&row.body) };
                json!({
                    "id":row.id, "sender":row.sender, "name":row.name, "avatar":row.avatar,
                    "body":body, "timestamp":row.timestamp, "highlighted":row.highlighted,
                    "stateEventType":row.state_event_type, "membership":row.membership.as_ref().filter(|_| !ban),
                })
            };
            let neighbour = |i: usize| events.get(i).filter(|row| {
                visible(row) && (message(row) || matches!(row.notice, super::timeline_filter::Notice::Profile { .. })
                    || row.membership.as_ref().is_some_and(|change| change.kind != "other")
                    || matches!(row.notice, super::timeline_filter::Notice::Always)
                        && row.state_event_type.as_deref().and_then(super::room_change).is_some())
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

async fn highlighted<T>(raw: &Raw<T>, context: Option<&PushContext>) -> bool {
    let Some(context) = context else { return false };
    context.for_event(raw).await.iter().any(Action::is_highlight)
}

struct GlobalPreview<'a> {
    id: &'a EventId,
    edit_id: Option<&'a EventId>,
    body: String,
    state: Option<String>,
    membership: Option<super::MembershipNotice>,
    notice: Notice,
}

impl GlobalPreview<'_> {
    async fn prepare(&self, backend: &super::Backend, room: &matrix_sdk::Room, sender: &str) -> bool {
        let id = room.room_id();
        if !backend.state.read().unwrap().search_allowed(
            id.as_str(), sender, self.id.as_str(), self.edit_id.map(EventId::as_str),
        ) {
            return false;
        }
        // Keep both neighbours for an open search. canShowSearchMessage applies
        // the current presentation preference, which can change in either direction.
        if !matches!(self.notice, Notice::Always) {
            let cached = backend.state.read().unwrap().room_search_request.as_ref()
                .is_some_and(|r| r.context.contains_key(id));
            let visibility = if cached { None } else { backend.read_visibility(room).await.ok() };
            let mut state = backend.state.write().unwrap();
            if let Some(request) = &mut state.room_search_request {
                let filter = request.context.entry(id.to_owned()).or_default();
                if !cached { filter.visibility = visibility; }
                filter.notices.insert(self.id.to_owned(), self.notice);
            } else if !visibility.is_some_and(|v| self.notice.visible(v.effective(&state, id.as_str()))) {
                return false;
            }
        }
        true
    }

    fn message(&self, event: &AnySyncTimelineEvent, room: &RoomId, name: &str, avatar: Option<&str>, highlighted: bool) -> Value {
        json!({"id":self.id, "editId":self.edit_id, "room":room, "sender":event.sender(), "body":self.body,
            "stateEventType":self.state, "membership":self.membership, "timestamp":event.origin_server_ts(),
            "name":name, "avatar":avatar, "highlighted":highlighted})
    }
}

// State can provide context, never a match. Keep the two global sources on
// the same allowlist and route edits to their original timeline message.
fn global_preview(event: &AnySyncTimelineEvent, neighbour: bool) -> Option<GlobalPreview<'_>> {
    let mut membership = None;
    let mut notice = Notice::Always;
    let (id, body, state) = match event {
        AnySyncTimelineEvent::MessageLike(AnySyncMessageLikeEvent::RoomMessage(SyncMessageLikeEvent::Original(msg))) => {
            let id = match &msg.content.relates_to {
                Some(Relation::Replacement(edit)) => &edit.event_id,
                _ => &msg.event_id,
            };
            (id.as_ref(), search_body(&msg.content), None)
        }
        AnySyncTimelineEvent::State(AnySyncStateEvent::RoomMember(SyncStateEvent::Original(member))) if neighbour => {
            let kind = match member.membership_change() {
                MembershipChange::Joined | MembershipChange::InvitationAccepted => "join",
                MembershipChange::Left => "leave",
                MembershipChange::InvitationRejected => "reject",
                MembershipChange::ProfileChanged { displayname_change, avatar_url_change } => {
                    let name = displayname_change.is_some();
                    let picture = avatar_url_change.is_some();
                    return Some(GlobalPreview {
                        id: event.event_id(), edit_id: None, body: Notice::profile_text(name, picture).into(),
                        state: Some("m.room.member".into()), membership: None, notice: Notice::Profile { name, picture },
                    });
                }
                MembershipChange::Invited => "invite",
                MembershipChange::InvitationRevoked => "revoke",
                MembershipChange::Kicked => "kick",
                MembershipChange::Banned | MembershipChange::KickedAndBanned => "ban",
                MembershipChange::Unbanned => "unban",
                _ => return None,
            };
            if matches!(kind, "join" | "leave" | "reject") {
                notice = Notice::JoinOrLeave;
            }
            // A search preview has no reveal control. Never send the banned
            // person's name, ID or reason to the search mod.
            let body = if kind == "ban" {
                "Banned a user"
            } else {
                membership = Some(super::MembershipNotice {
                    kind,
                    target: member.state_key.to_string(),
                    name: member.content.displayname.clone().or_else(||
                        member.unsigned.prev_content.as_ref()?.displayname.clone()),
                    reason: member.content.reason.clone(),
                });
                "Changed room membership"
            };
            (event.event_id(), body.into(), Some("m.room.member".into()))
        }
        AnySyncTimelineEvent::State(state) if neighbour && !event.is_redacted() && state.state_key().is_empty() => {
            let kind = state.event_type().to_string();
            (event.event_id(), super::room_change(&kind)?.into(), Some(kind))
        }
        _ => return None,
    };
    // Navigation uses the original ID, but the edit that supplied the text
    // can be redacted independently.
    let edit_id = (id != event.event_id()).then_some(event.event_id());
    Some(GlobalPreview { id, edit_id, body, state, membership, notice })
}

async fn device_message(
    hit: &TimelineEvent,
    room: &matrix_sdk::Room,
    backend: &super::Backend,
    profiles: &mut BTreeMap<OwnedUserId, (String, Option<String>)>,
    context: Option<&PushContext>,
    neighbour: bool,
) -> Option<(OwnedEventId, Value)> {
    let event = hit.raw().deserialize().ok()?;
    let preview = global_preview(&event, neighbour)?;
    let sender = event.sender();
    if !preview.prepare(backend, room, sender.as_str()).await {
        return None;
    }
    // Read each sender once per room, without asking the server for missing members.
    if !profiles.contains_key(sender) {
        let member = room.get_member_no_sync(sender).await.ok().flatten();
        let name = member.as_ref().map(|m| m.name()).unwrap_or(sender.as_str()).to_owned();
        let avatar = backend.media.avatar(member.and_then(|m| m.avatar_url().map(ToOwned::to_owned)));
        profiles.insert(sender.to_owned(), (name, avatar));
    }
    let (name, avatar) = &profiles[sender];
    let highlight = preview.state.is_none() && sender != room.own_user_id() && match hit.push_actions() {
        Some(actions) => actions.iter().any(Action::is_highlight),
        None => highlighted(hit.raw(), context).await,
    };
    Some((preview.id.to_owned(), preview.message(&event, room.room_id(), name, avatar.as_deref(), highlight)))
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
        let push = joined.cached_push_context().await.ok().flatten();
        let mut profiles = BTreeMap::new();
        let mut matches = Vec::new();
        for (index, id) in hits {
            if let Some(hit) = history.find_event(&id).await?
                && let Some((id, message)) = device_message(&hit, &joined, backend, &mut profiles, push.as_ref(), false).await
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
                    && let Some((neighbour, value)) = device_message(&event, &joined, backend, &mut profiles, push.as_ref(), true).await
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
    let mut contexts = BTreeMap::new();
    let mut items = Vec::new();
    for hit in results.results {
        let Some(raw) = hit.result else { continue };
        let Some(room) = raw.get_field::<matrix_sdk::ruma::OwnedRoomId>("room_id").ok().flatten() else {
            continue;
        };
        let Some(joined) = client.get_room(&room).filter(|r| r.state() == RoomState::Joined) else { continue };
        if !contexts.contains_key(&room) {
            contexts.insert(room.clone(), joined.cached_push_context().await.ok().flatten());
        }
        let summary = async |raw: &Raw<AnyTimelineEvent>, neighbour: bool| {
            let event = raw.deserialize().ok()?;
            if event.room_id() != room { return None; }
            let event = AnySyncTimelineEvent::from(event);
            let preview = global_preview(&event, neighbour)?;
            let sender = event.sender();
            if !preview.prepare(backend, &joined, sender.as_str()).await {
                return None;
            }
            let profile = hit.context.profile_info.get(sender);
            let name = profile.and_then(|p| p.displayname.as_deref());
            let avatar = backend.media.avatar(profile.and_then(|p| p.avatar_url.clone()));
            let highlight = preview.state.is_none() && sender != joined.own_user_id()
                && highlighted(raw, contexts[&room].as_ref()).await;
            Some(preview.message(&event, &room, name.unwrap_or(sender.as_str()), avatar.as_deref(), highlight))
        };
        if let Some(mut item) = summary(&raw, false).await {
            for (key, events) in [("before", &hit.context.events_before), ("after", &hit.context.events_after)] {
                item[key] = Value::Null;
                if let Some(event) = events.first()
                    && let Some(neighbour) = summary(event, true).await
                    && neighbour["id"] != item["id"]
                {
                    item[key] = neighbour;
                }
            }
            items.push(item);
        }
    }
    Ok(json!({"items":items, "next":results.next_batch}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::backend::{RoomSearchRequest, State};
    use matrix_sdk::ruma::room_id;

    fn event(value: Value) -> TimelineEvent {
        TimelineEvent::from_plaintext(Raw::new(&value).unwrap().cast_unchecked())
    }

    #[test]
    fn late_edited_preview_respects_redaction_of_either_event() {
        let room = room_id!("!garden:example.org");
        let sender = "@bob:example.org";
        let edit = event(json!({
            "type":"m.room.message", "sender":sender, "event_id":"$edit", "origin_server_ts":1,
            "content":{"msgtype":"m.text", "body":"* Rose",
                "m.new_content":{"msgtype":"m.text", "body":"Rose"},
                "m.relates_to":{"rel_type":"m.replace", "event_id":"$original"}},
        }));
        let edit = edit.raw().deserialize().unwrap();
        let preview = global_preview(&edit, false).unwrap();
        let row = preview.message(&edit, room, sender, None, false);
        assert_eq!(row["id"], "$original");
        assert_eq!(row["editId"], "$edit");
        for target in ["$original", "$edit"] {
            let mut state = State::default();
            let search = state.room_search_request.insert(RoomSearchRequest::default());
            search.record_redactions(vec![(room.to_owned(), EventId::parse(target).unwrap())]);
            assert!(!state.can_show_search_message(
                room.as_str(), sender, row["id"].as_str().unwrap(), row["editId"].as_str(),
            ));
            assert_eq!(state.can_show_search_message(room.as_str(), sender, "$original", None), target == "$edit");
        }
    }

    #[test]
    fn open_search_filters_every_redaction_in_a_mixed_sync_and_late_pages() {
        let room = room_id!("!garden:example.org");
        let other = room_id!("!shed:example.org");
        let sender = "@bob:example.org";
        let mut state = State::default();
        let search = state.room_search_request.insert(RoomSearchRequest::default());
        let mut updates = RoomUpdates::default();
        let events = &mut updates.joined.entry(room.to_owned()).or_default().timeline.events;
        let redact = |id: &str| event(json!({
            "type":"m.room.redaction", "sender":sender, "event_id":format!("$remove-{id}"),
            "origin_server_ts":1, "content":{"redacts":id}, "redacts":"$unrelated",
        }));
        events.push(redact("$hit"));
        events.push(event(json!({
            "type":"m.room.topic", "state_key":"", "sender":sender, "event_id":"$topic",
            "origin_server_ts":2, "content":{"topic":"Flowers"},
        })));
        events.push(redact("$neighbour"));
        events.push(redact("$late"));
        updates.joined.entry(other.to_owned()).or_default().timeline.events.push(event(json!({
            "type":"m.room.redaction", "sender":sender, "event_id":"$old",
            "origin_server_ts":3, "content":{}, "redacts":"$legacy",
        })));
        search.record_redactions(redaction_targets(&updates, |id| {
            Some(if id == room { RedactionRules::V11 } else { RedactionRules::V9 })
        }));

        let visible = |id: &str| state.can_show_search_message(room.as_str(), sender, id, None);
        assert!(!visible("$hit"));
        assert!(!visible("$neighbour"));
        assert!(visible("$unrelated"));
        assert!(visible("$topic"));
        assert!(!state.can_show_search_message(other.as_str(), sender, "$legacy", None));
        assert!(state.can_show_search_message(other.as_str(), sender, "$hit", None));
        // A later page may be the first time we see this target.
        assert!(!state.search_allowed(room.as_str(), sender, "$late", None));
        assert!(!visible("$late"));
        state.room_search_request = None;
        assert!(state.can_show_search_message(room.as_str(), sender, "$hit", None));
    }
}

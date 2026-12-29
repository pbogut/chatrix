use futures_util::StreamExt;
use matrix_sdk_ui::timeline::thread_list_service::{
    ThreadListItem, ThreadListPaginationState, ThreadListService,
};
use serde::Serialize;
use tokio::{sync::mpsc, task::JoinHandle};

use super::{Actor, Backend, RoomPanel, RowSource, Rows};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    deserialized_responses::TimelineEvent,
    ruma::{EventId, OwnedEventId, room_version_rules::RedactionRules},
    serde_helpers::{extract_redaction_target, extract_thread_root},
    sync::RoomUpdate,
};
use matrix_sdk_ui::timeline::{RoomExt, TimelineDetails, TimelineFocus, TimelineItemContent};
use std::{collections::{HashMap, HashSet}, sync::Arc};

#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Conversation {
    pub root: String,
    pub(super) rows: Rows,
    at_start: bool,
    pub(super) send_revision: u64,
    target: Option<OwnedEventId>,
    target_revision: u64,
    #[serde(skip)]
    pub(super) pending_menu: Option<String>,
    #[serde(flatten)]
    pub(super) draft: super::drafts::TextDraft,
}

impl Conversation {
    pub fn display(&self, state: &super::State) -> serde_json::Value {
        let filter = state.timeline_filter();
        let visible = |r: &super::Row| state.shows_event(filter, r, true)
            || !matches!(r.notice, super::timeline_filter::Notice::HiddenEvent) && r.event_id.as_deref() == Some(self.root.as_str());
        let rows = self.rows.iter().filter(|r| visible(r));
        // A redacted reply can be filtered out while paging. Don't leave
        // the panel waiting for a row that won't be rendered.
        let target = self.target.as_ref().filter(|id| !self.rows.iter().any(|r|
            r.event_id.as_deref() == Some(id.as_str()) && !visible(r)));
        serde_json::json!({"root":self.root, "rows":rows.map(|r| state.display_row(r)).collect::<Vec<_>>(),
            "target":target, "targetRevision":self.target_revision,
            "atStart":self.at_start, "sendRevision":self.send_revision, "draft":self.draft.text, "draftError":self.draft.error})
    }
}

async fn load_reply(timeline: &matrix_sdk_ui::Timeline, root: &EventId, event: &EventId) -> Result<bool> {
    let room = timeline.room();
    let (cache, _handles) = room.client().event_cache().context("thread event cache unavailable")?
        .thread(room.room_id(), root).await?;
    loop {
        if timeline.item_by_event_id(event).await.is_some() { return Ok(false); }
        let page = cache.pagination().run_backwards_until(50).await?;
        if page.events.iter().any(|e| e.event_id().as_deref() == Some(event)) {
            return Ok(page.reached_start);
        }
        ensure!(!page.reached_start, "reply is not available in this thread");
    }
}

impl Actor {
    pub(super) async fn show_thread(&mut self, room: &str, root: OwnedEventId, target: Option<OwnedEventId>) -> Result<()> {
        ensure!(self.handle.state.read().unwrap().has_room_panel, "this layout has no room panel");
        let reuse = self.open_thread_timeline(room, root.as_str()).is_ok();
        if !reuse {
            self.open_thread(room, &root, target.clone()).await?;
        }
        let active = self.thread_timeline.as_mut().context("thread is no longer open")?;
        active.seek = Default::default();
        self.handle.edit(|s| {
            s.room_search_request = None;
            s.narrow_navigation = false;
            s.selection.room_panels.insert(room.to_owned(), super::SavedRoomPanel {
                thread: Some(root.clone()), ..super::SavedRoomPanel::open(RoomPanel::Threads)
            });
            let Some(thread) = &mut s.conversation else { return };
            if reuse {
                thread.target = target.clone();
                thread.target_revision += 1;
            }
            let Some(event) = target else {
                s.focus_draft = Some(crate::media::AttachmentTarget { room: room.to_owned(), thread: Some(root) });
                return;
            };
            if thread.rows.iter().any(|r| r.event_id.as_deref() == Some(event.as_str())) { return; }
            // Only page the requested thread. Closing it or choosing another
            // target drops this task without holding up sync and room switches.
            let revision = thread.target_revision;
            let timeline = active.timeline.clone();
            let handle = self.handle.clone();
            active.seek.spawn(async move {
                let result = load_reply(&timeline, &root, &event).await;
                handle.edit(|s| {
                    let Some(c) = &mut s.conversation else { return };
                    if c.root != root.as_str() || c.target_revision != revision || c.target.as_ref() != Some(&event) { return; }
                    match result {
                        Ok(start) => c.at_start |= start,
                        Err(error) => {
                            c.target = None;
                            s.notice = format!("Opening thread reply: {error:#}");
                        }
                    }
                });
            });
        });
        self.save_selection()
    }

    pub(super) async fn open_thread(&mut self, room: &str, root: &EventId, target: Option<OwnedEventId>) -> Result<()> {
        ensure!(!self.account.as_ref().context("sign in first")?.guest, "sign in to view threads");
        ensure!(
            self.handle.state.read().unwrap().has_room_panel,
            "this layout has no room panel"
        );
        let room = self.timeline(room)?.room();
        let mut draft = super::drafts::TextDraft::load(room, Some(root)).await?;
        let (cache, _handles) = room
            .client()
            .event_cache()
            .context("thread event cache unavailable")?
            .thread(room.room_id(), root)
            .await?;
        // A stored thread can end in an empty chunk after restart. A single
        // pagination may load only that chunk, leaving the panel blank.
        let at_start = tokio::spawn(async move { cache.pagination().run_backwards_until(30).await })
            .await??
            .reached_start;
        let builder = room
            .timeline_builder()
            .event_filter(super::effects::timeline_event)
            // Room and thread SDK timelines each number their own rows from zero.
            // Give each open thread an independent namespace for message actions.
            .with_internal_id_prefix(format!("thread-{}-", matrix_sdk::ruma::TransactionId::new()))
            .track_read_marker_and_receipts(
                matrix_sdk_ui::timeline::TimelineReadReceiptTracking::AllEvents,
            )
            .with_focus(TimelineFocus::Thread { thread_id: root.to_owned() });
        let timeline = tokio::spawn(builder.build()).await??;
        self.handle
            .edit(|s| s.room_panel = Some(RoomPanel::Threads));
        self.refresh_room_panel().await?;
        self.handle.edit(|s| {
            s.pending_drafts.apply(&crate::media::AttachmentTarget {
                room: timeline.room().room_id().to_string(), thread: Some(root.to_owned()),
            }, &mut draft);
            s.conversation = Some(Conversation {
                root: root.to_string(),
                target,
                at_start,
                draft,
                ..Default::default()
            })
        });
        self.thread_timeline = Some(
            self.subscribe_rows(Arc::new(timeline), RowSource::Thread(root.to_string()))
                .await,
        );
        Ok(())
    }

    pub(super) fn open_thread_timeline(
        &self,
        room: &str,
        root: &str,
    ) -> Result<&Arc<matrix_sdk_ui::Timeline>> {
        self.timeline(room)?;
        ensure!(
            self.handle
                .state
                .read()
                .unwrap()
                .conversation
                .as_ref()
                .is_some_and(|c| c.root == root),
            "thread is no longer open"
        );
        let thread = self
            .thread_timeline
            .as_ref()
            .context("thread is no longer open")?;
        Ok(&thread.timeline)
    }

    pub(super) async fn earlier_replies(&self, room: &str, root: &str) -> Result<()> {
        let at_start = self
            .open_thread_timeline(room, root)?
            .paginate_backwards(30)
            .await?;
        self.handle.edit(|s| {
            if let Some(c) = &mut s.conversation {
                c.at_start = at_start;
            }
        });
        Ok(())
    }

    pub(super) async fn read_thread(&self, room: &str, root: &str, event: &str) -> Result<()> {
        use matrix_sdk::ruma::api::client::receipt::create_receipt::v3::ReceiptType;
        let event = EventId::parse(event)?;
        let receipt = {
            let s = self.handle.state.read().unwrap();
            if s.selection.room != room
                || !s.conversation.as_ref().is_some_and(|t| {
                    t.root == root
                        && t.rows
                            .iter()
                            .any(|r| r.event_id.as_deref() == Some(event.as_str()))
                })
            {
                return Ok(());
            }
            if s.send_public_receipts() {
                ReceiptType::Read
            } else {
                ReceiptType::ReadPrivate
            }
        };
        self.open_thread_timeline(room, root)?
            .send_single_receipt(receipt, event)
            .await?;
        Ok(())
    }
}

#[derive(Clone, Serialize)]
pub(super) struct RootSummary {
    pub(super) count: u32,
    pub(super) latest: Option<ReplyPreview>,
}

#[derive(Clone, Serialize)]
pub(super) struct ReplyPreview {
    pub(super) sender: String,
    name: Option<String>,
    avatar: Option<String>,
    body: String,
}

impl RootSummary {
    pub(super) fn read(content: &TimelineItemContent, media: &crate::media::Media) -> Option<Self> {
        let TimelineItemContent::MsgLike(message) = content else { return None };
        let summary = message.thread_summary.as_ref().filter(|s| s.num_replies > 0)?;
        let latest = if let TimelineDetails::Ready(reply) = &summary.latest_event {
            let (name, avatar) = match &reply.sender_profile {
                TimelineDetails::Ready(profile) => {
                    let name = profile.display_name.as_ref().map(|name| {
                        if profile.display_name_ambiguous { format!("{name} ({})", reply.sender) } else { name.clone() }
                    });
                    (name, media.avatar(profile.avatar_url.clone()))
                }
                _ => (None, None),
            };
            Some(ReplyPreview {
                sender: reply.sender.to_string(),
                name,
                avatar,
                body: body(Some(&reply.content)).split_whitespace().collect::<Vec<_>>().join(" ")
                    .chars().take(160).collect(),
            })
        } else {
            None
        };
        Some(Self { count: summary.num_replies, latest })
    }
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ThreadSummary {
    root: OwnedEventId,
    sender: String,
    timestamp: matrix_sdk::ruma::MilliSecondsSinceUnixEpoch,
    body: String,
    latest: Option<String>,
    latest_sender: Option<String>,
    count: u32,
    #[serde(skip)]
    last_activity: matrix_sdk::ruma::MilliSecondsSinceUnixEpoch,
    #[serde(skip)]
    latest_id: Option<OwnedEventId>,
}

pub(super) fn body(content: Option<&TimelineItemContent>) -> String {
    match content {
        Some(c) if c.is_unable_to_decrypt() => "Waiting for decryption keys…".into(),
        Some(c) if c.is_redacted() => "Message removed".into(),
        Some(c) => c
            .as_message()
            .map(|m| crate::spoilers::room_list_preview(&serde_json::json!(m.msgtype()), c.in_reply_to().is_some()))
            .or_else(|| c.as_poll().map(|p| p.results().question))
            .or_else(|| c.as_sticker().map(|s| s.content().body.clone()))
            .unwrap_or_else(|| "Room event".into()),
        None => "Room event".into(),
    }
}

impl From<ThreadListItem> for ThreadSummary {
    fn from(item: ThreadListItem) -> Self {
        Self {
            root: item.root_event.event_id.clone(),
            sender: item.root_event.sender.to_string(),
            timestamp: item.root_event.timestamp,
            body: body(item.root_event.content.as_ref()),
            latest: item.latest_event.as_ref().map(|event| body(event.content.as_ref())),
            count: item.num_replies,
            last_activity: item.latest_event.as_ref().unwrap_or(&item.root_event).timestamp,
            latest_sender: item.latest_event.as_ref().map(|event| event.sender.to_string()),
            latest_id: item.latest_event.map(|event| event.event_id),
        }
    }
}

impl ThreadSummary {
    async fn from_root(room: &matrix_sdk::Room, event: TimelineEvent) -> Option<Self> {
        let root = event.event_id()?.to_owned();
        let sender = event.sender()?.to_string();
        let timestamp = event.timestamp()?;
        let (last_activity, latest_sender, latest, count, latest_id) = match event.thread_summary_with_latest_event() {
            Some((summary, reply)) => (
                reply.timestamp(),
                reply.sender().map(|user| user.to_string()),
                Some(body(TimelineItemContent::from_event(room, reply).await.as_ref())),
                summary.num_replies,
                summary.latest_reply,
            ),
            None => (Some(timestamp), None, None, 0, None),
        };
        Some(Self { root, sender, timestamp, count, latest, latest_sender, latest_id, last_activity: last_activity?,
            body: body(TimelineItemContent::from_event(room, event).await.as_ref()) })
    }
}

#[derive(Default)]
pub struct ThreadPage {
    pub(super) mine: bool,
    items: imbl::Vector<ThreadSummary>,
    loading: bool,
    more: bool,
    error: String,
}

impl ThreadPage {
    pub fn display(&self, state: &super::State) -> serde_json::Value {
        // Live SDK diffs replace a root in place. Keep their indices intact and
        // sort only the references we hand to mods, newest activity first.
        let mut items: Vec<_> = self.items.iter().collect();
        items.sort_by_key(|item| std::cmp::Reverse(item.last_activity));
        let mut page = serde_json::json!({
            "items": items, "mine": self.mine, "loading": self.loading,
            "more": self.more, "error": self.error,
        });
        if !state.ignored_users.is_empty() || state.mjolnir_enabled() {
            let hidden = |sender: &str| state.hidden_preview_sender(&state.selection.room, sender);
            for (i, thread) in items.iter().enumerate() {
                if hidden(&thread.sender) {
                    page["items"][i]["body"] = serde_json::json!("Message hidden by a moderation rule");
                }
                if thread.latest_sender.as_deref().is_none_or(hidden) {
                    page["items"][i]["latest"] = serde_json::Value::Null;
                    page["items"][i]["latestSender"] = serde_json::Value::Null;
                }
            }
        }
        page
    }

    pub(super) fn receipt_targets(&self) -> std::collections::BTreeMap<OwnedEventId, OwnedEventId> {
        self.items.iter().filter_map(|t| Some((t.root.clone(), t.latest_id.clone()?))).collect()
    }
}

pub(super) struct ThreadList {
    paginate: mpsc::Sender<()>,
    listener: JoinHandle<()>,
}

impl Drop for ThreadList {
    fn drop(&mut self) {
        self.listener.abort();
    }
}

impl ThreadList {
    pub(super) fn open(room: matrix_sdk::Room, backend: Backend, mine: bool) -> Self {
        let (paginate, mut requests) = mpsc::channel(1);
        let _ = paginate.try_send(());
        let room_id = room.room_id().to_owned();
        backend.edit(|s| {
            s.threads = ThreadPage {
                mine,
                loading: true,
                ..Default::default()
            }
        });
        let listener = tokio::spawn(async move {
            if mine {
                participated(&room, &backend, requests).await;
                return;
            }
            let mut sync = room.subscribe_to_updates();
            let mut service = ThreadListService::new(room.clone());
            let (_, mut updates) = service.subscribe_to_items_updates();
            let mut refresh_depth = 0;
            loop {
                tokio::select! {
                    Some(()) = requests.recv() => {}
                    result = sync.recv() => {
                        match result {
                            Ok(RoomUpdate::Joined { updates, .. }) => {
                                let mut roots: HashSet<_> = updates.timeline.events.iter()
                                    .filter_map(|e| extract_thread_root(e.raw()))
                                    .collect();
                                if roots.is_empty() {
                                    continue;
                                }
                                let state = backend.state.read().unwrap();
                                for thread in &state.threads.items {
                                    roots.remove(thread.root.as_str());
                                }
                                if roots.is_empty() {
                                    continue;
                                }
                                refresh_depth = refresh_depth.max(state.threads.items.len() + roots.len());
                            }
                            Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => {
                                refresh_depth = backend.state.read().unwrap().threads.items.len().max(1);
                            }
                            Err(_) => break,
                            Ok(_) => continue,
                        }
                    }
                    Some(batch) = updates.next() => {
                        backend.edit(|s| {
                            if s.selection.room == room_id.as_str() && !s.threads.mine {
                                for diff in batch { diff.map(ThreadSummary::from).apply(&mut s.threads.items); }
                            }
                        });
                        continue;
                    }
                    else => break,
                }
                backend.edit(|s| {
                    if s.selection.room == room_id.as_str() && !s.threads.mine { s.threads.loading = true; }
                });
                // The service updates existing roots only. When sync introduces a
                // new root, keep the old list usable until its replacement is ready.
                let result = if refresh_depth > 0 {
                    let fresh = ThreadListService::new(room.clone());
                    let result = loop {
                        if let Err(e) = fresh.paginate().await {
                            break Err(e);
                        }
                        if fresh.items().len() >= refresh_depth
                            || matches!(
                                fresh.pagination_state(),
                                ThreadListPaginationState::Idle { end_reached: true }
                            )
                        {
                            break Ok(());
                        }
                    };
                    if result.is_ok() {
                        service = fresh;
                        let (items, stream) = service.subscribe_to_items_updates();
                        updates = stream;
                        backend.edit(|s| {
                            if s.selection.room == room_id.as_str() && !s.threads.mine {
                                s.threads.items = items.into_iter().map(Into::into).collect();
                            }
                        });
                        refresh_depth = 0;
                    }
                    result
                } else {
                    service.paginate().await
                };
                backend.edit(|s| {
                    if s.selection.room != room_id.as_str() || s.threads.mine {
                        return;
                    }
                    s.threads.more = result.is_err()
                        || matches!(
                            service.pagination_state(),
                            ThreadListPaginationState::Idle { end_reached: false }
                        );
                    s.threads.error = result.err().map(|e| e.to_string()).unwrap_or_default();
                    s.threads.loading = false;
                });
            }
        });
        Self { paginate, listener }
    }

    pub(super) fn next_page(&self) {
        let _ = self.paginate.try_send(());
    }
}

fn observe_reply(
    own_replies: &mut HashMap<OwnedEventId, OwnedEventId>, room: &matrix_sdk::Room,
    rules: &RedactionRules, event: &TimelineEvent,
) -> bool {
    if let Some(target) = extract_redaction_target(event.raw(), rules) {
        own_replies.remove(&target);
        return true;
    }
    let Some(root) = extract_thread_root(event.raw()) else { return false };
    if event.sender().as_deref() == Some(room.own_user_id()) && let Some(id) = event.event_id() {
        own_replies.insert(id.to_owned(), root);
    }
    true
}

// The SDK's observable ThreadListService always requests include=all. Ask
// the server for participation, including replies outside the local history.
async fn participated(
    room: &matrix_sdk::Room, backend: &Backend, mut requests: mpsc::Receiver<()>,
) {
    use tokio::sync::broadcast::error::RecvError;
    let mut sync = room.subscribe_to_updates();
    let rules = room.clone_info().room_version_rules_or_default().redaction;
    let mut own_replies = HashMap::new();
    if let Some(cache) = room.client().event_cache()
        && let Ok((cache, _)) = cache.room(room.room_id()).await
        && let Ok(events) = cache.events().await
    {
        for event in events {
            observe_reply(&mut own_replies, room, &rules, &event);
        }
    }
    let mut items = imbl::Vector::new();
    let mut cursor = None;
    let mut pages = 0;
    let mut refresh = true;
    let current = |s: &super::State| s.selection.room == room.room_id().as_str() && s.threads.mine;
    loop {
        tokio::select! {
            request = requests.recv() => {
                if request.is_none() { break; }
                if !refresh && cursor.is_none() { continue; }
            }
            update = sync.recv() => match update {
                Ok(RoomUpdate::Joined { updates, .. }) => {
                    let mut changed = false;
                    for event in &updates.timeline.events {
                        changed |= observe_reply(&mut own_replies, room, &rules, event);
                    }
                    if !changed { continue; }
                    refresh = true;
                }
                Err(RecvError::Lagged(_)) => refresh = true,
                Err(RecvError::Closed) => break,
                _ => continue,
            },
        }
        backend.edit(|s| if current(s) { s.threads.loading = true; });
        let mut next = if refresh { imbl::Vector::new() } else { items.clone() };
        let mut token = if refresh { None } else { cursor.clone() };
        let target = if refresh { pages.max(1) } else { pages + 1 };
        let mut loaded = if refresh { 0 } else { pages };
        let result = loop {
            let page = room.list_threads(matrix_sdk::room::ListThreadsOptions {
                include_threads: matrix_sdk::ruma::api::client::threads::get_threads::v1::IncludeThreads::Participated,
                from: token.take(), limit: Some(10u32.into()),
            }).await;
            let page = match page { Ok(page) => page, Err(error) => break Err(error) };
            for event in page.chunk {
                if let Some(thread) = ThreadSummary::from_root(room, event).await
                    && !next.iter().any(|t: &ThreadSummary| t.root == thread.root)
                {
                    next.push_back(thread);
                }
            }
            token = page.prev_batch_token;
            loaded += 1;
            if token.is_none() || loaded >= target { break Ok(()); }
        };
        if result.is_ok() {
            // Synapse can return a cached negative participation result after
            // another device has already sent us our own reply through sync.
            if refresh {
                for root in own_replies.values().collect::<HashSet<_>>() {
                    if !next.iter().any(|t| t.root == root.as_str())
                        && let Ok(event) = room.event(root, None).await
                        && let Some(thread) = ThreadSummary::from_root(room, event).await
                        && thread.count > 0
                    {
                        let index = next.iter().position(|t| t.last_activity < thread.last_activity).unwrap_or(next.len());
                        next.insert(index, thread);
                    }
                }
            }
            items = next;
            pages = loaded;
            cursor = token;
            refresh = false;
        }
        backend.edit(|s| if current(s) {
            s.threads.items = items.clone();
            s.threads.more = result.is_err() || cursor.is_some();
            s.threads.error = result.err().map(|e| e.to_string()).unwrap_or_default();
            s.threads.loading = false;
        });
    }
}

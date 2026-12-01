use futures_util::StreamExt;
use matrix_sdk_ui::timeline::thread_list_service::{
    ThreadListItem, ThreadListItemEvent, ThreadListPaginationState, ThreadListService,
};
use serde::Serialize;
use tokio::{sync::mpsc, task::JoinHandle};

use super::{Actor, Backend, RoomPanel, RowSource, Rows};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{ruma::EventId, serde_helpers::extract_thread_root, sync::RoomUpdate};
use matrix_sdk_ui::timeline::{RoomExt, TimelineFocus};
use std::{collections::HashSet, sync::Arc};

#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Conversation {
    pub root: String,
    pub(super) rows: Rows,
    at_start: bool,
    pub(super) send_revision: u64,
    #[serde(flatten)]
    pub(super) draft: super::drafts::TextDraft,
}

impl Conversation {
    pub fn display(&self, state: &super::State) -> serde_json::Value {
        let filter = state.timeline_filter();
        let rows = self.rows.iter().filter(|r| state.shows_event(filter, r, true)
            || !matches!(r.notice, super::timeline_filter::Notice::HiddenEvent) && r.event_id.as_deref() == Some(self.root.as_str()));
        serde_json::json!({"root":self.root, "rows":rows.map(|r| state.display_row(r)).collect::<Vec<_>>(),
            "atStart":self.at_start, "sendRevision":self.send_revision, "draft":self.draft.text, "draftError":self.draft.error})
    }
}

impl Actor {
    pub(super) async fn open_thread(&mut self, room: &str, root: &EventId) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().has_room_panel,
            "this layout has no room panel"
        );
        let room = self.timeline(room)?.room();
        let draft = super::drafts::TextDraft::load(room, Some(root)).await?;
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
            s.conversation = Some(Conversation {
                root: root.to_string(),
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
#[serde(rename_all = "camelCase")]
pub struct ThreadSummary {
    root: String,
    sender: String,
    body: String,
    latest: Option<String>,
    count: u32,
}

fn body(event: &ThreadListItemEvent) -> String {
    match &event.content {
        Some(c) if c.is_unable_to_decrypt() => "Waiting for decryption keys…".into(),
        Some(c) if c.is_redacted() => "Message removed".into(),
        Some(c) => c
            .as_message()
            .map(|m| m.body().to_owned())
            .or_else(|| c.as_poll().map(|p| p.results().question))
            .unwrap_or_else(|| "Room event".into()),
        None => "Room event".into(),
    }
}

impl From<ThreadListItem> for ThreadSummary {
    fn from(item: ThreadListItem) -> Self {
        Self {
            root: item.root_event.event_id.to_string(),
            sender: item.root_event.sender.to_string(),
            body: body(&item.root_event),
            latest: item.latest_event.as_ref().map(body),
            count: item.num_replies,
        }
    }
}

#[derive(Default, Serialize)]
pub struct ThreadPage {
    items: imbl::Vector<ThreadSummary>,
    loading: bool,
    more: bool,
    error: String,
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
    pub(super) fn open(room: matrix_sdk::Room, backend: Backend) -> Self {
        let (paginate, mut requests) = mpsc::channel(1);
        let _ = paginate.try_send(());
        let room_id = room.room_id().to_owned();
        backend.edit(|s| {
            s.threads = ThreadPage {
                loading: true,
                ..Default::default()
            }
        });
        let listener = tokio::spawn(async move {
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
                            if s.selection.room == room_id.as_str() {
                                for diff in batch { diff.map(ThreadSummary::from).apply(&mut s.threads.items); }
                            }
                        });
                        continue;
                    }
                    else => break,
                }
                backend.edit(|s| s.threads.loading = true);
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
                            if s.selection.room == room_id.as_str() {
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
                    if s.selection.room != room_id.as_str() {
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

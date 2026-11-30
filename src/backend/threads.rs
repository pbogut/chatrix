use futures_util::StreamExt;
use matrix_sdk_ui::timeline::thread_list_service::{
    ThreadListItem, ThreadListItemEvent, ThreadListPaginationState, ThreadListService,
};
use serde::Serialize;
use tokio::{sync::mpsc, task::JoinHandle};

use super::{Actor, Backend, RoomPanel, Row, RowSource};
use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::EventId;
use matrix_sdk_ui::timeline::{RoomExt, TimelineFocus};
use std::sync::Arc;

#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Conversation {
    pub(super) root: String,
    pub(super) rows: imbl::Vector<Row>,
    at_start: bool,
    #[serde(flatten)]
    pub(super) draft: super::drafts::TextDraft,
}

impl Actor {
    pub(super) async fn open_thread(&mut self, room: &str, root: &str) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().has_room_panel,
            "this layout has no room panel"
        );
        let root_id = EventId::parse(root)?;
        let draft =
            super::drafts::TextDraft::load(self.timeline(room)?.room(), Some(&root_id)).await?;
        let timeline = self
            .timeline(room)?
            .room()
            .timeline_builder()
            .track_read_marker_and_receipts(
                matrix_sdk_ui::timeline::TimelineReadReceiptTracking::AllEvents,
            )
            .with_focus(TimelineFocus::Thread { thread_id: root_id })
            .build()
            .await?;
        let at_start = timeline.paginate_backwards(30).await?;
        self.handle
            .edit(|s| s.room_panel = Some(RoomPanel::Threads));
        self.refresh_room_panel().await?;
        self.handle.edit(|s| {
            s.conversation = Some(Conversation {
                root: root.into(),
                at_start,
                draft,
                ..Default::default()
            })
        });
        self.thread_timeline = Some(
            self.subscribe_rows(Arc::new(timeline), RowSource::Thread(root.into()))
                .await,
        );
        Ok(())
    }

    pub(super) fn open_thread_timeline(
        &self,
        room: &str,
        root: &str,
    ) -> Result<&matrix_sdk_ui::Timeline> {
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
        let timeline = self.open_thread_timeline(room, root)?;
        let receipt = {
            let s = self.handle.state.read().unwrap();
            ensure!(
                s.conversation
                    .as_ref()
                    .is_some_and(|t| t.rows.iter().any(|r| r.event_id.as_deref() == Some(event))),
                "message is no longer in the thread"
            );
            if s.send_public_receipts() {
                ReceiptType::Read
            } else {
                ReceiptType::ReadPrivate
            }
        };
        timeline
            .send_single_receipt(receipt, EventId::parse(event)?)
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
            let service = ThreadListService::new(room);
            let (initial, mut updates) = service.subscribe_to_items_updates();
            backend.edit(|s| {
                if s.selection.room == room_id.as_str() {
                    s.threads.items = initial.into_iter().map(Into::into).collect();
                }
            });
            loop {
                tokio::select! {
                    Some(()) = requests.recv() => {
                        backend.edit(|s| s.threads.loading = true);
                        let result = service.paginate().await;
                        backend.edit(|s| {
                            if s.selection.room != room_id.as_str() { return; }
                            s.threads.error = result.err().map(|e| e.to_string()).unwrap_or_default();
                            s.threads.loading = false;
                            s.threads.more = matches!(service.pagination_state(), ThreadListPaginationState::Idle { end_reached: false });
                        });
                    }
                    Some(batch) = updates.next() => backend.edit(|s| {
                        if s.selection.room == room_id.as_str() {
                            for diff in batch { diff.map(ThreadSummary::from).apply(&mut s.threads.items); }
                        }
                    }),
                    else => break,
                }
            }
        });
        Self { paginate, listener }
    }

    pub(super) fn next_page(&self) {
        let _ = self.paginate.try_send(());
    }
}

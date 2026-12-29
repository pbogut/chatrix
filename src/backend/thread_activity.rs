use anyhow::{Context, Result};
use matrix_sdk::{
    Client,
    ruma::{
        OwnedEventId, OwnedRoomId,
        events::{
            AnySyncEphemeralRoomEvent, MessageLikeEventType,
            receipt::{ReceiptThread, ReceiptType},
            relation::RelationType,
        },
    },
    serde_helpers::{extract_relation, extract_thread_root},
    sync::SyncResponse,
};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

// The SDK stores counts per thread; it doesn't expose a list of unread roots.
const STORE_KEY: &[u8] = b"chatrix.unread_threads.v1";

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Level {
    Activity,
    Notification,
    Highlight,
}

#[derive(Clone, Copy, PartialEq, Deserialize, Serialize)]
struct Activity {
    level: Level,
    timestamp: u64,
}

#[derive(Clone, Default, PartialEq, Deserialize, Serialize)]
pub(super) struct UnreadThreads(BTreeMap<OwnedRoomId, BTreeMap<OwnedEventId, Activity>>);

#[derive(Serialize)]
pub struct RoomActivity {
    room: OwnedRoomId,
    level: Level,
    roots: BTreeMap<OwnedEventId, Level>,
    timestamp: u64,
}

impl UnreadThreads {
    /// The SDK keeps independent receipt positions for room and thread
    /// timelines. Capture the latest known reply to each unread thread.
    pub(super) async fn unread_targets(&self, room: &matrix_sdk::Room) -> Result<Vec<(OwnedEventId, OwnedEventId)>> {
        let client = room.client();
        let mut targets = Vec::new();
        if let Some(threads) = self.0.get(room.room_id()) {
            let cache = client.event_cache().context("thread event cache unavailable")?;
            for root in threads.keys() {
                if let Some(info) = cache.thread_info(room.room_id(), root).await?
                    && let Some(latest) = info.latest_event
                {
                    targets.push((root.clone(), latest));
                }
            }
        }
        Ok(targets)
    }

    pub async fn load(client: &Client) -> Result<Self> {
        match client.state_store().get_custom_value(STORE_KEY).await? {
            Some(bytes) => Ok(serde_json::from_slice(&bytes)?),
            None => Ok(Self::default()),
        }
    }

    pub fn rooms(&self) -> Vec<RoomActivity> {
        let mut rooms = Vec::new();
        for (room, threads) in &self.0 {
            if let Some(level) = threads.values().map(|t| t.level).max() {
                rooms.push(RoomActivity {
                    room: room.clone(),
                    level,
                    roots: threads.iter().map(|(root, activity)| (root.clone(), activity.level)).collect(),
                    timestamp: threads
                        .values()
                        .map(|t| t.timestamp)
                        .max()
                        .unwrap_or_default(),
                });
            }
        }
        rooms.sort_by_key(|r| std::cmp::Reverse((r.level, r.timestamp)));
        rooms
    }

    pub fn tracked_rooms(&self) -> BTreeSet<OwnedRoomId> {
        self.0.keys().cloned().collect()
    }

    pub async fn update(
        &mut self,
        client: &Client,
        sync: &SyncResponse,
        pending: &mut BTreeSet<OwnedRoomId>,
    ) -> Result<bool> {
        if sync.rooms.joined.is_empty() && sync.rooms.left.is_empty() {
            return Ok(false);
        }
        let mut next = self.clone();
        for room in sync.rooms.left.keys() {
            next.0.remove(room);
            pending.remove(room);
        }
        for (room, update) in &sync.rooms.joined {
            let mut roots = BTreeMap::new();
            for event in &update.timeline.events {
                let (root, timestamp) = match extract_relation(event.raw()) {
                    Some((RelationType::Thread, root)) => (root, event.timestamp()),
                    // A poll can end after its question's thread was read and
                    // removed from the index. The end references the question.
                    Some((RelationType::Reference, question)) if matches!(
                        event.raw().get_field::<MessageLikeEventType>("type"),
                        Ok(Some(MessageLikeEventType::PollEnd | MessageLikeEventType::UnstablePollEnd))
                    ) => {
                        let cache = client.event_cache().context("thread event cache unavailable")?;
                        let (history, _handle) = cache.room(room).await?;
                        let Some(reply) = history.find_event(&question).await? else { continue };
                        let Some(root) = extract_thread_root(reply.raw()) else { continue };
                        (root, reply.timestamp())
                    }
                    _ => continue,
                };
                let ts = timestamp.map_or(0, |ts| u64::from(ts.0));
                let time = roots.entry(root).or_default();
                *time = ts.max(*time);
            }
            // Receipts, redactions and edits can change a known thread's count
            // without delivering a new reply.
            if let Some(known) = self.0.get(room) {
                for (root, activity) in known {
                    let time = roots.entry(root.clone()).or_default();
                    *time = activity.timestamp.max(*time);
                }
            }
            if roots.is_empty() {
                continue;
            }
            let bulk = pending.contains(room) || update.ephemeral.iter().any(|raw| {
                let Some(own) = client.user_id() else { return false };
                let Ok(AnySyncEphemeralRoomEvent::Receipt(event)) = raw.deserialize() else { return false };
                event.content.0.values().any(|types| types.iter().any(|(kind, users)| {
                    matches!(kind, ReceiptType::Read | ReceiptType::ReadPrivate)
                        && users.get(own).is_some_and(|r| r.thread == ReceiptThread::Unthreaded)
                }))
            });
            next.refresh(client, room, roots, bulk, pending).await?;
        }
        self.save(client, next).await
    }

    pub async fn retry(
        &mut self,
        client: &Client,
        room: &OwnedRoomId,
        pending: &mut BTreeSet<OwnedRoomId>,
    ) -> Result<bool> {
        let Some(known) = self.0.get(room) else { return Ok(false) };
        let roots = known.iter().map(|(root, activity)| (root.clone(), activity.timestamp)).collect();
        let mut next = self.clone();
        next.refresh(client, room, roots, true, pending).await?;
        self.save(client, next).await
    }

    async fn refresh(
        &mut self, client: &Client, room: &OwnedRoomId, roots: BTreeMap<OwnedEventId, u64>,
        bulk: bool, pending: &mut BTreeSet<OwnedRoomId>,
    ) -> Result<()> {
        let cache = client.event_cache().context("thread event cache unavailable")?;
        if bulk {
            if cache.apply_unthreaded_receipts(room, roots.keys()).await? {
                pending.remove(room);
            } else {
                pending.insert(room.clone());
            }
        }
        let threads = self.0.entry(room.clone()).or_default();
        for (root, timestamp) in roots {
            let Some(info) = cache.thread_info(room, &root).await? else {
                continue;
            };
            let r = info.read_receipts;
            let level = if r.num_mentions > 0 {
                Level::Highlight
            } else if r.num_notifications > 0 {
                Level::Notification
            } else if r.num_unread > 0 {
                Level::Activity
            } else {
                threads.remove(&root);
                continue;
            };
            threads.insert(root, Activity { level, timestamp });
        }
        if threads.is_empty() {
            self.0.remove(room);
            pending.remove(room);
        }
        Ok(())
    }

    async fn save(&mut self, client: &Client, next: Self) -> Result<bool> {
        if next == *self {
            return Ok(false);
        }
        client
            .state_store()
            .set_custom_value_no_read(STORE_KEY, serde_json::to_vec(&next)?)
            .await?;
        *self = next;
        Ok(true)
    }
}

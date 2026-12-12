use std::collections::BTreeSet;

use matrix_sdk::{
    Client,
    ruma::{MilliSecondsSinceUnixEpoch, OwnedRoomId, OwnedTransactionId, RoomId},
    send_queue::{LocalEcho, LocalEchoContent, RoomSendQueueUpdate, SendQueueUpdate},
};
use serde_json::{Map, Value, json};

const METRICS: &str = "io.element.performance_metrics";

impl super::Actor {
    pub(super) fn send_timing_metadata(&self) -> Option<Map<String, Value>> {
        (self.deployment.setting_defaults.send_timing == Some(true)).then(|| {
            Map::from_iter([(METRICS.into(), json!({"sendStartTs": MilliSecondsSinceUnixEpoch::now()}))])
        })
    }
}

// Only a successful send of a decorated local echo gets a response. Sync
// replays, other devices and retries of a cancelled send must not trigger one.
pub(super) struct Timings(Option<BTreeSet<(OwnedRoomId, OwnedTransactionId)>>);

impl Timings {
    pub(super) fn new(enabled: Option<bool>) -> Self {
        Self(enabled.unwrap_or(false).then(BTreeSet::new))
    }

    pub(super) fn track(&mut self, room: &RoomId, echo: &LocalEcho) {
        if let Some(pending) = &mut self.0
            && let LocalEchoContent::Event { serialized_event, .. } = &echo.content
            && let (raw, "m.room.message") = serialized_event.raw()
            && let Ok(Some(metrics)) = raw.get_field::<Value>(METRICS)
            && metrics["sendStartTs"].is_u64()
        {
            pending.insert((room.to_owned(), echo.transaction_id.clone()));
        }
    }

    pub(super) fn update(&mut self, client: &Client, update: &SendQueueUpdate) {
        let Some(pending) = &mut self.0 else { return };
        let room_id = &update.room_id;
        match &update.update {
            RoomSendQueueUpdate::NewLocalEvent(echo) => self.track(room_id, echo),
            RoomSendQueueUpdate::CancelledLocalEvent { transaction_id } => {
                pending.remove(&(room_id.clone(), transaction_id.clone()));
            }
            RoomSendQueueUpdate::SentEvent { transaction_id, event_id } => {
                if !pending.remove(&(room_id.clone(), transaction_id.clone())) { return }
                let Some(room) = client.get_room(room_id) else { return };
                let content = json!({ (METRICS): {
                    "forEventId":event_id, "responseTs":MilliSecondsSinceUnixEpoch::now(), "kind":"send_time",
                }});
                // This best-effort event uses the room's encryption. Failure must
                // never block the next message or retry the original send.
                tokio::spawn(async move {
                    let _ = room.send_raw("io.element.performance_metric", content).await;
                });
            }
            _ => {}
        }
    }
}

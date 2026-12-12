use std::collections::{BTreeMap, BTreeSet};

use anyhow::Result;
use matrix_sdk::{
    Client,
    send_queue::{LocalEchoContent, RoomSendQueueUpdate, SendQueueUpdate},
};

#[derive(Default)]
pub struct SendFailures(BTreeMap<String, BTreeSet<String>>);

impl SendFailures {
    pub(super) async fn load(client: &Client, timings: &mut super::send_timing::Timings) -> Result<Self> {
        let mut failures = Self::default();
        for id in client.state_store().load_rooms_with_unsent_requests().await? {
            let Some(room) = client.get_room(&id) else { continue };
            let (echoes, _) = room.send_queue().subscribe().await?;
            for echo in echoes {
                timings.track(&id, &echo);
                if matches!(echo.content, LocalEchoContent::Event { send_error: Some(_), .. }
                    | LocalEchoContent::Redaction { send_error: Some(_), .. })
                {
                    failures.0.entry(id.to_string()).or_default().insert(echo.transaction_id.to_string());
                }
            }
        }
        Ok(failures)
    }

    pub fn rooms(&self) -> impl Iterator<Item = &String> {
        self.0.keys()
    }

    pub fn update(&mut self, update: SendQueueUpdate) {
        let room = update.room_id.as_str();
        match update.update {
            RoomSendQueueUpdate::SendError { transaction_id, .. } => {
                self.0.entry(room.to_owned()).or_default().insert(transaction_id.to_string());
            }
            RoomSendQueueUpdate::CancelledLocalEvent { transaction_id }
            | RoomSendQueueUpdate::RetryEvent { transaction_id }
            | RoomSendQueueUpdate::SentEvent { transaction_id, .. } => {
                if let Some(failures) = self.0.get_mut(room) {
                    failures.remove(transaction_id.as_str());
                    if failures.is_empty() { self.0.remove(room); }
                }
            }
            _ => {}
        }
    }
}

use anyhow::Result;
use matrix_sdk::{Room, ruma::{OwnedEventId, serde::Raw}};
use serde_json::{Value, json};
use tokio::{sync::mpsc, task::JoinHandle};

const EVENT: &str = "im.vector.room.read_pins";
pub(super) const PIN_LIMIT: usize = 100;

enum Read {
    List(Vec<OwnedEventId>),
    Own(OwnedEventId),
}

// A local pin and a newly opened list can arrive before either account-data
// write reaches /sync. Serialize their read-modify-writes outside the actor.
pub(super) struct PinReads {
    tx: mpsc::UnboundedSender<(Room, Read)>,
    task: JoinHandle<()>,
}

impl Drop for PinReads {
    fn drop(&mut self) {
        self.task.abort();
    }
}

impl PinReads {
    pub(super) fn start(handle: super::Backend) -> Self {
        let (tx, mut rx) = mpsc::unbounded_channel();
        let task = tokio::spawn(async move {
            while let Some((room, read)) = rx.recv().await {
                if let Err(error) = publish(room, read).await {
                    handle.edit(|s| s.notice = format!("Saving read pins: {error:#}"));
                }
            }
        });
        Self { tx, task }
    }

    pub(super) fn opened(&self, room: &Room) {
        let ids: Vec<_> = room.pinned_event_ids().unwrap_or_default().into_iter().take(PIN_LIMIT).collect();
        if !ids.is_empty() {
            let _ = self.tx.send((room.clone(), Read::List(ids)));
        }
    }

    pub(super) fn pinned(&self, room: &Room, event: OwnedEventId) {
        let _ = self.tx.send((room.clone(), Read::Own(event)));
    }
}

async fn publish(room: Room, read: Read) -> Result<()> {
    if let Read::List(ids) = &read
        && let Some(data) = room.account_data(EVENT.into()).await?
        && let Some(content) = data.get_field::<Value>("content")?
        && let Some(seen) = content["event_ids"].as_array()
        && ids.iter().all(|id| seen.iter().any(|v| v == id.as_str()))
    {
        return Ok(());
    }
    let mut content = super::media_policy::room_account_content(&room, EVENT).await?;
    let mut seen: Vec<OwnedEventId> = content.remove("event_ids").map(serde_json::from_value)
        .transpose()?.unwrap_or_default();
    match read {
        Read::List(ids) if ids.iter().any(|id| !seen.contains(id)) => seen = ids,
        Read::Own(id) if !seen.contains(&id) => seen.push(id),
        _ => return Ok(()),
    }
    content.insert("event_ids".into(), json!(seen));
    room.set_account_data_raw(EVENT.into(), Raw::new(&content)?.cast_unchecked()).await?;
    Ok(())
}

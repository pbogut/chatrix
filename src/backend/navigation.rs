use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::EventId;
use serde::Serialize;

use super::{Actor, State};

#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TimelineNavigation {
    pub(super) generation: u64,
    pub(super) historical: bool,
    pub(super) at_end: bool,
    revision: u64,
    target: Option<String>,
}

impl TimelineNavigation {
    pub(super) fn replace(&mut self, historical: bool) {
        self.generation += 1;
        self.historical = historical;
        self.at_end = false;
        self.target = None;
    }

    fn reveal(&mut self, row: String) {
        self.revision += 1;
        self.target = Some(row);
    }
}

impl State {
    fn event_row(&self, room: &str, event: &EventId) -> Option<String> {
        if self.selection.room != room {
            return None;
        }
        self.rows
            .iter()
            .find(|r| r.event_id.as_deref() == Some(event.as_str()))
            .map(|r| r.id.clone())
    }
}

impl Actor {
    pub(super) async fn open_event(&mut self, room: &str, event: &str) -> Result<()> {
        let event = EventId::parse(event)?;
        let loaded = self.handle.state.read().unwrap().event_row(room, &event);
        let row = if let Some(row) = loaded {
            row
        } else {
            self.open_timeline(room, Some(&event)).await?;
            self.handle
                .state
                .read()
                .unwrap()
                .event_row(room, &event)
                .context("event is not visible in this room")?
        };
        self.handle.edit(|s| {
            s.navigation.reveal(row);
            s.room_search_request = None;
            s.narrow_navigation = false;
        });
        Ok(())
    }

    pub(super) async fn later_events(&self, room: &str) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().navigation.historical,
            "already viewing live messages"
        );
        let at_end = self.timeline(room)?.paginate_forwards(40).await?;
        self.handle.edit(|s| s.navigation.at_end = at_end);
        Ok(())
    }
}

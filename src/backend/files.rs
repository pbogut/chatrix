use anyhow::{Result, ensure};
use matrix_sdk::ruma::{
    TransactionId,
    events::{
        AnySyncMessageLikeEvent, AnySyncTimelineEvent, SyncMessageLikeEvent, TimelineEventType,
        room::message::MessageType,
    },
};
use matrix_sdk_ui::timeline::{RoomExt, default_event_filter};
use serde_json::{Value, json};
use std::sync::Arc;

use super::{Actor, RowSource, Rows, State, sender_profiles};

#[derive(Default)]
pub(super) struct Gallery {
    pub(super) rows: Rows,
    at_start: bool,
}

impl State {
    pub fn room_files(&self) -> Value {
        if self.guest {
            return json!({"items": [], "atStart": true});
        }
        // Mods can also read the loaded messages before opening Files.
        let (rows, at_start) = if let Some(gallery) = &self.gallery {
            let current = self
                .appearance
                .current_profiles(&self.preferences, &self.setting_defaults);
            let rows = sender_profiles::room_rows(&gallery.rows, current, &Default::default())
                .collect::<Rows>();
            (rows, gallery.at_start)
        } else {
            (self.timeline_rows().clone(), self.navigation.at_start)
        };
        let files: Vec<_> = rows
            .iter()
            .rev()
            .filter(|r| {
                r.event_id.is_some()
                    && r.attachment.is_some()
                    && !self.ignored_users.contains(&r.sender)
            })
            .map(|r| self.display_row(r))
            .filter(|r| !r.hidden_by_policy)
            .collect();
        json!({"items": files, "atStart": at_start})
    }
}

impl Actor {
    pub(super) async fn open_files(&mut self, id: &str) -> Result<()> {
        ensure!(
            !self.handle.state.read().unwrap().guest,
            "sign in to view files"
        );
        let room = self.timeline(id)?.room();
        if self.gallery.is_some() {
            return Ok(());
        }
        // Keep membership transitions for historical sender names. The SDK
        // still processes edits, redactions and late room keys for these rows.
        let builder = room
            .timeline_builder()
            .with_internal_id_prefix(format!("file-{}-", TransactionId::new()))
            .event_filter(|event, rules| {
                matches!(event.event_type(), TimelineEventType::RoomMember)
                    || matches!(event, AnySyncTimelineEvent::MessageLike(
                        AnySyncMessageLikeEvent::RoomMessage(SyncMessageLikeEvent::Original(ev)))
                        if matches!(ev.content.msgtype, MessageType::Image(_) | MessageType::File(_)
                            | MessageType::Audio(_) | MessageType::Video(_))
                            && default_event_filter(event, rules))
            });
        let timeline = tokio::spawn(builder.build()).await??;
        self.handle.edit(|s| s.gallery = Some(Gallery::default()));
        self.gallery = Some(
            self.subscribe_rows(Arc::new(timeline), RowSource::Files)
                .await,
        );
        Ok(())
    }

    pub(super) async fn earlier_files(&mut self, id: &str) -> Result<()> {
        self.open_files(id).await?;
        let at_start = self
            .gallery
            .as_ref()
            .unwrap()
            .timeline
            .paginate_backwards(80)
            .await?;
        self.handle.edit(|s| {
            if let Some(gallery) = &mut s.gallery {
                gallery.at_start = at_start;
            }
        });
        Ok(())
    }
}

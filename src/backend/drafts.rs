use anyhow::{Context, Result};
use matrix_sdk::{
    ComposerDraft, ComposerDraftType, Room,
    ruma::{EventId, OwnedEventId, RoomId},
};
use serde::Serialize;

use super::{Actor, Backend, Command, State};

#[derive(Default, Serialize)]
pub struct TextDraft {
    #[serde(rename = "draft")]
    pub text: String,
    #[serde(rename = "draftError")]
    pub error: String,
}

impl TextDraft {
    pub(super) async fn load(room: &Room, thread: Option<&EventId>) -> Result<Self> {
        let stored = room.load_composer_draft(thread).await?;
        Ok(Self {
            text: stored.map(|d| d.plain_text).unwrap_or_default(),
            error: String::new(),
        })
    }
}

impl State {
    fn open_draft(&mut self, room: &str, thread: Option<&EventId>) -> Option<&mut TextDraft> {
        if self.selection.room != room {
            return None;
        }
        match thread {
            None => self.draft.as_mut(),
            Some(root) => self
                .conversation
                .as_mut()
                .filter(|c| c.root == root.as_str())
                .map(|c| &mut c.draft),
        }
    }
}

impl Backend {
    pub fn set_draft(&self, room: &str, body: &str, thread: Option<&str>) -> Result<()> {
        let root = thread.map(EventId::parse).transpose()?;
        let mut state = self.state.write().unwrap();
        let draft = state
            .open_draft(room, root.as_deref())
            .context("conversation is no longer open")?;
        if draft.text == body && draft.error.is_empty() {
            return Ok(());
        }
        draft.text = body.into();
        draft.error.clear();
        self.dispatch(Command::SaveDraft {
            device: state.device.clone(),
            room: room.into(),
            thread: root,
            body: body.into(),
        });
        let _ = self.wake.try_send(());
        Ok(())
    }
}

impl Actor {
    pub(super) async fn save_draft(
        &self,
        device: &str,
        room: &str,
        thread: Option<OwnedEventId>,
        body: String,
    ) -> Result<()> {
        let thread = thread.as_deref();
        if !self.matches(device)
            || self
                .handle
                .state
                .write()
                .unwrap()
                .open_draft(room, thread)
                .is_some_and(|d| d.text != body)
        {
            return Ok(());
        }
        let target = self
            .account
            .as_ref()
            .context("sign in first")?
            .client
            .get_room(&RoomId::parse(room)?)
            .context("draft room unavailable")?;
        let result = if body.is_empty() {
            target.clear_composer_draft(thread).await
        } else {
            target
                .save_composer_draft(
                    ComposerDraft {
                        plain_text: body.clone(),
                        html_text: None,
                        draft_type: ComposerDraftType::NewMessage,
                        attachments: Vec::new(),
                    },
                    thread,
                )
                .await
        };
        if let Err(e) = &result {
            self.handle.edit(|s| {
                if let Some(draft) = s.open_draft(room, thread).filter(|d| d.text == body) {
                    draft.error = format!("Draft was not saved: {e}");
                }
            });
        }
        Ok(result?)
    }

    pub(super) async fn clear_sent_draft(&self, room: &str, body: &str, thread: Option<&EventId>) {
        {
            let mut s = self.handle.state.write().unwrap();
            let Some(draft) = s
                .open_draft(room, thread)
                .filter(|d| !body.is_empty() && d.text == body)
            else {
                return;
            };
            draft.text.clear();
            draft.error.clear();
            if thread.is_none()
                && let Some(sender) = &s.typing_sender
            {
                sender.send_replace(None);
            }
            let _ = self.handle.wake.try_send(());
        }
        if let Ok(timeline) = self.timeline(room)
            && let Err(e) = timeline.room().clear_composer_draft(thread).await
        {
            self.handle.edit(|s| {
                if let Some(draft) = s.open_draft(room, thread) {
                    draft.error =
                        format!("Message queued, but the saved draft could not be cleared: {e}");
                }
            });
        }
    }
}

use anyhow::{Context, Result};
use matrix_sdk::{
    ComposerDraft, ComposerDraftType, Room,
    ruma::{EventId, OwnedEventId, RoomId},
};
use serde::Serialize;

use super::{Actor, Backend, Command, State};
use crate::media::AttachmentTarget;

#[derive(Default, Serialize)]
pub struct TextDraft {
    #[serde(rename = "draft")]
    pub text: String,
    #[serde(rename = "draftError")]
    pub error: String,
    #[serde(skip)]
    history: Option<HistoryPosition>,
    #[serde(skip)]
    selection: Option<std::ops::Range<usize>>,
    #[serde(skip)]
    insertion_caret: Option<usize>,
}

struct HistoryPosition {
    offset: usize,
    original: String,
}

impl TextDraft {
    pub(super) async fn load(room: &Room, thread: Option<&EventId>) -> Result<Self> {
        let stored = room.load_composer_draft(thread).await?;
        Ok(Self {
            text: stored.map(|d| d.plain_text).unwrap_or_default(),
            ..Self::default()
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
    /// The editor reports UTF-16 offsets; keep a byte range for edits to the Rust draft.
    pub fn remember_composer_selection(&self, room: &str, body: &str, start: usize, end: usize) {
        let mut state = self.state.write().unwrap();
        let Some(draft) = state
            .open_draft(room, None)
            .filter(|draft| draft.text == body)
        else {
            return;
        };
        let byte_at = |offset| {
            let mut utf16 = 0;
            for (byte, ch) in body.char_indices() {
                if utf16 == offset {
                    return Some(byte);
                }
                utf16 += ch.len_utf16();
            }
            (utf16 == offset).then_some(body.len())
        };
        draft.selection = byte_at(start)
            .zip(byte_at(end))
            .filter(|(a, b)| a <= b)
            .map(|(a, b)| a..b);
    }

    pub fn insert_composer_text(&self, room: &str, text: &str) -> Result<()> {
        let mut state = self.state.write().unwrap();
        let device = state.device.clone();
        let draft = state
            .open_draft(room, None)
            .context("room draft is not open")?;
        let end = draft.text.len();
        let range = draft.selection.take().unwrap_or(end..end);
        let caret = range.start + text.len();
        draft.text.replace_range(range, text);
        draft.selection = Some(caret..caret);
        draft.insertion_caret = Some(draft.text[..caret].encode_utf16().count());
        draft.history = None;
        draft.error.clear();
        self.queue_draft(&device, room, None, &draft.text);
        Ok(())
    }

    pub fn take_composer_caret(&self, room: &str) -> Option<usize> {
        self.state
            .write()
            .unwrap()
            .open_draft(room, None)?
            .insertion_caret
            .take()
    }

    pub fn set_draft(&self, room: &str, body: &str, thread: Option<&str>) -> Result<()> {
        let root = thread.map(EventId::parse).transpose()?;
        let mut state = self.state.write().unwrap();
        let draft = state
            .open_draft(room, root.as_deref())
            .context("conversation is no longer open")?;
        if draft.text == body && draft.error.is_empty() {
            return Ok(());
        }
        draft.history = None;
        draft.selection = None;
        draft.insertion_caret = None;
        draft.text = body.into();
        draft.error.clear();
        self.queue_draft(&state.device, room, root, body);
        Ok(())
    }

    pub fn recall_draft(&self, target: AttachmentTarget, older: bool) -> Result<Option<String>> {
        let mut state = self.state.write().unwrap();
        let State {
            send_history,
            selection,
            draft,
            conversation,
            device,
            ..
        } = &mut *state;
        anyhow::ensure!(
            target.room == selection.room,
            "conversation is no longer open"
        );
        let draft = match &target.thread {
            Some(id) => conversation
                .as_mut()
                .filter(|c| c.root == id.as_str())
                .map(|c| &mut c.draft),
            None => draft.as_mut(),
        }
        .context("conversation is no longer open")?;
        let Some(entries) = send_history.get(&target) else {
            return Ok(None);
        };
        let current = draft.history.as_ref().map_or(0, |pos| pos.offset);
        let offset = if older {
            (current + 1).min(entries.len())
        } else {
            current.saturating_sub(1)
        };
        if current == offset {
            return Ok(None);
        }
        draft.selection = None;
        draft.insertion_caret = None;
        if offset == 0 {
            draft.text = draft.history.take().unwrap().original;
        } else {
            draft
                .history
                .get_or_insert_with(|| HistoryPosition {
                    offset,
                    original: draft.text.clone(),
                })
                .offset = offset;
            draft.text.clone_from(&entries[entries.len() - offset]);
        }
        draft.error.clear();
        self.queue_draft(device, &target.room, target.thread, &draft.text);
        Ok(Some(draft.text.clone()))
    }

    fn queue_draft(&self, device: &str, room: &str, thread: Option<OwnedEventId>, body: &str) {
        self.dispatch(Command::SaveDraft {
            device: device.into(),
            room: room.into(),
            thread,
            body: body.into(),
        });
        let _ = self.wake.try_send(());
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

    pub(super) async fn record_sent_text(&self, room: &str, body: String, thread: Option<OwnedEventId>) {
        self.clear_sent_draft(room, &body, thread.as_deref()).await;
        self.handle.edit(|s| {
            let target = crate::media::AttachmentTarget { room: room.to_owned(), thread };
            let entries = s.send_history.entry(target).or_default();
            if entries.len() == 100 {
                entries.pop_front();
            }
            entries.push_back(body);
        });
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
            *draft = TextDraft::default();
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

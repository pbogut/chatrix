use anyhow::{Context, Result};
use matrix_sdk::{
    ComposerDraft, ComposerDraftType, Room,
    ruma::{EventId, OwnedEventId, RoomId},
};
use serde::{Deserialize, Serialize};

use super::{Actor, Backend, Command, State};
use crate::media::AttachmentTarget;

#[derive(Default, Serialize)]
pub struct TextDraft {
    #[serde(rename = "draft")]
    pub text: String,
    #[serde(rename = "roomMentions")]
    pub room_mentions: Vec<usize>,
    #[serde(rename = "draftError")]
    pub error: String,
    #[serde(skip)]
    edit: Option<EditDraft>,
    #[serde(skip)]
    focus_edit: Option<OwnedEventId>,
    #[serde(skip)]
    history: Option<HistoryPosition>,
    #[serde(skip)]
    selection: Option<std::ops::Range<usize>>,
    #[serde(skip)]
    insertion_caret: Option<usize>,
}

struct HistoryPosition {
    offset: usize,
    original: (String, Vec<usize>),
}

pub(super) struct Submission {
    pub device: String,
    pub target: AttachmentTarget,
    text: String,
    room_mentions: Vec<usize>,
}

#[cfg(test)]
#[tokio::test]
async fn rejected_caption_survives_mod_reload_and_new_typing() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
    });
    backend.set_draft(room, "Caption @room", None, vec![8])?;
    // The single-threaded executor won't run the signed-out worker until
    // flush. Drop the waiting mod and start a new draft before rejection.
    drop(backend.start_request(Command::SendAttachment {
        target: AttachmentTarget::room(room.into()),
        draft: "stale".into(),
        caption: "Caption @room".into(),
        mentions: Some(vec![8]),
    }));
    assert_eq!(backend.state.read().unwrap().draft.as_ref().unwrap().text, "");
    backend.set_draft(room, "Next @room", None, vec![5])?;
    backend.flush().await;
    let state = backend.state.read().unwrap();
    assert_eq!(state.draft.as_ref().unwrap().text, "Caption @room\nNext @room");
    assert_eq!(state.draft_room_mentions(None), [8, 19]);
    Ok(())
}

#[derive(Clone, Debug, Deserialize, PartialEq, Serialize)]
pub struct EditDraft {
    event: OwnedEventId,
    text: String,
    #[serde(default)]
    room_mentions: Vec<usize>,
}

// Keep explicit selections in the same SDK write as their text. The plain
// fallback stays readable by clients that don't understand this draft HTML.
fn draft_html(text: &str, positions: &[usize]) -> Option<String> {
    if positions.is_empty() {
        return None;
    }
    let escaped = text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    let data = serde_json::to_string(positions).ok()?;
    Some(format!(r#"<pre data-chatrix-room-mentions="{data}">{escaped}</pre>"#))
}

fn draft_positions(text: &str, html: &str) -> Option<Vec<usize>> {
    let data = html.strip_prefix("<pre data-chatrix-room-mentions=\"")?.split_once('"')?.0;
    let positions: Vec<usize> = serde_json::from_str(data).ok()?;
    (draft_html(text, &positions).as_deref() == Some(html)).then_some(positions)
}

#[test]
fn restored_selections_stay_with_the_original_draft() {
    let text = "🍃 @room & <@room> @room";
    let mut draft = TextDraft { text: text.into(), room_mentions: vec![3], ..Default::default() };
    let html = draft_html(text, &draft.room_mentions).unwrap();
    assert_eq!(draft_positions(text, &html), Some(vec![3]));
    assert!(draft_positions("other @room", &html).is_none());
    assert!(draft_html(text, &[]).is_none());
    draft.replace(0..0, "🌾");
    assert_eq!(draft.room_mentions, [5]);
    draft.replace(9..14, "@room");
    assert!(draft.room_mentions.is_empty());
}

#[test]
fn large_draft_and_edit_keep_only_the_selected_room_offset() -> Result<()> {
    let user = matrix_sdk::ruma::UserId::parse("@bob:test")?;
    let links = format!("{} ", crate::mentions::markup(&user)).repeat(147);
    let prefix = format!("🌻 @room\n{links}🍃 ");
    let text = format!("{prefix}@room tail");
    let selected = vec![prefix.encode_utf16().count()];
    let html = draft_html(&text, &selected).unwrap();
    assert_eq!(draft_positions(&text, &html), Some(selected.clone()));
    assert_eq!(crate::mentions::spans(&text).len(), 147);
    let mut edit = EditDraft { event: EventId::parse("$edit:test")?, text, room_mentions: selected };
    for positions in [edit.room_mentions.clone(), vec![3], vec![]] {
        edit.room_mentions = positions;
        let restored: EditDraft = serde_json::from_slice(&serde_json::to_vec(&edit)?)?;
        assert_eq!(restored, edit);
        assert_eq!(
            crate::mentions::intentional_room(&restored.text, &restored.text, &restored.room_mentions),
            !edit.room_mentions.is_empty()
        );
    }
    Ok(())
}

fn edit_key(room: &str, thread: Option<&EventId>) -> Vec<u8> {
    // Matrix identifiers can't contain a NUL; it separates the room and thread keys.
    format!("chatrix.edit\0{room}\0{}", thread.map_or("", |id| id.as_str())).into_bytes()
}

impl TextDraft {
    fn replace(&mut self, range: std::ops::Range<usize>, text: &str) {
        let start = self.text[..range.start].encode_utf16().count();
        let end = start + self.text[range.clone()].encode_utf16().count();
        let added = text.encode_utf16().count();
        self.room_mentions.retain_mut(|pos| {
            if *pos >= end {
                *pos = *pos - end + start + added;
                true
            } else {
                *pos + 5 <= start
            }
        });
        let caret = range.start + text.len();
        self.text.replace_range(range, text);
        self.selection = Some(caret..caret);
        self.insertion_caret = Some(self.text[..caret].encode_utf16().count());
        self.history = None;
        self.error.clear();
    }

    pub(super) async fn load(room: &Room, thread: Option<&EventId>) -> Result<Self> {
        let stored = room.load_composer_draft(thread).await?;
        let value = room.client().state_store().get_custom_value(&edit_key(room.room_id().as_str(), thread)).await?;
        let (edit, error) = match value.as_deref().map(serde_json::from_slice).transpose() {
            Ok(edit) => (edit, String::new()),
            Err(error) => (None, format!("Could not restore the unfinished edit: {error}")),
        };
        let room_mentions = stored.as_ref().and_then(|d| draft_positions(&d.plain_text, d.html_text.as_deref()?)).unwrap_or_default();
        Ok(Self {
            text: stored.map(|d| d.plain_text).unwrap_or_default(),
            room_mentions,
            edit,
            error,
            ..Self::default()
        })
    }
}

impl State {
    fn edit_context(&self, thread: Option<&str>) -> Option<(&TextDraft, &super::Rows)> {
        match thread {
            Some(root) => self.conversation.as_ref().filter(|c| c.root == root).map(|c| (&c.draft, &c.rows)),
            None => self.draft.as_ref().map(|d| (d, self.timeline_rows())),
        }
    }

    pub fn message_edit(&self, thread: Option<&str>) -> Option<serde_json::Value> {
        let (draft, rows) = self.edit_context(thread)?;
        let edit = draft.edit.as_ref()?;
        let row = rows.iter().find(|r| r.event_id.as_deref() == Some(edit.event.as_str()) && self.display_row(r).editable);
        Some(serde_json::json!({"eventId":edit.event, "text":edit.text, "roomMentions":edit.room_mentions, "rowId":row.map(|r| &r.id)}))
    }

    pub fn draft_room_mentions(&self, thread: Option<&str>) -> &[usize] {
        self.edit_context(thread).map_or(&[], |(draft, _)| &draft.room_mentions)
    }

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
    pub(super) fn take_submission(&self, command: &Command) -> Option<Submission> {
        let (target, body) = match command {
            Command::Send { room, root, body, commands, .. } => {
                // Slash commands can open a confirmation without sending.
                if *commands && body.trim_start().starts_with('/') { return None; }
                let thread = root.as_ref().map(EventId::parse).transpose().ok()?;
                (AttachmentTarget { room: room.clone(), thread }, body)
            }
            Command::SendAttachment { target, caption, .. } => (target.clone(), caption),
            _ => return None,
        };
        let mut state = self.state.write().unwrap();
        let draft = state.open_draft(&target.room, target.thread.as_deref())
            .filter(|d| !body.is_empty() && d.text == *body)?;
        let text = std::mem::take(&mut draft.text);
        let room_mentions = std::mem::take(&mut draft.room_mentions);
        *draft = TextDraft { edit: draft.edit.take(), ..TextDraft::default() };
        if target.thread.is_none() && let Some(sender) = &state.typing_sender {
            sender.send_replace(None);
        }
        let _ = self.wake.try_send(());
        Some(Submission { device: state.device.clone(), target, text, room_mentions })
    }

    pub(super) fn restore_submission(&self, submission: Submission) -> (String, AttachmentTarget, String, Vec<usize>) {
        let Submission { device, target, mut text, mut room_mentions } = submission;
        let mut state = self.state.write().unwrap();
        if state.device == device
            && let Some(draft) = state.open_draft(&target.room, target.thread.as_deref())
        {
            if !draft.text.is_empty() {
                text.push('\n');
                let offset = text.encode_utf16().count();
                room_mentions.extend(draft.room_mentions.iter().map(|pos| pos + offset));
                text.push_str(&draft.text);
            }
            *draft = TextDraft { text: text.clone(), room_mentions: room_mentions.clone(), edit: draft.edit.take(), ..TextDraft::default() };
            let _ = self.wake.try_send(());
        }
        (device, target, text, room_mentions)
    }

    pub fn set_message_edit(&self, room: &str, thread: Option<&str>, event: &str, text: Option<&str>, room_mentions: Vec<usize>) -> Result<()> {
        let event = EventId::parse(event)?;
        let root = thread.map(EventId::parse).transpose()?;
        let mut state = self.state.write().unwrap();
        anyhow::ensure!(state.selection.room == room, "the room is no longer open");
        let (draft, rows) = state.edit_context(thread).context("conversation is no longer open")?;
        if text.is_some() {
            anyhow::ensure!(rows.iter().any(|r| r.event_id.as_deref() == Some(event.as_str()) && state.display_row(r).editable),
                "this message cannot be edited here");
        } else if draft.edit.as_ref().is_none_or(|e| e.event != event) {
            return Ok(());
        }
        let edit = text.map(|text| EditDraft { event, text:text.into(), room_mentions });
        if draft.edit == edit {
            return Ok(());
        }
        self.store_open_edit(&mut state, room, root, edit, false);
        Ok(())
    }

    fn store_open_edit(&self, state: &mut State, room: &str, root: Option<OwnedEventId>, edit: Option<EditDraft>, focus: bool) {
        let draft = state.open_draft(room, root.as_deref()).unwrap();
        draft.focus_edit = edit.as_ref().filter(|_| focus).map(|edit| edit.event.clone());
        draft.edit.clone_from(&edit);
        self.dispatch(Command::StoreMessageEdit { device:state.device.clone(), room:room.into(), root, edit });
        let _ = self.wake.try_send(());
    }

    pub fn take_edit_focus(&self, room: &str, thread: Option<&str>, event: &str) -> bool {
        let mut state = self.state.write().unwrap();
        let Ok(root) = thread.map(EventId::parse).transpose() else { return false };
        let Some(draft) = state.open_draft(room, root.as_deref()) else { return false };
        draft.focus_edit.take_if(|target| target.as_str() == event).is_some()
    }

    pub fn move_message_edit(&self, room: &str, thread: Option<&str>, from: Option<&str>, forward: bool) -> Result<Option<&'static str>> {
        let root = thread.map(EventId::parse).transpose()?;
        let mut state = self.state.write().unwrap();
        let Some((draft, rows)) = state.edit_context(thread) else { return Ok(None) };
        if state.selection.room != room || draft.edit.as_ref().map(|edit| edit.event.as_str()) != from {
            return Ok(None);
        }
        let start = if let Some(edit) = &draft.edit {
            let Some(i) = rows.iter().position(|row| row.event_id.as_deref() == Some(edit.event.as_str())) else { return Ok(None) };
            if rows[i].edit_body.as_ref().unwrap_or(&rows[i].body) != &edit.text
                || rows[i].room_mentions != edit.room_mentions { return Ok(None); }
            if forward { i + 1 } else { i }
        } else if forward {
            return Ok(None);
        } else {
            rows.len()
        };
        // Element looks up to 100 events away; dates and read markers are not events.
        let candidates: Box<dyn Iterator<Item = _> + '_> = if forward {
            Box::new(rows.iter().skip(start))
        } else {
            Box::new(rows.iter().take(start).rev())
        };
        let next = candidates.filter_map(|row| row.event_id.as_ref().map(|id| (row, id))).take(100)
            .find(|(row, _)| row.own && row.editable && state.display_row(row).editable)
            .map(|(row, id)| EventId::parse(id).map(|event| EditDraft {
                event, text:row.edit_body.as_ref().unwrap_or(&row.body).clone(), room_mentions:row.room_mentions.clone()
            })).transpose()?;
        if next.is_none() && !forward { return Ok(None); }
        let destination = if next.is_some() { "edit" } else { "composer" };
        self.store_open_edit(&mut state, room, root, next, true);
        Ok(Some(destination))
    }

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
        draft.replace(range, text);
        self.queue_draft(&device, room, None, draft);
        Ok(())
    }

    pub(super) fn mention_profile(&self, room: &str, user: &matrix_sdk::ruma::UserId) -> Result<()> {
        let mut state = self.state.write().unwrap();
        anyhow::ensure!(state.composer_available() && state.profile.as_ref().is_some_and(|p|
            !p.own && p.person.id == user.as_str()), "choose a profile in a writable room");
        let colon = state.appearance.insert_trailing_colon(&state.preferences, &state.setting_defaults);
        let device = state.device.clone();
        let draft = state.open_draft(room, None).context("room draft is not open")?;
        // Element inserts before the selection, preserving the selected words.
        let at = draft.selection.as_ref().map_or(draft.text.len(), |range| range.start);
        let mut mention = crate::mentions::markup(user);
        mention.push_str(if at == 0 && colon { ": " } else { " " });
        draft.replace(at..at, &mention);
        self.queue_draft(&device, room, None, draft);
        state.room_search_request = None;
        state.narrow_navigation = false;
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

    pub fn set_draft(&self, room: &str, body: &str, thread: Option<&str>, room_mentions: Vec<usize>) -> Result<()> {
        let root = thread.map(EventId::parse).transpose()?;
        let mut state = self.state.write().unwrap();
        let device = state.device.clone();
        let draft = state
            .open_draft(room, root.as_deref())
            .context("conversation is no longer open")?;
        if draft.text == body && draft.room_mentions == room_mentions && draft.error.is_empty() {
            return Ok(());
        }
        draft.history = None;
        draft.selection = None;
        draft.insertion_caret = None;
        draft.text = body.into();
        draft.room_mentions = room_mentions;
        draft.error.clear();
        self.queue_draft(&device, room, root, draft);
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
            (draft.text, draft.room_mentions) = draft.history.take().unwrap().original;
        } else {
            draft
                .history
                .get_or_insert_with(|| HistoryPosition {
                    offset,
                    original: (draft.text.clone(), draft.room_mentions.clone()),
                })
                .offset = offset;
            (draft.text, draft.room_mentions) = entries[entries.len() - offset].clone();
        }
        draft.error.clear();
        self.queue_draft(device, &target.room, target.thread, draft);
        Ok(Some(draft.text.clone()))
    }

    fn queue_draft(&self, device: &str, room: &str, thread: Option<OwnedEventId>, draft: &TextDraft) {
        self.dispatch(Command::SaveDraft {
            device: device.into(),
            room: room.into(),
            thread,
            body: draft.text.clone(),
            room_mentions: draft.room_mentions.clone(),
        });
        let _ = self.wake.try_send(());
    }
}

impl Actor {
    pub(super) async fn recover_first_message(&self, target: AttachmentTarget, text: String) -> Result<()> {
        let device = self.handle.state.read().unwrap().device.clone();
        let (device, target, body, positions) = self.handle.restore_submission(Submission { device, target, text, room_mentions:vec![] });
        if let Err(error) = self.save_draft(&device, &target.room, None, body.clone(), positions).await {
            // Opening the timeline can fail before there's an editor. Keep
            // the text across room switches until the next successful save.
            self.handle.edit(|s| { s.unsaved_first_messages.insert(target.room, body); });
            return Err(error);
        }
        Ok(())
    }

    pub(super) async fn store_message_edit(&self, device: &str, room: &str, root: Option<&EventId>, edit: Option<EditDraft>) -> Result<()> {
        if !self.matches(device) {
            return Ok(());
        }
        if self.handle.state.write().unwrap().open_draft(room, root).is_some_and(|d| d.edit != edit) {
            return Ok(());
        }
        let store = self.account.as_ref().context("sign in first")?.client.state_store();
        let key = edit_key(room, root);
        match edit {
            Some(edit) => store.set_custom_value_no_read(&key, serde_json::to_vec(&edit)?).await?,
            None => { store.remove_custom_value(&key).await?; }
        }
        Ok(())
    }

    pub(super) async fn finish_message_edit(&self, room: &str, thread_row: bool, event: &EventId, sent: &str) -> Result<()> {
        let (device, root) = {
            let mut state = self.handle.state.write().unwrap();
            let root = if thread_row {
                let Some(conversation) = &state.conversation else { return Ok(()) };
                Some(EventId::parse(&conversation.root)?)
            } else { None };
            let Some(draft) = state.open_draft(room, root.as_deref()) else { return Ok(()) };
            if !draft.edit.as_ref().is_some_and(|d| d.event == event && d.text == sent) {
                return Ok(());
            }
            draft.edit = None;
            (state.device.clone(), root)
        };
        let _ = self.handle.wake.try_send(());
        self.store_message_edit(&device, room, root.as_deref(), None).await
    }

    pub(super) async fn save_draft(
        &self,
        device: &str,
        room: &str,
        thread: Option<OwnedEventId>,
        body: String,
        room_mentions: Vec<usize>,
    ) -> Result<()> {
        let thread = thread.as_deref();
        if !self.matches(device)
            || self
                .handle
                .state
                .write()
                .unwrap()
                .open_draft(room, thread)
                .is_some_and(|d| d.text != body || d.room_mentions != room_mentions)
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
                        html_text: draft_html(&body, &room_mentions),
                        draft_type: ComposerDraftType::NewMessage,
                        attachments: Vec::new(),
                    },
                    thread,
                )
                .await
        };
        if thread.is_none() {
            let mut s = self.handle.state.write().unwrap();
            if result.is_ok() || body.is_empty() {
                s.unsaved_first_messages.remove(room);
            } else if let Some(text) = s.unsaved_first_messages.get_mut(room) {
                text.clone_from(&body);
            }
        }
        if let Err(e) = &result {
            self.handle.edit(|s| {
                if let Some(draft) = s.open_draft(room, thread).filter(|d| d.text == body) {
                    draft.error = format!("Draft was not saved: {e}");
                }
            });
        }
        Ok(result?)
    }

    pub(super) fn record_sent_text(&self, room: &str, body: String, thread: Option<OwnedEventId>, positions: Vec<usize>) {
        self.handle.edit(|s| {
            let target = crate::media::AttachmentTarget { room: room.to_owned(), thread };
            let entries = s.send_history.entry(target).or_default();
            if entries.len() == 100 {
                entries.pop_front();
            }
            entries.push_back((body, positions));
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
            *draft = TextDraft { edit: draft.edit.take(), ..TextDraft::default() };
            if thread.is_none() {
                s.unsaved_first_messages.remove(room);
            }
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

use anyhow::{Context, Result};
use matrix_sdk::{
    ComposerDraft, ComposerDraftType, Room,
    ruma::{EventId, OwnedEventId, RoomId, TransactionId},
};
use matrix_sdk_ui::timeline::TimelineEventItemId;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

use super::{Actor, Backend, Command, MessageAction, State};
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

#[derive(Clone)]
pub(crate) struct Submission {
    pub device: String,
    target: AttachmentTarget,
    kind: Submitted,
}

#[derive(Clone)]
enum Submitted {
    Taken(usize),
    Command(u64, std::sync::Arc<str>),
    Edit(Option<u64>, TimelineEventItemId),
}

impl Submission {
    pub(super) fn is_command(&self) -> bool {
        matches!(self.kind, Submitted::Command(..))
    }

    pub(super) fn matches_edit(&self, id: &TimelineEventItemId, transaction: Option<&TransactionId>) -> bool {
        let Submitted::Edit(_, expected) = &self.kind else { return false };
        // The SDK switches identifiers as soon as the server acknowledges
        // a local echo, but keeps its transaction until sync.
        expected == id || matches!(expected, TimelineEventItemId::TransactionId(tx) if Some(tx.as_ref()) == transaction)
    }
}

// Native editors install one token per position in document order. Personal
// mods may supply the same selection in a different order or with duplicates.
fn same_selection(saved: &[usize], submitted: &[usize]) -> bool {
    if saved == submitted { return true; }
    if saved.is_empty() || submitted.is_empty() { return false; }
    let unique = |positions: &[usize]| positions.iter().copied().collect::<std::collections::BTreeSet<_>>();
    unique(saved) == unique(submitted)
}

// Navigation can already be ahead of a save in the actor queue. Keep the
// latest write available when reopening a room or thread before that save.
#[derive(Default)]
pub(super) struct PendingDrafts {
    composers: HashMap<AttachmentTarget, PendingComposer>,
    // After restart a retry uses the ordinary room composer. Even a failed
    // clear must shadow the SDK copy, which now contains sent text.
    unsaved_rooms: HashMap<String, UnsavedRoom>,
    notice: Option<(String, String)>,
    edits: HashMap<AttachmentTarget, Option<EditDraft>>,
    commands: Submissions,
    replacements: Submissions,
}

struct UnsavedRoom {
    text: String,
    offsets: Vec<usize>,
}

// Navigation can reload the same draft. Only a write to this editor
// invalidates cleanup, even if the user later retypes the exact text.
#[derive(Default)]
struct Submissions {
    next: u64,
    active: HashMap<AttachmentTarget, u64>,
}

impl Submissions {
    fn capture(&mut self, target: &AttachmentTarget) -> u64 {
        *self.active.entry(target.clone()).or_insert_with(|| {
            self.next += 1;
            self.next
        })
    }
}

#[derive(Default)]
struct PendingComposer {
    text: String,
    offsets: Vec<usize>,
    sending: usize,
    // Keep indices stable until all overlapping sends have completed.
    recovery: Vec<Option<(String, Vec<usize>)>>,
}

impl PendingComposer {
    fn submit(&mut self, text: String, offsets: Vec<usize>) -> usize {
        let slot = self.recovery.len();
        self.recovery.push(Some((text, offsets)));
        self.sending += 1;
        slot
    }

    fn apply(&self, draft: &mut TextDraft) {
        draft.text.clone_from(&self.text);
        draft.room_mentions.clone_from(&self.offsets);
    }

    fn supersede(&mut self) {
        // A mod put the same body back with a different selection. Retire
        // the older copy now, before further typing can hide that change.
        for copy in &mut self.recovery {
            if copy.as_ref().is_some_and(|(body, offsets)| {
                *body == self.text && !same_selection(offsets, &self.offsets)
            }) {
                *copy = None;
            }
        }
    }

    fn recover(&mut self, state: &mut State, target: &AttachmentTarget) {
        if self.recovery.iter().all(Option::is_none) { return; }
        // Recovery only prepends text. A command already submitted from
        // the unchanged suffix still owns that suffix until the next write.
        let next = (std::mem::take(&mut self.text), std::mem::take(&mut self.offsets));
        if !next.0.is_empty() { self.recovery.push(Some(next)); }
        let mut shift = 0;
        for (body, offsets) in self.recovery.drain(..).flatten() {
            if !self.text.is_empty() {
                self.text.push('\n');
                shift += 1;
            }
            self.offsets.extend(offsets.into_iter().map(|pos| pos + shift));
            self.text.push_str(&body);
            shift += body.encode_utf16().count();
        }
        if let Some(draft) = state.open_draft(&target.room, target.thread.as_deref())
            && (draft.text != self.text || draft.room_mentions != self.offsets)
        {
            draft.reset_composer();
            self.apply(draft);
        }
    }
}

impl PendingDrafts {
    pub(super) fn apply(&self, target: &AttachmentTarget, draft: &mut TextDraft) {
        if let Some(pending) = self.composers.get(target) {
            pending.apply(draft);
        } else if target.thread.is_none()
            && let Some(copy) = self.unsaved_rooms.get(&target.room)
        {
            draft.text.clone_from(&copy.text);
            draft.room_mentions.clone_from(&copy.offsets);
            draft.error = if copy.text.is_empty() {
                "Could not clear the stored draft. It may return after restart."
            } else {
                "Draft is only in memory."
            }.into();
        }
        if let Some(edit) = self.edits.get(target) {
            draft.edit.clone_from(edit);
        }
    }
}

#[cfg(test)]
#[tokio::test]
async fn delayed_cleanup_is_bound_to_the_submitted_editor_and_revision() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let event = EventId::parse("$message:test")?;
    let root = "$thread:test";
    let body = "/plain @room @room";
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
        let mut thread = super::threads::Conversation::default();
        thread.root = root.into();
        thread.rows.push_back(super::Row {
            id: "thread-row".into(), event_id: Some(event.to_string()), editable: true, own: true,
            ..Default::default()
        }.into());
        state.conversation = Some(thread);
    });
    let send = Command::Send {
        room: room.into(), root: Some(root.into()), body: body.into(), markdown: false,
        commands: true, mentions: Some(vec![7]), confirmed_invite: None,
    };
    let confirm = Command::Message {
        room: room.into(), row: "thread-row".into(),
        action: MessageAction::Edit(body.into(), false, Some(vec![7]), Some(event.to_string())),
    };
    let stale = Command::Message {
        room: room.into(), row: "thread-row".into(),
        action: MessageAction::Edit(body.into(), false, Some(vec![7]), Some("$previous:test".into())),
    };
    assert!(backend.take_submission(&stale).is_none());
    let edit = |text, offsets| backend.set_message_edit(room, Some(root), event.as_str(), Some(text), offsets);
    backend.set_draft(room, body, None, vec![7])?;
    backend.set_draft(room, body, Some(root), vec![7])?;
    edit(body, vec![7])?;
    let old_send = backend.take_submission(&send).unwrap();
    let old_edit = backend.take_submission(&confirm).unwrap();
    backend.set_draft(room, body, Some(root), vec![])?;
    edit(body, vec![13])?;
    assert!(backend.take_submission(&send).is_none());
    let unmatched = backend.take_submission(&confirm).unwrap();
    assert!(unmatched.matches_edit(&TimelineEventItemId::EventId(event.clone()), None));
    assert!(!backend.state.write().unwrap().clear_submitted(&unmatched, Some(&event)));
    // Both navigation requests can be queued before the two draft writes.
    // The SDK snapshot still contains the original selections on return.
    let mut reopened = TextDraft { text: body.into(), room_mentions: vec![7], ..Default::default() };
    backend.state.read().unwrap().pending_drafts.apply(&old_send.target, &mut reopened);
    assert!(reopened.room_mentions.is_empty());
    assert_eq!(reopened.edit.unwrap().room_mentions, [13]);
    let clear = |submission: &Submission, id: Option<&EventId>| backend.state.write().unwrap().clear_submitted(submission, id);
    assert!(!clear(&old_send, None));
    assert!(!clear(&old_edit, Some(&event)));
    edit("new typing", vec![])?;
    backend.set_draft(room, body, Some(root), vec![7])?;
    edit(body, vec![7])?;
    assert!(!clear(&old_send, None));
    assert!(!clear(&old_edit, Some(&event)));
    let current = backend.take_submission(&confirm).unwrap();
    backend.edit(|s| s.conversation.as_mut().unwrap().root = "$another:test".into());
    assert!(!clear(&current, Some(&event)));
    backend.edit(|s| s.conversation.as_mut().unwrap().root = root.into());
    let other = EventId::parse("$other:test")?;
    assert!(!current.matches_edit(&TimelineEventItemId::EventId(other.clone()), None));
    assert!(current.matches_edit(&TimelineEventItemId::EventId(event.clone()), None));
    assert!(!clear(&current, Some(&other)));
    let active = backend.take_submission(&send).unwrap();
    backend.edit(|state| {
        let mut reloaded = TextDraft::default();
        state.pending_drafts.apply(&active.target, &mut reloaded);
        state.conversation.as_mut().unwrap().draft = reloaded;
    });
    assert!(clear(&active, None));
    assert!(clear(&current, Some(&event)));
    let state = backend.state.read().unwrap();
    assert_eq!(state.draft.as_ref().unwrap().text, body);
    assert_eq!(state.draft_room_mentions(None), [7]);
    let thread = &state.conversation.as_ref().unwrap().draft;
    assert!(thread.text.is_empty() && thread.edit.is_none());
    Ok(())
}

#[cfg(test)]
#[test]
fn matching_an_acknowledged_local_edit_requires_the_original_transaction() {
    let tx = TransactionId::new();
    let submission = Submission {
        device: "device".into(),
        target: AttachmentTarget::room("!a:test".into()),
        kind: Submitted::Edit(None, TimelineEventItemId::TransactionId(tx.clone())),
    };
    let id = TimelineEventItemId::EventId(EventId::parse("$sent:test").unwrap());
    assert!(submission.matches_edit(&id, Some(&tx)));
    assert!(!submission.matches_edit(&id, Some(&TransactionId::new())));
    assert!(!submission.matches_edit(&id, None));
}

#[cfg(test)]
#[tokio::test]
async fn invitation_confirmation_cannot_consume_a_retyped_command() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let body = "/invite @bob:test";
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
    });
    backend.set_draft(room, body, None, vec![])?;
    let (_, original) = backend.start_send(Command::Send {
        room: room.into(), body: body.into(), root: None, markdown: false,
        commands: true, mentions: None, confirmed_invite: None,
    });
    backend.set_draft(room, "", None, vec![])?;
    backend.set_draft(room, body, None, vec![])?;
    let mut state = backend.state.write().unwrap();
    assert!(!state.clear_submitted(&original.unwrap(), None));
    assert_eq!(state.draft.as_ref().unwrap().text, body);
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn caption_and_plain_send_cannot_take_or_restore_an_old_selection() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
    });
    for command in [
        Command::SendAttachment {
            target: AttachmentTarget::room(room.into()), draft: "file".into(),
            caption: "@room".into(), mentions: Some(vec![0]),
        },
        Command::Send {
            room: room.into(), body: "@room".into(), root: None, markdown: false,
            commands: true, mentions: Some(vec![0]), confirmed_invite: None,
        },
    ] {
        backend.set_draft(room, "@room", None, vec![])?;
        assert!(backend.take_submission(&command).is_none());
        backend.set_draft(room, "@room", None, vec![0])?;
        let request = backend.start_request(command);
        assert!(backend.state.read().unwrap().draft.as_ref().unwrap().text.is_empty());
        backend.set_draft(room, "@room", None, vec![])?;
        assert!(request.await.is_err());
        let state = backend.state.read().unwrap();
        assert_eq!(state.draft.as_ref().unwrap().text, "@room");
        assert!(state.draft_room_mentions(None).is_empty());
    }
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn picker_recovery_precedes_later_submissions_and_typing() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let target = AttachmentTarget::room(room.into());
    for (first_failed, next_failed) in [(true, true), (true, false), (false, true), (false, false)] {
        let first = backend.begin_first_message(&target, "Fern".into());
        backend.edit(|state| {
            state.selection.room = room.into();
            state.draft = Some(TextDraft::default());
        });
        let body = "🍃 @room @room";
        backend.set_draft(room, body, None, vec![9])?;
        let later = backend.take_submission(&Command::Send {
            room: room.into(), body: body.into(), root: None, markdown: false,
            commands: true, mentions: Some(vec![9]), confirmed_invite: None,
        }).unwrap();
        backend.set_draft(room, "New @room", None, vec![4])?;
        assert!(backend.finish_taken_draft(first, first_failed).is_none());
        let (_, _, text, offsets) = backend.finish_taken_draft(later, next_failed).unwrap();
        let (expected, positions) = match (first_failed, next_failed) {
            (true, true) => ("Fern\n🍃 @room @room\nNew @room", vec![14, 24]),
            (true, false) => ("Fern\nNew @room", vec![9]),
            (false, true) => ("🍃 @room @room\nNew @room", vec![9, 19]),
            (false, false) => ("New @room", vec![4]),
        };
        assert_eq!(text, expected);
        assert_eq!(offsets, positions);
        let state = backend.state.read().unwrap();
        assert_eq!(state.draft.as_ref().unwrap().text, expected);
        assert_eq!(state.draft_room_mentions(None), positions);
    }
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn picker_storage_failure_keeps_the_latest_unsaved_draft_in_its_room() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let target = AttachmentTarget::room(room.into());
    let first = backend.begin_first_message(&target, "Fern".into());
    // Opening the timeline failed before the composer became available.
    let (_, _, text, offsets) = backend.finish_taken_draft(first, true).unwrap();
    let failure = Err(anyhow::anyhow!("disk full"));
    backend.edit(|state| {
        state.draft_save_result(room, None, text, offsets, &failure);
        state.draft_notice(room, "Chat created. Could not save the unsent draft.".into());
        let mut reopened = TextDraft::default();
        state.pending_drafts.apply(&target, &mut reopened);
        assert_eq!(reopened.text, "Fern");
        assert!(reopened.error.contains("only in memory"));
        state.draft_save_result(room, None, reopened.text.clone(), vec![], &Ok(()));
        assert!(state.notice.is_empty());
        state.selection.room = room.into();
        state.draft = Some(reopened);
    });
    let body = "Fern\n🍃 @room @room";
    backend.set_draft(room, body, None, vec![14])?;
    let later = backend.take_submission(&Command::Send {
        room: room.into(), body: body.into(), root: None, markdown: false,
        commands: true, mentions: Some(vec![14]), confirmed_invite: None,
    }).unwrap();
    backend.set_draft(room, "New @room", None, vec![4])?;
    let (_, _, text, offsets) = backend.finish_taken_draft(later, true).unwrap();
    let mut state = backend.state.write().unwrap();
    state.draft_save_result(room, None, text, offsets, &failure);
    assert!(state.draft.as_ref().unwrap().error.contains("disk full"));
    let mut reopened = TextDraft { text: "old @room".into(), room_mentions: vec![4], ..Default::default() };
    state.pending_drafts.apply(&target, &mut reopened);
    assert_eq!(reopened.text, format!("{body}\nNew @room"));
    assert_eq!(reopened.room_mentions, [14, 24]);
    state.draft_save_result(room, None, reopened.text, reopened.room_mentions, &Ok(()));
    assert!(state.pending_drafts.unsaved_rooms.is_empty());
    assert!(state.draft.as_ref().unwrap().error.is_empty());
    state.draft_save_result(room, None, "A".into(), vec![], &failure);
    state.draft_save_result("!b:test", None, "B".into(), vec![], &failure);
    state.draft_save_result(room, None, "A".into(), vec![], &Ok(()));
    assert_eq!(state.notice, "disk full");
    state.draft_save_result("!b:test", None, "B".into(), vec![], &Ok(()));
    assert!(state.notice.is_empty());
    // Retry after a successful save, then fail to persist the new typing
    // or the clear. Neither may bring back the sent text on navigation.
    for (body, positions) in [("New @room", vec![4]), ("", vec![])] {
        state.draft_save_result(room, None, body.into(), positions.clone(), &failure);
        let mut stale = TextDraft { text: "sent @room".into(), room_mentions: vec![5], ..Default::default() };
        state.pending_drafts.apply(&target, &mut stale);
        assert_eq!(stale.text, body);
        assert_eq!(stale.room_mentions, positions);
        assert!(!stale.error.is_empty());
        state.draft_save_result(room, None, body.into(), positions, &Ok(()));
        assert!(state.pending_drafts.unsaved_rooms.is_empty());
        assert!(state.notice.is_empty());
    }
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn picker_fallback_follows_selection_changes_and_command_cleanup() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let target = AttachmentTarget::room(room.into());
    let failure = Err(anyhow::anyhow!("disk full"));
    let first = backend.begin_first_message(&target, "Fern @room".into());
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
    });
    backend.set_draft(room, "Fern @room", None, vec![5])?;
    let (_, _, text, offsets) = backend.finish_taken_draft(first, true).unwrap();
    assert_eq!(text, "Fern @room");
    backend.edit(|state| {
        state.draft_save_result(room, None, text, offsets, &failure);
        let mut reopened = TextDraft::default();
        state.pending_drafts.apply(&target, &mut reopened);
        assert_eq!(reopened.room_mentions, [5]);
    });
    let send = |body: &str, offsets| backend.take_submission(&Command::Send {
        room: room.into(), body: body.into(), root: None, markdown: false,
        commands: true, mentions: Some(offsets), confirmed_invite: None,
    }).unwrap();
    backend.edit(|state| {
        state.draft_save_result(room, None, "Fern @room".into(), vec![5], &Ok(()));
        state.draft_notice(room, "First message not sent. Draft saved".into());
    });
    let retry = send("Fern @room", vec![5]);
    backend.set_draft(room, "Next", None, vec![])?;
    let follow_up = send("Next", vec![]);
    assert!(backend.finish_taken_draft(retry, false).is_none());
    assert!(backend.state.read().unwrap().notice.is_empty());
    let (_, _, text, offsets) = backend.finish_taken_draft(follow_up, true).unwrap();
    backend.edit(|state| {
        assert!(state.notice.is_empty());
        state.draft_save_result(room, None, text, offsets, &failure);
        let mut reopened = TextDraft::default();
        state.pending_drafts.apply(&target, &mut reopened);
        assert_eq!(reopened.text, "Next");
        assert_eq!(reopened.error, "Draft is only in memory.");
        assert!(!state.notice.contains("first message"));
    });
    let next = send("Next", vec![]);
    backend.set_draft(room, "/plain follow-up", None, vec![])?;
    let command = send("/plain follow-up", vec![]);
    let (_, _, text, offsets) = backend.finish_taken_draft(next, true).unwrap();
    let mut state = backend.state.write().unwrap();
    state.draft_save_result(room, None, text, offsets, &failure);
    assert!(state.clear_submitted(&command, None));
    state.draft_save_result(room, None, "Next".into(), vec![], &Ok(()));
    let draft = state.draft.as_ref().unwrap();
    assert_eq!(draft.text, "Next");
    assert!(draft.error.is_empty() && state.pending_drafts.unsaved_rooms.is_empty());
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn overlapping_rejections_cannot_restore_an_earlier_room_alert() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
    });
    let send = |offsets: Vec<usize>| {
        backend.set_draft(room, "Lime @room", None, offsets.clone()).unwrap();
        backend.take_submission(&Command::Send {
            room: room.into(), body: "Lime @room".into(), root: None, markdown: false,
            commands: true, mentions: Some(offsets), confirmed_invite: None,
        }).unwrap()
    };
    for accepted in [false, true] {
        let earlier = send(vec![5]);
        let later = send(vec![]);
        assert!(backend.finish_taken_draft(earlier, true).is_none());
        backend.set_draft(room, "🍃 @room", None, vec![3])?;
        let (_, _, text, positions) = backend.finish_taken_draft(later, !accepted).unwrap();
        if accepted {
            assert_eq!(text, "🍃 @room");
            assert_eq!(positions, [3]);
        } else {
            assert_eq!(text, "Lime @room\n🍃 @room");
            assert_eq!(positions, [14]);
        }
    }
    let earlier = send(vec![5]);
    backend.set_draft(room, "Pear", None, vec![])?;
    let pear = backend.take_submission(&Command::Send {
        room: room.into(), body: "Pear".into(), root: None, markdown: false,
        commands: true, mentions: None, confirmed_invite: None,
    }).unwrap();
    backend.set_draft(room, "Lime @room", None, vec![])?;
    assert!(backend.finish_taken_draft(earlier, true).is_none());
    backend.set_draft(room, "Lime @room please", None, vec![])?;
    let (_, _, text, positions) = backend.finish_taken_draft(pear, true).unwrap();
    assert_eq!(text, "Pear\nLime @room please");
    assert!(positions.is_empty());
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn rejection_keeps_a_newer_command_eligible_for_cleanup() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let body = "/plain @room @room";
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(TextDraft::default());
    });
    let send = |commands, offsets| Command::Send {
        room: room.into(), body: body.into(), root: None, markdown: false,
        commands, mentions: Some(offsets), confirmed_invite: None,
    };
    backend.set_draft(room, body, None, vec![13, 7, 7])?;
    let literal = backend.take_submission(&send(false, vec![7, 13])).unwrap();
    backend.set_draft(room, body, None, vec![])?;
    let command = backend.take_submission(&send(true, vec![])).unwrap();
    let (_, _, restored, offsets) = backend.finish_taken_draft(literal, true).unwrap();
    assert_eq!(restored, body);
    assert!(offsets.is_empty());
    assert!(backend.state.write().unwrap().clear_submitted(&command, None));

    backend.set_draft(room, "🍃 Pear @room", None, vec![8])?;
    let pear = backend.take_submission(&Command::Send {
        room: room.into(), body: "🍃 Pear @room".into(), root: None, markdown: false,
        commands: true, mentions: Some(vec![8]), confirmed_invite: None,
    }).unwrap();
    backend.set_draft(room, body, None, vec![7])?;
    let command = backend.take_submission(&send(true, vec![7])).unwrap();
    let (_, _, restored, offsets) = backend.finish_taken_draft(pear, true).unwrap();
    assert_eq!(restored, format!("🍃 Pear @room\n{body}"));
    assert_eq!(offsets, [8, 21]);
    let end = restored.encode_utf16().count();
    backend.remember_composer_selection(room, &restored, end, end);
    assert!(backend.state.write().unwrap().clear_submitted(&command, None));
    backend.insert_composer_text(room, "!")?;
    let state = backend.state.read().unwrap();
    assert_eq!(state.draft.as_ref().unwrap().text, "🍃 Pear @room!");
    assert_eq!(state.draft_room_mentions(None), [8]);
    Ok(())
}

#[cfg(test)]
#[tokio::test]
async fn navigation_before_dispatch_keeps_taken_drafts_out_of_storage_until_completion() -> Result<()> {
    let data = tempfile::tempdir()?;
    let (backend, _) = Backend::start(data.path().into(), Default::default(), &tokio::runtime::Handle::current());
    backend.flush().await;
    let room = "!a:test";
    let target = AttachmentTarget::room(room.into());
    let stored = || TextDraft { text: "Lime @room".into(), room_mentions: vec![5], ..Default::default() };
    backend.edit(|state| {
        state.selection.room = room.into();
        state.draft = Some(stored());
    });
    let send = Command::Send {
        room: room.into(), body: "Lime @room".into(), root: None, markdown: false,
        commands: true, mentions: Some(vec![5]), confirmed_invite: None,
    };
    let taken = backend.take_submission(&send).unwrap();
    backend.edit(|state| {
        let mut reopened = stored();
        state.pending_drafts.apply(&target, &mut reopened);
        assert!(reopened.text.is_empty() && reopened.room_mentions.is_empty());
        state.draft = Some(reopened);
    });
    let (_, _, text, offsets) = backend.finish_taken_draft(taken, false).unwrap();
    assert!(text.is_empty() && offsets.is_empty());

    backend.set_draft(room, "Lime @room", None, vec![5])?;
    let caption = backend.take_submission(&Command::SendAttachment {
        target: target.clone(), draft: "file".into(), caption: "Lime @room".into(), mentions: Some(vec![5]),
    }).unwrap();
    backend.set_draft(room, "🍃 @room", None, vec![3])?;
    backend.edit(|state| {
        state.selection.room = "!b:test".into();
        state.draft = Some(TextDraft::default());
    });
    let (_, saved, text, offsets) = backend.finish_taken_draft(caption, true).unwrap();
    assert!(saved == target);
    assert_eq!(text, "Lime @room\n🍃 @room");
    assert_eq!(offsets, [5, 14]);
    let state = backend.state.read().unwrap();
    assert!(state.draft.as_ref().unwrap().text.is_empty());
    assert!(state.pending_drafts.composers.is_empty());
    Ok(())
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
    assert!(state.pending_drafts.composers.is_empty());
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
    fn reset_composer(&mut self) {
        *self = Self {
            edit: self.edit.take(),
            focus_edit: self.focus_edit.take(),
            ..Self::default()
        };
    }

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
    pub(super) fn draft_notice(&mut self, room: &str, notice: String) {
        self.pending_drafts.notice = Some((room.into(), notice.clone()));
        self.notice = notice;
    }

    fn clear_draft_notice(&mut self, room: &str) {
        if let Some((_, notice)) = self.pending_drafts.notice.take_if(|(owner, _)| owner == room)
            && self.notice == notice
        {
            self.notice.clear();
        }
    }

    fn draft_save_result(
        &mut self, room: &str, thread: Option<&EventId>, body: String, offsets: Vec<usize>, result: &Result<()>,
    ) {
        if let Err(error) = result
            && let Some(draft) = self.open_draft(room, thread)
                .filter(|d| d.text == body && d.room_mentions == offsets)
        {
            draft.error = if thread.is_some() {
                format!("Draft was not saved: {error}")
            } else {
                format!("{error:#}")
            };
        }
        if thread.is_some() { return; }
        if let Err(error) = result {
            // Dispatched saves also report this error through the actor.
            self.draft_notice(room, format!("{error:#}"));
            self.pending_drafts.unsaved_rooms.insert(room.into(), UnsavedRoom { text: body, offsets });
        } else if self.pending_drafts.unsaved_rooms.remove(room).is_some() || body.is_empty() {
            self.clear_draft_notice(room);
            // An edit and Undo during the failed write can leave a second
            // save of the same draft queued before the error was visible.
            if let Some(draft) = self.open_draft(room, None)
                .filter(|d| d.text == body && d.room_mentions == offsets)
            {
                draft.error.clear();
            }
        }
    }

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

    fn clear_submitted(&mut self, submission: &Submission, event: Option<&EventId>) -> bool {
        let target = &submission.target;
        if self.device != submission.device { return false; }
        match (&submission.kind, event) {
            (Submitted::Edit(Some(revision), TimelineEventItemId::EventId(expected)), Some(id))
                if expected == id && self.pending_drafts.replacements.active.get(target) == Some(revision) => {
                    let Some(draft) = self.open_draft(&target.room, target.thread.as_deref()) else { return false };
                    if draft.edit.as_ref().is_none_or(|edit| edit.event != id) { return false; }
                    draft.edit = None;
                    draft.focus_edit = None;
                    self.pending_drafts.replacements.active.remove(target);
                    self.pending_drafts.edits.remove(target);
                }
            (Submitted::Command(revision, body), None) if self.pending_drafts.commands.active.get(target) == Some(revision) => {
                let Some(draft) = self.open_draft(&target.room, target.thread.as_deref()) else { return false };
                if draft.text == body.as_ref() {
                    draft.reset_composer();
                } else {
                    // A previous send failed while this command was queued.
                    // Keep the recovered prefix and its UTF-16 selections.
                    let Some(prefix) = draft.text.strip_suffix(body.as_ref()).and_then(|s| s.strip_suffix('\n')) else {
                        return false;
                    };
                    let end = prefix.encode_utf16().count();
                    draft.text.truncate(prefix.len());
                    draft.room_mentions.retain(|offset| *offset < end);
                    draft.selection = None;
                    draft.insertion_caret = None;
                    draft.error.clear();
                }
                self.pending_drafts.commands.active.remove(target);
                self.pending_drafts.composers.remove(target);
                if target.thread.is_none() && let Some(sender) = &self.typing_sender {
                    sender.send_replace(None);
                }
            }
            _ => return false,
        }
        true
    }
}

impl Backend {
    // Reserve the first slot before selecting the room exposes its composer.
    pub(super) fn begin_first_message(&self, target: &AttachmentTarget, text: String) -> Submission {
        let mut state = self.state.write().unwrap();
        let pending = state.pending_drafts.composers.entry(target.clone()).or_default();
        let slot = pending.submit(text, vec![]);
        Submission { device: state.device.clone(), target: target.clone(), kind: Submitted::Taken(slot) }
    }

    pub(super) fn take_submission(&self, command: &Command) -> Option<Submission> {
        let (target, body, mentions, deferred) = match command {
            Command::Message { room, row, action: MessageAction::Edit(body, _, mentions, expected) } => {
                let mut state = self.state.write().unwrap();
                if state.selection.room != *room { return None; }
                let root = if row.starts_with("thread-") {
                    Some(state.conversation.as_ref()?.root.as_str())
                } else { None };
                let (draft, rows) = state.edit_context(root)?;
                // Personal mods can edit without saving a draft. Still bind
                // the action to the original event if the timeline is rebuilt.
                let message = rows.iter().find(|r| r.id == *row)?;
                if expected.is_some() && message.event_id != *expected { return None; }
                let id = match &message.event_id {
                    Some(id) => TimelineEventItemId::EventId(EventId::parse(id).ok()?),
                    None => TimelineEventItemId::TransactionId(message.local_transaction.clone()?),
                };
                let matches = draft.edit.as_ref().is_some_and(|edit| {
                    message.event_id.as_deref() == Some(edit.event.as_str())
                        && edit.text == *body && same_selection(&edit.room_mentions, mentions.as_deref().unwrap_or_default())
                });
                let thread = root.map(EventId::parse).transpose().ok()?;
                let target = AttachmentTarget { room: room.clone(), thread };
                let revision = matches.then(|| state.pending_drafts.replacements.capture(&target));
                return Some(Submission {
                    device: state.device.clone(),
                    target,
                    kind: Submitted::Edit(revision, id),
                });
            }
            Command::Send { room, root, body, commands, mentions, .. } => {
                let thread = root.as_ref().map(EventId::parse).transpose().ok()?;
                (AttachmentTarget { room: room.clone(), thread }, body, mentions.as_deref(), *commands && body.trim_start().starts_with('/'))
            }
            Command::SendAttachment { target, caption, mentions, .. } => (target.clone(), caption, mentions.as_deref(), false),
            _ => return None,
        };
        let mut state = self.state.write().unwrap();
        let draft = state.open_draft(&target.room, target.thread.as_deref())
            .filter(|d| !body.is_empty() && d.text == *body && same_selection(&d.room_mentions, mentions.unwrap_or_default()))?;
        // Slash commands may still need confirmation. Leave their draft visible.
        if deferred {
            let kind = Submitted::Command(state.pending_drafts.commands.capture(&target), body.as_str().into());
            return Some(Submission { device: state.device.clone(), target, kind });
        }
        let text = std::mem::take(&mut draft.text);
        let room_mentions = std::mem::take(&mut draft.room_mentions);
        draft.reset_composer();
        state.pending_drafts.commands.active.remove(&target);
        // A navigation command may already be queued. Hide the taken text
        // across a reload and retain later typing even if this room closes.
        let pending = state.pending_drafts.composers.entry(target.clone()).or_default();
        pending.text.clear();
        pending.offsets.clear();
        let slot = pending.submit(text, room_mentions);
        if target.thread.is_none() && let Some(sender) = &state.typing_sender {
            sender.send_replace(None);
        }
        let _ = self.wake.try_send(());
        Some(Submission { device: state.device.clone(), target, kind: Submitted::Taken(slot) })
    }

    pub(super) fn finish_taken_draft(&self, submission: Submission, rejected: bool) -> Option<(String, AttachmentTarget, String, Vec<usize>)> {
        let Submission { device, target, kind } = submission;
        let Submitted::Taken(slot) = kind else { return None };
        let mut state = self.state.write().unwrap();
        if state.device != device { return None; }
        let mut pending = state.pending_drafts.composers.remove(&target)?;
        pending.sending -= 1;
        if !rejected {
            pending.recovery[slot] = None;
            // A retry can finish before the next submission. Conversely,
            // accepting that next submission cannot clear a picker failure.
            if slot == 0 && target.thread.is_none() {
                state.clear_draft_notice(&target.room);
            }
        }
        if pending.sending > 0 {
            state.pending_drafts.composers.insert(target, pending);
            return None;
        }
        pending.recover(&mut state, &target);
        let _ = self.wake.try_send(());
        Some((device, target, pending.text, pending.offsets))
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
        let target = AttachmentTarget { room: room.into(), thread: root };
        state.pending_drafts.replacements.active.remove(&target);
        if state.pending_drafts.edits.insert(target.clone(), edit).is_none() {
            self.dispatch(Command::StoreMessageEdit { device: state.device.clone(), target });
        }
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
        let draft = state
            .open_draft(room, None)
            .context("room draft is not open")?;
        let end = draft.text.len();
        let range = draft.selection.take().unwrap_or(end..end);
        draft.replace(range, text);
        self.queue_draft(&mut state, AttachmentTarget::room(room.into()));
        Ok(())
    }

    pub(super) fn mention_profile(&self, room: &str, user: &matrix_sdk::ruma::UserId) -> Result<()> {
        let mut state = self.state.write().unwrap();
        anyhow::ensure!(state.composer_available() && state.profile.as_ref().is_some_and(|p|
            !p.own && p.person.id == user.as_str()), "choose a profile in a writable room");
        let colon = state.appearance.insert_trailing_colon(&state.preferences, &state.setting_defaults);
        let draft = state.open_draft(room, None).context("room draft is not open")?;
        // Element inserts before the selection, preserving the selected words.
        let at = draft.selection.as_ref().map_or(draft.text.len(), |range| range.start);
        let mut mention = crate::mentions::markup(user);
        mention.push_str(if at == 0 && colon { ": " } else { " " });
        draft.replace(at..at, &mention);
        self.queue_draft(&mut state, AttachmentTarget::room(room.into()));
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
        self.queue_draft(&mut state, AttachmentTarget { room: room.into(), thread: root });
        Ok(())
    }

    pub fn recall_draft(&self, target: AttachmentTarget, older: bool) -> Result<Option<String>> {
        let mut state = self.state.write().unwrap();
        let State {
            send_history,
            selection,
            draft,
            conversation,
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
        let text = draft.text.clone();
        self.queue_draft(&mut state, target);
        Ok(Some(text))
    }

    fn queue_draft(&self, state: &mut State, target: AttachmentTarget) {
        let draft = state.open_draft(&target.room, target.thread.as_deref()).unwrap();
        let text = draft.text.clone();
        let offsets = draft.room_mentions.clone();
        state.pending_drafts.commands.active.remove(&target);
        let pending = state.pending_drafts.composers.entry(target.clone()).or_insert_with(|| {
            self.dispatch(Command::SaveDraft { device: state.device.clone(), target });
            PendingComposer::default()
        });
        pending.text = text;
        pending.offsets = offsets;
        pending.supersede();
        let _ = self.wake.try_send(());
    }
}

impl Actor {
    pub(super) async fn write_composer(&self, device: &str, target: AttachmentTarget) -> Result<()> {
        if !self.matches(device) { return Ok(()); }
        let pending = {
            let mut state = self.handle.state.write().unwrap();
            let composers = &mut state.pending_drafts.composers;
            // The final send will persist the latest draft or its recovery.
            if composers.get(&target).is_some_and(|p| p.sending > 0) { return Ok(()); }
            composers.remove(&target)
        };
        if let Some(pending) = pending {
            let room_draft = target.thread.is_none();
            let saved = self.save_draft(device, &target.room, target.thread, pending.text, pending.offsets).await?;
            // This write came from a later edit, not the recovery itself.
            if room_draft && saved {
                let mut state = self.handle.state.write().unwrap();
                if state.pending_drafts.notice.is_some() {
                    state.clear_draft_notice(&target.room);
                    let _ = self.handle.wake.try_send(());
                }
            }
        }
        Ok(())
    }

    pub(super) async fn write_edit(&self, device: &str, target: AttachmentTarget) -> Result<()> {
        if !self.matches(device) { return Ok(()); }
        let pending = self.handle.state.write().unwrap().pending_drafts.edits.remove(&target);
        if let Some(edit) = pending {
            self.store_message_edit(device, &target.room, target.thread.as_deref(), edit).await?;
        }
        Ok(())
    }

    pub(super) async fn finish_first_message(&self, first: Submission, failed: bool) -> Result<bool> {
        let Some((device, target, body, offsets)) = self.handle.finish_taken_draft(first, failed) else {
            // A later send still owns the final write.
            return Ok(false);
        };
        if body.is_empty() { return Ok(false); }
        self.save_draft(&device, &target.room, None, body, offsets).await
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

    pub(super) async fn finish_message_edit(&self, submission: &Submission, event: &EventId) -> Result<()> {
        if !self.handle.state.write().unwrap().clear_submitted(submission, Some(event)) { return Ok(()); }
        let _ = self.handle.wake.try_send(());
        let target = &submission.target;
        self.store_message_edit(&submission.device, &target.room, target.thread.as_deref(), None).await
    }

    pub(super) async fn save_draft(
        &self,
        device: &str,
        room: &str,
        thread: Option<OwnedEventId>,
        body: String,
        room_mentions: Vec<usize>,
    ) -> Result<bool> {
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
            return Ok(false);
        }
        let result = self.store_draft(room, thread, &body, &room_mentions).await;
        let result = if thread.is_some() { result } else {
            result.context(if body.is_empty() {
                "Could not clear the stored draft. It may return after restart"
            } else {
                "Could not save the draft"
            })
        };
        let mut state = self.handle.state.write().unwrap();
        if result.is_err() || (thread.is_none() && (body.is_empty() || state.pending_drafts.unsaved_rooms.contains_key(room))) {
            state.draft_save_result(room, thread, body, room_mentions, &result);
            let _ = self.handle.wake.try_send(());
        }
        result.map(|()| true)
    }

    async fn store_draft(&self, room: &str, thread: Option<&EventId>, body: &str, room_mentions: &[usize]) -> Result<()> {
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
                        plain_text: body.to_owned(),
                        html_text: draft_html(body, room_mentions),
                        draft_type: ComposerDraftType::NewMessage,
                        attachments: Vec::new(),
                    },
                    thread,
                )
                .await
        };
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

    pub(super) async fn clear_sent_draft(&self, submission: &Submission) {
        let target = &submission.target;
        let (text, offsets) = {
            let mut state = self.handle.state.write().unwrap();
            if !state.clear_submitted(submission, None) { return; }
            let draft = state.open_draft(&target.room, target.thread.as_deref()).unwrap();
            (draft.text.clone(), draft.room_mentions.clone())
        };
        let _ = self.handle.wake.try_send(());
        let _ = self.save_draft(&submission.device, &target.room, target.thread.clone(), text, offsets).await;
    }
}

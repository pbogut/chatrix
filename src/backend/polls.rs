use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::{
    EventId, OwnedEventId, OwnedRoomId, UserId,
    events::poll::{
        start::PollKind,
        unstable_end::OriginalSyncUnstablePollEndEvent,
        unstable_response::UnstablePollResponseEventContent,
        unstable_start::{
            NewUnstablePollStartEventContent, UnstablePollAnswer, UnstablePollStartContentBlock,
            UnstablePollStartEventContent,
        },
    },
    events::{
        AnySyncMessageLikeEvent, AnySyncTimelineEvent, SyncMessageLikeEvent, relation::RelationType,
    },
};
use matrix_sdk_ui::timeline::{PollResult, RoomExt};
use serde::Serialize;
use std::{collections::BTreeSet, sync::Arc};

pub struct History {
    pub(super) room: OwnedRoomId,
    pub(super) rows: super::Rows,
    at_start: bool,
}

impl History {
    pub fn page(
        &self,
        state: &super::State,
        room: &str,
        can_vote: bool,
    ) -> Option<serde_json::Value> {
        (room == self.room.as_str()).then(|| serde_json::json!({
            "atStart": self.at_start,
            "canVote": can_vote,
            "items": self.rows.iter().rev().filter(|r| r.poll.is_some() && r.event_id.is_some()
                && !state.ignored_users.contains(&r.sender)
                && !state.hidden_by_policy(room, &r.sender, r.event_id.as_deref())).collect::<Vec<_>>()
        }))
    }
}

// The UI SDK aggregates ends into the start and exposes only the end time.
// Match that aggregate to an original reference in this room's event cache.
fn poll_end(
    event: AnySyncTimelineEvent,
    start: &EventId,
) -> Option<OriginalSyncUnstablePollEndEvent> {
    let AnySyncTimelineEvent::MessageLike(AnySyncMessageLikeEvent::UnstablePollEnd(
        SyncMessageLikeEvent::Original(end),
    )) = event
    else {
        return None;
    };
    (end.content.relates_to.event_id == start).then_some(end)
}

// SDK 0.20 aggregates references without checking who is allowed to end
// the poll. Only the creator or a moderator may supply a navigation target.
async fn may_end(room: &matrix_sdk::Room, creator: &UserId, sender: &UserId) -> bool {
    sender == creator
        || room
            .power_levels_or_default()
            .await
            .user_can_redact_event_of_other(sender)
}

async fn load_start(
    cache: &matrix_sdk::event_cache::RoomEventCache,
    start: &EventId,
) -> Result<()> {
    // The SDK may have unloaded the older pages after leaving the room.
    // Restore them before the timeline builder snapshots the room.
    if cache
        .rfind_map_event_in_memory_by(|e| (e.event_id() == Some(start)).then_some(()))
        .await?
        .is_some()
    {
        return Ok(());
    }
    let root = cache
        .find_event(start)
        .await?
        .context("poll no longer available")?;
    ensure!(!root.raw().deserialize()?.is_redacted(), "poll removed");
    // Decrypt batches on a fresh worker stack. A network gap must not
    // block Back/Forward indefinitely: fall back to the live room.
    let pagination = cache.pagination();
    let start = start.to_owned();
    let restore = async move {
        loop {
            let page = pagination.run_backwards_once(50).await?;
            if page.events.iter().any(|e| e.event_id() == Some(&start)) {
                return Ok(());
            }
            ensure!(!page.reached_start, "poll no longer available");
        }
    };
    tokio::spawn(tokio::time::timeout(
        std::time::Duration::from_secs(10),
        restore,
    ))
    .await?
    .context("timed out loading the poll")?
}

// Keep the room live. A short /context at either end of a long poll can
// omit the question, later votes or the end. History already loaded them.
pub(super) struct Focus {
    pub(super) start: String,
    end: Option<End>,
}

// Back can clear the highlight without replacing the live SDK timeline.
// Keep watching its aggregate until that room is closed.
pub(super) struct Watch {
    start: OwnedEventId,
    relations: BTreeSet<OwnedEventId>,
}

struct End {
    event: OwnedEventId,
    sender: String,
    timestamp: u64,
    after: OwnedEventId,
}

async fn expose_cached_rows(timeline: &super::Timeline, depth: usize) -> Result<()> {
    let visible = timeline.subscribe().await.0.len();
    let mut remaining = depth.saturating_sub(visible);
    while remaining > 0 {
        let count = u16::try_from(remaining).unwrap_or(u16::MAX);
        timeline.paginate_backwards(count).await?;
        remaining -= usize::from(count);
    }
    Ok(())
}

impl Focus {
    pub(super) fn target(&self) -> &str {
        self.end.as_ref().map_or(&self.start, |e| e.event.as_str())
    }

    pub(super) async fn load(
        room: &matrix_sdk::Room,
        builder: matrix_sdk_ui::timeline::TimelineBuilder,
        start: &str,
        target: &EventId,
    ) -> Result<(super::Timeline, Self, Watch)> {
        let start_id = EventId::parse(start)?;
        let client = room.client();
        let (cache, _handle) = client
            .event_cache()
            .context("poll history unavailable")?
            .room(room.room_id())
            .await?;
        load_start(&cache, &start_id).await?;
        let timeline = tokio::spawn(builder.build()).await??;
        let items = timeline.items().await;
        let (index, question) = items
            .iter()
            .enumerate()
            .filter_map(|(i, item)| Some((i, item.as_event()?)))
            .find(|(_, e)| e.event_id() == Some(&start_id) && e.content().as_poll().is_some())
            .context("poll is no longer available")?;
        expose_cached_rows(&timeline, items.len() - index.saturating_sub(10)).await?;
        let relations = cache
            .find_event_relations(&start_id, Some(vec![RelationType::Reference]))
            .await?
            .iter()
            .filter_map(|e| e.event_id().map(ToOwned::to_owned))
            .collect();
        let watch = Watch {
            start: start_id.clone(),
            relations,
        };
        let mut focus = Self {
            start: start.into(),
            end: None,
        };
        if target == start {
            return Ok((timeline, focus, watch));
        }
        // Anchor to the preceding timeline event in server order. A timestamp
        // alone can't order concurrent messages or distinguish two poll ends.
        let ids: BTreeSet<_> = items
            .iter()
            .filter_map(|item| item.as_event()?.event_id())
            .collect();
        let mut end = None;
        let after = cache
            .rfind_map_event_in_memory_by(|event| {
                let id = event.event_id()?;
                if id == target {
                    end = Some(event.clone());
                } else if end.is_some() && ids.contains(id) {
                    return Some(id.to_owned());
                }
                None
            })
            .await?
            .context("poll end is no longer available")?;
        let end = poll_end(
            end.context("poll end removed")?.raw().deserialize()?,
            &start_id,
        )
        .context("poll end removed")?;
        ensure!(
            may_end(room, question.sender(), &end.sender).await,
            "invalid poll end"
        );
        focus.end = Some(End {
            event: end.event_id,
            sender: end.sender.to_string(),
            timestamp: end.origin_server_ts.0.into(),
            after,
        });
        Ok((timeline, focus, watch))
    }

    // Project the end only in the display list. SDK diffs and message actions
    // still address the original items, including the actual start row.
    pub(super) fn place_end(&self, rows: &mut super::Rows, state: &super::State) {
        let Some(end) = &self.end else { return };
        let Some(start) = rows
            .iter()
            .find(|r| r.event_id.as_deref() == Some(&self.start))
        else {
            return;
        };
        let Some(poll) = start.poll.as_ref().filter(|p| p.ended) else {
            return;
        };
        let Some(index) = rows
            .iter()
            .position(|r| r.event_id.as_deref() == Some(end.after.as_str()))
        else {
            return;
        };
        let member = state
            .members
            .iter()
            .map(|m| &m.person)
            .find(|m| m.id == end.sender);
        let row = super::Row {
            id: format!("poll-end:{}", end.event),
            event_id: Some(end.event.to_string()),
            related_event: Some(self.start.clone()),
            timestamp: Some(end.timestamp),
            own: end.sender == state.user,
            sender: end.sender.clone(),
            name: member.map(|m| m.name.clone()).unwrap_or_default(),
            avatar: member.and_then(|m| m.avatar.clone()),
            body: start.body.clone(),
            poll_end: Some(poll.clone()),
            ..Default::default()
        };
        rows.insert(index + 1, Arc::new(row));
    }
}

impl super::Backend {
    pub(super) fn check_poll_redactions(
        &self,
        device: &str,
        client: &matrix_sdk::Client,
        rooms: &matrix_sdk::sync::RoomUpdates,
    ) {
        use matrix_sdk::serde_helpers::{extract_redaction_target, extract_relation};
        let mut state = self.state.write().unwrap();
        if state.device != device || (state.poll_history.is_none() && state.poll_watch.is_none()) {
            return;
        }
        for (id, update) in &rooms.joined {
            let current = state.selection.room == id.as_str();
            let history = state.poll_history.as_ref().is_some_and(|h| h.room == *id);
            let mut watch = state.poll_watch.as_mut().filter(|_| current);
            if !history && watch.is_none() {
                continue;
            }
            let Some(room) = client.get_room(id) else {
                continue;
            };
            let rules = room.clone_info().room_version_rules_or_default().redaction;
            let mut targets = Vec::new();
            for event in &update.timeline.events {
                if let Some(target) = extract_redaction_target(event.raw(), &rules) {
                    targets.push(target);
                } else if let Some(poll) = watch.as_deref_mut()
                    && let Some((RelationType::Reference, root)) = extract_relation(event.raw())
                    && root == poll.start
                    && let Some(event) = event.event_id()
                {
                    poll.relations.insert(event.to_owned());
                }
            }
            if !targets.is_empty() {
                let _ = self.tx.send(super::Event::PollRedactions(
                    device.into(),
                    id.clone(),
                    targets,
                ));
            }
        }
    }
}

impl super::Actor {
    pub(super) async fn open_poll_history(&mut self, id: String) -> Result<()> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room = client
            .get_room(&matrix_sdk::ruma::RoomId::parse(&id)?)
            .context("room not found")?;
        ensure!(
            !room.is_space() && room.state() == matrix_sdk::RoomState::Joined,
            "not a joined chat room"
        );
        let timeline = tokio::spawn(room.timeline_builder().build()).await??;
        let at_start = timeline.paginate_backwards(40).await?;
        self.poll_history = None;
        self.handle.edit(|s| {
            s.poll_history = Some(History {
                room: room.room_id().to_owned(),
                rows: Default::default(),
                at_start,
            })
        });
        self.poll_history = Some(
            self.subscribe_rows(Arc::new(timeline), super::RowSource::Polls(id))
                .await,
        );
        Ok(())
    }

    // The SDK cannot undo a poll end, and a redacted response can leave
    // its local echo in the tally. Rebuild from the corrected event cache.
    pub(super) async fn refresh_redacted_poll_results(
        &mut self,
        id: &str,
        targets: Vec<OwnedEventId>,
    ) -> Result<()> {
        let mut focused = None;
        let mut refresh_live = false;
        self.handle.edit(|s| {
            let Some(watch) = s.poll_watch.as_ref().filter(|_| s.selection.room == id) else {
                return;
            };
            if targets.contains(&watch.start) {
                // A later Back must not try to reopen the removed question.
                if s.navigation.poll.is_some() {
                    s.navigation.clear_target();
                }
                s.poll_watch = None;
            } else if targets.iter().any(|t| watch.relations.contains(t)) {
                if let Some(poll) = &s.navigation.poll {
                    if targets.iter().any(|t| t == poll.target()) {
                        focused = Some((poll.start.clone(), poll.start.clone()));
                        s.navigation.clear_target();
                    } else {
                        focused = Some((poll.start.clone(), poll.target().to_owned()));
                    }
                } else {
                    refresh_live = true;
                }
            }
        });
        if let Some((start, target)) = focused {
            Box::pin(self.open_poll(id, &start, &EventId::parse(target)?)).await?;
        } else if refresh_live {
            Box::pin(self.open_timeline(id, None)).await?;
        }
        let Ok(current) = self.history_timeline(id) else {
            return Ok(());
        };
        let room = current.room();
        let client = room.client();
        let (cache, _handle) = client
            .event_cache()
            .context("poll history unavailable")?
            .room(room.room_id())
            .await?;
        for target in targets {
            let Some(event) = cache.find_event(&target).await? else {
                continue;
            };
            if !matches!(
                event.raw().get_field::<String>("type")?.as_deref(),
                Some("org.matrix.msc3381.poll.end" | "org.matrix.msc3381.poll.response")
            ) {
                continue;
            }
            let timeline = tokio::spawn(room.timeline_builder().build()).await??;
            // Redacted responses can become rows of their own. Locate the
            // oldest visible event in the rebuilt cache before subscribing.
            let loaded = current.subscribe().await.0;
            let oldest = loaded.iter().find_map(|item| item.as_event()?.event_id());
            let items = timeline.items().await;
            let depth = oldest
                .and_then(|id| {
                    items.iter().rev().position(|item| {
                        item.as_event().and_then(|event| event.event_id()) == Some(id)
                    })
                })
                .map_or(loaded.len().min(items.len()), |index| index + 1);
            expose_cached_rows(&timeline, depth).await?;
            if let Some(mut history) = self.poll_history.take() {
                history.listener.abort();
                let _ = (&mut history.listener).await;
            }
            self.poll_history = Some(
                self.subscribe_rows(Arc::new(timeline), super::RowSource::Polls(id.into()))
                    .await,
            );
            break;
        }
        Ok(())
    }

    fn history_timeline(&self, room: &str) -> Result<&matrix_sdk_ui::Timeline> {
        self.poll_history
            .as_ref()
            .filter(|p| p.timeline.room().room_id().as_str() == room)
            .map(|p| p.timeline.as_ref())
            .context("poll history is closed")
    }

    pub(super) async fn history_target(&self, id: &str, start: &str) -> Result<OwnedEventId> {
        let timeline = self.history_timeline(id)?;
        let room = timeline.room();
        ensure!(
            room.state() == matrix_sdk::RoomState::Joined,
            "join the room first"
        );
        let start = EventId::parse(start)?;
        let item = timeline
            .item_by_event_id(&start)
            .await
            .context("poll no longer available")?;
        let poll = item
            .content()
            .as_poll()
            .context("poll no longer available")?;
        let client = room.client();
        let (cache, _handle) = client
            .event_cache()
            .context("poll history unavailable")?
            .room(room.room_id())
            .await?;
        let (root, relations) = cache
            .find_event_with_relations(&start, None)
            .await?
            .context("poll no longer available")?;
        ensure!(!root.raw().deserialize()?.is_redacted(), "poll removed");
        let end = if let Some(time) = poll.results().end_time {
            Some(
                relations
                    .into_iter()
                    .filter(|e| e.timestamp() == Some(time))
                    .find_map(|e| poll_end(e.raw().deserialize().ok()?, &start))
                    .context("poll end changed, try again")?,
            )
        } else {
            None
        };
        if let Some(end) = &end {
            ensure!(
                may_end(room, item.sender(), &end.sender).await,
                "invalid poll end"
            );
        }
        let state = self.handle.state.read().unwrap();
        let visible = |sender: &UserId, event: &EventId| {
            !state.ignored_users.iter().any(|u| u == sender.as_str())
                && !state.hidden_by_policy(id, sender.as_str(), Some(event.as_str()))
        };
        ensure!(visible(item.sender(), &start), "poll no longer available");
        if let Some(end) = end {
            ensure!(
                visible(&end.sender, &end.event_id),
                "poll end no longer available"
            );
            Ok(end.event_id)
        } else {
            Ok(start)
        }
    }

    pub(super) async fn vote_from_history(
        &self,
        room: &str,
        event: &str,
        answers: Vec<String>,
    ) -> Result<()> {
        ensure!(
            !self.account.as_ref().context("sign in first")?.guest,
            "sign in to vote"
        );
        let timeline = self.history_timeline(room)?;
        let id = matrix_sdk::ruma::EventId::parse(event)?;
        let item = timeline
            .item_by_event_id(&id)
            .await
            .context("poll is no longer in the history")?;
        let results = item.content().as_poll().context("not a poll")?.results();
        vote(timeline.room(), results, id, answers).await
    }

    pub(super) async fn earlier_polls(&self, room: &str) -> Result<()> {
        let at_start = self.history_timeline(room)?.paginate_backwards(40).await?;
        self.handle.edit(|s| {
            if let Some(history) = &mut s.poll_history {
                history.at_start = at_start;
            }
        });
        Ok(())
    }
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Poll {
    pub answers: Vec<Answer>,
    max_selections: u64,
    ended: bool,
    total: Option<usize>,
    vote_count: Option<usize>,
}

#[derive(Clone, Serialize)]
pub struct Answer {
    id: String,
    text: String,
    selected: bool,
    votes: Option<usize>,
}

impl Poll {
    pub(super) fn from_results(results: PollResult, user: &UserId) -> Self {
        let ended = results.end_time.is_some();
        let disclosed = results.kind == PollKind::Disclosed;
        let voters: BTreeSet<_> = results
            .votes
            .values()
            .flatten()
            .map(|u| u.as_ref())
            .collect();
        let show = ended || (disclosed && voters.contains(user));
        let total = (ended || disclosed).then_some(voters.len());
        // Element's result bars and poll history count each selected answer.
        let vote_count = total.map(|_| results.votes.values().map(Vec::len).sum());
        let answers = results
            .answers
            .into_iter()
            .map(|answer| {
                let votes = results
                    .votes
                    .get(&answer.id)
                    .map(Vec::as_slice)
                    .unwrap_or_default();
                Answer {
                    id: answer.id,
                    text: answer.text,
                    selected: votes.iter().any(|id| id == user),
                    votes: show.then_some(votes.len()),
                }
            })
            .collect();
        Self {
            answers,
            ended,
            total,
            vote_count,
            max_selections: results.max_selections,
        }
    }
}

pub(super) fn start(
    question: String,
    options: Vec<String>,
    hidden: bool,
) -> Result<UnstablePollStartEventContent> {
    let question = question.trim();
    ensure!(
        !question.is_empty() && question.encode_utf16().count() <= 340,
        "enter a question of at most 340 characters"
    );
    let mut answers = Vec::new();
    let mut fallback = question.to_owned();
    for text in options.iter().map(|s| s.trim()).filter(|s| !s.is_empty()) {
        ensure!(
            text.encode_utf16().count() <= 340,
            "limit each answer to 340 characters"
        );
        let number = (answers.len() + 1).to_string();
        fallback.push_str(&format!("\n{number}. {text}"));
        answers.push(UnstablePollAnswer::new(number, text));
    }
    ensure!(
        (2..=20).contains(&answers.len()),
        "enter between two and twenty answers"
    );
    let mut poll = UnstablePollStartContentBlock::new(question, answers.try_into()?);
    poll.kind = if hidden {
        PollKind::Undisclosed
    } else {
        PollKind::Disclosed
    };
    Ok(UnstablePollStartEventContent::New(
        NewUnstablePollStartEventContent::plain_text(fallback, poll),
    ))
}

pub(super) async fn vote(
    room: &matrix_sdk::Room,
    results: PollResult,
    root: OwnedEventId,
    choices: Vec<String>,
) -> Result<()> {
    ensure!(results.end_time.is_none(), "this poll has ended");
    ensure!(
        !choices.is_empty() && choices.len() as u64 <= results.max_selections,
        "choose a valid number of answers"
    );
    let ids: BTreeSet<_> = choices.iter().collect();
    ensure!(
        ids.len() == choices.len()
            && ids
                .iter()
                .all(|id| results.answers.iter().any(|answer| &answer.id == *id)),
        "unknown or duplicate poll answer"
    );
    ensure!(
        super::room_access::can_vote(room, &room.power_levels().await?),
        "your role cannot vote in this room"
    );
    let response = UnstablePollResponseEventContent::new(choices, root);
    room.send_queue().send(response.into()).await?;
    Ok(())
}

pub(super) fn end(
    results: PollResult,
    root: OwnedEventId,
) -> Result<matrix_sdk::ruma::events::poll::unstable_end::UnstablePollEndEventContent> {
    ensure!(results.end_time.is_none(), "this poll has already ended");
    let highest = results.votes.values().map(Vec::len).max().unwrap_or(0);
    let text = if highest == 0 {
        "The poll has ended. No votes were cast.".into()
    } else {
        let winners: Vec<_> = results
            .answers
            .iter()
            .filter(|a| results.votes.get(&a.id).is_some_and(|v| v.len() == highest))
            .map(|a| a.text.as_str())
            .collect();
        format!("The poll has ended. Top answer: {}", winners.join(", "))
    };
    Ok(matrix_sdk::ruma::events::poll::unstable_end::UnstablePollEndEventContent::new(text, root))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::backend::{Row, State};
    use matrix_sdk::ruma::event_id;
    use serde_json::json;

    #[test]
    fn end_requires_an_original_event_referencing_this_poll() {
        let start = event_id!("$question");
        let mut event = json!({
            "type":"org.matrix.msc3381.poll.end", "event_id":"$actual", "origin_server_ts":123,
            "sender":"@author:example.org", "content":{
                "event_id":"$spoof", "org.matrix.msc1767.text":"https://example.org",
                "org.matrix.msc3381.poll.end":{},
                "m.relates_to":{"event_id":start, "rel_type":"m.reference"}
            }
        });
        let read = |value| serde_json::from_value(value).unwrap();
        assert_eq!(
            poll_end(read(event.clone()), start).unwrap().event_id,
            event_id!("$actual")
        );
        assert!(poll_end(read(event.clone()), event_id!("$other")).is_none());
        event["unsigned"] = json!({"redacted_because":{
            "type":"m.room.redaction", "sender":"@author:example.org", "event_id":"$redaction",
            "origin_server_ts":124, "redacts":"$actual", "content":{}
        }});
        event["content"] = json!({});
        assert!(poll_end(read(event), start).is_none());
    }

    #[test]
    fn focused_end_uses_room_order_and_requires_a_visible_ended_start() {
        let mut state = State::default();
        let start = Arc::new(Row {
            event_id: Some("$start".into()),
            sender: "@author:example.org".into(),
            body: "Which day?".into(),
            poll: Some(Poll {
                ended: true,
                answers: vec![],
                total: Some(0),
                vote_count: Some(0),
                max_selections: 1,
            }),
            ..Default::default()
        });
        state.rows.push_back(start);
        let next_day = 86_400_001;
        for (id, timestamp) in [("$before", 1), ("$after", next_day)] {
            state.rows.push_back(Arc::new(Row {
                event_id: Some(id.into()),
                timestamp: Some(timestamp),
                ..Default::default()
            }));
        }
        state.navigation.poll = Some(Focus {
            start: "$start".into(),
            end: Some(End {
                event: event_id!("$end").to_owned(),
                sender: "@moderator:example.org".into(),
                timestamp: next_day,
                after: event_id!("$before").to_owned(),
            }),
        });
        let rows = state.timeline_rows();
        assert_eq!(rows[2].event_id.as_deref(), Some("$before"));
        assert_eq!(rows[3].divider, Some("date"));
        let end = rows[4].clone();
        assert_eq!(rows[5].event_id.as_deref(), Some("$after"));
        assert_eq!(end.event_id.as_deref(), Some("$end"));
        assert_eq!(end.related_event.as_deref(), Some("$start"));
        assert_eq!(end.body, "Which day?");
        assert!(end.poll.is_none() && state.display_row(&end).poll_end.is_some());
        assert_eq!(state.rows.len(), 3);
        for ignored in ["@moderator:example.org", "@author:example.org"] {
            state.set_ignored_users(vec![ignored.into()]);
            let hidden = state.display_row(&end);
            assert!(hidden.poll_end.is_none() && hidden.body != end.body);
        }
        state.set_ignored_users(vec![]);
        let root = Arc::make_mut(&mut state.timeline_rows_mut()[0]);
        root.poll.as_mut().unwrap().ended = false;
        assert_eq!(state.timeline_rows().len(), 3);
        Arc::make_mut(&mut state.timeline_rows_mut()[0]).poll = None;
        assert_eq!(state.timeline_rows().len(), 3);
    }
}

use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::{
    OwnedEventId, OwnedRoomId, UserId,
    events::poll::{
        start::PollKind,
        unstable_response::UnstablePollResponseEventContent,
        unstable_start::{
            NewUnstablePollStartEventContent, UnstablePollAnswer, UnstablePollStartContentBlock,
            UnstablePollStartEventContent,
        },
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
    pub fn page(&self, room: &str, can_vote: bool) -> Option<serde_json::Value> {
        (room == self.room.as_str()).then(|| serde_json::json!({
            "atStart": self.at_start,
            "canVote": can_vote,
            "items": self.rows.iter().rev().filter(|r| r.poll.is_some() && r.event_id.is_some()).collect::<Vec<_>>()
        }))
    }
}

impl super::Backend {
    pub(super) fn check_poll_redactions(
        &self,
        device: &str,
        client: &matrix_sdk::Client,
        rooms: &matrix_sdk::sync::RoomUpdates,
    ) {
        let Some(id) = self
            .state
            .read()
            .unwrap()
            .poll_history
            .as_ref()
            .map(|h| h.room.clone())
        else {
            return;
        };
        let Some(update) = rooms.joined.get(&id) else {
            return;
        };
        let Some(room) = client.get_room(&id) else {
            return;
        };
        let rules = room.clone_info().room_version_rules_or_default().redaction;
        let targets: Vec<_> = update
            .timeline
            .events
            .iter()
            .filter_map(|event| {
                matrix_sdk::serde_helpers::extract_redaction_target(event.raw(), &rules)
            })
            .collect();
        if !targets.is_empty() {
            let _ = self
                .tx
                .send(super::Event::PollRedactions(device.into(), id, targets));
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
    // its local echo in the tally. Rebuild only the open poll history from
    // the corrected event cache, retaining the pages the user loaded.
    pub(super) async fn refresh_redacted_poll_results(
        &mut self,
        id: &str,
        targets: Vec<OwnedEventId>,
    ) -> Result<()> {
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
            let visible = timeline.subscribe().await.0.len();
            let mut remaining = depth.saturating_sub(visible);
            while remaining > 0 {
                let count = u16::try_from(remaining).unwrap_or(u16::MAX);
                timeline.paginate_backwards(count).await?;
                remaining -= usize::from(count);
            }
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

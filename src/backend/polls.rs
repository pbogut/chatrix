use anyhow::{Context, Result, ensure};
use futures_util::StreamExt;
use matrix_sdk::deserialized_responses::TimelineEvent;
use matrix_sdk::event_cache::{BackPaginationOutcome, PaginationStatus};
use matrix_sdk::ruma::{
    EventId, MilliSecondsSinceUnixEpoch, OwnedEventId, OwnedRoomId, OwnedTransactionId,
    TransactionId, UserId,
    events::poll::{
        PollResponseData, compile_unstable_poll_results,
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
use matrix_sdk_ui::timeline::{EventTimelineItem, PollResult, RoomExt};
use serde::Serialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};

const HISTORY_PERIOD_MS: u64 = 30 * 86_400_000;

#[derive(PartialEq)]
enum Paging {
    Ready,
    Loading,
    Failed,
    Complete,
}

#[derive(PartialEq)]
enum Subscription {
    Building,
    Live,
    Failed,
}

pub struct History {
    id: OwnedTransactionId,
    room: OwnedRoomId,
    rows: Vec<HistoryItem>,
    subscription: Subscription,
    paging: Paging,
    // The search depth survives redactions and changes to either tab.
    oldest_start: Option<u64>,
    // Keep the original cutoff through retries. After the initial search,
    // each click advances one SDK page, even if it has no matching polls.
    cutoff: Option<u64>,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct HistoryItem {
    #[serde(flatten)]
    row: Arc<super::Row>,
    vote_key: OwnedTransactionId,
}

// Keep a send alive across closing and reopening settings. A retry of the
// same ballot uses the original Matrix transaction in case only the reply
// was lost. Never publish a server error or another room's choices.
pub(super) type HistoryVotes = BTreeMap<(OwnedRoomId, OwnedEventId), HistoryVote>;

#[derive(Serialize)]
pub(super) struct HistoryVote {
    #[serde(skip)]
    transaction: OwnedTransactionId,
    #[serde(skip)]
    key: String,
    #[serde(skip)]
    event: Option<OwnedEventId>,
    choices: Vec<String>,
    failed: bool,
}

impl super::State {
    pub(super) fn check_history_permission(&mut self) {
        let Some(history) = &mut self.poll_history else {
            return;
        };
        if self
            .rooms
            .iter()
            .any(|r| r.id == history.room.as_str() && r.can_vote)
        {
            return;
        }
        // A later restore must not re-enable a stale Submit or Retry.
        for item in &mut history.rows {
            item.vote_key = TransactionId::new();
        }
        self.history_votes
            .retain(|(room, _), v| room != &history.room || !v.failed);
    }

    pub(super) fn close_poll_history(&mut self) {
        self.poll_history = None;
        self.history_votes.retain(|_, vote| !vote.failed);
    }

    fn begin_history_vote(
        &mut self,
        address: &(OwnedRoomId, OwnedEventId),
        key: &str,
        current: &Poll,
        answers: &[String],
    ) -> Result<Option<OwnedTransactionId>> {
        let history = self
            .poll_history
            .as_ref()
            .context("poll history is closed")?;
        let poll = history.ballot(self, address.0.as_str(), address.1.as_str(), key)?;
        ensure!(!poll.ended && poll.same_ballot(current), "poll changed");
        let previous = self.history_votes.get(address);
        if current.selected(answers) || previous.is_some_and(|vote| !vote.failed) {
            return Ok(None);
        }
        let transaction = previous
            .filter(|v| v.choices == answers)
            .map_or_else(TransactionId::new, |v| v.transaction.clone());
        self.history_votes.insert(
            address.clone(),
            HistoryVote {
                transaction: transaction.clone(),
                key: key.to_owned(),
                event: None,
                choices: answers.to_vec(),
                failed: false,
            },
        );
        Ok(Some(transaction))
    }

    fn fail_history_vote(
        &mut self,
        address: &(OwnedRoomId, OwnedEventId),
        transaction: &TransactionId,
    ) {
        let Some(vote) = self
            .history_votes
            .get(address)
            .filter(|v| v.transaction == transaction)
        else {
            return;
        };
        if self.poll_history.as_ref().is_some_and(|h| {
            h.ballot(self, address.0.as_str(), address.1.as_str(), &vote.key)
                .is_ok()
        }) {
            self.history_votes.get_mut(address).unwrap().failed = true;
        } else {
            self.history_votes.remove(address);
        }
    }

    fn redact_history_vote(&mut self, room: &matrix_sdk::ruma::RoomId, target: &EventId) {
        self.history_votes.retain(|(id, root), v| {
            id != room || (root != target && v.event.as_deref() != Some(target))
        });
    }
}

impl HistoryItem {
    fn new(row: Arc<super::Row>) -> Self {
        Self {
            row,
            vote_key: TransactionId::new(),
        }
    }

    fn visible(&self, state: &super::State, room: &str) -> bool {
        self.row.poll.is_some()
            && !state.ignored_users.contains(&self.row.sender)
            && !state.hidden_by_policy(room, &self.row.sender, self.row.event_id.as_deref())
    }
}

impl History {
    fn new(room: OwnedRoomId, now: u64) -> Self {
        Self {
            id: TransactionId::new(),
            room,
            rows: Default::default(),
            subscription: Subscription::Building,
            paging: Paging::Ready,
            oldest_start: None,
            cutoff: Some(now.saturating_sub(HISTORY_PERIOD_MS)),
        }
    }

    pub(super) fn subscription_failed(&mut self) {
        self.subscription = Subscription::Failed;
    }

    fn begin(&mut self) -> Option<(OwnedTransactionId, Option<u64>)> {
        if matches!(self.paging, Paging::Loading | Paging::Complete) {
            return None;
        }
        self.paging = Paging::Loading;
        Some((self.id.clone(), self.cutoff))
    }

    fn finish(&mut self, id: &TransactionId, result: Result<Page>) {
        if self.id != id {
            return;
        }
        self.paging = match result {
            Ok(page) => {
                self.oldest_start = page.oldest_start.or(self.oldest_start);
                self.cutoff = None;
                if page.reached_start {
                    Paging::Complete
                } else {
                    Paging::Ready
                }
            }
            Err(_) => Paging::Failed,
        };
    }

    pub fn page(
        &self,
        state: &super::State,
        room: &str,
        can_vote: bool,
    ) -> Option<serde_json::Value> {
        if room != self.room.as_str() {
            return None;
        }
        let mut seen = BTreeSet::new();
        let mut items: Vec<_> = self
            .rows
            .iter()
            .rev()
            .filter(|item| {
                item.visible(state, room)
                    && item
                        .row
                        .event_id
                        .as_deref()
                        .is_some_and(|id| seen.insert(id))
            })
            .collect();
        items.sort_by_key(|item| std::cmp::Reverse(item.row.timestamp));
        let votes: BTreeMap<_, _> = state
            .history_votes
            .iter()
            .filter(|((id, event), _)| *id == self.room && seen.contains(event.as_str()))
            .map(|((_, event), vote)| (event, vote))
            .collect();
        Some(serde_json::json!({
            "atStart": self.paging == Paging::Complete,
            "oldestStart": self.oldest_start,
            "loading": self.subscription == Subscription::Building || self.paging == Paging::Loading,
            "failed": self.subscription == Subscription::Failed || self.paging == Paging::Failed,
            "canVote": can_vote && self.subscription == Subscription::Live,
            "votes": votes,
            "items": items
        }))
    }

    fn ballot(&self, state: &super::State, room: &str, event: &str, key: &str) -> Result<&Poll> {
        ensure!(
            room == self.room.as_str() && self.subscription == Subscription::Live,
            "poll history changed"
        );
        let item = self
            .rows
            .iter()
            .rev()
            .find(|item| item.row.event_id.as_deref() == Some(event))
            .filter(|item| item.vote_key.as_str() == key && item.visible(state, room))
            .context("poll changed")?;
        item.row.poll.as_ref().context("poll removed")
    }

    fn replace_rows(&mut self, mut rows: Vec<HistoryItem>, votes: &mut HistoryVotes) {
        // A receipt or another voter's response must not discard a multi-answer
        // draft. Replace the key when the question or our own ballot changes.
        let previous: BTreeMap<_, _> = self
            .rows
            .iter()
            .filter_map(|item| Some((item.row.event_id.as_deref()?, item)))
            .collect();
        for item in &mut rows {
            if let Some(old) = item.row.event_id.as_deref().and_then(|id| previous.get(id))
                && old.row.body == item.row.body
                && let (Some(a), Some(b)) = (&old.row.poll, &item.row.poll)
                && a.same_ballot(b)
            {
                item.vote_key = old.vote_key.clone();
            }
        }
        votes.retain(|(room, event), vote| {
            if room != &self.room {
                return true;
            }
            let Some(item) = rows
                .iter()
                .rev()
                .find(|r| r.row.event_id.as_deref() == Some(event.as_str()))
            else {
                // Older questions may still be loading when history reopens.
                return !previous.contains_key(event.as_str());
            };
            item.row
                .poll
                .as_ref()
                .is_some_and(|p| !p.ended && !p.selected(&vote.choices))
                && previous
                    .get(event.as_str())
                    .is_none_or(|old| old.vote_key == item.vote_key)
        });
        self.rows = rows;
    }
}

// Element checks a timeline filtered to poll starts. Check the decrypted
// events locally so the same cache also has the votes, ends and jump targets.
fn poll_start_time(event: &TimelineEvent) -> Option<u64> {
    match event.raw().get_field::<String>("type").ok()??.as_str() {
        "m.poll.start" | "org.matrix.msc3381.poll.start" => Some(event.timestamp()?.0.into()),
        _ => None,
    }
}

struct Page {
    reached_start: bool,
    oldest_start: Option<u64>,
}

impl Page {
    fn extend(&mut self, page: BackPaginationOutcome) {
        // Backward pages arrive newest first. Like Element, take the first
        // start in room order even when timestamps are out of order.
        self.reached_start = page.reached_start;
        if let Some(ts) = page.events.iter().rev().find_map(poll_start_time) {
            self.oldest_start = Some(ts);
        }
    }

    fn search_more(&self, cutoff: Option<u64>) -> bool {
        !self.reached_start
            && cutoff.is_some_and(|ts| self.oldest_start.is_none_or(|oldest| oldest >= ts))
    }
}

async fn load_history(room: &matrix_sdk::Room, cutoff: Option<u64>) -> Result<Page> {
    let client = room.client();
    let (cache, _handle) = client
        .event_cache()
        .context("poll history unavailable")?
        .room(room.room_id())
        .await?;
    let pagination = cache.pagination();
    let mut page = Page {
        reached_start: matches!(
            pagination.status().get(),
            PaginationStatus::Idle {
                hit_timeline_start: true
            }
        ),
        oldest_start: None,
    };
    if cutoff.is_some() {
        // Walk the in-memory cache backwards once on open or initial retry.
        // The last start visited is the oldest already fetched.
        cache
            .rfind_map_event_in_memory_by(|event| {
                if let Some(ts) = poll_start_time(event) {
                    page.oldest_start = Some(ts);
                }
                None::<()>
            })
            .await?;
    } else if !page.reached_start {
        page.extend(pagination.run_backwards_once(40).await?);
    }
    while page.search_more(cutoff) {
        page.extend(pagination.run_backwards_once(40).await?);
    }
    Ok(page)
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
// the poll. Check before showing results as well as before navigating.
async fn may_end(room: &matrix_sdk::Room, creator: &UserId, sender: &UserId) -> bool {
    sender == creator
        || room
            .power_levels_or_default()
            .await
            .user_can_redact_event_of_other(sender)
}

#[derive(PartialEq)]
enum Check {
    End,
    BeforeVote,
}

async fn check_end(
    room: &matrix_sdk::Room,
    item: &EventTimelineItem,
    results: &mut PollResult,
    check: Check,
) -> Result<Option<OriginalSyncUnstablePollEndEvent>> {
    if results.end_time.is_none() && check == Check::End {
        return Ok(None);
    }
    let start = item.event_id().context("poll has not synced")?;
    let client = room.client();
    let (cache, _handle) = client
        .event_cache()
        .context("poll history unavailable")?
        .room(room.room_id())
        .await?;
    let filter = Some(vec![RelationType::Reference]);
    let relations = if check == Check::BeforeVote {
        // The row may still be waiting for a diff after an end, our own
        // response on another device, or a redaction.
        let (root, relations) = cache
            .find_event_with_relations(start, filter)
            .await?
            .context("poll no longer available")?;
        ensure!(!root.raw().deserialize()?.is_redacted(), "poll removed");
        relations
    } else {
        cache.find_event_relations(start, filter).await?
    };
    let mut end = None;
    for candidate in relations
        .iter()
        .filter_map(|e| poll_end(e.raw().deserialize().ok()?, start))
    {
        if may_end(room, item.sender(), &candidate.sender).await {
            end = Some(candidate);
            break;
        }
    }
    let time = end.as_ref().map(|e| e.origin_server_ts);
    if check == Check::BeforeVote || time != results.end_time {
        // An unauthorized first end makes the SDK discard later votes and
        // ends. Apply the same Ruma counting rules with the corrected cutoff.
        let poll = item.content().as_poll().context("poll removed")?;
        let mut block = NewUnstablePollStartEventContent::from(poll.clone()).poll_start;
        block.max_selections = results.max_selections.try_into()?;
        let responses: Vec<_> = relations
            .iter()
            .filter_map(|event| {
                let AnySyncTimelineEvent::MessageLike(
                    AnySyncMessageLikeEvent::UnstablePollResponse(SyncMessageLikeEvent::Original(
                        response,
                    )),
                ) = event.raw().deserialize().ok()?
                else {
                    return None;
                };
                (response.content.relates_to.event_id == start).then_some(response)
            })
            .collect();
        let votes = compile_unstable_poll_results(
            &block,
            responses.iter().map(|r| PollResponseData {
                sender: &r.sender,
                origin_server_ts: r.origin_server_ts,
                selections: &r.content.poll_response.answers,
            }),
            time,
        );
        results.votes = votes
            .into_iter()
            .map(|(id, voters)| {
                (
                    id.to_owned(),
                    voters.into_iter().map(ToOwned::to_owned).collect(),
                )
            })
            .collect();
        results.end_time = time;
    }
    Ok(end)
}

async fn corrected_poll(room: &matrix_sdk::Room, event: &EventTimelineItem) -> Option<Poll> {
    let mut results = event.content().as_poll()?.results();
    let previous = results.end_time?;
    if check_end(room, event, &mut results, Check::End)
        .await
        .is_err()
    {
        // Never publish the SDK's final tally while the end is unverified.
        results.end_time = None;
    }
    (results.end_time != Some(previous)).then(|| Poll::from_results(results, room.own_user_id()))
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
    correction: Option<Poll>,
}

impl Watch {
    pub(super) fn correct(&self, rows: &mut super::Rows) {
        if let Some(poll) = &self.correction
            && let Some(row) = rows
                .iter_mut()
                .find(|r| r.event_id.as_deref() == Some(self.start.as_str()) && r.poll.is_some())
        {
            Arc::make_mut(row).poll = Some(poll.clone());
        }
    }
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
            correction: corrected_poll(room, question).await,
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
    pub(super) fn check_poll_updates(
        &self,
        device: &str,
        client: &matrix_sdk::Client,
        rooms: &matrix_sdk::sync::RoomUpdates,
    ) {
        use matrix_sdk::serde_helpers::{extract_redaction_target, extract_relation};
        let mut state = self.state.write().unwrap();
        if state.device != device
            || (state.poll_history.is_none()
                && state.poll_watch.is_none()
                && state.history_votes.is_empty())
        {
            return;
        }
        for (id, update) in &rooms.joined {
            let current = state.selection.room == id.as_str();
            let history = state.poll_history.as_ref().is_some_and(|h| h.room == *id);
            let Some(room) = client.get_room(id) else {
                continue;
            };
            let rules = room.clone_info().room_version_rules_or_default().redaction;
            if !state.history_votes.is_empty() {
                for event in &update.timeline.events {
                    if let Some(target) = extract_redaction_target(event.raw(), &rules) {
                        state.redact_history_vote(id, &target);
                    } else if !history
                        && let Some((RelationType::Reference, root)) = extract_relation(event.raw())
                        && event.sender().as_deref() == client.user_id()
                    {
                        state.history_votes.remove(&(id.clone(), root));
                    }
                }
            }
            let mut watch = state.poll_watch.as_mut().filter(|_| current);
            if !history && watch.is_none() {
                continue;
            }
            let mut targets = Vec::new();
            for event in &update.timeline.events {
                if let Some(target) = extract_redaction_target(event.raw(), &rules) {
                    targets.push(target);
                } else if let Some((RelationType::Reference, root)) = extract_relation(event.raw())
                    && let Some(event_id) = event.event_id()
                {
                    let mut refresh = false;
                    if let Some(poll) = watch.as_deref_mut().filter(|w| root == w.start) {
                        poll.relations.insert(event_id.to_owned());
                        refresh = poll.correction.is_some();
                    }
                    // The SDK emits no row diff for a second end. Recheck
                    // the cache in case the first sender lacked permission.
                    if refresh
                        || (history
                            && event
                                .raw()
                                .get_field::<String>("type")
                                .ok()
                                .flatten()
                                .as_deref()
                                == Some("org.matrix.msc3381.poll.end"))
                    {
                        targets.push(event_id.to_owned());
                    }
                }
            }
            if !targets.is_empty() {
                let _ = self.tx.send(super::Event::PollUpdates(
                    device.into(),
                    id.clone(),
                    targets,
                ));
            }
        }
    }
}

async fn poll_timeline(room: matrix_sdk::Room) -> Result<super::Timeline> {
    Ok(room
        .timeline_builder()
        .event_filter(|event, rules| {
            matches!(
                event,
                AnySyncTimelineEvent::MessageLike(AnySyncMessageLikeEvent::UnstablePollStart(_))
            ) && matrix_sdk_ui::timeline::default_event_filter(event, rules)
        })
        .build()
        .await?)
}

impl super::Actor {
    pub(super) fn open_poll_history(&mut self, id: String) -> Result<()> {
        self.poll_load = Default::default();
        self.poll_history = None;
        self.handle.edit(super::State::close_poll_history);
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room = client
            .get_room(&matrix_sdk::ruma::RoomId::parse(&id)?)
            .context("room not found")?;
        ensure!(
            !room.is_space() && room.state() == matrix_sdk::RoomState::Joined,
            "not a joined chat room"
        );
        let history = History::new(
            room.room_id().to_owned(),
            MilliSecondsSinceUnixEpoch::now().0.into(),
        );
        self.handle.edit(|s| s.poll_history = Some(history));
        // The builder can request missing encryption state. Keep handling
        // sync and allow Close to cancel it before the first page arrives.
        self.poll_load.spawn(poll_timeline(room));
        Ok(())
    }

    pub(super) async fn subscribe_polls(&mut self, timeline: super::Timeline) {
        let timeline = Arc::new(timeline);
        let room = timeline.room().room_id().to_string();
        let Some(id) = self
            .handle
            .state
            .read()
            .unwrap()
            .poll_history
            .as_ref()
            .filter(|h| h.room.as_str() == room)
            .map(|h| h.id.clone())
        else {
            return;
        };
        // Rebuilding after redaction keeps any in-flight cache page.
        let opening = self.poll_history.is_none();
        let mut seek = Default::default();
        if let Some(mut history) = self.poll_history.take() {
            history.listener.abort();
            let _ = (&mut history.listener).await;
            seek = std::mem::take(&mut history.seek);
        }
        let handle = self.handle.clone();
        let live = timeline.clone();
        let listener = tokio::spawn(async move {
            // subscribe_filter_map includes the full cached history, even when
            // the normal live timeline would skip older rows on (re)subscribe.
            let (mut items, updates) = live
                .subscribe_filter_map(|item| {
                    let event = item.as_event()?;
                    event.content().as_poll()?;
                    Some((item, None))
                })
                .await;
            let mut updates = std::pin::pin!(updates.ready_chunks(64));
            let mut first = true;
            loop {
                // Cache the checked rows with their SDK items. Only new and
                // replaced items need another lookup of the end event.
                let mut rows = Vec::with_capacity(items.len());
                for (item, checked) in items.iter_mut() {
                    let row = if let Some(row) = checked {
                        row
                    } else {
                        let room = live.room();
                        let mut row = super::row(item, &handle.media, room.own_user_id());
                        if row.poll.as_ref().is_some_and(|p| p.ended)
                            && let Some(event) = item.as_event()
                            && let Some(poll) = corrected_poll(room, event).await
                        {
                            Arc::make_mut(&mut row).poll = Some(poll);
                        }
                        checked.insert(HistoryItem::new(row))
                    };
                    rows.push(row.clone());
                }
                handle.edit(|s| {
                    if let Some(h) = s.poll_history.as_mut().filter(|h| h.id == id) {
                        h.replace_rows(rows, &mut s.history_votes);
                        if first {
                            h.subscription = Subscription::Live;
                            first = false;
                        }
                    }
                });
                let Some(batch) = updates.next().await else {
                    break;
                };
                for diff in batch {
                    diff.apply(&mut items);
                }
            }
        });
        self.poll_history = Some(super::ActiveRoom {
            timeline,
            listener,
            seek,
        });
        if opening && self.earlier_polls(&room).is_err() {
            self.poll_history = None;
            self.handle.edit(|s| s.poll_history = None);
        }
    }

    // The SDK cannot undo a poll end, and a redacted response can leave
    // its local echo in the tally. Rebuild from the corrected event cache.
    pub(super) async fn refresh_poll_results(
        &mut self,
        id: &str,
        targets: Vec<OwnedEventId>,
    ) -> Result<()> {
        let mut focused = None;
        let mut refresh_live = None;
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
                    refresh_live = Some(watch.start.clone());
                }
            }
        });
        if let Some((start, target)) = focused {
            Box::pin(self.open_poll(id, &start, &EventId::parse(target)?)).await?;
        } else if let Some(start) = refresh_live {
            Box::pin(self.open_timeline(id, None)).await?;
            // Back cleared the focus but kept the watch. Its previous
            // correction no longer describes the rebuilt timeline.
            let live = self.timeline(id)?;
            let correction = match live.item_by_event_id(&start).await {
                Some(item) => corrected_poll(live.room(), &item).await,
                None => None,
            };
            self.handle.edit(|s| {
                if let Some(watch) = &mut s.poll_watch {
                    watch.correction = correction;
                    s.filtered_rows.take();
                }
            });
        }
        let Ok(current) = self.history_timeline(id) else {
            return Ok(());
        };
        let room = current.room().clone();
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
            self.rebuild_polls(room);
            break;
        }
        Ok(())
    }

    fn rebuild_polls(&mut self, room: matrix_sdk::Room) {
        self.handle.edit(|s| {
            if let Some(history) = &mut s.poll_history {
                history.subscription = Subscription::Building;
            }
        });
        self.poll_load = Default::default();
        self.poll_load.spawn(poll_timeline(room));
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
        let root = cache
            .find_event(&start)
            .await?
            .context("poll no longer available")?;
        ensure!(!root.raw().deserialize()?.is_redacted(), "poll removed");
        let end = check_end(room, &item, &mut poll.results(), Check::End).await?;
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
        key: &str,
        answers: Vec<String>,
    ) -> Result<()> {
        ensure!(
            !self.account.as_ref().context("sign in first")?.guest,
            "sign in to vote"
        );
        let timeline = self.history_timeline(room)?;
        let id = EventId::parse(event)?;
        let target = timeline.room().clone();
        let item = timeline
            .item_by_event_id(&id)
            .await
            .context("poll is no longer in the history")?;
        let mut results = item.content().as_poll().context("not a poll")?.results();
        check_end(&target, &item, &mut results, Check::BeforeVote).await?;
        validate_vote(&results, &answers)?;
        ensure!(
            target.state() == matrix_sdk::RoomState::Joined
                && super::room_access::can_vote(&target, &target.power_levels().await?),
            "your role cannot vote in this room"
        );
        let current = Poll::from_results(results, target.own_user_id());
        let address = (target.room_id().to_owned(), id.clone());
        let Some(transaction) = self
            .handle
            .state
            .write()
            .unwrap()
            .begin_history_vote(&address, key, &current, &answers)?
        else {
            return Ok(());
        };
        // The queue only acknowledges enqueueing. Wait for the homeserver on
        // a separate task so sync, navigation and other polls stay responsive.
        let handle = self.handle.clone();
        tokio::spawn(async move {
            let response = UnstablePollResponseEventContent::new(answers, id);
            let result = target
                .send(response)
                .with_transaction_id(transaction.clone())
                .with_request_config(target.client().request_config().disable_retry())
                .await;
            let Ok(sent) = result else {
                handle.edit(|state| state.fail_history_vote(&address, &transaction));
                return;
            };
            // Normally the confirmed row replaces the pending mark. If the
            // response is already redacted there may be no change to the row.
            let event = sent.response.event_id;
            {
                let mut state = handle.state.write().unwrap();
                let Some(vote) = state
                    .history_votes
                    .get_mut(&address)
                    .filter(|vote| vote.transaction == transaction)
                else {
                    return;
                };
                vote.event = Some(event.clone());
            }
            if let Some(cache) = target.client().event_cache()
                && let Ok((cache, _handle)) = cache.room(target.room_id()).await
                && let Ok(Some(row)) = cache.find_event(&event).await
                && row.raw().deserialize().is_ok_and(|e| e.is_redacted())
            {
                handle.edit(|state| state.redact_history_vote(target.room_id(), &event));
            }
        });
        Ok(())
    }

    pub(super) fn earlier_polls(&mut self, id: &str) -> Result<()> {
        let active = self
            .poll_history
            .as_mut()
            .filter(|p| p.timeline.room().room_id().as_str() == id)
            .context("poll history is closed")?;
        let room = active.timeline.room().clone();
        ensure!(
            room.state() == matrix_sdk::RoomState::Joined,
            "join the room first"
        );
        if self
            .handle
            .state
            .read()
            .unwrap()
            .poll_history
            .as_ref()
            .is_some_and(|h| h.subscription == Subscription::Failed)
        {
            self.rebuild_polls(room);
            return Ok(());
        }
        let handle = self.handle.clone();
        self.handle.edit(|s| {
            let Some((id, cutoff)) = s.poll_history.as_mut().and_then(History::begin) else {
                return;
            };
            active.seek = Default::default();
            active.seek.spawn(async move {
                let result = load_history(&room, cutoff).await;
                handle.edit(|s| {
                    if let Some(history) = &mut s.poll_history {
                        history.finish(&id, result);
                    }
                });
            });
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
    fn same_ballot(&self, other: &Self) -> bool {
        fn option(a: &Answer) -> (&str, &str, bool) {
            (&a.id, &a.text, a.selected)
        }
        self.ended == other.ended
            && self.max_selections == other.max_selections
            && self.total.is_some() == other.total.is_some()
            && self
                .answers
                .iter()
                .map(option)
                .eq(other.answers.iter().map(option))
    }

    fn selected(&self, choices: &[String]) -> bool {
        self.answers.iter().filter(|a| a.selected).count() == choices.len()
            && self
                .answers
                .iter()
                .filter(|a| a.selected)
                .all(|a| choices.contains(&a.id))
    }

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

fn validate_vote(results: &PollResult, choices: &[String]) -> Result<()> {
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
    Ok(())
}

pub(super) async fn vote(
    room: &matrix_sdk::Room,
    results: PollResult,
    root: OwnedEventId,
    choices: Vec<String>,
) -> Result<()> {
    validate_vote(&results, &choices)?;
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
    use matrix_sdk::ruma::{event_id, room_id, serde::Raw};
    use serde_json::json;

    fn question(selected: &[&str]) -> HistoryItem {
        HistoryItem::new(Arc::new(Row {
            event_id: Some("$start".into()),
            body: "Which fruit?".into(),
            sender: "@author:test".into(),
            poll: Some(Poll {
                answers: ["a", "p"]
                    .map(|id| Answer {
                        id: id.into(),
                        text: id.into(),
                        votes: None,
                        selected: selected.contains(&id),
                    })
                    .into(),
                max_selections: 2,
                ended: false,
                total: None,
                vote_count: None,
            }),
            ..Default::default()
        }))
    }

    #[test]
    fn history_vote_is_single_flight_and_retries_only_the_failed_transaction() {
        let address = (
            room_id!("!garden:test").to_owned(),
            event_id!("$start").to_owned(),
        );
        let mut history = History::new(address.0.clone(), 0);
        history.subscription = Subscription::Live;
        let item = question(&["a"]);
        let key = item.vote_key.to_string();
        let poll = item.row.poll.clone().unwrap();
        history.rows.push(item);
        let mut state = State {
            poll_history: Some(history),
            ..Default::default()
        };
        let apple = ["a".to_string()];
        let pear = ["p".to_string()];
        let start = |s: &mut State, choices: &[String]| {
            s.begin_history_vote(&address, &key, &poll, choices)
                .unwrap()
        };
        assert!(start(&mut state, &apple).is_none());
        let first = start(&mut state, &pear).unwrap();
        assert!(start(&mut state, &pear).is_none());
        state.fail_history_vote(&address, &first);
        assert!(state.history_votes[&address].failed);
        assert_eq!(start(&mut state, &pear).unwrap(), first);
        state.fail_history_vote(&address, &first);
        let other = start(&mut state, &["p".into(), "a".into()]).unwrap();
        assert_ne!(other, first);
        state.fail_history_vote(&address, &first);
        assert!(!state.history_votes[&address].failed);
        let history = state.poll_history.as_mut().unwrap();
        history.replace_rows(vec![question(&["a", "p"])], &mut state.history_votes);
        let updated = history.rows[0].clone();
        assert!(state.history_votes.is_empty());
        state.fail_history_vote(&address, &other);
        assert!(
            state
                .begin_history_vote(&address, &key, &poll, &pear)
                .is_err()
        );
        assert!(
            state
                .begin_history_vote(
                    &address,
                    updated.vote_key.as_str(),
                    updated.row.poll.as_ref().unwrap(),
                    &["p".into(), "a".into()]
                )
                .unwrap()
                .is_none()
        );
        assert!(state.history_votes.is_empty());
    }

    #[test]
    fn redacting_an_accepted_response_before_the_row_changes_releases_the_ballot() {
        let address = (
            room_id!("!garden:test").to_owned(),
            event_id!("$start").to_owned(),
        );
        let mut history = History::new(address.0.clone(), 0);
        history.subscription = Subscription::Live;
        let item = question(&["a"]);
        let key = item.vote_key.to_string();
        let current = item.row.poll.clone().unwrap();
        history.rows.push(item);
        let mut state = State {
            poll_history: Some(history),
            ..Default::default()
        };
        let answer = ["p".into()];
        let first = state
            .begin_history_vote(&address, &key, &current, &answer)
            .unwrap()
            .unwrap();
        let response = event_id!("$response");
        state.history_votes.get_mut(&address).unwrap().event = Some(response.to_owned());
        state.redact_history_vote(room_id!("!dm:test"), response);
        state.redact_history_vote(&address.0, event_id!("$other"));
        assert!(state.history_votes.contains_key(&address));
        state.redact_history_vote(&address.0, response);
        let next = state
            .begin_history_vote(&address, &key, &current, &answer)
            .unwrap()
            .unwrap();
        assert_ne!(first, next);
        state.check_history_permission();
        state.fail_history_vote(&address, &next);
        assert!(state.history_votes.is_empty());
        assert!(
            state
                .begin_history_vote(&address, &key, &current, &answer)
                .is_err()
        );
    }

    #[test]
    fn history_actions_expire_on_removal_reopen_and_ballot_changes() {
        let room = room_id!("!garden:test");
        let mut state = State::default();
        let mut history = History::new(room.to_owned(), 0);
        history.subscription = Subscription::Live;
        history.rows.push(question(&[]));
        let key = history.rows[0].vote_key.to_string();
        let valid = |h: &History, s: &State| h.ballot(s, room.as_str(), "$start", &key).is_ok();
        history.replace_rows(vec![question(&[])], &mut state.history_votes);
        assert!(valid(&history, &state));
        assert!(history.ballot(&state, "!dm:test", "$start", &key).is_err());
        assert!(
            history
                .ballot(&state, room.as_str(), "$other", &key)
                .is_err()
        );
        state.set_ignored_users(vec!["@author:test".into()]);
        assert!(!valid(&history, &state));
        state.set_ignored_users(vec![]);
        for change in ["edited", "ended", "redacted", "reopened", "other device"] {
            let saved = history.rows.clone();
            let mut item = question(&[]);
            let row = Arc::make_mut(&mut item.row);
            match change {
                "edited" => row.poll.as_mut().unwrap().answers[0].text = "Changed".into(),
                "ended" => row.poll.as_mut().unwrap().ended = true,
                "redacted" => row.poll = None,
                "reopened" => history.rows.clear(),
                _ => item = question(&["p"]),
            }
            history.replace_rows(vec![item], &mut state.history_votes);
            assert!(!valid(&history, &state), "{change}");
            history.rows = saved;
        }
    }

    #[test]
    fn initial_history_crosses_thirty_days_of_poll_starts_or_stops_at_room_start() {
        let mut history = History::new(room_id!("!garden:test").into(), 31 * 86_400_000);
        let (_, cutoff) = history.begin().unwrap();
        assert_eq!(cutoff, Some(86_400_000));
        let event = |kind: &str, ts: u64| {
            let raw = json!({"type":kind, "origin_server_ts":ts, "content":{}});
            TimelineEvent::from_plaintext(Raw::new(&raw).unwrap().cast_unchecked())
        };
        let mut page = Page {
            reached_start: false,
            oldest_start: None,
        };
        let batch = |events| BackPaginationOutcome {
            reached_start: false,
            events,
        };
        page.extend(batch(vec![]));
        assert!(page.search_more(cutoff));
        assert!(!page.search_more(None));
        page.extend(batch(vec![
            event("m.poll.start", 86_399_999),
            event("org.matrix.msc3381.poll.start", 86_400_001),
            event("m.poll.start", 86_400_000),
            event("m.room.message", 86_399_999),
            event("org.matrix.msc3381.poll.end", 86_399_999),
        ]));
        assert_eq!(page.oldest_start, cutoff);
        assert!(page.search_more(cutoff));
        page.reached_start = true;
        assert!(!page.search_more(cutoff));
        for kind in ["org.matrix.msc3381.poll.start", "m.poll.start"] {
            page.extend(batch(vec![event(kind, 86_399_999)]));
            assert!(!page.search_more(cutoff));
        }
    }

    #[test]
    fn an_empty_page_and_removed_question_keep_the_search_period() {
        let room = room_id!("!garden:test");
        let mut history = History::new(room.to_owned(), HISTORY_PERIOD_MS + 10);
        let (id, _) = history.begin().unwrap();
        history.finish(
            &id,
            Ok(Page {
                reached_start: false,
                oldest_start: Some(9),
            }),
        );
        history.begin();
        history.finish(
            &id,
            Ok(Page {
                reached_start: false,
                oldest_start: None,
            }),
        );
        let view = history
            .page(&State::default(), room.as_str(), false)
            .unwrap();
        assert_eq!(view["items"], json!([]));
        assert_eq!(view["oldestStart"], 9);
        assert_eq!(view["atStart"], false);
    }

    #[test]
    fn failed_pages_keep_visible_polls_and_retry_the_same_search_once() {
        let room = room_id!("!garden:test");
        let mut history = History::new(room.to_owned(), HISTORY_PERIOD_MS + 10);
        history.subscription = Subscription::Live;
        let mut state = State::default();
        state.set_ignored_users(vec!["@ignored:test".into()]);
        for (id, ts, sender) in [
            ("$new", 20, "@a:test"),
            ("$old", 9, "@b:test"),
            ("$new", 20, "@a:test"),
            ("$hidden", 7, "@ignored:test"),
        ] {
            history.rows.push(HistoryItem::new(Arc::new(Row {
                event_id: Some(id.into()),
                timestamp: Some(ts),
                sender: sender.into(),
                poll: Some(Poll {
                    answers: vec![],
                    max_selections: 1,
                    ended: false,
                    total: None,
                    vote_count: None,
                }),
                ..Default::default()
            })));
        }
        let (id, cutoff) = history.begin().unwrap();
        assert!(history.begin().is_none());
        history.finish(&id, Err(anyhow::anyhow!("private server error")));
        let page = history.page(&state, room.as_str(), true).unwrap();
        assert_eq!(page["failed"], true);
        assert_eq!(page["loading"], false);
        assert_eq!(page["items"].as_array().unwrap().len(), 2);
        assert_eq!(page["items"][0]["eventId"], "$new");
        assert_eq!(page["items"][1]["eventId"], "$old");
        assert!(!page.to_string().contains("private server error"));
        assert_eq!(history.begin().unwrap().1, cutoff);
        history.finish(
            &id,
            Ok(Page {
                reached_start: false,
                oldest_start: Some(9),
            }),
        );
        assert_eq!(history.begin().unwrap().1, None);
        history.finish(&id, Err(anyhow::anyhow!("page unavailable")));
        assert_eq!(history.begin().unwrap().1, None);
        history.finish(
            &id,
            Ok(Page {
                reached_start: true,
                oldest_start: None,
            }),
        );
        assert!(history.begin().is_none());
        let done = history.page(&state, room.as_str(), true).unwrap();
        assert_eq!(done["atStart"], true);
        assert_eq!(done["items"], page["items"]);
        history.subscription_failed();
        let failed = history.page(&state, room.as_str(), true).unwrap();
        assert_eq!(failed["failed"], true);
        assert_eq!(failed["items"], done["items"]);
        assert_eq!(failed["atStart"], true);
        assert_eq!(failed["oldestStart"], 9);
        assert!(history.page(&state, "!other:test", true).is_none());
        let mut reopened = History::new(room.to_owned(), HISTORY_PERIOD_MS + 11);
        reopened.begin();
        reopened.finish(
            &id,
            Ok(Page {
                reached_start: true,
                oldest_start: None,
            }),
        );
        assert_eq!(
            reopened.page(&state, room.as_str(), false).unwrap()["loading"],
            true
        );
    }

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
            timestamp: Some(1),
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
        assert_eq!(rows[1].event_id.as_deref(), Some("$before"));
        assert_eq!(rows[2].divider, Some("date"));
        let end = rows[3].clone();
        assert_eq!(rows[4].event_id.as_deref(), Some("$after"));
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
        // The two visible days still have a separator after removing the end.
        assert_eq!(state.timeline_rows().len(), 4);
        Arc::make_mut(&mut state.timeline_rows_mut()[0]).poll = None;
        assert_eq!(state.timeline_rows().len(), 4);
    }
}

use anyhow::{Result, ensure};
use matrix_sdk::ruma::{
    OwnedEventId, UserId,
    events::poll::{
        start::PollKind,
        unstable_response::UnstablePollResponseEventContent,
        unstable_start::{
            NewUnstablePollStartEventContent, UnstablePollAnswer, UnstablePollStartContentBlock,
            UnstablePollStartEventContent,
        },
    },
};
use matrix_sdk_ui::timeline::PollResult;
use serde::Serialize;
use std::collections::BTreeSet;

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Poll {
    pub answers: Vec<Answer>,
    max_selections: u64,
    ended: bool,
    total: Option<usize>,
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

pub(super) fn response(
    results: PollResult,
    root: OwnedEventId,
    choices: Vec<String>,
) -> Result<UnstablePollResponseEventContent> {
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
    Ok(UnstablePollResponseEventContent::new(choices, root))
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

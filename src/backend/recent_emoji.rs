use anyhow::{Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{
        UInt,
        events::recent_emoji::{RecentEmoji, RecentEmojiEventContent},
        serde::Raw,
    },
};
use serde_json::{Map, Value};
use std::{cmp::Reverse, collections::HashMap};

pub(super) const EVENT: &str = "m.recent_emoji";
pub(super) const LEGACY: &str = "io.element.recent_emoji";

fn merge(current: Vec<RecentEmoji>, legacy: Vec<(String, UInt)>) -> RecentEmojiEventContent {
    let mut entries: Vec<RecentEmoji> = Vec::new();
    let mut positions = HashMap::<String, usize>::new();
    for (emoji, count) in current
        .into_iter()
        .map(|e| (e.emoji, e.total))
        .chain(legacy)
    {
        if let Some(&position) = positions.get(&emoji) {
            let entry = &mut entries[position];
            entry.total = entry.total.max(count);
        } else {
            positions.insert(emoji.clone(), entries.len());
            let mut entry = RecentEmoji::new(emoji);
            entry.total = count;
            entries.push(entry);
        }
    }
    RecentEmojiEventContent::new(entries)
}

fn frequent(content: &RecentEmojiEventContent) -> Vec<String> {
    // Both account events can contain 100 entries. Rank the merged list before truncating.
    let mut ranked: Vec<_> = content.recent_emoji.iter().collect();
    ranked.sort_by_key(|e| Reverse(e.total));
    ranked
        .into_iter()
        .take(24)
        .filter(|e| emojis::get(&e.emoji).is_some())
        .map(|e| e.emoji.clone())
        .collect()
}

pub(super) async fn cached(client: &Client) -> Result<Vec<String>> {
    let account = client.account();
    let current = account
        .account_data::<RecentEmojiEventContent>()
        .await?
        .map(|r| r.deserialize())
        .transpose()?
        .map(|c| c.recent_emoji)
        .unwrap_or_default();
    let legacy = account
        .account_data_raw(LEGACY.into())
        .await?
        .map(|r| r.get_field("recent_emoji"))
        .transpose()?
        .flatten()
        .unwrap_or_default();
    Ok(frequent(&merge(current, legacy)))
}

fn increment(content: &mut RecentEmojiEventContent, emoji: &str) {
    let entries = &mut content.recent_emoji;
    let mut entry = RecentEmoji::new(emoji.into());
    if let Some(position) = entries.iter().position(|e| e.emoji == emoji) {
        entry.total = entries
            .remove(position)
            .total
            .saturating_add(UInt::from(1u8));
    }
    entries.truncate(RecentEmojiEventContent::RECOMMENDED_MAX_LEN - 1);
    entries.insert(0, entry);
}

pub(super) async fn record(client: &Client, emoji: &str) -> Result<Vec<String>> {
    ensure!(emojis::get(emoji).is_some(), "choose a Unicode emoji");
    let account = client.account();
    let mut data: Map<String, Value> = account
        .fetch_account_data(EVENT.into())
        .await?
        .map(|r| r.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default();
    let current: RecentEmojiEventContent = serde_json::from_value(Value::Object(data.clone()))?;
    let legacy = account
        .fetch_account_data(LEGACY.into())
        .await?
        .map(|r| r.get_field("recent_emoji"))
        .transpose()?
        .flatten()
        .unwrap_or_default();
    let mut content = merge(current.recent_emoji, legacy);
    increment(&mut content, emoji);
    data.insert(
        "recent_emoji".into(),
        serde_json::to_value(&content.recent_emoji)?,
    );
    account
        .set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked())
        .await?;
    Ok(frequent(&content))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frequent_and_storage_limits_apply_after_merging() {
        let current = emojis::iter()
            .take(100)
            .map(|emoji| RecentEmoji::new(emoji.as_str().into()))
            .collect();
        let mut history = merge(current, vec![("🚀".into(), UInt::from(7u8))]);
        let displayed = frequent(&history);
        assert_eq!(displayed.len(), 24);
        assert_eq!(displayed[0], "🚀");
        increment(&mut history, "🚀");
        assert_eq!(history.recent_emoji.len(), 100);
        assert_eq!(history.recent_emoji[0].total, UInt::from(8u8));
        assert_eq!(history.recent_emoji[0].emoji, "🚀");
    }
}

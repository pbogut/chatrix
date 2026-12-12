use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{
        UInt,
        events::recent_emoji::{RecentEmoji, RecentEmojiEventContent},
        serde::Raw,
    },
};
use serde_json::{Map, Value, json};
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

#[derive(Default)]
pub(crate) struct History {
    stored: Option<Vec<RecentEmoji>>,
    effective: Vec<RecentEmoji>,
    pub frequent: Vec<String>,
}

impl History {
    fn new(stored: Option<Vec<RecentEmoji>>, legacy: Vec<(String, UInt)>) -> Self {
        let merged = merge(stored.clone().unwrap_or_default(), legacy);
        Self { stored, frequent: frequent(&merged), effective: merged.recent_emoji }
    }

    pub(super) fn setting(&self, guest: bool) -> Value {
        json!({
            "type":"emojiHistory", "scopes":["account"], "default":[],
            "account":self.stored, "effective":self.effective,
            "locked":guest, "lockReason":"Sign in to edit frequently used emoji.",
        })
    }
}

pub(super) async fn cached(client: &Client) -> Result<History> {
    let account = client.account();
    let current = account
        .account_data::<RecentEmojiEventContent>()
        .await?
        .filter(|r| r.get_field::<serde::de::IgnoredAny>("recent_emoji").ok().flatten().is_some())
        .map(|r| r.deserialize())
        .transpose()?
        .map(|c| c.recent_emoji);
    let legacy = account
        .account_data_raw(LEGACY.into())
        .await?
        .map(|r| r.get_field("recent_emoji"))
        .transpose()?
        .flatten()
        .unwrap_or_default();
    Ok(History::new(current, legacy))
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

async fn server_data(client: &Client) -> Result<Map<String, Value>> {
    Ok(client.account()
        .fetch_account_data(EVENT.into())
        .await?
        .map(|r| r.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default())
}

pub(super) async fn replace(client: &Client, value: &str) -> Result<()> {
    let mut data = server_data(client).await?;
    if value.is_empty() {
        data.remove("recent_emoji");
    } else {
        let entries: Vec<RecentEmoji> = serde_json::from_str(value)
            .context("enter an array of emoji and integer totals")?;
        ensure!(entries.len() <= RecentEmojiEventContent::RECOMMENDED_MAX_LEN,
            "enter at most 100 emoji");
        let mut seen = std::collections::HashSet::new();
        for entry in &entries {
            ensure!(emojis::get(&entry.emoji).is_some(), "choose a Unicode emoji");
            ensure!(seen.insert(&entry.emoji), "enter distinct emoji");
        }
        data.insert("recent_emoji".into(), json!(entries));
    }
    client.account().set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked()).await?;
    Ok(())
}

pub(super) async fn record(client: &Client, emoji: &str) -> Result<History> {
    ensure!(emojis::get(emoji).is_some(), "choose a Unicode emoji");
    let account = client.account();
    let legacy: Vec<(String, UInt)> = account
        .fetch_account_data(LEGACY.into())
        .await?
        .map(|r| r.get_field("recent_emoji"))
        .transpose()?
        .flatten()
        .unwrap_or_default();
    let mut data = server_data(client).await?;
    let current: RecentEmojiEventContent = serde_json::from_value(Value::Object(data.clone()))?;
    let mut content = merge(current.recent_emoji, legacy.clone());
    increment(&mut content, emoji);
    data.insert(
        "recent_emoji".into(),
        serde_json::to_value(&content.recent_emoji)?,
    );
    account
        .set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked())
        .await?;
    Ok(History::new(Some(content.recent_emoji), legacy))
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

use anyhow::{Context, Result, ensure};
use matrix_sdk::{Client, Room, ruma::TransactionId};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

use crate::preferences::{AccountPreferences, save_settings, server_settings};

const PREFIX: &str = "element.io.section.";
const DATA: &str = "RoomList.CustomSectionData";
const ORDER: &str = "RoomList.OrderedCustomSections";

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Section {
    tag: String,
    name: String,
    space_id: Option<String>,
}

impl Section {
    fn builtin(tag: &str, name: &str) -> Self {
        Self {
            tag: tag.into(),
            name: name.into(),
            space_id: None,
        }
    }
}

/// Element pins Favourites and Low priority. Chats can move among custom
/// sections and follows them when older clients omit it from the saved order.
pub fn ordered(settings: &Map<String, Value>) -> Vec<Section> {
    let mut sections = vec![Section::builtin("m.favourite", "Favourites")];
    let data = settings.get(DATA).and_then(Value::as_object);
    for tag in settings
        .get(ORDER)
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
    {
        if sections.iter().any(|s| s.tag == tag) {
            continue;
        }
        if tag == "chats" {
            sections.push(Section::builtin(tag, "Chats"));
        } else if tag.starts_with(PREFIX)
            && let Some(value) = data.and_then(|d| d.get(tag))
            && let Ok(mut section) = serde_json::from_value::<Section>(value.clone())
            && section.tag == tag
        {
            section.space_id.get_or_insert_with(|| "home-space".into());
            sections.push(section);
        }
    }
    if !sections.iter().any(|s| s.tag == "chats") {
        sections.push(Section::builtin("chats", "Chats"));
    }
    sections.push(Section::builtin("m.lowpriority", "Low priority"));
    sections
}

pub async fn room_tags(room: &Room) -> anyhow::Result<Vec<String>> {
    Ok(room
        .tags()
        .await?
        .unwrap_or_default()
        .into_keys()
        .filter(|tag| tag.as_ref().starts_with(PREFIX))
        .map(|tag| tag.to_string())
        .collect())
}

/// Read server tags before a move: a previous request can have succeeded
/// before its sync echo, or only some of the old tags may have been removed.
pub async fn move_room(room: &Room, tag: &str) -> Result<()> {
    use matrix_sdk::ruma::{
        api::client::tag::get_tags,
        events::tag::{TagInfo, TagName},
    };
    let client = room.client();
    if tag.starts_with(PREFIX) {
        ensure!(
            ordered(&server_settings(&client).await?)
                .iter()
                .any(|s| s.tag == tag),
            "section no longer exists"
        );
    } else {
        ensure!(
            matches!(tag, "chats" | "m.favourite" | "m.lowpriority"),
            "unknown section"
        );
    }
    let request = get_tags::v3::Request::new(room.own_user_id().into(), room.room_id().into());
    let tags = client.send(request).await?.tags;
    let destination = TagName::from(tag);
    if tag != "chats" && !tags.contains_key(&destination) {
        room.set_tag(destination.clone(), TagInfo::new()).await?;
    }
    for existing in tags.into_keys() {
        if existing != destination
            && (existing.as_ref().starts_with(PREFIX)
                || matches!(existing, TagName::Favorite | TagName::LowPriority))
        {
            room.remove_tag(existing).await?;
        }
    }
    Ok(())
}

pub async fn create(
    client: &Client,
    name: &str,
    space: &str,
) -> Result<(String, AccountPreferences)> {
    ensure!(!name.trim().is_empty(), "enter a section name");
    let tag = format!("{PREFIX}{}", TransactionId::new());
    let mut settings = server_settings(client).await?;
    let sections = settings
        .entry(DATA)
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid custom section data")?;
    sections.insert(
        tag.clone(),
        json!({"tag":tag, "name":name, "spaceId":space}),
    );
    let order = settings
        .entry(ORDER)
        .or_insert_with(|| json!([]))
        .as_array_mut()
        .context("invalid section order")?;
    let index = order
        .iter()
        .position(|id| id == "chats")
        .unwrap_or_else(|| {
            order.push(json!("chats"));
            order.len() - 1
        });
    order.insert(index, json!(tag));
    save_settings(client, &settings).await?;
    Ok((tag, AccountPreferences::from_content(&settings)))
}

pub async fn edit(client: &Client, tag: &str, name: Option<&str>) -> Result<AccountPreferences> {
    ensure!(tag.starts_with(PREFIX), "choose a custom section");
    let mut settings = server_settings(client).await?;
    let sections = settings
        .get_mut(DATA)
        .and_then(Value::as_object_mut)
        .context("section no longer exists")?;
    if let Some(name) = name {
        ensure!(!name.trim().is_empty(), "enter a section name");
        let section = sections
            .get_mut(tag)
            .and_then(Value::as_object_mut)
            .context("section no longer exists")?;
        section.insert("name".into(), json!(name));
    } else {
        sections.remove(tag);
        if let Some(order) = settings.get_mut(ORDER) {
            order
                .as_array_mut()
                .context("invalid section order")?
                .retain(|entry| entry != tag);
        }
    }
    save_settings(client, &settings).await?;
    Ok(AccountPreferences::from_content(&settings))
}

pub async fn dismiss_announcement(client: &Client) -> Result<AccountPreferences> {
    let mut settings = server_settings(client).await?;
    let announcements = settings.entry("releaseAnnouncementData").or_insert_with(|| json!({}))
        .as_object_mut().context("invalid announcement settings")?;
    announcements.insert("room_list_section".into(), Value::Bool(true));
    save_settings(client, &settings).await?;
    Ok(AccountPreferences::from_content(&settings))
}

pub async fn reorder(client: &Client, source: &str, target: &str) -> Result<AccountPreferences> {
    let mut settings = server_settings(client).await?;
    let mut order: Vec<_> = ordered(&settings)
        .into_iter()
        .filter(|section| section.tag == "chats" || section.space_id.is_some())
        .map(|section| section.tag)
        .collect();
    let index = |tag: &str| {
        order
            .iter()
            .position(|s| s == tag)
            .context("section cannot be moved")
    };
    let from = index(source)?;
    let to = index(target)?;
    if from != to {
        let tag = order.remove(from);
        order.insert(to, tag);
        settings.insert(ORDER.into(), json!(order));
        save_settings(client, &settings).await?;
    }
    Ok(AccountPreferences::from_content(&settings))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn legacy_order_keeps_chats_and_skips_stale_tags() {
        let tag = "element.io.section.work";
        let settings = json!({
            DATA: { tag: {"tag": tag, "name": "Work"} },
            ORDER: [tag, "element.io.section.removed", tag, "m.lowpriority"]
        });
        let sections = ordered(settings.as_object().unwrap());
        assert_eq!(
            sections.iter().map(|s| s.tag.as_str()).collect::<Vec<_>>(),
            ["m.favourite", tag, "chats", "m.lowpriority"]
        );
        assert_eq!(sections[1].space_id.as_deref(), Some("home-space"));
    }
}

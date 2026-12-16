use anyhow::{Context, Result, ensure};
use matrix_sdk::{Room, ruma::TransactionId};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

use crate::preferences::server_settings;

const PREFIX: &str = "element.io.section.";
pub const DATA: &str = "RoomList.CustomSectionData";
pub const ORDER: &str = "RoomList.OrderedCustomSections";

#[derive(Clone, Default, Deserialize, Serialize)]
pub struct Settings {
    #[serde(
        rename = "RoomList.CustomSectionData",
        skip_serializing_if = "Option::is_none"
    )]
    data: Option<Value>,
    #[serde(
        rename = "RoomList.OrderedCustomSections",
        skip_serializing_if = "Option::is_none"
    )]
    order: Option<Value>,
}

impl Settings {
    pub fn from_content(content: &Map<String, Value>) -> Self {
        Self {
            data: content.get(DATA).filter(|v| v.is_object()).cloned(),
            order: content.get(ORDER).filter(|v| v.is_array()).cloned(),
        }
    }

    pub fn local(&self) -> bool {
        self.data.is_some() || self.order.is_some()
    }

    pub fn content(&self) -> Map<String, Value> {
        [(DATA, &self.data), (ORDER, &self.order)]
            .into_iter()
            .filter_map(|(key, value)| Some((key.into(), value.clone()?)))
            .collect()
    }

    pub fn set(&mut self, key: &str, value: Option<Value>) {
        match key {
            DATA => self.data = value,
            ORDER => self.order = value,
            _ => unreachable!(),
        }
    }

    pub fn add_settings(&self, settings: &mut Value, account: &Self, defaults: &Self, guest: bool) {
        for (key, kind, device, synced, config, default) in [
            (
                DATA,
                "sectionData",
                &self.data,
                &account.data,
                &defaults.data,
                json!({}),
            ),
            (
                ORDER,
                "sectionOrder",
                &self.order,
                &account.order,
                &defaults.order,
                json!([]),
            ),
        ] {
            settings[key] = json!({
                "type":kind, "scopes":["device","account","config"], "default":default,
                "device":device, "account":synced, "config":config,
                "effective":device.as_ref().or(synced.as_ref()).or(config.as_ref()).unwrap_or(&default),
                "locked":guest, "lockReason":"Sign in to edit custom sections.",
            });
        }
    }

    pub fn ordered(&self, account: &Self, defaults: &Self) -> Vec<Section> {
        ordered(
            self.data
                .as_ref()
                .or(account.data.as_ref())
                .or(defaults.data.as_ref()),
            self.order
                .as_ref()
                .or(account.order.as_ref())
                .or(defaults.order.as_ref()),
        )
    }

    pub fn for_edit(&self, account: &Map<String, Value>, defaults: &Self) -> Map<String, Value> {
        let mut settings = Map::new();
        for (key, device, config) in [
            (DATA, &self.data, &defaults.data),
            (ORDER, &self.order, &defaults.order),
        ] {
            if let Some(value) = device.as_ref().or(account.get(key)).or(config.as_ref()) {
                settings.insert(key.into(), value.clone());
            }
        }
        settings
    }
}

pub fn parse(key: &str, value: &str) -> Result<Option<Value>> {
    if value.is_empty() {
        return Ok(None);
    }
    let value: Value = serde_json::from_str(value)?;
    let custom = |tag: &str| {
        tag.strip_prefix(PREFIX)
            .is_some_and(|id| !id.trim().is_empty())
    };
    if key == DATA {
        for (tag, entry) in value.as_object().context("enter a section map")? {
            ensure!(
                custom(tag)
                    && entry["tag"] == *tag
                    && entry["name"].as_str().is_some_and(|s| !s.trim().is_empty())
                    && entry.get("spaceId").is_none_or(Value::is_string),
                "each section needs a matching tag, a name and an optional spaceId"
            );
        }
    } else {
        let mut seen = std::collections::HashSet::new();
        for entry in value.as_array().context("enter a section order")? {
            let tag = entry.as_str().context("enter section tags")?;
            ensure!(
                tag == "chats" || custom(tag),
                "only custom sections and chats can move"
            );
            ensure!(seen.insert(tag), "duplicate section tag");
        }
    }
    Ok(Some(value))
}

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
fn ordered(data: Option<&Value>, order: Option<&Value>) -> Vec<Section> {
    let mut sections = vec![Section::builtin("m.favourite", "Favourites")];
    let data = data.and_then(Value::as_object);
    for tag in order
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

// Invites carry stripped state in /sync, without m.tag room account data.
// Cache the last reviewed tags so startup doesn't need a request per invite.
#[derive(Clone, Default, PartialEq, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct InvitationTags {
    favourite: bool,
    low_priority: bool,
    section_tags: Vec<String>,
}

impl InvitationTags {
    fn key(room: &Room) -> String {
        format!("chatrix.invitationTags.{}", room.room_id())
    }

    pub async fn cached(room: &Room) -> Result<Self> {
        let value = room.client().state_store().get_custom_value(Self::key(room).as_bytes()).await?;
        Ok(value.map(|v| serde_json::from_slice(&v)).transpose()?.unwrap_or_default())
    }

    pub async fn refresh(room: &Room) -> Result<Self> {
        use matrix_sdk::ruma::{api::client::tag::get_tags, events::tag::TagName};
        let client = room.client();
        let request = get_tags::v3::Request::new(room.own_user_id().into(), room.room_id().into());
        let tags = client.send(request).await?.tags;
        let current = Self {
            favourite: tags.contains_key(&TagName::Favorite),
            low_priority: tags.contains_key(&TagName::LowPriority),
            section_tags: tags.into_keys().filter(|t| t.as_ref().starts_with(PREFIX)).map(|t| t.to_string()).collect(),
        };
        client.state_store().set_custom_value_no_read(Self::key(room).as_bytes(), serde_json::to_vec(&current)?).await?;
        Ok(current)
    }
}

pub enum TagChange {
    Move(String),
    Favourite(bool),
    LowPriority(bool),
}

/// Read server tags before a move: a previous request can have succeeded
/// before its sync echo, or only some of the old tags may have been removed.
pub async fn change_tag(
    room: &Room,
    change: TagChange,
    device: &Settings,
    defaults: &Settings,
) -> Result<()> {
    use matrix_sdk::ruma::{
        api::client::tag::get_tags,
        events::tag::{TagInfo, TagName},
    };
    let client = room.client();
    // Priority temporarily takes precedence over a custom section. Only
    // an explicit move (including a drag) replaces section membership.
    let moving = matches!(change, TagChange::Move(_));
    let (tag, enabled) = match &change {
        TagChange::Move(tag) => (tag.as_str(), true),
        TagChange::Favourite(enabled) => ("m.favourite", *enabled),
        TagChange::LowPriority(enabled) => ("m.lowpriority", *enabled),
    };
    if !enabled {
        room.remove_tag(TagName::from(tag)).await?;
        return Ok(());
    }
    if tag.starts_with(PREFIX) {
        ensure!(
            device
                .ordered(
                    &Settings::from_content(&server_settings(&client).await?),
                    defaults
                )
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
            && ((moving && existing.as_ref().starts_with(PREFIX))
                || matches!(existing, TagName::Favorite | TagName::LowPriority))
        {
            room.remove_tag(existing).await?;
        }
    }
    Ok(())
}

pub fn create(settings: &mut Map<String, Value>, name: &str, space: &str) -> Result<String> {
    ensure!(!name.trim().is_empty(), "enter a section name");
    let tag = format!("{PREFIX}{}", TransactionId::new());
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
    Ok(tag)
}

pub fn edit(settings: &mut Map<String, Value>, tag: &str, name: Option<&str>) -> Result<()> {
    ensure!(tag.starts_with(PREFIX), "choose a custom section");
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
    Ok(())
}

pub fn reorder(settings: &mut Map<String, Value>, source: &str, target: &str) -> Result<()> {
    let mut order: Vec<_> = ordered(settings.get(DATA), settings.get(ORDER))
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
    }
    Ok(())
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
        let sections = ordered(settings.get(DATA), settings.get(ORDER));
        assert_eq!(
            sections.iter().map(|s| s.tag.as_str()).collect::<Vec<_>>(),
            ["m.favourite", tag, "chats", "m.lowpriority"]
        );
        assert_eq!(sections[1].space_id.as_deref(), Some("home-space"));
    }
}

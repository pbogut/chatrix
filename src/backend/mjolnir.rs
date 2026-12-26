use super::{Actor, Row, State};
use crate::preferences::{PERSONAL_POLICY_ROOM, POLICY_ROOMS, save_settings, server_settings};
use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::{RoomOrAliasId, api::client::room::create_room};
use matrix_sdk::{
    Client, RoomState, deserialized_responses::RawAnySyncOrStrippedState, ruma::RoomId,
};
use serde::Serialize;
use serde_json::{Value, json};
use std::{
    borrow::Cow,
    collections::{BTreeMap, BTreeSet},
};
use wildmatch::WildMatch;

const REVEALS: &[u8] = b"chatrix.mjolnir.reveals";
const PENDING_LIST: &[u8] = b"chatrix.mjolnir.pendingPersonalRoom";
pub(super) type Reveals = BTreeMap<String, BTreeSet<String>>;

pub(super) async fn reveals(client: &Client) -> Result<Reveals> {
    Ok(client
        .state_store()
        .get_custom_value(REVEALS)
        .await?
        .map(|v| serde_json::from_slice(&v))
        .transpose()?
        .unwrap_or_default())
}

impl State {
    pub fn hidden_by_policy(&self, room: &str, sender: &str, event: Option<&str>) -> bool {
        self.mjolnir_enabled()
            && self.policy_lists.matches(sender)
            && !self
                .policy_reveals
                .get(room)
                .is_some_and(|seen| event.is_some_and(|id| seen.contains(id)))
    }

    pub fn display_row<'a>(&self, row: &'a Row) -> Cow<'a, Row> {
        self.display_row_in(&self.selection.room, row)
    }

    pub(super) fn hidden_preview_sender(&self, room: &str, sender: &str) -> bool {
        self.ignored_users.iter().any(|id| id == sender) || self.hidden_by_policy(room, sender, None)
    }

    pub fn display_row_in<'a>(&self, room: &str, row: &'a Row) -> Cow<'a, Row> {
        // A moderator can end another person's poll. Neither event grants
        // permission to reveal the other sender's hidden content.
        if row.poll_end.is_some()
            && (self.ignored_users.contains(&row.sender)
                || self.hidden_by_policy(room, &row.sender, row.event_id.as_deref())
                || !self.rows.iter().any(|root| root.event_id == row.related_event
                    && root.poll.is_some() && !self.ignored_users.contains(&root.sender)
                    && !self.hidden_by_policy(room, &root.sender, root.event_id.as_deref())))
        {
            return Cow::Owned(Row {
                id: row.id.clone(),
                body: "Poll unavailable".into(),
                ..Default::default()
            });
        }
        if (row.message || row.poll.is_some() || matches!(row.notice, super::timeline_filter::Notice::HiddenEvent))
            && self.hidden_by_policy(room, &row.sender, row.event_id.as_deref())
        {
            return Cow::Owned(Row {
                id: row.id.clone(),
                event_id: row.event_id.clone(),
                sender: row.sender.clone(),
                name: row.name.clone(),
                timestamp: row.timestamp,
                thread_root: row.thread_root.clone(),
                own: row.own,
                hidden_by_policy: true,
                body: "Message hidden by a moderation rule".into(),
                ..Default::default()
            });
        }
        if self.ignored_users.is_empty() && !self.mjolnir_enabled() {
            return Cow::Borrowed(row);
        }
        // Revealing the root does not reveal other people's replies or reactions.
        let hidden = |id: &String| self.hidden_preview_sender(room, id);
        let mut visible = Cow::Borrowed(row);
        if let Some(summary) = &row.thread_summary
            && summary.latest.as_ref().is_some_and(|r| hidden(&r.sender))
        {
            visible.to_mut().thread_summary = Some(super::threads::RootSummary { count: summary.count, latest: None });
        }
        if !row.reaction_groups.iter().any(|g| g.senders.iter().any(hidden)) {
            return visible;
        }
        let mut visible = visible.into_owned();
        visible.reaction_groups.retain_mut(|group| {
            group.senders.retain(|id| !hidden(id));
            !group.senders.is_empty()
        });
        visible.reactions = visible.reaction_groups.iter()
            .map(|group| (group.key.clone(), group.senders.len())).collect();
        if hidden(&self.user) {
            visible.own_reactions.clear();
        }
        Cow::Owned(visible)
    }
}

impl Actor {
    pub(super) async fn edit_personal_rule(&self, value: String, add: bool) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().mjolnir_enabled(),
            "moderation lists are disabled"
        );
        let client = &self.account.as_ref().context("sign in first")?.client;
        let value = value.trim();
        ensure!(!value.is_empty(), "enter a Matrix user or server pattern");
        if add {
            let room = personal_room(client).await?;
            let kind = if value.starts_with('@') {
                "user"
            } else {
                "server"
            };
            room.send_state_event_raw(
                &format!("m.policy.rule.{kind}"),
                &format!("rule:{value}"),
                json!({"entity":value,"reason":"Ignored/Blocked","recommendation":"m.ban"}),
            )
            .await?;
        } else {
            let settings = server_settings(client).await?;
            let id = settings
                .get(PERSONAL_POLICY_ROOM)
                .and_then(Value::as_str)
                .context("no personal list")?;
            let (event_type, key) = {
                let state = self.handle.state.read().unwrap();
                let rule = state
                    .policy_lists
                    .0
                    .iter()
                    .find(|l| l.personal && l.id == id)
                    .and_then(|l| l.rules.iter().find(|r| r.event == value))
                    .context("rule is no longer in your personal list")?;
                (rule.event_type.clone(), rule.key.clone())
            };
            let room = client
                .get_room(&RoomId::parse(id)?)
                .context("personal list room not found")?;
            room.send_state_event_raw(&event_type, &key, json!({}))
                .await?;
        }
        Ok(())
    }

    pub(super) async fn subscribe_policy(&self, address: String, subscribe: bool) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().mjolnir_enabled(),
            "moderation lists are disabled"
        );
        let client = &self.account.as_ref().context("sign in first")?.client;
        let id = if subscribe {
            client
                .join_room_by_id_or_alias(&RoomOrAliasId::parse(address.trim())?, &[])
                .await?
                .room_id()
                .to_owned()
        } else {
            RoomId::parse(address)?
        };
        let mut settings = server_settings(client).await?;
        let lists = settings
            .entry(POLICY_ROOMS)
            .or_insert_with(|| json!([]))
            .as_array_mut()
            .context("invalid moderation subscriptions")?;
        if subscribe {
            if lists.iter().any(|v| v.as_str() == Some(id.as_str())) {
                return Ok(());
            }
            lists.push(json!(&id));
        } else {
            let old_len = lists.len();
            lists.retain(|v| v.as_str() != Some(id.as_str()));
            ensure!(old_len != lists.len(), "this list is not subscribed");
            ensure!(
                settings.get(PERSONAL_POLICY_ROOM).and_then(Value::as_str) != Some(id.as_str()),
                "this is your personal list"
            );
            if let Some(room) = client
                .get_room(&id)
                .filter(|r| r.state() == RoomState::Joined)
            {
                room.leave().await?;
            }
        }
        save_settings(client, &settings).await
    }

    pub(super) async fn reveal_message(&self, room: String, event: String) -> Result<()> {
        {
            let s = self.handle.state.read().unwrap();
            ensure!(
                s.selection.room == room
                    && s.rows
                        .iter()
                        .chain(s.loaded_pins())
                        .chain(s.conversation.iter().flat_map(|c| &c.rows))
                        .any(|r| r.event_id.as_ref() == Some(&event)
                            && s.hidden_by_policy(&room, &r.sender, Some(&event))),
                "choose a hidden message"
            );
        }
        let client = &self.account.as_ref().context("sign in first")?.client;
        let mut shown = reveals(client).await?;
        shown.entry(room).or_default().insert(event);
        client
            .state_store()
            .set_custom_value_no_read(REVEALS, serde_json::to_vec(&shown)?)
            .await?;
        self.handle.edit(|s| s.policy_reveals = shown);
        Ok(())
    }
}

#[derive(Serialize)]
pub(super) struct Rule {
    pub kind: &'static str,
    pub entity: String,
    pub reason: String,
    event: String,
    #[serde(skip)]
    key: String,
    #[serde(skip)]
    event_type: String,
    #[serde(skip)]
    matcher: WildMatch,
}

#[derive(Serialize)]
pub(super) struct List {
    id: String,
    name: String,
    personal: bool,
    #[serde(skip)]
    subscribed: bool,
    rules: Vec<Rule>,
}

#[derive(Default, Serialize)]
pub struct Lists(Vec<List>);

async fn personal_room(client: &Client) -> Result<matrix_sdk::Room> {
    let mut settings = server_settings(client).await?;
    let store = client.state_store();
    let id = if let Some(id) = settings.get(PERSONAL_POLICY_ROOM).and_then(Value::as_str) {
        RoomId::parse(id)?
    } else if let Some(pending) = store.get_custom_value(PENDING_LIST).await? {
        RoomId::parse(std::str::from_utf8(&pending)?)?
    } else {
        let mut request = create_room::v3::Request::new();
        request.name = Some("My Ban List".into());
        request.topic = Some("Your personal list of ignored users and servers. Stay in this room to apply its rules.".into());
        request.preset = Some(create_room::v3::RoomPreset::PrivateChat);
        let room = client.create_room(request).await?;
        // Retrying a failed account-data write must reuse the room we just created.
        store
            .set_custom_value_no_read(PENDING_LIST, room.room_id().as_bytes().to_vec())
            .await?;
        settings = server_settings(client).await?;
        match settings.get(PERSONAL_POLICY_ROOM).and_then(Value::as_str) {
            Some(id) => RoomId::parse(id)?,
            None => room.room_id().to_owned(),
        }
    };
    let room = client
        .get_room(&id)
        .filter(|r| r.state() == RoomState::Joined)
        .context("join your personal list room before editing its rules")?;
    let registered =
        settings.get(PERSONAL_POLICY_ROOM).and_then(Value::as_str) == Some(id.as_str());
    if !registered {
        let lists = settings
            .entry(POLICY_ROOMS)
            .or_insert_with(|| json!([]))
            .as_array_mut()
            .context("invalid moderation subscriptions")?;
        if !lists.contains(&json!(id)) {
            lists.insert(0, json!(id));
        }
        settings.insert(PERSONAL_POLICY_ROOM.into(), json!(id));
        save_settings(client, &settings).await?;
    }
    store.remove_custom_value(PENDING_LIST).await?;
    Ok(room)
}

impl Lists {
    pub(super) async fn read(
        client: &Client,
        ids: &[matrix_sdk::ruma::OwnedRoomId],
        personal: Option<&RoomId>,
    ) -> Result<Self> {
        let mut lists = Vec::new();
        // A personal list remains editable after the subscriptions are reset.
        let extra = personal.filter(|id| !ids.iter().any(|entry| &**entry == *id));
        for id in ids.iter().map(|id| &**id).chain(extra) {
            let room = client.get_room(id).filter(|r| r.state() == RoomState::Joined);
            let is_personal = personal == Some(id);
            let subscribed = extra != Some(id);
            let id = id.to_string();
            let Some(room) = room else {
                lists.push(List {
                    name: id.clone(),
                    id,
                    personal: is_personal,
                    subscribed,
                    rules: Vec::new(),
                });
                continue;
            };
            let mut rules = Vec::new();
            for kind in ["user", "server"] {
                for prefix in ["m.policy.rule", "m.room.rule", "org.matrix.mjolnir.rule"] {
                    for event in room
                        .get_state_events(format!("{prefix}.{kind}").into())
                        .await?
                    {
                        let RawAnySyncOrStrippedState::Sync(event) = event else {
                            continue;
                        };
                        let Some(key) = event
                            .get_field::<String>("state_key")?
                            .filter(|key| !key.is_empty())
                        else {
                            continue;
                        };
                        let Some(event_id) = event.get_field::<String>("event_id")? else {
                            continue;
                        };
                        let Some(content) = event.get_field::<Value>("content")? else {
                            continue;
                        };
                        let (Some(entity), Some(reason)) =
                            (content["entity"].as_str(), content["reason"].as_str())
                        else {
                            continue;
                        };
                        if entity.is_empty()
                            || reason.is_empty()
                            || !matches!(
                                content["recommendation"].as_str(),
                                Some("m.ban" | "org.matrix.mjolnir.ban")
                            )
                        {
                            continue;
                        }
                        rules.push(Rule {
                            kind,
                            event: event_id,
                            event_type: format!("{prefix}.{kind}"),
                            key,
                            matcher: WildMatch::new(entity),
                            entity: entity.into(),
                            reason: reason.into(),
                        });
                    }
                }
            }
            lists.push(List {
                personal: is_personal,
                subscribed,
                id,
                name: room.display_name().await?.to_string(),
                rules,
            });
        }
        Ok(Self(lists))
    }

    pub fn matches(&self, sender: &str) -> bool {
        let Some((_, server)) = sender.split_once(':') else {
            return false;
        };
        self.0.iter().filter(|l| l.subscribed).flat_map(|l| &l.rules).any(|rule| {
            rule.matcher.matches(if rule.kind == "server" {
                server
            } else {
                sender
            })
        })
    }
}

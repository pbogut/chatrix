use super::{Actor, Row, State};
use crate::preferences::{save_settings, server_settings};
use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::RoomOrAliasId;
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
        if !(row.message || row.poll.is_some())
            || !self.hidden_by_policy(&self.selection.room, &row.sender, row.event_id.as_deref())
        {
            return Cow::Borrowed(row);
        }
        Cow::Owned(Row {
            id: row.id.clone(),
            event_id: row.event_id.clone(),
            sender: row.sender.clone(),
            name: row.name.clone(),
            timestamp: row.timestamp,
            hidden_by_policy: true,
            body: "Message hidden by a moderation rule".into(),
            ..Default::default()
        })
    }
}

impl Actor {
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
            .entry("mjolnirRooms")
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
                settings.get("mjolnirPersonalRoom").and_then(Value::as_str) != Some(id.as_str()),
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
                        .chain(&s.pinned_rows)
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
    #[serde(skip)]
    matcher: WildMatch,
}

#[derive(Serialize)]
pub(super) struct List {
    id: String,
    name: String,
    personal: bool,
    rules: Vec<Rule>,
}

#[derive(Default, Serialize)]
pub struct Lists(Vec<List>);

impl Lists {
    pub(super) async fn read(client: &Client) -> Result<Self> {
        let data = client
            .account()
            .account_data_raw(crate::preferences::EVENT.into())
            .await?;
        let Some(data) = data else {
            return Ok(Self::default());
        };
        let ids = data
            .get_field::<Vec<String>>("mjolnirRooms")?
            .unwrap_or_default();
        let personal = data.get_field::<String>("mjolnirPersonalRoom")?;
        let mut lists = Vec::new();
        for id in ids {
            let room = RoomId::parse(&id)
                .ok()
                .and_then(|id| client.get_room(&id))
                .filter(|r| r.state() == RoomState::Joined);
            let is_personal = personal.as_deref() == Some(&id);
            let Some(room) = room else {
                lists.push(List {
                    name: id.clone(),
                    id,
                    personal: is_personal,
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
                        if event
                            .get_field::<String>("state_key")?
                            .is_none_or(|key| key.is_empty())
                        {
                            continue;
                        }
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
                            matcher: WildMatch::new(entity),
                            entity: entity.into(),
                            reason: reason.into(),
                        });
                    }
                }
            }
            lists.push(List {
                personal: is_personal,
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
        self.0.iter().flat_map(|l| &l.rules).any(|rule| {
            rule.matcher.matches(if rule.kind == "server" {
                server
            } else {
                sender
            })
        })
    }
}

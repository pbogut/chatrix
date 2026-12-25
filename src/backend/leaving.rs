use super::Actor;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{RoomState, ruma::RoomId};
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

// Element matches lookalikes and ignores whitespace, accents and invisible marks.
// Only the search keys are folded. Membership changes use the original room IDs.
pub(crate) fn leave_search_key(text: &str) -> String {
    unicode_security::skeleton(&text.to_lowercase())
        .filter(|&ch| {
            !ch.is_whitespace()
                && !matches!(
                    ch,
                    '\u{0300}'..='\u{036f}' | '\u{061c}' | '\u{2000}'..='\u{200f}'
                        | '\u{202a}'..='\u{202f}' | '\u{2062}' | '\u{2063}' | '\u{2800}' | '\u{feff}'
                )
        })
        .flat_map(char::to_lowercase)
        .collect()
}

impl Actor {
    pub(super) async fn leave_from_settings(
        &mut self,
        id: String,
        selected: Option<Vec<String>>,
    ) -> Result<Value> {
        let account = self.account.clone().context("sign in first")?;
        let client = &account.client;
        let root = client
            .get_room(&RoomId::parse(&id)?)
            .context("room not found")?;
        ensure!(root.state() == RoomState::Joined, "you have already left");
        // Visit children before their parents. If leaving fails partway, any
        // unfinished subtree remains reachable for another attempt.
        let descendants = {
            let state = self.handle.state.read().unwrap();
            let rooms: HashMap<_, _> = state.rooms.iter().map(|r| (r.id.as_str(), r)).collect();
            let mut seen = HashSet::new();
            let mut pending = vec![(id.as_str(), false)];
            let mut result = Vec::new();
            while let Some((current, visited)) = pending.pop() {
                let Some(room) = rooms.get(current) else {
                    continue;
                };
                if visited {
                    if current != id {
                        result.push((room.id.clone(), room.name.clone()));
                    }
                } else if seen.insert(current) {
                    pending.push((current, true));
                    pending.extend(room.children.iter().map(|child| (child.as_str(), false)));
                }
            }
            result
        };
        if let Some(selected) = selected {
            let available: HashSet<_> = descendants.iter().map(|(id, _)| id).collect();
            for id in &selected {
                ensure!(
                    available.contains(id)
                        || client
                            .get_room(&RoomId::parse(id)?)
                            .is_none_or(|r| r.state() != RoomState::Joined),
                    "space contents changed; reopen the leave dialog"
                );
            }
            let selected: HashSet<_> = selected.into_iter().collect();
            for (id, name) in descendants {
                if selected.contains(&id)
                    && let Some(room) = client.get_room(&RoomId::parse(id)?)
                    && room.state() == RoomState::Joined
                {
                    room.leave()
                        .await
                        .with_context(|| format!("could not leave {name}"))?;
                }
            }
            root.leave().await?;
            self.synced(true).await?;
            self.save_selection()?;
            return Ok(Value::Null);
        }
        let mut children = Vec::new();
        let mut only_admin = HashSet::new();
        for (id, name) in descendants
            .into_iter()
            .chain(std::iter::once((id, String::new())))
        {
            let Some(room) = client.get_room(&RoomId::parse(&id)?) else {
                continue;
            };
            let power = room.power_levels_or_default().await;
            let own = room.own_user_id();
            if room
                .joined_user_ids()
                .await?
                .iter()
                .all(|u| u == own || power.for_user(u) < power.for_user(own))
            {
                only_admin.insert(id.clone());
            }
            if room.room_id() != root.room_id() {
                let mut keys = vec![leave_search_key(&name)];
                for alias in room.canonical_alias().into_iter().chain(room.alt_aliases()) {
                    keys.push(leave_search_key(alias.as_str()));
                }
                children.push(json!({"id":id, "name":name, "searchKeys":keys}));
            }
        }
        Ok(
            json!({"id":root.room_id(),"name":root.display_name().await?.to_string(),"public":root.is_public()==Some(true),
            "children":children,"onlyAdmin":only_admin}),
        )
    }
}

#[test]
fn leave_search_matches_accents_spacing_and_lookalikes() {
    assert_eq!(
        leave_search_key(" Pr\u{043e}ject\u{200b} Café "),
        leave_search_key("projectcafe")
    );
    assert_ne!(
        leave_search_key("#green-house"),
        leave_search_key("#greenhouse")
    );
}

use anyhow::{Result, ensure};
use matrix_sdk::{
    Room, RoomState,
    deserialized_responses::RawAnySyncOrStrippedState,
    reqwest::Url,
    ruma::{OwnedMxcUri, OwnedUserId},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;

#[derive(Deserialize)]
struct Endpoint {
    id: String,
    displayname: Option<String>,
    external_url: Option<String>,
    avatar_url: Option<OwnedMxcUri>,
}

impl Endpoint {
    fn display(&self) -> Value {
        let url = self
            .external_url
            .as_deref()
            .and_then(|s| Url::parse(s).ok())
            .filter(|u| matches!(u.scheme(), "https" | "http") && u.has_host());
        json!({"name":self.displayname.as_deref().filter(|n| !n.is_empty()).unwrap_or(&self.id), "url":url.as_ref().map(Url::as_str)})
    }
}

#[derive(Deserialize)]
struct Content {
    protocol: Endpoint,
    channel: Endpoint,
    network: Option<Endpoint>,
    bridgebot: Option<OwnedUserId>,
    creator: Option<OwnedUserId>,
}

pub(super) async fn cards(room: &Room, media: &crate::media::Media) -> Result<Value> {
    ensure!(
        !room.is_space() && room.state() == RoomState::Joined,
        "choose a joined chat room"
    );
    let mut cards = BTreeMap::new();
    for kind in ["uk.half-shot.bridge", "m.bridge"] {
        for raw in room.get_state_events(kind.into()).await? {
            let RawAnySyncOrStrippedState::Sync(raw) = raw else {
                continue;
            };
            let Ok(Some(info)) = raw.get_field::<Content>("content") else {
                continue;
            };
            if info.channel.id.is_empty() || info.protocol.id.is_empty() {
                continue;
            }
            let Some(key) = raw.get_field::<String>("state_key")? else {
                continue;
            };
            let card = json!({
                "key":key,
                "protocol":info.protocol.display()["name"],
                "avatar":media.avatar(info.protocol.avatar_url.filter(|u| u.validate().is_ok())),
                "channel":info.channel.display(), "network":info.network.as_ref().map(Endpoint::display),
                "manager":info.bridgebot.or(raw.get_field::<OwnedUserId>("sender")?), "creator":info.creator
            });
            cards.insert(key, card);
        }
    }
    Ok(json!(cards.into_values().collect::<Vec<_>>()))
}

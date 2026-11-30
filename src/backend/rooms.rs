use super::Actor;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    RoomState,
    ruma::{
        RoomId, RoomOrAliasId,
        api::client::{
            directory::get_public_rooms_filtered,
            room::{Visibility, create_room},
        },
        events::{InitialStateEvent, room::encryption::RoomEncryptionEventContent},
    },
};
use serde::Serialize;
use serde_json::{Value, json};

#[derive(Clone, Default, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Activity {
    unread: u64,
    mentions: u64,
    marked_unread: bool,
    favourite: bool,
    low_priority: bool,
    timestamp: u64,
    preview: String,
}

impl Activity {
    pub(super) fn read(room: &matrix_sdk::Room) -> Self {
        use matrix_sdk::latest_events::LatestEventValue::*;
        let latest = room.latest_event();
        let timestamp = latest.timestamp().map_or(0, |ts| ts.0.into());
        let preview = match latest {
            Remote(event) => {
                let raw = event.raw();
                let kind = raw
                    .get_field::<String>("type")
                    .ok()
                    .flatten()
                    .unwrap_or_default();
                let content = raw
                    .get_field::<Value>("content")
                    .ok()
                    .flatten()
                    .unwrap_or_default();
                match kind.as_str() {
                    "m.room.message" => content["body"].as_str().unwrap_or("Message").to_owned(),
                    "m.room.encrypted" => "Encrypted message".into(),
                    _ => String::new(),
                }
            }
            LocalCannotBeSent(value) | LocalHasBeenSent { value, .. } | LocalIsSending(value) => {
                value
                    .content
                    .raw()
                    .0
                    .get_field::<String>("body")
                    .ok()
                    .flatten()
                    .unwrap_or_default()
            }
            _ => String::new(),
        };
        Self {
            unread: room.num_unread_messages(),
            mentions: room.num_unread_mentions(),
            marked_unread: room.is_marked_unread(),
            favourite: room.is_favourite(),
            low_priority: room.is_low_priority(),
            timestamp,
            preview: preview
                .chars()
                .take(160)
                .map(|c| if c.is_whitespace() { ' ' } else { c })
                .collect(),
        }
    }
}

#[derive(Clone, PartialEq, Serialize)]
pub struct OtherRoom {
    pub id: String,
    pub name: String,
    pub avatar: Option<String>,
    pub membership: &'static str,
}

pub enum RoomAction {
    Favourite(String, bool),
    LowPriority(String, bool),
    MarkUnread(String, bool),
    Create {
        name: String,
        public: bool,
        encrypted: bool,
    },
    Directory {
        query: String,
        next: String,
    },
    Join(String),
    Knock(String, String),
    Leave(String),
    Forget(String),
}

impl Actor {
    pub(super) async fn other_rooms(&self) -> Result<Vec<OtherRoom>> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let mut rooms = Vec::new();
        for room in client.rooms() {
            let membership = match room.state() {
                RoomState::Invited => "invited",
                RoomState::Knocked => "knocked",
                RoomState::Left | RoomState::Banned => "left",
                _ => continue,
            };
            rooms.push(OtherRoom {
                id: room.room_id().to_string(),
                name: room.display_name().await?.to_string(),
                avatar: self.handle.media.avatar(room.avatar_url()),
                membership,
            });
        }
        rooms.sort_by(|a, b| a.name.cmp(&b.name).then(a.id.cmp(&b.id)));
        Ok(rooms)
    }

    pub(super) async fn manage_room(&mut self, action: RoomAction) -> Result<Value> {
        let account = self.account.clone().context("sign in first")?;
        let client = &account.client;
        match action {
            RoomAction::Favourite(id, value) => {
                client
                    .get_room(&RoomId::parse(id)?)
                    .context("room not found")?
                    .set_is_favourite(value, None)
                    .await?;
            }
            RoomAction::LowPriority(id, value) => {
                client
                    .get_room(&RoomId::parse(id)?)
                    .context("room not found")?
                    .set_is_low_priority(value, None)
                    .await?;
            }
            RoomAction::MarkUnread(id, value) => {
                let room = client
                    .get_room(&RoomId::parse(id)?)
                    .context("room not found")?;
                if !value && let Some(event) = room.latest_event().event_id() {
                    room.send_multiple_receipts(
                        matrix_sdk::room::Receipts::new()
                            .fully_read_marker(event.clone())
                            .private_read_receipt(event),
                    )
                    .await?;
                }
                room.set_unread_flag(value).await?;
            }
            RoomAction::Create {
                name,
                public,
                encrypted,
            } => {
                ensure!(!name.trim().is_empty(), "enter a room name");
                let mut request = create_room::v3::Request::new();
                request.name = Some(name.trim().to_owned());
                request.preset = Some(if public {
                    create_room::v3::RoomPreset::PublicChat
                } else {
                    create_room::v3::RoomPreset::PrivateChat
                });
                if public {
                    request.visibility = Visibility::Public;
                }
                if encrypted {
                    request.initial_state.push(
                        InitialStateEvent::with_empty_state_key(
                            RoomEncryptionEventContent::with_recommended_defaults(),
                        )
                        .to_raw_any(),
                    );
                }
                let room = client.create_room(request).await?;
                self.open_joined(&room).await?;
                return Ok(json!(room.room_id()));
            }
            RoomAction::Directory { query, next } => {
                let mut request = get_public_rooms_filtered::v3::Request::new();
                request.filter.generic_search_term =
                    Some(query.trim().to_owned()).filter(|s| !s.is_empty());
                request.since = Some(next).filter(|s| !s.is_empty());
                request.limit = Some(30u32.into());
                let page = client.public_rooms_filtered(request).await?;
                let rooms: Vec<_> = page.chunk.into_iter().map(|r| json!({
                    "id":r.room_id,"name":r.name,"alias":r.canonical_alias,"topic":r.topic,
                    "members":r.num_joined_members,"avatar":self.handle.media.avatar(r.avatar_url),
                    "joinRule":r.join_rule.as_str(),
                })).collect();
                return Ok(json!({"rooms":rooms,"next":page.next_batch}));
            }
            RoomAction::Join(id) => {
                let room = client
                    .join_room_by_id_or_alias(&RoomOrAliasId::parse(id.trim())?, &[])
                    .await?;
                self.open_joined(&room).await?;
                return Ok(json!(room.room_id()));
            }
            RoomAction::Knock(id, reason) => {
                client
                    .knock(
                        RoomOrAliasId::parse(id.trim())?,
                        Some(reason).filter(|s| !s.is_empty()),
                        vec![],
                    )
                    .await?;
            }
            RoomAction::Leave(id) => {
                client
                    .get_room(&RoomId::parse(id)?)
                    .context("room not found")?
                    .leave()
                    .await?
            }
            RoomAction::Forget(id) => {
                client
                    .get_room(&RoomId::parse(id)?)
                    .context("room not found")?
                    .forget()
                    .await?
            }
        }
        self.synced(true).await?;
        Ok(Value::Null)
    }

    async fn open_joined(&mut self, room: &matrix_sdk::Room) -> Result<()> {
        self.synced(true).await?;
        if room.is_space() {
            self.handle
                .edit(|s| s.selection.space = room.room_id().to_string());
        } else {
            self.select(room.room_id().as_str()).await?;
            self.handle.edit(|s| s.selection.space.clear());
        }
        self.save_selection()
    }
}

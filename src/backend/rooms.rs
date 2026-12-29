use super::{Actor, direct_leave::LeaveIntent};
use crate::sections::TagChange;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    RoomState,
    ruma::{
        OwnedEventId, OwnedServerName, OwnedUserId, RoomId, RoomOrAliasId, ServerName, UserId,
        api::client::{
            receipt::create_receipt::v3::ReceiptType,
            room::{Visibility, create_room},
        },
        events::{InitialStateEvent, receipt::ReceiptThread, room::encryption::RoomEncryptionEventContent},
    },
};
use serde::Serialize;
use serde_json::{Value, json};

pub(super) fn supports_space_listing(versions: &matrix_sdk::ruma::api::SupportedVersions) -> bool {
    use matrix_sdk::ruma::api::MatrixVersion;
    versions.versions.iter().any(|v| *v >= MatrixVersion::V1_4)
        || versions.features.iter().any(|f| f.as_str() == "org.matrix.msc3827.stable")
}

pub(super) async fn current_join_rule(room: &matrix_sdk::Room) -> Result<matrix_sdk::ruma::room::JoinRule> {
    use matrix_sdk::ruma::{
        api::client::state::get_state_event_for_key,
        events::{StateEventType, room::join_rules::RoomJoinRulesEventContent},
    };
    let request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(), StateEventType::RoomJoinRules, String::new(),
    );
    let content: RoomJoinRulesEventContent =
        room.client().send(request).await?.into_content().deserialize_as_unchecked()?;
    Ok(content.join_rule)
}

pub(super) async fn link_content(
    space_or_room: &matrix_sdk::Room,
    kind: matrix_sdk::ruma::events::StateEventType,
    key: &str,
) -> Result<Value> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync;
    Ok(match space_or_room.get_state_event(kind, key).await? {
        Some(Sync(raw)) => raw.get_field("content")?.unwrap_or_else(|| json!({})),
        _ => json!({}),
    })
}

#[derive(Clone, Default, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Activity {
    unread: u64,
    #[serde(rename = "notificationCount")]
    pending_notifications: u64,
    mentions: u64,
    marked_unread: bool,
    favourite: bool,
    low_priority: bool,
    timestamp: u64,
    preview: String,
    preview_sender: Option<String>,
    preview_emote: bool,
    preview_reaction: Option<ReactionPreview>,
    #[serde(skip)]
    preview_author: Option<OwnedUserId>,
}

#[derive(Clone, PartialEq, Serialize)]
struct ReactionPreview {
    key: String,
    sender: Option<String>,
    message: String,
    #[serde(skip)]
    reactor: OwnedUserId,
    #[serde(skip)]
    author: OwnedUserId,
}

impl super::State {
    pub(super) fn receipt_type(&self) -> ReceiptType {
        if self.send_public_receipts() {
            ReceiptType::Read
        } else {
            ReceiptType::ReadPrivate
        }
    }

    pub fn visible_other_rooms(&self) -> impl Iterator<Item = &OtherRoom> {
        self.other_rooms.iter().filter(|room| !room.inviter.as_ref()
            .is_some_and(|sender| self.ignored_users.contains(sender)))
    }

    pub fn display_rooms(&self) -> Value {
        if self.ignored_users.is_empty() && !self.mjolnir_enabled() {
            return json!(self.rooms);
        }
        // Check at the mod boundary: a rule can change without another message.
        // A reveal in the timeline doesn't reveal anything in the sidebar.
        self.rooms.iter().map(|room| {
            let mut summary = json!(room);
            let hidden = |author: &OwnedUserId| self.hidden_preview_sender(&room.id, author.as_str());
            if room.activity.preview_author.as_ref().is_some_and(hidden) {
                summary["preview"] = json!("");
                summary["previewSender"] = Value::Null;
                summary["previewEmote"] = json!(false);
            }
            if let Some(reaction) = &room.activity.preview_reaction
                && (hidden(&reaction.reactor) || hidden(&reaction.author))
            {
                summary["previewReaction"] = Value::Null;
            }
            summary
        }).collect()
    }
}

impl Activity {
    pub fn is_unread(&self) -> bool {
        self.marked_unread || self.unread > 0 || self.pending_notifications > 0
    }

    async fn sender_name(room: &matrix_sdk::Room, id: &UserId) -> String {
        // Reading a preview must never fetch members over the network.
        let Ok(Some(member)) = room.get_member_no_sync(id).await else {
            return id.to_string();
        };
        match member.display_name().map(str::trim) {
            None | Some("") => id.to_string(),
            Some(name) if member.name_ambiguous() => format!("{name} ({id})"),
            Some(name) => name.to_owned(),
        }
    }

    fn preview_text(kind: &str, content: &Value) -> (String, bool) {
        let relation = &content["m.relates_to"];
        let message = if relation["rel_type"] == "m.replace" {
            &content["m.new_content"]
        } else {
            content
        };
        let preview = match kind {
            "m.room.message" => {
                crate::spoilers::room_list_preview(message, relation["m.in_reply_to"].is_object())
            }
            "m.sticker" => message["body"].as_str().unwrap_or_default().trim().to_owned(),
            "org.matrix.msc3381.poll.start" => {
                use matrix_sdk::ruma::events::poll::unstable_start::UnstablePollStartEventContent;
                use serde::Deserialize;
                UnstablePollStartEventContent::deserialize(content)
                    .map(|poll| poll.poll_start().question.text.trim().to_owned())
                    .unwrap_or_default()
            }
            "m.room.encrypted" => "Encrypted message".into(),
            _ => String::new(),
        };
        let emote = kind == "m.room.message" && message["msgtype"] == "m.emote";
        let text = preview.chars().take(160).map(|c| if c.is_whitespace() { ' ' } else { c }).collect();
        (text, emote)
    }

    pub(super) async fn read(room: &matrix_sdk::Room) -> Self {
        use matrix_sdk::latest_events::LatestEventValue::{
            LocalCannotBeSent, LocalHasBeenSent, LocalIsSending, Remote,
        };
        let latest = room.latest_event();
        let timestamp = latest.timestamp().map_or(0, |ts| ts.0.into());
        let preview_reaction = match &latest {
            Remote(event) => ReactionPreview::read(room, event).await,
            _ => None,
        };
        let (kind, content, sender) = match latest {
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
                (kind, content, event.sender())
            }
            LocalCannotBeSent(value) | LocalHasBeenSent { value, .. } | LocalIsSending(value) => {
                let (raw, kind) = value.content.raw();
                let content = raw.deserialize_as_unchecked::<Value>().unwrap_or_default();
                let sender = room.own_user_id().to_owned();
                (kind.to_owned(), content, Some(sender))
            }
            _ => Default::default(),
        };
        let (preview, preview_emote) = Self::preview_text(&kind, &content);
        let preview_sender = if !preview.is_empty()
            && kind != "m.room.encrypted"
            && let Some(id) = sender.as_deref().filter(|id| preview_emote || *id != room.own_user_id())
        {
            Some(Self::sender_name(room, id).await)
        } else {
            None
        };
        let counts = room.unread_notification_counts();
        Self {
            unread: room.num_unread_messages(),
            pending_notifications: room.num_unread_notifications().max(counts.notification_count),
            mentions: room.num_unread_mentions().max(counts.highlight_count),
            marked_unread: room.is_marked_unread(),
            favourite: room.is_favourite(),
            low_priority: room.is_low_priority(),
            timestamp,
            preview_author: sender,
            preview_sender,
            preview_emote,
            preview,
            preview_reaction,
        }
    }
}

impl ReactionPreview {
    // Reactions aren't SDK latest events. Read only the newer end of the cache
    // so they don't change room ordering or displace a pending local message.
    async fn read(
        room: &matrix_sdk::Room,
        latest: &matrix_sdk::deserialized_responses::TimelineEvent,
    ) -> Option<Self> {
        use matrix_sdk::ruma::events::{reaction::ReactionEventContent, relation::RelationType};
        let client = room.client();
        let (cache, _handle) = client.event_cache()?.room(room.room_id()).await.ok()?;
        let mut scanned = 0;
        let (reactor, relation) = cache.rfind_map_event_in_memory_by(|event| {
            scanned += 1;
            if scanned > 50 || event.event_id() == latest.event_id() {
                return Some(None);
            }
            if event.timestamp() < latest.timestamp()
                || event.raw().get_field::<String>("type").ok()?? != "m.reaction"
            {
                return None;
            }
            let reaction = event.raw().get_field::<ReactionEventContent>("content").ok()??;
            if reaction.relates_to.key.trim().is_empty() {
                return None;
            }
            Some(Some((event.sender()?, reaction.relates_to)))
        }).await.ok()?.flatten()?;
        let (original, edits) = cache.find_event_with_relations(
            &relation.event_id, Some(vec![RelationType::Replacement]),
        ).await.ok()??;
        let author = original.sender()?;
        let kind = original.raw().get_field::<String>("type").ok()??;
        let content = original.raw().get_field::<Value>("content").ok()??;
        if content["m.relates_to"]["rel_type"] == "m.replace" || content.as_object()?.is_empty() {
            return None;
        }
        let edit = edits.iter().rev().find(|edit| {
            matrix_sdk::check_validity_of_replacement_events(
                original.raw(), original.encryption_info().map(AsRef::as_ref),
                edit.raw(), edit.encryption_info().map(AsRef::as_ref),
            ).is_ok()
        });
        let content = match edit {
            Some(edit) => edit.raw().get_field("content").ok()??,
            None => content,
        };
        let (mut message, emote) = Activity::preview_text(&kind, &content);
        if message.is_empty() || kind == "m.room.encrypted" {
            return None;
        }
        if emote {
            message = format!("* {} {message}", Activity::sender_name(room, &author).await);
        }
        let sender = if reactor == room.own_user_id() {
            None
        } else {
            Some(Activity::sender_name(room, &reactor).await)
        };
        let key = relation.key.chars().take(160).filter(|c| !c.is_control()).collect();
        Some(Self { key, sender, message, reactor, author })
    }
}

#[derive(Clone, PartialEq, Serialize)]
pub struct OtherRoom {
    #[serde(rename = "leaveVersion")]
    pub(super) leave: Option<LeaveIntent>,
    pub id: String,
    pub name: String,
    pub space: bool,
    #[serde(skip)]
    pub joined_member_count: u64,
    pub direct: bool,
    pub avatar: Option<String>,
    pub membership: &'static str,
    #[serde(skip)]
    inviter: Option<String>,
    #[serde(flatten)]
    tags: crate::sections::InvitationTags,
}

#[cfg(test)]
impl OtherRoom {
    pub(super) fn test_invitation(id: String, leave: LeaveIntent) -> Self {
        Self {
            id, leave: Some(leave), membership: "invited", name: String::new(),
            space: false, direct: false, joined_member_count: 0, avatar: None,
            inviter: None, tags: Default::default(),
        }
    }
}

#[derive(Clone, PartialEq, Serialize)]
pub struct SpaceLink {
    pub suggested: bool,
    pub order: Option<String>,
}

pub enum ReadPosition {
    Receipt,
    FullyRead,
}

pub enum NewRoomAccess {
    /// The chat mod API delegates guest access and history to the server preset.
    Preset { public: bool },
    Invite,
    Public { alias: String },
    Knock { listed: bool },
}

pub enum RoomAction {
    Report { room: String, reason: String },
    CreateSection { name: String, space: String },
    EditSection { tag: String, name: Option<String> },
    ReorderSection { source: String, target: String },
    SpacePeople(String, Option<bool>),
    MoveToSection { room: String, tag: String },
    RefreshInvitationTags(String),
    Favourite(String, bool),
    LowPriority(String, bool),
    MarkUnread(String, bool),
    MarkAllRead,
    ReadThrough(String, String, ReadPosition),
    ReadThread(String, String, String),
    NotificationMode(String, String),
    Sound(String, crate::desktop::SoundEdit),
    MembershipList {
        room: String,
        banned: bool,
    },
    MembershipDecision {
        room: String,
        user: String,
        event: String,
        action: String,
    },
    MemberRoles {
        room: String,
        change: Option<super::roles::RoleChange>,
        refresh: bool,
    },
    ConfirmOwnRole { room: String, user: String, level: Option<i64>, effective: i64 },
    Permissions {
        room: String,
        change: Option<super::roles::PermissionEdit>,
        refresh: bool,
    },
    Version {
        room: String,
        action: String,
        target: String,
        invite: bool,
        creators: Vec<String>,
    },
    Addresses {
        room: String,
        action: String,
        address: String,
    },
    DirectoryVisibility {
        room: String,
        published: Option<bool>,
    },
    Access {
        room: String,
        key: String,
        value: String,
    },
    Create {
        name: String,
        access: NewRoomAccess,
        encrypted: bool,
        federate: bool,
        topic: Option<String>,
    },
    CreateSpace {
        name: String,
        public: bool,
        alias: String,
        topic: String,
        parent: Option<String>,
        members_can_join: bool,
    },
    SetSpaceChild {
        parent: String,
        child: String,
        link: Option<SpaceLink>,
    },
    DismissSectionsAnnouncement,
    SelectDirectoryServer(String),
    EditDirectoryServer { server: OwnedServerName, add: bool },
    SearchMessages(String, String),
    SearchDevice(String, String),
    Join(String, Option<OwnedServerName>),
    Permalink(String),
    ThreadLink { room: String, root: String },
    LatestEventLink(String),
    OpenLink(String),
    OpenReplacement { room: String, replacement: String },
    Bridges(String),
    JoinLinkedRoom(String),
    PreviewLinkedRoom(String),
    PreviewLinkedRoomMessages { room: String, before: Option<String> },
    PreviewLinkedRoomEvent { room: String, event: String },
    PreviewLinkedRoomSpoilers { room: String, event: String, version: String, revealed: Vec<String> },
    PreparePreviewImage { room: String, event: String },
    PreviewLinkedRoomFile { room: String, event: String },
    PreviewLinkedRoomAudio { room: String, event: String },
    PreviewLinkedRoomVideo { room: String, event: String },
    TogglePreviewAudio(super::PreviewAudioTarget),
    SeekPreviewAudio { target: super::PreviewAudioTarget, position: u64 },
    RoomInvitations {
        accept: bool,
        rooms: Vec<String>,
    },
    Knock(String, String, Option<OwnedServerName>),
    Leave(LeaveIntent),
    ResumeRoomQueue(String),
    DiscardFailed(String, String),
    LeaveFromSettings {
        room: String,
        selection: Option<std::collections::HashMap<String, String>>,
    },
    Forget(String),
}

impl Actor {
    async fn read_target(
        room: &matrix_sdk::Room,
    ) -> Result<Option<matrix_sdk::ruma::OwnedEventId>> {
        if let Some(cache) = room.client().event_cache() {
            let (cache, _handle) = cache.room(room.room_id()).await?;
            if let Some(event) = cache
                .rfind_map_event_in_memory_by(|e| e.event_id().map(ToOwned::to_owned))
                .await?
            {
                return Ok(Some(event));
            }
        }
        Ok(room.latest_event().event_id())
    }

    // Poll history loads threaded questions too. The SDK infers an unthreaded
    // receipt there, even after the question is redacted. Keep the receipt on
    // main and skip our own posts without stepping past an existing receipt.
    async fn read_main_in_poll_view(
        &self,
        room: &matrix_sdk::Room,
        kind: ReceiptType,
        event: OwnedEventId,
    ) -> Result<()> {
        use matrix_sdk::ruma::events::receipt::ReceiptType as Stored;
        let mut previous = Vec::new();
        for ty in [Stored::Read, Stored::ReadPrivate] {
            if ty == Stored::ReadPrivate && kind == ReceiptType::Read {
                continue;
            }
            if let Some((id, _)) = room.load_user_receipt(ty, &ReceiptThread::Main, room.own_user_id()).await? {
                previous.push(id);
            }
        }
        let target = {
            let state = self.handle.state.read().unwrap();
            state.rows.iter().rev()
                .take_while(|r| !previous.iter().any(|id| r.event_id.as_deref() == Some(id.as_str())))
                .skip_while(|r| r.event_id.as_deref() != Some(event.as_str()))
                .find(|r| !r.own && r.thread_root.is_none() && r.event_id.is_some())
                .and_then(|r| r.event_id.clone())
        };
        if let Some(target) = target {
            room.send_single_receipt(kind, ReceiptThread::Main, matrix_sdk::ruma::EventId::parse(target)?).await?;
        }
        Ok(())
    }

    async fn mark_read(
        &self,
        room: &matrix_sdk::Room,
        target: Option<OwnedEventId>,
        threads: Vec<(OwnedEventId, OwnedEventId)>,
    ) -> Result<()> {
        let kind = self.handle.state.read().unwrap().receipt_type();
        if let Some(event) = target {
            let marker = matrix_sdk::room::Receipts::new().fully_read_marker(event.clone());
            let receipts = if kind == ReceiptType::Read {
                marker.public_read_receipt(event)
            } else {
                marker.private_read_receipt(event)
            };
            room.send_multiple_receipts(receipts).await?;
        }
        for (root, latest) in threads {
            room.send_single_receipt(kind.clone(), ReceiptThread::Thread(root), latest)
                .await?;
        }
        if room.is_marked_unread() {
            room.set_unread_flag(false).await?;
        }
        Ok(())
    }

    pub(super) async fn other_rooms(&self, hide_invite_avatars: bool, session: &str) -> Result<Vec<OtherRoom>> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let mut rooms = Vec::new();
        for room in client.rooms() {
            let state = room.state();
            let membership = match state {
                RoomState::Invited => "invited",
                RoomState::Knocked => "knocked",
                RoomState::Left | RoomState::Banned => "left",
                _ => continue,
            };
            let (leave, sender) = if membership == "left" {
                (None, None)
            } else {
                LeaveIntent::summary(&room, state, session).await?
            };
            rooms.push(OtherRoom {
                leave,
                id: room.room_id().to_string(),
                name: room.display_name().await?.to_string(),
                space: room.is_space(),
                joined_member_count: room.joined_members_count(),
                direct: room.is_direct().await?,
                avatar: if membership == "invited" && hide_invite_avatars {
                    None
                } else {
                    self.handle.media.avatar(room.avatar_url())
                },
                membership,
                inviter: if membership == "invited" { sender } else { None },
                tags: if room.state() == RoomState::Invited {
                    crate::sections::InvitationTags::cached(&room).await?
                } else {
                    Default::default()
                },
            });
        }
        rooms.sort_by(|a, b| a.name.cmp(&b.name).then(a.id.cmp(&b.id)));
        Ok(rooms)
    }

    async fn set_section_tag(&self, id: String, change: TagChange) -> Result<()> {
        let account = self.account.as_ref().context("sign in first")?;
        ensure!(!account.guest, "sign in to change room tags");
        let room = account.client.get_room(&RoomId::parse(id)?)
            .filter(|r| matches!(r.state(), RoomState::Joined | RoomState::Invited))
            .context("room or invitation no longer available")?;
        let device = self.handle.state.read().unwrap().appearance.room_sections.clone();
        crate::sections::change_tag(&room, change, &device, &self.deployment.setting_defaults.room_sections).await?;
        if room.state() == RoomState::Invited {
            crate::sections::InvitationTags::refresh(&room).await?;
        }
        Ok(())
    }

    async fn change_sections<T>(
        &self,
        account: &crate::session::Account,
        change: impl FnOnce(&mut serde_json::Map<String, Value>) -> Result<T>,
    ) -> Result<T> {
        use crate::{appearance::Appearance, preferences};
        ensure!(!account.guest, "sign in to edit custom sections");
        let mut device = Appearance::load(&account.directory)?;
        let mut synced = if device.room_sections.local() {
            // A local edit can use the same cached account values as the visible list.
            self.handle.state.read().unwrap().preferences.room_sections.content()
        } else {
            preferences::server_settings(&account.client).await?
        };
        let before = device.room_sections.for_edit(&synced, &self.deployment.setting_defaults.room_sections);
        let mut next = before.clone();
        let result = change(&mut next)?;
        if next == before {
            return Ok(result);
        }
        // Never upload a local definition or order when editing the visible list.
        next.retain(|key, value| before.get(key) != Some(value));
        if device.room_sections.local() {
            for (key, value) in next {
                device.room_sections.set(&key, Some(value));
            }
            let updated = device.save(&account.directory)?;
            self.handle.edit(|s| s.appearance = updated);
        } else {
            synced.extend(next);
            preferences::save_settings(&account.client, &synced).await?;
            self.set_preferences(preferences::AccountPreferences::from_content(&synced));
        }
        Ok(result)
    }

    // Permission and access checks can discover encryption before sync,
    // including when the proposed change itself is rejected.
    async fn refresh_encryption(&self, room: &matrix_sdk::Room) {
        if !room.encryption_state().is_encrypted() || !self.handle.state.read().unwrap().rooms.iter()
            .any(|r| r.id == room.room_id().as_str() && r.access.encrypted != Some(true))
        {
            return;
        }
        let power = room.power_levels_or_default().await;
        self.handle.edit(|s| {
            if let Some(summary) = s.rooms.iter_mut().find(|r| r.id == room.room_id().as_str()) {
                summary.access.encrypted = Some(true);
                summary.can_send_messages = super::room_access::can_send_messages(room, &power);
                summary.can_vote = super::room_access::can_vote(room, &power);
            }
        });
    }

    pub(super) async fn manage_room(&mut self, action: RoomAction) -> Result<Value> {
        let account = self.account.clone().context("sign in first")?;
        let client = &account.client;
        match action {
            RoomAction::Report { room, reason } => {
                ensure!(!reason.trim().is_empty(), "enter a reason for reporting this room");
                let room = client.get_room(&RoomId::parse(room)?)
                    .filter(|room| room.state() == RoomState::Joined)
                    .context("join the room first")?;
                room.report_room(reason).await?;
                return Ok(Value::Null);
            }
            RoomAction::SpacePeople(id, enabled) => {
                super::space_people::SpacePeople::save(client, &id, enabled).await?;
            }
            RoomAction::CreateSection { name, space } => {
                let space = if space.is_empty() { "home-space" } else { &space };
                let tag = self.change_sections(&account, |s| crate::sections::create(s, &name, space)).await?;
                return Ok(json!(tag));
            }
            RoomAction::EditSection { tag, name } => {
                self.change_sections(&account, |s| crate::sections::edit(s, &tag, name.as_deref())).await?;
                return Ok(Value::Null);
            }
            RoomAction::ReorderSection { source, target } => {
                self.change_sections(&account, |s| crate::sections::reorder(s, &source, &target)).await?;
                return Ok(Value::Null);
            }
            RoomAction::Permalink(id) => {
                let room = client
                    .get_room(&RoomId::parse(id)?)
                    .filter(|room| matches!(room.state(), RoomState::Joined | RoomState::Invited))
                    .context("room or invitation no longer available")?;
                return Ok(json!(room.matrix_to_permalink().await?.to_string()));
            }
            RoomAction::LatestEventLink(id) => {
                let id = RoomId::parse(id)?;
                let room = client.get_room(&id).filter(|r| r.state() == RoomState::Joined)
                    .context("join the room first")?;
                let cache = client.event_cache().context("room history unavailable")?;
                let (history, _handle) = cache.room(&id).await?;
                let events = history.events().await?;
                let latest = events.iter().rev().find_map(|e| e.event_id());
                return match latest {
                    Some(event) => Ok(json!(room.matrix_to_event_permalink(event).await?.to_string())),
                    None => Ok(Value::Null),
                };
            }
            RoomAction::ThreadLink { room, root } => {
                let thread = self.open_thread_timeline(&room, &root)?;
                let event = matrix_sdk::ruma::EventId::parse(root)?;
                return Ok(json!(thread.room().matrix_to_event_permalink(event).await?.to_string()));
            }
            RoomAction::Sound(id, edit) => {
                if let crate::desktop::SoundEdit::Save { session, .. } = &edit {
                    ensure!(
                        self.handle.media.session_id().as_ref() == Some(session),
                        "account changed"
                    );
                }
                let room = client
                    .get_room(&RoomId::parse(id)?)
                    .filter(|r| !r.is_space() && r.state() == RoomState::Joined)
                    .context("join the room first")?;
                return crate::desktop::edit_room_sound(&room, edit).await;
            }
            RoomAction::SearchMessages(query, next) => {
                return super::search::search_messages(client, &self.handle, query, next).await;
            }
            RoomAction::SearchDevice(query, next) => {
                ensure!(account.event_indexing != Some(false), "local message search is disabled");
                return super::search::search_device(client, &self.handle, query, next).await;
            }
            RoomAction::NotificationMode(id, mode) => {
                ensure!(!account.guest, "sign in to manage notifications");
                let room = RoomId::parse(id)?;
                ensure!(
                    client
                        .get_room(&room)
                        .is_some_and(|r| r.state() == RoomState::Invited
                            || (!r.is_space() && r.state() == RoomState::Joined)),
                    "room or invitation no longer available"
                );
                return Ok(json!(
                    super::notifications::room_mode(client, &room, &mode).await?
                ));
            }
            RoomAction::MembershipList { room, banned } => {
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                return super::membership::review(&room, banned, &self.handle).await;
            }
            RoomAction::MembershipDecision {
                room,
                user,
                event,
                action,
            } => {
                ensure!(!account.guest, "sign in to moderate the room");
                ensure!(action == "unban", "join requests require a reply");
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                super::membership::decide(&self.handle, &room, &user, &event, &action).await?;
            }
            RoomAction::Permissions { room, change, refresh } => {
                ensure!(!account.guest || change.is_none(), "sign in to change room permissions");
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                let result = super::roles::permissions(&room, change, refresh, &mut self.pending_levels).await;
                self.refresh_encryption(&room).await;
                return result;
            }
            RoomAction::MemberRoles { room, change, refresh } => {
                ensure!(!account.guest || change.is_none(), "sign in to change power levels");
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                let language = {
                    let state = self.handle.state.read().unwrap();
                    state.window_settings.language(state.configured_language())
                };
                return super::roles::member_roles(&room, change, refresh, &mut self.pending_levels, language).await;
            }
            RoomAction::ConfirmOwnRole { room, user, level, effective } => {
                ensure!(!account.guest, "sign in to change power levels");
                let room = self.timeline(&room)?.room();
                let target = UserId::parse(user)?;
                let level = level.map(TryInto::try_into).transpose()?;
                return super::roles::command_role(room, &target, level, Some(effective.try_into()?)).await;
            }
            RoomAction::Version {
                room,
                action,
                target,
                invite,
                creators,
            } => {
                ensure!(
                    !account.guest || matches!(action.as_str(),
                        "read" | "refresh" | "permission" | "reviewAccess" | "reviewCommand"),
                    "sign in to manage room upgrades"
                );
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                if action == "visit" {
                    let next = RoomId::parse(target)?;
                    let joined = super::versions::open_replacement(&room, &next).await?;
                    self.open_joined(&joined).await?;
                    return Ok(Value::Null);
                }
                let required_version = if matches!(action.as_str(), "reviewAccess" | "upgradeAccess") {
                    let versions = super::room_access::JoinRuleVersions::read(
                        &room,
                        &room.power_levels_or_default().await,
                        &self.deployment,
                    );
                    Some(versions.required_upgrade(&target).context("this access upgrade is not available")?)
                } else if action == "upgradeCommand" {
                    Some(target.as_str().try_into()?)
                } else {
                    None
                };
                let creators = creators.into_iter().map(UserId::parse).collect::<Result<Vec<_>, _>>()?;
                return super::versions::version_page(&room, &action, &target, invite, required_version, &creators).await;
            }
            RoomAction::Addresses {
                room,
                action,
                address,
            } => {
                ensure!(!account.guest || action == "read", "sign in to change room addresses");
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                return super::aliases::addresses(&room, &action, &address).await;
            }
            RoomAction::DirectoryVisibility { room, published } => {
                use matrix_sdk::ruma::{events::StateEventType, room::JoinRule};
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                ensure!(
                    room.state() == RoomState::Joined,
                    "join the room to inspect its directory entry"
                );
                if room.is_space() {
                    ensure!(
                        supports_space_listing(&client.supported_versions().await?),
                        "this space cannot be published here"
                    );
                }
                if published.is_some() {
                    ensure!(!account.guest, "sign in to change directory visibility");
                    let (_, power) = super::roles::read_levels(&room).await?;
                    ensure!(
                        power.user_can_send_state(room.own_user_id(), StateEventType::RoomCanonicalAlias),
                        "your role prevents directory changes"
                    );
                }
                if room.is_space() || published == Some(true) {
                    // Synapse accepts listings for invite-only rooms. Sync can lag behind a rule change.
                    let rule = if published.is_some() {
                        current_join_rule(&room).await?
                    } else {
                        room.join_rule().unwrap_or(JoinRule::Invite)
                    };
                    ensure!(rule != JoinRule::Invite, "invite-only rooms cannot be published");
                    ensure!(
                        !room.is_space() || matches!(rule, JoinRule::Public | JoinRule::Knock),
                        "this space cannot be published here"
                    );
                }
                let settings = room.privacy_settings();
                if let Some(publish) = published {
                    settings
                        .update_room_visibility(if publish {
                            Visibility::Public
                        } else {
                            Visibility::Private
                        })
                        .await?;
                }
                let listed = settings.get_room_visibility().await? == Visibility::Public;
                return Ok(json!({"published":listed}));
            }
            RoomAction::Access { room, key, value } => {
                ensure!(!account.guest || key == "read", "sign in to change room access");
                let room = client
                    .get_room(&RoomId::parse(room)?)
                    .context("room not found")?;
                ensure!(
                    room.state() == RoomState::Joined,
                    "join the room to change its settings"
                );
                if let Err(error) = super::room_access::RoomAccess::change(&room, &key, &value, &self.deployment).await {
                    self.refresh_encryption(&room).await;
                    return Err(error);
                }
            }
            RoomAction::SetSpaceChild {
                parent,
                child,
                link,
            } => {
                use matrix_sdk::ruma::events::StateEventType;
                ensure!(!account.guest, "sign in to change space children");
                let parent_id = RoomId::parse(&parent)?;
                let child_id = RoomId::parse(&child)?;
                let space = client.get_room(&parent_id).context("unknown space")?;
                ensure!(
                    space.is_space() && space.state() == RoomState::Joined,
                    "join the parent space first"
                );
                ensure!(
                    space
                        .power_levels_or_default()
                        .await
                        .user_can_send_state(space.own_user_id(), StateEventType::SpaceChild),
                    "your role cannot change this space's children"
                );
                let attach = link.is_some();
                let content = if let Some(link) = link {
                    ensure!(parent != child, "a space cannot contain itself");
                    if let Some(order) = &link.order {
                        ensure!(
                            order.len() <= 50 && order.bytes().all(|b| (32..=126).contains(&b)),
                            "order must be at most 50 printable ASCII characters"
                        );
                    }
                    let mut content =
                        link_content(&space, StateEventType::SpaceChild, &child).await?;
                    if !content["via"].as_array().is_some_and(|via| !via.is_empty()) {
                        let room = client
                            .get_room(&child_id)
                            .context("join the room before adding it")?;
                        ensure!(
                            room.state() == RoomState::Joined,
                            "join the room before adding it"
                        );
                        if room.is_space() {
                            let s = self.handle.state.read().unwrap();
                            let mut pending = vec![child.as_str()];
                            let mut seen = std::collections::HashSet::new();
                            while let Some(id) = pending.pop() {
                                ensure!(id != parent, "that subspace already contains this space");
                                if seen.insert(id)
                                    && let Some(r) = s.rooms.iter().find(|r| r.id == id && r.space)
                                {
                                    pending.extend(r.children.iter().map(String::as_str));
                                }
                            }
                        }
                        let via = room
                            .route()
                            .await
                            .context("find routing servers for child room")?;
                        ensure!(
                            !via.is_empty(),
                            "no routing server available for the child room"
                        );
                        content = json!({"via":via});
                    }
                    let fields = content.as_object_mut().context("invalid space child")?;
                    fields.insert("suggested".into(), json!(link.suggested));
                    if let Some(order) = link.order {
                        fields.insert("order".into(), json!(order));
                    } else {
                        fields.remove("order");
                    }
                    content
                } else {
                    json!({})
                };
                space
                    .send_state_event_raw("m.space.child", &child, content)
                    .await?;
                if let Some(room) = client.get_room(&child_id)
                    && room.state() == RoomState::Joined
                    && room
                        .power_levels_or_default()
                        .await
                        .user_can_send_state(room.own_user_id(), StateEventType::SpaceParent)
                {
                    use matrix_sdk::ruma::events::space::parent::SpaceParentEventContent;
                    let existing =
                        link_content(&room, StateEventType::SpaceParent, &parent).await?;
                    let linked = existing["via"].as_array().is_some_and(|v| !v.is_empty());
                    if attach && !linked {
                        room.send_state_event_for_key(
                            &parent_id,
                            SpaceParentEventContent::new(
                                space
                                    .route()
                                    .await
                                    .context("find routing servers for parent space")?,
                            ),
                        )
                        .await
                        .context("child added, but updating its parent failed")?;
                    } else if !attach && linked {
                        room.send_state_event_raw("m.space.parent", &parent, json!({}))
                            .await
                            .context("child removed, but removing its parent failed")?;
                    }
                }
            }
            RoomAction::RefreshInvitationTags(id) => {
                let room = client.get_room(&RoomId::parse(&id)?).filter(|r| r.state() == RoomState::Invited)
                    .context("invitation no longer available")?;
                let tags = crate::sections::InvitationTags::refresh(&room).await?;
                self.handle.edit(|s| {
                    if let Some(entry) = s.other_rooms.iter_mut().find(|r| r.id == id && r.membership == "invited") {
                        entry.tags = tags;
                    }
                });
                return Ok(Value::Null);
            }
            RoomAction::MoveToSection { room, tag } => self.set_section_tag(room, TagChange::Move(tag)).await?,
            RoomAction::Favourite(id, value) => self.set_section_tag(id, TagChange::Favourite(value)).await?,
            RoomAction::LowPriority(id, value) => self.set_section_tag(id, TagChange::LowPriority(value)).await?,
            RoomAction::ReadThrough(room, event, position) => {
                if account.guest { return Ok(Value::Null); }
                let event = matrix_sdk::ruma::EventId::parse(event)?;
                let (kind, mixed) = {
                    let state = self.handle.state.read().unwrap();
                    // The visible-row notification may arrive after navigation.
                    if state.low_bandwidth() || state.selection.room != room || !state.showing_live_chat()
                        || !state.rows.iter().any(|r| {
                            r.event_id.as_deref() == Some(event.as_str()) && r.thread_root.is_none()
                        })
                    {
                        return Ok(Value::Null);
                    }
                    (state.receipt_type(), state.timeline_includes_threads)
                };
                let timeline = self.timeline(&room)?;
                match position {
                    ReadPosition::Receipt => {
                        if mixed {
                            self.read_main_in_poll_view(timeline.room(), kind, event).await?;
                        } else {
                            timeline.send_single_receipt(kind, event).await?;
                        }
                        timeline.room().set_unread_flag(false).await?;
                    }
                    ReadPosition::FullyRead => {
                        let marker = matrix_sdk::room::Receipts::new().fully_read_marker(event);
                        timeline.send_multiple_receipts(marker).await?;
                    }
                }
                return Ok(Value::Null);
            }
            RoomAction::ReadThread(room, root, event) => {
                if account.guest || self.handle.state.read().unwrap().low_bandwidth() {
                    return Ok(Value::Null);
                }
                self.read_thread(&room, &root, &event).await?;
                return Ok(Value::Null);
            }
            RoomAction::MarkUnread(id, value) => {
                ensure!(!account.guest, "sign in to change unread status");
                let room = client
                    .get_room(&RoomId::parse(id)?)
                    .filter(|r| matches!(r.state(), RoomState::Joined | RoomState::Invited))
                    .context("room or invitation no longer available")?;
                if room.state() == RoomState::Invited {
                    // Invite sync carries neither the manual flag nor a live
                    // event to acknowledge. Write the flag without a receipt.
                    use matrix_sdk::ruma::events::marked_unread::MarkedUnreadEventContent;
                    room.set_account_data(MarkedUnreadEventContent::new(value)).await?;
                } else if value {
                    room.set_unread_flag(true).await?;
                } else {
                    let unread = super::thread_activity::UnreadThreads::load(client).await?;
                    // A /threads page can show a reply before its /sync
                    // batch reaches our unread index. Include those rows too.
                    let mut targets = {
                        let s = self.handle.state.read().unwrap();
                        if s.selection.room == room.room_id().as_str() {
                            s.threads.receipt_targets()
                        } else {
                            Default::default()
                        }
                    };
                    targets.extend(unread.unread_targets(&room).await?);
                    self.mark_read(&room, Self::read_target(&room).await?, targets.into_iter().collect()).await?;
                }
            }
            RoomAction::MarkAllRead => {
                let unread = super::thread_activity::UnreadThreads::load(client).await?;
                let mut targets = Vec::new();
                for room in client.joined_rooms() {
                    if room.is_space() {
                        continue;
                    }
                    let threads = unread.unread_targets(&room).await?;
                    if !threads.is_empty()
                        || room.is_marked_unread()
                        || room.num_unread_messages() > 0
                        || room.num_unread_notifications() > 0
                        || room.unread_notification_counts().notification_count > 0
                    {
                        targets.push((Self::read_target(&room).await?, threads, room));
                    }
                }
                let count = targets.len();
                for (event, threads, room) in targets {
                    self.mark_read(&room, event, threads)
                        .await
                        .with_context(|| format!("marking {} as read", room.room_id()))?;
                }
                return Ok(json!(count));
            }
            RoomAction::Create {
                name,
                access,
                encrypted,
                federate,
                topic,
            } => {
                use matrix_sdk::ruma::events::room::{
                    guest_access::{GuestAccess, RoomGuestAccessEventContent},
                    history_visibility::{HistoryVisibility, RoomHistoryVisibilityEventContent},
                    join_rules::{JoinRule, RoomJoinRulesEventContent},
                };
                ensure!(!account.guest, "sign in to create a room");
                let public = matches!(access, NewRoomAccess::Public { .. } | NewRoomAccess::Preset { public: true });
                ensure!(!public || self.deployment.setting_defaults.allow_public_rooms != Some(false),
                    "public room creation disabled by deployment");
                ensure!(!name.trim().is_empty(), "enter a room name");
                let policy = super::room_creation::RoomCreationPolicy::read(client).await?;
                let choice = if public { policy.public } else { policy.private };
                ensure!(!choice.locked || choice.enabled == encrypted,
                    "your server requires encryption to be {} for this room", if choice.enabled { "on" } else { "off" });
                let mut request = create_room::v3::Request::new();
                request.name = Some(name.trim().to_owned());
                request.topic = topic;
                // m.federate is immutable. Omission allows federation.
                if !federate {
                    let mut creation = create_room::v3::CreationContent::new();
                    creation.federate = false;
                    request.creation_content = Some(matrix_sdk::ruma::serde::Raw::new(&creation)?);
                }
                request.preset = Some(if public {
                    create_room::v3::RoomPreset::PublicChat
                } else {
                    create_room::v3::RoomPreset::PrivateChat
                });
                if public || matches!(access, NewRoomAccess::Knock { listed: true }) {
                    request.visibility = Visibility::Public;
                }
                // Listing a knock room changes discovery only. It still needs an invitation.
                if !matches!(access, NewRoomAccess::Preset { .. }) {
                    request.initial_state.push(InitialStateEvent::with_empty_state_key(
                        RoomGuestAccessEventContent::new(if public { GuestAccess::Forbidden } else { GuestAccess::CanJoin }),
                    ).to_raw_any());
                    if !public {
                        request.initial_state.push(InitialStateEvent::with_empty_state_key(
                            RoomHistoryVisibilityEventContent::new(HistoryVisibility::Invited),
                        ).to_raw_any());
                    }
                }
                if let NewRoomAccess::Public { alias: localpart } = access {
                    let server = client.user_id().context("sign in first")?.server_name();
                    super::room_creation::local_address(&localpart, server)?;
                    request.room_alias_name = Some(localpart);
                } else if let NewRoomAccess::Knock { .. } = access {
                    ensure!(self.handle.ask_to_join_enabled, "Ask to join is disabled");
                    let versions = account.capabilities().await?.room_versions;
                    let version = super::room_creation::knock_version(&versions)
                        .context("your server does not support Ask to join")?;
                    if version != versions.default {
                        request.room_version = Some(version);
                    }
                    request.initial_state.push(InitialStateEvent::with_empty_state_key(
                        RoomJoinRulesEventContent::new(JoinRule::Knock),
                    ).to_raw_any());
                }
                if encrypted {
                    request.initial_state.push(
                        InitialStateEvent::with_empty_state_key(
                            RoomEncryptionEventContent::with_recommended_defaults(),
                        )
                        .to_raw_any(),
                    );
                }
                // Someone may have claimed the address after the directory check.
                let room = match client.create_room(request).await {
                    Err(e) if matches!(e.client_api_error_kind(), Some(matrix_sdk::ruma::api::error::ErrorKind::RoomInUse)) =>
                        anyhow::bail!(super::room_creation::ADDRESS_TAKEN),
                    result => result?,
                };
                self.open_joined(&room).await?;
                return Ok(json!(room.room_id()));
            }
            RoomAction::CreateSpace {
                name,
                public,
                alias,
                topic,
                parent,
                members_can_join,
            } => {
                ensure!(!account.guest, "sign in to create a space");
                ensure!(!public || self.deployment.setting_defaults.allow_public_spaces != Some(false),
                    "public space creation disabled by deployment");
                use matrix_sdk::ruma::{
                    events::room::history_visibility::{
                        HistoryVisibility, RoomHistoryVisibilityEventContent,
                    },
                    room::RoomType,
                    serde::Raw,
                };
                ensure!(!name.trim().is_empty(), "enter a space name");
                let parent = if let Some(id) = parent {
                    use matrix_sdk::ruma::events::StateEventType;
                    let space = client.get_room(&RoomId::parse(id)?).context("unknown parent space")?;
                    ensure!(space.is_space() && space.state() == RoomState::Joined, "join the parent space first");
                    ensure!(space.power_levels_or_default().await
                        .user_can_send_state(space.own_user_id(), StateEventType::SpaceChild),
                        "your role cannot change this space's children");
                    Some(space)
                } else { None };
                let mut request = create_room::v3::Request::new();
                let mut creation = create_room::v3::CreationContent::new();
                creation.room_type = Some(RoomType::Space);
                request.creation_content = Some(Raw::new(&creation)?);
                request.name = Some(name.trim().to_owned());
                request.topic = Some(topic.trim().to_owned()).filter(|t| !t.is_empty());
                request.preset = Some(if public {
                    create_room::v3::RoomPreset::PublicChat
                } else {
                    create_room::v3::RoomPreset::PrivateChat
                });
                if !public && members_can_join && let Some(parent) = &parent {
                    use matrix_sdk::ruma::{
                        events::room::join_rules::{JoinRule, RoomJoinRulesEventContent},
                        room::{AllowRule, Restricted},
                    };
                    request.initial_state.push(InitialStateEvent::with_empty_state_key(
                        RoomJoinRulesEventContent::new(JoinRule::Restricted(Restricted::new(vec![
                            AllowRule::room_membership(parent.room_id().to_owned()),
                        ]))),
                    ).to_raw_any());
                }
                if public {
                    request.room_alias_name =
                        Some(alias.trim().to_owned()).filter(|s| !s.is_empty());
                    if client
                        .unstable_features()
                        .await?
                        .iter()
                        .any(|f| f.as_str() == "org.matrix.msc3827.stable")
                    {
                        request.visibility = Visibility::Public;
                    }
                }
                request.power_level_content_override = Some(
                    Raw::new(&json!({
                        "events_default":100,"invite":if public { 0 } else { 50 }
                    }))?
                    .cast_unchecked(),
                );
                request.initial_state.push(
                    InitialStateEvent::with_empty_state_key(
                        RoomHistoryVisibilityEventContent::new(if public {
                            HistoryVisibility::WorldReadable
                        } else {
                            HistoryVisibility::Invited
                        }),
                    )
                    .to_raw_any(),
                );
                let space = client.create_room(request).await?;
                self.open_joined(&space).await?;
                return Ok(json!(space.room_id()));
            }
            RoomAction::DismissSectionsAnnouncement => {
                ensure!(!account.guest, "sign in to dismiss announcements");
                let local = self.handle.state.read().unwrap().appearance.announcements.clone();
                if let Some(mut flags) = local {
                    flags.insert("room_list_section".into(), true);
                    let updated = crate::appearance::Appearance::change(
                        &account.directory, "releaseAnnouncementData", &serde_json::to_string(&flags)?,
                    )?;
                    self.handle.edit(|s| s.appearance = updated);
                } else {
                    self.set_preferences(crate::preferences::AccountPreferences::change_flag(
                        client, "releaseAnnouncementData", "room_list_section", true,
                        self.deployment.setting_defaults.announcements.clone().unwrap_or_default(),
                    ).await?);
                }
                return Ok(Value::Null);
            }
            RoomAction::SelectDirectoryServer(server) => {
                let home = client.user_id().context("sign in first")?.server_name();
                let selected = if server.is_empty() || home == server.as_str() {
                    String::new()
                } else {
                    ServerName::parse(&server)?;
                    ensure!(self.deployment.room_directory.servers.contains(&server)
                        || self.handle.state.read().unwrap().preferences.directory_servers.as_deref().unwrap_or_default().contains(&server),
                        "this directory server is not in the list");
                    server
                };
                self.handle.edit(|s| s.selection.directory_server = selected);
                self.save_selection()?;
                return Ok(Value::Null);
            }
            RoomAction::EditDirectoryServer { server, add } => {
                ensure!(!account.guest, "sign in to edit directory servers");
                let prefs = super::directory::change_server(client, &self.deployment.room_directory.servers, &server, add).await?;
                self.set_preferences(prefs);
                return Ok(Value::Null);
            }
            RoomAction::OpenLink(link) => {
                self.open_link(&link).await?;
                return Ok(Value::Null);
            }
            RoomAction::OpenReplacement { room, replacement } => {
                ensure!(!account.guest, "sign in to follow a room upgrade");
                self.open_replacement(&room, &replacement).await?;
                return Ok(Value::Null);
            }
            RoomAction::Bridges(id) => {
                ensure!(
                    self.handle.state.read().unwrap().bridge_state_enabled(),
                    "bridge information is disabled"
                );
                let room = client
                    .get_room(&RoomId::parse(id)?)
                    .context("room not found")?;
                return super::bridges::cards(&room, &self.handle.media).await;
            }
            RoomAction::JoinLinkedRoom(id) => {
                ensure!(!account.guest, "sign in to join a linked room");
                self.join_linked_room(&id).await?;
                return Ok(Value::Null);
            }
            RoomAction::PreviewLinkedRoom(id) => return self.preview_linked_room(&id).await,
            RoomAction::PreviewLinkedRoomMessages { room, before } => {
                return self.preview_linked_room_messages(&room, before).await;
            }
            RoomAction::PreviewLinkedRoomEvent { room, event } => {
                return self.preview_linked_room_event(&room, &event).await;
            }
            RoomAction::PreviewLinkedRoomSpoilers { room, event, version, revealed } => {
                return self.preview_linked_room_spoilers(&room, &event, &version, revealed).await;
            }
            RoomAction::PreparePreviewImage { room, event } => return self.prepare_preview_image(&room, &event).await,
            RoomAction::PreviewLinkedRoomFile { room, event } => return self.preview_linked_room_file(&room, &event).await,
            RoomAction::PreviewLinkedRoomAudio { room, event } => return self.preview_linked_room_audio(&room, &event).await,
            RoomAction::PreviewLinkedRoomVideo { room, event } => return self.preview_linked_room_video(&room, &event).await,
            RoomAction::TogglePreviewAudio(target) => return self.preview_audio_action(target, None).await,
            RoomAction::SeekPreviewAudio { target, position } => return self.preview_audio_action(target, Some(position)).await,
            RoomAction::Join(id, via) => {
                let room = client
                    .join_room_by_id_or_alias(&RoomOrAliasId::parse(id.trim())?, via.as_slice())
                    .await?;
                self.open_joined(&room).await?;
                return Ok(json!(room.room_id()));
            }
            RoomAction::RoomInvitations { accept, rooms } => {
                let mut failures = Vec::new();
                for id in rooms {
                    let id = RoomId::parse(id)?;
                    let Some(room) = client.get_room(&id) else {
                        continue;
                    };
                    if room.state() != RoomState::Invited || room.is_space()
                        || !self.handle.state.read().unwrap().visible_other_rooms()
                            .any(|r| r.id == id.as_str() && r.membership == "invited")
                    {
                        continue;
                    }
                    let result = if accept {
                        room.join().await
                    } else {
                        room.leave().await
                    };
                    if let Err(error) = result {
                        failures.push(format!("{id}: {error}"));
                    }
                }
                if !failures.is_empty() {
                    self.synced(true).await?;
                    anyhow::bail!(
                        "Could not update these invitations: {}",
                        failures.join("; ")
                    );
                }
            }
            RoomAction::Knock(id, reason, via) => {
                ensure!(!account.guest, "sign in to request room membership");
                client
                    .knock(
                        RoomOrAliasId::parse(id.trim())?,
                        Some(reason).filter(|s| !s.is_empty()),
                        via.into_iter().collect(),
                    )
                    .await?;
            }
            RoomAction::Leave(intent) => Box::pin(intent.execute(&self.handle, client)).await?,
            RoomAction::ResumeRoomQueue(id) => {
                let room = client.get_room(&RoomId::parse(id)?).context("room not found")?;
                ensure!(room.state() == RoomState::Joined, "you have already left");
                ensure!(client.send_queue().is_enabled(), "Sending is paused for this account.");
                room.send_queue().set_enabled(true);
                return Ok(Value::Null);
            }
            RoomAction::DiscardFailed(id, transaction) => {
                let room = client.get_room(&RoomId::parse(id)?).context("room not found")?;
                super::leaving::discard_failed(&room, &transaction).await?;
                return Ok(Value::Null);
            }
            RoomAction::LeaveFromSettings { room, selection: None } => {
                return Box::pin(super::leaving::options(&self.handle, client, &room)).await;
            }
            RoomAction::LeaveFromSettings { room, selection: Some(selection) } => {
                return Box::pin(self.leave_from_settings(room, selection)).await;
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

    pub(super) async fn open_joined(&mut self, room: &matrix_sdk::Room) -> Result<()> {
        wait_for_creation(room).await?;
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

// createRoom and join can return before sync delivers m.room.create.
// Wait before checking the room type or the creator's posting permissions.
pub(super) async fn wait_for_creation(room: &matrix_sdk::Room) -> Result<()> {
    let mut updates = room.subscribe_info();
    tokio::time::timeout(std::time::Duration::from_secs(30), async {
        while room.create_content().is_none() {
            updates.next().await.context("room state subscription closed")?;
        }
        Ok(())
    })
    .await
    .context("joined successfully; still waiting for the room state")?
}

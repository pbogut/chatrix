mod aliases;
mod analytics;
mod breadcrumbs;
mod recent_emoji;
mod bridges;
mod bulk_redaction;
mod dehydration;
mod directory;
pub use directory::Lookup;
mod dm_trust;
mod drafts;
pub(crate) use drafts::Submission;
mod edit_history;
mod files;
pub use edit_history::EditRequest;
mod session_reminders;
pub use session_reminders::SessionReminder;
mod third_party_ids;
mod third_party_invites;
pub use third_party_ids::{IdentifierEdit, PasswordReset};
mod identity;
mod identity_directory;
pub use identity_directory::DirectoryReview;
mod invite_policy;
pub use invite_policy::InviteRule;
mod direct_leave;
mod leaving;
pub(crate) use leaving::leave_search_key;
mod media_policy;
mod membership;
mod sender_profiles;
mod mention_images;
mod messages;
mod pin_reads;
mod mjolnir;
mod navigation;
pub(crate) use navigation::PreviewAudioTarget;
mod notifications;
pub(crate) use notifications::{
    grouped_settings, keyword_settings, message_notification_modes, room_notification_mode,
};
mod people;
mod polls;
mod presence;
pub use messages::MessageAction;
mod profile_editor;
mod registration;
pub use registration::Register;
mod roles;
pub use roles::RoleChange;
mod room_access;
mod room_creation;
mod rooms;
pub(crate) mod panel_history;
mod space_links;
mod space_people;
mod space_tree;
mod search;
mod secret_storage;
mod send_failures;
mod send_timing;
pub(crate) mod source_editor;
mod thread_activity;
mod threads;
mod versions;
mod widgets;
pub(crate) mod stickers;
pub(crate) mod widget_permissions;
pub(crate) mod widget_relay;
mod integrations;
mod terms;
pub use integrations::{Manager as IntegrationManager, ManagerScreen};
pub use widgets::LayoutChange as WidgetLayoutChange;
mod url_previews;
mod effects;
pub(crate) use effects::is_effect;
mod developer_tools;
mod timezone_profile;
pub use developer_tools::Tool as DeveloperTool;
mod verification_qr;
pub(crate) use verification_qr::render as qr_image;
pub(crate) mod login_qr;
mod timeline_filter;
pub use people::{People, Profile};
pub use profile_editor::{EditTarget, ProfileEdit};
pub use rooms::{NewRoomAccess, OtherRoom, ReadPosition, RoomAction, SpaceLink};

use crate::{
    config::{SavedRoomPanel, Selection, write_file},
    desktop::{DeviceNotificationChange, DeviceNotifications},
    session::Account,
};
use anyhow::{Context, Result, bail, ensure};
use futures_util::StreamExt;
use matrix_sdk::{
    RoomMemberships,
    config::SyncSettings,
    encryption::verification::{VerificationRequest, VerificationRequestState},
    ruma::{
        RoomId,
        events::{
            key::verification::{VerificationMethod, request::ToDeviceKeyVerificationRequestEvent},
            room::message::{MessageType, OriginalSyncRoomMessageEvent, RoomMessageEventContent},
            space::child::SpaceChildEventContent,
        },
    },
};
use matrix_sdk_ui::{
    Timeline,
    timeline::{EventSendState, RoomExt, TimelineItem},
};
use serde::Serialize;
use serde_json::{Value, json};
use std::{
    path::PathBuf,
    sync::{Arc, RwLock},
    time::Duration,
};
use tokio::{
    sync::{mpsc, oneshot},
    task::JoinHandle,
};

#[derive(Clone, Default, PartialEq, Serialize, serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum RoomListPage {
    #[default]
    Rooms,
    Directory,
    StartChat,
    CreateRoom,
    CreatePublicRoom { name: String, request: String },
    CreateSpace,
    SpacePreferences(String),
    SpaceContents(String),
    InviteTo(String),
    CreateRoomIn(String),
    CreateSpaceIn(String),
    Invitation(String),
    LinkedRoom(navigation::LinkedRoom),
}

#[derive(Serialize, serde::Deserialize)]
struct SavedSelection {
    #[serde(flatten)]
    selection: Selection,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    preview: Option<navigation::LinkedRoom>,
}

#[derive(Clone, PartialEq, Serialize)]
pub struct Room {
    #[serde(rename = "leaveVersion")]
    leave: Option<direct_leave::LeaveIntent>,
    #[serde(flatten)]
    pub activity: rooms::Activity,
    #[serde(rename = "sectionTags")]
    pub section_tags: Vec<String>,
    pub access: room_access::RoomAccess,
    pub id: String,
    pub name: String,
    pub space: bool,
    #[serde(rename = "spacePeople")]
    pub space_people: Option<space_people::SpacePeople>,
    pub children: Vec<String>,
    #[serde(rename = "childLinks")]
    pub child_links: std::collections::BTreeMap<String, rooms::ChildLink>,
    #[serde(rename = "canManageChildren")]
    pub can_manage_children: bool,
    #[serde(rename = "canOpenSpaceSettings")]
    pub can_open_space_settings: bool,
    #[serde(rename = "canInvite")]
    pub can_invite: bool,
    #[serde(rename = "canInviteByEmail")]
    pub can_invite_by_email: bool,
    pub avatar: Option<String>,
    pub topic: String,
    #[serde(rename = "formattedTopic")]
    pub formatted_topic: Option<String>,
    #[serde(rename = "canonicalAlias")]
    pub canonical_alias: Option<String>,
    #[serde(rename = "altAliases")]
    pub alt_aliases: Vec<matrix_sdk::ruma::OwnedRoomAliasId>,
    #[serde(rename = "activeMemberCount")]
    pub active_member_count: u64,
    #[serde(skip)]
    pub joined_member_count: u64,
    #[serde(skip)]
    pub show_media_previews: bool,
    #[serde(skip)]
    pub media_preview_override: media_policy::Policy,
    pub direct: bool,
    pub muted: bool,
    #[serde(rename = "dmPartner")]
    pub dm_partner: Option<String>,
    #[serde(rename = "dmPartnerName")]
    pub dm_partner_name: Option<String>,
    #[serde(rename = "dmPresence")]
    pub dm_presence: Option<presence::Presence>,
    #[serde(rename = "callRoom")]
    pub call_room: bool,
    #[serde(rename = "pinnedEvents")]
    pub pinned_events: Vec<String>,
    #[serde(rename = "canPin")]
    pub can_pin: bool,
    #[serde(rename = "canReact")]
    pub can_react: bool,
    #[serde(rename = "canVote")]
    pub can_vote: bool,
    #[serde(rename = "canSendMessages")]
    pub can_send_messages: bool,
    #[serde(rename = "canNotifyRoom")]
    pub can_notify_room: bool,
    #[serde(rename = "canRedactOwn")]
    pub can_redact_own: bool,
    #[serde(rename = "canRedactOthers")]
    pub can_redact_others: bool,
}
#[derive(Clone, PartialEq, Serialize)]
pub struct Member {
    pub id: String,
    pub name: String,
    pub avatar: Option<String>,
}
#[derive(Clone, PartialEq, Serialize)]
pub struct RoomMember {
    #[serde(flatten)]
    pub person: Member,
    pub role: Option<&'static str>,
    #[serde(skip)]
    pub power: roles::ProfilePower,
    pub presence: Option<presence::Presence>,
}
#[derive(Clone, Serialize)]
struct MembershipNotice {
    kind: &'static str,
    target: String,
    name: Option<String>,
    reason: Option<String>,
}
#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct Reader {
    user_id: String,
    timestamp: Option<u64>,
}

#[derive(Clone, Serialize)]
struct ReactionGroup {
    key: String,
    shortcode: Option<&'static str>,
    senders: Vec<String>,
}

#[derive(Clone, Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Row {
    pub divider: Option<&'static str>,
    pub state_event_type: Option<String>,
    #[serde(skip)]
    profile_change: Option<Arc<sender_profiles::Change>>,
    pub self_join: bool,
    membership: Option<MembershipNotice>,
    third_party_invite: Option<third_party_invites::Notice>,
    widget_change: Option<widgets::Notice>,
    verification_recipient: Option<String>,
    pin_change: Option<messages::PinChange>,
    #[serde(skip)]
    pin_preview: Option<String>,
    pub encryption_change: Option<&'static str>,
    pub hidden_by_policy: bool,
    #[serde(skip)]
    notice: timeline_filter::Notice,
    pub id: String,
    pub sender: String,
    pub body: String,
    pub formatted_body: Option<String>,
    #[serde(skip)]
    preview_urls: Vec<String>,
    pub has_preview_links: bool,
    #[serde(skip)]
    was_encrypted: bool,
    pub emoji_only: bool,
    pub highlighted: bool,
    pub emote: bool,
    pub sticker: bool,
    pub status: String,
    pub name: String,
    pub avatar: Option<String>,
    pub image: Option<String>,
    pub large_image: Option<String>,
    pub animated_image: Option<String>,
    pub attachment: Option<crate::media::Download>,
    pub dimensions: Option<(u64, u64)>,
    pub location: Option<(f64, f64)>,
    #[serde(skip)]
    forward_location: Option<String>,
    pub timestamp: Option<u64>,
    pub event_id: Option<String>,
    #[serde(skip)]
    local_transaction: Option<matrix_sdk::ruma::OwnedTransactionId>,
    pub editable: bool,
    pub edit_body: Option<String>,
    pub room_mentions: Vec<usize>,
    pub own: bool,
    pub edited: bool,
    pub edited_at: Option<u64>,
    #[serde(skip)]
    edit_id: Option<String>,
    pub message: bool,
    pub reply_to: Option<String>,
    pub related_event: Option<String>,
    pub external_url: Option<String>,
    pub thread_root: Option<String>,
    thread_summary: Option<threads::RootSummary>,
    pub poll: Option<polls::Poll>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub poll_end: Option<polls::Poll>,
    pub reactions: std::collections::BTreeMap<String, usize>,
    reaction_groups: Vec<ReactionGroup>,
    pub own_reactions: Vec<String>,
    pub failed_reaction_count: usize,
    pub read_by: Vec<String>,
    read_receipts: Vec<Reader>,
}

// The persistent vector moves chunks of 64 elements while growing. Store a
// pointer per item so loading history doesn't put 64 full rows on the stack.
pub(crate) type Rows = imbl::Vector<Arc<Row>>;

#[derive(Default)]
pub struct RoomSearchRequest {
    pub revision: u32,
    pub initial_query: Option<String>,
    context: std::collections::BTreeMap<matrix_sdk::ruma::OwnedRoomId, search::ContextFilter>,
    redacted: search::Redactions,
}

#[derive(Default)]
pub struct State {
    pub guest: bool,
    pub analytics_host: Option<String>,
    pub analytics_owner: String,
    pub privacy_policy_url: Option<String>,
    pub analytics: Option<analytics::Consent>,
    pub integration_provisioning: Option<bool>,
    pub widget_permission: Option<widget_permissions::Prompt>,
    widget_source: Option<widget_relay::Source>,
    pub integration_manager: Option<integrations::Manager>,
    pub sticker_picker: Option<stickers::Picker>,
    pub report_notice: Option<String>,
    pub user_notice: Option<crate::config::UserNotice>,
    pub reduced_motion: bool,
    room_effect: Option<effects::Active>,
    pub update: Option<crate::updates::Update>,
    pub window_settings: crate::desktop::WindowSettings,
    #[cfg(target_os = "linux")]
    pub startup: Option<crate::desktop::autostart::Startup>,
    pub restart_requested: bool,
    pub trusted_recipients_only: bool,
    pub(crate) room_creation: room_creation::RoomCreationPolicy,
    pub persistent_search: bool,
    pub event_indexing: Option<bool>,
    pub(crate) search_crawl: search::CrawlProgress,
    pub crawler_delay_ms: Option<u32>,
    pub search_storage_error: Option<String>,
    pub search_reset_id: Option<String>,
    pub identity_server: Option<String>,
    dehydration_envelope: Option<Value>,
    dehydration_error: String,
    show_labs_settings: bool,
    video_rooms_config: Option<bool>,
    grouped_notifications_default: Option<bool>,
    pub bridge_state_config: Option<bool>,
    pub mjolnir_config: Option<bool>,
    pub policy_lists: mjolnir::Lists,
    policy_reveals: mjolnir::Reveals,
    pub push_rules_revision: u64,
    pub push_rules: Option<matrix_sdk::ruma::push::Ruleset>,
    pub desktop_settings: crate::desktop::NotificationSettings,
    desktop_notifications_supported: bool,
    notification_prompt_title: Option<&'static str>,
    device_notifications: Option<DeviceNotifications>,
    pub desktop_notices: Vec<crate::desktop::Notice>,
    pub private_receipts_supported: Option<bool>,
    pub space_listing_supported: Option<bool>,
    pub timezone_publishing_supported: Option<bool>,
    url_preview_server: Option<bool>,
    account_url_previews: Option<bool>,
    pub room_state_revision: u64,
    // Record successful responses until a sync started after the POST returns.
    pending_knocks: std::collections::HashMap<String, Option<std::time::Instant>>,
    pub narrow_navigation: bool,
    space_selection_revision: u64,
    pub room_list_page: RoomListPage,
    pub preview_update: Option<navigation::PreviewUpdate>,
    pub(crate) preview_generation: u64,
    pub(crate) preview_images: std::collections::BTreeMap<String, Value>,
    preview_tracks: std::collections::BTreeMap<String, navigation::PreviewTrack>,
    pub(crate) preview_audio: Option<String>,
    pub(crate) preview_video: Option<Value>,
    preview_revision: u64,
    preview_pages: std::collections::BTreeSet<String>,
    preview_event: Option<matrix_sdk::ruma::OwnedEventId>,
    pub room_switcher_open: bool,
    forward: Option<messages::ForwardTarget>,
    edit_history: Option<edit_history::Target>,
    edit_revision: u64,
    pub focus_draft: Option<crate::media::AttachmentTarget>,
    pub account_menu_open: bool,
    pub space_rail_expanded: bool,
    pub room_panel: Option<RoomPanel>,
    pub has_room_panel: bool,
    pub has_widget_panel: bool,
    room_list_size: Option<(f32, crate::config::Resize)>,
    pub pinned_rows: Rows,
    gallery: Option<files::Gallery>,
    pub room_widgets: Option<widgets::RoomWidgets>,
    pub inline_widget: Option<crate::widget_viewer::Inline>,
    pub threads: threads::ThreadPage,
    pub thread_activity: Vec<thread_activity::RoomActivity>,
    pub conversation: Option<threads::Conversation>,
    pub appearance: crate::appearance::Appearance,
    pub setting_defaults: crate::config::SettingDefaults,
    pub configured_directories: Vec<String>,
    pub preferences: crate::preferences::AccountPreferences,
    recently_viewed: breadcrumbs::History,
    pub emoji_history: recent_emoji::History,
    pub system_dark: bool,
    pub avatar_upload: Option<(usize, usize)>,
    pub contacts: std::collections::BTreeMap<String, String>,
    pub ignored_users: Vec<String>,
    pub invite_policy: invite_policy::Policy,
    pub media_event_overrides: Option<crate::preferences::SettingFlags>,
    pub account_media_previews: media_policy::Policy,
    pub profile: Option<Profile>,
    pub rooms: Vec<Room>,
    pub send_failures: send_failures::SendFailures,
    pub other_rooms: Vec<OtherRoom>,
    awaiting_leave_sync: std::collections::HashSet<String>,
    applying_leave_updates: std::collections::HashMap<String, direct_leave::LeaveUpdate>,
    leave_sync_sequence: u64,
    leave_refresh_needed: bool,
    pub selection: Selection,
    pub members: Vec<RoomMember>,
    pub invited_members: Vec<Member>,
    pub third_party_invites: Vec<third_party_invites::Invitation>,
    pub dm_trust: Option<dm_trust::Trust>,
    pub typing_users: std::collections::HashMap<
        matrix_sdk::ruma::OwnedRoomId,
        Vec<matrix_sdk::ruma::OwnedUserId>,
    >,
    typing_sender: Option<
        tokio::sync::watch::Sender<Option<(matrix_sdk::ruma::OwnedRoomId, std::time::Instant)>>,
    >,
    pub rows: Rows,
    filtered_rows: std::sync::OnceLock<Rows>,
    room_visibility: timeline_filter::RoomVisibility,
    pending_visibility: std::collections::HashMap<String, timeline_filter::PendingVisibility>,
    pending_room_media: media_policy::PendingRoomMedia,
    pending_explorer_overrides: developer_tools::PendingOverrides,
    context_profiles: sender_profiles::ContextProfiles,
    pub navigation: navigation::TimelineNavigation,
    timeline_includes_threads: bool,
    read_marker: Option<navigation::ReadMarker>,
    pub poll_history: Option<polls::History>,
    history_votes: polls::HistoryVotes,
    poll_watch: Option<polls::Watch>,
    pub room_search_request: Option<RoomSearchRequest>,
    pub draft: Option<drafts::TextDraft>,
    pending_drafts: drafts::PendingDrafts,
    send_history: std::collections::HashMap<crate::media::AttachmentTarget, std::collections::VecDeque<(String, Vec<usize>)>>,
    pub user: String,
    pub identity: Option<Member>,
    pub can_change_avatar: bool,
    pub account_management: Option<String>,
    pub device: String,
    pub devices: Vec<String>,
    pub session_reminders: session_reminders::Reminders,
    default_key: secret_storage::DefaultKey,
    pub verified: bool,
    pub can_pair_qr: bool,
    pub login_qr_availability: login_qr::Availability,
    pub login_qr: Option<login_qr::Progress>,
    pub verification: Value,
    pub verification_image: Option<Arc<gpui::Image>>,
    pub ready: bool,
    pub browser_login_url: Option<String>,
    pub connection: &'static str,
    pub notice: String,
}

#[derive(Clone, Copy, serde::Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum RoomPanel {
    Info,
    Extensions,
    Files,
    People,
    Pins,
    Threads,
    Timeline,
}

impl State {
    pub fn missing_recovery_key(&self) -> bool {
        self.default_key == secret_storage::DefaultKey::Missing
    }

    // The pinned timeline can lag behind room state during a fetch, or
    // retain its previous rows if none of the new pins can be loaded.
    pub fn loaded_pins(&self) -> impl Iterator<Item = &Arc<Row>> {
        let ids = self.rooms.iter().find(|room| room.id == self.selection.room)
            .map(|room| room.pinned_events.as_slice()).unwrap_or_default();
        let ids = &ids[..ids.len().min(pin_reads::PIN_LIMIT)];
        self.pinned_rows.iter().filter(move |r| r.event_id.as_ref().is_some_and(|id| ids.contains(id))
            && !self.ignored_users.contains(&r.sender))
    }

    pub fn pinned_previews(&self) -> Value {
        let mut pins: Vec<_> = self.loaded_pins()
            .filter(|row| !self.hidden_by_policy(&self.selection.room, &row.sender, None)).collect();
        pins.sort_by_key(|row| row.timestamp);
        Value::Array(pins.into_iter().map(|row| json!({
            "eventId": row.event_id, "body": row.pin_preview, "threadRoot": row.thread_root,
        })).collect())
    }

    pub fn configured_language(&self) -> Option<crate::desktop::Language> {
        self.setting_defaults.language.as_deref().and_then(|code| serde_json::from_value(code.into()).ok())
    }

    fn saved_selection(&self) -> SavedSelection {
        SavedSelection {
            selection: self.selection.clone(),
            preview: match &self.room_list_page {
                RoomListPage::LinkedRoom(link) => Some(link.clone()),
                _ => None,
            },
        }
    }

    fn low_bandwidth(&self) -> bool {
        self.appearance.low_bandwidth(&self.setting_defaults)
    }

    pub fn selected_room_can_send_messages(&self) -> Option<bool> {
        self.rooms.iter().find(|room| room.id == self.selection.room)
            .map(|room| !self.guest && room.can_send_messages)
    }

    pub fn composer_available(&self) -> bool {
        !matches!(self.room_list_page, RoomListPage::LinkedRoom(_))
            && self.selected_room_can_send_messages() == Some(true)
    }

    fn sends_typing(&self) -> bool {
        !self.low_bandwidth()
            && !self.appearance.dont_send_typing
                .or(self.preferences.dont_send_typing)
                .or(self.setting_defaults.dont_send_typing)
                .unwrap_or(false)
            && self.composer_available()
    }

    pub fn shows_typing(&self) -> bool {
        self.appearance.show_typing
            .or(self.preferences.show_typing)
            .or(self.setting_defaults.show_typing)
            .unwrap_or(true)
    }

    fn clear_disabled_typing(&self) {
        if !self.sends_typing() && let Some(sender) = &self.typing_sender {
            sender.send_replace(None);
        }
    }

    fn update_room_mutes(&mut self) {
        for room in &mut self.rooms {
            room.muted = self
                .push_rules
                .as_ref()
                .is_some_and(|rules| room_notification_mode(rules, &room.id) == "mute");
        }
    }
    fn all_rooms_in_home(&self) -> bool {
        self.appearance.all_rooms_in_home.unwrap_or(self.preferences.sidebar.all_rooms_in_home)
    }

    fn update_sidebar_groups(&mut self) -> bool {
        let groups = self.appearance.meta_spaces.as_ref()
            .or(self.preferences.meta_spaces.as_ref())
            .or(self.setting_defaults.meta_spaces.as_ref());
        let sidebar = &mut self.preferences.sidebar;
        sidebar.set_groups(groups);
        let selected = &mut self.selection.space;
        if matches!(selected.as_str(), "home-space" | "orphans-space" | "video-rooms-space")
            && !sidebar.includes_space(selected)
        {
            *selected = if sidebar.home { "home-space".into() } else { String::new() };
            return true;
        }
        false
    }

    pub fn sidebar(&self) -> Value {
        let mut sidebar = json!(self.preferences.sidebar);
        // A restored store can populate the list before sync connects. On a
        // fresh device, sync can connect before the summaries are built.
        sidebar["roomsReady"] = json!(self.room_state_revision != 0);
        sidebar["spaceSelectionRevision"] = json!(self.space_selection_revision);
        sidebar["chatDialogOpen"] = json!(self.room_switcher_open || self.edit_history_open()
            || self.forward.is_some() || self.profile.is_some());
        let announcements = self.appearance.announcements.as_ref()
            .or(self.preferences.announcements.as_ref())
            .or(self.setting_defaults.announcements.as_ref());
        sidebar["sectionsAnnouncementSeen"] = json!(announcements
            .and_then(|flags| flags.get("room_list_section")).copied().unwrap_or(false));
        sidebar["accountAllRoomsInHome"] = json!(self.preferences.sidebar.all_rooms_in_home);
        sidebar["allRoomsInHome"] = json!(self.all_rooms_in_home());
        sidebar["allRoomsInHomeDeviceOverride"] = json!(self.appearance.all_rooms_in_home.is_some());
        sidebar
    }

    pub fn space_order(&self) -> Vec<&str> {
        let sidebar = &self.preferences.sidebar;
        let mut order: Vec<_> = ["home-space", "orphans-space", "video-rooms-space"]
            .into_iter()
            .filter(|id| sidebar.includes_space(id))
            .collect();
        if !sidebar.home {
            order.push("");
        }
        order.extend(space_tree::roots(&self.rooms));
        order
    }

    pub fn labs_flags_visible(&self) -> bool {
        self.show_labs_settings || self.appearance.developer_mode(&self.preferences, &self.setting_defaults)
    }

    // Element demotes an explicitly disabled beta to an experimental flag.
    // Its device override still takes precedence over the deployment default.
    pub fn notification_lab_visible(&self) -> bool {
        self.grouped_notifications_default != Some(false) || self.labs_flags_visible()
    }

    pub fn labs_visible(&self) -> bool {
        !self.guest && (self.video_rooms_config != Some(false) || self.notification_lab_visible())
    }

    pub fn mjolnir_enabled(&self) -> bool {
        !self.guest && self.mjolnir_config
            .or(self.appearance.mjolnir)
            .unwrap_or(false)
    }
    pub fn bridge_state_enabled(&self) -> bool {
        !self.guest && self.bridge_state_config
            .or(self.appearance.bridge_state)
            .unwrap_or(false)
    }
    pub fn media_row(&self, room: &str, event: &str) -> Option<&Row> {
        if self.selection.room != room {
            return None;
        }
        self.rows
            .iter()
            .chain(self.gallery.iter().flat_map(|g| &g.rows))
            .chain(self.loaded_pins())
            .chain(self.conversation.iter().flat_map(|c| &c.rows))
            .find(|r| r.event_id.as_deref() == Some(event))
            .filter(|r| !self.ignored_users.contains(&r.sender) && !self.hidden_by_policy(room, &r.sender, Some(event)))
            .map(AsRef::as_ref)
    }

    pub fn download(&self, room: &str, event: &str) -> Option<&crate::media::Download> {
        self.media_row(room, event)?.attachment.as_ref()
    }

    pub fn preview_visible(&self, room: &str, sender: &str, event: Option<&str>) -> bool {
        event.and_then(|id| self.media_event_overrides.as_ref()?.get(id)).copied().unwrap_or_else(||
            sender == self.user || self.rooms.iter().any(|r| r.id == room && r.show_media_previews)
                || (matches!(&self.room_list_page, RoomListPage::LinkedRoom(link) if link.room.as_str() == room)
                    && self.account_media_previews.media_previews.as_ref().is_none_or(|policy|
                        matches!(policy, matrix_sdk::ruma::events::media_preview_config::MediaPreviews::On))))
    }

    pub fn image_attachment(&self, room: &str, event: &str) -> Option<&Row> {
        self.media_row(room, event).filter(|r| r.large_image.is_some()
            && r.attachment.as_ref().is_some_and(|file| !file.audio && !file.video)
            && self.preview_visible(room, &r.sender, Some(event)))
    }

    pub fn grouped_notifications(&self) -> bool {
        self.desktop_settings
            .grouped
            .or(self.grouped_notifications_default)
            .unwrap_or(false)
    }
    pub fn showing_live_chat(&self) -> bool {
        !matches!(self.room_list_page, RoomListPage::LinkedRoom(_))
            && self.room_search_request.is_none() && !self.navigation.historical
            && !self.widget_hides_chat()
    }

    pub fn desktop_banners_enabled(&self) -> bool {
        self.desktop_settings.enabled.or(self.setting_defaults.desktop_notifications)
            .unwrap_or_else(|| self.push_enabled())
    }
    pub fn device_notifications_enabled(&self) -> Option<bool> {
        self.device_notifications.map(DeviceNotifications::enabled)
    }
    fn push_enabled(&self) -> bool {
        self.push_rules.as_ref().and_then(|rules| rules.override_.get(".m.rule.master"))
            .is_some_and(|rule| !rule.enabled || rule.actions.iter().any(|a| a.should_notify()))
    }
    pub fn notification_prompt(&self) -> Option<&'static str> {
        self.notification_prompt_title.filter(|_| self.desktop_notifications_supported
            && !self.desktop_settings.prompt_hidden && !self.desktop_banners_enabled() && self.push_enabled())
    }

    pub fn stickers_enabled(&self) -> bool {
        self.setting_defaults.widgets != Some(false) && self.appearance.show_stickers_button
            .or(self.preferences.show_stickers_button).or(self.setting_defaults.show_stickers_button).unwrap_or(true)
    }

    pub fn send_public_receipts(&self) -> bool {
        self.appearance.send_public_receipts(
            &self.preferences, &self.setting_defaults, self.private_receipts_supported,
        )
    }

    pub fn scoped_settings(&self, room: Option<&str>) -> Value {
        let mut settings = self.appearance.scoped_settings(
            &self.preferences, &self.setting_defaults, self.private_receipts_supported,
        );
        self.add_preview_settings(&mut settings, room);
        if self.guest {
            settings["enableWidgetScreenshots"]["locked"] = true.into();
            settings["enableWidgetScreenshots"]["effective"] = false.into();
            settings["enableWidgetScreenshots"]["lockReason"] = "Sign in to use widget screenshots.".into();
        }
        self.appearance.room_sections.add_settings(&mut settings, &self.preferences.room_sections,
            &self.setting_defaults.room_sections, self.guest);
        let defaults = &self.setting_defaults;
        for (key, configured) in [
            ("UIFeature.roomHistorySettings", defaults.room_history_settings),
            ("UIFeature.urlPreviews", defaults.url_previews_feature),
            ("UIFeature.widgets", defaults.widgets),
            ("UIFeature.locationSharing", defaults.location_sharing),
            ("UIFeature.deactivate", defaults.deactivate),
            ("UIFeature.registration", defaults.registration),
            ("UIFeature.passwordReset", defaults.password_reset),
            ("UIFeature.feedback", defaults.feedback),
            ("UIFeature.shareQrCode", defaults.share_qr_code),
            ("UIFeature.shareSocial", defaults.share_social),
            ("UIFeature.thirdPartyId", defaults.third_party_id),
            ("UIFeature.identityServer", defaults.identity_server),
            ("UIFeature.advancedSettings", defaults.advanced_settings),
            ("UIFeature.advancedEncryption", defaults.advanced_encryption),
            ("UIFeature.timelineEnableRelativeDates", defaults.relative_dates),
            ("UIFeature.allowCreatingPublicSpaces", defaults.allow_public_spaces),
            ("UIFeature.allowCreatingPublicRooms", defaults.allow_public_rooms),
        ] {
            settings[key] = json!({
                "type":"boolean", "scopes":["config"], "default":true,
                "config":configured, "effective":configured.unwrap_or(true),
            });
        }
        settings["Performance.addSendMessageTimingMetadata"] = json!({
            "type":"boolean", "scopes":["config"], "default":false,
            "config":defaults.send_timing, "effective":defaults.send_timing.unwrap_or(false),
        });
        let widgets_enabled = self.setting_defaults.widgets != Some(false);
        settings["integrationProvisioning"] = json!({
            "type":"boolean", "scopes":["account"], "default":true,
            "account":self.integration_provisioning,
            "effective":widgets_enabled && self.integration_provisioning.unwrap_or(true),
            "locked":!widgets_enabled || self.guest,
            "lockReason":"Managing integrations requires a signed-in account and widgets enabled by the deployment.",
        });
        let zone = self.appearance.user_timezone.as_deref();
        let publish = self.appearance.user_timezone_publish;
        settings["userTimezone"] = json!({
            "type":"string", "scopes":["device"], "default":"",
            "device":zone, "effective":zone.unwrap_or_default(),
        });
        settings["userTimezonePublish"] = json!({
            "type":"boolean", "scopes":["device"], "default":false,
            "device":publish, "effective":publish.unwrap_or(false),
            "locked":self.guest || (self.timezone_publishing_supported != Some(true)
                && publish.is_none() && !self.appearance.removing_timezone()),
            "lockReason":"Publishing requires a homeserver that allows timezone profile fields.",
        });
        self.analytics_settings(&mut settings);
        settings["deviceClientInformationOptIn"] = json!({
            "type":"boolean", "scopes":["account"], "default":false,
            "account":self.preferences.record_client_info,
            "effective":self.preferences.record_client_info.unwrap_or(false),
            "locked":self.guest || self.analytics_host.is_none(),
            "lockReason":"Session recording requires a signed-in account and a configured analytics service.",
        });
        let desktop = self.desktop_settings;
        settings["deviceNotificationsEnabled"] = json!({
            "type":"boolean", "scopes":["device"], "default":true,
            "device":self.device_notifications.and_then(DeviceNotifications::choice),
            "effective":self.device_notifications_enabled(),
            "locked":self.guest || self.device_notifications.is_none(),
            "lockReason":"Waiting for a signed-in notification target.",
        });
        settings["notificationsEnabled"] = json!({
            "type":"boolean", "scopes":["device", "config"], "default":false,
            "device":desktop.enabled, "config":self.setting_defaults.desktop_notifications,
            "effective":self.desktop_banners_enabled(),
        });
        for (key, device, effective) in [
            ("notificationBodyEnabled", desktop.show_body, desktop.show_body()),
            ("audioNotificationsEnabled", desktop.sound, desktop.sound()),
        ] {
            settings[key] = json!({
                "type":"boolean", "scopes":["device"], "default":true,
                "device":device, "effective":effective,
            });
        }
        let inspected = room.and_then(|id| self.rooms.iter().find(|r| r.id == id));
        self.add_panel_settings(&mut settings, inspected);
        #[cfg(target_os = "linux")]
        if let Some(mode) = self.startup {
            settings["Electron.autoLaunch"] = json!({
                "type":"enum", "scopes":["platform"], "default":"disabled",
                "choices":["enabled", "disabled", "minimised"],
                "platform":mode, "effective":mode,
            });
        }
        self.window_settings.add_settings(&mut settings);
        settings["language"] = self.window_settings.language_setting(self.configured_language());
        self.invite_policy.add_settings(&mut settings, self.guest);
        settings["breadcrumb_rooms"] = self.visit_setting();
        settings["recent_emoji"] = self.emoji_history.setting(self.guest);
        settings["room_directory_servers"] = json!({
            "type":"serverNames", "scopes":["account"], "default":[],
            "account":self.preferences.directory_servers,
            "effective":self.preferences.directory_servers.as_deref().unwrap_or_default(),
            "locked":self.guest, "lockReason":"Sign in to edit directory servers.",
        });
        settings[crate::preferences::RECENT_SEARCHES] = json!({
            "type":"roomIds", "scopes":["account"], "default":[],
            "account":self.preferences.recent_room_searches,
            "effective":self.preferences.recent_room_searches.as_deref().unwrap_or_default(),
            "locked":self.guest, "lockReason":"Sign in to edit recent searches.",
        });
        settings[crate::preferences::POLICY_ROOMS] = json!({
            "type":"roomIds", "scopes":["account"], "default":[],
            "account":self.preferences.policy_rooms,
            "effective":self.preferences.policy_rooms.as_deref().unwrap_or_default(),
            "locked":self.guest, "lockReason":"Sign in to edit moderation lists.",
        });
        settings[crate::preferences::PERSONAL_POLICY_ROOM] = json!({
            "type":"string", "scopes":["account"], "default":null,
            "account":self.preferences.personal_policy_room,
            "effective":self.preferences.personal_policy_room,
            "locked":self.guest, "lockReason":"Sign in to edit your personal moderation list.",
        });
        settings["mediaPreviewConfig"] = self.account_media_previews.setting(
            inspected.filter(|r| !r.space).map(|r| &r.media_preview_override), self.guest,
        );
        settings["showMediaEventIds"] = json!({
            "type":"booleanMap", "scopes":["device"], "default":{},
            "device":self.media_event_overrides,
            "effective":self.media_event_overrides.as_ref().unwrap_or(&Default::default()),
        });
        let saved = self.selection.widths.get("rooms").copied().unwrap_or_default();
        let size = self.room_list_size.map(|(default, range)| saved.resolve(default, range));
        let reason = "The current layout has no resizable room list.";
        settings["RoomList.panelSize"] = json!({
            "type":"integer", "scopes":["device"], "default":null,
            "minimum":self.room_list_size.map(|(_, range)| range.min.ceil()),
            "maximum":self.room_list_size.map(|(_, range)| range.max.floor()),
            "device":saved.width, "effective":size.map(|size| size.width),
            "locked":size.is_none(), "lockReason":reason,
        });
        settings["RoomList.isPanelCollapsed"] = json!({
            "type":"boolean", "scopes":["device"], "default":false,
            "device":saved.collapsed, "effective":saved.collapsed.unwrap_or(false),
            "locked":size.is_none(), "lockReason":reason,
        });
        settings["ircDisplayNameWidth"] = self.appearance.irc_width_setting(inspected.map(|r| r.id.as_str()));
        settings["Spaces.showPeopleInSpace"] = space_people::SpacePeople::setting(
            inspected.and_then(|r| r.space_people.as_ref()),
            self.setting_defaults.show_people_in_space.unwrap_or(true),
        );
        settings["enableEventIndexing"] = json!({
            "type":"boolean", "scopes":["device"], "default":true,
            "device":self.event_indexing, "effective":self.event_indexing.unwrap_or(true),
            "locked":self.guest, "lockReason":"Sign in to change local message search.",
        });
        settings["crawlerSleepTime"] = json!({
            "type":"integer", "minimum":0, "maximum":u32::MAX, "scopes":["device"],
            "default":search::DEFAULT_DELAY_MS, "device":self.crawler_delay_ms,
            "effective":self.crawler_delay_ms.unwrap_or(search::DEFAULT_DELAY_MS),
            "locked":!self.persistent_search,
            "lockReason":"Enable the encrypted search index in Security & Privacy first.",
        });
        settings
    }
}

type Reply = oneshot::Sender<Result<Value>>;
enum Event {
    Flush(oneshot::Sender<()>),
    LoginQr(Result<()>),
    BrowserLogin(Result<crate::session::BrowserCallback>),
    Request(Command, Option<Reply>, Option<drafts::Submission>),
    Lookup { session: String, request: Lookup, reply: Reply },
    MessageEdits { session: String, room: String, row: String, request: EditRequest, reply: Reply },
    RecentMessages { room: String, user: String, confirmation: Option<(String, bool)>, reply: Reply },
    Synced(String, bool, presence::Updates, std::time::Instant, u64),
    RoomActivity(String, Option<matrix_sdk::ruma::OwnedRoomId>),
    RoomRedaction(String, matrix_sdk::ruma::OwnedRoomId),
    PollUpdates(String, matrix_sdk::ruma::OwnedRoomId, Vec<matrix_sdk::ruma::OwnedEventId>),
    TrustChanged(String),
    ProfileKeys(matrix_sdk::ruma::OwnedTransactionId),
    LatestRelease(String, Option<crate::updates::Update>),
    VisitsSaved(String, Vec<String>, Result<Vec<String>>),
    SpaceMembers(String),
    Incoming(String, VerificationRequest),
    SyncError(String, Option<String>),
    Revoked(String),
    AccountPreferences(String),
    IdentityServer(String),
    OwnProfile(String),
}
pub enum Command {
    DismissSessionReminder { device: String, reminder: SessionReminder, later: bool },
    OpenHome,
    PanelWidth(String, crate::config::SavedPanelWidth),
    RoomListWidth(Option<u32>),
    RoomListCollapsed(Option<bool>),
    IrcDisplayNameWidth { room: String, width: Option<u16>, require_open: bool },
    ShowRoomPanel(Option<RoomPanel>),
    PanelHistory { room: Option<String>, value: String },
    OpenRoomWidget(String, matrix_sdk::ruma::OwnedEventId),
    ReopenRoomPanel,
    RestoreRoomPanel,
    MoreThreads(String),
    FilterThreads { room: String, mine: bool },
    OpenThread(String, String),
    EarlierReplies(String, String),
    Send {
        room: String,
        root: Option<String>,
        body: String,
        markdown: bool,
        commands: bool,
        mentions: Option<Vec<usize>>,
        confirmed_invite: Option<(String, bool)>,
    },
    SetPin(String, String, bool),
    UnpinAll(String, Vec<String>),
    AccountPreference(String, String),
    SetAnalyticsConsent { device: String, enabled: Option<bool>, prompt: bool },
    IntegrationProvisioning(Option<bool>),
    LaunchManager { room: String, session: String, reviewed: IntegrationManager, terms: Option<Vec<terms::Term>>, screen:ManagerScreen },
    LaunchPicker { target:crate::media::AttachmentTarget, session:String, picker:stickers::Picker },
    ManagerRequest { viewer: String, request: Value, approved: bool },
    Message {
        room: String,
        row: String,
        action: MessageAction,
    },
    Room(RoomAction),
    Appearance(String, String),
    CheckAccountAvatar,
    EditProfile(EditTarget, ProfileEdit),
    People(People),
    Login(String, String, String),
    BrowserLogin { server: String, user: String, register: bool },
    CancelBrowserLogin,
    GrantLoginQr,
    ReviewLoginQr(PathBuf),
    StartLoginQr,
    AuthorizeLoginQr,
    CheckLoginCode(String),
    CancelLoginQr,
    PasswordReset(PasswordReset),
    Register(Register),
    GuestLogin(String),
    ReviewLogout,
    Logout,
    SelectRoom(String),
    OpenNotification(String),
    SelectSearchResult(String),
    ClearRoomSearches,
    RecordEmoji(String),
    OpenEvent(String, String),
    OpenReadMarker(String),
    DismissReadMarker(String, bool),
    OpenPollHistory(String),
    PollPermalink(String, String),
    ShowPollInRoom(String, String),
    EarlierPolls(String),
    VoteFromHistory { room: String, event: String, key: String, answers: Vec<String> },
    ClosePollHistory,
    ReturnToLive(String),
    Later(String),
    SelectSpace(String),
    ShowRoomListPage(RoomListPage),
    NavigateHistory { forward: bool },
    SetSpaceBranchExpanded(Vec<String>, bool),
    RemoveWidget { room: String, id: String, event: String },
    RevokeWidgetLoad { room: String, id: String, event: String },
    LoadWidget { room: String, event: String, session: String, origin: String, grant: bool, inline: bool },
    ChangeWidgetLayout { room: String, id: String, change: WidgetLayoutChange },
    PublishWidgetLayout(String),
    WidgetOpenIdPermissions(Option<String>),
    WidgetApprovals { room: String, scope: String, input: String },
    HideLinkPreviews { room: String, event: String, thread: Option<String>, hidden: bool },
    RoomUrlPreviews(String, Option<bool>),
    DeveloperTool(String, DeveloperTool),
    CreatePoll {
        target: crate::media::AttachmentTarget,
        question: String,
        answers: Vec<String>,
        hidden: bool,
    },
    ShareLocation {
        target: crate::media::AttachmentTarget,
        asset: matrix_sdk::ruma::events::location::AssetType,
        latitude: f64,
        longitude: f64,
        description: String,
    },
    SaveDraft { device: String, target: crate::media::AttachmentTarget },
    StoreMessageEdit { device: String, target: crate::media::AttachmentTarget },
    SendAttachment {
        target: crate::media::AttachmentTarget,
        draft: String,
        caption: String,
        mentions: Option<Vec<usize>>,
    },
    Earlier(String),
    EarlierFiles(String),
    Devices,
    ListSessions,
    About,
    ClearTimelineCache,
    SaveDiagnostics(String, PathBuf),
    RevealAccessToken,
    AccountNotifications(String),
    MessageNotificationMode(String, String),
    NotificationKeyword(String, String),
    GroupedNotification(String, String),
    NotificationTargets(Option<(String, bool)>),
    AccountIdentifiers(matrix_sdk::ruma::thirdparty::Medium, IdentifierEdit),
    ReviewIdentityServer(String),
    ReviewEmailInvite { room: String, address: String },
    ConfirmEmailInvite { room: String, session: String, body: Option<String>, invitation: identity_directory::EmailInvitation },
    AddressSharingStatus(DirectoryReview),
    RequestAddressSharing { review: DirectoryReview, medium: matrix_sdk::ruma::thirdparty::Medium, address: String, country: String },
    PublishAddress { medium: matrix_sdk::ruma::thirdparty::Medium, address: String, code: String },
    CancelAddressSharing,
    UnshareAddress { server: String, medium: matrix_sdk::ruma::thirdparty::Medium, address: String },
    SetIdentityServer { expected: Option<String>, review: Option<DirectoryReview> },
    DesktopNotifications(String, Option<bool>),
    AnswerNotificationPrompt { device: String, enable: bool },
    WindowPreference(String, Option<bool>),
    Language(Option<crate::desktop::Language>),
    #[cfg(target_os = "linux")]
    Startup(String),
    AcknowledgeNotice,
    DismissUpdate(String),
    ClearUpdateDeferral,
    TestNotification,
    PlayNotificationSound {
        device: String,
        room: Option<String>,
    },
    SessionNotifications { device: String, enabled: Option<bool>, target: Option<String> },
    RenameSession(String, String),
    EndSessions(Vec<String>, String),
    ChangePassword(String, String),
    Deactivate { erase: bool, session: Option<String>, password: Option<String> },
    RoomKeys {
        session: String,
        path: PathBuf,
        passphrase: String,
        export: bool,
    },
    Pair(String),
    VerifySession { device: String, qr: bool, current: bool },
    VerifyFingerprint { session: String, device: String, fingerprint: String },
    PairQr(String),
    ShowVerificationQr(String),
    ScanVerificationQr(String, PathBuf),
    VerifyContact(String),
    Accept(String),
    Confirm(String),
    Cancel(String),
    Recover(String),
    EnableRecovery(
        String,
        Box<matrix_sdk_crypto::secret_storage::SecretStorageKey>,
    ),
    EncryptionStatus,
    RecipientSettings(String),
    TrustedRecipientsOnly(Option<bool>),
    SearchStorage(bool, Option<String>),
    ResetSearchIndex(String),
    EventIndexing(Option<bool>),
    SearchIndexStats,
    CrawlerDelay(Option<u32>),
    OfflineDevice,
    ResetIdentity(Option<String>),
    InviteAvatars(String),
    BlockInvites(bool, InviteRule),
    RevealPolicyMessage(String, String),
    SubscribePolicy(String, bool),
    EditPersonalRule(String, bool),
    MediaPreviews(String, String),
    MediaPreviewConfig(String, String),
    MediaEventOverrides(String),
    RoomTimelineSettings { room: String, scope: String, key: String, value: String },
    SetKeyStorage(bool),
    ChangeRecoveryKey(
        Box<matrix_sdk_crypto::secret_storage::SecretStorageKey>,
        String,
    ),
}

#[derive(Clone)]
pub struct Backend {
    pub password_policy: crate::session::PasswordPolicy,
    pub guests_enabled: bool,
    ask_to_join_enabled: bool,
    pub default_federate: bool,
    pub login_language_selector: bool,
    pub media: crate::media::Media,
    pub help_url: Arc<str>,
    pub collector: Option<crate::diagnostics::Collector>,
    pub feedback_enabled: bool,
    pub update_feed: Option<crate::updates::ReleaseFeed>,
    pub export_locks: crate::media::ExportLocks,
    pub state: Arc<RwLock<State>>,
    tx: mpsc::UnboundedSender<Event>,
    wake: async_channel::Sender<()>,
}
impl Backend {
    pub fn set_inline_widget(&self, viewer: &str, widget: Option<crate::widget_viewer::Inline>) {
        self.edit(|s| {
            if widget.is_some() || s.inline_widget.as_ref().is_some_and(|w| w.viewer == viewer) {
                s.inline_widget = widget;
            }
        });
    }

    pub fn start(
        data: PathBuf,
        deployment: crate::config::Deployment,
        rt: &tokio::runtime::Handle,
    ) -> (Self, async_channel::Receiver<()>) {
        let (tx, rx) = mpsc::unbounded_channel();
        let (wake, changed) = async_channel::bounded(1);
        let collector = crate::diagnostics::Collector::configured(deployment.bug_report_endpoint_url.as_deref(), rt);
        let handle = Self {
            password_policy: crate::session::PasswordPolicy::new(rt, &deployment),
            guests_enabled: !deployment.disable_guests,
            ask_to_join_enabled: deployment.feature_enabled("feature_ask_to_join"),
            default_federate: deployment.default_federate.unwrap_or(true),
            login_language_selector: !deployment.disable_login_language_selector,
            media: crate::media::Media::new(rt.clone(), wake.clone()),
            help_url: deployment.help_url.as_deref().unwrap_or("https://github.com/pbogut/chatrix#readme").into(),
            feedback_enabled: collector.is_some() && deployment.setting_defaults.feedback != Some(false),
            collector,
            update_feed: crate::updates::ReleaseFeed::configured(deployment.update_feed_url.as_deref(), rt),
            export_locks: deployment.force_chat_export_parameters,
            tx,
            wake,
            state: Arc::new(RwLock::new(State {
                setting_defaults: deployment.setting_defaults.clone(),
                ..Default::default()
            })),
        };
        let actor = Actor {
            chat_history: navigation::ChatHistory::default(),
            pending_levels: Default::default(),
            handle: handle.clone(),
            deployment,
            data,
            account: None,
            sync: None,
            search_backfill: None,
            update_checks: None,
            session_watch: None,
            preview_watch: None,
            crawler_delay: tokio::sync::watch::Sender::new(search::DEFAULT_DELAY_MS),
            publishing_visits: None,
            space_members: None,
            active: None,
            pins: None,
            gallery: None,
            pin_load: Default::default(),
            pin_reads: None,
            poll_load: Default::default(),
            poll_history: None,
            thread_list: None,
            thread_timeline: None,
            verification: None,
            identity_reset: None,
            pending_email: None,
            pending_phone: None,
            pending_sharing: None,
            password_reset: None,
            registration: None,
            browser_login: None,
            login_qr: None,
            qr_session: None,
            widget_viewer: None,
        };
        rt.spawn(actor.run(rx));
        #[cfg(target_os = "linux")]
        rt.spawn(effects::watch_reduced_motion(handle.clone()));
        (handle, changed)
    }
    pub async fn request(&self, command: Command) -> Result<Value> {
        self.start_request(command).await
    }
    // Queue the command at the call site, before another input event or a
    // mod reload can change the draft. Only waiting for the reply is async.
    pub fn start_request(&self, command: Command) -> impl Future<Output = Result<Value>> + use<> {
        let draft = self.take_submission(&command);
        self.enqueue_request(command, draft)
    }
    // Keep the original command revision across an invitation prompt.
    pub fn start_send(&self, command: Command) -> (impl Future<Output = Result<Value>> + use<>, Option<Submission>) {
        let draft = self.take_submission(&command);
        let confirmation = draft.as_ref().filter(|d| d.is_command()).cloned();
        (self.enqueue_request(command, draft), confirmation)
    }
    pub fn enqueue_request(&self, command: Command, draft: Option<Submission>) -> impl Future<Output = Result<Value>> + use<> {
        let (tx, rx) = oneshot::channel();
        if let Err(error) = self.tx.send(Event::Request(command, Some(tx), draft))
            && let Event::Request(_, _, Some(draft)) = error.0
        {
            self.finish_taken_draft(draft, true);
        }
        async move { rx.await.context("Matrix worker stopped")? }
    }
    pub fn dispatch(&self, command: Command) {
        let _ = self.tx.send(Event::Request(command, None, None));
    }
    /// Wait for commands already queued by the window, including local draft writes.
    pub async fn flush(&self) {
        let (done, received) = oneshot::channel();
        if self.tx.send(Event::Flush(done)).is_ok() {
            let _ = received.await;
        }
    }
    pub fn set_system_dark(&self, dark: bool) {
        if self.state.read().unwrap().system_dark != dark {
            self.edit(|s| s.system_dark = dark);
        }
    }
    pub fn typing_notice(&self, room: &str, typing: bool) -> Result<()> {
        let state = self.state.read().unwrap();
        ensure!(state.selection.room == room, "room is no longer open");
        if state.sends_typing()
            && state.connection == "online"
            && let Some(sender) = &state.typing_sender
        {
            let notice = if typing {
                Some((RoomId::parse(room)?, std::time::Instant::now()))
            } else {
                None
            };
            sender.send_replace(notice);
        }
        Ok(())
    }
    pub fn narrow_navigation(&self, open: bool) {
        self.edit(|s| s.narrow_navigation = open);
    }
    pub fn show_room_panel(&self, page: Option<RoomPanel>) {
        self.dispatch(Command::ShowRoomPanel(page));
    }
    pub fn show_room_search(&self, open: bool, initial_query: Option<&str>) {
        self.edit(|s| {
            if !open {
                s.room_search_request = None;
                return;
            }
            if s.selection.room.is_empty() || matches!(s.room_list_page, RoomListPage::LinkedRoom(_)) {
                return;
            }
            if initial_query.is_some() {
                s.room_switcher_open = false;
                s.narrow_navigation = false;
            }
            let previous = s.room_search_request.take();
            s.room_search_request = Some(RoomSearchRequest {
                revision: previous.as_ref().map_or(1, |r| r.revision.wrapping_add(1)),
                initial_query: initial_query.map(str::to_owned),
                ..previous.filter(|_| initial_query.is_none()).unwrap_or_default()
            });
        });
    }
    pub fn show_room_switcher(&self, open: bool) {
        self.edit(|s| s.room_switcher_open = open && !s.device.is_empty());
    }
    pub fn show_account_menu(&self, open: bool) {
        self.edit(|s| s.account_menu_open = open && !s.device.is_empty());
    }
    pub fn expand_space_rail(&self, expanded: bool) {
        self.edit(|s| s.space_rail_expanded = expanded && !s.device.is_empty());
    }
    pub fn show_room_list_page(&self, page: RoomListPage) {
        self.edit(|s| {
            s.room_list_page = page;
            s.narrow_navigation = true;
        });
    }
    pub fn set_panel_availability(&self, available: bool, widget: bool, rooms: Option<(f32, crate::config::Resize)>) {
        let mut state = self.state.write().unwrap();
        if state.has_widget_panel != widget || state.room_list_size != rooms {
            state.has_widget_panel = widget;
            state.room_list_size = rooms;
            let _ = self.wake.try_send(());
        }
        if state.has_room_panel == available {
            return;
        }
        state.has_room_panel = available;
        if !available {
            state.room_panel = None;
        }
        let has_room = !state.selection.room.is_empty();
        drop(state);
        let _ = self.wake.try_send(());
        if has_room {
            self.dispatch(Command::RestoreRoomPanel);
        }
    }
    fn edit(&self, change: impl FnOnce(&mut State)) {
        let mut state = self.state.write().unwrap();
        let page = state.room_list_page.clone();
        let had_poll = state.navigation.poll.is_some();
        change(&mut state);
        if had_poll && state.navigation.poll.is_none() {
            state.filtered_rows.take();
        }
        state.check_edit_history();
        state.check_removal_review();
        if state.forward.is_some() && state.forward_row().is_none() {
            state.forward = None;
        }
        if page != state.room_list_page {
            if matches!(page, RoomListPage::LinkedRoom(_)) || matches!(state.room_list_page, RoomListPage::LinkedRoom(_)) {
                self.media.stop_playback();
            }
            state.preview_generation = state.preview_generation.wrapping_add(1);
            state.preview_update = None;
            state.preview_pages.clear();
            state.preview_event = None;
            state.preview_images.clear();
            state.preview_tracks.clear();
            state.preview_audio = None;
            state.preview_video = None;
        } else if !state.preview_tracks.is_empty() || state.preview_audio.is_some() {
            state.stop_hidden_preview_audio(&self.media);
        }
        drop(state);
        let _ = self.wake.try_send(());
    }
}

struct ActiveRoom {
    timeline: Arc<Timeline>,
    listener: JoinHandle<()>,
    seek: tokio::task::JoinSet<()>,
}
enum RowSource {
    Main(u64),
    Pins,
    Files,
    Thread(String),
}
impl RowSource {
    fn rows<'a>(&self, s: &'a mut State) -> Option<&'a mut Rows> {
        match self {
            Self::Main(generation) => {
                (s.navigation.generation == *generation).then(|| s.timeline_rows_mut())
            }
            Self::Pins => Some(&mut s.pinned_rows),
            Self::Files => s.gallery.as_mut().map(|g| &mut g.rows),
            Self::Thread(root) => s
                .conversation
                .as_mut()
                .filter(|t| &t.root == root)
                .map(|t| &mut t.rows),
        }
    }
}
impl Drop for ActiveRoom {
    fn drop(&mut self) {
        self.listener.abort();
    }
}
struct Actor {
    chat_history: navigation::ChatHistory,
    pending_levels: roles::PendingLevels,
    deployment: crate::config::Deployment,
    handle: Backend,
    data: PathBuf,
    account: Option<Arc<Account>>,
    sync: Option<JoinHandle<()>>,
    search_backfill: Option<JoinHandle<()>>,
    update_checks: Option<JoinHandle<()>>,
    session_watch: Option<JoinHandle<()>>,
    preview_watch: Option<JoinHandle<()>>,
    crawler_delay: tokio::sync::watch::Sender<u32>,
    publishing_visits: Option<JoinHandle<()>>,
    space_members: Option<JoinHandle<()>>,
    active: Option<ActiveRoom>,
    pins: Option<ActiveRoom>,
    gallery: Option<ActiveRoom>,
    pin_load: tokio::task::JoinSet<Result<Timeline>>,
    pin_reads: Option<pin_reads::PinReads>,
    poll_load: tokio::task::JoinSet<Result<Timeline>>,
    poll_history: Option<ActiveRoom>,
    thread_list: Option<threads::ThreadList>,
    thread_timeline: Option<ActiveRoom>,
    verification: Option<VerificationRequest>,
    identity_reset: Option<matrix_sdk::encryption::recovery::IdentityResetHandle>,
    pending_email: Option<third_party_ids::PendingValidation>,
    pending_phone: Option<third_party_ids::PendingValidation>,
    pending_sharing: Option<identity_directory::SharingRequest>,
    password_reset: Option<(matrix_sdk::Client, third_party_ids::PendingValidation)>,
    registration: Option<registration::Registration>,
    browser_login: Option<crate::session::BrowserLogin>,
    login_qr: Option<JoinHandle<Result<()>>>,
    qr_session: Option<crate::session::NewSession>,
    widget_viewer: Option<crate::widget_viewer::Viewer>,
}
impl Actor {
    async fn run(mut self, mut rx: mpsc::UnboundedReceiver<Event>) {
        match crate::desktop::WindowSettings::load(&self.data) {
            Ok(settings) => self.handle.edit(|s| s.window_settings = settings),
            Err(error) => self.handle.edit(|s| s.notice = format!("Window settings: {error:#}")),
        }
        #[cfg(target_os = "linux")]
        match crate::desktop::autostart::Startup::read() {
            Ok(mode) => self.handle.edit(|s| s.startup = Some(mode)),
            Err(error) => self.handle.edit(|s| s.notice = format!("Reading startup preference: {error:#}")),
        }
        let advanced_encryption = self.deployment.setting_defaults.advanced_encryption.unwrap_or(true);
        match Account::restore(&self.data, advanced_encryption).await {
            Ok(Some(account)) => self.attach(account).await,
            Ok(None) => (),
            Err(error) => self
                .handle
                .edit(|s| s.notice = format!("Restore failed: {error:#}")),
        }
        self.handle.edit(|s| s.ready = true);
        loop {
            if let Some(viewer) = &mut self.widget_viewer {
                match viewer.active(&self.handle) {
                    Ok(true) => (),
                    Ok(false) => self.widget_viewer = None,
                    Err(error) => {
                        self.widget_viewer = None;
                        self.handle.edit(|s| s.notice = format!("Widget window: {error:#}"));
                    }
                }
            }
            let event = if let Some(login) = &mut self.browser_login {
                tokio::select! {
                    result = login => Some(Event::BrowserLogin(result.map_err(anyhow::Error::from).and_then(|r| r))),
                    event = rx.recv() => event,
                }
            } else if let Some(task) = &mut self.login_qr {
                tokio::select! {
                    result = task => Some(Event::LoginQr(result.map_err(anyhow::Error::from).and_then(|r| r))),
                    event = rx.recv() => event,
                }
            } else if !self.pin_load.is_empty() || !self.poll_load.is_empty() {
                tokio::select! {
                    Some(result) = self.poll_load.join_next() => {
                        match result.map_err(anyhow::Error::from).and_then(|r| r) {
                            Ok(timeline) => self.subscribe_polls(timeline).await,
                            Err(_) => self.handle.edit(|s| {
                                if self.poll_history.is_some() && let Some(h) = &mut s.poll_history {
                                    h.subscription_failed();
                                } else {
                                    s.poll_history = None;
                                }
                            }),
                        }
                        continue;
                    }
                    Some(result) = self.pin_load.join_next() => {
                        match result.map_err(anyhow::Error::from).and_then(|r| r) {
                            Ok(timeline) => {
                                self.pins = Some(self.subscribe_rows(Arc::new(timeline), RowSource::Pins).await);
                            }
                            Err(error) => self.handle.edit(|s| s.notice = format!("Loading pinned messages: {error:#}")),
                        }
                        continue;
                    }
                    event = rx.recv() => event,
                }
            } else {
                rx.recv().await
            };
            let Some(event) = event else { break };
            let result = match event {
                Event::Flush(done) => {
                    let _ = done.send(());
                    continue;
                }
                Event::LoginQr(result) => self.finish_login_qr(result).await,
                Event::BrowserLogin(result) => {
                    self.browser_login = None;
                    let result = async {
                        let account = result?.sign_in(&self.data).await?;
                        self.attach(account).await;
                        Ok(())
                    }
                    .await;
                    self.handle.edit(|s| s.browser_login_url = None);
                    result
                }
                Event::Lookup { session, request, reply } => {
                    let handle = self.handle.clone();
                    let client = self.account.as_ref().map(|account| account.client.clone());
                    // A directory timeout or a large local member list shouldn't
                    // delay navigation, sends or sync updates.
                    tokio::spawn(async move {
                        let result = match client {
                            Some(client) => request.run(&handle, &client, &session).await,
                            None => Err(anyhow::anyhow!("sign in first")),
                        };
                        let _ = reply.send(result);
                    });
                    continue;
                }
                Event::RecentMessages { room, user, confirmation, reply } => {
                    let active = self.timeline(&room).map(|t| t.room().clone());
                    let handle = self.handle.clone();
                    tokio::spawn(async move {
                        let result = match active {
                            Ok(room) => bulk_redaction::execute(&handle, room, user, confirmation).await,
                            Err(error) => Err(error),
                        };
                        let _ = reply.send(result);
                    });
                    continue;
                }
                Event::MessageEdits { session, room, row, request, reply } => {
                    let active = self.timeline(&room).map(|t| t.room().clone());
                    let handle = self.handle.clone();
                    tokio::spawn(async move {
                        let result = match active {
                            Ok(room) => edit_history::execute(&handle, &session, room, row, request).await,
                            Err(error) => Err(error),
                        };
                        let _ = reply.send(result);
                    });
                    continue;
                }
                // Lazy child membership reads can be slow. Only confirmation
                // needs to run alongside the other serialized room writes.
                Event::Request(Command::Room(RoomAction::LeaveFromSettings { room, selection: None }), Some(reply), None) => {
                    let handle = self.handle.clone();
                    let client = self.account.as_ref().map(|a| a.client.clone());
                    tokio::spawn(async move {
                        let result = async {
                            leaving::options(&handle, &client.context("sign in first")?, &room).await
                        }.await;
                        let _ = reply.send(result);
                    });
                    continue;
                }
                // A slow Advanced refresh must not delay sync or a new tab.
                // Keep upgrades and link writes on the serial command path.
                Event::Request(Command::Room(RoomAction::Version { room, action, .. }), Some(reply), None)
                    if matches!(action.as_str(), "read" | "refresh" | "permission") =>
                {
                    let client = self.account.as_ref().map(|a| a.client.clone());
                    tokio::spawn(async move {
                        let result = async {
                            let room = client.context("sign in first")?
                                .get_room(&RoomId::parse(room)?).context("room not found")?;
                            versions::version_page(&room, &action, "", false, None, &[]).await
                        }.await;
                        let _ = reply.send(result);
                    });
                    continue;
                }
                // A slow invite or kick must not block sync, another request or
                // the next visit to People. Leave guest rejection and unban
                // confirmation on the normal room command path.
                Event::Request(Command::Room(RoomAction::MembershipDecision { room, user, event, action }), Some(reply), None)
                    if (action == "approve" || action == "deny") && self.account.as_ref().is_some_and(|a| !a.guest) =>
                {
                    let handle = self.handle.clone();
                    let client = self.account.as_ref().map(|a| a.client.clone());
                    tokio::spawn(async move {
                        let result = membership::respond(&handle, client, room, user, event, action).await;
                        let _ = reply.send(result);
                    });
                    continue;
                }
                Event::Request(command, reply, draft) => {
                    let before = if matches!(command, Command::NavigateHistory { .. }) { None } else {
                        navigation::ChatLocation::current(&self.handle.state.read().unwrap())
                    };
                    let result = if draft.as_ref().is_some_and(|d| !self.matches(&d.device)) {
                        Err(anyhow::anyhow!("session changed"))
                    } else {
                        self.command(command, draft.as_ref()).await
                    };
                    if let Some((device, target, text, positions)) =
                        draft.and_then(|d| self.handle.finish_taken_draft(d, result.is_err()))
                    {
                        // save_draft ignores stale writes if typing has resumed.
                        let _ = self.save_draft(&device, &target.room, target.thread, text, positions).await;
                    }
                    if before.is_some() && self.account.is_some() {
                        self.chat_history.visit(before, navigation::ChatLocation::current(&self.handle.state.read().unwrap()));
                    }
                    if let Some(reply) = reply {
                        let _ = reply.send(result);
                        continue;
                    }
                    result.map(drop)
                }
                Event::Synced(device, mut changed, presence, requested, leave_sequence) if self.matches(&device) => {
                    let reconnected = self.handle.state.read().unwrap().connection != "online";
                    let levels_synced = self.pending_levels.acknowledge(requested);
                    // A recipient policy change pauses sends until a new client
                    // with that policy has been built.
                    if reconnected && !self.handle.state.read().unwrap().restart_requested {
                        self.account.as_ref().unwrap().client.send_queue().set_enabled(true).await;
                    }
                    self.handle.edit(|s| {
                        changed |= reconnected && !s.applying_leave_updates.is_empty();
                        changed |= s.finish_leave_sync(leave_sequence);
                        s.connection = "online";
                        if s.notice.starts_with("Sync:") {
                            s.notice.clear();
                        }
                        presence::apply(&mut s.rooms, &mut s.members, presence);
                        changed |= s.acknowledge_visibility(requested);
                        changed |= s.pending_room_media.acknowledge(requested);
                        s.pending_knocks.retain(|_, sent| sent.is_none_or(|sent| requested < sent));
                        if s.pending_explorer_overrides.acknowledge(requested) || levels_synced {
                            s.room_state_revision += 1;
                        }
                    });
                    self.publish_visits();
                    if reconnected && !changed { self.read_open_pins(); }
                    if reconnected && let Err(error) = self.publish_timezone().await {
                        self.handle.edit(|s| s.notice = format!("Updating public timezone: {error:#}"));
                    }
                    self.synced(changed).await
                }
                Event::PollUpdates(device, room, targets) if self.matches(&device) => {
                    Box::pin(self.refresh_poll_results(room.as_str(), targets)).await
                }
                Event::RoomRedaction(device, id) if self.matches(&device) => {
                    // A state redaction may arrive without a state delta. Invalidate
                    // inspected rooms too, without rebuilding the entire room list.
                    self.handle.edit(|s| s.room_state_revision += 1);
                    self.handle.refresh_search_context(&self.account.as_ref().unwrap().client, Some(&id)).await;
                    if let Ok(timeline) = self.timeline(id.as_str()) {
                        self.handle.read_visibility(timeline.room()).await.map(|visibility| {
                            self.handle.edit(|s| s.set_room_visibility(visibility));
                        })
                    } else { Ok(()) }
                }
                Event::RoomActivity(device, id) if self.matches(&device) => {
                    // Serialize these reads with synced(): a slower room-list
                    // rebuild must not overwrite a newer preview or count.
                    let client = &self.account.as_ref().unwrap().client;
                    let read = async |room: &matrix_sdk::Room| {
                        (rooms::Activity::read(room).await, room_access::Tombstone::read(room))
                    };
                    let update = |summary: &mut Room, (activity, tombstone)| {
                        summary.activity = activity;
                        // Redactions arrive without a state delta. Refresh an
                        // existing upgrade link, even after broadcast lag.
                        if summary.access.tombstone.is_some() {
                            summary.access.tombstone = tombstone;
                        }
                    };
                    if let Some(id) = id {
                        if let Some(room) = client.get_room(&id) {
                            let activity = read(&room).await;
                            self.handle.edit(|s| {
                                if let Some(summary) = s.rooms.iter_mut().find(|r| r.id == id.as_str()) {
                                    update(summary, activity);
                                }
                            });
                        }
                    } else {
                        // The SDK broadcast lagged. Refresh all activity without
                        // rebuilding membership or reopening the timeline.
                        let mut activities = std::collections::HashMap::new();
                        for room in client.joined_rooms() {
                            activities.insert(room.room_id().to_owned(), read(&room).await);
                        }
                        self.handle.edit(|s| {
                            for summary in &mut s.rooms {
                                if let Some(activity) = activities.remove(summary.id.as_str()) {
                                    update(summary, activity);
                                }
                            }
                        });
                    }
                    Ok(())
                }
                Event::ProfileKeys(request) => {
                    self.refresh_profile_verification(Some(request)).await;
                    Ok(())
                }
                Event::TrustChanged(device) if self.matches(&device) => {
                    self.refresh_profile_verification(None).await;
                    if let Some(active) = &self.active {
                        let trust = dm_trust::read(active.timeline.room()).await.unwrap_or_default();
                        if self.handle.state.read().unwrap().dm_trust != trust {
                            self.handle.edit(|s| s.dm_trust = trust);
                        }
                    }
                    Ok(())
                }
                Event::VisitsSaved(device, visits, result) if self.matches(&device) => self.visits_saved(visits, result),
                Event::LatestRelease(device, update) if self.matches(&device) => {
                    let visible = update.filter(|u| !crate::updates::deferred(&self.data, &u.version));
                    self.handle.edit(|s| s.update = visible);
                    Ok(())
                }
                Event::SyncError(device, message) if self.matches(&device) => {
                    let queue = self.account.as_ref().unwrap().client.send_queue();
                    if queue.is_enabled() {
                        queue.set_enabled(false).await;
                    }
                    self.handle.edit(|s| {
                        s.typing_users.clear();
                        if let Some(message) = message {
                            s.connection = "blocked";
                            s.notice = format!("Sync: {message}");
                        } else {
                            s.connection = "offline";
                            if s.notice.starts_with("Sync:") {
                                s.notice.clear();
                            }
                        }
                    });
                    Ok(())
                }
                Event::AccountPreferences(device) if self.matches(&device) => {
                    self.load_preferences().await
                }
                Event::SpaceMembers(device) if self.matches(&device) => self.synced(true).await,
                Event::OwnProfile(device) if self.matches(&device) => self.load_own_profile().await,
                Event::IdentityServer(device) if self.matches(&device) => self.load_identity_server().await,
                Event::Revoked(device) if self.matches(&device) => {
                    self.clear_session().await
                }
                Event::Incoming(device, request) if self.matches(&device) => {
                    if self
                        .verification
                        .as_ref()
                        .is_none_or(|v| v.is_done() || v.is_cancelled())
                    {
                        self.verification = Some(request);
                    }
                    self.update_verification().await
                }
                _ => Ok(()),
            };
            if let Err(error) = result {
                self.handle.edit(|s| s.notice = format!("{error:#}"));
            }
        }
    }
    fn matches(&self, device: &str) -> bool {
        self.account
            .as_ref()
            .and_then(|a| a.client.device_id())
            .is_some_and(|d| d.as_str() == device)
    }
    async fn clear_session(&mut self) -> Result<()> {
        self.cancel_login_qr().await;
        let account = self.account.as_ref().context("sign in first")?;
        account.forget_session()?;
        let directory = account.directory.clone();
        for task in [self.publishing_visits.take(), self.search_backfill.take(), self.space_members.take(), self.sync.take(), self.update_checks.take(), self.session_watch.take(), self.preview_watch.take()].into_iter().flatten() {
            task.abort();
            let _ = task.await;
        }
        self.active = None;
        self.pins = None;
        self.gallery = None;
        self.pin_load = Default::default();
        self.pin_reads = None;
        self.poll_load = Default::default();
        self.poll_history = None;
        self.thread_list = None;
        self.thread_timeline = None;
        self.handle.media.clear();
        self.verification = None;
        self.pending_email = None;
        self.pending_phone = None;
        self.pending_sharing = None;
        self.identity_reset = None;
        self.account = None;
        self.chat_history = Default::default();
        self.pending_levels = Default::default();
        self.handle.edit(|s| {
            *s = State { ready: true, system_dark: s.system_dark, reduced_motion:s.reduced_motion, window_settings: s.window_settings,
                setting_defaults: self.deployment.setting_defaults.clone(),
                #[cfg(target_os = "linux")]
                startup: s.startup,
                ..Default::default() }
        });
        std::fs::remove_dir_all(directory)?;
        Ok(())
    }
    async fn load_identity_server(&self) -> Result<()> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let url = third_party_ids::identity_server(client, self.deployment.default_server_config.as_ref()).await?;
        self.handle.edit(|s| s.identity_server = url);
        Ok(())
    }
    async fn current_directory(&self, client: &matrix_sdk::Client) -> Result<String> {
        ensure!(self.deployment.setting_defaults.third_party_id != Some(false), "discovery disabled by deployment");
        third_party_ids::fetch_identity_server(client, self.deployment.default_server_config.as_ref()).await?
            .context("no identity server connected")
    }
    async fn load_preferences(&self) -> Result<()> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let prefs = crate::preferences::AccountPreferences::cached(client).await?;
        self.set_preferences(prefs);
        let provisioning = widgets::provisioning(client).await?;
        let manager = integrations::primary(client, &self.deployment.integration_manager, false).await?;
        let picker = stickers::Picker::first(client, false).await?;
        self.handle.edit(|s| {
            s.integration_provisioning = provisioning;
            s.integration_manager = manager;
            s.update_managed_widgets(&self.deployment.integration_manager);
            s.sticker_picker = picker;
        });
        Ok(())
    }
    fn set_preferences(&self, mut prefs: crate::preferences::AccountPreferences) {
        if prefs.sidebar.all_rooms_in_home_inherited {
            prefs.sidebar.all_rooms_in_home = self.deployment.setting_defaults.all_rooms_in_home.unwrap_or(false);
        }
        prefs.sidebar.video_rooms_available =
            self.deployment.feature_enabled("feature_video_rooms");
        prefs.sidebar.guest_calls = self
            .deployment
            .element_call
            .guest_spa_url
            .as_ref()
            .is_some_and(|u| !u.is_empty());
        let mut selection_changed = false;
        self.handle.edit(|s| {
            let selected = &s.selection.directory_server;
            if !selected.is_empty() && !s.configured_directories.contains(selected)
                && !prefs.directory_servers.as_deref().unwrap_or_default().contains(selected)
            {
                s.selection.directory_server.clear();
                selection_changed = true;
            }
            if s.preferences.account_timeline() != prefs.account_timeline() || s.preferences.current_profiles != prefs.current_profiles {
                s.filtered_rows.take();
            }
            s.preferences = prefs;
            selection_changed |= s.update_sidebar_groups();
            s.clear_disabled_typing();
        });
        if selection_changed && let Err(error) = self.save_selection() {
            self.handle.edit(|s| s.notice = format!("Saving selection: {error}"));
        }
    }
    async fn apply_bandwidth(&self, client: &matrix_sdk::Client, low: bool) -> Result<()> {
        use matrix_sdk::ruma::presence::PresenceState;
        // Change the next /sync request without publishing a status for the whole account.
        let presence = if low { PresenceState::Offline } else { PresenceState::Online };
        client.set_presence(presence, None, false).await?;
        self.handle.media.set_low_bandwidth(low);
        Ok(())
    }

    async fn attach(&mut self, account: Arc<Account>) {
        let guest = account.guest;
        let client = account.client.clone();
        if let Some(cache) = client.event_cache() {
            let mut config = cache.config_mut();
            config.max_pinned_events_to_load = pin_reads::PIN_LIMIT;
            config.max_pinned_events_concurrent_requests = 10;
        }
        // Keep local echoes in the SDK store until the first successful sync,
        // including messages composed before an offline restart.
        client.send_queue().set_enabled(false).await;
        let mut send_updates = client.send_queue().subscribe();
        self.handle.media.attach(&account);
        let device = client.device_id().unwrap().to_string();
        let tx = self.handle.tx.clone();
        let (typing_tx, mut typing_rx) = tokio::sync::watch::channel(
            None::<(matrix_sdk::ruma::OwnedRoomId, std::time::Instant)>,
        );
        let typing_client = client.clone();
        tokio::spawn(async move {
            // Keep transient requests off the draft/send queue. Coalesce keystrokes
            // while the network is slow and never replay stale activity.
            let mut previous: Option<matrix_sdk::Room> = None;
            while typing_rx.changed().await.is_ok() {
                let requested = typing_rx.borrow_and_update().clone();
                let room = requested
                    .filter(|(_, at)| at.elapsed() < Duration::from_secs(4))
                    .and_then(|(id, _)| typing_client.get_room(&id));
                if let Some(old) = &previous
                    && room.as_ref().map(|r| r.room_id()) != Some(old.room_id())
                {
                    let _ = old.typing_notice(false).await;
                }
                if let Some(active) = &room {
                    let _ = active.typing_notice(true).await;
                }
                previous = room;
            }
        });
        client.add_event_handler({
            let handle = self.handle.clone();
            let device = device.clone();
            move |event: matrix_sdk::ruma::events::typing::SyncTypingEvent,
                  room: matrix_sdk::Room| {
                let (handle, device) = (handle.clone(), device.clone());
                async move {
                    handle.edit(|s| {
                        if s.device != device {
                            return;
                        }
                        let users: Vec<_> = event
                            .content
                            .user_ids
                            .into_iter()
                            .filter(|user| user != room.own_user_id())
                            .collect();
                        if users.is_empty() {
                            s.typing_users.remove(room.room_id());
                        } else {
                            s.typing_users.insert(room.room_id().into(), users);
                        }
                    });
                }
            }
        });
        client.add_event_handler({
            let tx = tx.clone();
            let device = device.clone();
            let handle = self.handle.clone();
            move |event: OriginalSyncRoomMessageEvent, client: matrix_sdk::Client, room: matrix_sdk::Room| {
                handle.receive_effect(&device, &room, &event);
                let (tx, device) = (tx.clone(), device.clone());
                async move {
                    if let MessageType::VerificationRequest(content) = event.content.msgtype
                        && client.user_id() == Some(&content.to)
                        && let Some(request) = client
                            .encryption()
                            .get_verification_request(&event.sender, event.event_id.as_str())
                            .await
                    {
                        let _ = tx.send(Event::Incoming(device, request));
                    }
                }
            }
        });
        client.add_event_handler({
            let tx = tx.clone();
            let device = device.clone();
            move |event: ToDeviceKeyVerificationRequestEvent, client: matrix_sdk::Client| {
                let (tx, device) = (tx.clone(), device.clone());
                async move {
                    if let Some(v) = client
                        .encryption()
                        .get_verification_request(&event.sender, &event.content.transaction_id)
                        .await
                        && v.is_self_verification()
                    {
                        let _ = tx.send(Event::Incoming(device, v));
                    }
                }
            }
        });
        let saved = std::fs::read(account.directory.join("selection.json"))
            .ok()
            .and_then(|v| serde_json::from_slice(&v).ok())
            .unwrap_or_else(|| SavedSelection {
                selection: Selection { space: "home-space".into(), ..Default::default() },
                preview: None,
            });
        let contacts = people::labels(&account.directory);
        let recently_viewed = breadcrumbs::cached(&client).await;
        let emoji = recent_emoji::cached(&client).await;
        let appearance = crate::appearance::Appearance::load(&account.directory);
        let low = appearance.as_ref().ok().and_then(|a| a.low_bandwidth)
            .or(self.deployment.setting_defaults.low_bandwidth).unwrap_or(false);
        if let Err(e) = self.apply_bandwidth(&client, low).await {
            tracing::warn!("Setting sync presence: {e}");
        }
        let media_overrides = media_policy::event_overrides(&client).await;
        let reveals = mjolnir::reveals(&client).await;
        let desktop = crate::desktop::NotificationSettings::load(&account.directory);
        let user_notice = self.deployment.user_notice.as_ref().filter(|notice| {
            !(notice.title.is_empty() && notice.description.is_empty())
                && (!notice.show_once || !notice.acknowledgement(&self.data).is_file())
        }).cloned();
        let notification_type = crate::desktop::event_type(&device);
        let stored_rules = client
            .account()
            .account_data::<matrix_sdk::ruma::events::push_rules::PushRulesEventContent>()
            .await
            .ok()
            .flatten()
            .and_then(|raw| raw.deserialize().ok());
        let mut ignored = client.subscribe_to_ignore_user_list_changes();
        self.handle.edit(|s| {
            s.ignored_users = ignored.get().iter().map(ToString::to_string).collect();
            s.room_list_page = saved.preview.map(RoomListPage::LinkedRoom).unwrap_or_default();
            s.selection = saved.selection;
            s.trusted_recipients_only = self.deployment.setting_defaults.advanced_encryption != Some(false)
                && account.trusted_recipients_only == Some(true);
            s.analytics_host = self.deployment.posthog.as_ref().and_then(|p| p.collector())
                .map(|url| url.origin().ascii_serialization());
            s.analytics_owner = self.deployment.analytics_owner.as_ref().or(self.deployment.brand.as_ref())
                .cloned().unwrap_or_else(|| "Chatrix".into());
            s.privacy_policy_url = self.deployment.privacy_policy_url.clone().filter(|url|
                reqwest::Url::parse(url).is_ok_and(|u| matches!(u.scheme(), "http" | "https") && u.has_host()));
            s.persistent_search = account.persistent_search;
            s.event_indexing = account.event_indexing;
            s.search_storage_error.clone_from(&account.search_error);
            s.search_reset_id = account.can_reset_search_index()
                .then(|| matrix_sdk::ruma::TransactionId::new().to_string());
            s.push_rules = stored_rules.map(|content| content.global);
            s.show_labs_settings = self.deployment.show_labs_settings;
            s.video_rooms_config = self.deployment.feature_override("feature_video_rooms");
            s.grouped_notifications_default = self.deployment.feature_override("feature_notification_settings2");
            s.report_notice = self.deployment.report_event.notice();
            s.user_notice = user_notice;
            s.configured_directories.clone_from(&self.deployment.room_directory.servers);
            s.bridge_state_config = self.deployment.feature_override("feature_bridge_state");
            s.mjolnir_config = self.deployment.feature_override("feature_mjolnir");
            s.typing_sender = Some(typing_tx);
            s.device = device.clone();
            s.awaiting_leave_sync.clear();
            s.applying_leave_updates.clear();
            s.leave_refresh_needed = false;
            s.connection = "syncing";
            s.user = client.user_id().unwrap().to_string();
            s.guest = guest;
            s.default_key = Default::default();
            match contacts {
                Ok(labels) => {
                    s.contacts = labels;
                    s.notice.clear();
                }
                Err(e) => s.notice = format!("Could not read contacts: {e}"),
            }
            match appearance {
                Ok(settings) => s.appearance = settings,
                Err(e) => s.notice = format!("Could not read appearance settings: {e}"),
            }
            match recently_viewed {
                Ok(rooms) => s.recently_viewed = rooms,
                Err(e) => s.notice = format!("Reading recently viewed rooms: {e}"),
            }
            match emoji {
                Ok(emoji) => s.emoji_history = emoji,
                Err(e) => s.notice = format!("Reading frequently used emoji: {e}"),
            }
            match media_overrides {
                Ok(overrides) => s.media_event_overrides = overrides,
                Err(e) => s.notice = format!("Could not read media preview choices: {e}"),
            }
            match reveals {
                Ok(reveals) => s.policy_reveals = reveals,
                Err(e) => s.notice = format!("Reading moderation choices: {e}"),
            }
            match desktop {
                Ok(settings) => s.desktop_settings = settings,
                Err(e) => s.notice = format!("Could not read notification settings: {e}"),
            }
        });
        if account.persistent_search
            && let Some(cache) = client.event_cache()
        {
            let delay = match search::saved_delay(&client).await {
                Ok(value) => value,
                Err(e) => {
                    self.handle.edit(|s| s.notice = format!("Reading search download interval: {e}"));
                    None
                }
            };
            self.handle.edit(|s| s.crawler_delay_ms = delay);
            self.crawler_delay.send_replace(delay.unwrap_or(search::DEFAULT_DELAY_MS));
            self.search_backfill = Some(tokio::spawn(search::backfill(
                cache.clone(), self.handle.clone(), self.crawler_delay.subscribe(),
            )));
        }
        if let Some(feed) = self.handle.update_feed.clone() {
            let delay = crate::updates::initial_delay(&account.directory);
            let tx = tx.clone();
            let device = device.clone();
            self.update_checks = Some(tokio::spawn(async move {
                tokio::time::sleep(delay).await;
                loop {
                    if let Ok(release) = feed.check().await
                        && tx.send(Event::LatestRelease(device.clone(), release)).is_err()
                    {
                        break;
                    }
                    tokio::time::sleep(std::time::Duration::from_secs(3600)).await;
                }
            }));
        }
        if !guest {
            let watcher = client.clone();
            let handle = self.handle.clone();
            let directory = account.directory.clone();
            self.session_watch = Some(tokio::spawn(async move {
                if let Err(e) = session_reminders::watch(watcher, handle.clone(), &directory).await {
                    handle.edit(|s| s.notice = format!("Checking unverified sessions: {e}"));
                }
            }));
        }
        let show_initial_notification_prompt = !guest && crate::updates::initial_delay(&account.directory).is_zero();
        self.pin_reads = (!guest).then(|| pin_reads::PinReads::start(self.handle.clone()));
        self.account = Some(account);
        self.preview_watch = Some(tokio::spawn(navigation::watch_preview(
            client.clone(), self.handle.clone(), device.clone(),
        )));
        if let Err(error) = self.load_identity_server().await {
            self.handle.edit(|s| s.notice = format!("Reading identity server: {error:#}"));
        }
        if let Err(error) = self.load_preferences().await {
            self.handle
                .edit(|s| s.notice = format!("Reading account settings: {error:#}"));
        }
        let mut updates = client.room_info_notable_update_receiver();
        // Restored SDK stores already contain rooms. Open the saved timeline before
        // the next long poll so the composer works immediately after a restart.
        if !client.joined_rooms().is_empty()
            && let Err(error) = self.synced(true).await
        {
            self.handle
                .edit(|s| s.notice = format!("Opening saved rooms: {error:#}"));
        }
        let activity_handle = self.handle.clone();
        let mut timings = send_timing::Timings::new(self.deployment.setting_defaults.send_timing);
        let mut session_changes = client.subscribe_to_session_changes();
        self.sync = Some(tokio::spawn(async move {
            match send_failures::SendFailures::load(&client, &mut timings).await {
                Ok(failures) => activity_handle.edit(|s| {
                    if s.device == device { s.send_failures = failures; }
                }),
                Err(error) => activity_handle.edit(|s| s.notice = format!("Loading failed sends: {error}")),
            }
            let mut unread_threads = match thread_activity::UnreadThreads::load(&client).await {
                Ok(index) => index,
                Err(e) => {
                    activity_handle.edit(|s| s.notice = format!("Loading unread threads: {e}"));
                    Default::default()
                }
            };
            activity_handle.edit(|s| {
                if s.device == device {
                    s.thread_activity = unread_threads.rooms();
                }
            });
            // Synapse includes member counts in room summaries only when the
            // client requests lazy-loaded members. Push rules for two-person
            // rooms use those counts to choose their sound.
            let mut filter =
                matrix_sdk::ruma::api::client::filter::FilterDefinition::with_lazy_loading();
            filter.room.timeline.limit = Some(20u32.into());
            // Thread alerts belong to the activity centre, not the room badge.
            filter.room.timeline.unread_thread_notifications = true;
            // The SDK may persist membership before a later step fails.
            // Invalidate before processing and only release after success.
            let leave_state = activity_handle.state.clone();
            let leave_device = device.clone();
            let mut settings = SyncSettings::default()
                .on_rooms_received(move |rooms| {
                    if rooms.is_empty() { return; }
                    let mut state = leave_state.write().unwrap();
                    if state.device == leave_device { state.invalidate_leaves(rooms); }
                })
                .filter(filter.into())
                .timeout(Duration::from_secs(25));
            let token = client
                .state_store()
                .get_kv_data(matrix_sdk::store::StateStoreDataKey::SyncToken)
                .await;
            let has_token = matches!(token, Ok(Some(_)));
            const SUMMARY_FILTER: &[u8] = b"chatrix.sync.member_summaries.v1";
            let needs_summaries = has_token
                && client
                    .joined_rooms()
                    .iter()
                    .any(|r| r.joined_members_count() == 0)
                && matches!(
                    client.state_store().get_custom_value(SUMMARY_FILTER).await,
                    Ok(None)
                );
            if needs_summaries {
                settings = settings.token(matrix_sdk::config::SyncToken::NoToken);
            }
            let resuming = has_token && !needs_summaries;
            let initial_sync = needs_summaries || matches!(token, Ok(None));
            let mut key_lookup = futures_util::future::OptionFuture::from(
                (!guest && !initial_sync).then(|| Box::pin(secret_storage::DefaultKey::restore(&client))),
            );
            let set_default_key = |key| activity_handle.edit(|s| {
                if s.device == device && Some(s.user.as_str()) == client.user_id().map(|u| u.as_str()) {
                    s.default_key = key;
                }
            });
            let mut stream = Box::pin(client.sync_stream(settings).await);
            let mut first = true;
            let mut retry_capabilities = None;
            let mut retry_timezone_support = None;
            let mut retry_client_info = None;
            let client_info_event = crate::session::client_information::event_type(&device);
            let mut trust_changes = dm_trust::changes(&client).await;
            // A previous session may have closed before the target was loaded.
            let mut pending_receipts = unread_threads.tracked_rooms();
            let mut room_changes = client.event_cache().map(|cache| cache.subscribe_to_room_generic_updates());
            let show_activity = |index: &thread_activity::UnreadThreads, result: Result<bool>| {
                match result {
                    Ok(true) => activity_handle.edit(|s| {
                        if s.device == device { s.thread_activity = index.rooms(); }
                    }),
                    Err(e) => activity_handle.edit(|s| s.notice = format!("Updating unread threads: {e}")),
                    Ok(false) => {}
                }
            };
            // sync_stream starts its next request only after yielding. Other
            // select branches may run while the same long poll is in flight.
            let mut sync_started = None;
            loop {
                let requested = *sync_started.get_or_insert_with(std::time::Instant::now);
                let response = tokio::select! {
                    // A limited sync can deliver a receipt before its target.
                    // Retry when the SDK fills in the missing room history.
                    change = async { room_changes.as_mut().unwrap().recv().await },
                        if room_changes.is_some() && !pending_receipts.is_empty() => {
                        use tokio::sync::broadcast::error::RecvError;
                        let rooms = match change {
                            Ok(change) if pending_receipts.contains(&change.room_id) => vec![change.room_id],
                            Ok(_) => continue,
                            Err(RecvError::Lagged(_)) => pending_receipts.iter().cloned().collect(),
                            Err(RecvError::Closed) => {
                                room_changes = None;
                                continue;
                            }
                        };
                        let retry = async {
                            for room in rooms {
                                let result = unread_threads.retry(&client, &room, &mut pending_receipts).await;
                                show_activity(&unread_threads, result);
                            }
                        };
                        // The sync that woke us may still hold the cache lock.
                        // Keep polling it until it yields or the retry finishes.
                        tokio::pin!(retry);
                        tokio::select! {
                            () = &mut retry => continue,
                            response = stream.next() => {
                                retry.await;
                                match response { Some(r) => r, None => break }
                            }
                        }
                    }
                    Some(key) = &mut key_lookup => {
                        key_lookup = None.into();
                        set_default_key(key);
                        continue;
                    }
                    Some(()) = trust_changes.next() => {
                        let _ = tx.send(Event::TrustChanged(device.clone()));
                        continue;
                    }
                    update = send_updates.recv() => {
                        match update {
                            Ok(update) => {
                                timings.update(&client, &update);
                                activity_handle.edit(|s| {
                                    if s.device == device { s.send_failures.update(update); }
                                });
                            }
                            Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => {
                                match send_failures::SendFailures::load(&client, &mut timings).await {
                                    Ok(failures) => activity_handle.edit(|s| {
                                        if s.device == device { s.send_failures = failures; }
                                    }),
                                    Err(error) => activity_handle.edit(|s| s.notice = format!("Refreshing failed sends: {error}")),
                                }
                            }
                            Err(_) => break,
                        }
                        continue;
                    }
                    change = session_changes.recv() => {
                        if let Ok(matrix_sdk::SessionChange::UnknownToken(info)) = change
                            && !info.soft_logout
                        {
                            let _ = tx.send(Event::Revoked(device.clone()));
                            break;
                        }
                        continue;
                    }
                    Some(users) = ignored.next() => {
                        activity_handle.edit(|s| {
                            if s.device == device {
                                s.set_ignored_users(users.iter().map(ToString::to_string).collect());
                            }
                        });
                        continue;
                    }
                    response = stream.next() => match response { Some(r) => r, None => break },
                    update = updates.recv() => {
                        let room = match update {
                            Ok(update) => Some(update.room_id),
                            Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => None,
                            Err(_) => break,
                        };
                        if tx.send(Event::RoomActivity(device.clone(), room)).is_err() { break; }
                        continue;
                    }
                };
                sync_started = None;
                let event = match response {
                    Ok(r) => {
                        let leave_sequence = activity_handle.state.read().unwrap().leave_sync_sequence;
                        if !guest && let Some(key) = secret_storage::DefaultKey::from_sync(&r.account_data, first && initial_sync) {
                            key_lookup = None.into();
                            set_default_key(key);
                        }
                        activity_handle.apply_search_redactions(&device, &client, &r.rooms);
                        activity_handle.check_poll_updates(&device, &client, &r.rooms);
                        if first || r.account_data.iter().any(|e|
                            e.get_field::<String>("type").ok().flatten().as_deref() == Some(analytics::EVENT))
                        {
                            let consent = analytics::Consent::cached(&client).await;
                            activity_handle.edit(|s| if s.device == device {
                                s.analytics = consent.ok();
                            });
                        }
                        for event in &r.account_data {
                            let kind = event.get_field::<String>("type").ok().flatten();
                            if kind.as_deref() == Some("m.ignored_user_list") {
                                // Apply before delivering notifications in this same sync batch.
                                activity_handle.edit(|s| if s.device == device {
                                    s.set_ignored_users(ignored.get().iter().map(ToString::to_string).collect());
                                });
                            } else if kind.as_deref() == Some("m.identity_server") {
                                let _ = tx.send(Event::IdentityServer(device.clone()));
                            } else if matches!(kind.as_deref(), Some(breadcrumbs::EVENT | breadcrumbs::LEGACY)) {
                                let rooms = breadcrumbs::cached(&client).await;
                                activity_handle.edit(|s| {
                                    if s.device == device {
                                        match rooms {
                                            Ok(rooms) => s.recently_viewed = rooms,
                                            Err(e) => s.notice = format!("Reading recently viewed rooms: {e}"),
                                        }
                                    }
                                });
                            } else if matches!(kind.as_deref(), Some(recent_emoji::EVENT | recent_emoji::LEGACY)) {
                                let choices = recent_emoji::cached(&client).await;
                                activity_handle.edit(|s| {
                                    if s.device == device {
                                        match choices {
                                            Ok(choices) => s.emoji_history = choices,
                                            Err(e) => s.notice = format!("Reading frequently used emoji: {e}"),
                                        }
                                    }
                                });
                            } else if kind.as_deref() == Some(dehydration::SECRET) {
                                let envelope = event.get_field::<Value>("content").ok().flatten();
                                activity_handle.edit(|s| {
                                    if s.device == device
                                        && s.dehydration_envelope.is_some()
                                        && envelope != s.dehydration_envelope
                                    {
                                        client.encryption().dehydrated_devices().stop();
                                        s.dehydration_envelope = None;
                                    }
                                });
                            }
                        }
                        if first {
                            let supported = crate::desktop::supports_notifications().await;
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    s.desktop_notifications_supported = supported;
                                    if show_initial_notification_prompt {
                                        s.notification_prompt_title.get_or_insert("Notifications");
                                    }
                                }
                            });
                            let _ = client
                                .state_store()
                                .set_custom_value_no_read(SUMMARY_FILTER, vec![1])
                                .await;
                        }
                        if (!first || resuming) && !r.rooms.joined.is_empty() {
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    s.count_room_arrivals(&client, &r);
                                    s.invalidate_edits(&r);
                                }
                            });
                        }
                        let result = unread_threads.update(&client, &r, &mut pending_receipts).await;
                        show_activity(&unread_threads, result);
                        let user = client.user_id().unwrap();
                        let register = activity_handle
                            .state
                            .read()
                            .unwrap()
                            .device_notifications
                            .is_none();
                        let local = if let Some(event) = r.account_data.iter().find(|e| {
                            e.get_field::<String>("type").ok().flatten().as_ref()
                                == Some(&notification_type)
                        }) {
                            event
                                .get_field::<DeviceNotifications>("content")
                                .ok()
                                .flatten()
                        } else if register && !guest {
                            crate::desktop::set_device_enabled(&client, &device, DeviceNotificationChange::Register)
                                .await
                                .ok()
                        } else {
                            None
                        };
                        if let Some(settings) = local {
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    s.device_notifications = Some(settings);
                                }
                            });
                        }
                        if let Some(rules) = r.account_data.iter().find(|e| {
                            e.get_field::<String>("type").ok().flatten().as_deref()
                                == Some("m.push_rules")
                        }).and_then(|e| e.get_field::<matrix_sdk::ruma::events::push_rules::PushRulesEventContent>("content").ok().flatten()) {
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    s.push_rules_revision += 1;
                                    s.push_rules = Some(rules.global);
                                    s.update_room_mutes();
                                }
                            });
                        }
                        if (!first || resuming) && !r.notifications.is_empty() {
                            activity_handle.edit(|s| {
                                if s.device == device
                                    && (s.desktop_banners_enabled() || s.desktop_settings.sound())
                                    && s.device_notifications_enabled() == Some(true)
                                {
                                    s.desktop_notices.extend(crate::desktop::collect(
                                        &r,
                                        user.as_str(),
                                        s.desktop_settings.show_body(),
                                        &s.ignored_users,
                                    ));
                                }
                            });
                        }
                        if first || retry_capabilities.is_some_and(|at| std::time::Instant::now() >= at)
                            || r.account_data.iter().any(|e| e.get_field::<String>("type").ok().flatten().as_deref() == Some(url_previews::ACCOUNT_EVENT)) {
                            use matrix_sdk::ruma::api::client::discovery::get_capabilities::v3::Request;
                            let enabled = url_previews::account_setting(&client).await;
                            let mut supported = activity_handle.state.read().unwrap().url_preview_server;
                            let mut avatar = None;
                            if supported.is_none() && let Ok(response) = client.send(Request::new()).await {
                                supported = Some(url_previews::server_support(&response.capabilities));
                                avatar = Some(profile_editor::can_change_avatar(&response.capabilities));
                            }
                            retry_capabilities = (supported.is_none() || enabled.is_err())
                                .then(|| std::time::Instant::now() + Duration::from_secs(60));
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    if let Some(allowed) = avatar {
                                        s.can_change_avatar = !s.guest && allowed;
                                    }
                                    s.url_preview_server = supported.filter(|_| enabled.is_ok());
                                    s.account_url_previews = enabled.unwrap_or(None);
                                }
                            });
                        }
                        if first || retry_timezone_support.is_some_and(|at| std::time::Instant::now() >= at) {
                            let supported = timezone_profile::supported(&client).await.ok();
                            retry_timezone_support = supported.is_none().then(|| std::time::Instant::now() + Duration::from_secs(60));
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    s.timezone_publishing_supported = supported;
                                }
                            });
                        }
                        if first && let Ok(versions) = client.supported_versions().await {
                            let private = versions
                                .versions
                                .iter()
                                .any(|v| *v >= matrix_sdk::ruma::api::MatrixVersion::V1_4)
                                || versions
                                    .features
                                    .iter()
                                    .any(|f| f.as_str() == "org.matrix.msc2285.stable");
                            activity_handle.edit(|s| {
                                if s.device == device {
                                    s.private_receipts_supported = Some(private);
                                    s.space_listing_supported = Some(rooms::supports_space_listing(&versions));
                                }
                            });
                        }
                        if first
                            || r.account_data.iter().any(|event| {
                                matches!(
                                    event.get_field::<String>("type").ok().flatten().as_deref(),
                                    Some(invite_policy::STABLE | invite_policy::LEGACY)
                                )
                            })
                        {
                            let policy = invite_policy::read(&client).await;
                            activity_handle.edit(|s| {
                                if s.device != device {
                                    return;
                                }
                                match policy {
                                    Ok(policy) => s.invite_policy = policy,
                                    Err(e) => {
                                        s.notice = format!("Reading invitation controls: {e}")
                                    }
                                }
                            });
                        }
                        let own_changed = first
                            || r.rooms.joined.values().any(|update| {
                                use matrix_sdk::sync::State::{After, Before};
                                let (After(state) | Before(state)) = &update.state;
                                state.iter().any(|e| {
                                    e.get_field::<String>("state_key").ok().flatten().as_deref()
                                        == Some(user.as_str())
                                }) || update.timeline.events.iter().any(|e| {
                                    e.raw()
                                        .get_field::<String>("state_key")
                                        .ok()
                                        .flatten()
                                        .as_deref()
                                        == Some(user.as_str())
                                })
                            });
                        if own_changed {
                            let _ = tx.send(Event::OwnProfile(device.clone()));
                        }
                        let preferences_changed = r.account_data.iter().any(|event| {
                            matches!(event.get_field::<String>("type").ok().flatten().as_deref(),
                                Some(crate::preferences::EVENT | widgets::PROVISIONING_EVENT | "m.widgets"))
                        });
                        if preferences_changed {
                            let _ = tx.send(Event::AccountPreferences(device.clone()));
                        }
                        let info_changed = r.account_data.iter().any(|e| {
                            e.get_field::<String>("type").ok().flatten().as_ref() == Some(&client_info_event)
                        });
                        if !guest && (first || preferences_changed || info_changed || retry_client_info.is_some_and(|at| std::time::Instant::now() >= at)) {
                            retry_client_info = match crate::session::client_information::update(&client).await {
                                Ok(()) => None,
                                Err(e) => {
                                    activity_handle.edit(|s| s.notice = format!("Updating session details: {e}"));
                                    Some(std::time::Instant::now() + Duration::from_secs(60))
                                }
                            };
                        }
                        // Message and typing updates do not invalidate space membership or
                        // room summaries. The open timeline has its own SDK subscription.
                        let changed = first
                            || r.account_data.iter().any(|event| {
                                matches!(
                                    event.get_field::<String>("type").ok().flatten().as_deref(),
                                    Some(
                                        "m.direct"
                                            | media_policy::EVENT
                                            | crate::preferences::EVENT
                                    )
                                )
                            })
                            || !r.rooms.left.is_empty()
                            || !r.rooms.invited.is_empty()
                            || !r.rooms.knocked.is_empty()
                            || r.rooms.joined.values().any(|update| {
                                use matrix_sdk::sync::State::{After, Before};
                                if !update.account_data.is_empty() {
                                    return true;
                                }
                                match &update.state {
                                    After(events) => !events.is_empty(),
                                    Before(events) => {
                                        !events.is_empty()
                                            || update.timeline.events.iter().any(|e| {
                                                e.raw()
                                                    .get_field::<String>("state_key")
                                                    .ok()
                                                    .flatten()
                                                    .is_some()
                                            })
                                    }
                                }
                            });
                        if !changed {
                            // The SDK updates the event cache before yielding sync.
                            // Reactions and their removal don't change its latest event.
                            for (id, update) in &r.rooms.joined {
                                let mut refresh_activity = false;
                                for event in &update.timeline.events {
                                    match event.raw().get_field::<String>("type").ok().flatten().as_deref() {
                                        Some("m.room.redaction") => {
                                            let _ = tx.send(Event::RoomRedaction(device.clone(), id.clone()));
                                            refresh_activity = true;
                                            break;
                                        }
                                        Some("m.reaction") => refresh_activity = true,
                                        _ => (),
                                    }
                                }
                                if refresh_activity {
                                    let _ = tx.send(Event::RoomActivity(device.clone(), Some(id.clone())));
                                }
                            }
                        }
                        first = false;
                        // A room rebuild reads the latest presence from the SDK store in one batch.
                        let presence = if changed { Default::default() } else { presence::parse(r.presence) };
                        Event::Synced(device.clone(), changed, presence, requested, leave_sequence)
                    }
                    Err(e)
                        if matches!(
                            e.client_api_error_kind(),
                            Some(matrix_sdk::ruma::api::error::ErrorKind::UnknownToken(info)) if !info.soft_logout
                        ) =>
                    {
                        let _ = tx.send(Event::Revoked(device.clone()));
                        break;
                    }
                    Err(e) => {
                        use matrix_sdk::ruma::api::error::ErrorKind;
                        let message = match e.client_api_error_kind() {
                            Some(ErrorKind::ResourceLimitExceeded(limit)) => Some(format!(
                                "The homeserver has reached its resource limit. Contact {}", limit.admin_contact
                            )),
                            None | Some(ErrorKind::Unknown) => None,
                            Some(_) => Some(e.to_string()),
                        };
                        tokio::time::sleep(Duration::from_secs(2)).await;
                        Event::SyncError(device.clone(), message)
                    }
                };
                if tx.send(event).is_err() {
                    break;
                }
            }
        }));
    }
    async fn command(&mut self, c: Command, submission: Option<&drafts::Submission>) -> Result<Value> {
        ensure!(
            !self.handle.state.read().unwrap().restart_requested,
            "restart Chatrix to apply this device setting"
        );
        if matches!(c, Command::CancelBrowserLogin) {
            if let Some(login) = self.browser_login.take() {
                login.abort();
                let _ = login.await;
            }
            self.handle.edit(|s| s.browser_login_url = None);
            return Ok(Value::Null);
        }
        ensure!(
            self.browser_login.is_none(),
            "finish or cancel browser sign-in first"
        );
        if matches!(c, Command::CancelLoginQr) {
            self.cancel_login_qr().await;
            return Ok(Value::Null);
        }
        if let Command::ReviewLoginQr(path) = c {
            self.review_login_qr(path).await?;
            return Ok(Value::Null);
        }
        if matches!(c, Command::StartLoginQr) {
            self.start_login_qr().await?;
            return Ok(Value::Null);
        }
        ensure!(self.account.is_some() || self.handle.state.read().unwrap().login_qr.is_none(),
            "finish or cancel QR sign-in first");
        if let Command::Language(language) = c {
            ensure!(self.account.is_some() || self.handle.login_language_selector,
                "language selection is disabled on the sign-in screen");
            let settings = crate::desktop::WindowSettings::change_language(&self.data, language)?;
            self.handle.edit(|s| {
                s.window_settings = settings;
                s.restart_requested = true;
            });
            return Ok(Value::Null);
        }
        if let Command::BrowserLogin { server, user, register } = c {
            ensure!(self.account.is_none(), "already signed in");
            ensure!(!register || self.deployment.setting_defaults.registration != Some(false), "registration is disabled");
            let (url, login) = match crate::session::NewSession::browser_login(&self.data, &server, &user, register).await? {
                crate::session::BrowserFlow::Open(url, login) => (url, login),
                crate::session::BrowserFlow::PasswordRegistration(server) => return Ok(json!({"homeserver":server})),
            };
            self.registration = None;
            self.password_reset = None;
            self.browser_login = Some(login);
            self.handle.edit(|s| {
                s.notice.clear();
                s.browser_login_url = Some(url.clone());
            });
            return Ok(json!(url));
        }
        if let Command::Login(server, user, pass) = c {
            ensure!(self.account.is_none(), "already signed in");
            let account = Account::login(&self.data, &server, &user, &pass).await?;
            self.password_reset = None;
            self.registration = None;
            self.attach(account).await;
            return Ok(Value::Null);
        }
        if let Command::GuestLogin(server) = c {
            ensure!(self.account.is_none(), "already signed in");
            ensure!(!self.deployment.disable_guests, "guest access is disabled");
            let account = crate::session::NewSession::guest(&self.data, &server).await?;
            self.password_reset = None;
            self.registration = None;
            self.attach(account).await;
            return Ok(Value::Null);
        }
        if let Command::Register(action) = c {
            ensure!(self.account.is_none(), "already signed in");
            ensure!(self.deployment.setting_defaults.registration != Some(false), "registration is disabled");
            let debug = self.handle.state.read().unwrap().window_settings.debug_registration == Some(true);
            if debug {
                let phase = match &action {
                    Register::Start { .. } => "start",
                    Register::Continue(_) => "continue",
                    Register::Cancel => "cancel",
                };
                tracing::debug!(target:"chatrix::debug", "registration: {phase}");
            }
            let token = match action {
                Register::Start {
                    server,
                    name,
                    password,
                } => {
                    self.handle.password_policy.validate(crate::session::PasswordContext::registration(&name), &password).await?;
                    self.registration = Some(
                        registration::Registration::new(&self.data, &server, &name, password)
                            .await?,
                    );
                    String::new()
                }
                Register::Continue(token) => token,
                Register::Cancel => {
                    self.registration = None;
                    return Ok(Value::Null);
                }
            };
            let registration = self
                .registration
                .as_mut()
                .context("start registration first")?;
            if let Some(challenge) = registration.advance(token).await? {
                if debug { tracing::debug!(target:"chatrix::debug", "registration: challenge"); }
                return Ok(challenge);
            }
            let account = self.registration.take().unwrap().session.save_registration(&self.data)?;
            if debug { tracing::debug!(target:"chatrix::debug", "registration: complete"); }
            self.password_reset = None;
            self.attach(account).await;
            return Ok(Value::Null);
        }
        if let Command::PasswordReset(action) = c {
            ensure!(self.account.is_none(), "already signed in");
            ensure!(self.deployment.setting_defaults.password_reset != Some(false), "password reset is disabled");
            match action {
                PasswordReset::Pending => {
                    let (_, pending) = self.password_reset.as_ref().context("request a reset email first")?;
                    return Ok(pending.details());
                }
                PasswordReset::Request { server, address } => {
                    let pending = third_party_ids::PendingValidation::request_reset(
                        if server.trim().is_empty() {
                            "matrix.org"
                        } else {
                            server.trim()
                        },
                        &address,
                    )
                    .await?;
                    let details = pending.1.details();
                    self.password_reset = Some(pending);
                    return Ok(details);
                }
                PasswordReset::Finish {
                    password,
                    code,
                    logout_devices,
                } => {
                    let (client, pending) = self
                        .password_reset
                        .as_mut()
                        .context("request a reset email first")?;
                    self.handle.password_policy.validate(crate::session::PasswordContext::Reset, &password).await?;
                    pending
                        .reset_password(client, password, &code, logout_devices)
                        .await?;
                    self.password_reset = None;
                }
                PasswordReset::Cancel => self.password_reset = None,
            }
            return Ok(Value::Null);
        }
        // Joining at an event loads room state and a historical timeline. Keep
        // the general command handler's stack frame out of that SDK call chain.
        if let Command::Room(action) = c {
            return Box::pin(self.manage_room(action)).await;
        }
        let account = self.account.clone().context("sign in first")?;
        // Sending an encrypted source edit also needs the worker stack for
        // the SDK. Bypass the large signed_in_command frame for message actions.
        if let Command::Message { room, row, action } = c {
            return Box::pin(self.message_action(&room, &row, action, submission)).await;
        }
        // Sending the first DM opens a timeline before queueing the message.
        // The extra signed_in_command frame overflows the worker in debug builds.
        if let Command::People(action) = c {
            return Box::pin(self.people(action)).await;
        }
        // History navigation can restore older pages and a saved thread
        // before the room opens. Leave the SDK room on the worker stack.
        if let Command::NavigateHistory { forward } = c {
            Box::pin(self.navigate_history(forward, &account.client)).await?;
            return Ok(Value::Null);
        }
        // Joining a room or opening a leave review from a slash command
        // needs the worker stack otherwise used by signed_in_command.
        if matches!(c, Command::Send { .. }) {
            return Box::pin(self.composer_command(c, account, submission)).await;
        }
        Box::pin(self.signed_in_command(c, account, submission)).await
    }

    async fn composer_command(&mut self, c: Command, account: Arc<Account>, submission: Option<&drafts::Submission>) -> Result<Value> {
        let client = &account.client;
        match c {
            Command::Send {
                room,
                root,
                body,
                markdown,
                commands,
                mentions,
                confirmed_invite,
            } => {
                ensure!(!account.guest, "sign in to send messages");
                let room_context = root.is_none().then_some(room.as_str());
                let action = messages::composer_action(&body, markdown, commands, room_context)?;
                let sending = matches!(action, messages::ComposerAction::Send(_));
                let timeline = self.composer_timeline(&room, root.as_deref(), sending).await?;
                let mut dialog = Value::Null;
                let mut direct_chat = None;
                let mut room_link = None;
                match action {
                    messages::ComposerAction::Help => {
                        let context = timeline.room();
                        let can_change_roles = room_context.is_some() && context.power_levels_or_default().await
                            .user_can_send_state(context.own_user_id(), matrix_sdk::ruma::events::StateEventType::RoomPowerLevels);
                        dialog = json!({"title":"Slash commands", "help":true, "thread":root.is_some(),
                            "canChangeRoles":can_change_roles,
                            "widgets":self.deployment.setting_defaults.widgets != Some(false),
                            "emailInvites":self.deployment.setting_defaults.email_invites(),
                            "reporting":self.deployment.bug_report_endpoint_url.as_ref().is_some_and(|url| !url.is_empty())});
                    }
                    messages::ComposerAction::DeveloperTools => {
                        dialog = json!({"developerTools":{"room":room,"thread":root}});
                    }
                    messages::ComposerAction::BugReport(text) => {
                        let endpoint = self.deployment.bug_report_endpoint_url.as_deref().filter(|url| !url.is_empty())
                            .context("diagnostic reports are not configured")?;
                        dialog = json!({"reportEndpoint":endpoint,"text":text});
                    }
                    messages::ComposerAction::AddWidget(input) => {
                        ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                        widgets::add(&self.handle, timeline.room(), &input).await?;
                    }
                    messages::ComposerAction::Send(mut content) => {
                        messages::apply_mentions(timeline.room(), &mut content, &body, mentions.as_deref()).await?;
                        timeline.send_with_extra_content(RoomMessageEventContent::from(content).into(),
                            self.send_timing_metadata()).await?;
                        self.reveal_after_send(&room, root.as_deref());
                    }
                    messages::ComposerAction::People(action) => {
                        if let People::Ignore(id, ignore) = &action {
                            dialog = if *ignore {
                                json!({"title":"User ignored", "text":format!("New messages from {id} will be hidden.")})
                            } else {
                                json!({"title":"User unignored", "text":format!("New messages from {id} will be visible again.")})
                            };
                        }
                        self.people(action).await?;
                    }
                    messages::ComposerAction::Invite(user, reason) => {
                        let never_warn = if let Some((session, choice)) = confirmed_invite {
                            ensure!(self.handle.media.session_id().as_ref() == Some(&session), "session changed");
                            Some(choice)
                        } else { None };
                        let result = self.invite_person(client, user.as_str(), &room, reason.as_deref(), never_warn).await?;
                        if let Value::String(message) = result {
                            return Ok(json!({"inviteWarning":message}));
                        }
                    }
                    messages::ComposerAction::InviteEmail(address) => {
                        let mut info = identity_directory::EmailInvitation::review(address, timeline.room(), &self.deployment).await?;
                        info["command"] = json!(body);
                        return Ok(info);
                    }
                    messages::ComposerAction::Topic => {
                        let room = timeline.room();
                        dialog = json!({"title":room.display_name().await?.to_string(),
                            "text":room.topic().filter(|s| !s.is_empty()).unwrap_or_else(|| "No topic set".into()),
                            "html":profile_editor::formatted_topic(room).await?});
                    }
                    messages::ComposerAction::SetTopic(topic) => {
                        self.edit_profile(EditTarget::Room(room.clone()), ProfileEdit::Topic(topic)).await?;
                    }
                    messages::ComposerAction::DiscardSession => {
                        timeline.room().discard_room_key().await?;
                    }
                    messages::ComposerAction::ReviewDevice { device, fingerprint } => {
                        dialog = json!({"title":"Verify this session?", "device":device, "fingerprint":fingerprint});
                    }
                    messages::ComposerAction::MarkDirect(direct) => {
                        people::mark_direct_chat(timeline.room(), direct).await?;
                    }
                    messages::ComposerAction::ChangeRole(user, level) => {
                        dialog = roles::command_role(timeline.room(), &user, level, None).await?;
                    }
                    messages::ComposerAction::OpenRoom { address, join } => {
                        let link = navigation::LinkedRoom::from_command(client, &address).await?;
                        let joined = if join { link.join_if_needed(client).await? } else { None };
                        room_link = Some((link, joined));
                    }
                    messages::ComposerAction::ReviewLeave(alias) => {
                        let target = match alias {
                            Some(alias) => navigation::joined_room_by_alias(client, &alias)?.room_id().to_string(),
                            None => room.clone(),
                        };
                        let options = Box::pin(leaving::options(&self.handle, client, &target)).await?;
                        dialog = json!({"leave":options});
                    }
                    messages::ComposerAction::Upgrade(version, creators) => {
                        let context = timeline.room();
                        let review = versions::version_page(context, "reviewCommand", "", false, Some(version), &creators).await?;
                        dialog = json!({"upgrade":review, "creators":creators, "title":context.display_name().await?.to_string()});
                    }
                    messages::ComposerAction::DirectChat(user, text) => {
                        let destination = people::direct_chat(client, &user).await?;
                        if !text.is_empty() {
                            destination.send_queue().send(RoomMessageEventContent::text_plain(text).into()).await?;
                        }
                        direct_chat = Some(destination);
                    }
                    messages::ComposerAction::Rename(target, name) => {
                        self.edit_profile(target, ProfileEdit::Name(name)).await?;
                    }
                    messages::ComposerAction::Avatar(target, Some(uri)) => {
                        self.edit_profile(target, ProfileEdit::AvatarUrl(uri)).await?;
                    }
                    messages::ComposerAction::Avatar(target, None) => {
                        let (kind, id, title) = match &target {
                            EditTarget::Account => ("account", "", "My profile"),
                            EditTarget::Membership(id) => ("member", id.as_str(), "My room profile"),
                            EditTarget::Room(id) => ("room", id.as_str(), "Room settings"),
                        };
                        dialog = json!({"chooseAvatar":kind, "id":id, "title":title});
                    }
                }
                let root = root.map(matrix_sdk::ruma::EventId::parse).transpose()?;
                if let Some(submission) = submission {
                    self.clear_sent_draft(submission).await;
                }
                self.record_sent_text(&room, body, root, mentions.unwrap_or_default());
                if let Some(destination) = direct_chat {
                    Box::pin(self.select_direct_chat(&destination)).await?;
                }
                if let Some((link, joined)) = room_link {
                    Box::pin(self.show_linked_room(link, joined)).await?;
                }
                Ok(dialog)
            }
            _ => unreachable!("only composer commands are dispatched here"),
        }
    }

    async fn signed_in_command(&mut self, c: Command, account: Arc<Account>, submission: Option<&drafts::Submission>) -> Result<Value> {
        let client = &account.client;
        if account.guest && matches!(&c, Command::LaunchManager { .. } | Command::LoadWidget { .. }
            | Command::RevokeWidgetLoad { .. } | Command::RemoveWidget { .. }
            | Command::ChangeWidgetLayout { .. } | Command::PublishWidgetLayout(_))
        {
            anyhow::bail!("sign in to use room extensions");
        }
        if matches!(&c, Command::Appearance(key, _) | Command::AccountPreference(key, _) if key == "enableWidgetScreenshots") {
            ensure!(!account.guest && self.deployment.setting_defaults.widgets != Some(false), "widget screenshots unavailable");
        }
        if matches!(&c, Command::AccountPreference(key, _) | Command::RoomTimelineSettings { key, .. } if key == "showChatEffects") {
            ensure!(!self.handle.state.read().unwrap().reduced_motion, "chat effects are off while your system requests reduced motion");
        }
        let record_search = matches!(&c, Command::SelectSearchResult(_));
        let notification = matches!(&c, Command::OpenNotification(_));
        match c {
            Command::IrcDisplayNameWidth { room, width, require_open } => {
                if !room.is_empty() {
                    if require_open {
                        self.timeline(&room)?;
                    } else {
                        ensure!(client.get_room(&RoomId::parse(&room)?).is_some_and(|r| r.state() == matrix_sdk::RoomState::Joined), "join the room first");
                    }
                }
                let settings = crate::appearance::Appearance::change_irc_width(&account.directory, room, width)?;
                self.handle.edit(|s| s.appearance = settings);
            }
            Command::PanelWidth(id, changes) => self.save_panel_width(&id, |saved, _| {
                saved.width = changes.width.or(saved.width);
                if id == "rooms" && changes.width.is_some() {
                    // A first resize at a fractional limit leaves Element's
                    // grip using its default request for all available space.
                    saved.reopen_percent = changes.reopen_percent.or(saved.reopen_percent).or(Some(100));
                }
                saved.collapsed = changes.collapsed.or(saved.collapsed);
                Ok(())
            })?,
            Command::RoomListWidth(width) => self.save_panel_width("rooms", |saved, state| {
                let (_, range) = state.room_list_size.context("no resizable room list")?;
                let width = width.map(|w| w as f32);
                ensure!(width.is_none_or(|w| (range.min..=range.max).contains(&w)),
                    "room list width is outside the layout's resize range");
                saved.width = width;
                saved.reopen_percent = None;
                Ok(())
            })?,
            Command::RoomListCollapsed(choice) => self.save_panel_width("rooms", |saved, state| {
                ensure!(state.room_list_size.is_some(), "no resizable room list");
                saved.collapsed = choice;
                Ok(())
            })?,
            Command::SetPin(room, event, pin) => self.set_pin(&room, &event, pin).await?,
            Command::UnpinAll(room, expected) => self.unpin_all(&room, &expected).await?,
            Command::ChangePassword(current, new) => account.change_password(current, new, &self.handle.password_policy).await?,
            Command::RoomKeys {
                session,
                path,
                passphrase,
                export,
            } => {
                ensure!(
                    self.handle.media.session_id().as_ref() == Some(&session),
                    "account changed"
                );
                return Ok(json!(
                    account.transfer_room_keys(path, passphrase, export).await?
                ));
            }
            Command::PanelHistory { room, value } => {
                self.save_panel_history(room.as_deref(), &value)?;
                if room.as_ref().is_some_and(|id| self.timeline(id).is_ok()) {
                    Box::pin(self.restore_room_panel()).await?;
                }
            }
            Command::ShowRoomPanel(page) => {
                ensure!(!matches!(page, Some(RoomPanel::Extensions)) || self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                self.handle.edit(|s| {
                    if !s.has_room_panel || s.selection.room.is_empty() {
                        return;
                    }
                    if matches!(page, Some(RoomPanel::Timeline)) && !s.has_maximised_widget() {
                        return;
                    }
                    let closing_chat = page.is_none() && matches!(s.active_room_panel(), Some(RoomPanel::Timeline));
                    let panels = &mut s.selection.room_panels;
                    if let Some(page) = page {
                        panels.insert(s.selection.room.clone(), SavedRoomPanel::open(page));
                    } else if let Some(saved) = panels.get_mut(&s.selection.room) {
                        saved.open = false;
                    } else if closing_chat {
                        panels.insert(s.selection.room.clone(), SavedRoomPanel {
                            open: false, ..SavedRoomPanel::open(RoomPanel::Timeline)
                        });
                    }
                });
                self.save_selection()?;
                Box::pin(self.restore_room_panel()).await?;
            }
            Command::ReopenRoomPanel => {
                self.handle.edit(|s| {
                    if s.has_room_panel && !s.selection.room.is_empty() {
                        let maximised = s.has_maximised_widget();
                        let card = s.selection.room_panels.entry(s.selection.room.clone())
                            .or_insert_with(|| SavedRoomPanel::open(RoomPanel::Info));
                        if matches!(card.page, RoomPanel::Timeline) && !maximised {
                            *card = SavedRoomPanel::open(RoomPanel::Info);
                        }
                        if card.cards.as_ref().is_some_and(Vec::is_empty) { card.cards = None; }
                        card.open = true;
                    }
                });
                self.save_selection()?;
                Box::pin(self.restore_room_panel()).await?;
            }
            Command::RestoreRoomPanel => {
                Box::pin(self.restore_room_panel()).await?;
            }
            Command::OpenRoomWidget(room, event) => {
                {
                    let mut state = self.handle.state.write().unwrap();
                    ensure!(state.has_room_panel && state.selection.room == room, "the room panel is unavailable");
                    ensure!(state.room_widgets.as_ref().is_some_and(|w| w.available_in_panel(&event)),
                        "the widget is no longer available in Extensions");
                    state.selection.room_panels.insert(room, SavedRoomPanel {
                        widget: Some(event), ..SavedRoomPanel::open(RoomPanel::Extensions)
                    });
                }
                self.save_selection()?;
                Box::pin(self.restore_room_panel()).await?;
            }
            Command::MoreThreads(id) => {
                self.timeline(&id)?;
                self.thread_list
                    .as_ref()
                    .context("open the thread list first")?
                    .next_page();
            }
            Command::FilterThreads { room, mine } => {
                ensure!(!account.guest, "sign in to view threads");
                let room = self.timeline(&room)?.room().clone();
                {
                    let state = self.handle.state.read().unwrap();
                    ensure!(matches!(state.room_panel, Some(RoomPanel::Threads)) && state.conversation.is_none(), "open the thread list first");
                }
                self.thread_list = None;
                self.thread_list = Some(threads::ThreadList::open(room, self.handle.clone(), mine));
            }
            Command::OpenThread(room, root) => {
                let thread = matrix_sdk::ruma::EventId::parse(&root)?;
                Box::pin(self.show_thread(&room, thread, None)).await?;
            }
            Command::EarlierReplies(room, root) => self.earlier_replies(&room, &root).await?,
            Command::Send { .. } |
            Command::Room(_) | Command::Message { .. } | Command::People(_) | Command::NavigateHistory { .. } =>
                unreachable!("dispatched separately"),
            Command::Appearance(key, value) => {
                ensure!(!account.guest || !matches!(key.as_str(), crate::sections::DATA | crate::sections::ORDER),
                    "sign in to edit custom sections");
                if key == "analyticsOptIn" {
                    ensure!(!account.guest && self.handle.state.read().unwrap().analytics_host.is_some(),
                        "analytics are unavailable");
                }
                if key == "userTimezonePublish" && value == "true" {
                    ensure!(!account.guest && timezone_profile::supported(client).await?,
                        "your homeserver does not allow publishing a timezone");
                }
                if matches!(key.as_str(), "feature_bridge_state" | "feature_mjolnir") {
                    ensure!(!account.guest && self.handle.state.read().unwrap().labs_flags_visible(),
                        "experimental settings are unavailable");
                    ensure!(self.deployment.feature_override(&key).is_none(),
                        "this feature is controlled by the deployment");
                }
                let settings =
                    crate::appearance::Appearance::change(&account.directory, &key, &value)?;
                if key == "lowBandwidth" {
                    self.apply_bandwidth(client, settings.low_bandwidth(&self.deployment.setting_defaults)).await?;
                }
                let mut selection_changed = false;
                self.handle.edit(|s| {
                    if s.appearance.user_timezone != settings.user_timezone
                        || s.appearance.current_profiles != settings.current_profiles
                        || s.appearance.show_hidden_events_in_timeline != settings.show_hidden_events_in_timeline {
                        s.filtered_rows.take();
                    }
                    s.appearance = settings;
                    if key == "Spaces.enabledMetaSpaces" {
                        selection_changed = s.update_sidebar_groups();
                    }
                    s.clear_disabled_typing();
                });
                if selection_changed {
                    self.save_selection()?;
                }
                if matches!(key.as_str(), "userTimezone" | "userTimezonePublish") {
                    self.publish_timezone().await?;
                }
                if key == "feature_mjolnir" {
                    self.synced(true).await?;
                }
            }
            Command::IntegrationProvisioning(enabled) => {
                ensure!(!account.guest, "sign in to manage integrations");
                ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                widgets::set_provisioning(client, enabled).await?;
                self.handle.edit(|s| s.integration_provisioning = enabled);
            }
            Command::LaunchManager { room, session, reviewed, terms, screen } => {
                ensure!(self.handle.media.session_id().as_ref() == Some(&session), "account changed");
                ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                reviewed.check_current(client, &self.deployment.integration_manager).await?;
                let dark = {
                    let state = self.handle.state.read().unwrap();
                    state.appearance.dark(state.system_dark, &state.preferences, &state.setting_defaults)
                };
                let target = self.timeline(&room)?.room();
                let edit_type = || async {
                    if let ManagerScreen::Edit { id, event, .. } = &screen {
                        return Ok(Some(widgets::editable_type(&self.handle, target, id, event, &reviewed, &self.deployment.integration_manager).await?));
                    }
                    Ok::<Option<String>, anyhow::Error>(None)
                };
                edit_type().await?;
                let connection = reviewed.connect(target, dark, terms.as_deref()).await?;
                reviewed.check_current(client, &self.deployment.integration_manager).await?;
                match connection {
                    integrations::Connection::Terms(terms) => return Ok(json!({"terms":terms})),
                    integrations::Connection::Open(mut url) => {
                        if let Some(kind) = edit_type().await? && let ManagerScreen::Edit { id, .. } = &screen {
                            url.query_pairs_mut().append_pair("screen", &format!("type_{kind}")).append_pair("integ_id", id);
                        } else if matches!(screen, ManagerScreen::Stickers) {
                            url.query_pairs_mut().append_pair("screen", "type_m.stickerpicker");
                        }
                        self.widget_viewer = Some(crate::widget_viewer::Viewer::open(room,
                            crate::widget_viewer::Content::Manager(reviewed, screen), session, url, "Integration manager", &self.handle).await?);
                    }
                }
            }
            Command::LaunchPicker { target, session, picker } => {
                ensure!(self.handle.media.session_id().as_ref() == Some(&session), "account changed");
                let dark = {
                    let state = self.handle.state.read().unwrap();
                    ensure!(target.can_post(&state) && state.stickers_enabled(), "sticker picker is not available here");
                    state.appearance.dark(state.system_dark, &state.preferences, &state.setting_defaults)
                };
                let room = self.timeline(&target.room)?.room().clone();
                let (url, settings) = picker.load(&room, dark).await?;
                let name = picker.name.clone();
                let provider = widget_permissions::Provider {room, session:session.clone(), name:name.clone(), backend:self.handle.clone(),
                    instance:widget_permissions::Instance::Picker(picker, target.clone()), settings, directory:account.directory.clone()};
                self.widget_viewer = Some(crate::widget_viewer::Viewer::open(target.room,
                    crate::widget_viewer::Content::Widget(provider, false), session, url, &name, &self.handle).await?);
            }
            Command::ManagerRequest { viewer, request, approved } => {
                let window = self.widget_viewer.as_mut().context("integration manager closed")?;
                ensure!(window.active(&self.handle)?, "integration manager no longer active");
                let (room, manager, screen) = window.manager(&viewer).context("integration manager changed")?;
                if request["action"] == "close_scalar" {
                    self.widget_viewer = None;
                } else if request["action"] == "get_open_id_token" {
                    ensure!(request["room_id"].is_null() && approved, "OpenID request not approved");
                    manager.check_current(client, &self.deployment.integration_manager).await?;
                    return integrations::identity_proof(client).await;
                } else {
                    if matches!(request["action"].as_str(), Some("set_widget" | "send_event" | "set_bot_options" | "set_plumbing_state" | "invite" | "kick" | "set_bot_power")) {
                        manager.check_current(client, &self.deployment.integration_manager).await?;
                    }
                    let target = self.active.as_ref().map(|a| a.timeline.room())
                        .filter(|target| target.room_id().as_str() == room).context("room is no longer open")?;
                    return integrations::manager_action(&self.handle, target, screen, &request, approved).await;
                }
            }
            Command::AccountPreference(key, value) if key == "urlPreviewsEnabled" => {
                ensure!(!account.guest, "sign in to change account link previews");
                ensure!(self.deployment.setting_defaults.url_previews_feature != Some(false)
                    && self.handle.state.read().unwrap().url_preview_server == Some(true),
                    "link previews unavailable");
                let enabled = (!value.is_empty()).then(|| value.parse()).transpose()?;
                url_previews::save_account_setting(client, enabled).await?;
                self.handle.edit(|s| s.account_url_previews = enabled);
            }
            Command::AccountPreference(key, value) if key == "recent_emoji" => {
                ensure!(!account.guest, "sign in to edit frequently used emoji");
                recent_emoji::replace(client, &value).await?;
            }
            Command::AccountPreference(key, value) if key == "room_directory_servers" => {
                ensure!(!account.guest, "sign in to edit directory servers");
                self.set_preferences(directory::replace_servers(client, &self.deployment.room_directory.servers, &value).await?);
            }
            Command::AccountPreference(key, value) if key == "breadcrumb_rooms" => {
                ensure!(!account.guest, "sign in to edit recently viewed rooms");
                self.replace_visits(client, &value).await?;
            }
            Command::AccountPreference(key, value) => {
                ensure!(!account.guest, "sign in to edit account settings");
                if key == "deviceClientInformationOptIn" {
                    ensure!(self.handle.state.read().unwrap().analytics_host.is_some(),
                        "session recording is unavailable");
                }
                ensure!(
                    key != "video-rooms-space"
                        || self.deployment.feature_enabled("feature_video_rooms"),
                    "video rooms are disabled"
                );
                let prefs = if matches!(key.as_str(), "home-space" | "orphans-space" | "video-rooms-space") {
                    crate::preferences::AccountPreferences::change_flag(
                        client, "Spaces.enabledMetaSpaces", &key, value.parse()?,
                        self.deployment.setting_defaults.meta_spaces.clone().unwrap_or_else(crate::preferences::default_meta_spaces),
                    ).await?
                } else {
                    crate::preferences::AccountPreferences::change(client, &key, &value).await?
                };
                self.set_preferences(prefs);
            }
            Command::SetAnalyticsConsent { device, enabled, prompt } => {
                ensure!(self.matches(&device), "account changed");
                ensure!(!account.guest && self.handle.state.read().unwrap().analytics_host.is_some(), "analytics are unavailable");
                let consent = analytics::Consent::save(client, enabled, prompt).await?;
                self.handle.edit(|s| s.analytics = Some(consent));
            }
            Command::CheckAccountAvatar => self.check_account_avatar().await?,
            Command::EditProfile(target, edit) => return self.edit_profile(target, edit).await,
            Command::ReviewLogout => {
                use matrix_sdk::encryption::recovery::RecoveryState;
                let encryption = client.encryption();
                let user = client.user_id().context("signed out")?;
                let other_verified = encryption.get_user_devices(user).await.is_ok_and(|keys| {
                    keys.devices().any(|device| account.can_verify_current(&device))
                });
                let recoverable = other_verified || (encryption.recovery().state() == RecoveryState::Enabled
                    && encryption.backups().are_enabled().await
                    && encryption.backups().fetch_exists_on_server().await.unwrap_or(false));
                return Ok(json!({"recoverable":recoverable}));
            }
            Command::Logout | Command::Deactivate { .. } => {
                if let Command::Deactivate { erase, session, password } = c {
                    ensure!(self.deployment.setting_defaults.deactivate.unwrap_or(true), "account deactivation is disabled");
                    if let Some(challenge) = identity::deactivate(client, erase, session, password).await? {
                        return Ok(challenge);
                    }
                } else {
                    account.logout().await?;
                }
                self.clear_session().await?;
            }
            Command::OpenHome => {
                self.close_timeline();
                self.handle.edit(|s| {
                    s.selection.home = true;
                    s.selection.space = if s.preferences.sidebar.home {
                        "home-space".into()
                    } else {
                        String::new()
                    };
                    s.profile = None;
                    s.room_list_page = RoomListPage::Rooms;
                    s.narrow_navigation = false;
                    s.room_switcher_open = false;
                });
                self.save_selection()?;
            }
            Command::SelectSearchResult(id) if self.handle.state.read().unwrap().rooms.iter().any(|r| r.space && r.id == id) => {
                self.select_space(id.clone(), client)?;
                if !account.guest {
                    self.set_preferences(crate::preferences::AccountPreferences::update_recent_rooms(client, Some(&id)).await?);
                }
            }
            Command::SelectRoom(id) | Command::SelectSearchResult(id) | Command::OpenNotification(id) => {
                let entering = self.timeline(&id).is_err();
                self.select(&id).await?;
                if entering { self.record_room_view(&id); }
                if notification && self.handle.state.read().unwrap().navigation.historical {
                    self.open_timeline(&id, None).await?;
                }
                self.handle.edit(|s| {
                    s.narrow_navigation = false;
                    if notification {
                        s.room_search_request = None;
                        s.navigation.reveal_end();
                    }
                    s.focus_draft = Some(crate::media::AttachmentTarget::room(id.clone()));
                    if s.room_switcher_open || matches!(s.room_list_page, RoomListPage::LinkedRoom(_)) {
                        s.room_switcher_open = false;
                        s.room_list_page = RoomListPage::Rooms;
                        s.profile = None;
                    }
                });
                if notification && self.handle.state.read().unwrap().widget_hides_chat() {
                    Box::pin(self.show_widget_chat(&id)).await?;
                }
                if record_search && !account.guest {
                    self.set_preferences(crate::preferences::AccountPreferences::update_recent_rooms(client, Some(&id)).await?);
                }
                self.save_selection()?;
            }
            Command::ClearRoomSearches => {
                ensure!(!account.guest, "sign in to clear recent searches");
                self.set_preferences(crate::preferences::AccountPreferences::update_recent_rooms(client, None).await?);
            }
            Command::RecordEmoji(emoji) => {
                let choices = recent_emoji::record(client, &emoji).await?;
                self.handle.edit(|s| s.emoji_history = choices);
            }
            Command::OpenEvent(room, event) => self.open_event(&room, &event).await?,
            Command::OpenReadMarker(room) => self.open_read_marker(&room).await?,
            Command::DismissReadMarker(room, reveal_end) => self.dismiss_read_marker(&room, reveal_end).await?,
            Command::OpenPollHistory(room) => self.open_poll_history(room)?,
            Command::PollPermalink(room, start) => {
                let event = Box::pin(self.history_target(&room, &start)).await?;
                return Ok(json!(RoomId::parse(room)?.matrix_to_event_uri(event).to_string()));
            }
            Command::ShowPollInRoom(room, start) => {
                let target = Box::pin(self.history_target(&room, &start)).await?;
                Box::pin(self.open_poll(&room, &start, &target)).await?;
                self.handle.edit(|s| {
                    s.room_list_page = RoomListPage::Rooms;
                    s.room_switcher_open = false;
                    s.profile = None;
                });
                self.save_selection()?;
            }
            Command::EarlierPolls(room) => self.earlier_polls(&room)?,
            Command::VoteFromHistory { room, event, key, answers } => {
                Box::pin(self.vote_from_history(&room, &event, &key, answers)).await?
            }
            Command::ClosePollHistory => {
                self.poll_load = Default::default();
                self.poll_history = None;
                self.handle.edit(State::close_poll_history);
            }
            Command::Later(room) => self.later_events(&room).await?,
            Command::ReturnToLive(room) => {
                self.timeline(&room)?;
                if self.handle.state.read().unwrap().navigation.historical {
                    self.open_timeline(&room, None).await?;
                }
            }
            Command::SetSpaceBranchExpanded(path, expanded) => self.set_space_branch_expanded(path, expanded)?,
            Command::RemoveWidget { room, id, event } => {
                ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                widgets::remove(&self.handle, self.timeline(&room)?.room(), id, &event).await?;
            }
            Command::RevokeWidgetLoad { room, id, event } => {
                ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                widgets::revoke_load(&self.handle, self.timeline(&room)?.room(), &id, &event).await?;
                if self.widget_viewer.as_ref().is_some_and(|viewer| viewer.is_widget(&event)) {
                    self.widget_viewer = None;
                }
            }
            Command::LoadWidget { room, event, session, origin, grant, inline } => {
                ensure!(self.handle.media.session_id().as_ref() == Some(&session), "account changed");
                let (review, dark) = {
                    let s = self.handle.state.read().unwrap();
                    ensure!(s.selection.room == room, "room changed");
                    (s.room_widgets.as_ref().and_then(|w| w.load_review(&event)).context("widget changed")?,
                     s.appearance.dark(s.system_dark, &s.preferences, &s.setting_defaults))
                };
                let target = self.timeline(&room)?.room().clone();
                let (url, settings) = widgets::load_url(&self.handle, &target, &review.id, &event, &origin, grant, dark).await?;
                self.handle.edit(|s| {
                    if let Some(widgets) = &mut s.room_widgets {
                        widgets.mark_loaded(&event);
                    }
                });
                let provider = widget_permissions::Provider { room:target, session:session.clone(), instance:widget_permissions::Instance::Room(event),
                    name:review.name.clone(), backend:self.handle.clone(), settings, directory:account.directory.clone() };
                self.widget_viewer = Some(crate::widget_viewer::Viewer::open(room,
                    crate::widget_viewer::Content::Widget(provider, inline), session, url, &review.name, &self.handle).await?);
            }
            Command::WidgetApprovals { room, scope, input } => {
                return self.widget_approvals(&room, &scope, &input).await;
            }
            Command::WidgetOpenIdPermissions(input) => {
                let writable = !account.guest && self.deployment.setting_defaults.widgets != Some(false);
                return widget_permissions::open_id_setting(&account.directory,
                    client.user_id().context("signed out")?.as_str(), input, writable);
            }
            Command::ChangeWidgetLayout { room, id, change } => {
                ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                let maximise = matches!(change, widgets::LayoutChange::Maximise);
                widgets::change_layout(self.timeline(&room)?.room(), &id, change).await?;
                let can_show_chat = {
                    let state = self.handle.state.read().unwrap();
                    state.has_room_panel && state.has_widget_panel
                };
                if maximise && can_show_chat {
                    self.show_widget_chat(&room).await?;
                }
            }
            Command::PublishWidgetLayout(room) => {
                ensure!(self.deployment.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                widgets::publish_layout(self.timeline(&room)?.room()).await?;
            }
            Command::HideLinkPreviews { room, event, thread, hidden } => {
                ensure!(self.handle.state.read().unwrap().preview_row(&room, &event, thread.as_deref()).is_some(),
                    "link previews are unavailable for this message");
                let settings = crate::appearance::Appearance::hide_link_previews(&account.directory, event, hidden)?;
                self.handle.edit(|s| s.appearance = settings);
            }
            Command::ShowRoomListPage(page) => {
                self.handle.show_room_list_page(page);
                self.save_selection()?;
            }
            Command::SelectSpace(id) => {
                {
                    let s = self.handle.state.read().unwrap();
                    ensure!(
                        id.is_empty()
                            || s.preferences.sidebar.includes_space(&id)
                            || s.rooms.iter().any(|r| r.space && r.id == id),
                        "unknown space"
                    );
                }
                self.select_space(id, client)?;
            }
            Command::SaveDraft { device, target } => self.write_composer(&device, target).await?,
            Command::StoreMessageEdit { device, target } =>
                self.write_edit(&device, target).await.context("Saving unfinished message edit")?,
            Command::CreatePoll {
                target,
                question,
                answers,
                hidden,
            } => {
                let poll = polls::start(question, answers, hidden)?;
                let root = target.thread.as_ref().map(|id| id.as_str());
                self.composer_timeline(&target.room, root, true)
                    .await?
                    .send(poll.into())
                    .await?;
                self.reveal_after_send(&target.room, root);
            }
            Command::ShareLocation {
                target,
                asset,
                latitude,
                longitude,
                description,
            } => {
                ensure!(self.deployment.setting_defaults.location_sharing != Some(false), "location sharing disabled by deployment");
                let uri = geo_uri::GeoUri::try_from((latitude, longitude))?.to_string();
                let description = description.trim();
                let body = if description.is_empty() {
                    format!("Location: {uri}")
                } else {
                    format!("{description}: {uri}")
                };
                let root = target.thread.as_ref().map(|id| id.as_str());
                let timeline = self.composer_timeline(&target.room, root, true).await?;
                let description = (!description.is_empty()).then(|| description.to_owned());
                // Threaded location sends can exhaust the worker stack when
                // polled inside the command handler. Still await queue acceptance.
                tokio::spawn(async move {
                    timeline.send_location(body, uri, description, None, Some(asset), None).await
                }).await??;
                self.reveal_after_send(&target.room, root);
            }
            Command::Earlier(id) => {
                let at_start = self.timeline(&id)?.paginate_backwards(40).await?;
                self.handle.edit(|s| {
                    if s.navigation.at_start != at_start {
                        s.navigation.at_start = at_start;
                        s.filtered_rows.take();
                    }
                });
            }
            Command::EarlierFiles(id) => Box::pin(self.earlier_files(&id)).await?,
            Command::SendAttachment {
                target,
                draft,
                caption,
                mentions,
            } => {
                ensure!(!account.guest, "sign in to send attachments");
                use matrix_sdk::ruma::events::room::message::TextMessageEventContent;
                use matrix_sdk_ui::timeline::{AttachmentConfig, AttachmentSource};
                let (filename, mime, bytes, upload) = self
                    .handle
                    .media
                    .attachment(&target, |file| {
                        (file.id == draft).then(|| {
                            (
                                file.name.clone(),
                                file.mime.clone(),
                                file.bytes.clone(),
                                file.upload_config(),
                            )
                        })
                    })
                    .flatten()
                    .context("attachment changed; choose the file again")?;
                let content = AttachmentSource::Data {
                    filename,
                    bytes: bytes.to_vec(),
                };
                let mut text = TextMessageEventContent::plain(&caption);
                let root = target.thread.as_ref().map(|id| id.as_str());
                let timeline = self.composer_timeline(&target.room, root, true).await?;
                let room = timeline.room();
                let config = AttachmentConfig {
                    extra_content: self.send_timing_metadata(),
                    mentions: if let Some(tokens) = mentions {
                        let notify = messages::should_notify_room(room, &caption, &caption, &tokens).await?;
                        Some(crate::mentions::format_mentions(&mut text.body, &mut text.formatted, room.own_user_id(), notify))
                    } else {
                        None
                    },
                    caption: (!caption.trim().is_empty()).then_some(text),
                    ..upload
                };
                // Building the thread reply can overflow the command handler's
                // stack. Wait for queue acceptance before consuming the draft.
                tokio::spawn(async move {
                    timeline.send_attachment(content, mime, config).use_send_queue().await
                }).await??;
                self.reveal_after_send(&target.room, root);
                self.handle.media.discard_attachment(&target, &draft);
            }
            Command::Devices => {
                let devices = client
                    .encryption()
                    .get_user_devices(client.user_id().unwrap())
                    .await?;
                self.handle.edit(|s| {
                    s.devices = devices
                        .devices()
                        .filter(|d| !d.is_dehydrated())
                        .map(|d| d.device_id().to_string())
                        .filter(|id| *id != s.device)
                        .collect()
                });
            }
            Command::ListSessions => {
                let status = login_qr::availability(client).await;
                self.handle.edit(|s| s.login_qr_availability = status);
                let language = {
                    let state = self.handle.state.read().unwrap();
                    state.window_settings.language(state.configured_language())
                };
                return account.devices(language).await;
            }
            Command::GrantLoginQr => self.grant_login_qr(client).await?,
            Command::AuthorizeLoginQr => return Ok(json!(self.login_provider_url().await?)),
            Command::CheckLoginCode(code) => self.check_login_code(&code).await?,
            Command::SessionNotifications { device, enabled, target } => {
                let settings = if let Some(target) = target {
                    crate::session::pushers::set(client, &device, &target, enabled.context("missing notification choice")?).await?
                } else {
                    // Notifications and the explorer edit this desktop directly.
                    ensure!(self.matches(&device), "the signed-in session has changed");
                    Some(crate::desktop::set_device_enabled(client, &device, DeviceNotificationChange::Set(enabled)).await?)
                };
                if let Some(settings) = settings {
                    self.handle.edit(|s| {
                        if s.device == device {
                            s.device_notifications = Some(settings);
                        }
                    });
                }
            }
            Command::DesktopNotifications(key, value) => {
                if key == "feature_notification_settings2" {
                    ensure!(!account.guest && self.handle.state.read().unwrap().notification_lab_visible(),
                        "notification settings beta is unavailable");
                }
                let settings =
                    crate::desktop::NotificationSettings::change(&account.directory, &key, value)?;
                self.handle.edit(|s| s.desktop_settings = settings);
            }
            Command::AnswerNotificationPrompt { device, enable } => {
                ensure!(self.matches(&device), "the signed-in session has changed");
                if self.handle.state.read().unwrap().notification_prompt().is_none() {
                    return Ok(Value::Null);
                }
                let key = if enable {
                    let target = crate::desktop::set_device_enabled(client, &device, DeviceNotificationChange::Set(Some(true))).await?;
                    self.handle.edit(|s| s.device_notifications = Some(target));
                    "notificationsEnabled"
                } else {
                    "notifications_hidden"
                };
                let settings = crate::desktop::NotificationSettings::change(&account.directory, key, Some(true))?;
                self.handle.edit(|s| s.desktop_settings = settings);
            }
            #[cfg(target_os = "linux")]
            Command::Startup(choice) => {
                let mode = crate::desktop::autostart::Startup::set(&choice)?;
                self.handle.edit(|s| s.startup = Some(mode));
            }
            Command::WindowPreference(key, value) => {
                let settings = crate::desktop::WindowSettings::change(&self.data, &key, value)?;
                self.handle.edit(|s| s.window_settings = settings);
            }
            Command::AcknowledgeNotice => {
                if let Some(notice) = &self.deployment.user_notice {
                    crate::config::write_file(&notice.acknowledgement(&self.data), b"1")?;
                    self.handle.edit(|s| s.user_notice = None);
                }
            }
            Command::DismissSessionReminder { device, reminder, later } => {
                ensure!(self.matches(&device), "the signed-in session has changed");
                let mut state = self.handle.state.write().unwrap();
                state.session_reminders.dismiss(reminder, later, &account.directory)?;
                let _ = self.handle.wake.try_send(());
            }
            Command::DismissUpdate(version) => {
                ensure!(self.handle.state.read().unwrap().update.as_ref().is_some_and(|u| u.version == version), "available update changed");
                crate::updates::defer(&self.data, &version)?;
                self.handle.edit(|s| s.update = None);
            }
            Command::ClearUpdateDeferral => crate::updates::clear_deferral(&self.data)?,
            Command::TestNotification => {
                let (banners, sound) = {
                    let state = self.handle.state.read().unwrap();
                    ensure!(
                        state.device_notifications_enabled() == Some(true),
                        "notifications are off for this session"
                    );
                    let rules = state
                        .push_rules
                        .as_ref()
                        .context("waiting for notification rules")?;
                    ensure!(
                        !rules
                            .override_
                            .get(".m.rule.master")
                            .is_some_and(|r| r.enabled),
                        "account notifications are off"
                    );
                    (
                        state.desktop_banners_enabled(),
                        state.desktop_settings.sound(),
                    )
                };
                let channels = match (banners, sound) {
                    (true, true) => "a desktop banner and sound",
                    (true, false) => "a desktop banner",
                    (false, true) => "sound",
                    (false, false) => bail!("desktop banners and sound are both off"),
                };
                self.handle.edit(|s| {
                    s.desktop_notices.push(crate::desktop::Notice {
                        room: None,
                        body: "Test notification".into(),
                        sound,
                    })
                });
                return Ok(json!(format!("Requested {channels} on this device.")));
            }
            Command::PlayNotificationSound { device, room } => {
                if !self.matches(&device) {
                    return Ok(Value::Null);
                }
                let state = self.handle.state.clone();
                let room = room.map(RoomId::parse).transpose()?;
                let client = client.clone();
                tokio::spawn(async move {
                    let bytes = crate::desktop::sound_bytes(&client, room.as_deref())
                        .await
                        .unwrap_or_else(|e| {
                            eprintln!("Could not load room notification sound: {e}");
                            None
                        });
                    tokio::task::spawn_blocking(move || {
                        let enabled = {
                            let s = state.read().unwrap();
                            s.device == device
                                && s.desktop_settings.sound()
                                && s.device_notifications_enabled() == Some(true)
                        };
                        if enabled && let Err(e) = crate::desktop::play_sound(bytes) {
                            eprintln!("Could not play notification sound: {e}");
                        }
                    })
                    .await
                    .ok();
                });
            }
            Command::AccountNotifications(choice) => {
                return Ok(json!(
                    notifications::account_enabled(client, &choice).await?
                ));
            }
            Command::MessageNotificationMode(id, mode) => {
                notifications::set_message_mode(client, &id, &mode).await?
            }
            Command::NotificationKeyword(action, value) => {
                notifications::edit_keywords(client, &action, &value).await?
            }
            Command::GroupedNotification(key, value) => {
                ensure!(
                    self.handle.state.read().unwrap().grouped_notifications(),
                    "grouped notifications disabled"
                );
                notifications::edit_grouped(client, &key, &value).await?;
            }
            Command::NotificationTargets(change) => {
                return notifications::notification_targets(client, change).await;
            }
            Command::AccountIdentifiers(medium, edit) => {
                ensure!(!account.guest, "sign in to manage contact details");
                ensure!(
                    self.deployment.setting_defaults.third_party_id != Some(false),
                    "contact details disabled by deployment"
                );
                let editable = !matches!(edit, IdentifierEdit::Cancel)
                    && account.capabilities().await?.thirdparty_id_changes.enabled;
                ensure!(
                    editable || matches!(edit, IdentifierEdit::List | IdentifierEdit::Cancel),
                    "the homeserver does not allow contact detail changes"
                );
                let validation = if medium == matrix_sdk::ruma::thirdparty::Medium::Msisdn {
                    &mut self.pending_phone
                } else {
                    &mut self.pending_email
                };
                match edit {
                    IdentifierEdit::List => (),
                    IdentifierEdit::Cancel => {
                        *validation = None;
                        return Ok(Value::Null);
                    }
                    IdentifierEdit::Request { address, country } => {
                        *validation = Some(third_party_ids::PendingValidation::request(
                            client, &address, country.as_deref(),
                        ).await?);
                    }
                    IdentifierEdit::Confirm {
                        address,
                        password,
                        code,
                    } => {
                        let pending = validation
                            .as_mut()
                            .filter(|p| p.address == address)
                            .context("request verification again")?;
                        pending.confirm(client, &code, password).await?;
                        *validation = None;
                    }
                    IdentifierEdit::Remove(address) => {
                        client.account().delete_3pid(&address, medium.clone(), None).await?;
                    }
                }
                return Ok(
                    json!({"editable":editable, "addresses":account.identifiers(medium).await?, "pending":validation.as_ref().map(third_party_ids::PendingValidation::details)}),
                );
            }
            Command::RevealAccessToken => {
                return Ok(json!(client.access_token().context("signed out")?));
            }
            Command::ReviewIdentityServer(url) => {
                ensure!(self.deployment.setting_defaults.third_party_id != Some(false), "discovery disabled by deployment");
                return Ok(serde_json::to_value(identity_directory::review(&url).await?)?);
            }
            Command::ReviewEmailInvite { room, address } => {
                ensure!(!account.guest, "sign in to invite people");
                let context = client.get_room(&RoomId::parse(&room)?).context("room not found")?;
                return identity_directory::EmailInvitation::review(address, &context, &self.deployment).await;
            }
            Command::ConfirmEmailInvite { room, session, body, invitation } => {
                ensure!(!account.guest, "sign in to invite people");
                ensure!(self.handle.media.session_id().as_ref() == Some(&session), "session changed");
                let context = if body.is_some() {
                    self.timeline(&room)?.room().clone()
                } else {
                    client.get_room(&RoomId::parse(&room)?).context("room not found")?
                };
                invitation.send(&context, &self.deployment).await?;
                if let Some(body) = body {
                    if let Some(submission) = submission {
                        self.clear_sent_draft(submission).await;
                    }
                    self.record_sent_text(&room, body, None, vec![]);
                }
            }
            Command::AddressSharingStatus(review) => {
                return identity_directory::sharing_status(client, &self.current_directory(client).await?, &review).await;
            }
            Command::UnshareAddress { server, medium, address } => {
                identity_directory::unshare(client, &self.current_directory(client).await?, &server, medium, address).await?;
            }
            Command::RequestAddressSharing { review, medium, address, country } => {
                self.pending_sharing = Some(identity_directory::SharingRequest::start(
                    client, &self.current_directory(client).await?, review, medium, address, &country).await?);
            }
            Command::PublishAddress { medium, address, code } => {
                let current = self.current_directory(client).await?;
                self.pending_sharing.as_mut().context("request verification again")?
                    .publish(client, &current, &medium, &address, &code).await?;
                self.pending_sharing = None;
            }
            Command::CancelAddressSharing => self.pending_sharing = None,
            Command::SetIdentityServer { expected, review } => {
                ensure!(self.deployment.setting_defaults.third_party_id != Some(false), "discovery disabled by deployment");
                ensure!(self.handle.state.read().unwrap().identity_server == expected, "the current identity server changed");
                if let Some(review) = &review {
                    identity_directory::authorize(client, review).await?;
                }
                let next = review.map(|r| r.url);
                third_party_ids::save_identity_server(client, expected.as_deref(), next.as_deref(), self.deployment.default_server_config.as_ref()).await?;
                self.handle.edit(|s| s.identity_server = next);
            }
            Command::About => {
                let issue_link = |url: &Option<String>, fallback: &str| {
                    url.as_deref().and_then(|value| reqwest::Url::parse(value).ok())
                        .filter(|url| matches!(url.scheme(), "http" | "https") && url.has_host())
                        .map_or_else(|| fallback.to_owned(), |url| url.to_string())
                };
                return Ok(json!({
                    "version":env!("CARGO_PKG_VERSION"),
                    "canCheckUpdates":self.handle.update_feed.is_some(),
                    "crypto":matrix_sdk::encryption::VERSION,
                    "homeserver":client.homeserver().to_string(),
                    "help":self.handle.help_url.as_ref(),
                    "legal":self.deployment.terms_and_conditions_links,
                    "reporting":self.deployment.bug_report_endpoint_url.as_ref().is_some_and(|s| !s.is_empty()),
                    "reportEndpoint":self.deployment.bug_report_endpoint_url,
                    "existingIssues":issue_link(&self.deployment.feedback.existing_issues_url, "https://github.com/pbogut/chatrix/issues"),
                    "newIssue":issue_link(&self.deployment.feedback.new_issue_url, "https://github.com/pbogut/chatrix/issues/new"),
                }));
            }
            Command::ClearTimelineCache => {
                ensure!(!self.handle.media.has_staged_attachments(),
                    "Send or remove staged attachments before reloading");
                account.request_cache_reload()?;
                self.handle.edit(|s| s.restart_requested = true);
            }
            Command::SaveDiagnostics(session, path) => {
                ensure!(self.handle.media.session_id().as_deref() == Some(&session), "session changed");
                ensure!(self.deployment.bug_report_endpoint_url.as_deref().is_some_and(|url| !url.is_empty()),
                    "diagnostic reports are not configured");
                let data = crate::diagnostics::archive(&self.handle.state.read().unwrap())?;
                tokio::task::spawn_blocking(move || write_file(&path, &data)).await??;
                return Ok(json!("Diagnostic log saved"));
            }
            Command::RenameSession(id, name) => {
                ensure!(
                    name.encode_utf16().count() <= 100,
                    "session name exceeds 100 characters"
                );
                client
                    .rename_device(id.as_str().into(), &name)
                    .await?;
            }
            Command::EndSessions(ids, pass) => account.remove_devices(ids, pass).await?,
            Command::VerifyFingerprint { session, device, fingerprint } => {
                ensure!(self.handle.media.session_id().as_deref() == Some(&session), "account changed");
                let target = client.encryption()
                    .get_device(client.user_id().context("sign in first")?, device.as_str().into()).await?
                    .context("device not found on your account")?;
                let key = target.ed25519_key().context("device has no fingerprint")?;
                ensure!(key.to_base64() == fingerprint, "fingerprint does not match this device");
                ensure!(!target.is_verified(), "this session is already verified");
                target.verify().await?;
            }
            Command::Pair(_) | Command::PairQr(_) | Command::VerifySession { .. } | Command::VerifyContact(_) => {
                ensure!(
                    self.verification
                        .as_ref()
                        .is_none_or(|v| v.is_cancelled() || v.is_done()),
                    "finish the current verification first"
                );
                let verify_session = match &c {
                    Command::VerifySession { current, .. } => Some(*current),
                    _ => None,
                };
                let methods = if matches!(c, Command::PairQr(_) | Command::VerifySession { qr: true, .. }) {
                    ensure!(self.handle.state.read().unwrap().can_pair_qr, "set up a cryptographic identity before pairing by QR");
                    verification_qr::methods()
                } else {
                    vec![VerificationMethod::SasV1]
                };
                let encryption = client.encryption();
                let request = match c {
                    Command::Pair(id) | Command::PairQr(id) | Command::VerifySession { device: id, .. } => {
                        let device = encryption
                            .get_device(client.user_id().unwrap(), id.as_str().into())
                            .await?
                            .context("device not found")?;
                        if let Some(current) = verify_session {
                            let trusted = encryption.get_own_device().await?
                                .is_some_and(|own| own.is_verified_with_cross_signing());
                            if current {
                                ensure!(!trusted && account.can_verify_current(&device), "choose another signed session");
                            } else {
                                ensure!(trusted, "verify this session first");
                                ensure!(account.can_verify_session(&device), "this session cannot be verified");
                            }
                        }
                        device.request_verification_with_methods(methods).await?
                    }
                    Command::VerifyContact(id) => {
                        let user = matrix_sdk::ruma::UserId::parse(id)?;
                        ensure!(
                            client.user_id() != Some(&user),
                            "choose a contact to verify"
                        );
                        encryption
                            .request_user_identity(&user)
                            .await?
                            .context("this contact has not set up cross-signing")?
                            .request_verification_with_methods(methods)
                            .await?
                    }
                    _ => unreachable!(),
                };
                let session_flow = verify_session.map(|_| json!(request.flow_id()));
                self.verification = Some(request);
                self.update_verification().await?;
                if let Some(flow) = session_flow { return Ok(flow); }
            }
            Command::Accept(flow) => {
                let mut methods = vec![VerificationMethod::SasV1];
                if self.request_for(&flow)?.is_self_verification() && self.handle.state.read().unwrap().can_pair_qr {
                    methods.extend(verification_qr::methods());
                }
                self.request_for(&flow)?
                    .accept_with_methods(methods)
                    .await?;
                self.update_verification().await?;
            }
            Command::ShowVerificationQr(flow) => {
                let qr = self.request_for(&flow)?.generate_qr_code().await?
                    .context("cannot show a QR code for this session")?;
                let image = verification_qr::image(&qr)?;
                self.handle.edit(|s| s.verification_image = Some(image));
                self.update_verification().await?;
            }
            Command::ScanVerificationQr(flow, path) => {
                let request = self.request_for(&flow)?;
                ensure!(request.is_ready(), "verification is no longer ready to scan");
                let code = tokio::task::spawn_blocking(move || verification_qr::decode(&path)).await??;
                request.scan_qr_code(code).await?.context("cannot scan a code for this session")?;
                self.update_verification().await?;
            }
            Command::Confirm(flow) => {
                let request = self.request_for(&flow)?;
                let VerificationRequestState::Transitioned { verification } = request.state()
                else {
                    bail!("comparison is not ready")
                };
                if let Some(qr) = verification.clone().qr() {
                    ensure!(qr.has_been_scanned(), "the other device has not scanned this code");
                    qr.confirm().await?;
                } else {
                    let sas = verification.sas().context("unsupported verification method")?;
                    ensure!(sas.can_be_presented(), "comparison is not ready");
                    sas.confirm().await?;
                }
                self.update_verification().await?;
            }
            Command::Cancel(flow) => {
                self.request_for(&flow)?.cancel().await?;
                self.update_verification().await?;
            }
            Command::EnableRecovery(password, key) => {
                let offline = dehydration::OfflineDevice::fetch(client).await?;
                ensure!(
                    offline.id().is_none(),
                    "recover the existing offline device before setting up a new key"
                );
                let saved = account.enable_recovery(password, &key).await?;
                if !matches!(offline, dehydration::OfflineDevice::Unsupported) {
                    self.start_offline_device(client, &saved).await;
                }
                return Ok(json!(saved));
            }
            Command::SetKeyStorage(enable) => {
                let recovery = client.encryption().recovery();
                if enable {
                    use matrix_sdk::encryption::backups::futures::SteadyStateError;
                    let encryption = client.encryption();
                    encryption.wait_for_e2ee_initialization_tasks().await;
                    let backups = encryption.backups();
                    if backups.are_enabled().await && !backups.fetch_exists_on_server().await? {
                        // A restored client can still have an upload for the deleted version.
                        // Let its response disable the old backup before we create a new one.
                        match backups.wait_for_steady_state().await {
                            Ok(()) | Err(SteadyStateError::BackupDisabled) => {}
                            Err(error) => return Err(error.into()),
                        }
                    }
                    recovery.enable_backup().await?;
                } else {
                    dehydration::remove(client).await?;
                    recovery.disable().await?;
                    self.handle.edit(|s| {
                        s.dehydration_envelope = None;
                        s.dehydration_error.clear();
                    });
                }
            }
            Command::OfflineDevice => {
                return Ok(json!(dehydration::OfflineDevice::fetch(client).await?.id()));
            }
            Command::ResetIdentity(response) => return self.reset_identity(client, response).await,
            Command::RecipientSettings(id) => {
                let room = RoomId::parse(&id).ok().and_then(|id| client.get_room(&id))
                    .filter(|r| r.state() == matrix_sdk::RoomState::Joined && !r.is_space()
                        && room_access::RoomAccess::encryption(r) == Some(true));
                let local = match &room {
                    Some(room) => room.trusted_recipient_override().await?,
                    None => None,
                };
                let available = self.deployment.setting_defaults.advanced_encryption != Some(false);
                let device = account.trusted_recipients_only;
                let mut scopes = vec!["device"];
                if room.is_some() { scopes.push("roomDevice"); }
                return Ok(json!({
                    "type":"boolean", "default":false, "scopes":scopes,
                    "device":device, "roomDevice":local, "global":available && device.unwrap_or(false),
                    "effective":available && local.or(device).unwrap_or(false),
                    "locked":!available || account.guest,
                    "lockReason":"Recipient choices require a signed-in account and advanced encryption enabled by the deployment.",
                }));
            }
            Command::TrustedRecipientsOnly(enabled) => {
                ensure!(!account.guest && self.deployment.setting_defaults.advanced_encryption != Some(false),
                    "recipient settings are unavailable");
                if enabled != account.trusted_recipients_only {
                    account.change_trusted_recipients(enabled).await?;
                    self.handle.edit(|s| s.restart_requested = true);
                }
            }
            Command::EventIndexing(choice) => {
                ensure!(!account.guest, "sign in to change local message search");
                if choice != account.event_indexing {
                    account.change_event_indexing(choice)?;
                    self.handle.edit(|s| s.restart_requested = true);
                }
            }
            Command::SearchStorage(enabled, failure) => {
                ensure!(self.handle.state.read().unwrap().search_reset_id == failure,
                    "The search index changed. Reopen Security & Privacy.");
                if enabled != account.persistent_search || account.search_error.is_some() {
                    account.change_search_storage(enabled)?;
                    self.handle.edit(|s| s.restart_requested = true);
                }
            }
            Command::ResetSearchIndex(id) => {
                ensure!(self.handle.state.read().unwrap().search_reset_id.as_ref() == Some(&id),
                    "The search index changed. Reopen Security & Privacy.");
                account.reset_search_index().await?;
                self.handle.edit(|s| {
                    s.search_reset_id = None;
                    s.restart_requested = true;
                });
            }
            Command::SearchIndexStats => {
                ensure!(account.persistent_search, "enable the encrypted search index first");
                let rooms = client.joined_rooms().into_iter()
                    .map(|r| r.room_id().to_owned()).collect::<Vec<_>>();
                let index = client.search_index();
                return Ok(json!({
                    "messages":index.indexed_messages(&rooms).await.map_err(|_|
                        anyhow::anyhow!("Could not read the search index. Restart Chatrix to check it."))?,
                    "bytes":index.size(),
                }));
            }
            Command::CrawlerDelay(delay) => {
                ensure!(account.persistent_search, "enable the encrypted search index first");
                let store = client.state_store();
                if let Some(value) = delay {
                    store.set_custom_value_no_read(search::CRAWLER_DELAY_KEY, serde_json::to_vec(&value)?).await?;
                } else {
                    store.remove_custom_value(search::CRAWLER_DELAY_KEY).await?;
                }
                self.crawler_delay.send_replace(delay.unwrap_or(search::DEFAULT_DELAY_MS));
                self.handle.edit(|s| s.crawler_delay_ms = delay);
            }
            Command::EncryptionStatus => {
                let encryption = client.encryption();
                let backups = encryption.backups();
                let offline = dehydration::OfflineDevice::fetch(client).await;
                return Ok(json!({
                    "resetChallenge":self.identity_reset.as_ref().map(|h| identity::challenge(client, h)).transpose()?,
                    "offlineDevice":offline.as_ref().ok().and_then(|d| d.id()),
                    "keyStorageHelp":self.deployment.help_key_storage_url.as_deref().unwrap_or("https://element.io/help#encryption5"),
                    "offlineError":offline.err().map(|e| e.to_string()).unwrap_or_else(|| self.handle.state.read().unwrap().dehydration_error.clone()),
                    "fingerprint": encryption.ed25519_key().await,
                    "backedUp": backups.fetch_exists_on_server().await?,
                    "uploading": backups.are_enabled().await,
                    "recovery": format!("{:?}", encryption.recovery().state()),
                }));
            }
            Command::InviteAvatars(value) => {
                ensure!(!account.guest, "sign in to change invitation avatars");
                media_policy::set_invite_avatars(&self.handle, client, &value).await?
            }
            Command::MediaPreviews(room, value) => {
                ensure!(!account.guest, "sign in to change media previews");
                media_policy::set_previews(&self.handle, client, &room, &value).await?
            }
            Command::MediaPreviewConfig(room, value) => {
                ensure!(!account.guest, "sign in to change media previews");
                media_policy::replace_policy(&self.handle, client, &room, &value).await?;
            }
            Command::MediaEventOverrides(value) => {
                let choices: Option<crate::preferences::SettingFlags> = serde_json::from_str(&value)?;
                if let Some(choices) = &choices {
                    ensure!(choices.keys().all(|id| matrix_sdk::ruma::EventId::parse(id).is_ok()),
                        "use Matrix event IDs as keys");
                }
                media_policy::save_event_overrides(client, choices.as_ref()).await?;
                self.handle.edit(|s| s.media_event_overrides = choices);
            }
            Command::RoomUrlPreviews(id, enabled) => {
                ensure!(self.deployment.setting_defaults.url_previews_feature != Some(false), "link previews disabled by deployment");
                ensure!(client.get_room(&RoomId::parse(&id)?).is_some_and(|r| r.state() == matrix_sdk::RoomState::Joined && !r.is_space()), "join the room first");
                let settings = crate::appearance::Appearance::change_room_url_previews(&account.directory, id, enabled)?;
                self.handle.edit(|s| s.appearance = settings);
            }
            Command::DeveloperTool(id, tool) => return developer_tools::run(client, &id, tool, account.guest, &self.handle).await,
            Command::RoomTimelineSettings { room, scope, key, value } => {
                return self.room_timeline_settings(&room, &scope, &key, &value).await;
            }
            Command::BlockInvites(block, rule) => {
                ensure!(!account.guest, "sign in to change invitation settings");
                invite_policy::change(client, block, rule).await?;
            }
            Command::RevealPolicyMessage(room, event) => self.reveal_message(room, event).await?,
            Command::SubscribePolicy(address, subscribe) => {
                self.subscribe_policy(address, subscribe).await?
            }
            Command::EditPersonalRule(value, add) => self.edit_personal_rule(value, add).await?,
            Command::ChangeRecoveryKey(key, current) => {
                use matrix_sdk::encryption::recovery::RecoveryState;
                let recovery = client.encryption().recovery();
                ensure!(
                    recovery.state() == RecoveryState::Enabled,
                    "recover this device before changing the recovery key"
                );
                let offline = dehydration::OfflineDevice::fetch(client).await?;
                offline.drain(client, current.trim()).await?;
                let saved = recovery.reset_key().with_key(&key).await?;
                if !matches!(offline, dehydration::OfflineDevice::Unsupported) {
                    self.start_offline_device(client, &saved).await;
                }
                return Ok(json!(saved));
            }
            Command::Recover(key) => {
                use matrix_sdk::encryption::{recovery::RecoveryError::SecretStorage, secret_storage::SecretStorageError};
                // Only a missing or rejected key warrants offering an identity reset.
                // Other SDK failures can happen after it has already imported secrets.
                if let Err(error) = client.encryption().recovery().recover(key.trim()).await {
                    let unavailable = match error {
                        SecretStorage(SecretStorageError::SecretStorageKey(_) | SecretStorageError::MissingKeyInfo { .. }) => true,
                        // Reset leaves an empty default-key event on the homeserver.
                        SecretStorage(SecretStorageError::Json(_)) => self.handle.state.read().unwrap().missing_recovery_key(),
                        _ => false,
                    };
                    if unavailable {
                        bail!("RECOVERY_KEY_UNAVAILABLE");
                    }
                    bail!("RECOVERY_INCOMPLETE");
                }
                let offline = dehydration::OfflineDevice::fetch(client).await
                    .map_err(|_| anyhow::anyhow!("RECOVERY_OFFLINE_DEVICE"))?;
                offline.drain(client, key.trim()).await
                    .map_err(|_| anyhow::anyhow!("RECOVERY_OFFLINE_DEVICE"))?;
                if !matches!(offline, dehydration::OfflineDevice::Unsupported) {
                    self.start_offline_device(client, key.trim()).await;
                }
            }
            Command::GuestLogin(..) | Command::Login(..) | Command::Language(_)
            | Command::BrowserLogin { .. }
            | Command::CancelBrowserLogin
            | Command::ReviewLoginQr(_) | Command::StartLoginQr | Command::CancelLoginQr
            | Command::PasswordReset(_)
            | Command::Register(_) => unreachable!(),
        }
        Ok(Value::Null)
    }
    fn request_for(&self, id: &str) -> Result<&VerificationRequest> {
        self.verification
            .as_ref()
            .filter(|r| r.flow_id() == id)
            .context("verification changed")
    }
    async fn update_verification(&self) -> Result<()> {
        let Some(v) = &self.verification else {
            return Ok(());
        };
        let mut data = json!({"id":v.flow_id(), "peer":v.other_user_id()});
        let phase = match v.state() {
            VerificationRequestState::Created { .. } => "waiting",
            VerificationRequestState::Requested {
                other_device_data, ..
            } => {
                data["device"] = json!(other_device_data.device_id());
                "requested"
            }
            VerificationRequestState::Ready { our_methods, their_methods, other_device_data } => {
                data["device"] = json!(other_device_data.device_id());
                let show = our_methods.contains(&VerificationMethod::QrCodeShowV1)
                    && their_methods.contains(&VerificationMethod::QrCodeScanV1);
                let scan = our_methods.contains(&VerificationMethod::QrCodeScanV1)
                    && their_methods.contains(&VerificationMethod::QrCodeShowV1);
                if show || scan {
                    data["showQr"] = json!(show);
                    data["scanQr"] = json!(scan);
                    "chooseQr"
                } else if our_methods.contains(&VerificationMethod::SasV1) && their_methods.contains(&VerificationMethod::SasV1) {
                    if v.we_started() { v.start_sas().await?; }
                    "waiting"
                } else {
                    v.cancel().await?;
                    "unsupported"
                }
            }
            VerificationRequestState::Transitioned { verification: matrix_sdk::encryption::verification::Verification::QrV1(qr) } => {
                use matrix_sdk::encryption::verification::QrVerificationState;
                data["device"] = json!(qr.other_device().device_id());
                match qr.state() {
                    QrVerificationState::Started => "showQr",
                    QrVerificationState::Scanned => "confirmScan",
                    QrVerificationState::Done { .. } => "done",
                    QrVerificationState::Cancelled(_) => "cancelled",
                    _ => "waiting",
                }
            }
            VerificationRequestState::Transitioned { verification } => {
                let sas = verification
                    .sas()
                    .context("unsupported verification method")?;
                if !sas.we_started() {
                    sas.accept().await?;
                }
                data["device"] = json!(sas.other_device().device_id());
                if sas.is_done() {
                    "done"
                } else if let Some((a, b, c)) = sas.decimals() {
                    data["numbers"] = json!([a, b, c]);
                    if let Some(emojis) = sas.emoji() {
                        data["emoji"] = json!(emojis.map(|e| e.symbol));
                    }
                    "compare"
                } else {
                    "waiting"
                }
            }
            VerificationRequestState::Done => "done",
            VerificationRequestState::Cancelled(_) => "cancelled",
        };
        data["phase"] = json!(phase);
        self.handle.edit(|s| {
            if phase != "showQr" { s.verification_image = None; }
            s.verification = data;
        });
        Ok(())
    }
    fn timeline(&self, room: &str) -> Result<&Arc<Timeline>> {
        self.active
            .as_ref()
            .map(|a| &a.timeline)
            .filter(|t| t.room().room_id().as_str() == room)
            .context("room is no longer open")
    }
    async fn composer_timeline(&mut self, room: &str, thread: Option<&str>, sending: bool) -> Result<Arc<Timeline>> {
        if sending {
            let account = self.account.as_ref().context("sign in first")?;
            ensure!(!account.guest, "sign in to send messages");
            let target = account.client.get_room(&RoomId::parse(room)?).context("room not found")?;
            ensure!(
                room_access::can_send_messages(&target, &target.power_levels().await?),
                "your role cannot send messages in this room"
            );
        }
        if let Some(root) = thread {
            return self.open_thread_timeline(room, root).cloned();
        }
        let (historical, jump) = {
            let state = self.handle.state.read().unwrap();
            ensure!(state.selection.room == room, "room is no longer open");
            (state.navigation.historical, state.appearance.scroll_to_bottom_on_send(&state.preferences, &state.setting_defaults))
        };
        // The SDK can infer a thread relation from an event-focused timeline.
        // Send from a live timeline without replacing the reader's history.
        if historical && sending && !jump {
            let builder = self.timeline(room)?.room().timeline_builder();
            return Ok(Arc::new(tokio::spawn(builder.build()).await??));
        }
        if (historical && sending) || self.active.is_none() {
            self.open_timeline(room, None).await?;
        }
        self.timeline(room).cloned()
    }

    fn reveal_after_send(&self, room: &str, thread: Option<&str>) {
        self.handle.edit(|s| {
            if s.rooms.iter().any(|r| r.id == room && r.active_member_count > 1) {
                s.notification_prompt_title = Some("Don't miss a reply");
            }
            if s.selection.room != room || !s.appearance.scroll_to_bottom_on_send(&s.preferences, &s.setting_defaults) {
                return;
            }
            if let Some(root) = thread {
                if let Some(conversation) = s.conversation.as_mut().filter(|c| c.root == root) {
                    conversation.send_revision += 1;
                }
            } else {
                s.navigation.reveal_end();
            }
        });
    }
    fn save_panel_width(&self, id: &str, change: impl FnOnce(&mut crate::config::SavedPanelWidth, &State) -> Result<()>) -> Result<()> {
        let state = self.handle.state.read().unwrap();
        let mut next = state.saved_selection();
        let size = next.selection.widths.entry(id.into()).or_default();
        change(size, &state)?;
        if size.width.is_none() && size.collapsed.is_none() {
            next.selection.widths.remove(id);
        }
        self.write_selection(&next).context("Could not save the panel size")?;
        drop(state);
        self.handle.edit(|s| s.selection.widths = next.selection.widths);
        Ok(())
    }
    fn save_selection(&self) -> Result<()> {
        self.write_selection(&self.handle.state.read().unwrap().saved_selection())
    }
    fn write_selection(&self, saved: &SavedSelection) -> Result<()> {
        let path = self
            .account
            .as_ref()
            .unwrap()
            .directory
            .join("selection.json");
        write_file(&path, &serde_json::to_vec(saved)?)
    }
    fn select_space(&mut self, id: String, client: &matrix_sdk::Client) -> Result<()> {
        self.handle.edit(|s| {
            s.selection.space = id;
            s.space_selection_revision += 1;
            s.room_list_page = RoomListPage::Rooms;
            s.narrow_navigation = true;
            s.room_switcher_open = false;
        });
        self.save_selection()?;
        self.load_space_members(client);
        Ok(())
    }

    async fn select(&mut self, id: &str) -> Result<()> {
        if self.timeline(id).is_err() {
            self.open_timeline(id, None).await?;
        }
        // Starting a DM can select the already-open room. In a narrow window
        // that still needs to return from the form to the conversation.
        self.handle.edit(|s| {
            if matches!(s.room_list_page, RoomListPage::StartChat | RoomListPage::CreateRoom | RoomListPage::CreatePublicRoom { .. }) {
                s.room_list_page = RoomListPage::Rooms;
                s.narrow_navigation = false;
            }
        });
        self.record_visit(id)
    }
    async fn open_timeline(
        &mut self,
        id: &str,
        target: Option<navigation::Target<'_>>,
    ) -> Result<()> {
        let account = self.account.as_ref().unwrap();
        let room = account
            .client
            .get_room(&RoomId::parse(id)?)
            .context("room not found")?;
        ensure!(
            room.state() == matrix_sdk::RoomState::Joined,
            "not a joined room"
        );
        use matrix_sdk_ui::timeline::{TimelineEventFocusThreadMode, TimelineFocus};
        let context = match target {
            Some(navigation::Target::Context(event, limit)) => Some((event, limit)),
            _ => None,
        };
        let include_threads = matches!(target, Some(navigation::Target::Poll(..)));
        let focus = match context {
            Some((target, num_context_events)) => TimelineFocus::Event {
                target: target.to_owned(),
                num_context_events,
                thread_mode: TimelineEventFocusThreadMode::Automatic {
                    hide_threaded_events: true,
                },
            },
            None => TimelineFocus::Live {
                // Poll history can include a question from a thread. Keep it
                // available for aggregation without opening a different panel.
                hide_threaded_events: !include_threads,
            },
        };
        let builder = room.timeline_builder().with_focus(focus).event_filter(effects::timeline_event)
            .track_read_marker_and_receipts(matrix_sdk_ui::timeline::TimelineReadReceiptTracking::AllEvents);
        // Building a cached timeline loads thread replies. Poll it outside the
        // room-management call stack, which may already be several SDK calls deep.
        let (timeline, poll_focus, poll_watch) = match target {
            Some(navigation::Target::Poll(start, event)) => {
                let (timeline, poll, watch) = Box::pin(polls::Focus::load(&room, builder, start, event)).await?;
                (timeline, Some(poll), Some(watch))
            }
            _ => (tokio::spawn(builder.build()).await??, None, None),
        };
        let timeline = Arc::new(timeline);
        if let Some((target, _)) = context {
            ensure!(
                timeline.item_by_event_id(target).await.is_some(),
                "event is not visible in this room"
            );
        }
        let same_room = self.timeline(id).is_ok();
        let profiles = sender_profiles::context_profiles(&room, context, &self.handle.media).await;
        let new_room = if same_room {
            None
        } else {
            let show_presence = presence::enabled(&room.client(), &self.deployment);
            let people = members(&room, &self.handle.media, show_presence).await?;
            let draft = drafts::TextDraft::load(&room, None).await?;
            self.pins = None;
            self.pin_load = Default::default();
            self.thread_list = None;
            self.thread_timeline = None;
            let widgets = widgets::list(&room, &self.deployment, &self.handle).await?;
            Some((people, draft, self.handle.read_visibility(&room).await?, widgets))
        };
        let read_marker = if same_room {
            navigation::ReadMarker::load(&room).await
        } else {
            navigation::ReadMarker::initial(&timeline).await
        };
        let trust = dm_trust::read(&room).await.unwrap_or_default();
        let power = room.power_levels_or_default().await;
        let can_send_messages = room_access::can_send_messages(&room, &power);
        let can_vote = room_access::can_vote(&room, &power);
        self.active = None;
        if !same_room {
            self.gallery = None;
        }
        self.handle.edit(|s| {
            s.dm_trust = trust;
            if !same_room || read_marker.is_some() {
                s.read_marker = read_marker;
            }
            s.context_profiles = profiles;
            // Building the timeline resolves missing encryption state. A quiet
            // private room may not get another sync update after we open it.
            if let Some(summary) = s.rooms.iter_mut().find(|r| r.id == id) {
                summary.access.encrypted = room_access::RoomAccess::encryption(&room);
                summary.can_send_messages = can_send_messages;
                summary.can_notify_room = power.user_can_trigger_room_notification(room.own_user_id());
                summary.can_vote = can_vote;
            }
            if let Some((people, mut draft, visibility, widgets)) = new_room {
                s.room_widgets = widgets;
                s.update_managed_widgets(&self.deployment.integration_manager);
                self.handle.media.stop_playback();
                s.conversation = None;
                s.room_panel = None;
                s.threads = Default::default();
                s.selection.room = id.to_owned();
                // The widget may have been removed while this room was closed.
                if !s.has_maximised_widget() { s.sync_widget_chat(); }
                s.navigation.received = 0;
                s.room_effect = None;
                s.selection.home = false;
                if let Some(sender) = &s.typing_sender {
                    sender.send_replace(None);
                }
                s.pending_drafts.apply(&crate::media::AttachmentTarget::room(id.to_owned()), &mut draft);
                s.draft = Some(draft);
                s.room_visibility = visibility;
                s.pinned_rows.clear();
                s.gallery = None;
                s.set_room_people(people);
            }
            s.navigation.replace(context.is_some());
            s.timeline_includes_threads = include_threads;
            s.navigation.poll = poll_focus;
            if !same_room || context.is_some() || poll_watch.is_some() {
                s.poll_watch = poll_watch;
            }
            s.timeline_rows_mut().clear();
            s.room_search_request = None;
        });
        let generation = self.handle.state.read().unwrap().navigation.generation;
        self.active = Some(
            self.subscribe_rows(timeline, RowSource::Main(generation))
                .await,
        );
        if !same_room {
            self.refresh_profile_room().await;
            self.load_pins();
            self.save_selection()?;
            Box::pin(self.restore_room_panel()).await?;
        }
        Ok(())
    }
    async fn restore_room_panel(&mut self) -> Result<()> {
        let Some(active) = &self.active else { return Ok(()) };
        let room = active.timeline.room().room_id().to_owned();
        let saved = {
            let s = self.handle.state.read().unwrap();
            s.selection.room_panels.get(room.as_str())
                .filter(|card| s.has_room_panel && card.open && !matches!(card.page, RoomPanel::Timeline)).cloned()
        };
        self.handle.edit(|s| s.room_panel = saved.as_ref().map(|card| match card.page {
            RoomPanel::Extensions if s.room_widgets.is_none() => RoomPanel::Info,
            page => page,
        }));
        if let Some(SavedRoomPanel { page: RoomPanel::Threads, thread: Some(root), .. }) = saved {
            if self.open_thread_timeline(room.as_str(), root.as_str()).is_ok() {
                return Ok(());
            }
            match self.open_thread(room.as_str(), &root, None).await {
                Ok(()) => return Ok(()),
                Err(e) => self.handle.edit(|s| s.notice = format!("Could not restore the open thread: {e}")),
            }
        }
        self.refresh_room_panel().await
    }
    async fn refresh_room_panel(&mut self) -> Result<()> {
        self.thread_timeline = None;
        self.handle.edit(|s| s.conversation = None);
        if !self.account.as_ref().is_some_and(|account| account.guest) && matches!(
            self.handle.state.read().unwrap().room_panel,
            Some(RoomPanel::Threads)
        ) {
            if let Some(active) = &self.active
                && self.thread_list.is_none()
            {
                self.thread_list = Some(threads::ThreadList::open(
                    active.timeline.room().clone(),
                    self.handle.clone(),
                    false,
                ));
            }
        } else {
            self.thread_list = None;
            self.handle.edit(|s| s.threads = Default::default());
        }
        self.load_pins();
        self.read_open_pins();
        let files = {
            let s = self.handle.state.read().unwrap();
            (!s.guest && matches!(s.room_panel, Some(RoomPanel::Files))).then(|| s.selection.room.clone())
        };
        if let Some(id) = files {
            self.open_files(&id).await?;
        }
        Ok(())
    }
    fn read_open_pins(&self) {
        let Some(reads) = &self.pin_reads else { return };
        let state = self.handle.state.read().unwrap();
        if state.connection == "online" && matches!(state.room_panel, Some(RoomPanel::Pins))
            && !matches!(state.room_list_page, RoomListPage::LinkedRoom(_))
            && let Some(active) = &self.active
        {
            reads.opened(active.timeline.room());
        }
    }
    fn load_pins(&mut self) {
        let Some(active) = &self.active else { return };
        if self.pins.is_some() || !self.pin_load.is_empty() { return; }
        let room = active.timeline.room().clone();
        if room.pinned_event_ids().is_none_or(|ids| ids.is_empty()) { return; }
        // The banner and the panel share one subscription. Uncached pins can
        // take a network round trip, so keep accepting commands while loading.
        // Dropping the task set on a room switch also discards completed loads.
        self.pin_load.spawn(async move {
            Ok(room.timeline_builder()
                .event_filter(effects::timeline_event)
                // A pinned row can refer to an event outside the room timeline.
                // Its SDK item ID must never resolve to a different room row.
                .with_internal_id_prefix(format!("pin-{}-", matrix_sdk::ruma::TransactionId::new()))
                .with_focus(matrix_sdk_ui::timeline::TimelineFocus::PinnedEvents)
                .build().await?)
        });
    }
    async fn subscribe_rows(&self, timeline: Arc<Timeline>, source: RowSource) -> ActiveRoom {
        let id = timeline.room().room_id().to_string();
        let user = timeline.room().own_user_id().to_owned();
        let handle = self.handle.clone();
        let pins = matches!(source, RowSource::Pins);
        let make_row = move |item: &TimelineItem, media: &crate::media::Media| {
            let mut r = row(item, media, &user);
            if pins && let Some(event) = item.as_event() {
                Arc::make_mut(&mut r).pin_preview = Some(threads::body(Some(event.content())).chars().take(160).collect());
            }
            r
        };
        let (items, updates) = timeline.subscribe().await;
        handle.edit(|s| {
            if s.window_settings.debug_timeline_panel == Some(true) {
                tracing::debug!(target:"chatrix::debug", "timeline: subscribed with {} rows", items.len());
            }
            let Some(rows) = source.rows(s) else {
                return;
            };
            *rows = items
                .into_iter()
                .map(|item| make_row(&item, &handle.media))
                .collect();
            handle.media.stop_replaced_audio(s);
        });
        let listener = tokio::spawn(async move {
            let mut updates = Box::pin(updates);
            while let Some(batch) = updates.next().await {
                handle.edit(|s| {
                    let debug = s.window_settings.debug_timeline_panel == Some(true);
                    if s.selection.room == id
                        && let Some(rows) = source.rows(s)
                    {
                        let changes = batch.len();
                        let mut replaced = false;
                        for diff in batch {
                            use matrix_sdk_ui::eyeball_im::VectorDiff;
                            replaced |= matches!(diff, VectorDiff::Clear | VectorDiff::Reset { .. });
                            diff.map(|item| make_row(&item, &handle.media))
                                .apply(rows);
                        }
                        if debug {
                            tracing::debug!(target:"chatrix::debug", "timeline: {changes} changes, {} rows", rows.len());
                        }
                        // A sync gap can replace paged history with a partial
                        // window. Its first day may still have older messages.
                        if replaced && matches!(source, RowSource::Main(_)) {
                            if s.navigation.historical {
                                s.rebind_context();
                            } else {
                                s.navigation.at_start = false;
                            }
                        }
                        handle.media.stop_replaced_audio(s);
                    }
                });
            }
        });
        ActiveRoom { timeline, listener, seek: Default::default() }
    }
    async fn synced(&mut self, changed: bool) -> Result<()> {
        let account = self.account.clone().unwrap();
        let client = &account.client;
        if changed {
            self.handle.refresh_search_context(client, None).await;
            let mut rooms = Vec::new();
            let latest = client.latest_events().await;
            if let Some(latest) = latest {
                let removed = self
                    .handle
                    .state
                    .read()
                    .unwrap()
                    .rooms
                    .iter()
                    .filter_map(|r| RoomId::parse(&r.id).ok())
                    .filter(|id| {
                        client
                            .get_room(id)
                            .is_none_or(|r| r.state() != matrix_sdk::RoomState::Joined)
                    })
                    .collect::<Vec<_>>();
                for id in removed {
                    latest.forget_room(&id).await;
                }
            }
            let account_media_previews = media_policy::account_policy(client).await?;
            let mut pending_room_media = self.handle.state.read().unwrap().pending_room_media.clone();
            let room_creation = room_creation::RoomCreationPolicy::read(client).await?;
            let joined = client.joined_rooms();
            let session = self.handle.media.session_id().context("session changed")?;
            let show_presence = presence::enabled(client, &self.deployment);
            let mut presence_users = Vec::new();
            let partners = joined.iter().flat_map(|room| room.direct_targets())
                .filter_map(|id| id.as_user_id().map(ToString::to_string)).collect();
            for room in joined {
                if !room.is_space()
                    && let Some(latest) = latest
                {
                    latest.listen_to_room(room.room_id()).await?;
                }
                let mut children = vec![];
                let mut child_links = std::collections::BTreeMap::new();
                if room.is_space() {
                    for raw in room
                        .get_state_events_static::<SpaceChildEventContent>()
                        .await?
                    {
                        if let Ok(matrix_sdk::deserialized_responses::SyncOrStrippedState::Sync(
                            matrix_sdk::ruma::events::SyncStateEvent::Original(e),
                        )) = raw.deserialize()
                            && !e.content.via.is_empty()
                        {
                            let id = e.state_key.to_string();
                            let order = e.content.order.as_ref().map(ToString::to_string);
                            children.push((
                                order.is_none(),
                                order.clone(),
                                e.origin_server_ts,
                                id.clone(),
                            ));
                            child_links.insert(
                                id,
                                rooms::ChildLink {
                                    event_id: e.event_id.to_string(),
                                    order,
                                    suggested: e.content.suggested,
                                },
                            );
                        }
                    }
                }
                let direct = room.is_direct().await?;
                let mut avatar = room.avatar_url();
                let mut dm_partner = None;
                let mut dm_partner_name = None;
                let mut dm_presence = None;
                if direct {
                    let targets = room.direct_targets();
                    if targets.len() == 1
                        && let Some(peer) = targets.iter().next().and_then(|id| id.as_user_id())
                    {
                        dm_partner = Some(peer.to_string());
                        if show_presence && presence::is_pair(&room, peer).await {
                            presence_users.push(peer.to_owned());
                            dm_presence = Some(presence::Presence::Offline);
                        }
                        if room.active_members_count() <= 2
                            && let Some(member) = room.get_member_no_sync(peer).await?
                        {
                            dm_partner_name = member.display_name().map(str::to_owned);
                            if avatar.is_none() {
                                avatar = member.avatar_url().map(ToOwned::to_owned);
                            }
                        }
                    }
                    if avatar.is_none()
                        && room.active_members_count() <= 2
                        && let [peer] = room.heroes().await.as_slice()
                    {
                        avatar = peer.avatar_url.clone();
                    }
                }
                let power = room.power_levels_or_default().await;
                let (show_media_previews, media_preview_override) =
                    media_policy::room_policy(&room, &account_media_previews, &mut pending_room_media).await?;
                let topic = room.topic().unwrap_or_default();
                let formatted_topic = if topic.is_empty() { None } else {
                    profile_editor::formatted_topic(&room).await?
                };
                rooms.push(Room {
                    leave: direct_leave::LeaveIntent::summary(
                        &room, matrix_sdk::RoomState::Joined, &session,
                    ).await?.0,
                    show_media_previews,
                    media_preview_override,
                    access: room_access::RoomAccess::read(
                        &room, &power, &self.deployment, room_creation.force_disabled,
                    ),
                    pinned_events: room
                        .pinned_event_ids()
                        .unwrap_or_default()
                        .into_iter()
                        .map(|id| id.to_string())
                        .collect(),
                    can_pin: power.user_can_send_state(
                        room.own_user_id(),
                        matrix_sdk::ruma::events::StateEventType::RoomPinnedEvents,
                    ),
                    activity: rooms::Activity::read(&room).await,
                    section_tags: crate::sections::room_tags(&room).await?,
                    muted: false,
                    can_send_messages: room_access::can_send_messages(&room, &power),
                    can_notify_room: power.user_can_trigger_room_notification(room.own_user_id()),
                    can_vote: room_access::can_vote(&room, &power),
                    can_react: power.user_can_send_message(
                        room.own_user_id(),
                        matrix_sdk::ruma::events::MessageLikeEventType::Reaction,
                    ),
                    can_redact_own: power.user_can_redact_own_event(room.own_user_id()),
                    can_redact_others: power.user_can_redact_event_of_other(room.own_user_id()),
                    direct,
                    dm_partner,
                    dm_partner_name,
                    dm_presence,
                    call_room: room
                        .room_type()
                        .is_some_and(|t| matches!(t.as_str(), "org.matrix.msc3417.call" | "io.element.video")),
                    avatar: self.handle.media.avatar(avatar),
                    topic,
                    formatted_topic,
                    canonical_alias: room.canonical_alias().map(|alias| alias.to_string()),
                    alt_aliases: room.alt_aliases(),
                    active_member_count: room.active_members_count(),
                    joined_member_count: room.joined_members_count(),
                    id: room.room_id().to_string(),
                    name: room.display_name().await?.to_string(),
                    space: room.is_space(),
                    space_people: if room.is_space() {
                        Some(space_people::SpacePeople::read(&room,
                            self.deployment.setting_defaults.show_people_in_space.unwrap_or(true), &partners).await?)
                    } else { None },
                    children: {
                        children.sort();
                        children.into_iter().map(|(_, _, _, id)| id).collect()
                    },
                    child_links,
                    can_invite: power.user_can_invite(room.own_user_id()),
                    can_invite_by_email: !account.guest && self.deployment.setting_defaults.email_invites()
                        && power.user_can_invite(room.own_user_id()),
                    can_open_space_settings: room.is_space()
                        && [
                            matrix_sdk::ruma::events::StateEventType::RoomAvatar,
                            matrix_sdk::ruma::events::StateEventType::RoomName,
                            matrix_sdk::ruma::events::StateEventType::RoomTopic,
                            matrix_sdk::ruma::events::StateEventType::RoomJoinRules,
                        ].into_iter().any(|kind| power.user_can_send_state(room.own_user_id(), kind)),
                    can_manage_children: !account.guest && room.is_space()
                        && power.user_can_send_state(
                            room.own_user_id(),
                            matrix_sdk::ruma::events::StateEventType::SpaceChild,
                        ),
                });
            }
            rooms.sort_by(|a, b| a.name.cmp(&b.name).then(a.id.cmp(&b.id)));
            if !presence_users.is_empty()
                && let Ok(events) = client.state_store().get_presence_events(&presence_users).await
            {
                presence::apply(&mut rooms, &mut [], presence::parse(events));
            }
            let mut other_rooms = self.other_rooms(account_media_previews.hide_invite_avatars(), &session).await?;
            let subscriptions = {
                let state = self.handle.state.read().unwrap();
                state.mjolnir_enabled().then(|| (
                    state.preferences.policy_rooms.clone().unwrap_or_default(),
                    state.preferences.personal_policy_room.clone(),
                ))
            };
            let policies = if let Some((ids, personal)) = subscriptions {
                mjolnir::Lists::read(client, &ids, personal.as_deref()).await?
            } else {
                Default::default()
            };
            let (had_room, target) = {
                let state = self.handle.state.read().unwrap();
                let selection = &state.selection;
                let target = rooms.iter().filter(|r| !selection.home && (!r.space || r.id == selection.room))
                    .min_by_key(|r| r.id != selection.room)
                    .map(|r| r.id.clone());
                (!selection.room.is_empty(), target)
            };
            self.handle.edit(|s| {
                if !s.preferences.sidebar.includes_space(&s.selection.space)
                    && !rooms.iter().any(|r| r.space && r.id == s.selection.space)
                {
                    s.selection.space.clear();
                }
                s.reuse_leave_versions(&mut rooms, &mut other_rooms);
                s.rooms = rooms;
                s.check_history_permission();
                s.clear_disabled_typing();
                s.room_creation = room_creation;
                s.update_room_mutes();
                s.other_rooms = other_rooms;
                s.policy_lists = policies;
                s.account_media_previews = account_media_previews;
                s.pending_room_media = pending_room_media;
                s.room_state_revision += 1;
            });
            if let Some(id) = target {
                if self.timeline(&id).is_ok() {
                    let room = self.timeline(&id)?.room();
                    let read_marker = navigation::ReadMarker::load(room).await;
                    let visibility = self.handle.read_visibility(room).await?;
                    let people = members(room, &self.handle.media, show_presence).await?;
                    let trust = dm_trust::read(room).await.unwrap_or_default();
                    let widgets = widgets::list(room, &self.deployment, &self.handle).await?;
                    let mut panel_changed = false;
                    self.handle.edit(|s| {
                        s.dm_trust = trust;
                        if read_marker.is_some() && s.read_marker != read_marker {
                            s.read_marker = read_marker;
                            s.filtered_rows.take();
                        }
                        let was_maximised = s.has_maximised_widget();
                        s.room_widgets = widgets;
                        panel_changed = was_maximised != s.has_maximised_widget() && s.sync_widget_chat();
                        s.update_managed_widgets(&self.deployment.integration_manager);
                        s.set_room_people(people);
                        s.set_room_visibility(visibility);
                    });
                    if panel_changed { self.save_selection()?; }
                    self.load_pins();
                    self.read_open_pins();
                } else {
                    self.open_timeline(&id, None).await?;
                }
            } else if self.active.is_some() || had_room {
                self.close_timeline();
            }
        }
        self.refresh_profile_room().await;
        self.load_space_members(client);
        use matrix_sdk::encryption::VerificationState;
        let verification = client.encryption().verification_state().get();
        self.handle.edit(|s| {
            s.verified = verification == VerificationState::Verified;
            s.can_pair_qr = verification != VerificationState::Unknown;
        });
        self.update_verification().await
    }

    fn close_timeline(&mut self) {
        self.active = None;
        self.pins = None;
        self.gallery = None;
        self.pin_load = Default::default();
        self.thread_list = None;
        self.thread_timeline = None;
        self.handle.media.stop_playback();
        self.handle.edit(|s| {
            if let Some(sender) = &s.typing_sender {
                sender.send_replace(None);
            }
            s.typing_users.clear();
            s.threads = Default::default();
            s.conversation = None;
            s.selection.room.clear();
            s.room_effect = None;
            s.room_visibility = Default::default();
            s.context_profiles.clear();
            s.read_marker = None;
            s.room_search_request = None;
            s.edit_history = None;
            s.room_panel = None;
            s.navigation.replace(false);
            s.poll_watch = None;
            s.room_widgets = None;
            s.draft = None;
            s.timeline_rows_mut().clear();
            s.pinned_rows.clear();
            s.gallery = None;
            s.members.clear();
            s.invited_members.clear();
            s.third_party_invites.clear();
            s.dm_trust = None;
        });
    }
}

#[test]
fn labs_visibility_and_feature_precedence() {
    let mut s = State::default();
    assert!(s.labs_visible() && s.notification_lab_visible());
    assert!(!s.labs_flags_visible() && !s.grouped_notifications() && !s.mjolnir_enabled());
    s.grouped_notifications_default = Some(false);
    s.desktop_settings.grouped = Some(true);
    assert!(s.grouped_notifications() && !s.notification_lab_visible() && s.labs_visible());
    s.video_rooms_config = Some(false);
    s.appearance.mjolnir = Some(true);
    assert!(!s.labs_visible() && s.mjolnir_enabled());
    s.preferences.developer_mode = Some(true);
    assert!(s.labs_visible() && s.notification_lab_visible());
    s.appearance.developer_mode = Some(false);
    assert!(!s.labs_visible());
    s.show_labs_settings = true;
    s.mjolnir_config = Some(false);
    s.bridge_state_config = Some(true);
    s.appearance.bridge_state = Some(false);
    assert!(s.labs_visible() && !s.mjolnir_enabled() && s.bridge_state_enabled());
    s.bridge_state_config = Some(false);
    s.appearance.bridge_state = Some(true);
    assert!(!s.bridge_state_enabled());
    s.bridge_state_config = Some(true);
    s.guest = true;
    s.mjolnir_config = Some(true);
    assert!(!s.labs_visible() && !s.mjolnir_enabled() && !s.bridge_state_enabled());
}

type RoomPeople = (Vec<RoomMember>, Vec<Member>, Vec<third_party_invites::Invitation>);

impl State {
    fn set_room_people(&mut self, people: RoomPeople) {
        (self.members, self.invited_members, self.third_party_invites) = people;
        if let Some(profile) = &mut self.profile
            && let Some(person) = self.members.iter().map(|m| &m.person)
                .chain(&self.invited_members).find(|p| p.id == profile.person.id)
        {
            profile.person.clone_from(person);
        }
    }
}

async fn members(
    room: &matrix_sdk::Room,
    media: &crate::media::Media,
    show_presence: bool,
) -> Result<RoomPeople> {
    use matrix_sdk::ruma::events::room::{member::MembershipState, power_levels::UserPowerLevel};

    // A cold member list makes an SDK HTTP request. Poll it on its own stack:
    // following an event link after joining already nests several room operations.
    let members = tokio::spawn({
        let room = room.clone();
        async move { room.members(RoomMemberships::JOIN | RoomMemberships::INVITE).await }
    })
    .await??;
    let statuses = if show_presence {
        let ids: Vec<_> = members.iter().map(|m| m.user_id().to_owned()).collect();
        let events = room.client().state_store().get_presence_events(&ids).await;
        presence::parse(events.unwrap_or_default())
    } else {
        Default::default()
    };
    let third_party = third_party_invites::pending(room, &members).await?;
    let levels = room.power_levels_or_default().await;
    let message_level = roles::ProfilePower::message_level(room, &levels);
    let mut joined = Vec::with_capacity(members.len());
    let mut invited = Vec::new();
    for m in members {
        let person = Member {
            avatar: media.avatar(m.avatar_url().map(ToOwned::to_owned)),
            id: m.user_id().to_string(),
            name: m.name().to_owned(),
        };
        if m.membership() == &MembershipState::Invite {
            invited.push(person);
            continue;
        }
        joined.push(RoomMember {
            person,
            power: roles::ProfilePower::new(&levels, room.own_user_id(), m.user_id(), message_level),
            role: match m.power_level() {
                UserPowerLevel::Infinite => Some("owner"),
                UserPowerLevel::Int(level) if i64::from(level) >= 100 => Some("admin"),
                UserPowerLevel::Int(level) if i64::from(level) >= 50 => Some("moderator"),
                _ => None,
            },
            presence: show_presence.then(|| {
                statuses.get(m.user_id()).copied().unwrap_or(presence::Presence::Offline)
            }),
        });
    }
    joined.sort_by(|a, b| a.person.name.cmp(&b.person.name));
    invited.sort_by(|a, b| a.name.cmp(&b.name));
    Ok((joined, invited, third_party))
}
impl Row {
    fn set_image(
        &mut self,
        media: &crate::media::Media,
        source: matrix_sdk::ruma::events::room::MediaSource,
        info: Option<&matrix_sdk::ruma::events::room::ImageInfo>,
    ) {
        let thumbnail = info
            .and_then(|i| i.thumbnail_source.clone())
            .unwrap_or_else(|| source.clone());
        self.image = media.register(thumbnail, 360);
        if info.and_then(|i| i.mimetype.as_deref()).is_some_and(|mime| mime.eq_ignore_ascii_case("image/gif")) {
            self.animated_image = media.register_gif(source.clone());
        }
        self.large_image = media.register(source, 800);
        self.dimensions = info.and_then(|i| Some((i.width?.into(), i.height?.into())));
    }
}

// Plain summaries shared by the timeline and search context. Do not copy
// arbitrary state content (such as a formatted topic) into a search preview.
fn room_change(kind: &str) -> Option<&'static str> {
    Some(match kind {
        "m.room.power_levels" => "Changed room permissions",
        "m.room.name" => "Changed the room name",
        "m.room.canonical_alias" => "Changed the room address",
        "m.room.join_rules" => "Changed who can join",
        "m.room.history_visibility" => "Changed who can read room history",
        "m.room.guest_access" => "Changed guest access",
        "m.room.avatar" => "Changed the room image",
        "m.room.topic" => "Changed the room topic",
        _ => return None,
    })
}

pub(crate) fn row(
    item: &TimelineItem,
    media: &crate::media::Media,
    user: &matrix_sdk::ruma::UserId,
) -> Arc<Row> {
    let mut row = Row {
        id: item.unique_id().0.clone(),
        ..Default::default()
    };
    if let Some(e) = item.as_event() {
        use matrix_sdk::ruma::{EventEncryptionAlgorithm, events::StateEventContentChange};
        use matrix_sdk_ui::timeline::{AnyOtherStateEventContentChange, TimelineItemContent};
        if matches!(
            e.content(),
            TimelineItemContent::MembershipChange(_)
                | TimelineItemContent::ProfileChange(_)
                | TimelineItemContent::OtherState(_)
        ) {
            row.state_event_type = e.content().event_type_str();
            if row.state_event_type.as_deref() == Some("m.room.member") {
                row.profile_change = sender_profiles::Change::read(e, media);
            }
        }
        row.sender = e.sender().to_string();
        row.own = e.is_own();
        for (id, receipt) in e.read_receipts() {
            if id.as_str() == user.as_str() {
                continue;
            }
            // Preserve readBy's original contract for personal timelines. Element
            // also shows the SDK's implicit receipt on a sender's latest event.
            if id.as_str() != e.sender().as_str() {
                row.read_by.push(id.to_string());
            }
            row.read_receipts.push(Reader {
                user_id: id.to_string(),
                timestamp: receipt.ts.map(|ts| ts.0.into()),
            });
        }
        row.read_receipts.sort_by_key(|r| std::cmp::Reverse(r.timestamp));
        row.event_id = e.event_id().map(ToString::to_string);
        row.local_transaction = e.transaction_id().map(ToOwned::to_owned);
        row.failed_reaction_count = messages::failed_reactions(e, user).count();
        // Keep the SDK's insertion order for equal counts. A JS object can
        // reorder keys that look like integers, even with ordered JSON.
        for (key, users) in e.reactions().iter() {
            if users.contains_key(user) {
                row.own_reactions.push(key.clone());
            }
            row.reactions.insert(key.clone(), users.len());
            row.reaction_groups.push(ReactionGroup {
                key: key.clone(),
                shortcode: emojis::get(key).and_then(|emoji| emoji.shortcode()),
                senders: users.keys().map(ToString::to_string).collect(),
            });
        }
        row.reply_to = e.content().in_reply_to().map(|r| r.event_id.to_string());
        row.thread_root = e.content().thread_root().map(|id| id.to_string());
        row.thread_summary = threads::RootSummary::read(e.content(), media);
        row.related_event = e.original_json().and_then(messages::related_event);
        row.external_url = messages::source_url(e);
        row.timestamp = Some(e.timestamp().0.into());
        if let matrix_sdk_ui::timeline::TimelineDetails::Ready(profile) = e.sender_profile() {
            row.name = profile.display_name.clone().unwrap_or_default();
            if profile.display_name_ambiguous {
                row.name = format!("{} ({})", row.name, row.sender);
            }
            row.avatar = media.avatar(profile.avatar_url.clone());
        }
        row.body = if let Some(msg) = e.content().as_message()
            && matches!(msg.msgtype(), MessageType::_Custom(_))
            && !effects::is_effect(msg.msgtype().msgtype())
        {
            row.notice = timeline_filter::Notice::HiddenEvent;
            format!("Room message: {}", msg.msgtype().msgtype())
        } else if let Some(msg) = e.content().as_message() {
            row.message = true;
            row.highlighted = !row.own && e.is_highlighted();
            row.emote = matches!(msg.msgtype(), MessageType::Emote(_));
            row.attachment = crate::media::Download::from_message(msg.msgtype());
            row.edited = msg.is_edited();
            row.edited_at = e.latest_edit_json().and_then(|raw| raw.get_field("origin_server_ts").ok().flatten());
            row.edit_id = e.latest_edit_json().and_then(|raw| raw.get_field("event_id").ok().flatten());
            row.editable = e.is_editable() && matches!(msg.msgtype(), MessageType::Text(_));
            // The SDK sanitizes the HTML and removes reply fallbacks when it
            // constructs timeline messages, including edits and local echoes.
            row.formatted_body = messages::message_text(msg.msgtype()).1.map(str::to_owned);
            if row.editable && let Some(mentions) = msg.mentions() {
                (row.edit_body, row.room_mentions) = crate::mentions::edit_mentions(msg.body(), row.formatted_body.as_deref(), mentions);
            }
            row.emoji_only = matches!(msg.msgtype(), MessageType::Text(_) | MessageType::Notice(_))
                && crate::appearance::emoji_only(row.formatted_body.as_deref().unwrap_or_else(|| msg.body()));
            if matches!(msg.msgtype(), MessageType::Text(_) | MessageType::Notice(_) | MessageType::Emote(_)) {
                row.preview_urls = url_previews::links(msg.body(), row.formatted_body.as_deref());
                row.has_preview_links = !row.preview_urls.is_empty();
                row.was_encrypted = e.encryption_info().is_some();
            }
            if let MessageType::Image(content) = msg.msgtype() {
                row.set_image(media, content.source.clone(), content.info.as_deref());
            }
            if let MessageType::Video(content) = msg.msgtype()
                && let Some(info) = content.info.as_ref()
            {
                row.image = info.thumbnail_source.as_ref().and_then(|thumbnail| media.register(thumbnail.clone(), 360));
                row.large_image = row.image.clone();
                row.dimensions = info
                    .width
                    .zip(info.height)
                    .map(|(w, h)| (w.into(), h.into()));
            }
            if let MessageType::VerificationRequest(content) = msg.msgtype() {
                row.verification_recipient = Some(content.to.to_string());
                "Verification request".into()
            } else if let MessageType::Location(content) = msg.msgtype() {
                row.forward_location = messages::static_pin_body(content);
                row.location = geo_uri::GeoUri::parse(content.geo_uri())
                    .ok()
                    .map(|uri| (uri.latitude(), uri.longitude()));
                content
                    .location
                    .as_ref()
                    .and_then(|location| location.description.as_deref())
                    .filter(|label| !label.is_empty())
                    .unwrap_or_else(|| msg.body())
                    .to_owned()
            } else {
                msg.body().to_owned()
            }
        } else if let Some(sticker) = e.content().as_sticker() {
            let content = sticker.content();
            row.message = true;
            row.sticker = true;
            row.set_image(media, content.source.clone().into(), Some(&content.info));
            content.body.clone()
        } else if let Some(poll) = e.content().as_poll() {
            let results = poll.results();
            let question = results.question.clone();
            row.edited = results.has_been_edited;
            row.poll = Some(polls::Poll::from_results(results, user));
            question
        } else if e.content().is_unable_to_decrypt() {
            "Waiting for decryption keys…".into()
        } else if e.content().is_redacted() {
            // Element keeps the root of a thread accessible after redaction.
            if e.content().thread_summary().is_none() {
                row.notice = timeline_filter::Notice::Removed;
            }
            "Message removed".into()
        } else if e.content().event_type_str().as_deref() == Some("m.room.third_party_invite")
            && let Some(invite) = third_party_invites::Notice::read(e)
        {
            row.state_event_type = Some("m.room.third_party_invite".into());
            let action = if invite.revoked { "revoked the invitation for" } else { "sent an invitation to" };
            let name = invite.name.as_deref().unwrap_or("someone");
            let body = format!("{} {action} {name} to join the room.", row.sender);
            row.third_party_invite = Some(invite);
            body
        } else {
            use matrix_sdk_ui::timeline::MembershipChange;
            match e.content() {
                TimelineItemContent::MembershipChange(m) => {
                    row.self_join = m.user_id() == e.sender()
                        && matches!(
                            m.change(),
                            Some(MembershipChange::Joined | MembershipChange::InvitationAccepted)
                        );
                    if let StateEventContentChange::Original { content, prev_content } = m.content() {
                        use matrix_sdk::ruma::events::room::member::MembershipState;
                        if prev_content.as_ref().is_none_or(|p| p.membership != content.membership)
                            && (content.membership == MembershipState::Join
                                || content.membership == MembershipState::Leave && m.user_id() == e.sender())
                        {
                            row.notice = timeline_filter::Notice::JoinOrLeave;
                        }
                    }
                    let (kind, action) = match m.change() {
                        Some(MembershipChange::Joined | MembershipChange::InvitationAccepted) => {
                            ("join", "joined")
                        }
                        Some(MembershipChange::Invited) => ("invite", "was invited to"),
                        Some(MembershipChange::Left) => ("leave", "left"),
                        Some(MembershipChange::Kicked) => ("kick", "was removed from"),
                        Some(MembershipChange::Banned | MembershipChange::KickedAndBanned) => ("ban", "was banned from"),
                        Some(MembershipChange::Unbanned) => ("unban", "was unbanned from"),
                        Some(MembershipChange::InvitationRejected) => ("reject", "rejected an invitation to"),
                        Some(MembershipChange::InvitationRevoked) => ("revoke", "had an invitation revoked for"),
                        _ => ("other", "changed membership in"),
                    };
                    if let StateEventContentChange::Original { content, .. } = m.content() {
                        row.membership = Some(MembershipNotice {
                            kind,
                            target: m.user_id().to_string(),
                            name: m.display_name(),
                            reason: content.reason.clone(),
                        });
                    }
                    format!("{} {action} the room", m.user_id())
                }
                TimelineItemContent::ProfileChange(p) => {
                    let name = p.displayname_change().is_some();
                    let picture = p.avatar_url_change().is_some();
                    row.notice = timeline_filter::Notice::Profile { name, picture };
                    timeline_filter::Notice::profile_text(name, picture).into()
                }
                TimelineItemContent::OtherState(state) if row.state_event_type.as_deref()
                    .is_some_and(|kind| timeline_filter::hidden_state(kind, state.state_key())) =>
                {
                    row.notice = timeline_filter::Notice::HiddenEvent;
                    let kind = state.content().event_type();
                    if state.state_key().is_empty() {
                        format!("State event: {kind}")
                    } else {
                        format!("State event: {kind} · {}", state.state_key())
                    }
                }
                TimelineItemContent::OtherState(_)
                    if let Some(change) = widgets::Notice::read(row.state_event_type.as_deref(), e) =>
                {
                    let body = change.text(&row.sender);
                    row.widget_change = Some(change);
                    body
                }
                TimelineItemContent::OtherState(state)
                    if let AnyOtherStateEventContentChange::RoomPinnedEvents(
                        StateEventContentChange::Original { content, prev_content },
                    ) = state.content() =>
                {
                    let previous = prev_content.as_ref().and_then(|p| p.pinned.as_deref()).unwrap_or_default();
                    let change = messages::PinChange::between(previous, &content.pinned);
                    let body = match change {
                        messages::PinChange::Pinned(_) => "Pinned a message to this room",
                        messages::PinChange::Unpinned(_) => "Unpinned a message from this room",
                        messages::PinChange::Changed => "Changed the pinned messages for the room",
                    };
                    row.pin_change = Some(change);
                    body.into()
                }
                TimelineItemContent::OtherState(state)
                    if let AnyOtherStateEventContentChange::RoomEncryption(
                        StateEventContentChange::Original {
                            content,
                            prev_content,
                        },
                    ) = state.content() =>
                {
                    let megolm = EventEncryptionAlgorithm::MegolmV1AesSha2;
                    let (change, body) = if content.algorithm != megolm {
                        ("unsupported", "Unsupported room encryption algorithm")
                    } else if prev_content.as_ref().and_then(|p| p.algorithm.as_ref())
                        == Some(&megolm)
                    {
                        ("changed", "Changed the encryption settings")
                    } else {
                        ("enabled", "Enabled end-to-end encryption")
                    };
                    row.encryption_change = Some(change);
                    body.into()
                }
                TimelineItemContent::MsgLike(msg) if matches!(msg.kind, matrix_sdk_ui::timeline::MsgLikeKind::Other(_)) => {
                    row.notice = timeline_filter::Notice::HiddenEvent;
                    row.thread_root = e.original_json().and_then(matrix_sdk::serde_helpers::extract_thread_root).map(|id| id.to_string());
                    format!("Room event: {}", e.content().event_type_str().unwrap_or_default())
                }
                _ => match e.content().event_type_str().as_deref() {
                    Some("m.room.create") => "Created the room".into(),
                    Some(kind) => room_change(kind).map_or_else(|| format!("Room event: {kind}"), String::from),
                    None => "Room event".into(),
                },
            }
        };
        row.status = match e.send_state() {
            Some(EventSendState::NotSentYet { .. }) => "Sending…".into(),
            Some(EventSendState::SendingFailed { error, .. }) => format!("Failed: {error}"),
            _ => String::new(),
        };
    } else {
        row.body = match item.as_virtual() {
            Some(matrix_sdk_ui::timeline::VirtualTimelineItem::DateDivider(ts)) => {
                row.divider = Some("date");
                row.timestamp = Some(ts.0.into());
                chrono::DateTime::from_timestamp_millis(u64::from(ts.0) as i64)
                    .map(|t| {
                        t.with_timezone(&chrono::Local)
                            .format("%Y-%m-%d")
                            .to_string()
                    })
                    .unwrap_or_default()
            }
            Some(matrix_sdk_ui::timeline::VirtualTimelineItem::ReadMarker) => {
                row.divider = Some("read");
                "Read up to here".into()
            }
            _ => "Start of conversation".into(),
        };
    }
    Arc::new(row)
}

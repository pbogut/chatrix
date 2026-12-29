use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    env, fs,
    io::Write,
    path::{Path, PathBuf},
};

pub const DEFAULT_LAYOUT: &str = include_str!("../defaults/layout.json");
pub const API: &str = include_str!("../defaults/chatrix.d.ts");

#[derive(Default, Deserialize)]
#[serde(default)]
pub struct Deployment {
    pub disable_guests: bool,
    pub dangerously_allow_unsafe_and_insecure_passwords: bool,
    pub disable_login_language_selector: bool,
    pub enable_presence_by_hs_url: BTreeMap<String, bool>,
    pub room_directory: RoomDirectory,
    pub show_labs_settings: bool,
    pub features: BTreeMap<String, serde_json::Value>,
    pub element_call: ElementCall,
    pub default_server_config: Option<ServerConfig>,
    pub default_federate: Option<bool>,
    #[serde(flatten)]
    pub integration_manager: IntegrationManagerConfig,
    pub default_widget_container_height: Option<u32>,
    default_theme: Option<String>,
    pub setting_defaults: SettingDefaults,
    pub help_url: Option<String>,
    pub help_encryption_url: Option<String>,
    pub help_key_storage_url: Option<String>,
    pub bug_report_endpoint_url: Option<String>,
    pub feedback: FeedbackLinks,
    pub report_event: ReportEvent,
    pub user_notice: Option<UserNotice>,
    pub force_chat_export_parameters: crate::media::ExportLocks,
    pub posthog: Option<PosthogConfig>,
    pub analytics_owner: Option<String>,
    pub brand: Option<String>,
    pub privacy_policy_url: Option<String>,
    pub update_feed_url: Option<String>,
    pub terms_and_conditions_links: Vec<HelpLink>,
}

#[derive(Default, Deserialize)]
pub struct FeedbackLinks {
    pub existing_issues_url: Option<String>,
    pub new_issue_url: Option<String>,
}

#[derive(Deserialize)]
#[serde(default)]
pub struct IntegrationManagerConfig {
    pub integrations_rest_url: Option<String>,
    pub integrations_ui_url: Option<String>,
    pub integrations_widgets_urls: Vec<String>,
}

impl Default for IntegrationManagerConfig {
    fn default() -> Self {
        Self {
            integrations_rest_url: Some("https://scalar.vector.im/api".into()),
            integrations_ui_url: Some("https://scalar.vector.im/".into()),
            integrations_widgets_urls: Vec::new(),
        }
    }
}

#[derive(Default, Deserialize)]
pub struct RoomDirectory {
    #[serde(default)]
    pub servers: Vec<String>,
}

#[derive(Default, Deserialize)]
pub struct ReportEvent {
    #[serde(default, alias = "adminMessageMD")]
    admin_message_md: String,
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct UserNotice {
    pub title: String,
    pub description: String,
    pub show_once: bool,
}

impl UserNotice {
    pub fn acknowledgement(&self, data: &Path) -> PathBuf {
        use sha2::{Digest, Sha256};
        data.join("acknowledged-notices")
            .join(hex::encode(Sha256::digest(self.title.as_bytes())))
    }
}

impl ReportEvent {
    pub fn notice(&self) -> Option<String> {
        use matrix_sdk::ruma::html::{sanitize_html, HtmlSanitizerMode, RemoveReplyFallback};
        if self.admin_message_md.trim().is_empty() {
            return None;
        }
        let mut html = String::new();
        pulldown_cmark::html::push_html(
            &mut html,
            pulldown_cmark::Parser::new(&self.admin_message_md),
        );
        Some(sanitize_html(
            &html,
            HtmlSanitizerMode::Strict,
            RemoveReplyFallback::No,
        ))
    }
}

#[derive(Default, Deserialize)]
#[serde(default)]
pub struct PosthogConfig {
    pub project_api_key: String,
    api_host: String,
}

impl PosthogConfig {
    pub fn collector(&self) -> Option<reqwest::Url> {
        let mut url = reqwest::Url::parse(&self.api_host).ok()?;
        if self.project_api_key.is_empty()
            || !matches!(url.scheme(), "http" | "https")
            || !url.has_host()
            || !url.username().is_empty()
            || url.password().is_some()
        {
            return None;
        }
        url.set_query(None);
        url.set_fragment(None);
        url.path_segments_mut()
            .ok()?
            .pop_if_empty()
            .extend(["capture", ""]);
        Some(url)
    }
}

#[derive(Deserialize, Serialize)]
pub struct HelpLink {
    pub text: String,
    pub url: String,
}

#[derive(Deserialize)]
pub struct ServerConfig {
    #[serde(rename = "m.homeserver")]
    homeserver: matrix_sdk::ruma::api::client::discovery::discover_homeserver::HomeserverInfo,
    #[serde(rename = "m.identity_server")]
    identity:
        Option<matrix_sdk::ruma::api::client::discovery::discover_homeserver::IdentityServerInfo>,
}

impl ServerConfig {
    pub fn identity_for(&self, homeserver: &str) -> Option<&str> {
        if self.homeserver.base_url.trim_end_matches('/') == homeserver.trim_end_matches('/') {
            self.identity.as_ref().map(|id| id.base_url.as_str())
        } else {
            None
        }
    }
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct SettingDefaults {
    pub language: Option<String>,
    #[serde(rename = "Performance.addSendMessageTimingMetadata")]
    pub send_timing: Option<bool>,
    #[serde(rename = "analyticsOptIn")]
    pub legacy_analytics: Option<bool>,
    #[serde(rename = "notificationsEnabled")]
    pub desktop_notifications: Option<bool>,
    #[serde(rename = "autocompleteDelay")]
    pub autocomplete_delay: Option<u32>,
    #[serde(rename = "readMarkerInViewThresholdMs")]
    pub read_marker_in_view_threshold_ms: Option<u32>,
    #[serde(rename = "readMarkerOutOfViewThresholdMs")]
    pub read_marker_out_of_view_threshold_ms: Option<u32>,
    #[serde(rename = "developerMode")]
    pub developer_mode: Option<bool>,
    #[serde(rename = "enableWidgetScreenshots")]
    pub widget_screenshots: Option<bool>,
    #[serde(rename = "lowBandwidth")]
    pub low_bandwidth: Option<bool>,
    #[serde(rename = "promptBeforeInviteUnknownUsers")]
    pub prompt_before_invite: Option<bool>,
    #[serde(rename = "RoomList.backgroundImage")]
    pub background_image: Option<matrix_sdk::ruma::OwnedMxcUri>,
    pub theme: Option<String>,
    pub custom_themes: Option<Vec<crate::appearance::CustomTheme>>,
    #[serde(rename = "Notifications.tac_only_notifications")]
    pub thread_notifications_only: Option<bool>,
    #[serde(rename = "feature_hidebold")]
    pub hide_bold: Option<bool>,
    #[serde(rename = "Notifications.showbold")]
    pub show_room_activity: Option<bool>,
    #[serde(rename = "UIFeature.thirdPartyId")]
    pub third_party_id: Option<bool>,
    #[serde(rename = "UIFeature.identityServer")]
    pub identity_server: Option<bool>,
    #[serde(rename = "UIFeature.locationSharing")]
    pub location_sharing: Option<bool>,
    #[serde(rename = "UIFeature.allowCreatingPublicSpaces")]
    pub allow_public_spaces: Option<bool>,
    #[serde(rename = "UIFeature.allowCreatingPublicRooms")]
    pub allow_public_rooms: Option<bool>,
    #[serde(rename = "UIFeature.widgets")]
    pub widgets: Option<bool>,
    #[serde(rename = "UIFeature.urlPreviews")]
    pub url_previews_feature: Option<bool>,
    #[serde(rename = "urlPreviewsEnabled")]
    pub url_previews: Option<bool>,
    #[serde(rename = "UIFeature.deactivate")]
    pub deactivate: Option<bool>,
    #[serde(rename = "UIFeature.registration")]
    pub registration: Option<bool>,
    #[serde(rename = "UIFeature.passwordReset")]
    pub password_reset: Option<bool>,
    #[serde(rename = "UIFeature.feedback")]
    pub feedback: Option<bool>,
    #[serde(rename = "UIFeature.advancedSettings")]
    pub advanced_settings: Option<bool>,
    #[serde(rename = "UIFeature.advancedEncryption")]
    pub advanced_encryption: Option<bool>,
    #[serde(rename = "UIFeature.roomHistorySettings")]
    pub room_history_settings: Option<bool>,
    #[serde(rename = "UIFeature.shareQrCode")]
    pub share_qr_code: Option<bool>,
    #[serde(rename = "UIFeature.shareSocial")]
    pub share_social: Option<bool>,
    #[serde(rename = "UIFeature.timelineEnableRelativeDates")]
    pub relative_dates: Option<bool>,
    #[serde(rename = "RoomList.showMessagePreview")]
    pub message_previews: Option<bool>,
    #[serde(rename = "RoomList.showSections")]
    pub show_sections: Option<bool>,
    #[serde(flatten)]
    pub room_sections: crate::sections::Settings,
    pub breadcrumbs: Option<bool>,
    #[serde(rename = "useCustomFontSize")]
    pub use_custom_font_size: Option<bool>,
    #[serde(rename = "Spaces.allRoomsInHome")]
    pub all_rooms_in_home: Option<bool>,
    #[serde(rename = "Spaces.enabledMetaSpaces")]
    pub meta_spaces: Option<crate::preferences::SettingFlags>,
    #[serde(rename = "releaseAnnouncementData")]
    pub announcements: Option<crate::preferences::SettingFlags>,
    #[serde(rename = "Spaces.showPeopleInSpace")]
    pub show_people_in_space: Option<bool>,
    #[serde(rename = "SpotlightSearch.showNsfwPublicRooms")]
    pub show_nsfw_public_rooms: Option<bool>,
    #[serde(rename = "TextualBody.disableBigEmoji")]
    pub disable_big_emoji: Option<bool>,
    #[serde(rename = "dontSendTypingNotifications")]
    pub dont_send_typing: Option<bool>,
    #[serde(rename = "showTypingNotifications")]
    pub show_typing: Option<bool>,
    #[serde(rename = "Pill.shouldHidePillAvatar")]
    pub hide_mention_avatars: Option<bool>,
    #[serde(rename = "useOnlyCurrentProfiles")]
    pub current_profiles: Option<bool>,
    #[serde(rename = "MessageComposerInput.autoReplaceEmoji")]
    pub auto_replace_emoji: Option<bool>,
    #[serde(rename = "MessageComposerInput.showPollsButton")]
    pub show_polls_button: Option<bool>,
    #[serde(rename = "MessageComposerInput.showStickersButton")]
    pub show_stickers_button: Option<bool>,
    #[serde(rename = "MessageComposerInput.surroundWith")]
    pub surround_with: Option<bool>,
    #[serde(rename = "MessageComposerInput.useMarkdown")]
    pub markdown: Option<bool>,
    #[serde(rename = "MessageComposerInput.dontSuggestEmoji")]
    pub dont_suggest_emoji: Option<bool>,
    #[serde(rename = "MessageComposerInput.insertTrailingColon")]
    pub insert_trailing_colon: Option<bool>,
    #[serde(rename = "MessageComposerInput.ctrlEnterToSend")]
    pub ctrl_enter_to_send: Option<bool>,
    #[serde(rename = "scrollToBottomOnMessageSent")]
    pub scroll_to_bottom_on_send: Option<bool>,
    #[serde(rename = "showCodeLineNumbers")]
    pub show_code_line_numbers: Option<bool>,
    #[serde(rename = "autoplayGifs")]
    pub autoplay_gifs: Option<bool>,
    #[serde(rename = "autoplayVideo")]
    pub autoplay_video: Option<bool>,
    #[serde(rename = "expandCodeByDefault")]
    pub expand_code_by_default: Option<bool>,
    #[serde(rename = "enableSyntaxHighlightLanguageDetection")]
    pub detect_code_language: Option<bool>,
    #[serde(rename = "ctrlFForSearch")]
    pub ctrl_f_for_search: Option<bool>,
    pub layout: Option<crate::preferences::MessageLayout>,
    #[serde(rename = "Images.size")]
    pub image_size: Option<crate::preferences::ImageSize>,
    #[serde(rename = "alwaysShowTimestamps")]
    pub timestamps: Option<bool>,
    #[serde(rename = "showTwelveHourTimestamps")]
    pub twelve_hour: Option<bool>,
    #[serde(flatten)]
    pub timeline: crate::preferences::TimelineVisibility,
    #[serde(rename = "sendReadReceipts")]
    pub send_receipts: Option<bool>,
}

#[derive(Default, Deserialize)]
#[serde(default)]
pub struct ElementCall {
    pub guest_spa_url: Option<String>,
    pub disable: bool,
}

impl SettingDefaults {
    // Older Chatrix deployments may specify only the positive name.
    pub fn room_activity(&self) -> Option<bool> {
        self.hide_bold.map(|hidden| !hidden).or(self.show_room_activity)
    }

    pub fn email_invites(&self) -> bool {
        self.third_party_id != Some(false) && self.identity_server != Some(false)
    }
}

impl Deployment {
    pub fn load(home: &Path) -> Result<Self> {
        let path = home.join("config.json");
        match fs::read(&path) {
            Ok(bytes) => {
                let mut config: Self = serde_json::from_slice(&bytes)
                    .with_context(|| format!("read {}", path.display()))?;
                // Element uses the top-level key. Older Chatrix deployments
                // put the same choice in setting_defaults.theme.
                if let Some(theme) = config.default_theme.take() {
                    config.setting_defaults.theme = Some(theme);
                }
                Ok(config)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(e) => Err(e.into()),
        }
    }

    pub fn feature_enabled(&self, key: &str) -> bool {
        self.feature_override(key).unwrap_or(false)
    }

    pub fn feature_override(&self, key: &str) -> Option<bool> {
        let value = self.features.get(key)?;
        value.as_bool().or_else(|| match value.as_str()? {
            "enable" => Some(true),
            "disable" => Some(false),
            _ => None,
        })
    }
}
pub const MODS: &[(&str, &str)] = &[
    ("rooms", include_str!("../defaults/mods/rooms/main.js")),
    ("spaces", include_str!("../defaults/mods/spaces/main.js")),
    ("header", include_str!("../defaults/mods/header/main.js")),
    ("chat-header", include_str!("../defaults/mods/chat-header/main.js")),
    (
        "timeline",
        include_str!("../defaults/mods/timeline/main.js"),
    ),
    (
        "composer",
        include_str!("../defaults/mods/composer/main.js"),
    ),
    ("members", include_str!("../defaults/mods/members/main.js")),
    ("widget", include_str!("../defaults/mods/widget/main.js")),
    ("profile", include_str!("../defaults/mods/profile/main.js")),
    ("edits", include_str!("../defaults/mods/edits/main.js")),
    ("forward", include_str!("../defaults/mods/forward/main.js")),
    (
        "switcher",
        include_str!("../defaults/mods/switcher/main.js"),
    ),
];

pub fn directory(override_key: &str, xdg: &str, fallback: &str) -> Result<PathBuf> {
    if let Some(path) = env::var_os(override_key).filter(|s| !s.is_empty()) {
        return Ok(path.into());
    }
    let base = env::var_os(xdg)
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .or_else(|| std::env::home_dir().map(|p| p.join(fallback)))
        .context("no home directory")?;
    Ok(base.join("chatrix"))
}

pub fn write_file(path: &Path, bytes: &[u8]) -> Result<()> {
    let parent = path.parent().context("missing parent directory")?;
    fs::create_dir_all(parent)?;
    let mut temp = tempfile::NamedTempFile::new_in(parent)?;
    temp.write_all(bytes)?;
    temp.as_file().sync_all()?;
    temp.persist(path)?;
    Ok(())
}

pub fn install(home: &Path) -> Result<()> {
    // Only `shipped/` is refreshed. The selected layout and personal mods are user files.
    for (name, source) in MODS {
        install_shipped(
            &home.join("shipped/mods").join(name).join("main.js"),
            source,
        )?;
        install_shipped(
            &home.join("shipped/mods").join(name).join("avatar.js"),
            include_str!("../defaults/shared/avatar.js"),
        )?;
        install_shipped(
            &home.join("shipped/mods").join(name).join("language.js"),
            include_str!("../defaults/shared/language.js"),
        )?;
        if matches!(*name, "members" | "profile") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("panel-header.js"),
                include_str!("../defaults/shared/panel-header.js"),
            )?;
        }
        if matches!(*name, "timeline" | "widget") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("widget-tiles.js"),
                include_str!("../defaults/shared/widget-tiles.js"),
            )?;
        }
        if matches!(*name, "members" | "timeline" | "widget") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("widget-removal.js"),
                include_str!("../defaults/shared/widget-removal.js"),
            )?;
        }
        if *name == "edits" {
            install_shipped(
                &home.join("shipped/mods/edits/diff.js"),
                include_str!("../defaults/mods/edits/diff.js"),
            )?;
        }
        if matches!(*name, "composer" | "members") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("formatting.js"),
                include_str!("../defaults/shared/formatting.js"),
            )?;
        }
        if matches!(*name, "composer" | "members" | "timeline") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("mentions.js"),
                include_str!("../defaults/shared/mentions.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("spelling.js"),
                include_str!("../defaults/shared/spelling.js"),
            )?;
        }
        if matches!(*name, "rooms" | "timeline") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("direct-chat.js"),
                include_str!("../defaults/shared/direct-chat.js"),
            )?;
        }
        if matches!(*name, "rooms" | "timeline" | "spaces" | "forward" | "switcher") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("spaces.js"),
                include_str!("../defaults/shared/spaces.js"),
            )?;
        }
        if matches!(*name, "rooms" | "switcher") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("room-actions.js"),
                include_str!("../defaults/shared/room-actions.js"),
            )?;
        }
        if *name == "switcher" {
            install_shipped(
                &home.join("shipped/mods/switcher/directory.js"),
                include_str!("../defaults/mods/switcher/directory.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods/switcher/options.js"),
                include_str!("../defaults/mods/switcher/options.js"),
            )?;
        }
        if *name == "timeline" {
            install_shipped(
                &home.join("shipped/mods/timeline/room-preview.js"),
                include_str!("../defaults/mods/timeline/room-preview.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods/timeline/widgets.js"),
                include_str!("../defaults/mods/timeline/widgets.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods/timeline/effects.js"),
                include_str!("../defaults/mods/timeline/effects.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods/timeline/home.js"),
                include_str!("../defaults/mods/timeline/home.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods/timeline/global-search.js"),
                include_str!("../defaults/mods/timeline/global-search.js"),
            )?;
        }
        if matches!(*name, "rooms" | "timeline" | "members") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("invite.js"),
                include_str!("../defaults/shared/invite.js"),
            )?;
        }
        if matches!(*name, "timeline" | "members" | "edits") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("timestamp.js"),
                include_str!("../defaults/shared/timestamp.js"),
            )?;
        }
        if matches!(*name, "timeline" | "members") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("receipts.js"),
                include_str!("../defaults/shared/receipts.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("message-tools.js"),
                include_str!("../defaults/shared/message-tools.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("audio.js"),
                include_str!("../defaults/shared/audio.js"),
            )?;
        }
        if matches!(*name, "timeline" | "members" | "forward") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("spoilers.js"),
                include_str!("../defaults/shared/spoilers.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("picture.js"),
                include_str!("../defaults/shared/picture.js"),
            )?;
        }
        if matches!(*name, "composer" | "timeline" | "members" | "widget" | "profile") {
            install_shipped(
                &home.join("shipped/mods").join(name).join("action-menu.js"),
                include_str!("../defaults/shared/action-menu.js"),
            )?;
        }
        if matches!(*name, "composer" | "timeline" | "members") {
            install_shipped(
                &home
                    .join("shipped/mods")
                    .join(name)
                    .join("edit-navigation.js"),
                include_str!("../defaults/shared/edit-navigation.js"),
            )?;
            install_shipped(
                &home
                    .join("shipped/mods")
                    .join(name)
                    .join("link-previews.js"),
                include_str!("../defaults/shared/link-previews.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("poll.js"),
                include_str!("../defaults/shared/poll.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("poll-card.js"),
                include_str!("../defaults/shared/poll-card.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("format.js"),
                include_str!("../defaults/shared/format.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("emoticons.js"),
                include_str!("../defaults/shared/emoticons.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("emoji.js"),
                include_str!("../defaults/shared/emoji.js"),
            )?;
            install_shipped(
                &home.join("shipped/mods").join(name).join("share.js"),
                include_str!("../defaults/shared/share.js"),
            )?;
        }
    }
    let active = home.join("layout.json");
    let previous = home.join("shipped/layout.json");
    let update_layout = !active.exists()
        || fs::read(&previous).ok().is_some_and(|old| {
            old != DEFAULT_LAYOUT.as_bytes() && fs::read(&active).is_ok_and(|bytes| bytes == old)
        });
    if update_layout {
        write_file(&active, DEFAULT_LAYOUT.as_bytes())?;
    }
    install_shipped(&previous, DEFAULT_LAYOUT)?;
    for (name, source) in [
        ("lock.svg", include_str!("../defaults/icons/lock.svg")),
        ("alert.svg", include_str!("../defaults/icons/alert.svg")),
        ("alert-outline.svg", include_str!("../defaults/icons/alert-outline.svg")),
        ("muted.svg", include_str!("../defaults/icons/muted.svg")),
        ("notifications.svg", include_str!("../defaults/icons/notifications.svg")),
        ("favourite.svg", include_str!("../defaults/icons/favourite.svg")),
        ("mark-read.svg", include_str!("../defaults/icons/mark-read.svg")),
        ("mention.svg", include_str!("../defaults/icons/mention.svg")),
        ("check.svg", include_str!("../defaults/icons/check.svg")),
        ("devices.svg", include_str!("../defaults/icons/devices.svg")),
        ("inactive.svg", include_str!("../defaults/icons/inactive.svg")),
        ("qr-code.svg", include_str!("../defaults/icons/qr-code.svg")),
        ("send-message.svg", include_str!("../defaults/icons/send-message.svg")),
        ("ban.svg", include_str!("../defaults/icons/ban.svg")),
        ("chat-problem.svg", include_str!("../defaults/icons/chat-problem.svg")),
        ("close.svg", include_str!("../defaults/icons/close.svg")),
        ("copy.svg", include_str!("../defaults/icons/copy.svg")),
        ("send.svg", include_str!("../defaults/icons/send.svg")),
        ("sending.svg", include_str!("../defaults/icons/sending.svg")),
        ("sent.svg", include_str!("../defaults/icons/sent.svg")),
        ("threads-read.svg", include_str!("../defaults/icons/threads-read.svg")),
        ("move.svg", include_str!("../defaults/icons/move.svg")),
        ("popout.svg", include_str!("../defaults/icons/popout.svg")),
        ("maximise.svg", include_str!("../defaults/icons/maximise.svg")),
        ("unmaximise.svg", include_str!("../defaults/icons/unmaximise.svg")),
        ("minus.svg", include_str!("../defaults/icons/minus.svg")),
        ("leave.svg", include_str!("../defaults/icons/leave.svg")),
        ("unencrypted.svg", include_str!("../defaults/icons/unencrypted.svg")),
        ("replacement.svg", include_str!("../defaults/icons/replacement.svg")),
        (
            "permalink.svg",
            include_str!("../defaults/icons/permalink.svg"),
        ),
        ("threads.svg", include_str!("../defaults/icons/threads.svg")),
        ("threads-outline.svg", include_str!("../defaults/icons/threads-outline.svg")),
        ("people.svg", include_str!("../defaults/icons/people.svg")),
        ("extensions.svg", include_str!("../defaults/icons/extensions.svg")),
        ("calendar.svg", include_str!("../defaults/icons/calendar.svg")),
        ("clock.svg", include_str!("../defaults/icons/clock.svg")),
        ("history.svg", include_str!("../defaults/icons/history.svg")),
        ("public.svg", include_str!("../defaults/icons/public.svg")),
        ("low-priority.svg", include_str!("../defaults/icons/low-priority.svg")),
        ("profile.svg", include_str!("../defaults/icons/profile.svg")),
        ("account.svg", include_str!("../defaults/icons/account.svg")),
        ("keyboard.svg", include_str!("../defaults/icons/keyboard.svg")),
        ("sidebar.svg", include_str!("../defaults/icons/sidebar.svg")),
        ("key.svg", include_str!("../defaults/icons/key.svg")),
        ("labs.svg", include_str!("../defaults/icons/labs.svg")),
        ("help.svg", include_str!("../defaults/icons/help.svg")),
        ("preferences.svg", include_str!("../defaults/icons/preferences.svg")),
        ("verified.svg", include_str!("../defaults/icons/verified.svg")),
        (
            "room-info.svg",
            include_str!("../defaults/icons/room-info.svg"),
        ),
        ("search.svg", include_str!("../defaults/icons/search.svg")),
        ("chevron-down.svg", include_str!("../defaults/icons/chevron-down.svg")),
        ("arrow-down.svg", include_str!("../defaults/icons/arrow-down.svg")),
        ("chevron-left.svg", include_str!("../defaults/icons/chevron-left.svg")),
        ("chevron-right.svg", include_str!("../defaults/icons/chevron-right.svg")),
        ("chevron-up.svg", include_str!("../defaults/icons/chevron-up.svg")),
        ("add.svg", include_str!("../defaults/icons/add.svg")),
        ("home.svg", include_str!("../defaults/icons/home.svg")),
        ("room.svg", include_str!("../defaults/icons/room.svg")),
        ("space.svg", include_str!("../defaults/icons/space.svg")),
        ("section.svg", include_str!("../defaults/icons/section.svg")),
        ("more.svg", include_str!("../defaults/icons/more.svg")),
        ("microphone.svg", include_str!("../defaults/icons/microphone.svg")),
        ("location.svg", include_str!("../defaults/icons/location.svg")),
        ("locate.svg", include_str!("../defaults/icons/locate.svg")),
        ("expand-all.svg", include_str!("../defaults/icons/expand-all.svg")),
        ("collapse-all.svg", include_str!("../defaults/icons/collapse-all.svg")),
        ("announcement-pointer.svg", include_str!("../defaults/icons/announcement-pointer.svg")),
        ("video.svg", include_str!("../defaults/icons/video.svg")),
        ("camera.svg", include_str!("../defaults/icons/camera.svg")),
        (
            "settings.svg",
            include_str!("../defaults/icons/settings.svg"),
        ),
        (
            "attachment.svg",
            include_str!("../defaults/icons/attachment.svg"),
        ),
        ("files.svg", include_str!("../defaults/icons/files.svg")),
        ("empty-bloom.svg", include_str!("../defaults/icons/empty-bloom.svg")),
        ("sticker.svg", include_str!("../defaults/icons/sticker.svg")),
        ("reaction-add.svg", include_str!("../defaults/icons/reaction-add.svg")),
        ("reply.svg", include_str!("../defaults/icons/reply.svg")),
        ("forward.svg", include_str!("../defaults/icons/forward.svg")),
        ("share.svg", include_str!("../defaults/icons/share.svg")),
        ("edit.svg", include_str!("../defaults/icons/edit.svg")),
        ("pin.svg", include_str!("../defaults/icons/pin.svg")),
        ("pin-solid.svg", include_str!("../defaults/icons/pin-solid.svg")),
        ("poll.svg", include_str!("../defaults/icons/poll.svg")),
        ("poll-ended.svg", include_str!("../defaults/icons/poll-ended.svg")),
        ("trophy.svg", include_str!("../defaults/icons/trophy.svg")),
        ("unpin.svg", include_str!("../defaults/icons/unpin.svg")),
        ("retry.svg", include_str!("../defaults/icons/retry.svg")),
        ("delete.svg", include_str!("../defaults/icons/delete.svg")),
        ("hide.svg", include_str!("../defaults/icons/hide.svg")),
        ("visible.svg", include_str!("../defaults/icons/visible.svg")),
        ("download.svg", include_str!("../defaults/icons/download.svg")),
        ("zoom-in.svg", include_str!("../defaults/icons/zoom-in.svg")),
        ("zoom-out.svg", include_str!("../defaults/icons/zoom-out.svg")),
        ("rotate-left.svg", include_str!("../defaults/icons/rotate-left.svg")),
        ("rotate-right.svg", include_str!("../defaults/icons/rotate-right.svg")),
        (
            "reaction.svg",
            include_str!("../defaults/icons/reaction.svg"),
        ),
        (
            "invitation.svg",
            include_str!("../defaults/icons/invitation.svg"),
        ),
        ("chat.svg", include_str!("../defaults/icons/chat.svg")),
        ("explore.svg", include_str!("../defaults/icons/explore.svg")),
        ("group.svg", include_str!("../defaults/icons/group.svg")),
        (
            "invite-person.svg",
            include_str!("../defaults/icons/invite-person.svg"),
        ),
        (
            "format-bold.svg",
            include_str!("../defaults/icons/format-bold.svg"),
        ),
        (
            "format-italic.svg",
            include_str!("../defaults/icons/format-italic.svg"),
        ),
        (
            "format-strike.svg",
            include_str!("../defaults/icons/format-strike.svg"),
        ),
        (
            "format-code.svg",
            include_str!("../defaults/icons/format-code.svg"),
        ),
        (
            "format-quote.svg",
            include_str!("../defaults/icons/format-quote.svg"),
        ),
        (
            "format-link.svg",
            include_str!("../defaults/icons/format-link.svg"),
        ),
    ] {
        install_shipped(&home.join("shipped/icons").join(name), source)?;
    }
    install_shipped(&home.join("chatrix.d.ts"), API)?;
    install_shipped(
        &home.join("gpui-kit.d.ts"),
        &herdr_shell::type_declarations(&Default::default()),
    )?;
    fs::create_dir_all(home.join("mods"))?;
    Ok(())
}

fn install_shipped(path: &Path, source: &str) -> Result<()> {
    if fs::read(path).ok().as_deref() != Some(source.as_bytes()) {
        write_file(path, source.as_bytes())?;
    }
    Ok(())
}

// Herdr's layout format (src/layout.rs), restricted to mod blocks and row/column containers.
#[derive(Clone, Deserialize)]
pub struct Node {
    pub id: String,
    pub size: Option<Size>,
    pub when: Option<VisibleWhen>,
    pub resize: Option<Resize>,
    #[serde(flatten)]
    pub kind: Kind,
}

#[derive(Clone, Copy, Deserialize, PartialEq)]
pub struct Resize {
    pub min: f32,
    pub max: f32,
}

#[derive(Clone, Copy, PartialEq)]
pub struct PanelWidth {
    pub width: f32,
    pub collapsed: bool,
}

#[derive(Clone, Copy, Default, PartialEq, Serialize, Deserialize)]
pub struct SavedPanelWidth {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub width: Option<f32>,
    // The room grip restores a share in narrow windows. The wide layout
    // and settings explorer continue to use the exact pixel width.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reopen_percent: Option<u8>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub collapsed: Option<bool>,
}

impl SavedPanelWidth {
    pub fn resolve(self, default: f32, range: Resize) -> PanelWidth {
        PanelWidth {
            width: self.width.unwrap_or(default).clamp(range.min, range.max),
            collapsed: self.collapsed.unwrap_or(false),
        }
    }
}

#[derive(Clone, Copy, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub enum VisibleWhen {
    RoomDetails,
    Room,
    RoomConversation,
    MainRoom,
    MaximisedWidget,
    ChatTimeline,
}

#[derive(Clone, Copy, Deserialize)]
#[serde(untagged)]
pub enum Size {
    Content {
        content: ContentSize,
    },
    #[serde(rename_all = "camelCase")]
    SpaceRail {
        px: f32,
        expanded_rail_px: f32,
    },
    #[serde(rename_all = "camelCase")]
    TextScaled {
        em: f32,
        min_px: f32,
    },
    Px {
        px: f32,
    },
    Weight {
        weight: f32,
    },
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ContentSize {
    pub min_px: f32,
    pub max_px: f32,
}

#[derive(Clone, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase")]
pub enum Kind {
    Row { children: Vec<Node> },
    Column { children: Vec<Node> },
    Block { content: Content },
}

#[derive(Clone, Deserialize)]
pub struct Content {
    pub r#mod: String,
}

impl Node {
    pub fn room_list_size(&self) -> Option<(f32, Resize)> {
        let children = match &self.kind {
            Kind::Block { .. } => return None,
            Kind::Row { children } | Kind::Column { children } => children,
        };
        for child in children {
            if matches!(self.kind, Kind::Row { .. }) && child.id == "rooms"
                && child.when != Some(VisibleWhen::RoomDetails)
                && let (Some(Size::Px { px }), Some(range)) = (child.size, child.resize)
            {
                return Some((px, range));
            }
            if let Some(size) = child.room_list_size() {
                return Some(size);
            }
        }
        None
    }

    pub fn find_condition(&self, condition: VisibleWhen) -> Option<&str> {
        if self.when == Some(condition) {
            return Some(&self.id);
        }
        match &self.kind {
            Kind::Row { children } | Kind::Column { children } => {
                children.iter().find_map(|child| child.find_condition(condition))
            }
            Kind::Block { .. } => None,
        }
    }
    pub fn panels(
        &self,
        home: &Path,
        shipped: bool,
        found: &mut BTreeMap<String, PathBuf>,
    ) -> Result<()> {
        if let Some(Size::Content { content }) = self.size {
            ensure!(
                content.min_px >= 0. && content.max_px >= content.min_px,
                "invalid content size for {}",
                self.id
            );
        }
        if let Some(Size::TextScaled { em, min_px }) = self.size {
            ensure!(
                em > 0. && min_px >= 0.,
                "invalid text-scaled size for {}",
                self.id
            );
        }
        if let Some(Size::SpaceRail {
            px,
            expanded_rail_px,
        }) = self.size
        {
            ensure!(
                px > 0. && expanded_rail_px >= px,
                "invalid rail widths for {}",
                self.id
            );
        }
        if let Some(range) = self.resize {
            ensure!(
                matches!(self.size, Some(Size::Px { px }) if px >= range.min && px <= range.max)
                    && range.min > 0.0,
                "invalid resize range for {}",
                self.id
            );
        }
        match &self.kind {
            Kind::Row { children } | Kind::Column { children } => {
                for child in children {
                    child.panels(home, shipped, found)?;
                }
            }
            Kind::Block { content } => {
                let name = &content.r#mod;
                ensure!(
                    !name.is_empty()
                        && name
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_'),
                    "invalid mod name {name}"
                );
                let personal = home.join("mods").join(name);
                let path = if !shipped && personal.is_dir() {
                    personal
                } else {
                    home.join("shipped/mods").join(name)
                };
                ensure!(path.join("main.js").is_file(), "missing main.js for {name}");
                ensure!(
                    found.insert(self.id.clone(), path).is_none(),
                    "duplicate panel id {}",
                    self.id
                );
            }
        }
        Ok(())
    }
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Selection {
    #[serde(skip_serializing_if = "String::is_empty")]
    pub directory_server: String,
    pub room: String,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub pending_visits: Vec<String>,
    pub home: bool,
    pub space: String,
    #[serde(skip_serializing_if = "BTreeSet::is_empty")]
    pub space_tree_overrides: BTreeSet<Vec<String>>,
    pub widths: BTreeMap<String, SavedPanelWidth>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub room_panels: BTreeMap<String, SavedRoomPanel>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub global_panel: Option<crate::backend::panel_history::History>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct SavedRoomPanel {
    pub page: crate::backend::RoomPanel,
    pub open: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub thread: Option<matrix_sdk::ruma::OwnedEventId>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub widget: Option<matrix_sdk::ruma::OwnedEventId>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cards: Option<Vec<crate::backend::panel_history::Card>>,
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn content_sizing_rejects_negative_or_reversed_bounds() -> Result<()> {
        for (min, max, valid) in [
            (0, 320, true),
            (84, 320, true),
            (-1, 320, false),
            (320, 84, false),
        ] {
            let node: Node = serde_json::from_value(serde_json::json!({
                "id": "content",
                "type": "column",
                "size": {"content": {"minPx": min, "maxPx": max}},
                "children": [],
            }))?;
            let result = node.panels(Path::new("."), false, &mut BTreeMap::new());
            assert_eq!(result.is_ok(), valid, "content bounds {min}..{max}");
        }
        Ok(())
    }

    #[test]
    fn updating_shipped_files_preserves_personal_mod_and_layout() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let home = tmp.path();
        install(home)?;
        write_file(&home.join("mods/my-rooms/main.js"), b"personal")?;
        let layout = DEFAULT_LAYOUT.replace("\"mod\":\"rooms\"", "\"mod\":\"my-rooms\"");
        write_file(&home.join("layout.json"), layout.as_bytes())?;
        write_file(
            &home.join("shipped/mods/rooms/main.js"),
            b"previous release",
        )?;
        install(home)?;
        assert_eq!(fs::read_to_string(home.join("layout.json"))?, layout);
        let mut panels = BTreeMap::new();
        serde_json::from_str::<Node>(&layout)?.panels(home, false, &mut panels)?;
        assert_eq!(fs::read(panels["rooms"].join("main.js"))?, b"personal");
        Ok(())
    }
}

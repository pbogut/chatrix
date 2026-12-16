use crate::config::write_file;
use anyhow::{bail, ensure, Result};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use std::path::Path;
use unicode_segmentation::UnicodeSegmentation;

pub fn emoji_only(body: &str) -> bool {
    let is_separator = |c: char| c.is_whitespace() || matches!(c, '\u{200b}' | '\u{feff}');
    if body.is_ascii() {
        return false;
    }
    let joined: String = body.chars().filter(|&c| !is_separator(c)).collect();
    let is_emoji = |s: &str| emojis::get(s).is_some_and(|emoji| emoji.as_str() == s);
    !joined.is_empty()
        && joined.graphemes(true).all(|glyph| {
            is_emoji(glyph)
                || glyph
                    .chars()
                    .all(|c| ('\u{1f1e6}'..='\u{1f1ff}').contains(&c))
                || glyph
                    .strip_suffix('\u{fe0f}')
                    .is_some_and(|base| !base.ends_with('\u{fe0f}') && is_emoji(base))
        })
}

#[cfg(test)]
mod emoji_tests {
    use super::emoji_only;

    #[test]
    fn presentation_selectors_and_joined_sequences() {
        assert!(emoji_only("🌻\u{fe0f} 👩🏽‍🚀 ↔️ 🇦🇦"));
        assert!(emoji_only("👩🏽\u{200b}‍🚀"));
        assert!(!emoji_only("🌻\u{fe0e}"));
        assert!(!emoji_only("↔️\u{fe0f}"));
        assert!(!emoji_only("\u{200b}  "));
    }
}

pub fn avatar_fallback(id: &str, name: &str, dark: bool) -> serde_json::Value {
    // Element's Compound avatar hashes the UTF-16 code units of the Matrix ID.
    let index = (id.encode_utf16().map(u64::from).sum::<u64>() % 6) as usize;
    let (background, foreground) = if dark {
        [
            ("#002600", "#56c02c"),
            ("#001b4e", "#21bacd"),
            ("#37004e", "#d991de"),
            ("#22006a", "#ad9cfe"),
            ("#450018", "#fe84a2"),
            ("#470000", "#f6913d"),
        ]
    } else {
        [
            ("#e0f8d9", "#005f00"),
            ("#e3f5f8", "#00548c"),
            ("#faeefb", "#822198"),
            ("#f1efff", "#5d26cd"),
            ("#ffecf0", "#9f0850"),
            ("#ffefe4", "#9b2200"),
        ]
    }[index];
    let initial = name
        .strip_prefix(['@', '#', '+'])
        .unwrap_or(name)
        .graphemes(true)
        .next()
        .unwrap_or("")
        .to_uppercase();
    serde_json::json!({"initial":initial, "foreground":foreground, "background":background})
}

#[derive(Clone, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Theme {
    #[default]
    System,
    Light,
    Dark,
    #[serde(rename = "light-high-contrast")]
    HighContrast,
    #[serde(untagged)]
    Custom(String),
}

#[derive(Clone, Deserialize, Serialize)]
pub struct CustomTheme {
    pub name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    is_dark: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    colors: Option<BTreeMap<String, Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    compound: Option<BTreeMap<String, Value>>,
    #[serde(flatten)]
    extra: BTreeMap<String, Value>,
}

impl CustomTheme {
    pub fn parse_list(value: &str) -> Result<Option<Vec<Self>>> {
        if value.is_empty() {
            return Ok(None);
        }
        let themes: Vec<Self> = serde_json::from_str(value)?;
        let mut names = std::collections::BTreeSet::new();
        for theme in &themes {
            ensure!(
                !theme.name.trim().is_empty() && names.insert(&theme.name),
                "Choose a unique, nonempty name for each palette"
            );
            for map in [&theme.colors, &theme.compound].into_iter().flatten() {
                ensure!(
                    map.values().all(Value::is_string),
                    "Palette colors must be strings"
                );
            }
        }
        Ok(Some(themes))
    }

    fn apply(&self, palette: &mut Value) {
        let empty = BTreeMap::new();
        let compound = self.compound.as_ref().unwrap_or(&empty);
        let colors = self.colors.as_ref().unwrap_or(&empty);
        // Compound tokens take priority over the older Element color names.
        for (slot, legacy, token) in [
            (
                "background",
                "timeline-background-color",
                "--cpd-color-bg-canvas-default",
            ),
            (
                "panel",
                "roomlist-background-color",
                "--cpd-color-bg-canvas-default",
            ),
            ("rail", "sidebar-color", "--cpd-color-bg-canvas-default"),
            (
                "railTile",
                "roomlist-highlights-color",
                "--cpd-color-alpha-gray-300",
            ),
            ("text", "timeline-text-color", "--cpd-color-text-primary"),
            ("link", "link-color", "--cpd-color-text-link-external"),
            (
                "muted",
                "timeline-text-secondary-color",
                "--cpd-color-text-secondary",
            ),
            (
                "listText",
                "roomlist-text-color",
                "--cpd-color-text-primary",
            ),
            (
                "listMuted",
                "roomlist-text-secondary-color",
                "--cpd-color-text-secondary",
            ),
            (
                "border",
                "roomlist-separator-color",
                "--cpd-color-border-disabled",
            ),
            (
                "panelDivider",
                "roomlist-separator-color",
                "--cpd-color-gray-400",
            ),
            (
                "rowDivider",
                "roomlist-separator-color",
                "--cpd-color-gray-300",
            ),
            (
                "buttonBorder",
                "roomlist-separator-color",
                "--cpd-color-border-interactive-secondary",
            ),
            (
                "selected",
                "roomlist-highlights-color",
                "--cpd-color-bg-subtle-secondary",
            ),
            (
                "field",
                "timeline-highlights-color",
                "--cpd-color-bg-subtle-primary",
            ),
            (
                "eventCard",
                "timeline-highlights-color",
                "--cpd-color-bg-subtle-secondary",
            ),
            (
                "widgetBar",
                "roomlist-background-color",
                "--cpd-color-bg-subtle-secondary",
            ),
            (
                "widgetIcon",
                "roomlist-text-secondary-color",
                "--cpd-color-icon-secondary",
            ),
            ("accent", "accent-color", "--cpd-color-text-action-accent"),
            (
                "readMarker",
                "accent-color",
                "--cpd-color-icon-accent-tertiary",
            ),
            ("brand", "accent-color", "--cpd-color-text-action-accent"),
            ("infoIcon", "link-color", "--cpd-color-icon-info-primary"),
            (
                "infoBadge",
                "roomlist-highlights-color",
                "--cpd-color-bg-badge-info",
            ),
            ("infoText", "link-color", "--cpd-color-text-badge-info"),
            (
                "successBadge",
                "roomlist-highlights-color",
                "--cpd-color-bg-badge-accent",
            ),
            (
                "successText",
                "accent-color",
                "--cpd-color-text-badge-accent",
            ),
            (
                "criticalBadge",
                "roomlist-highlights-color",
                "--cpd-color-bg-badge-critical",
            ),
            (
                "criticalText",
                "warning-color",
                "--cpd-color-text-critical-primary",
            ),
            (
                "onlineIcon",
                "accent-color",
                "--cpd-color-icon-accent-primary",
            ),
            (
                "awayIcon",
                "roomlist-text-secondary-color",
                "--cpd-color-icon-quaternary",
            ),
            (
                "secondaryIcon",
                "roomlist-text-secondary-color",
                "--cpd-color-icon-tertiary",
            ),
            (
                "activeMembers",
                "roomlist-highlights-color",
                "--cpd-color-bg-success-subtle",
            ),
            (
                "verifiedIcon",
                "accent-color",
                "--cpd-color-icon-success-primary",
            ),
            (
                "untrustedIcon",
                "warning-color",
                "--cpd-color-icon-critical-primary",
            ),
            (
                "activityDot",
                "roomlist-text-color",
                "--cpd-color-icon-primary",
            ),
            (
                "notificationBadge",
                "roomlist-text-secondary-color",
                "--cpd-color-icon-secondary",
            ),
            (
                "highlightBadge",
                "warning-color",
                "--cpd-color-icon-critical-primary",
            ),
            (
                "button",
                "primary-color",
                "--cpd-color-bg-action-primary-rest",
            ),
        ] {
            let color = compound
                .get(token)
                .and_then(Value::as_str)
                .and_then(|v| {
                    v.strip_prefix("var(")
                        .and_then(|s| s.strip_suffix(')'))
                        .map_or(Some(v), |key| compound.get(key.trim())?.as_str())
                })
                .filter(|v| is_hex(v))
                .or_else(|| colors.get(legacy)?.as_str().filter(|v| is_hex(v)));
            if let Some(color) = color {
                palette[slot] = color.into();
            }
        }
        if let Some(color) = colors
            .get("timeline-highlights-color")
            .and_then(Value::as_str)
            .filter(|v| is_hex(v))
        {
            palette["messageHighlight"] = color.into();
        }
    }
}

fn is_hex(value: &str) -> bool {
    value.strip_prefix('#').is_some_and(|hex| {
        matches!(hex.len(), 3 | 6 | 8) && hex.bytes().all(|c| c.is_ascii_hexdigit())
    })
}

impl Theme {
    fn custom<'a>(&self, themes: &'a [CustomTheme]) -> Option<&'a CustomTheme> {
        let Self::Custom(id) = self else { return None };
        let name = id.strip_prefix("custom-")?;
        themes.iter().find(|theme| theme.name == name)
    }
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(default, rename_all = "camelCase")]
pub struct Appearance {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub spellcheck: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub spellcheck_languages: Option<Vec<String>>,
    #[serde(skip_serializing_if = "std::collections::BTreeSet::is_empty")]
    pub spelling_dictionary: std::collections::BTreeSet<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub user_timezone: Option<String>,
    #[serde(
        rename = "alwaysShowTimestamps",
        skip_serializing_if = "Option::is_none"
    )]
    pub timestamps: Option<bool>,
    #[serde(
        rename = "showTwelveHourTimestamps",
        skip_serializing_if = "Option::is_none"
    )]
    pub twelve_hour: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub user_timezone_publish: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    timezone_removal_pending: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub autocomplete_delay: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub read_marker_in_view_threshold_ms: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub read_marker_out_of_view_threshold_ms: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub developer_mode: Option<bool>,
    #[serde(
        rename = "enableWidgetScreenshots",
        skip_serializing_if = "Option::is_none"
    )]
    pub widget_screenshots: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub show_hidden_events_in_timeline: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub low_bandwidth: Option<bool>,
    #[serde(rename = "analyticsOptIn", skip_serializing_if = "Option::is_none")]
    pub legacy_analytics: Option<bool>,
    #[serde(
        rename = "promptBeforeInviteUnknownUsers",
        skip_serializing_if = "Option::is_none"
    )]
    pub prompt_before_invite: Option<bool>,
    #[serde(
        rename = "RoomList.backgroundImage",
        skip_serializing_if = "Option::is_none"
    )]
    background_image: Option<matrix_sdk::ruma::OwnedMxcUri>,
    pub timeline: crate::preferences::TimelineVisibility,
    #[serde(skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub room_timelines: std::collections::BTreeMap<String, crate::preferences::TimelineVisibility>,
    #[serde(rename = "theme", skip_serializing)]
    legacy_theme: Theme,
    #[serde(rename = "preferredTheme", skip_serializing_if = "Option::is_none")]
    pub theme: Option<Theme>,
    #[serde(rename = "custom_themes", skip_serializing_if = "Option::is_none")]
    custom_themes: Option<Vec<CustomTheme>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub match_system_theme: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub compact: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub font_delta: Option<i8>,
    #[serde(rename = "font", skip_serializing)]
    legacy_font: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub system_font: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub use_system_font: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub use_bundled_emoji_font: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub layout: Option<crate::preferences::MessageLayout>,
    #[serde(rename = "Images.size", skip_serializing_if = "Option::is_none")]
    pub image_size: Option<crate::preferences::ImageSize>,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub irc_display_name_widths: BTreeMap<String, u16>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message_previews: Option<bool>,
    #[serde(rename = "urlPreviewsEnabled", skip_serializing_if = "Option::is_none")]
    pub url_previews: Option<bool>,
    #[serde(
        rename = "urlPreviewsEnabled_e2ee",
        skip_serializing_if = "Option::is_none"
    )]
    pub encrypted_url_previews: Option<bool>,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub room_url_previews: BTreeMap<String, bool>,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub allowed_widgets: BTreeMap<String, crate::preferences::SettingFlags>,
    #[serde(skip_serializing_if = "std::collections::BTreeSet::is_empty")]
    pub hidden_link_previews: std::collections::BTreeSet<String>,
    #[serde(
        rename = "MessageComposerInput.showPollsButton",
        skip_serializing_if = "Option::is_none"
    )]
    pub show_polls_button: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.showStickersButton",
        skip_serializing_if = "Option::is_none"
    )]
    pub show_stickers_button: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.useMarkdown",
        skip_serializing_if = "Option::is_none"
    )]
    pub markdown: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.dontSuggestEmoji",
        skip_serializing_if = "Option::is_none"
    )]
    pub dont_suggest_emoji: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.autoReplaceEmoji",
        skip_serializing_if = "Option::is_none"
    )]
    pub auto_replace_emoji: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.ctrlEnterToSend",
        skip_serializing_if = "Option::is_none"
    )]
    pub ctrl_enter_to_send: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.surroundWith",
        skip_serializing_if = "Option::is_none"
    )]
    pub surround_with: Option<bool>,
    #[serde(
        rename = "MessageComposerInput.insertTrailingColon",
        skip_serializing_if = "Option::is_none"
    )]
    pub insert_trailing_colon: Option<bool>,
    #[serde(
        rename = "scrollToBottomOnMessageSent",
        skip_serializing_if = "Option::is_none"
    )]
    pub scroll_to_bottom_on_send: Option<bool>,
    #[serde(
        rename = "showCodeLineNumbers",
        skip_serializing_if = "Option::is_none"
    )]
    pub show_code_line_numbers: Option<bool>,
    #[serde(rename = "autoplayGifs", skip_serializing_if = "Option::is_none")]
    pub autoplay_gifs: Option<bool>,
    #[serde(rename = "autoplayVideo", skip_serializing_if = "Option::is_none")]
    pub autoplay_video: Option<bool>,
    #[serde(
        rename = "TextualBody.disableBigEmoji",
        skip_serializing_if = "Option::is_none"
    )]
    pub disable_big_emoji: Option<bool>,
    #[serde(
        rename = "dontSendTypingNotifications",
        skip_serializing_if = "Option::is_none"
    )]
    pub dont_send_typing: Option<bool>,
    #[serde(
        rename = "showTypingNotifications",
        skip_serializing_if = "Option::is_none"
    )]
    pub show_typing: Option<bool>,
    #[serde(rename = "sendReadReceipts", skip_serializing_if = "Option::is_none")]
    pub send_receipts: Option<bool>,
    #[serde(rename = "ctrlFForSearch", skip_serializing_if = "Option::is_none")]
    pub ctrl_f_for_search: Option<bool>,
    #[serde(
        rename = "SpotlightSearch.showNsfwPublicRooms",
        skip_serializing_if = "Option::is_none"
    )]
    pub show_nsfw_public_rooms: Option<bool>,
    #[serde(
        rename = "Pill.shouldHidePillAvatar",
        skip_serializing_if = "Option::is_none"
    )]
    pub hide_mention_avatars: Option<bool>,
    #[serde(
        rename = "useOnlyCurrentProfiles",
        skip_serializing_if = "Option::is_none"
    )]
    pub current_profiles: Option<bool>,
    #[serde(
        rename = "expandCodeByDefault",
        skip_serializing_if = "Option::is_none"
    )]
    pub expand_code_by_default: Option<bool>,
    #[serde(
        rename = "enableSyntaxHighlightLanguageDetection",
        skip_serializing_if = "Option::is_none"
    )]
    pub detect_code_language: Option<bool>,
    #[serde(
        rename = "RoomList.preferredSorting",
        skip_serializing_if = "Option::is_none"
    )]
    pub room_list_sort: Option<RoomListSort>,
    #[serde(
        rename = "RoomList.showSections",
        skip_serializing_if = "Option::is_none"
    )]
    pub show_sections: Option<bool>,
    #[serde(flatten)]
    pub room_sections: crate::sections::Settings,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub breadcrumbs: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub use_custom_font_size: Option<bool>,
    #[serde(
        rename = "Spaces.allRoomsInHome",
        skip_serializing_if = "Option::is_none"
    )]
    pub all_rooms_in_home: Option<bool>,
    #[serde(
        rename = "Spaces.enabledMetaSpaces",
        skip_serializing_if = "Option::is_none"
    )]
    pub meta_spaces: Option<crate::preferences::SettingFlags>,
    #[serde(
        rename = "releaseAnnouncementData",
        skip_serializing_if = "Option::is_none"
    )]
    pub announcements: Option<crate::preferences::SettingFlags>,
    #[serde(
        rename = "feature_bridge_state",
        skip_serializing_if = "Option::is_none"
    )]
    pub bridge_state: Option<bool>,
    #[serde(rename = "feature_mjolnir", skip_serializing_if = "Option::is_none")]
    pub mjolnir: Option<bool>,
    #[serde(rename = "feature_hidebold", skip_serializing_if = "Option::is_none")]
    pub hide_bold: Option<bool>,
    #[serde(
        rename = "Notifications.tac_only_notifications",
        skip_serializing_if = "Option::is_none"
    )]
    pub thread_notifications_only: Option<bool>,
}

#[derive(Clone, Copy, Default, Deserialize, Serialize)]
pub enum RoomListSort {
    #[default]
    Recency,
    Alphabetic,
    Unread,
}

#[cfg(test)]
mod migration_tests {
    use super::*;

    #[test]
    fn timezone_removal_survives_restart_but_does_not_repeat_after_confirmation() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let path = dir.path();
        std::fs::write(
            path.join("appearance.json"),
            r#"{"userTimezonePublish":false}"#,
        )?;
        assert!(Appearance::load(path)?.removing_timezone());
        Appearance::confirm_timezone_removal(path)?;
        let off = Appearance::load(path)?;
        assert_eq!(off.user_timezone_publish, Some(false));
        assert!(!off.removing_timezone());

        Appearance::change(path, "userTimezonePublish", "true")?;
        Appearance::change(path, "userTimezonePublish", "")?;
        let reset = Appearance::load(path)?;
        assert_eq!(reset.user_timezone_publish, None);
        assert!(reset.removing_timezone());
        Appearance::confirm_timezone_removal(path)?;
        assert!(!Appearance::load(path)?.removing_timezone());
        Ok(())
    }

    #[test]
    fn resetting_switches_after_upgrade_keeps_the_remembered_theme_and_font() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let path = dir.path();
        std::fs::write(
            path.join("appearance.json"),
            r#"{"theme":"dark","font":"DejaVu Sans Mono","fontDelta":2,"compact":true}"#,
        )?;
        let old = Appearance::load(path)?;
        assert!(!old.follows_system());
        assert_eq!(old.font_family(), "DejaVu Sans Mono");

        Appearance::change(path, "use_system_theme", "")?;
        Appearance::change(path, "useSystemFont", "")?;
        let reset = Appearance::load(path)?;
        assert!(reset.follows_system());
        assert_eq!(reset.font_family(), "Noto Sans");
        assert_eq!(reset.font_delta, Some(2));
        assert_eq!(reset.compact, Some(true));

        Appearance::change(path, "use_system_theme", "false")?;
        Appearance::change(path, "useSystemFont", "true")?;
        let restored = Appearance::load(path)?;
        assert!(restored.theme == Some(Theme::Dark));
        assert_eq!(restored.font_family(), "DejaVu Sans Mono");
        Ok(())
    }
}

impl Appearance {
    pub fn low_bandwidth(&self, defaults: &crate::config::SettingDefaults) -> bool {
        self.low_bandwidth
            .or(defaults.low_bandwidth)
            .unwrap_or(false)
    }

    pub(crate) fn scoped_settings(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
        private_receipts_supported: Option<bool>,
    ) -> serde_json::Value {
        let mut settings = serde_json::Map::new();
        for (key, device, synced, config, default) in [
            (
                "Spaces.enabledMetaSpaces",
                &self.meta_spaces,
                &account.meta_spaces,
                &defaults.meta_spaces,
                crate::preferences::default_meta_spaces(),
            ),
            (
                "releaseAnnouncementData",
                &self.announcements,
                &account.announcements,
                &defaults.announcements,
                Default::default(),
            ),
        ] {
            let inherited = synced.as_ref().or(config.as_ref()).unwrap_or(&default);
            settings.insert(key.into(), serde_json::json!({
                "type":"booleanMap", "scopes":["device", "account", "config"], "default":default,
                "config":config, "account":synced, "device":device,
                "accountEffective":inherited, "effective":device.as_ref().unwrap_or(inherited),
            }));
        }
        settings.insert(
            "RoomList.backgroundImage".into(),
            serde_json::json!({
                "type":"string", "scopes":["device","account","config"], "default":null,
                "device":self.background_image, "account":account.background_image,
                "config":defaults.background_image,
                "effective":self.background_image.as_ref().or(account.background_image.as_ref())
                    .or(defaults.background_image.as_ref()),
            }),
        );
        let mut choices = vec![
            "light".to_owned(),
            "dark".to_owned(),
            "light-high-contrast".to_owned(),
        ];
        let themes = self.themes(account, defaults);
        settings.insert(
            "custom_themes".into(),
            serde_json::json!({
                "type":"palettes", "scopes":["device","account","config"], "default":[],
                "device":self.custom_themes, "account":account.custom_themes,
                "config":defaults.custom_themes, "effective":themes,
            }),
        );
        choices.extend(themes.iter().map(|theme| format!("custom-{}", theme.name)));
        settings.insert(
            "theme".into(),
            serde_json::json!({
                "type":"enum", "choices":choices, "default":"light",
                "scopes":["device","account","config"], "device":self.theme,
                "account":account.theme, "config":defaults.theme,
                "effective":self.selected_theme(account, defaults),
            }),
        );
        settings.insert(
            "use_system_theme".into(),
            serde_json::json!({
                "type":"boolean", "scopes":["device"], "default":true,
                "device":self.match_system_theme, "effective":self.follows_system(),
            }),
        );
        let locked = defaults.advanced_settings == Some(false);
        let reason = "Advanced settings are disabled by this deployment.";
        for (key, device, default) in [
            ("useSystemFont", self.use_system_font, false),
            ("useBundledEmojiFont", self.use_bundled_emoji_font, true),
        ] {
            settings.insert(
                key.into(),
                serde_json::json!({
                    "type":"boolean", "scopes":["device"], "default":default,
                    "device":device, "effective":device.unwrap_or(default),
                    "locked":locked, "lockReason":reason,
                }),
            );
        }
        settings.insert("systemFont".into(), serde_json::json!({
            "type":"string", "scopes":["device"], "default":"",
            "device":self.system_font, "effective":self.system_font.as_deref().unwrap_or_default(),
            "locked":locked, "lockReason":reason,
        }));
        settings.insert("fontSizeDelta".into(), serde_json::json!({
            "type":"integer", "minimum":-7, "maximum":20, "default":0,
            "scopes":["device"], "device":self.font_delta, "effective":self.font_delta.unwrap_or(0),
        }));
        let layout = account.layout.or(defaults.layout).unwrap_or_default();
        let modern = self.layout.unwrap_or(layout) == crate::preferences::MessageLayout::Group;
        settings.insert(
            "useCompactLayout".into(),
            serde_json::json!({
                "type":"boolean", "scopes":["device"], "default":false,
                "device":self.compact, "effective":modern && self.compact.unwrap_or(false),
                "locked":!modern, "lockReason":"Compact layout requires the Modern message layout.",
            }),
        );
        let images = account
            .image_size
            .or(defaults.image_size)
            .unwrap_or_default();
        settings.insert(
            "layout".into(),
            serde_json::json!({
                "type":"enum", "choices":["group","bubble","irc"], "default":"group",
                "scopes":["device","account","config"], "device":self.layout,
                "account":account.layout, "config":defaults.layout, "accountEffective":layout,
                "effective":self.layout.unwrap_or(layout),
            }),
        );
        settings.insert("Images.size".into(), serde_json::json!({
            "type":"enum", "choices":["normal","large"], "default":"normal",
            "scopes":["device","account","config"], "device":self.image_size,
            "account":account.image_size, "config":defaults.image_size, "accountEffective":images,
            "effective":self.image_size.unwrap_or(images),
        }));
        for (key, device, account, config, default, locked) in [
            (
                "alwaysShowTimestamps",
                self.timestamps,
                account.timestamps,
                defaults.timestamps,
                false,
                false,
            ),
            (
                "showTwelveHourTimestamps",
                self.twelve_hour,
                account.twelve_hour,
                defaults.twelve_hour,
                false,
                false,
            ),
            (
                "MessageComposerInput.showPollsButton",
                self.show_polls_button,
                account.show_polls_button,
                defaults.show_polls_button,
                true,
                false,
            ),
            (
                "MessageComposerInput.showStickersButton",
                self.show_stickers_button,
                account.show_stickers_button,
                defaults.show_stickers_button,
                true,
                defaults.widgets == Some(false),
            ),
            (
                "MessageComposerInput.useMarkdown",
                self.markdown,
                account.markdown,
                defaults.markdown,
                true,
                false,
            ),
            (
                "MessageComposerInput.suggestEmoji",
                self.dont_suggest_emoji.map(|v| !v),
                account.dont_suggest_emoji.map(|v| !v),
                defaults.dont_suggest_emoji.map(|v| !v),
                true,
                false,
            ),
            (
                "MessageComposerInput.autoReplaceEmoji",
                self.auto_replace_emoji,
                account.auto_replace_emoji,
                defaults.auto_replace_emoji,
                false,
                false,
            ),
            (
                "MessageComposerInput.ctrlEnterToSend",
                self.ctrl_enter_to_send,
                account.ctrl_enter_to_send,
                defaults.ctrl_enter_to_send,
                false,
                false,
            ),
            (
                "MessageComposerInput.surroundWith",
                self.surround_with,
                account.surround_with,
                defaults.surround_with,
                false,
                false,
            ),
            (
                "MessageComposerInput.insertTrailingColon",
                self.insert_trailing_colon,
                account.insert_trailing_colon,
                defaults.insert_trailing_colon,
                true,
                false,
            ),
            (
                "scrollToBottomOnMessageSent",
                self.scroll_to_bottom_on_send,
                account.scroll_to_bottom_on_send,
                defaults.scroll_to_bottom_on_send,
                true,
                false,
            ),
            (
                "autoplayGifs",
                self.autoplay_gifs,
                account.autoplay_gifs,
                defaults.autoplay_gifs,
                false,
                false,
            ),
            (
                "autoplayVideo",
                self.autoplay_video,
                account.autoplay_video,
                defaults.autoplay_video,
                false,
                false,
            ),
            (
                "enableWidgetScreenshots",
                self.widget_screenshots,
                account.widget_screenshots,
                defaults.widget_screenshots,
                false,
                defaults.widgets == Some(false),
            ),
            (
                "developerMode",
                self.developer_mode,
                account.developer_mode,
                defaults.developer_mode,
                false,
                false,
            ),
            (
                "Spaces.allRoomsInHome",
                self.all_rooms_in_home,
                (!account.sidebar.all_rooms_in_home_inherited)
                    .then_some(account.sidebar.all_rooms_in_home),
                defaults.all_rooms_in_home,
                false,
                false,
            ),
            (
                "RoomList.showSections",
                self.show_sections,
                account.show_sections,
                defaults.show_sections,
                true,
                false,
            ),
            (
                "breadcrumbs",
                self.breadcrumbs,
                account.breadcrumbs,
                defaults.breadcrumbs,
                true,
                false,
            ),
            (
                "useCustomFontSize",
                self.use_custom_font_size,
                account.use_custom_font_size,
                defaults.use_custom_font_size,
                false,
                false,
            ),
            (
                "promptBeforeInviteUnknownUsers",
                self.prompt_before_invite,
                account.prompt_before_invite,
                defaults.prompt_before_invite,
                true,
                false,
            ),
            (
                "SpotlightSearch.showNsfwPublicRooms",
                self.show_nsfw_public_rooms,
                account.show_nsfw_public_rooms,
                defaults.show_nsfw_public_rooms,
                false,
                false,
            ),
            (
                "ctrlFForSearch",
                self.ctrl_f_for_search,
                account.ctrl_f_for_search,
                defaults.ctrl_f_for_search,
                false,
                false,
            ),
            (
                "sendTypingNotifications",
                self.dont_send_typing.map(|v| !v),
                account.dont_send_typing.map(|v| !v),
                defaults.dont_send_typing.map(|v| !v),
                true,
                false,
            ),
            (
                "showTypingNotifications",
                self.show_typing,
                account.show_typing,
                defaults.show_typing,
                true,
                false,
            ),
            (
                "TextualBody.enableBigEmoji",
                self.disable_big_emoji.map(|v| !v),
                account.disable_big_emoji.map(|v| !v),
                defaults.disable_big_emoji.map(|v| !v),
                true,
                false,
            ),
            (
                "Pill.shouldShowPillAvatar",
                self.hide_mention_avatars.map(|v| !v),
                account.hide_mention_avatars.map(|v| !v),
                defaults.hide_mention_avatars.map(|v| !v),
                true,
                false,
            ),
            (
                "useOnlyCurrentProfiles",
                self.current_profiles,
                account.current_profiles,
                defaults.current_profiles,
                true,
                false,
            ),
            (
                "showCodeLineNumbers",
                self.show_code_line_numbers,
                account.show_code_line_numbers,
                defaults.show_code_line_numbers,
                true,
                false,
            ),
            (
                "expandCodeByDefault",
                self.expand_code_by_default,
                account.expand_code_by_default,
                defaults.expand_code_by_default,
                false,
                false,
            ),
            (
                "enableSyntaxHighlightLanguageDetection",
                self.detect_code_language,
                account.detect_code_language,
                defaults.detect_code_language,
                false,
                false,
            ),
        ] {
            settings.insert(
                key.into(),
                serde_json::json!({
                    "type":"boolean", "scopes":["device", "account", "config"],
                    "device":device, "account":account, "config":config, "default":default, "locked":locked,
                    "accountEffective":!locked && account.or(config).unwrap_or(default),
                    "effective":!locked && device.or(account).or(config).unwrap_or(default),
                }),
            );
        }
        let account_receipts = account
            .send_receipts
            .or(defaults.send_receipts)
            .unwrap_or(true);
        settings.insert("sendReadReceipts".into(), serde_json::json!({
            "type":"boolean", "scopes":["device", "account", "config"], "default":true,
            "device":self.send_receipts, "account":account.send_receipts, "config":defaults.send_receipts,
            "locked":private_receipts_supported != Some(true), "accountEffective":account_receipts,
            "effective":self.send_public_receipts(account, defaults, private_receipts_supported),
        }));
        settings.insert(
            "showHiddenEventsInTimeline".into(),
            serde_json::json!({
                "type":"boolean", "scopes":["device"], "default":false,
                "device":self.show_hidden_events_in_timeline,
                "effective":self.show_hidden_events_in_timeline.unwrap_or(false),
            }),
        );
        for (key, device, config, default) in [
            (
                "lowBandwidth",
                self.low_bandwidth,
                defaults.low_bandwidth,
                false,
            ),
            (
                "RoomList.showMessagePreview",
                self.message_previews,
                defaults.message_previews,
                false,
            ),
            (
                "Notifications.tac_only_notifications",
                self.thread_notifications_only,
                defaults.thread_notifications_only,
                true,
            ),
        ] {
            settings.insert(
                key.into(),
                serde_json::json!({
                    "type":"boolean", "scopes":["device", "config"], "default":default,
                    "device":device, "config":config, "effective":device.or(config).unwrap_or(default),
                }),
            );
        }
        // Element declares both defaults false, but resolves showbold by
        // inverting the stored key even when it falls back to its default.
        let show = self.show_room_activity(defaults);
        for (key, device, config, effective) in [
            (
                "feature_hidebold",
                self.hide_bold,
                defaults.hide_bold,
                !show,
            ),
            (
                "Notifications.showbold",
                self.hide_bold.map(|hidden| !hidden),
                defaults.room_activity(),
                show,
            ),
        ] {
            settings.insert(
                key.into(),
                serde_json::json!({
                    "type":"boolean", "scopes":["device", "config"], "default":false,
                    "device":device, "config":config, "effective":effective,
                }),
            );
        }
        settings.insert(
            "RoomList.preferredSorting".into(),
            serde_json::json!({
                "type":"enum", "scopes":["device"], "default":RoomListSort::default(),
                "choices":[RoomListSort::Recency, RoomListSort::Unread, RoomListSort::Alphabetic],
                "device":self.room_list_sort, "effective":self.room_list_sort.unwrap_or_default(),
            }),
        );
        for (key, device, config, default) in [
            (
                "autocompleteDelay",
                self.autocomplete_delay,
                defaults.autocomplete_delay,
                200,
            ),
            (
                "readMarkerInViewThresholdMs",
                self.read_marker_in_view_threshold_ms,
                defaults.read_marker_in_view_threshold_ms,
                3000,
            ),
            (
                "readMarkerOutOfViewThresholdMs",
                self.read_marker_out_of_view_threshold_ms,
                defaults.read_marker_out_of_view_threshold_ms,
                30000,
            ),
        ] {
            settings.insert(key.into(), serde_json::json!({
                "type":"integer", "minimum":0, "maximum":u32::MAX, "scopes":["device", "config"],
                "device":device, "config":config, "default":default,
                "effective":device.or(config).unwrap_or(default),
            }));
        }
        settings.into()
    }

    pub fn spelling_languages(&self) -> Vec<String> {
        self.spellcheck_languages
            .clone()
            .unwrap_or_else(crate::spelling::default_languages)
    }
    pub fn current_profiles(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.current_profiles
            .or(account.current_profiles)
            .or(defaults.current_profiles)
            .unwrap_or(true)
    }
    pub fn autoplay_video(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.autoplay_video
            .or(account.autoplay_video)
            .or(defaults.autoplay_video)
            .unwrap_or(false)
    }
    pub fn timezone(&self) -> Option<chrono_tz::Tz> {
        self.user_timezone.as_deref()?.parse().ok()
    }

    pub fn removing_timezone(&self) -> bool {
        // Old stores only kept false while waiting for profile deletion.
        self.timezone_removal_pending
            .unwrap_or(self.user_timezone_publish == Some(false))
    }

    pub fn confirm_timezone_removal(directory: &Path) -> Result<Self> {
        let mut next = Self::load(directory)?;
        next.timezone_removal_pending = next.user_timezone_publish.map(|_| false);
        next.save(directory)
    }

    pub fn send_public_receipts(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
        private_receipts_supported: Option<bool>,
    ) -> bool {
        private_receipts_supported == Some(false)
            || self
                .send_receipts
                .or(account.send_receipts)
                .or(defaults.send_receipts)
                .unwrap_or(true)
    }

    pub fn ctrl_f_for_search(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.ctrl_f_for_search
            .or(account.ctrl_f_for_search)
            .or(defaults.ctrl_f_for_search)
            .unwrap_or(false)
    }

    pub fn developer_mode(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.developer_mode
            .or(account.developer_mode)
            .or(defaults.developer_mode)
            .unwrap_or(false)
    }

    pub fn twelve_hour(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.twelve_hour
            .or(account.twelve_hour)
            .or(defaults.twelve_hour)
            .unwrap_or(false)
    }

    pub fn insert_trailing_colon(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.insert_trailing_colon
            .or(account.insert_trailing_colon)
            .or(defaults.insert_trailing_colon)
            .unwrap_or(true)
    }

    pub fn scroll_to_bottom_on_send(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        self.scroll_to_bottom_on_send
            .or(account.scroll_to_bottom_on_send)
            .or(defaults.scroll_to_bottom_on_send)
            .unwrap_or(true)
    }

    fn palette(theme: &Theme, themes: &[CustomTheme], system_dark: bool) -> (bool, Value) {
        let custom = theme.custom(themes);
        let dark = matches!(theme, Theme::Dark)
            || (*theme == Theme::System && system_dark)
            || custom.is_some_and(|t| t.is_dark == Some(true));
        let mut colors = if dark {
            serde_json::json!({"background":"#101317","panel":"#101317","text":"#ecedef",
                "muted":"#808994","border":"#383c42","field":"#202329","selected":"#26282d",
                "panelDivider":"#26282d","rowDivider":"#1d1f24","buttonBorder":"#3c3f44",
                "accent":"#66dbc2","button":"#215c50","buttonText":"#ffffff",
                "infoBadge":"#001e6f","infoText":"#7aacf4","successBadge":"#002e1b","successText":"#1fc090",
                "criticalBadge":"#470000","criticalText":"#fd3e3c"})
        } else if *theme == Theme::HighContrast {
            serde_json::json!({"background":"#ffffff","panel":"#f7f9fa","text":"#1a1c21",
                "muted":"#474a51","border":"#6c737e","field":"#f0f2f5","selected":"#d7dce3",
                "panelDivider":"#6c737e","rowDivider":"#6c737e","buttonBorder":"#6c737e",
                "accent":"#00553d","button":"#1a1c21","buttonText":"#ffffff",
                "infoBadge":"#c8ddfd","infoText":"#043088","successBadge":"#afe8ce","successText":"#00402b",
                "criticalBadge":"#ffdfda","criticalText":"#99001a"})
        } else {
            serde_json::json!({"background":"#ffffff","panel":"#ffffff","text":"#17191c",
                "muted":"#656d77","border":"#d3d7db","field":"#eef0f2","selected":"#e1e6ec",
                "panelDivider":"#e1e6ec","rowDivider":"#f0f2f5","buttonBorder":"#bdc4cc",
                "accent":"#007660","button":"#006b56","buttonText":"#ffffff",
                "infoBadge":"#d8e7fe","infoText":"#064ab1","successBadge":"#c6eedb","successText":"#005c45",
                "criticalBadge":"#ffefec","criticalText":"#d51928"})
        };
        colors["rail"] = colors["panel"].clone();
        colors["railTile"] = if dark {
            "#1d1e23"
        } else if *theme == Theme::HighContrast {
            "#e1e6ec"
        } else {
            "#f0f2f5"
        }
        .into();
        colors["link"] = if dark { "#7aacf4" } else { "#064ab1" }.into();
        colors["infoIcon"] = if *theme == Theme::HighContrast {
            "#043088".into()
        } else {
            colors["link"].clone()
        };
        colors["readMarker"] = if dark {
            "#007a62"
        } else if *theme == Theme::HighContrast {
            "#008268"
        } else {
            "#009b78"
        }
        .into();
        colors["eventCard"] = if dark { "#1d1f24" } else { "#f0f2f5" }.into();
        let (bar, icon) = if dark {
            ("#1d1f24", "#91a1c0")
        } else if *theme == Theme::HighContrast {
            ("#f0f2f5", "#474a51")
        } else {
            ("#f2f5f8", "#61708b")
        };
        colors["widgetBar"] = bar.into();
        colors["widgetIcon"] = icon.into();
        colors["reaction"] = if dark {
            "#181a1f"
        } else if *theme == Theme::HighContrast {
            "#f0f2f5"
        } else {
            "#f7f9fa"
        }
        .into();
        colors["ownReaction"] = if dark {
            "#002513"
        } else if *theme == Theme::HighContrast {
            "#c6eedb"
        } else {
            "#e3f7ed"
        }
        .into();
        colors["messageHighlight"] = if dark { "#25271f" } else { "#fff8e0" }.into();
        colors["critical"] = if dark { "#ff5b65" } else { "#bd0713" }.into();
        // Element gives counters a light palette even on a dark rail. Activity dots follow the theme.
        colors["notificationBadge"] = "#656d77".into();
        colors["highlightBadge"] = "#d51928".into();
        colors["activityDot"] = if dark {
            "#ebeef2"
        } else if *theme == Theme::HighContrast {
            "#1a1c21"
        } else {
            "#1b1d22"
        }
        .into();
        colors["brand"] = if dark {
            "#129a78".into()
        } else if *theme == Theme::HighContrast {
            colors["accent"].clone()
        } else {
            "#007a61".into()
        };
        colors["listText"] = colors["text"].clone();
        colors["verifiedIcon"] = colors["brand"].clone();
        colors["onlineIcon"] = colors["brand"].clone();
        let (away, secondary) = if dark {
            ("#4a4f55", "#656c76")
        } else if *theme == Theme::HighContrast {
            ("#878f9b", "#6c737e")
        } else {
            ("#a6adb7", "#818a95")
        };
        colors["awayIcon"] = away.into();
        colors["secondaryIcon"] = secondary.into();
        colors["activeMembers"] = if dark {
            "#001f0e"
        } else if *theme == Theme::HighContrast {
            "#e3f7ed"
        } else {
            "#f1fbf6"
        }
        .into();
        colors["untrustedIcon"] = if dark {
            "#fd3e3c"
        } else if *theme == Theme::HighContrast {
            "#99001a"
        } else {
            "#d51928"
        }
        .into();
        colors["listMuted"] = colors["muted"].clone();
        if let Some(custom) = custom {
            custom.apply(&mut colors);
        }
        (dark, colors)
    }

    pub fn apply_native_palette(
        &self,
        system_dark: bool,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
        cx: &mut gpui::App,
    ) {
        let theme = if self.follows_system() {
            Theme::System
        } else {
            self.selected_theme(account, defaults)
        };
        let themes = self.themes(account, defaults);
        let (dark, palette) = Self::palette(&theme, themes, system_dark);
        let color = |key: &str| {
            gpui::Hsla::from(
                gpui::Rgba::try_from(palette[key].as_str().expect("palette color"))
                    .expect("validated color"),
            )
        };
        let mut colors = if dark {
            gpui_base::ColorTokens::dark()
        } else {
            gpui_base::ColorTokens::light()
        };
        colors.background = color("background");
        colors.surface = color("panel");
        colors.foreground = color("text");
        colors.surface_foreground = colors.foreground;
        colors.primary = color("accent"); // TextView links
        colors.ring = color("brand");
        colors.secondary = color("selected"); // Panel separators
        colors.muted_foreground = color("muted");
        colors.accent = color("field"); // TextView code backgrounds
        colors.border = color("border");
        let appearance = if dark {
            gpui_base::ThemeAppearance::Dark
        } else {
            gpui_base::ThemeAppearance::Light
        };
        let current = gpui_base::Theme::global(cx);
        if current.appearance != appearance || current.tokens.colors != colors {
            let current = gpui_base::Theme::global_mut(cx);
            current.appearance = appearance;
            current.tokens.colors = colors;
        }
    }

    fn irc_width(&self, room: &str) -> u16 {
        self.irc_display_name_widths
            .get(room)
            .or_else(|| self.irc_display_name_widths.get(""))
            .copied()
            .unwrap_or(80)
            .clamp(20, 600)
    }

    pub(crate) fn irc_width_setting(&self, room: Option<&str>) -> Value {
        let mut scopes = vec!["device"];
        if room.is_some() {
            scopes.push("roomDevice");
        }
        serde_json::json!({
            "type":"integer", "minimum":20, "maximum":600, "default":80, "scopes":scopes,
            "device":self.irc_display_name_widths.get(""),
            "roomDevice":room.and_then(|id| self.irc_display_name_widths.get(id)),
            "global":self.irc_width(""), "effective":self.irc_width(room.unwrap_or_default()),
        })
    }

    fn show_room_activity(&self, defaults: &crate::config::SettingDefaults) -> bool {
        self.hide_bold
            .map(|hidden| !hidden)
            .or(defaults.room_activity())
            .unwrap_or(true)
    }

    pub fn presentation(
        &self,
        system_dark: bool,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
        timeline: crate::preferences::TimelineVisibility,
        room: &str,
    ) -> serde_json::Value {
        let selected = self.selected_theme(account, defaults);
        let theme = if self.follows_system() {
            &Theme::System
        } else {
            &selected
        };
        let themes = self.themes(account, defaults);
        let (dark, colors) = Self::palette(theme, themes, system_dark);
        let mut names: Vec<_> = themes.iter().map(|t| &t.name).collect();
        names.sort();
        names.dedup();
        let layout = self
            .layout
            .or(account.layout)
            .or(defaults.layout)
            .unwrap_or_default();
        let image_size = self
            .image_size
            .or(account.image_size)
            .or(defaults.image_size)
            .unwrap_or_default();
        let account_polls_button = account
            .show_polls_button
            .or(defaults.show_polls_button)
            .unwrap_or(true);
        let account_stickers = account
            .show_stickers_button
            .or(defaults.show_stickers_button)
            .unwrap_or(true);
        serde_json::json!({"theme":theme,"preferredTheme":selected,"customThemes":names,"themeInherited":self.theme.is_none(),
            "dark":dark,"compact":self.compact.unwrap_or(false) && layout == crate::preferences::MessageLayout::Group,
            "layout":layout,"layoutInherited":self.layout.is_none(),
            "ircDisplayNameWidth":self.irc_width(room),
            "imageSize":image_size,"imageSizeInherited":account.image_size.is_none(),
            "timestamps":self.timestamps.or(account.timestamps).or(defaults.timestamps).unwrap_or(false),
            "twelveHour":self.twelve_hour(account, defaults),
            "timestampsInherited":account.timestamps.is_none(),"twelveHourInherited":account.twelve_hour.is_none(),
            "showReadReceipts":!timeline.hide_read_receipts.unwrap_or_default(),"readReceiptsInherited":account.timeline.hide_read_receipts.is_none(),
            "showRedactions":!timeline.hide_redactions.unwrap_or_default(),"redactionsInherited":account.timeline.hide_redactions.is_none(),
            "showJoinLeaves":!timeline.hide_join_leaves.unwrap_or_default(),"joinLeavesInherited":account.timeline.hide_join_leaves.is_none(),
            "showDisplaynameChanges":!timeline.hide_displayname_changes.unwrap_or_default(),"displaynameChangesInherited":account.timeline.hide_displayname_changes.is_none(),
            "showAvatarChanges":!timeline.hide_avatar_changes.unwrap_or_default(),"avatarChangesInherited":account.timeline.hide_avatar_changes.is_none(),
            "markdown":self.markdown.or(account.markdown).or(defaults.markdown).unwrap_or(true),"markdownInherited":account.markdown.is_none(),
            "showPollsButton":self.show_polls_button.unwrap_or(account_polls_button),"pollsButtonDeviceOverride":self.show_polls_button.is_some(),
            "showStickersButton":defaults.widgets != Some(false) && self.show_stickers_button.unwrap_or(account_stickers),
            "stickersButtonDeviceOverride":self.show_stickers_button.is_some(), "accountStickersButton":account_stickers,
            "stickersButtonInherited":account.show_stickers_button.is_none(),
            "locationSharing":defaults.location_sharing.unwrap_or(true),
            "allowPublicSpaces":defaults.allow_public_spaces.unwrap_or(true),
            "allowPublicRooms":defaults.allow_public_rooms.unwrap_or(true),
            "accountPollsButton":account_polls_button,"pollsButtonInherited":account.show_polls_button.is_none(),
            "suggestEmoji":!self.dont_suggest_emoji.or(account.dont_suggest_emoji).or(defaults.dont_suggest_emoji).unwrap_or(false),"suggestEmojiInherited":account.dont_suggest_emoji.is_none(),
            "autocompleteDelay":self.autocomplete_delay.or(defaults.autocomplete_delay).unwrap_or(200),
            "spellcheck":self.spellcheck.unwrap_or(true),
            "spellcheckLanguages":self.spelling_languages(),
            "spellcheckAvailable":crate::spelling::languages(),
            "spellcheckOverride":self.spellcheck.is_some() || self.spellcheck_languages.is_some(),
            "spellingDictionary":self.spelling_dictionary,
            "autocompleteDelayInherited":self.autocomplete_delay.is_none(),
            "readMarkerInViewThresholdMs":self.read_marker_in_view_threshold_ms.or(defaults.read_marker_in_view_threshold_ms).unwrap_or(3000),
            "readMarkerInViewThresholdMsInherited":self.read_marker_in_view_threshold_ms.is_none(),
            "readMarkerOutOfViewThresholdMs":self.read_marker_out_of_view_threshold_ms.or(defaults.read_marker_out_of_view_threshold_ms).unwrap_or(30000),
            "readMarkerOutOfViewThresholdMsInherited":self.read_marker_out_of_view_threshold_ms.is_none(),
            "userTimezone":self.timezone().map(|tz| tz.name()),
            "autoReplaceEmoji":self.auto_replace_emoji.or(account.auto_replace_emoji).or(defaults.auto_replace_emoji).unwrap_or(false),"autoReplaceEmojiInherited":account.auto_replace_emoji.is_none(),
            "surroundWith":self.surround_with.or(account.surround_with).or(defaults.surround_with).unwrap_or(false),"surroundWithInherited":account.surround_with.is_none(),
            "bigEmoji":!self.disable_big_emoji.or(account.disable_big_emoji).or(defaults.disable_big_emoji).unwrap_or(false),
            "bigEmojiInherited":account.disable_big_emoji.is_none(),
            "showMentionAvatars":!self.hide_mention_avatars.or(account.hide_mention_avatars).or(defaults.hide_mention_avatars).unwrap_or(false),
            "mentionAvatarsDeviceOverride":self.hide_mention_avatars.is_some(),"mentionAvatarsInherited":account.hide_mention_avatars.is_none(),
            "useOnlyCurrentProfiles":self.current_profiles(account, defaults),
            "currentProfilesDeviceOverride":self.current_profiles.is_some(),"currentProfilesInherited":account.current_profiles.is_none(),
            "insertTrailingColon":self.insert_trailing_colon(account, defaults),"trailingColonInherited":account.insert_trailing_colon.is_none(),
            "ctrlEnterToSend":self.ctrl_enter_to_send.or(account.ctrl_enter_to_send).or(defaults.ctrl_enter_to_send).unwrap_or(false),
            "ctrlEnterInherited":account.ctrl_enter_to_send.is_none(),
            "scrollToBottomOnSend":self.scroll_to_bottom_on_send(account, defaults),
            "showCodeLineNumbers":self.show_code_line_numbers.or(account.show_code_line_numbers).or(defaults.show_code_line_numbers).unwrap_or(true),
            "autoplayGifs":self.autoplay_gifs.or(account.autoplay_gifs).or(defaults.autoplay_gifs).unwrap_or(false),
            "autoplayGifsDeviceOverride":self.autoplay_gifs.is_some(), "autoplayGifsInherited":account.autoplay_gifs.is_none(),
            "autoplayVideo":self.autoplay_video(account, defaults), "autoplayVideoDeviceOverride":self.autoplay_video.is_some(),
            "autoplayVideoInherited":account.autoplay_video.is_none(),
            "codeLineNumbersDeviceOverride":self.show_code_line_numbers.is_some(), "codeLineNumbersInherited":account.show_code_line_numbers.is_none(),
            "expandCodeByDefault":self.expand_code_by_default.or(account.expand_code_by_default).or(defaults.expand_code_by_default).unwrap_or(false),
            "expandCodeDeviceOverride":self.expand_code_by_default.is_some(),"expandCodeInherited":account.expand_code_by_default.is_none(),
            "enableSyntaxHighlightLanguageDetection":self.detect_code_language.or(account.detect_code_language).or(defaults.detect_code_language).unwrap_or(false),
            "detectCodeLanguageDeviceOverride":self.detect_code_language.is_some(),"detectCodeLanguageInherited":account.detect_code_language.is_none(),
            "scrollToBottomInherited":account.scroll_to_bottom_on_send.is_none(),"scrollToBottomDeviceOverride":self.scroll_to_bottom_on_send.is_some(),
            "ctrlFForSearch":self.ctrl_f_for_search(account, defaults),
            "developerMode":self.developer_mode(account, defaults),
            "developerModeInherited":account.developer_mode.is_none(),"developerModeDeviceOverride":self.developer_mode.is_some(),
            "showHiddenEventsInTimeline":self.show_hidden_events_in_timeline.unwrap_or(false),
            "lowBandwidth":self.low_bandwidth(defaults),
            "searchShortcutInherited":account.ctrl_f_for_search.is_none(),
            "showNsfwPublicRooms":self.show_nsfw_public_rooms.or(account.show_nsfw_public_rooms).or(defaults.show_nsfw_public_rooms).unwrap_or(false),
            "nsfwPublicRoomsInherited":account.show_nsfw_public_rooms.is_none(),
            "messagePreviews":self.message_previews.or(defaults.message_previews).unwrap_or(false),"messagePreviewsInherited":self.message_previews.is_none(),
            "roomListSort":self.room_list_sort.unwrap_or_default(),
            "showSections":self.show_sections.or(account.show_sections).or(defaults.show_sections).unwrap_or(true),
            "deviceSectionsOverride":self.show_sections.is_some(),"sectionsInherited":account.show_sections.is_none(),
            "deviceCustomSections":self.room_sections.local(),
            "showRoomActivity":self.show_room_activity(defaults),
            "roomActivityInherited":self.hide_bold.is_none(),
            "threadNotificationsOnly":self.thread_notifications_only.or(defaults.thread_notifications_only).unwrap_or(true),
            "threadActivityInherited":self.thread_notifications_only.is_none(),
            "fontDelta":self.font_delta.unwrap_or(0),"font":self.font_family(),"systemFont":self.system_font.as_deref().unwrap_or_default(),
            "useSystemFont":self.use_system_font.unwrap_or(false),"useBundledEmojiFont":self.use_bundled_emoji_font.unwrap_or(true),"colors":colors})
    }

    pub fn load(directory: &Path) -> Result<Self> {
        match std::fs::read(directory.join("appearance.json")) {
            Ok(bytes) => {
                let mut settings: Self = serde_json::from_slice(&bytes)?;
                // Before system matching had its own switch, choosing a named
                // theme implicitly stopped following the desktop.
                if settings.legacy_theme != Theme::System && settings.theme.is_none() {
                    settings.theme = Some(std::mem::take(&mut settings.legacy_theme));
                    settings.match_system_theme.get_or_insert(false);
                }
                // Older clients applied the saved family before the separate
                // switch existed. A reset on newer clients must stay off.
                if !settings.legacy_font.is_empty() && settings.system_font.is_none() {
                    settings.system_font = Some(std::mem::take(&mut settings.legacy_font));
                    settings.use_system_font.get_or_insert(true);
                }
                Ok(settings)
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(e) => Err(e.into()),
        }
    }

    pub fn change(directory: &Path, key: &str, value: &str) -> Result<Self> {
        let mut next = Self::load(directory)?;
        match key {
            crate::sections::DATA | crate::sections::ORDER => {
                next.room_sections
                    .set(key, crate::sections::parse(key, value)?);
            }
            "Spaces.enabledMetaSpaces" | "releaseAnnouncementData" => {
                let flags = (!value.is_empty())
                    .then(|| serde_json::from_str(value))
                    .transpose()?;
                if key == "Spaces.enabledMetaSpaces" {
                    next.meta_spaces = flags;
                } else {
                    next.announcements = flags;
                }
            }
            "RoomList.backgroundImage" => {
                next.background_image = crate::preferences::background_image(value)?
            }
            "learnSpelling" | "forgetSpelling" => {
                anyhow::ensure!(
                    !value.is_empty()
                        && value.len() <= 128
                        && value.chars().any(char::is_alphabetic)
                        && value
                            .chars()
                            .all(|c| c.is_alphabetic() || c == '\'' || c == '’'),
                    "Choose a single word for the spelling dictionary"
                );
                let word = value.to_lowercase();
                if key == "learnSpelling" {
                    next.spelling_dictionary.insert(word);
                } else {
                    next.spelling_dictionary.remove(&word);
                }
            }
            "resetSpellcheck" => {
                next.spellcheck = None;
                next.spellcheck_languages = None;
            }
            "spellcheck" => {
                next.spellcheck = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                }
            }
            "spellcheckLanguages" => {
                next.spellcheck_languages = if value.is_empty() {
                    None
                } else {
                    let languages: Vec<String> = serde_json::from_str(value)?;
                    anyhow::ensure!(
                        !languages.is_empty()
                            && languages
                                .iter()
                                .all(|l| crate::spelling::languages().contains(l)),
                        "Choose an installed spelling dictionary"
                    );
                    Some(languages)
                };
            }
            "userTimezonePublish" => {
                let choice = (!value.is_empty()).then(|| value.parse()).transpose()?;
                let remove = next.user_timezone_publish == Some(true) || next.removing_timezone();
                next.timezone_removal_pending = match choice {
                    Some(true) => None,
                    _ if remove => Some(true),
                    Some(false) => Some(false),
                    None => None,
                };
                next.user_timezone_publish = choice;
            }
            "userTimezone" => {
                next.user_timezone = if value.is_empty() {
                    None
                } else {
                    let zone = value.parse::<chrono_tz::Tz>().map_err(|_| {
                        anyhow::anyhow!("Unknown timezone. Enter an IANA name such as Asia/Tokyo.")
                    })?;
                    Some(zone.name().into())
                };
            }
            "autocompleteDelay"
            | "readMarkerInViewThresholdMs"
            | "readMarkerOutOfViewThresholdMs" => {
                let delay = match key {
                    "readMarkerInViewThresholdMs" => &mut next.read_marker_in_view_threshold_ms,
                    "readMarkerOutOfViewThresholdMs" => {
                        &mut next.read_marker_out_of_view_threshold_ms
                    }
                    _ => &mut next.autocomplete_delay,
                };
                *delay = if value.is_empty() {
                    None
                } else {
                    Some(value.parse().map_err(|_| {
                        anyhow::anyhow!("Enter a nonnegative delay in milliseconds")
                    })?)
                };
            }
            "custom_themes" => next.custom_themes = CustomTheme::parse_list(value)?,
            "theme" | "selectTheme" => {
                next.theme = if value.is_empty() {
                    None
                } else {
                    Some(serde_json::from_value(value.into())?)
                };
                if key == "selectTheme" {
                    next.match_system_theme = Some(false);
                }
            }
            "urlPreviewsEnabled" | "urlPreviewsEnabled_e2ee" => {
                let target = if key == "urlPreviewsEnabled" {
                    &mut next.url_previews
                } else {
                    &mut next.encrypted_url_previews
                };
                *target = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "scrollToBottomOnMessageSent"
            | "alwaysShowTimestamps"
            | "showTwelveHourTimestamps"
            | "MessageComposerInput.useMarkdown"
            | "MessageComposerInput.dontSuggestEmoji"
            | "MessageComposerInput.autoReplaceEmoji"
            | "MessageComposerInput.ctrlEnterToSend"
            | "MessageComposerInput.surroundWith"
            | "MessageComposerInput.insertTrailingColon"
            | "autoplayGifs"
            | "autoplayVideo"
            | "TextualBody.disableBigEmoji"
            | "dontSendTypingNotifications"
            | "showTypingNotifications"
            | "showHiddenEventsInTimeline"
            | "lowBandwidth"
            | "analyticsOptIn"
            | "useCompactLayout"
            | "use_system_theme"
            | "useSystemFont"
            | "useBundledEmojiFont"
            | "sendReadReceipts"
            | "ctrlFForSearch"
            | "SpotlightSearch.showNsfwPublicRooms"
            | "breadcrumbs"
            | "useCustomFontSize"
            | "Spaces.allRoomsInHome"
            | "Pill.shouldHidePillAvatar"
            | "useOnlyCurrentProfiles"
            | "showCodeLineNumbers"
            | "expandCodeByDefault"
            | "enableSyntaxHighlightLanguageDetection" => {
                let target = match key {
                    "alwaysShowTimestamps" => &mut next.timestamps,
                    "showTwelveHourTimestamps" => &mut next.twelve_hour,
                    "MessageComposerInput.useMarkdown" => &mut next.markdown,
                    "MessageComposerInput.dontSuggestEmoji" => &mut next.dont_suggest_emoji,
                    "MessageComposerInput.autoReplaceEmoji" => &mut next.auto_replace_emoji,
                    "MessageComposerInput.ctrlEnterToSend" => &mut next.ctrl_enter_to_send,
                    "MessageComposerInput.surroundWith" => &mut next.surround_with,
                    "MessageComposerInput.insertTrailingColon" => &mut next.insert_trailing_colon,
                    "autoplayGifs" => &mut next.autoplay_gifs,
                    "autoplayVideo" => &mut next.autoplay_video,
                    "TextualBody.disableBigEmoji" => &mut next.disable_big_emoji,
                    "dontSendTypingNotifications" => &mut next.dont_send_typing,
                    "showTypingNotifications" => &mut next.show_typing,
                    "showHiddenEventsInTimeline" => &mut next.show_hidden_events_in_timeline,
                    "lowBandwidth" => &mut next.low_bandwidth,
                    "analyticsOptIn" => &mut next.legacy_analytics,
                    "useCompactLayout" => &mut next.compact,
                    "use_system_theme" => &mut next.match_system_theme,
                    "useSystemFont" => &mut next.use_system_font,
                    "useBundledEmojiFont" => &mut next.use_bundled_emoji_font,
                    "sendReadReceipts" => &mut next.send_receipts,
                    "ctrlFForSearch" => &mut next.ctrl_f_for_search,
                    "SpotlightSearch.showNsfwPublicRooms" => &mut next.show_nsfw_public_rooms,
                    "breadcrumbs" => &mut next.breadcrumbs,
                    "useCustomFontSize" => &mut next.use_custom_font_size,
                    "Spaces.allRoomsInHome" => &mut next.all_rooms_in_home,
                    "Pill.shouldHidePillAvatar" => &mut next.hide_mention_avatars,
                    "useOnlyCurrentProfiles" => &mut next.current_profiles,
                    "showCodeLineNumbers" => &mut next.show_code_line_numbers,
                    "expandCodeByDefault" => &mut next.expand_code_by_default,
                    "enableSyntaxHighlightLanguageDetection" => &mut next.detect_code_language,
                    _ => &mut next.scroll_to_bottom_on_send,
                };
                *target = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                }
            }
            "MessageComposerInput.showPollsButton" => {
                next.show_polls_button = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "MessageComposerInput.showStickersButton" => {
                next.show_stickers_button = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "feature_bridge_state" => {
                next.bridge_state = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                }
            }
            "feature_mjolnir" => {
                next.mjolnir = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "feature_hidebold" | "Notifications.showbold" => {
                next.hide_bold = if value.is_empty() {
                    None
                } else {
                    let enabled = value.parse::<bool>()?;
                    Some(if key == "feature_hidebold" {
                        enabled
                    } else {
                        !enabled
                    })
                }
            }
            "RoomList.showMessagePreview" => {
                next.message_previews = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "RoomList.preferredSorting" => {
                next.room_list_sort = if value.is_empty() {
                    None
                } else {
                    Some(serde_json::from_value(value.into())?)
                }
            }
            "promptBeforeInviteUnknownUsers" => {
                next.prompt_before_invite = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "enableWidgetScreenshots" => {
                next.widget_screenshots = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "developerMode" => {
                next.developer_mode = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                }
            }
            "RoomList.showSections" => {
                next.show_sections = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "Notifications.tac_only_notifications" => {
                next.thread_notifications_only = if value.is_empty() {
                    None
                } else {
                    Some(value.parse()?)
                };
            }
            "Images.size" => {
                next.image_size = if value.is_empty() {
                    None
                } else {
                    Some(serde_json::from_value(value.into())?)
                }
            }
            "layout" => {
                next.layout = if value.is_empty() {
                    None
                } else {
                    Some(serde_json::from_value(value.into())?)
                }
            }
            "fontSizeDelta" if value.is_empty() => next.font_delta = None,
            "fontSizeDelta" => {
                let delta = value.parse()?;
                ensure!(
                    (-7..=20).contains(&delta),
                    "font size must be between 9 and 36 px"
                );
                next.font_delta = Some(delta);
            }
            "systemFont" => {
                let family: Option<String> = serde_json::from_str(value)?;
                ensure!(
                    family.as_ref().is_none_or(|s| s.len() <= 128),
                    "font family is too long"
                );
                next.system_font = family.map(|s| s.trim().to_owned());
            }
            "reset" => {
                next = Self {
                    theme: None,
                    match_system_theme: None,
                    compact: None,
                    font_delta: None,
                    system_font: None,
                    use_system_font: None,
                    use_bundled_emoji_font: None,
                    layout: None,
                    image_size: None,
                    ..next
                }
            }
            _ => bail!("unknown appearance setting"),
        }
        next.save(directory)
    }

    pub fn change_timeline(
        directory: &Path,
        room: &str,
        key: &str,
        hidden: Option<bool>,
    ) -> Result<Self> {
        let mut next = Self::load(directory)?;
        if room.is_empty() {
            next.timeline.set(key, hidden)?;
        } else {
            let settings = next.room_timelines.entry(room.into()).or_default();
            settings.set(key, hidden)?;
            if *settings == Default::default() {
                next.room_timelines.remove(room);
            }
        }
        next.save(directory)
    }

    pub fn change_irc_width(directory: &Path, room: String, width: Option<u16>) -> Result<Self> {
        let mut next = Self::load(directory)?;
        if let Some(width) = width {
            ensure!(
                (20..=600).contains(&width),
                "choose a sender width between 20 and 600 pixels"
            );
            next.irc_display_name_widths.insert(room, width);
        } else {
            next.irc_display_name_widths.remove(&room);
        }
        next.save(directory)
    }

    pub fn hide_link_previews(directory: &Path, event: String, hidden: bool) -> Result<Self> {
        let mut next = Self::load(directory)?;
        if hidden {
            next.hidden_link_previews.insert(event);
        } else {
            next.hidden_link_previews.remove(&event);
        }
        next.save(directory)
    }

    pub fn change_room_url_previews(
        directory: &Path,
        room: String,
        enabled: Option<bool>,
    ) -> Result<Self> {
        let mut next = Self::load(directory)?;
        if let Some(enabled) = enabled {
            next.room_url_previews.insert(room, enabled);
        } else {
            next.room_url_previews.remove(&room);
        }
        next.save(directory)
    }

    pub(crate) fn save(self, directory: &Path) -> Result<Self> {
        write_file(
            &directory.join("appearance.json"),
            &serde_json::to_vec(&self)?,
        )?;
        Ok(self)
    }

    fn follows_system(&self) -> bool {
        self.match_system_theme.unwrap_or(true)
    }

    fn themes<'a>(
        &'a self,
        account: &'a crate::preferences::AccountPreferences,
        defaults: &'a crate::config::SettingDefaults,
    ) -> &'a [CustomTheme] {
        self.custom_themes
            .as_deref()
            .or(account.custom_themes.as_deref())
            .or(defaults.custom_themes.as_deref())
            .unwrap_or_default()
    }

    fn selected_theme(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> Theme {
        let deployment = defaults
            .theme
            .as_deref()
            .and_then(|id| serde_json::from_value(id.into()).ok());
        let themes = self.themes(account, defaults);
        [
            self.theme.as_ref(),
            account.theme.as_ref(),
            deployment.as_ref(),
        ]
        .into_iter()
        .flatten()
        .find(|t| {
            **t != Theme::System && (!matches!(t, Theme::Custom(_)) || t.custom(themes).is_some())
        })
        .cloned()
        .unwrap_or(Theme::Light)
    }

    pub fn dark(
        &self,
        system_dark: bool,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> bool {
        if self.follows_system() {
            system_dark
        } else {
            let theme = self.selected_theme(account, defaults);
            theme == Theme::Dark
                || theme
                    .custom(self.themes(account, defaults))
                    .is_some_and(|t| t.is_dark == Some(true))
        }
    }

    pub fn font_family(&self) -> &str {
        if !self.use_system_font.unwrap_or(false) {
            "Noto Sans"
        } else {
            self.system_font
                .as_deref()
                .filter(|s| !s.is_empty())
                .unwrap_or(".SystemUIFont")
        }
    }

    pub fn ui_font(&self, available: &[String]) -> gpui::Font {
        let mut families = self.font_family().split(',').filter_map(|value| {
            let name = value.trim().trim_matches(['"', '\'']).trim();
            available
                .iter()
                .find(|installed| installed.eq_ignore_ascii_case(name))
                .cloned()
        });
        let mut font = gpui::font(families.next().unwrap_or_else(|| ".SystemUIFont".into()));
        let emoji = if self.use_bundled_emoji_font.unwrap_or(true) {
            "Twemoji Mozilla"
        } else if cfg!(target_os = "macos") {
            "Apple Color Emoji"
        } else if cfg!(target_os = "windows") {
            "Segoe UI Emoji"
        } else {
            "Noto Color Emoji"
        };
        let fallbacks = families.chain(std::iter::once(emoji.into())).collect();
        font.fallbacks = Some(gpui::FontFallbacks::from_fonts(fallbacks));
        font
    }
}

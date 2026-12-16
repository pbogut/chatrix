use anyhow::{Context, Result, bail};
use matrix_sdk::{Client, ruma::{OwnedRoomId, RoomId, serde::Raw}};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};
use std::collections::BTreeSet;

mod timeline;
pub use timeline::TimelineVisibility;

pub const EVENT: &str = "im.vector.web.settings";
pub const RECENT_SEARCHES: &str = "SpotlightSearch.recentSearches";
pub const POLICY_ROOMS: &str = "mjolnirRooms";
pub const PERSONAL_POLICY_ROOM: &str = "mjolnirPersonalRoom";
pub type SettingFlags = std::collections::BTreeMap<String, bool>;

pub fn background_image(value: &str) -> Result<Option<matrix_sdk::ruma::OwnedMxcUri>> {
    if value.is_empty() {
        return Ok(None);
    }
    let uri: matrix_sdk::ruma::OwnedMxcUri = value.into();
    uri.validate().context("Enter a Matrix media URL starting with mxc://")?;
    Ok(Some(uri))
}

pub fn default_meta_spaces() -> SettingFlags {
    SettingFlags::from([("home-space".into(), true)])
}

pub(crate) fn room_ids(value: &str, limit: Option<usize>) -> Result<Vec<OwnedRoomId>> {
    let rooms: Vec<OwnedRoomId> = serde_json::from_str(value)
        .context("enter an array of Matrix room IDs")?;
    if let Some(limit) = limit && rooms.len() > limit {
        bail!("enter at most {limit} distinct room IDs");
    }
    let mut seen = BTreeSet::new();
    if rooms.iter().any(|id| !seen.insert(id)) {
        bail!("enter distinct room IDs");
    }
    Ok(rooms)
}

fn recent_rooms(settings: &Map<String, Value>) -> Vec<String> {
    let mut rooms = Vec::new();
    if let Some(entries) = settings.get(RECENT_SEARCHES).and_then(Value::as_array) {
        for id in entries.iter().filter_map(Value::as_str) {
            if !rooms.iter().any(|room| room == id) {
                rooms.push(id.to_owned());
                if rooms.len() == 10 {
                    break;
                }
            }
        }
    }
    rooms
}

pub(crate) async fn cached_settings(room: &matrix_sdk::Room) -> Result<(Value, Value)> {
    let account = room.client().account().account_data_raw(EVENT.into()).await?
        .map(|r| r.deserialize_as_unchecked()).transpose()?.unwrap_or_default();
    let personal = room.account_data(EVENT.into()).await?
        .map(|r| r.get_field::<Value>("content")).transpose()?.flatten().unwrap_or_default();
    Ok((account, personal))
}

// Start from the current server copy. Sync may not have delivered the last save.
pub(crate) async fn server_settings(client: &Client) -> Result<Map<String, Value>> {
    Ok(client
        .account()
        .fetch_account_data(EVENT.into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()
        .context("invalid Element settings")?
        .unwrap_or_default())
}

pub(crate) async fn save_settings(client: &Client, data: &Map<String, Value>) -> Result<()> {
    client
        .account()
        .set_account_data_raw(EVENT.into(), Raw::new(data)?.cast_unchecked())
        .await?;
    Ok(())
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum MessageLayout {
    #[default]
    Group,
    Bubble,
    Irc,
}

#[derive(Clone, Copy, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum ImageSize {
    #[default]
    Normal,
    Large,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Sidebar {
    pub home: bool,
    pub all_rooms_in_home: bool,
    pub all_rooms_in_home_inherited: bool,
    pub orphans: bool,
    pub video_rooms: bool,
    pub video_rooms_available: bool,
    pub guest_calls: bool,
}

impl Default for Sidebar {
    fn default() -> Self {
        Self {
            home: true,
            all_rooms_in_home: false,
            all_rooms_in_home_inherited: true,
            orphans: false,
            video_rooms: false,
            video_rooms_available: false,
            guest_calls: false,
        }
    }
}

impl Sidebar {
    pub fn set_groups(&mut self, groups: Option<&SettingFlags>) {
        let enabled = |id: &str| groups.and_then(|m| m.get(id)).copied().unwrap_or(false);
        self.home = groups.is_none() || enabled("home-space");
        self.orphans = enabled("orphans-space");
        self.video_rooms = enabled("video-rooms-space");
    }

    pub fn includes_space(&self, id: &str) -> bool {
        match id {
            "home-space" => self.home,
            "orphans-space" => self.orphans,
            "video-rooms-space" => self.video_rooms && self.video_rooms_available,
            _ => false,
        }
    }
}

pub struct AccountPreferences {
    pub developer_mode: Option<bool>,
    pub widget_screenshots: Option<bool>,
    pub prompt_before_invite: Option<bool>,
    pub directory_servers: Option<Vec<String>>,
    pub background_image: Option<matrix_sdk::ruma::OwnedMxcUri>,
    pub record_client_info: Option<bool>,
    pub theme: Option<crate::appearance::Theme>,
    pub custom_themes: Option<Vec<crate::appearance::CustomTheme>>,
    pub sidebar: Sidebar,
    pub meta_spaces: Option<SettingFlags>,
    pub announcements: Option<SettingFlags>,
    pub show_nsfw_public_rooms: Option<bool>,
    pub show_sections: Option<bool>,
    pub breadcrumbs: Option<bool>,
    pub use_custom_font_size: Option<bool>,
    pub room_sections: crate::sections::Settings,
    pub recent_room_searches: Option<Vec<String>>,
    pub policy_rooms: Option<Vec<OwnedRoomId>>,
    pub personal_policy_room: Option<OwnedRoomId>,
    pub image_size: Option<ImageSize>,
    pub layout: Option<MessageLayout>,
    pub timestamps: Option<bool>,
    pub markdown: Option<bool>,
    pub show_polls_button: Option<bool>,
    pub show_stickers_button: Option<bool>,
    pub dont_suggest_emoji: Option<bool>,
    pub disable_big_emoji: Option<bool>,
    pub hide_mention_avatars: Option<bool>,
    pub current_profiles: Option<bool>,
    pub auto_replace_emoji: Option<bool>,
    pub surround_with: Option<bool>,
    pub insert_trailing_colon: Option<bool>,
    pub ctrl_enter_to_send: Option<bool>,
    pub scroll_to_bottom_on_send: Option<bool>,
    pub show_code_line_numbers: Option<bool>,
    pub autoplay_gifs: Option<bool>,
    pub autoplay_video: Option<bool>,
    pub expand_code_by_default: Option<bool>,
    pub detect_code_language: Option<bool>,
    pub ctrl_f_for_search: Option<bool>,
    pub twelve_hour: Option<bool>,
    pub show_typing: Option<bool>,
    pub timeline: TimelineVisibility,
    legacy_hide_profile_changes: Option<bool>,
    pub send_receipts: Option<bool>,
    pub dont_send_typing: Option<bool>,
}

impl Default for AccountPreferences {
    fn default() -> Self {
        Self::from_content(&Map::new())
    }
}

impl AccountPreferences {
    pub(crate) fn from_content(content: &Map<String, Value>) -> Self {
        let read = |key: &str| content.get(key).cloned().unwrap_or_default();
        let all_rooms = read("Spaces.allRoomsInHome").as_bool();
        Self {
            developer_mode: read("developerMode").as_bool(),
            widget_screenshots: read("enableWidgetScreenshots").as_bool(),
            record_client_info: read("deviceClientInformationOptIn").as_bool(),
            prompt_before_invite: read("promptBeforeInviteUnknownUsers").as_bool(),
            background_image: read("RoomList.backgroundImage").as_str()
                .and_then(|value| background_image(value).ok().flatten()),
            directory_servers: content.get("room_directory_servers").and_then(Value::as_array)
                .map(|list| list.iter().filter_map(Value::as_str).map(str::to_owned).collect()),
            meta_spaces: serde_json::from_value(read("Spaces.enabledMetaSpaces")).ok(),
            announcements: serde_json::from_value(read("releaseAnnouncementData")).ok(),
            sidebar: Sidebar {
                all_rooms_in_home: all_rooms.unwrap_or(false),
                all_rooms_in_home_inherited: all_rooms.is_none(),
                ..Default::default()
            },
            image_size: serde_json::from_value(read("Images.size")).ok(),
            show_nsfw_public_rooms: read("SpotlightSearch.showNsfwPublicRooms").as_bool(),
            show_sections: read("RoomList.showSections").as_bool(),
            breadcrumbs: read("breadcrumbs").as_bool(),
            use_custom_font_size: read("useCustomFontSize").as_bool(),
            room_sections: crate::sections::Settings::from_content(content),
            recent_room_searches: content.get(RECENT_SEARCHES).filter(|v| v.is_array()).map(|_| recent_rooms(content)),
            policy_rooms: content.get(POLICY_ROOMS).and_then(Value::as_array).map(|ids| {
                let mut seen = BTreeSet::new();
                ids.iter().filter_map(Value::as_str).filter(|id| seen.insert(*id))
                    .filter_map(|id| RoomId::parse(id).ok()).collect()
            }),
            personal_policy_room: serde_json::from_value(read(PERSONAL_POLICY_ROOM)).ok(),
            theme: serde_json::from_value(read("theme")).ok(),
            custom_themes: read("custom_themes").as_array().map(|themes| themes.iter()
                .filter_map(|t| serde_json::from_value(t.clone()).ok()).collect()),
            layout: serde_json::from_value(read("layout")).unwrap_or_default(),
            timestamps: read("alwaysShowTimestamps").as_bool(),
            markdown: read("MessageComposerInput.useMarkdown").as_bool(),
            show_polls_button: read("MessageComposerInput.showPollsButton").as_bool(),
            show_stickers_button: read("MessageComposerInput.showStickersButton").as_bool(),
            dont_suggest_emoji: read("MessageComposerInput.dontSuggestEmoji").as_bool(),
            disable_big_emoji: read("TextualBody.disableBigEmoji").as_bool(),
            hide_mention_avatars: read("Pill.shouldHidePillAvatar").as_bool(),
            current_profiles: read("useOnlyCurrentProfiles").as_bool(),
            auto_replace_emoji: read("MessageComposerInput.autoReplaceEmoji").as_bool(),
            surround_with: read("MessageComposerInput.surroundWith").as_bool(),
            insert_trailing_colon: read("MessageComposerInput.insertTrailingColon").as_bool(),
            ctrl_enter_to_send: read("MessageComposerInput.ctrlEnterToSend").as_bool(),
            scroll_to_bottom_on_send: read("scrollToBottomOnMessageSent").as_bool(),
            show_code_line_numbers: read("showCodeLineNumbers").as_bool(),
            autoplay_gifs: read("autoplayGifs").as_bool(),
            autoplay_video: read("autoplayVideo").as_bool(),
            expand_code_by_default: read("expandCodeByDefault").as_bool(),
            detect_code_language: read("enableSyntaxHighlightLanguageDetection").as_bool(),
            ctrl_f_for_search: read("ctrlFForSearch").as_bool(),
            twelve_hour: read("showTwelveHourTimestamps").as_bool(),
            dont_send_typing: read("dontSendTypingNotifications").as_bool(),
            show_typing: read("showTypingNotifications").as_bool(),
            timeline: TimelineVisibility::from_content(content),
            legacy_hide_profile_changes: read("hideAvatarDisplaynameChanges").as_bool(),
            send_receipts: read("sendReadReceipts").as_bool(),
        }
    }

    /// Element reads the old combined account flag only when a specific flag
    /// is absent. Keep the explicit values separate for the reset controls.
    pub fn account_timeline(&self) -> TimelineVisibility {
        self.timeline.or(TimelineVisibility {
            hide_displayname_changes: self.legacy_hide_profile_changes,
            hide_avatar_changes: self.legacy_hide_profile_changes,
            ..Default::default()
        })
    }

    pub async fn cached(client: &Client) -> Result<Self> {
        let raw = client.account().account_data_raw(EVENT.into()).await?;
        let data = raw
            .map(|r| r.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        Ok(Self::from_content(&data))
    }

    pub async fn update_recent_rooms(client: &Client, selected: Option<&str>) -> Result<Self> {
        let mut settings = server_settings(client).await?;
        let mut rooms = Vec::new();
        if let Some(id) = selected {
            rooms.push(id.to_owned());
            rooms.extend(recent_rooms(&settings).into_iter().filter(|room| room != id).take(9));
        }
        settings.insert(RECENT_SEARCHES.into(), json!(rooms));
        save_settings(client, &settings).await?;
        Ok(Self::from_content(&settings))
    }

    pub async fn change_flag(client: &Client, setting: &str, key: &str, value: bool, fallback: SettingFlags) -> Result<Self> {
        let mut data = server_settings(client).await?;
        let flags = data.entry(setting).or_insert_with(|| json!(fallback))
            .as_object_mut().context("expected a map of switches")?;
        flags.insert(key.into(), json!(value));
        save_settings(client, &data).await?;
        Ok(Self::from_content(&data))
    }

    pub async fn change(client: &Client, key: &str, value: &str) -> Result<Self> {
        let next = match (key, value) {
            (
                "Images.size"
                | "theme"
                | "layout"
                | "developerMode"
                | "enableWidgetScreenshots"
                | "promptBeforeInviteUnknownUsers"
                | "deviceClientInformationOptIn"
                | "RoomList.showSections"
                | "breadcrumbs"
                | "useCustomFontSize"
                | "MessageComposerInput.autoReplaceEmoji"
                | "MessageComposerInput.surroundWith"
                | "TextualBody.disableBigEmoji"
                | "Pill.shouldHidePillAvatar"
                | "useOnlyCurrentProfiles"
                | "MessageComposerInput.useMarkdown"
                | "MessageComposerInput.showPollsButton"
                | "MessageComposerInput.showStickersButton"
                | "MessageComposerInput.dontSuggestEmoji"
                | "MessageComposerInput.insertTrailingColon"
                | "MessageComposerInput.ctrlEnterToSend"
                | "scrollToBottomOnMessageSent"
                | "showCodeLineNumbers"
                | "autoplayGifs"
                | "autoplayVideo"
                | "expandCodeByDefault"
                | "enableSyntaxHighlightLanguageDetection"
                | "ctrlFForSearch"
                | "SpotlightSearch.showNsfwPublicRooms"
                | "alwaysShowTimestamps"
                | "showTwelveHourTimestamps"
                | "showTypingNotifications"
                | "hideReadReceipts"
                | "showChatEffects"
                | "hideRedactions"
                | "hideJoinLeaves"
                | "hideDisplaynameChanges"
                | "hideAvatarChanges"
                | "sendReadReceipts"
                | "dontSendTypingNotifications",
                "",
            ) => None,
            ("Images.size", value) => {
                Some(json!(serde_json::from_value::<ImageSize>(value.into())?))
            }
            ("layout", value) => {
                Some(json!(serde_json::from_value::<MessageLayout>(value.into())?))
            }
            ("theme", value) => Some(json!(serde_json::from_value::<crate::appearance::Theme>(value.into())?)),
            ("custom_themes", value) => crate::appearance::CustomTheme::parse_list(value)?.map(|list| json!(list)),
            (RECENT_SEARCHES | POLICY_ROOMS | PERSONAL_POLICY_ROOM, "") => None,
            (POLICY_ROOMS, value) => Some(json!(room_ids(value, None)?)),
            (PERSONAL_POLICY_ROOM, value) => Some(json!(
                RoomId::parse(value).context("enter a Matrix room ID")?
            )),
            ("RoomList.backgroundImage", value) => background_image(value)?.map(|uri| json!(uri)),
            (RECENT_SEARCHES, value) => Some(json!(room_ids(value, Some(10))?)),
            (crate::sections::DATA | crate::sections::ORDER, value) => crate::sections::parse(key, value)?,
            ("Spaces.allRoomsInHome" | "Spaces.enabledMetaSpaces" | "releaseAnnouncementData", "") => None,
            ("Spaces.enabledMetaSpaces" | "releaseAnnouncementData", value) => Some(json!(serde_json::from_str::<SettingFlags>(value)?)),
            (
                "developerMode"
                | "enableWidgetScreenshots"
                | "promptBeforeInviteUnknownUsers"
                | "deviceClientInformationOptIn"
                | "RoomList.showSections"
                | "breadcrumbs"
                | "useCustomFontSize"
                | "MessageComposerInput.autoReplaceEmoji"
                | "MessageComposerInput.surroundWith"
                | "TextualBody.disableBigEmoji"
                | "Pill.shouldHidePillAvatar"
                | "useOnlyCurrentProfiles"
                | "MessageComposerInput.useMarkdown"
                | "MessageComposerInput.showPollsButton"
                | "MessageComposerInput.showStickersButton"
                | "MessageComposerInput.dontSuggestEmoji"
                | "MessageComposerInput.insertTrailingColon"
                | "MessageComposerInput.ctrlEnterToSend"
                | "scrollToBottomOnMessageSent"
                | "showCodeLineNumbers"
                | "autoplayGifs"
                | "autoplayVideo"
                | "expandCodeByDefault"
                | "enableSyntaxHighlightLanguageDetection"
                | "ctrlFForSearch"
                | "Spaces.allRoomsInHome"
                | "SpotlightSearch.showNsfwPublicRooms"
                | "alwaysShowTimestamps"
                | "showTypingNotifications"
                | "hideReadReceipts"
                | "showChatEffects"
                | "hideRedactions"
                | "hideJoinLeaves"
                | "hideDisplaynameChanges"
                | "hideAvatarChanges"
                | "sendReadReceipts"
                | "dontSendTypingNotifications"
                | "showTwelveHourTimestamps",
                value,
            ) => Some(json!(value.parse::<bool>()?)),
            _ => bail!("unknown account preference"),
        };
        let mut data = server_settings(client).await?;
        if let Some(value) = next {
            data.insert(key.into(), value);
        } else {
            data.remove(key);
        }
        save_settings(client, &data).await?;
        Ok(Self::from_content(&data))
    }
}

use crate::config::write_file;
use anyhow::{bail, ensure, Result};
use serde::{Deserialize, Serialize};
use std::path::Path;
use unicode_segmentation::UnicodeSegmentation;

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

#[derive(Clone, Copy, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Theme {
    #[default]
    System,
    Light,
    Dark,
    #[serde(rename = "light-high-contrast")]
    HighContrast,
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(default, rename_all = "camelCase")]
pub struct Appearance {
    pub theme: Theme,
    pub match_system_theme: Option<bool>,
    pub compact: bool,
    pub font_delta: i8,
    pub font: String,
    pub use_system_font: Option<bool>,
    pub use_bundled_emoji_font: Option<bool>,
    pub layout: Option<crate::preferences::MessageLayout>,
    pub message_previews: Option<bool>,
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

impl Appearance {
    pub fn presentation(
        &self,
        system_dark: bool,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> serde_json::Value {
        let selected = self.selected_theme(account, defaults);
        let theme = if self.follows_system() {
            Theme::System
        } else {
            selected
        };
        let dark = theme == Theme::Dark || (theme == Theme::System && system_dark);
        let colors = if dark {
            serde_json::json!({"background":"#101317","panel":"#101317","text":"#ecedef",
                "muted":"#a3aab2","border":"#383c42","field":"#202329","selected":"#30343a",
                "accent":"#66dbc2","button":"#215c50","buttonText":"#ffffff",
                "infoBadge":"#001e6f","infoText":"#7aacf4","successBadge":"#002e1b","successText":"#1fc090"})
        } else if theme == Theme::HighContrast {
            serde_json::json!({"background":"#ffffff","panel":"#f7f9fa","text":"#1a1c21",
                "muted":"#474a51","border":"#6c737e","field":"#f0f2f5","selected":"#d7dce3",
                "accent":"#00553d","button":"#1a1c21","buttonText":"#ffffff",
                "infoBadge":"#e9f2ff","infoText":"#043088","successBadge":"#e3f7ed","successText":"#004d36"})
        } else {
            serde_json::json!({"background":"#ffffff","panel":"#f7f8fa","text":"#17191c",
                "muted":"#515963","border":"#d3d7db","field":"#eef0f2","selected":"#dce9e6",
                "accent":"#007660","button":"#006b56","buttonText":"#ffffff",
                "infoBadge":"#e8f0ff","infoText":"#184a96","successBadge":"#d9f8e9","successText":"#006348"})
        };
        let layout = self.layout.or(account.layout).unwrap_or(defaults.layout);
        serde_json::json!({"theme":theme,"preferredTheme":selected,"themeInherited":self.theme == Theme::System,
            "dark":dark,"compact":self.compact && layout == crate::preferences::MessageLayout::Group,
            "layout":layout,"layoutInherited":self.layout.is_none(),"imageSize":account.image_size,
            "timestamps":account.timestamps.unwrap_or(defaults.timestamps),"twelveHour":account.twelve_hour.unwrap_or(defaults.twelve_hour),
            "timestampsInherited":account.timestamps.is_none(),"twelveHourInherited":account.twelve_hour.is_none(),
            "showReadReceipts":!account.hide_receipts.unwrap_or(defaults.hide_receipts),"readReceiptsInherited":account.hide_receipts.is_none(),
            "markdown":account.markdown.or(defaults.markdown).unwrap_or(true),"markdownInherited":account.markdown.is_none(),
            "suggestEmoji":!account.dont_suggest_emoji.unwrap_or(defaults.dont_suggest_emoji),"suggestEmojiInherited":account.dont_suggest_emoji.is_none(),
            "insertTrailingColon":account.insert_trailing_colon.or(defaults.insert_trailing_colon).unwrap_or(true),"trailingColonInherited":account.insert_trailing_colon.is_none(),
            "ctrlEnterToSend":account.ctrl_enter_to_send.unwrap_or(defaults.ctrl_enter_to_send),
            "ctrlEnterInherited":account.ctrl_enter_to_send.is_none(),
            "ctrlFForSearch":account.ctrl_f_for_search.unwrap_or(defaults.ctrl_f_for_search),
            "searchShortcutInherited":account.ctrl_f_for_search.is_none(),
            "messagePreviews":self.message_previews.unwrap_or(defaults.message_previews),"messagePreviewsInherited":self.message_previews.is_none(),
            "showRoomActivity":self.hide_bold.or(defaults.hide_bold).map_or(defaults.show_room_activity, |hidden| !hidden),
            "roomActivityInherited":self.hide_bold.is_none(),
            "threadNotificationsOnly":self.thread_notifications_only.or(defaults.thread_notifications_only).unwrap_or(true),
            "threadActivityInherited":self.thread_notifications_only.is_none(),
            "fontDelta":self.font_delta,"font":self.font_family(),"systemFont":self.font,
            "useSystemFont":self.use_system_font(),"useBundledEmojiFont":self.use_bundled_emoji_font.unwrap_or(true),"colors":colors})
    }

    pub fn load(directory: &Path) -> Result<Self> {
        match std::fs::read(directory.join("appearance.json")) {
            Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(e) => Err(e.into()),
        }
    }

    pub fn change(directory: &Path, key: &str, value: &str) -> Result<Self> {
        let mut next = Self::load(directory)?;
        match key {
            "theme" => {
                next.theme = if value.is_empty() {
                    Theme::System
                } else {
                    serde_json::from_value(value.into())?
                };
                next.match_system_theme = Some(false);
            }
            "use_system_theme" => next.match_system_theme = Some(value.parse()?),
            "compact" => next.compact = value.parse()?,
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
            "Notifications.showbold" => {
                next.hide_bold = if value.is_empty() {
                    None
                } else {
                    Some(!value.parse::<bool>()?)
                }
            }
            "RoomList.showMessagePreview" => {
                next.message_previews = if value.is_empty() {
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
            "layout" => {
                next.layout = if value.is_empty() {
                    None
                } else {
                    Some(serde_json::from_value(value.into())?)
                }
            }
            "fontDelta" => {
                let delta = value.parse()?;
                ensure!(
                    (-7..=20).contains(&delta),
                    "font size must be between 9 and 36 px"
                );
                next.font_delta = delta;
            }
            "font" => {
                ensure!(value.len() <= 128, "font family is too long");
                next.font = value.trim().to_owned();
            }
            "useSystemFont" => next.use_system_font = Some(value.parse()?),
            "useBundledEmojiFont" => next.use_bundled_emoji_font = Some(value.parse()?),
            "reset" => {
                next = Self {
                    theme: Theme::System,
                    match_system_theme: None,
                    compact: false,
                    font_delta: 0,
                    font: String::new(),
                    use_system_font: None,
                    use_bundled_emoji_font: None,
                    layout: None,
                    ..next
                }
            }
            _ => bail!("unknown appearance setting"),
        }
        write_file(
            &directory.join("appearance.json"),
            &serde_json::to_vec(&next)?,
        )?;
        Ok(next)
    }

    fn follows_system(&self) -> bool {
        self.match_system_theme
            .unwrap_or(self.theme == Theme::System)
    }

    fn selected_theme(
        &self,
        account: &crate::preferences::AccountPreferences,
        defaults: &crate::config::SettingDefaults,
    ) -> Theme {
        if self.theme != Theme::System {
            return self.theme;
        }
        account
            .theme
            .or_else(|| {
                defaults
                    .theme
                    .as_deref()
                    .and_then(|id| serde_json::from_value(id.into()).ok())
            })
            .filter(|theme| *theme != Theme::System)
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
            self.selected_theme(account, defaults) == Theme::Dark
        }
    }

    fn use_system_font(&self) -> bool {
        // Older devices applied the saved family without a separate switch.
        self.use_system_font.unwrap_or(!self.font.is_empty())
    }

    pub fn font_family(&self) -> &str {
        if !self.use_system_font() {
            "Noto Sans"
        } else if self.font.is_empty() {
            ".SystemUIFont"
        } else {
            &self.font
        }
    }

    pub fn ui_font(&self) -> gpui::Font {
        let mut font = gpui::font(self.font_family().to_owned());
        let emoji = if self.use_bundled_emoji_font.unwrap_or(true) {
            "Twemoji Mozilla"
        } else if cfg!(target_os = "macos") {
            "Apple Color Emoji"
        } else if cfg!(target_os = "windows") {
            "Segoe UI Emoji"
        } else {
            "Noto Color Emoji"
        };
        font.fallbacks = Some(gpui::FontFallbacks::from_fonts(vec![emoji.into()]));
        font
    }
}

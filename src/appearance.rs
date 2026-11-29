use crate::config::write_file;
use anyhow::{Result, bail, ensure};
use serde::{Deserialize, Serialize};
use std::path::Path;

#[derive(Clone, Copy, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Theme {
    #[default]
    System,
    Light,
    Dark,
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(default, rename_all = "camelCase")]
pub struct Appearance {
    pub theme: Theme,
    pub compact: bool,
    pub font_delta: i8,
    pub font: String,
}

impl Appearance {
    pub fn presentation(&self, system_dark: bool) -> serde_json::Value {
        let dark = self.dark(system_dark);
        let colors = if dark {
            serde_json::json!({"background":"#101317","panel":"#101317","text":"#ecedef",
                "muted":"#a3aab2","border":"#383c42","field":"#202329","selected":"#30343a",
                "accent":"#66dbc2","button":"#215c50","buttonText":"#ffffff"})
        } else {
            serde_json::json!({"background":"#ffffff","panel":"#f7f8fa","text":"#17191c",
                "muted":"#515963","border":"#d3d7db","field":"#eef0f2","selected":"#dce9e6",
                "accent":"#007660","button":"#006b56","buttonText":"#ffffff"})
        };
        serde_json::json!({"theme":self.theme,"dark":dark,"compact":self.compact,
            "fontDelta":self.font_delta,"font":self.font_family(),"colors":colors})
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
            "theme" => next.theme = serde_json::from_value(value.into())?,
            "compact" => next.compact = value.parse()?,
            "fontDelta" => {
                let delta = value.parse()?;
                ensure!(
                    (-4..=16).contains(&delta),
                    "font size must be between 12 and 32 px"
                );
                next.font_delta = delta;
            }
            "font" => {
                ensure!(value.len() <= 128, "font family is too long");
                next.font = value.trim().to_owned();
            }
            "reset" => next = Self::default(),
            _ => bail!("unknown appearance setting"),
        }
        write_file(
            &directory.join("appearance.json"),
            &serde_json::to_vec(&next)?,
        )?;
        Ok(next)
    }

    pub fn dark(&self, system_dark: bool) -> bool {
        self.theme == Theme::Dark || (self.theme == Theme::System && system_dark)
    }

    pub fn font_family(&self) -> &str {
        if self.font.is_empty() {
            "Noto Sans"
        } else {
            &self.font
        }
    }
}

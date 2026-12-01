use super::{Backend, widgets};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    ruma::TransactionId,
    widget::{Capabilities, CapabilitiesProvider, WidgetSettings},
};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::PathBuf,
};
use tokio::sync::oneshot;

pub struct Provider {
    pub backend: Backend,
    pub room: Room,
    pub instance: Instance,
    pub name: String,
    pub session: String,
    pub settings: WidgetSettings,
    pub directory: PathBuf,
}

#[derive(Clone)]
pub enum Instance {
    Room(String),
    Picker(super::stickers::Picker, crate::media::AttachmentTarget),
}

impl Instance {
    pub fn active(&self, state: &super::State) -> bool {
        match self {
            Self::Room(event) => state
                .room_widgets
                .as_ref()
                .and_then(|w| w.load_review(event))
                .is_some_and(|r| r.allowed),
            Self::Picker(picker, target) => {
                target.is_open(state)
                    && state.stickers_enabled()
                    && state.sticker_picker.as_ref() == Some(picker)
            }
        }
    }
}

#[derive(Default, Deserialize, Serialize)]
#[serde(default)]
struct Saved {
    capabilities: BTreeMap<String, BTreeSet<String>>,
    open_id: BTreeMap<String, bool>,
}

pub struct Decision {
    pub approve: bool,
    pub remember: bool,
    pub selected: BTreeSet<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Prompt {
    pub id: String,
    name: String,
    origin: String,
    room: String,
    #[serde(flatten)]
    kind: PromptKind,
    #[serde(skip)]
    reply: oneshot::Sender<Decision>,
}

#[derive(Serialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum PromptKind {
    OpenId,
    Capabilities { requested: Vec<String> },
    ManagerIdentity,
    OwnPower { level: i64 },
}

impl Backend {
    pub async fn ask_widget(&self, name: String, origin: String, room: String, kind: PromptKind) -> Result<Decision> {
        let id = TransactionId::new().to_string();
        let _pending = Pending(self, id.clone());
        let (reply, result) = oneshot::channel();
        self.edit(|s| {
            if s.widget_permission.is_none() {
                s.widget_permission = Some(Prompt { id, name, origin, room, kind, reply });
            }
        });
        Ok(result.await?)
    }

    pub fn answer_widget(&self, id: &str, decision: Decision) -> Result<()> {
        let mut prompt = None;
        self.edit(|s| {
            if s.widget_permission.as_ref().is_some_and(|p| p.id == id) {
                prompt = s.widget_permission.take();
            }
        });
        prompt
            .context("widget request has closed")?
            .reply
            .send(decision)
            .map_err(|_| anyhow::anyhow!("widget has closed"))
    }
}

/// Removing the viewer also cancels a visible prompt.
struct Pending<'a>(&'a Backend, String);
impl Drop for Pending<'_> {
    fn drop(&mut self) {
        self.0.edit(|s| {
            if s.widget_permission.as_ref().is_some_and(|p| p.id == self.1) {
                s.widget_permission = None;
            }
        });
    }
}

impl Provider {
    fn load(&self) -> Result<Saved> {
        match fs::read(self.directory.join("widget-permissions.json")) {
            Ok(data) => Ok(serde_json::from_slice(&data)?),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Saved::default()),
            Err(e) => Err(e.into()),
        }
    }

    fn save(&self, saved: &Saved) -> Result<()> {
        crate::config::write_file(
            &self.directory.join("widget-permissions.json"),
            &serde_json::to_vec(saved)?,
        )
    }

    async fn current(&self) -> Result<()> {
        ensure!(
            self.backend.media.session_id().as_ref() == Some(&self.session)
                && self.backend.state.read().unwrap().selection.room
                    == self.room.room_id().as_str(),
            "widget is no longer open"
        );
        match &self.instance {
            Instance::Room(event) => {
                widgets::check_approval(&self.room, self.settings.widget_id(), event).await
            }
            Instance::Picker(picker, target) => {
                ensure!(
                    target.is_open(&self.backend.state.read().unwrap()),
                    "sticker target changed"
                );
                picker.check(&self.room.client()).await
            }
        }
    }

    async fn ask(&self, kind: PromptKind) -> Result<Decision> {
        let decision = self.backend.ask_widget(self.name.clone(), self.settings.raw_url().origin().ascii_serialization(),
            self.room.room_id().to_string(), kind).await?;
        self.current().await?;
        Ok(decision)
    }

    async fn capabilities(&self, wanted: Capabilities) -> Result<Capabilities> {
        let mut requested: BTreeSet<String> =
            serde_json::from_value(serde_json::to_value(wanted)?)?;
        // The chat widget gets room event filters. To-device traffic can include
        // encryption keys; it is not part of this room's consent.
        requested.retain(|cap| {
            cap == "io.element.requires_client"
                || cap.starts_with("org.matrix.msc2762.send.")
                || cap.starts_with("org.matrix.msc2762.receive.")
        });
        if requested.is_empty() {
            return Ok(Capabilities::default());
        }
        self.current().await?;
        let mut saved = self.load()?;
        let location = match self.instance {
            Instance::Room(_) => self.room.room_id().as_str(),
            Instance::Picker(..) => self.room.own_user_id().as_str(),
        };
        let key = serde_json::to_string(&(
            location,
            self.settings.widget_id(),
            self.settings.raw_url().origin().ascii_serialization(),
        ))?;
        let previous = saved.capabilities.entry(key).or_default();
        let mut granted: BTreeSet<_> = requested.intersection(previous).cloned().collect();
        if requested.contains("io.element.requires_client") {
            granted.insert("io.element.requires_client".to_owned());
        }
        let sticker = "org.matrix.msc2762.send.event:m.sticker";
        if matches!(self.instance, Instance::Picker(..)) && requested.contains(sticker) {
            granted.insert(sticker.into());
        }
        let missing: BTreeSet<_> = requested.difference(&granted).cloned().collect();
        if !missing.is_empty() {
            let decision = self.ask(PromptKind::Capabilities { requested:missing.iter().cloned().collect() }).await?;
            if decision.approve {
                let selected = decision.selected.intersection(&missing);
                granted.extend(selected.clone().cloned());
                if decision.remember {
                    previous.extend(selected.cloned());
                    self.save(&saved)?;
                }
            }
        }
        Ok(serde_json::from_value(serde_json::to_value(granted)?)?)
    }

    async fn open_id(&self) -> Result<bool> {
        self.current().await?;
        let mut saved = self.load()?;
        let location = match self.instance {
            Instance::Room(_) => self.room.room_id().as_str(),
            Instance::Picker(..) => self.room.own_user_id().as_str(),
        };
        let key = serde_json::to_string(&(location, self.settings.raw_url().as_str()))?;
        if let Some(allowed) = saved.open_id.get(&key) {
            return Ok(*allowed);
        }
        let decision = self.ask(PromptKind::OpenId).await?;
        if decision.remember {
            saved.open_id.insert(key, decision.approve);
            self.save(&saved)?;
        }
        Ok(decision.approve)
    }
}

impl CapabilitiesProvider for Provider {
    async fn acquire_capabilities(&self, wanted: Capabilities) -> Capabilities {
        self.capabilities(wanted).await.unwrap_or_default()
    }
    async fn allow_open_id(&self) -> bool {
        self.open_id().await.unwrap_or(false)
    }
}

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
    path::{Path, PathBuf},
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
                target.can_post(state)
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
    #[serde(skip_serializing_if = "Option::is_none")]
    open_id: Option<BTreeMap<String, bool>>,
    #[serde(flatten)]
    extra: BTreeMap<String, serde_json::Value>,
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

impl Saved {
    fn load(directory: &Path) -> Result<Self> {
        match fs::read(directory.join("widget-permissions.json")) {
            Ok(data) => Ok(serde_json::from_slice(&data)?),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Saved::default()),
            Err(e) => Err(e.into()),
        }
    }

    fn update(directory: &Path, change: impl FnOnce(&mut Self)) -> Result<Self> {
        // A permission prompt can stay open while the explorer changes another grant.
        static WRITER: std::sync::Mutex<()> = std::sync::Mutex::new(());
        let _guard = WRITER.lock().unwrap();
        let mut saved = Self::load(directory)?;
        change(&mut saved);
        crate::config::write_file(
            &directory.join("widget-permissions.json"),
            &serde_json::to_vec(&saved)?,
        )?;
        Ok(saved)
    }
}

#[derive(Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct OpenIdChoices {
    allow: Vec<String>,
    deny: Vec<String>,
}

// Element's WidgetPermissionStore uses encodeURIComponent(location + "::" + templateUrl).
fn packed(location: &str, template: &str) -> String {
    use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};
    const ESCAPE: &AsciiSet = &NON_ALPHANUMERIC.remove(b'-').remove(b'_').remove(b'.')
        .remove(b'!').remove(b'~').remove(b'*').remove(b'\'').remove(b'(').remove(b')');
    utf8_percent_encode(&format!("{location}::{template}"), ESCAPE).to_string()
}

impl OpenIdChoices {
    fn from_saved(saved: &BTreeMap<String, bool>) -> Result<Self> {
        let mut choices = Self::default();
        for (pair, allowed) in saved {
            let (location, template): (String, String) = serde_json::from_str(pair)?;
            let list = if *allowed { &mut choices.allow } else { &mut choices.deny };
            list.push(packed(&location, &template));
        }
        Ok(choices)
    }

    fn into_saved(self, user: &str) -> Result<BTreeMap<String, bool>> {
        let mut result = BTreeMap::new();
        for (allowed, keys) in [(true, self.allow), (false, self.deny)] {
            for key in keys {
                let decoded = percent_encoding::percent_decode_str(&key).decode_utf8()?;
                let index = decoded.find("::http").context("expected an encoded widget key")?;
                let (location, rest) = decoded.split_at(index);
                let template = &rest[2..];
                ensure!(location == user || matrix_sdk::ruma::RoomId::parse(location).is_ok(),
                    "expected a room ID or your own Matrix ID");
                let url = reqwest::Url::parse(template)?;
                ensure!(crate::widget_viewer::loadable_url(&url) && packed(location, url.as_str()) == key,
                    "expected an encoded widget template URL");
                let pair = serde_json::to_string(&(location, template))?;
                ensure!(result.insert(pair, allowed).is_none(), "duplicate widget permission");
            }
        }
        Ok(result)
    }
}

pub(super) fn open_id_setting(directory: &Path, user: &str, input: Option<String>, writable: bool) -> Result<serde_json::Value> {
    let saved = if let Some(input) = input {
        ensure!(writable, "widget permissions unavailable");
        let choices = serde_json::from_str::<Option<OpenIdChoices>>(&input)?
            .map(|c| c.into_saved(user)).transpose()?;
        Saved::update(directory, |saved| saved.open_id = choices)?
    } else {
        Saved::load(directory)?
    };
    let device = saved.open_id.as_ref().map(OpenIdChoices::from_saved).transpose()?;
    let default = OpenIdChoices::default();
    Ok(serde_json::json!({
        "type":"widgetOpenId", "scopes":["device"], "default":default,
        "device":device, "effective":device.as_ref().unwrap_or(&default),
        "locked":!writable, "lockReason":"Widget permissions require a signed-in account and widgets enabled by the deployment.",
    }))
}

impl Provider {
    async fn current(&self) -> Result<()> {
        ensure!(
            self.backend.media.session_id().as_ref() == Some(&self.session)
                && self.backend.state.read().unwrap().selection.room
                    == self.room.room_id().as_str(),
            "widget is no longer open"
        );
        match &self.instance {
            Instance::Room(event) => {
                widgets::check_approval(&self.backend, &self.room, self.settings.widget_id(), event).await
            }
            Instance::Picker(picker, target) => {
                ensure!(
                    target.can_post(&self.backend.state.read().unwrap()),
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
        let saved = Saved::load(&self.directory)?;
        let location = match self.instance {
            Instance::Room(_) => self.room.room_id().as_str(),
            Instance::Picker(..) => self.room.own_user_id().as_str(),
        };
        let key = serde_json::to_string(&(
            location,
            self.settings.widget_id(),
            self.settings.raw_url().origin().ascii_serialization(),
        ))?;
        let mut granted: BTreeSet<_> = saved.capabilities.get(&key)
            .map(|previous| requested.intersection(previous).cloned().collect()).unwrap_or_default();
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
                    Saved::update(&self.directory, |saved| {
                        saved.capabilities.entry(key).or_default().extend(selected.cloned());
                    })?;
                }
            }
        }
        Ok(serde_json::from_value(serde_json::to_value(granted)?)?)
    }

    async fn open_id(&self) -> Result<bool> {
        self.current().await?;
        let saved = Saved::load(&self.directory)?;
        let location = match self.instance {
            Instance::Room(_) => self.room.room_id().as_str(),
            Instance::Picker(..) => self.room.own_user_id().as_str(),
        };
        let key = serde_json::to_string(&(location, self.settings.raw_url().as_str()))?;
        if let Some(allowed) = saved.open_id.as_ref().and_then(|map| map.get(&key)) {
            return Ok(*allowed);
        }
        let decision = self.ask(PromptKind::OpenId).await?;
        if decision.remember {
            Saved::update(&self.directory, |saved| {
                saved.open_id.get_or_insert_default().insert(key, decision.approve);
            })?;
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

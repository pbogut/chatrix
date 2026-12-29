use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    ruma::{OwnedMxcUri, TransactionId, html::Html},
};
use serde_json::{Value, json};
use crate::widget_viewer::loadable_url;
use crate::preferences::SettingFlags;

pub(super) const STATE_TYPE: &str = "im.vector.modular.widgets";
const LAYOUT_EVENT: &str = "io.element.widgets.layout";
const ALLOWED_EVENT: &str = "im.vector.setting.allowed_widgets";
pub(super) const PINNED: &str = "Widgets.pinned";
pub(super) const LAYOUT: &str = "Widgets.layout";
pub(super) const PROVISIONING_EVENT: &str = "im.vector.setting.integration_provisioning";

#[derive(Clone, serde::Serialize)]
#[serde(tag = "kind", content = "name", rename_all = "lowercase")]
pub(super) enum Notice {
    Added(String),
    Modified(String),
    Removed(String),
    Layout,
}

impl Notice {
    pub(super) fn text(&self, sender: &str) -> String {
        match self {
            Self::Added(name) => format!("{name} widget added by {sender}"),
            Self::Modified(name) => format!("{name} widget modified by {sender}"),
            Self::Removed(name) => format!("{name} widget removed by {sender}"),
            Self::Layout => format!("{sender} has updated the room layout"),
        }
    }

    pub(super) fn read(kind: Option<&str>, event: &matrix_sdk_ui::timeline::EventTimelineItem) -> Option<Self> {
        let kind = kind?;
        if !matches!(kind, STATE_TYPE | LAYOUT_EVENT) { return None; }
        let raw = event.original_json()?;
        let unsigned = raw.get_field::<Value>("unsigned").ok().flatten().unwrap_or_default();
        if unsigned.get("redacted_because").is_some() { return None; }
        if kind == LAYOUT_EVENT { return Some(Self::Layout); }
        let content = raw.get_field::<Value>("content").ok()??;
        // A removal has empty content. The current room state might already
        // describe a different widget using the same state key.
        let previous = &unsigned["prev_content"];
        let present = |v: &Value| v["url"].as_str().is_some_and(|s| !s.is_empty());
        let name = [&content["name"], &previous["name"], &content["type"], &previous["type"]]
            .into_iter()
            .filter_map(Value::as_str)
            .find(|s| !s.is_empty())
            .unwrap_or_default();
        let mut chars = name.chars();
        let name = chars.next().into_iter().flat_map(char::to_uppercase).chain(chars).collect();
        Some(if !present(&content) {
            Self::Removed(name)
        } else if present(previous) {
            Self::Modified(name)
        } else {
            Self::Added(name)
        })
    }
}

pub(super) async fn provisioning(client: &matrix_sdk::Client) -> Result<Option<bool>> {
    let data = client.account().account_data_raw(PROVISIONING_EVENT.into()).await?;
    Ok(data.map(|raw| raw.deserialize_as_unchecked::<Value>()).transpose()?
        .and_then(|value| value["enabled"].as_bool()))
}

pub(super) async fn set_provisioning(client: &matrix_sdk::Client, enabled: Option<bool>) -> Result<()> {
    let mut content = client.account().fetch_account_data(PROVISIONING_EVENT.into()).await?
        .map(|raw| raw.deserialize_as_unchecked::<serde_json::Map<String, Value>>())
        .transpose()?.unwrap_or_default();
    if let Some(enabled) = enabled {
        content.insert("enabled".into(), Value::Bool(enabled));
    } else {
        content.remove("enabled");
    }
    client.account().set_account_data_raw(PROVISIONING_EVENT.into(), matrix_sdk::ruma::serde::Raw::new(&content)?.cast_unchecked()).await?;
    Ok(())
}

#[derive(Default, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RoomWidgets {
    can_edit: bool,
    can_publish_layout: bool,
    items: Vec<Widget>,
    pinned: Vec<String>,
    pub maximised: Option<String>,
    pinned_widths: Vec<f64>,
    pinned_height: Option<f64>,
    default_height_px: u32,
}

impl RoomWidgets {
    pub fn has_tile(&self, event: &str) -> bool {
        self.items.iter().any(|w| w.event_id == event && w.can_revoke_load
            && (self.maximised.as_ref() == Some(&w.id) || self.pinned.contains(&w.id)))
    }

    fn apply_approvals(&mut self, user: &str, allowed: &SettingFlags) {
        for w in &mut self.items {
            w.can_revoke_load = !w.default_pinned && allowed.get(&w.event_id).copied()
                .unwrap_or(w.sender == user);
        }
    }

    pub fn edit_screen(&self, event: &str) -> Option<super::ManagerScreen> {
        let widget = self.items.iter().find(|w| w.can_edit_in_manager && w.event_id == event)?;
        Some(super::ManagerScreen::Edit { id:widget.id.clone(), event:event.into(), name:widget.name.clone() })
    }
    pub(super) fn mark_loaded(&mut self, event: &str) {
        if let Some(item) = self.items.iter_mut().find(|w| w.event_id == event) {
            item.can_revoke_load = true;
        }
    }
    pub fn load_review(&self, event: &str) -> Option<WidgetReview> {
        let w = self.items.iter().find(|w| w.event_id == event && w.can_load)?;
        Some(WidgetReview {
            id: w.id.clone(), name: w.name.clone(), sender: w.sender.clone(),
            origin: w.origin.clone(), allowed: w.can_revoke_load,
        })
    }

    pub(super) fn panel_event(&self, id: &str) -> Option<matrix_sdk::ruma::OwnedEventId> {
        let widget = self.items.iter().find(|w| w.id == id)?;
        let event = matrix_sdk::ruma::EventId::parse(&widget.event_id).ok()?;
        self.available_in_panel(&event).then_some(event)
    }

    pub(super) fn available_in_panel(&self, event: &matrix_sdk::ruma::EventId) -> bool {
        self.items.iter().any(|w| w.event_id == event.as_str()
            && self.maximised.as_ref() != Some(&w.id) && !self.pinned.contains(&w.id))
    }
}

pub struct WidgetReview {
    pub id: String,
    pub name: String,
    pub origin: String,
    pub sender: String,
    pub allowed: bool,
}

impl super::State {
    fn deny_widget_changes(&mut self, room: &matrix_sdk::ruma::RoomId) {
        if self.selection.room == room.as_str() && let Some(widgets) = &mut self.room_widgets {
            widgets.can_edit = false;
            for widget in &mut widgets.items {
                widget.can_edit_in_manager = false;
            }
        }
    }

    pub(super) fn update_managed_widgets(&mut self, config: &crate::config::IntegrationManagerConfig) {
        if let Some(widgets) = &mut self.room_widgets {
            for widget in &mut widgets.items {
                widget.can_edit_in_manager = widgets.can_edit && self.integration_manager.as_ref()
                    .zip(widget.url.as_ref()).is_some_and(|(m, url)| m.manages(url, config));
            }
        }
    }
    pub fn open_widget_event(&self) -> Option<&matrix_sdk::ruma::EventId> {
        if !matches!(self.room_panel, Some(super::RoomPanel::Extensions)) {
            return None;
        }
        let event = self.selection.room_panels.get(&self.selection.room)?.widget.as_deref()?;
        self.room_widgets.as_ref()?.available_in_panel(event).then_some(event)
    }
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct Widget {
    id: String,
    event_id: String,
    #[serde(rename = "type")]
    kind: String,
    avatar: Option<String>,
    name: String,
    origin: String,
    sender: String,
    can_load: bool,
    can_revoke_load: bool,
    can_edit_in_manager: bool,
    #[serde(skip)]
    url: Option<reqwest::Url>,
    #[serde(skip)]
    default_pinned: bool,
}

async fn definitions(room: &Room, media: Option<&crate::media::Media>) -> Result<Vec<Widget>> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState;
    let mut items = Vec::new();
    for event in room.get_state_events(STATE_TYPE.into()).await? {
        let RawAnySyncOrStrippedState::Sync(raw) = event else {
            continue;
        };
        let Some(content) = raw.get_field::<serde_json::Value>("content")? else {
            continue;
        };
        let Some(url) = content["url"].as_str().filter(|s| !s.is_empty()) else {
            continue;
        };
        let Some(kind) = content["type"].as_str().filter(|s| !s.is_empty()) else {
            continue;
        };
        let (Some(id), Some(event_id), Some(sender)) = (
            raw.get_field("state_key")?,
            raw.get_field("event_id")?,
            raw.get_field("sender")?,
        ) else {
            continue;
        };
        let url = reqwest::Url::parse(url).ok().filter(loadable_url);
        let local_call = matches!(kind, "jitsi" | "m.jitsi");
        items.push(Widget {
            id,
            event_id,
            sender,
            kind: kind.into(),
            avatar: media.and_then(|media| {
                let uri = OwnedMxcUri::from(content["avatar_url"].as_str()?);
                media.avatar(Some(uri).filter(|uri| uri.is_valid()))
            }),
            can_revoke_load: false,
            can_load: url.is_some() && !local_call,
            default_pinned: local_call,
            name: content["name"]
                .as_str()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or("Unknown App")
                .into(),
            origin: url.as_ref().map(|u| u.origin().ascii_serialization())
                .unwrap_or_else(|| "Unsupported widget address".into()),
            url,
            can_edit_in_manager: false,
        });
    }
    items.sort_by(|a, b| a.name.cmp(&b.name).then(a.id.cmp(&b.id)));
    Ok(items)
}

fn inherit_placements(account: &Value, mut personal: Value) -> Value {
    for key in [PINNED, LAYOUT] {
        if personal[key].is_null() && account[key].is_object() {
            personal[key] = account[key].clone();
        }
    }
    personal
}

pub(super) fn validate_placements(key: &str, value: &Value) -> Result<()> {
    let map = value.as_object().context("enter a widget map")?;
    if key == PINNED {
        ensure!(map.iter().all(|(id, v)| !id.is_empty() && v.is_boolean()), "enter a boolean for each widget");
        return Ok(());
    }
    if let Some(id) = map.get("overrides") {
        matrix_sdk::ruma::EventId::parse(id.as_str().context("expected a layout event ID")?)?;
    }
    let Some(widgets) = map.get("widgets") else { return Ok(()) };
    let mut center = false;
    for (id, placement) in widgets.as_object().context("expected a widgets object")? {
        ensure!(!id.is_empty() && placement.is_object(), "invalid widget placement");
        if let Some(container) = placement.get("container") {
            ensure!(matches!(container.as_str(), Some("top" | "right" | "center")), "unknown widget container");
            if container == "center" {
                ensure!(!center, "only one widget can occupy the center");
                center = true;
            }
        }
        if let Some(index) = placement.get("index") {
            ensure!(index.is_i64(), "enter an integer widget index");
        }
        for field in ["width", "height"] {
            if let Some(percent) = placement.get(field) {
                ensure!(percent.as_f64().is_some_and(|v| (0.0..=100.0).contains(&v)), "invalid widget percentage");
            }
        }
    }
    Ok(())
}

pub(super) fn placement_settings(account: &Value, personal: &Value, writable: bool) -> Value {
    let mut settings = json!({});
    for (key, kind) in [(PINNED, "booleanMap"), (LAYOUT, "widgetLayout")] {
        let global = account[key].as_object().cloned().unwrap_or_default();
        settings[key] = json!({
            "type":kind, "scopes":["personal","account"], "default":{},
            "account":account[key], "personal":personal[key], "global":global,
            "effective":personal[key].as_object().unwrap_or(&global),
            "locked":!writable, "lockReason":"Widget placement requires a signed-in account and widgets enabled by the deployment.",
        });
    }
    settings
}

fn personal_layout<'a>(settings: &'a Value, shared: &Value) -> Option<&'a Value> {
    let layout = settings.get(LAYOUT)?;
    (shared["event_id"].is_null() || layout["overrides"] == shared["event_id"]).then_some(layout)
}

fn container(widget: &Widget, settings: &Value, shared: &Value) -> &'static str {
    let id = widget.id.as_str();
    let personal = personal_layout(settings, shared);
    match personal
        .and_then(|v| v["widgets"][id]["container"].as_str())
        .or_else(|| shared["content"]["widgets"][id]["container"].as_str())
    {
        Some("center") => "center",
        Some("top") => "top",
        None if widget.default_pinned || settings[PINNED][id] == true => "top",
        _ => "right",
    }
}

fn pinned(items: &[Widget], settings: &Value, shared: &Value) -> Vec<String> {
    let personal = personal_layout(settings, shared);
    let mut ordered = Vec::new();
    for widget in items {
        if container(widget, settings, shared) != "top" {
            continue;
        }
        let id = widget.id.as_str();
        let shared = &shared["content"]["widgets"][id];
        let personal = personal.map_or(&Value::Null, |v| &v["widgets"][id]);
        let index = personal["index"]
            .as_f64()
            .or(shared["index"].as_f64())
            .unwrap_or(if widget.default_pinned {
                f64::MIN
            } else {
                f64::MAX
            });
        ordered.push((index, id));
    }
    ordered.sort_by(|(a, x), (b, y)| a.total_cmp(b).then(x.cmp(y)));
    ordered
        .into_iter()
        .take(3)
        .map(|(_, id)| id.to_owned())
        .collect()
}

fn event_flags(content: &serde_json::Map<String, Value>) -> SettingFlags {
    content.iter().filter(|(id, _)| matrix_sdk::ruma::EventId::parse(id.as_str()).is_ok())
        .map(|(id, v)| (id.clone(), v.as_bool().unwrap_or(false))).collect()
}

async fn cached_approvals(room: &Room) -> Result<SettingFlags> {
    let data = room.account_data(ALLOWED_EVENT.into()).await?
        .map(|r| r.get_field("content")).transpose()?.flatten().unwrap_or_default();
    Ok(event_flags(&data))
}

impl super::Backend {
    fn approvals(&self, room: &Room, account: SettingFlags) -> SettingFlags {
        if !account.is_empty() { return account; }
        self.state.read().unwrap().appearance.allowed_widgets.get(room.room_id().as_str())
            .cloned().unwrap_or_default()
    }

    fn approved(&self, room: &Room, content: &serde_json::Map<String, Value>, event: &str, current: &Value) -> bool {
        self.approvals(room, event_flags(content)).get(event).copied()
            .unwrap_or(current["sender"] == room.own_user_id().as_str())
    }
}

impl super::Actor {
    pub(super) async fn widget_approvals(&self, id: &str, scope: &str, input: &str) -> Result<Value> {
        let account = self.account.as_ref().context("sign in first")?;
        let room = account.client.get_room(&matrix_sdk::ruma::RoomId::parse(id)?)
            .filter(|r| r.state() == matrix_sdk::RoomState::Joined).context("join the room first")?;
        let writable = !account.guest && self.deployment.setting_defaults.widgets != Some(false);
        let mut personal = cached_approvals(&room).await?;
        if scope != "read" {
            ensure!(writable, "widget approvals unavailable");
            let flags: Option<SettingFlags> = serde_json::from_str(input)?;
            if let Some(flags) = &flags {
                ensure!(flags.keys().all(|id| matrix_sdk::ruma::EventId::parse(id).is_ok()),
                    "expected a widget event ID");
            }
            match scope {
                "roomDevice" => {
                    let mut appearance = crate::appearance::Appearance::load(&account.directory)?;
                    if let Some(flags) = flags {
                        appearance.allowed_widgets.insert(id.into(), flags);
                    } else {
                        appearance.allowed_widgets.remove(id);
                    }
                    let saved = appearance.save(&account.directory)?;
                    self.handle.edit(|s| s.appearance = saved);
                }
                "personal" => {
                    let mut content = super::media_policy::room_account_content(&room, ALLOWED_EVENT).await?;
                    content.retain(|key, _| matrix_sdk::ruma::EventId::parse(key.as_str()).is_err());
                    personal = flags.unwrap_or_default();
                    content.extend(personal.iter().map(|(k, v)| (k.clone(), Value::Bool(*v))));
                    room.set_account_data_raw(ALLOWED_EVENT.into(),
                        matrix_sdk::ruma::serde::Raw::new(&content)?.cast_unchecked()).await?;
                }
                _ => anyhow::bail!("unknown widget approval scope"),
            }
        }
        let effective = self.handle.approvals(&room, personal.clone());
        if scope != "read" {
            self.handle.edit(|s| {
                if s.selection.room == id && let Some(widgets) = &mut s.room_widgets {
                    widgets.apply_approvals(&s.user, &effective);
                }
            });
        }
        let state = self.handle.state.read().unwrap();
        Ok(json!({
            "type":"booleanMap", "scopes":["personal","roomDevice"], "default":{},
            "personal":(!personal.is_empty()).then_some(personal),
            "roomDevice":state.appearance.allowed_widgets.get(id), "global":{}, "effective":effective,
            "locked":!writable, "lockReason":"Widget approvals require a signed-in account and widgets enabled by the deployment.",
        }))
    }
}

pub(super) async fn list(
    room: &Room,
    deployment: &crate::config::Deployment,
    backend: &super::Backend,
) -> Result<Option<RoomWidgets>> {
    if deployment.setting_defaults.widgets == Some(false) {
        return Ok(None);
    }
    let default_height_px = deployment.default_widget_container_height.unwrap_or(280);
    // Keep the Extensions entry available for sign-in, without applying a shared layout.
    if backend.state.read().unwrap().guest {
        return Ok(Some(RoomWidgets { default_height_px, ..Default::default() }));
    }
    let items = definitions(room, Some(&backend.media)).await?;
    let (pinned, pinned_widths, pinned_height, maximised) = if items.is_empty() {
        (Vec::new(), Vec::new(), None, None)
    } else {
        let (account, personal) = crate::preferences::cached_settings(room).await?;
        let settings = inherit_placements(&account, personal);
        let shared = match room.get_state_event(LAYOUT_EVENT.into(), "").await? {
            Some(matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync(raw)) => {
                raw.deserialize_as_unchecked::<Value>()?
            }
            _ => Value::Null,
        };
        let pinned = pinned(&items, &settings, &shared);
        let widths = widths(&pinned, &settings, &shared);
        let height = pinned_height(&pinned, &settings, &shared);
        let maximised = items
            .iter()
            .find(|w| container(w, &settings, &shared) == "center")
            .map(|w| w.id.clone());
        (pinned, widths, height, maximised)
    };
    let levels = room.power_levels_or_default().await;
    let mut widgets = RoomWidgets {
        can_edit: levels.user_can_send_state(room.own_user_id(), STATE_TYPE.into()),
        can_publish_layout: !items.is_empty()
            && levels.user_can_send_state(room.own_user_id(), LAYOUT_EVENT.into()),
        items,
        pinned,
        maximised,
        pinned_widths,
        pinned_height,
        default_height_px,
    };
    if !widgets.items.is_empty() {
        widgets.apply_approvals(room.own_user_id().as_str(), &backend.approvals(room, cached_approvals(room).await?));
    }
    Ok(Some(widgets))
}

pub enum LayoutChange {
    Pin(bool),
    Maximise,
    MoveLeft,
    MoveRight,
    ResizeDivider { neighbour: String, fraction: f64 },
    Height(f64),
}

fn pinned_height(pinned: &[String], settings: &Value, shared: &Value) -> Option<f64> {
    let personal = personal_layout(settings, shared);
    pinned
        .iter()
        .filter_map(|id| {
            personal
                .and_then(|v| v["widgets"][id]["height"].as_f64())
                .or_else(|| shared["content"]["widgets"][id]["height"].as_f64())
        })
        .reduce(f64::max)
        .map(|height| height.clamp(2., 100.))
}

// WidgetLayoutStore fills unspecified slots with 100, then redistributes the
// surplus or deficit equally, keeping every pinned widget at least 10% wide.
fn widths(ids: &[String], settings: &Value, shared: &Value) -> Vec<f64> {
    let personal = personal_layout(settings, shared);
    let mut widths: Vec<_> = ids
        .iter()
        .map(|id| {
            personal
                .and_then(|v| v["widgets"][id]["width"].as_f64())
                .or_else(|| shared["content"]["widgets"][id]["width"].as_f64())
                .unwrap_or(100.)
                .clamp(10., 100.)
        })
        .collect();
    if widths.is_empty() {
        return widths;
    }
    let adjustment = (100. - widths.iter().sum::<f64>()) / widths.len() as f64;
    for width in &mut widths {
        *width = (*width + adjustment).max(10.);
    }
    for _ in 0..widths.len() {
        let excess = widths.iter().sum::<f64>() - 100.;
        if excess < 0.000001 {
            break;
        }
        let count = widths.iter().filter(|w| **w > 10.).count();
        for width in widths.iter_mut().filter(|w| **w > 10.) {
            *width = (*width - excess / count as f64).max(10.);
        }
    }
    widths
}

async fn current_layouts(room: &Room) -> Result<(Value, Value, Value)> {
    use matrix_sdk::ruma::{
        api::client::state::get_state_event_for_key::v3::{Request, StateEventFormat},
        api::error::ErrorKind,
    };
    let mut request = Request::new(
        room.room_id().to_owned(),
        LAYOUT_EVENT.into(),
        String::new(),
    );
    request.format = StateEventFormat::Event;
    let shared: Value = match room.client().send(request).await {
        Ok(response) => response.into_event().deserialize_as_unchecked()?,
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => Value::Null,
        Err(e) => return Err(e.into()),
    };
    let settings =
        super::media_policy::room_account_content(room, crate::preferences::EVENT).await?;
    let account = Value::Object(crate::preferences::server_settings(&room.client()).await?);
    let personal = Value::Object(settings);
    let effective = inherit_placements(&account, personal.clone());
    Ok((personal, effective, shared))
}

pub(super) async fn change_layout(room: &Room, id: &str, change: LayoutChange) -> Result<()> {
    let items = definitions(room, None).await?;
    let widget = items
        .iter()
        .find(|w| w.id == id)
        .context("widget is no longer in this room")?;
    let (mut original, mut settings, shared) = current_layouts(room).await?;
    let mut current = pinned(&items, &settings, &shared);
    let personal = personal_layout(&settings, &shared);
    let stale = personal.is_none() && settings[LAYOUT].is_object();
    let mut updates = Vec::new();
    match change {
        LayoutChange::Pin(pin) => {
            if container(widget, &settings, &shared) == if pin { "top" } else { "right" } {
                return Ok(());
            }
            ensure!(!pin || current.len() < 3, "unpin a widget first");
            if pin {
                for w in &items {
                    let key = w.id.as_str();
                    if container(w, &settings, &shared) == "center" && key != id {
                        updates.push((key, "container", json!("right")));
                    }
                }
            }
            updates.push((id, "container", json!(if pin { "top" } else { "right" })));
        }
        LayoutChange::Maximise => {
            for w in &items {
                if w.id != id && container(w, &settings, &shared) != "right" {
                    updates.push((w.id.as_str(), "container", json!("right")));
                }
            }
            updates.push((id, "container", json!("center")));
        }
        LayoutChange::MoveLeft | LayoutChange::MoveRight => {
            let index = current
                .iter()
                .position(|w| w == id)
                .context("this widget is no longer pinned")?;
            let neighbour = if matches!(change, LayoutChange::MoveLeft) {
                index
                    .checked_sub(1)
                    .context("the widget is already first")?
            } else {
                ensure!(index + 1 < current.len(), "the widget is already last");
                index + 1
            };
            let widths = widths(&current, &settings, &shared);
            current.swap(index, neighbour);
            for (i, key) in current.iter().enumerate() {
                updates.push((key, "index", json!(i)));
                updates.push((key, "width", json!(widths[i])));
            }
        }
        LayoutChange::Height(height) => {
            ensure!((0.0..=100.0).contains(&height), "invalid widget height");
            ensure!(
                current.iter().any(|key| key == id),
                "the widget is no longer pinned"
            );
            for key in &current {
                updates.push((key, "height", json!(height.clamp(2., 100.))));
            }
        }
        LayoutChange::ResizeDivider {
            neighbour,
            fraction,
        } => {
            ensure!((0.0..=1.0).contains(&fraction), "invalid widget width");
            let left = current
                .windows(2)
                .position(|pair| pair[0] == id && pair[1] == neighbour)
                .context("the pinned widgets changed; resize them again")?;
            let mut widths = widths(&current, &settings, &shared);
            let pair = widths[left] + widths[left + 1];
            widths[left] = (pair * fraction).clamp(10., (pair - 10.).max(10.));
            widths[left + 1] = pair - widths[left];
            for (key, width) in current.iter().zip(widths) {
                updates.push((key, "width", json!(width)));
            }
        }
    }
    let layout = settings
        .as_object_mut()
        .unwrap()
        .entry(LAYOUT)
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid personal widget layout")?;
    if let Some(event_id) = shared["event_id"].as_str() {
        layout.insert("overrides".into(), event_id.into());
    } else {
        layout.remove("overrides");
    }
    let widgets = layout
        .entry("widgets")
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .context("invalid widget placements")?;
    if stale {
        // Keep extension fields, but don't revive placements from the previous shared layout.
        for placement in widgets.values_mut().filter_map(Value::as_object_mut) {
            for key in ["container", "index", "width", "height"] {
                placement.remove(key);
            }
        }
    }
    for (id, field, value) in updates {
        let placement = widgets
            .entry(id)
            .or_insert_with(|| json!({}))
            .as_object_mut()
            .context("invalid widget placement")?;
        placement.insert(field.into(), value);
    }
    use matrix_sdk::ruma::serde::Raw;
    original[LAYOUT] = settings[LAYOUT].take();
    room.set_account_data_raw(
        crate::preferences::EVENT.into(),
        Raw::new(&original)?.cast_unchecked(),
    )
    .await?;
    Ok(())
}

pub(super) async fn publish_layout(room: &Room) -> Result<()> {
    let (_, levels) = super::roles::read_levels(room).await?;
    ensure!(
        levels.user_can_send_state(room.own_user_id(), LAYOUT_EVENT.into()),
        "your role cannot set the room layout"
    );
    let items = definitions(room, None).await?;
    ensure!(!items.is_empty(), "there are no widgets in this room");
    let (_, settings, shared) = current_layouts(room).await?;
    let pinned = pinned(&items, &settings, &shared);
    let widths = widths(&pinned, &settings, &shared);
    let height = pinned_height(&pinned, &settings, &shared).map(f64::round);
    // Keep room extensions. Only the placement fields below are copied from personal data.
    let mut content = shared["content"].as_object().cloned().unwrap_or_default();
    let mut placements = serde_json::Map::new();
    for w in items {
        let previous = &shared["content"]["widgets"][&w.id];
        let mut placement = previous.as_object().cloned().unwrap_or_default();
        for key in ["index", "width", "height"] {
            placement.remove(key);
        }
        let container = if let Some(i) = pinned.iter().position(|id| *id == w.id) {
            placement.insert("width".into(), json!(widths[i].round() as u8));
            placement.insert("index".into(), json!(i));
            if let Some(height) = height {
                placement.insert("height".into(), json!(height as u8));
            }
            "top"
        } else if container(&w, &settings, &shared) == "center" {
            "center"
        } else {
            "right"
        };
        placement.insert("container".into(), container.into());
        placements.insert(w.id, placement.into());
    }
    content.insert("widgets".into(), placements.into());
    room.send_state_event_raw(LAYOUT_EVENT, "", Value::Object(content))
        .await?;
    Ok(())
}

pub(super) async fn current_definition(room: &Room, id: &str, event: &str) -> Result<Value> {
    use matrix_sdk::ruma::api::client::state::get_state_event_for_key::v3::{
        Request, StateEventFormat,
    };
    let mut request = Request::new(room.room_id().to_owned(), STATE_TYPE.into(), id.into());
    request.format = StateEventFormat::Event;
    let current = room.client().send(request).await?.into_event();
    ensure!(
        current.get_field::<String>("event_id")?.as_deref() == Some(event),
        "the widget changed; review it again"
    );
    Ok(current.deserialize_as_unchecked()?)
}

pub(super) async fn revoke_load(backend: &super::Backend, room: &Room, id: &str, event: &str) -> Result<()> {
    let current = current_definition(room, id, event).await?;
    let kind = current["content"]["type"].as_str().context("missing widget definition")?;
    ensure!(!matches!(kind, "jitsi" | "m.jitsi"), "local call widgets have no load approval");
    let mut allowed = super::media_policy::room_account_content(room, ALLOWED_EVENT).await?;
    ensure!(backend.approved(room, &allowed, event, &current),
        "this widget has no load approval");
    allowed.insert(event.into(), Value::Bool(false));
    room.set_account_data_raw(ALLOWED_EVENT.into(), matrix_sdk::ruma::serde::Raw::new(&allowed)?.cast_unchecked()).await?;
    Ok(())
}

// The open panel and an already connected manager can both outlive a grant.
pub(super) async fn can_modify(backend: &super::Backend, room: &Room) -> Result<bool> {
    use matrix_sdk::ruma::events::room::member::MembershipState;
    super::membership::check_current(room, room.own_user_id(), &MembershipState::Join).await?;
    let (_, levels) = super::roles::read_levels(room).await?;
    let allowed = levels.user_can_send_state(room.own_user_id(), STATE_TYPE.into());
    if !allowed {
        backend.edit(|s| s.deny_widget_changes(room.room_id()));
    }
    Ok(allowed)
}

pub(super) async fn editable_type(backend: &super::Backend, room: &Room, id: &str, event: &str, manager: &super::IntegrationManager,
    config: &crate::config::IntegrationManagerConfig) -> Result<String> {
    ensure!(can_modify(backend, room).await?, "your role cannot edit this widget");
    let definition = current_definition(room, id, event).await?;
    let content = &definition["content"];
    let url = reqwest::Url::parse(content["url"].as_str().context("missing widget URL")?)?;
    ensure!(loadable_url(&url) && manager.manages(&url, config), "this manager does not manage the widget");
    Ok(content["type"].as_str().context("missing widget type")?.to_owned())
}

pub(super) async fn check_approval(backend: &super::Backend, room: &Room, id: &str, event: &str) -> Result<()> {
    let current = current_definition(room, id, event).await?;
    let allowed = super::media_policy::room_account_content(room, ALLOWED_EVENT).await?;
    ensure!(backend.approved(room, &allowed, event, &current),
        "widget load approval withdrawn");
    Ok(())
}

pub(super) async fn load_url(backend: &super::Backend, room: &Room, id: &str, event: &str, reviewed: &str, grant: bool, dark: bool) -> Result<(reqwest::Url, matrix_sdk::widget::WidgetSettings)> {
    use matrix_sdk::widget::{ClientProperties, WidgetSettings};
    let current = current_definition(room, id, event).await?;
    let content = &current["content"];
    let kind = content["type"].as_str().context("missing widget definition")?;
    ensure!(!matches!(kind, "jitsi" | "m.jitsi"), "local call widgets use the call client");
    let raw = content["url"].as_str().context("missing widget URL")?;
    let settings = WidgetSettings::new(id.into(), false, raw)?;
    let url = settings.raw_url();
    ensure!(loadable_url(url) && url.origin().ascii_serialization() == reviewed, "unsupported widget origin");
    let mut allowed = super::media_policy::room_account_content(room, ALLOWED_EVENT).await?;
    let previous = backend.approved(room, &allowed, event, &current);
    ensure!(previous || grant, "load permission changed; review the widget again");
    let props = ClientProperties::new("chatrix", None, Some(if dark { "dark" } else { "light" }.into()));
    let expanded = settings.generate_webview_url(room, props).await?;
    ensure!(expanded.origin() == url.origin(), "widget URL changed origin");
    if !previous {
        allowed.insert(event.into(), true.into());
        room.set_account_data_raw(ALLOWED_EVENT.into(), matrix_sdk::ruma::serde::Raw::new(&allowed)?.cast_unchecked()).await?;
    }
    Ok((expanded, settings))
}

pub(super) async fn remove(backend: &super::Backend, room: &Room, id: String, event: &str) -> Result<()> {
    ensure!(can_modify(backend, room).await?, "your role cannot remove widgets from this room");
    current_definition(room, &id, event).await?;
    room.send_state_event_raw(STATE_TYPE, &id, json!({}))
        .await?;
    Ok(())
}

fn widget_url(input: &str) -> Result<String> {
    let input = input.trim();
    let url = if input.starts_with('<') {
        let html = Html::parse(input);
        let mut nodes = html.children();
        let node = nodes.next().context("enter a widget URL or one iframe")?;
        let iframe = node
            .as_element()
            .filter(|e| e.name.local.as_ref() == "iframe");
        ensure!(nodes.next().is_none(), "enter a single iframe");
        iframe
            .context("enter a widget URL or one iframe")?
            .attrs
            .borrow()
            .iter()
            .find(|a| a.name.local.as_ref() == "src")
            .map(|a| a.value.trim().to_owned())
            .context("the iframe needs a src URL")?
    } else {
        input.to_owned()
    };
    let parsed = reqwest::Url::parse(&url).context("enter an absolute HTTP or HTTPS widget URL")?;
    ensure!(
        matches!(parsed.scheme(), "http" | "https")
            && parsed.host().is_some()
            && parsed.username().is_empty()
            && parsed.password().is_none(),
        "enter an HTTP or HTTPS widget URL without credentials"
    );
    Ok(url)
}

pub(super) async fn add(backend: &super::Backend, room: &Room, input: &str) -> Result<()> {
    let url = widget_url(input)?;
    ensure!(can_modify(backend, room).await?, "your role cannot add widgets to this room");
    room.send_state_event_raw(
        STATE_TYPE,
        TransactionId::new().as_str(),
        json!({"type":"m.custom", "url":url, "name":"Custom", "data":{}}),
    )
    .await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::ruma::room_id;

    fn pinned_fern() -> super::super::State {
        let mut state = super::super::State::default();
        let room = room_id!("!garden:example.org");
        state.selection.room = room.to_string();
        state.room_widgets = Some(RoomWidgets {
            can_edit: true,
            can_publish_layout: true,
            pinned: vec!["fern".into()],
            items: vec![Widget {
                id: "fern".into(), event_id: "$fern".into(), kind: "m.custom".into(),
                name: "Fern".into(), origin: "https://widgets.example".into(),
                sender: "@alice:example.org".into(), avatar: None, url: None, default_pinned: false,
                can_load: true, can_revoke_load: true, can_edit_in_manager: true,
            }],
            ..Default::default()
        });
        state
    }

    #[test]
    fn inline_input_is_bound_to_the_approved_event_room_and_viewer() {
        use crate::widget_viewer::Inline;
        let mut state = pinned_fern();
        state.inline_widget = Some(Inline {
            viewer: "first".into(), event: "$fern".into(), room: state.selection.room.clone(),
            input: async_channel::bounded(1).0, mounted: Default::default(),
            frames: tokio::sync::watch::channel((0, None)).1,
        });
        assert!(Inline::accepts_input(&state, "first"));
        state.inline_widget.as_mut().unwrap().viewer = "second".into();
        assert!(!Inline::accepts_input(&state, "first"));
        assert!(Inline::accepts_input(&state, "second"));
        state.selection.room = "!other:example.org".into();
        assert!(!Inline::accepts_input(&state, "second"));
        state.selection.room = "!garden:example.org".into();
        state.room_widgets.as_mut().unwrap().items[0].can_revoke_load = false;
        assert!(!Inline::accepts_input(&state, "second"));
        state.room_widgets.as_mut().unwrap().items[0].can_revoke_load = true;
        state.room_widgets.as_mut().unwrap().items[0].event_id = "$replacement".into();
        assert!(!Inline::accepts_input(&state, "second"));
    }

    #[test]
    fn denied_widget_edit_keeps_layout_and_load_actions_in_the_selected_room() {
        let mut state = pinned_fern();
        let room = room_id!("!garden:example.org");
        state.deny_widget_changes(room_id!("!other:example.org"));
        assert!(state.room_widgets.as_ref().unwrap().edit_screen("$fern").is_some());
        state.deny_widget_changes(room);
        let widgets = state.room_widgets.unwrap();
        assert!(!widgets.can_edit);
        assert!(widgets.edit_screen("$fern").is_none());
        assert!(widgets.load_review("$fern").unwrap().allowed);
        assert!(widgets.can_publish_layout);
        assert_eq!(widgets.pinned, ["fern"]);
    }
}

use super::{Backend, State, widget_permissions::Provider, widgets};
use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use matrix_sdk::{Room, ruma::TransactionId};
use serde_json::{Value, json};
use std::time::Duration;
use tokio::sync::{mpsc, oneshot};

type Reply = oneshot::Sender<Option<String>>;

#[derive(Clone)]
pub(crate) struct Source {
    room: Room,
    session: String,
    event: String,
    widget: String,
    popout: reqwest::Url,
    screenshots: bool,
    requires_client: bool,
    sender: mpsc::Sender<Reply>,
    runtime: tokio::runtime::Handle,
}

impl State {
    fn loaded_widget(&self) -> Option<&Source> {
        let source = self.widget_source.as_ref()?;
        if self.setting_defaults.widgets == Some(false) || source.sender.is_closed()
            || self.selection.room != source.room.room_id().as_str()
            || !self.room_widgets.as_ref()?.load_review(&source.event)?.allowed {
            return None;
        }
        Some(source)
    }

    pub fn popout_event(&self) -> Option<&str> {
        let source = self.loaded_widget()?;
        (!source.requires_client && !self.guest
            && !matches!(self.room_list_page, super::RoomListPage::LinkedRoom(_))).then_some(&source.event)
    }

    pub fn screenshot_event(&self) -> Option<&str> {
        let source = self.loaded_widget()?;
        let enabled = self.appearance.widget_screenshots.or(self.preferences.widget_screenshots)
            .or(self.setting_defaults.widget_screenshots).unwrap_or(false);
        (source.screenshots && enabled && self.composer_available()).then_some(&source.event)
    }
}

impl Source {
    pub fn popout_url(&self, backend: &Backend) -> Result<&str> {
        let state = backend.state.read().unwrap();
        ensure!(state.popout_event() == Some(&self.event)
            && state.widget_source.as_ref().is_some_and(|s| s.sender.same_channel(&self.sender))
            && backend.media.session_id().as_ref() == Some(&self.session), "widget changed");
        Ok(self.popout.as_str())
    }
}

impl Backend {
    pub async fn prepare_widget_popout(&self, room: &str, event: &str) -> Result<Source> {
        let source = {
            let state = self.state.read().unwrap();
            ensure!(state.selection.room == room && state.popout_event() == Some(event),
                "widget popout unavailable");
            state.widget_source.clone().context("widget closed")?
        };
        let backend = self.clone();
        source.runtime.clone().spawn(async move {
            widgets::check_approval(&backend, &source.room, &source.widget, &source.event).await?;
            Ok(source)
        }).await?
    }

    pub async fn take_widget_screenshot(&self, room: String, event: String) -> Result<()> {
        let source = {
            let state = self.state.read().unwrap();
            ensure!(state.selection.room == room && state.screenshot_event() == Some(&event),
                "widget screenshots unavailable");
            state.widget_source.clone().context("widget closed")?
        };
        let (reply, result) = oneshot::channel();
        source.sender.try_send(reply).map_err(|_| anyhow::anyhow!("widget busy or closed"))?;
        // The mod runs on GPUI's executor. Use the viewer's runtime for the
        // response deadline and the Matrix request, without blocking sync.
        let current = source.clone();
        let backend = self.clone();
        let file = source.runtime.spawn(async move {
            let encoded = tokio::time::timeout(Duration::from_secs(15), result).await
                .context("widget screenshot timed out")?.context("widget closed or busy")?
                .context("widget did not return an image")?;
            let file = tokio::task::spawn_blocking(move || {
                crate::media::Attachment::widget_image(&STANDARD.decode(encoded)?)
            }).await??;
            widgets::check_approval(&backend, &current.room, &current.widget, &current.event).await?;
            Ok::<_, anyhow::Error>(file)
        }).await??;
        let state = self.state.read().unwrap();
        ensure!(state.screenshot_event() == Some(&event)
            && state.widget_source.as_ref().is_some_and(|s| s.sender.same_channel(&source.sender)),
            "widget changed");
        self.media.stage_widget_image(&source.session, room, file)
    }
}

fn standalone_url(mut url: reqwest::Url) -> reqwest::Url {
    let embed = |key: &str| matches!(key, "parentUrl" | "widgetId" | "scalar_token");
    if url.query_pairs().any(|(key, _)| embed(&key)) {
        let original = url.clone();
        url.set_query(None);
        for (key, value) in original.query_pairs().filter(|(key, _)| !embed(key)) {
            url.query_pairs_mut().append_pair(&key, &value);
        }
    }
    url
}

/// One relay per viewer. A replacement gets a new channel, even for the same widget.
pub(crate) struct Relay {
    backend: Backend,
    source: Source,
    requests: mpsc::Receiver<Reply>,
    pending: Option<(String, Reply)>,
}

impl Relay {
    pub fn new(provider: &Provider, event: String, url: reqwest::Url) -> Self {
        let (sender, requests) = mpsc::channel(1);
        let source = Source {
            room: provider.room.clone(),
            session: provider.session.clone(),
            widget: provider.settings.widget_id().into(),
            popout: standalone_url(url),
            screenshots: false,
            requires_client: true,
            runtime: tokio::runtime::Handle::current(),
            event,
            sender,
        };
        Self { backend: provider.backend.clone(), source, requests, pending: None }
    }

    pub fn register(&mut self, capabilities: &Value) {
        self.source.screenshots = capabilities["screenshots"] == true;
        self.source.requires_client = capabilities["requiresClient"] != false;
        self.backend.edit(|s| s.widget_source = Some(self.source.clone()));
    }

    pub async fn next(&mut self) -> Value {
        loop {
            let Some(reply) = self.requests.recv().await else { unreachable!() };
            if self.pending.as_ref().is_some_and(|(_, prev)| !prev.is_closed()) { continue; }
            let id = TransactionId::new().to_string();
            self.pending = Some((id.clone(), reply));
            return json!({"api":"toWidget", "action":"screenshot", "widgetId":self.source.widget,
                "requestId":id, "data":{}});
        }
    }

    pub fn receive(&mut self, message: &Value) {
        if self.pending.as_ref().is_some_and(|(id, _)| message["requestId"] == *id)
            && let Some((_, reply)) = self.pending.take()
        {
            let _ = reply.send(message["image"].as_str().map(str::to_owned));
        }
    }
}

impl Drop for Relay {
    fn drop(&mut self) {
        self.backend.edit(|s| {
            if s.widget_source.as_ref().is_some_and(|old| old.sender.same_channel(&self.source.sender)) {
                s.widget_source = None;
            }
        });
    }
}

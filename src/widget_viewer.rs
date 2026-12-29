use crate::backend::widget_permissions::{Instance, PromptKind};
use anyhow::{Context, Result, ensure};
use reqwest::Url;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{io::BufRead, process::Stdio};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt},
    process::Child,
};

#[derive(Serialize, Deserialize)]
struct Page {
    name: String,
    url: String,
    manager: bool,
    picker: bool,
}

pub fn loadable_url(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
        && url.username().is_empty()
        && url.password().is_none()
        && url.host_str().is_some_and(|host| {
            host.bytes().all(|c| {
                c.is_ascii_alphanumeric() || matches!(c, b'.' | b'-' | b'_' | b':' | b'[' | b']')
            })
        })
}

pub struct Viewer {
    room: String,
    content: Source,
    session: String,
    child: Child,
    id: String,
    relay: Option<tokio::task::JoinHandle<()>>,
}

impl Drop for Viewer {
    fn drop(&mut self) {
        if let Some(task) = self.relay.take() {
            task.abort();
        }
    }
}

pub enum Content {
    Widget(crate::backend::widget_permissions::Provider),
    Manager(crate::backend::IntegrationManager, crate::backend::ManagerScreen),
}

enum Source {
    Widget(Instance),
    Manager(crate::backend::IntegrationManager, crate::backend::ManagerScreen),
}

impl Viewer {
    pub fn manager(&mut self, id: &str) -> Option<(&str, &crate::backend::IntegrationManager, &mut crate::backend::ManagerScreen)> {
        match &mut self.content {
            Source::Manager(manager, screen) if self.id == id => Some((&self.room, manager, screen)),
            _ => None,
        }
    }
    pub fn is_widget(&self, event: &str) -> bool {
        matches!(&self.content, Source::Widget(Instance::Room(id)) if id == event)
    }
    pub async fn open(
        room: String,
        content: Content,
        session: String,
        url: Url,
        name: &str,
        backend: &crate::backend::Backend,
    ) -> Result<Self> {
        let mut child = tokio::process::Command::new(std::env::current_exe()?)
            .arg("--widget-viewer")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()?;
        let mut message = serde_json::to_vec(&Page {
            name: name.into(),
            url: url.to_string(),
            manager: matches!(content, Content::Manager(..)),
            picker: matches!(&content, Content::Widget(p) if matches!(p.instance, Instance::Picker(..))),
        })?;
        message.push(b'\n');
        child
            .stdin
            .as_mut()
            .context("missing widget pipe")?
            .write_all(&message)
            .await?;
        let output = child
            .stdout
            .take()
            .context("missing widget startup response")?;
        let mut lines = tokio::io::BufReader::new(output).lines();
        let ready =
            tokio::time::timeout(std::time::Duration::from_secs(10), lines.next_line()).await??;
        ensure!(
            ready.as_deref() == Some("ready"),
            "could not open the widget window"
        );
        let id = matrix_sdk::ruma::TransactionId::new().to_string();
        let mut input = child.stdin.take().context("missing webview pipe")?;
        let (content, relay) = match content {
            Content::Manager(manager, screen) => {
                let backend = backend.clone();
                let viewer_id = id.clone();
                let host = manager.ui_host().to_owned();
                let selected_room = room.clone();
                let own = backend.state.read().unwrap().user.clone();
                let relay = tokio::spawn(async move {
                    while let Ok(Some(line)) = lines.next_line().await {
                        let Ok(message) = serde_json::from_str::<ManagerRequest>(&line) else {
                            break;
                        };
                        let req = &message.request;
                        let prompt = match req["action"].as_str() {
                            Some("get_open_id_token") if req["room_id"].is_null() => Some(PromptKind::ManagerIdentity),
                            Some("set_bot_power") if req["room_id"] == selected_room && req["user_id"] == own && req["ignoreIfGreater"] != true =>
                                req["level"].as_i64().filter(|n| *n >= 0).map(|level| PromptKind::OwnPower { level }),
                            _ => None,
                        };
                        let approved = if let Some(prompt) = prompt {
                            backend.ask_widget("Integration manager".into(), host.clone(), selected_room.clone(), prompt)
                                .await.is_ok_and(|d| d.approve)
                        } else { false };
                        let result = backend
                            .request(crate::backend::Command::ManagerRequest {
                                viewer: viewer_id.clone(),
                                request: message.request,
                                approved,
                            })
                            .await
                            .unwrap_or_else(|e| json!({"error":{"message":e.to_string()}}));
                        let response = json!([message.id, result]).to_string() + "\n";
                        if input.write_all(response.as_bytes()).await.is_err() {
                            break;
                        }
                    }
                });
                (Source::Manager(manager, screen), relay)
            }
            Content::Widget(provider) => {
                let instance = provider.instance.clone();
                let room_id = provider.room.room_id().to_owned();
                let active = instance.clone();
                let mut widget = match &instance {
                    Instance::Room(event) => Some(crate::backend::widget_relay::Relay::new(&provider, event.clone(), url)),
                    Instance::Picker(..) => None,
                };
                let backend = backend.clone();
                let session_id = session.clone();
                let client = provider.room.client();
                let (driver, handle) =
                    matrix_sdk::widget::WidgetDriver::new(provider.settings.clone());
                let relay = tokio::spawn(async move {
                    let run = driver.run(provider.room.clone(), provider);
                    tokio::pin!(run);
                    let mut selection = None;
                    loop {
                        tokio::select! {
                            _ = &mut run => break,
                            request = async {
                                match &mut widget {
                                    Some(relay) => relay.next().await,
                                    None => std::future::pending().await,
                                }
                            } => {
                                if input.write_all((request.to_string() + "\n").as_bytes()).await.is_err() { break; }
                            }
                            next = lines.next_line() => {
                                let Ok(Some(message)) = next else { break };
                                if let Some(data) = message.strip_prefix("snapshot:") {
                                    if let Some(relay) = &mut widget
                                        && let Ok(snapshot) = serde_json::from_str::<Value>(data)
                                    {
                                        if snapshot["ready"] == true { relay.register(&snapshot); }
                                        else { relay.receive(&snapshot); }
                                    }
                                    continue;
                                }
                                let Ok(mut request) = serde_json::from_str::<Value>(&message) else { continue };
                                if request["api"] == "fromWidget" && request.get("response").is_none()
                                    && let Some(target) = request["data"]["room_id"].as_str()
                                    && target != room_id.as_str()
                                {
                                    request["response"] = json!({"error":{"message":"This widget is only approved for its open room"}});
                                    if input.write_all((request.to_string() + "\n").as_bytes()).await.is_err() { break; }
                                    continue;
                                }
                                if request["api"] == "fromWidget" && request["action"] == "send_event"
                                    && request["data"]["type"] == "m.sticker" && request.get("response").is_none()
                                    && let Instance::Picker(picker, target) = &active
                                {
                                    let prepare: Result<()> = async {
                                        ensure!(selection.is_none(), "a sticker is already being sent");
                                        picker.check(&client).await?;
                                        ensure!(backend.media.session_id().as_ref() == Some(&session_id)
                                            && active.active(&backend.state.read().unwrap()), "sticker picker has closed");
                                        ensure!(request["data"]["state_key"].is_null(), "stickers are timeline events");
                                        crate::backend::stickers::sticker_content(&mut request["data"]["content"], target)
                                    }.await;
                                    if let Err(error) = prepare {
                                        request["response"] = json!({"error":{"message":error.to_string()}});
                                        if input.write_all((request.to_string() + "\n").as_bytes()).await.is_err() { break; }
                                    } else {
                                        selection = request["requestId"].as_str().map(str::to_owned);
                                        if !handle.send(request.to_string()) { break; }
                                    }
                                } else if !handle.send(message) { break; }
                            }
                            next = handle.recv() => {
                                let Some(message) = next else { break };
                                if let Some(id) = &selection
                                    && let Ok(msg) = serde_json::from_str::<Value>(&message)
                                    && msg["requestId"].as_str() == Some(id) && msg["response"]["error"].is_object()
                                { selection = None; }
                                if input.write_all((message + "\n").as_bytes()).await.is_err() { break; }
                            }
                        }
                    }
                });
                (Source::Widget(instance), relay)
            }
        };
        Ok(Self {
            room,
            content,
            session,
            child,
            id,
            relay: Some(relay),
        })
    }

    pub fn active(&mut self, backend: &crate::backend::Backend) -> Result<bool> {
        if let Some(status) = self.child.try_wait()? {
            ensure!(status.success(), "renderer exited with {status}");
            return Ok(false);
        }
        let state = backend.state.read().unwrap();
        Ok(backend.media.session_id().as_ref() == Some(&self.session)
            && state.selection.room == self.room
            && match &self.content {
                Source::Widget(instance) => instance.active(&state),
                Source::Manager(manager, _) => {
                    state.integration_provisioning != Some(false)
                        && state.integration_manager.as_ref() == Some(manager)
                }
            })
    }
}

#[derive(Deserialize, Serialize)]
struct ManagerRequest {
    id: u64,
    request: Value,
}

/// This process owns only the webview. EOF from the chat process closes it even
/// when the main window exited without running Rust destructors.
pub fn run() -> Result<()> {
    use tao::{
        event::{Event, WindowEvent},
        event_loop::{ControlFlow, EventLoopBuilder},
        window::WindowBuilder,
    };
    use wry::{NewWindowResponse, PermissionResponse, WebViewBuilder};
    let mut line = String::new();
    std::io::stdin().lock().read_line(&mut line)?;
    let page: Page = serde_json::from_str(&line)?;
    let url = Url::parse(&page.url)?;
    ensure!(loadable_url(&url), "unsupported widget URL");
    let origin = url.origin().ascii_serialization();
    let event_loop = EventLoopBuilder::<Option<Value>>::with_user_event().build();
    let close = event_loop.create_proxy();
    let window = WindowBuilder::new()
        .with_title(format!("Chatrix widget · {} · {origin}", page.name))
        .with_inner_size(tao::dpi::LogicalSize::new(720., 480.))
        .build(&event_loop)?;
    // Keep an app-owned outer document. The widget can neither navigate that
    // document nor open another window. Only the reviewed origin may be framed.
    let src = url
        .as_str()
        .replace('&', "&amp;")
        .replace('"', "&quot;")
        .replace('<', "&lt;");
    let nonce = matrix_sdk::ruma::TransactionId::new().to_string();
    let key = matrix_sdk::ruma::TransactionId::new().to_string();
    let script = if page.manager {
        include_str!("manager_frame.js")
    } else {
        include_str!("widget_frame.js")
    };
    let html = format!(
        r#"<!doctype html><meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src {origin}; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; base-uri 'none'">
<style>html,body,iframe{{width:100%;height:100%;border:0;margin:0;display:block}}</style>
<script nonce="{nonce}" data-origin="{origin}" data-picker="{picker}" data-key="{key}">{script}</script>
<iframe title="Widget content" sandbox="allow-scripts allow-same-origin allow-forms" referrerpolicy="no-referrer" src="{src}"></iframe>"#,
        picker = page.picker
    );
    let builder = WebViewBuilder::new()
        .with_incognito(true)
        .with_html(html)
        .with_permission_handler(|_| PermissionResponse::Deny)
        .with_download_started_handler(|_, _| false)
        .with_new_window_req_handler(|_, _| NewWindowResponse::Deny);
    let builder = builder.with_ipc_handler(move |message| {
        // Some webviews also expose IPC in subframes. Only the outer document has the key.
        if message.body().len() <= 12 * 1024 * 1024
            && let Ok(data) = serde_json::from_str::<Value>(message.body())
            && data["key"].as_str() == Some(&key)
        {
            if !page.manager && !page.picker && data["snapshot"].is_object() {
                println!("snapshot:{}", data["snapshot"]);
            } else if message.body().len() > 256 * 1024 {
                return;
            } else if page.picker && data["close"] == true {
                let _ = close.send_event(None);
            } else if page.manager {
                if let Ok(request) = serde_json::from_value::<ManagerRequest>(data) {
                    println!(
                        "{}",
                        serde_json::to_string(&request).expect("JSON manager request")
                    );
                }
            } else if data["request"].is_object() {
                println!("{}", data["request"]);
            }
        }
    });
    #[cfg(target_os = "linux")]
    let view = {
        use tao::platform::unix::WindowExtUnix;
        use wry::WebViewBuilderExtUnix;
        builder.build_gtk(
            window
                .default_vbox()
                .context("missing widget window container")?,
        )?
    };
    #[cfg(not(target_os = "linux"))]
    let view = builder.build(&window)?;
    let proxy = event_loop.create_proxy();
    std::thread::spawn(move || {
        for line in std::io::stdin().lock().lines().map_while(Result::ok) {
            let Ok(response) = serde_json::from_str(&line) else {
                break;
            };
            if proxy.send_event(Some(response)).is_err() {
                return;
            }
        }
        let _ = proxy.send_event(None);
    });
    println!("ready");
    event_loop.run(move |event, _, flow| {
        let _ = (&window, &view);
        *flow = match event {
            Event::UserEvent(Some(message)) => {
                let callback = if page.manager {
                    "chatrixManagerReply(..."
                } else {
                    "chatrixWidgetMessage("
                };
                let _ = view.evaluate_script(&format!("window.{callback}{message})"));
                ControlFlow::Wait
            }
            Event::UserEvent(None)
            | Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => ControlFlow::Exit,
            _ => ControlFlow::Wait,
        };
    })
}

use anyhow::{Context, Result, ensure};
use reqwest::Url;
use serde::{Deserialize, Serialize};
use std::{io::BufRead, process::Stdio};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt},
    process::Child,
};

#[derive(Serialize, Deserialize)]
struct Page {
    name: String,
    url: String,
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
    content: Content,
    session: String,
    child: Child,
}

pub enum Content {
    Widget(String),
    Manager(crate::backend::IntegrationManager),
}

impl Viewer {
    pub fn is_widget(&self, event: &str) -> bool {
        matches!(&self.content, Content::Widget(id) if id == event)
    }
    pub async fn open(
        room: String,
        content: Content,
        session: String,
        url: Url,
        name: &str,
    ) -> Result<Self> {
        let mut child = tokio::process::Command::new(std::env::current_exe()?)
            .arg("--widget-viewer")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()?;
        let mut message = serde_json::to_vec(&Page {
            name: name.into(),
            url: url.into(),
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
        let ready = tokio::time::timeout(
            std::time::Duration::from_secs(10),
            tokio::io::BufReader::new(output).lines().next_line(),
        )
        .await??;
        ensure!(
            ready.as_deref() == Some("ready"),
            "could not open the widget window"
        );
        Ok(Self {
            room,
            content,
            session,
            child,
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
                Content::Widget(event) => state
                    .room_widgets
                    .as_ref()
                    .and_then(|w| w.load_review(event))
                    .is_some_and(|w| w.allowed),
                Content::Manager(manager) => {
                    state.integration_provisioning != Some(false)
                        && state.integration_manager.as_ref() == Some(manager)
                }
            })
    }
}

/// This process owns only the webview. EOF from the chat process closes it even
/// when the main window exited without running Rust destructors.
pub fn run() -> Result<()> {
    use std::io::Read;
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
    let event_loop = EventLoopBuilder::<()>::with_user_event().build();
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
    let html = format!(
        r#"<!doctype html><meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src {origin}; style-src 'unsafe-inline'; base-uri 'none'">
<style>html,body,iframe{{width:100%;height:100%;border:0;margin:0;display:block}}</style>
<iframe title="Widget content" sandbox="allow-scripts allow-same-origin allow-forms" referrerpolicy="no-referrer" src="{src}"></iframe>"#
    );
    let builder = WebViewBuilder::new()
        .with_incognito(true)
        .with_html(html)
        .with_permission_handler(|_| PermissionResponse::Deny)
        .with_download_started_handler(|_, _| false)
        .with_new_window_req_handler(|_, _| NewWindowResponse::Deny);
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
        let _ = std::io::stdin().read(&mut [0u8]);
        let _ = proxy.send_event(());
    });
    println!("ready");
    event_loop.run(move |event, _, flow| {
        let _ = (&window, &view);
        *flow = match event {
            Event::UserEvent(())
            | Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => ControlFlow::Exit,
            _ => ControlFlow::Wait,
        };
    })
}

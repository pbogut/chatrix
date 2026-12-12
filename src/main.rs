#![recursion_limit = "512"]
mod activation;
mod appearance;
mod timezone;
mod backend;
mod bridge;
mod config;
mod desktop;
mod diagnostics;
#[cfg(test)]
mod live_tests;
mod media;
mod mentions;
mod spoilers;
mod spelling;
mod preferences;
mod session;
mod sections;
mod updates;
mod window;
mod widget_viewer;

use anyhow::{Result, ensure};
use gpui::{AppContext, Bounds, WindowBounds, WindowOptions, px, size};

fn main() -> Result<()> {
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--widget-viewer")) {
        return widget_viewer::run();
    }
    use tracing_subscriber::{filter::LevelFilter, prelude::*};
    let stderr = tracing_subscriber::fmt::layer().with_writer(std::io::stderr)
        .with_filter(tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "error,chatrix::debug=debug".into()));
    tracing_subscriber::registry()
        .with(stderr)
        .with(diagnostics::DiagnosticLog.with_filter(LevelFilter::WARN))
        .init();
    let home = config::directory("CHATRIX_CONFIG_DIR", "XDG_CONFIG_HOME", ".config")?;
    let data = config::directory("CHATRIX_DATA_DIR", "XDG_DATA_HOME", ".local/share")?;
    std::fs::create_dir_all(&data)?;
    let mut args = std::env::args().skip(1);
    let first = args.next();
    let minimised = first.as_deref() == Some("--minimised");
    let link = if minimised { None } else { first };
    ensure!(
        args.next().is_none()
            && link
                .as_ref()
                .is_none_or(|s| s.starts_with("matrix:") || s.starts_with("https://matrix.to/#/")),
        "usage: chatrix [--minimised | Matrix link]"
    );
    let (open_link, links) = async_channel::unbounded();
    let Some(_instance) = activation::acquire(&data, link.as_deref(), open_link.clone())? else {
        return Ok(());
    };
    config::install(&home)?;
    #[cfg(target_os = "linux")]
    if let Ok(settings) = desktop::WindowSettings::load(&data) {
        gpui_wgpu::WgpuContext::prefer_software_renderer(!settings.hardware_acceleration());
    }
    let rt = tokio::runtime::Runtime::new()?;
    let (backend, changed) =
        backend::Backend::start(data, config::Deployment::load(&home)?, rt.handle());
    let media = backend.media.clone();
    let app = gpui_platform::application().with_assets(media::Assets {
        app: herdr_shell::AppAssets::new(home.clone()),
        media: backend.media.clone(),
    });
    app.text_system().add_fonts(vec![std::borrow::Cow::Borrowed(
        include_bytes!("../defaults/fonts/TwemojiMozilla-colr.ttf"),
    )])?;
    app.on_open_urls(move |urls| {
        for url in urls {
            let _ = open_link.try_send(url);
        }
    });
    app.run(move |cx| {
        cx.set_app_identity("org.chatrix.Chatrix", "Chatrix");
        let flush = backend.clone();
        cx.on_app_quit(move |_| {
            let backend = flush.clone();
            async move { backend.flush().await }
        }).detach();
        herdr_shell::init(cx);
        let options = WindowOptions {
            window_bounds: Some(WindowBounds::Windowed(Bounds::centered(
                None,
                size(px(1120.), px(740.)),
                cx,
            ))),
            app_id: Some("chatrix".into()),
            focus: !minimised,
            ..Default::default()
        };
        cx.open_window(options, |window, cx| {
            if minimised {
                window.on_next_frame(|window, _| window.minimize_window());
            }
            cx.new(|cx| {
                window::ChatWindow::new(home, backend, changed, links, window, cx)
                    .expect("open Chatrix window")
            })
        })
        .expect("create GPUI window");
        cx.on_window_closed(|cx, _| {
            if cx.windows().is_empty() {
                cx.quit();
            }
        })
        .detach();
        if !minimised {
            cx.activate(true);
        }
    });
    media.stop_playback();
    Ok(())
}

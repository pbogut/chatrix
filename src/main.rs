#![recursion_limit = "512"]
mod appearance;
mod backend;
mod bridge;
mod config;
mod desktop;
#[cfg(test)]
mod live_tests;
mod media;
mod preferences;
mod session;
mod window;

use anyhow::{Context, Result};
use gpui::{AppContext, Bounds, WindowBounds, WindowOptions, px, size};

fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "error".into()),
        )
        .with_writer(std::io::stderr)
        .init();
    let home = config::directory("CHATRIX_CONFIG_DIR", "XDG_CONFIG_HOME", ".config")?;
    let data = config::directory("CHATRIX_DATA_DIR", "XDG_DATA_HOME", ".local/share")?;
    std::fs::create_dir_all(&data)?;
    let lock = std::fs::File::create(data.join("client.lock"))?;
    lock.try_lock()
        .context("another Chatrix instance is using this data directory")?;
    config::install(&home)?;
    let rt = tokio::runtime::Runtime::new()?;
    let (backend, changed) =
        backend::Backend::start(data, config::Deployment::load(&home)?, rt.handle());
    gpui_platform::application()
        .with_assets(media::Assets {
            app: herdr_shell::AppAssets::new(home.clone()),
            media: backend.media.clone(),
        })
        .run(move |cx| {
            cx.set_app_identity("org.chatrix.Chatrix", "Chatrix");
            herdr_shell::init(cx);
            let options = WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(Bounds::centered(
                    None,
                    size(px(1120.), px(740.)),
                    cx,
                ))),
                app_id: Some("chatrix".into()),
                ..Default::default()
            };
            cx.open_window(options, |window, cx| {
                cx.new(|cx| {
                    window::ChatWindow::new(home, backend, changed, window, cx)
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
            cx.activate(true);
        });
    Ok(())
}

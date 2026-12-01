use ashpd::zbus::{Connection, fdo::DBusProxy, names::BusName};
use async_channel::Sender;
use futures_util::StreamExt;
use gpui::{Context, Window};
use ksni::{MenuItem, Tray, TrayMethods, menu::StandardItem};
use tokio::sync::watch;

use super::ChatWindow;

enum Request {
    Toggle,
    Quit,
    Available(bool),
}

struct TrayItem {
    requests: Sender<Request>,
    icon: ksni::Icon,
}

impl Tray for TrayItem {
    fn id(&self) -> String {
        "chatrix".into()
    }
    fn title(&self) -> String {
        "Chatrix".into()
    }
    fn icon_pixmap(&self) -> Vec<ksni::Icon> {
        vec![self.icon.clone()]
    }
    fn tool_tip(&self) -> ksni::ToolTip {
        ksni::ToolTip {
            title: self.title(),
            ..Default::default()
        }
    }

    fn menu(&self) -> Vec<MenuItem<Self>> {
        vec![
            StandardItem {
                label: "Show/Hide".into(),
                activate: Box::new(|item: &mut Self| {
                    let _ = item.requests.try_send(Request::Toggle);
                }),
                ..Default::default()
            }
            .into(),
            MenuItem::Separator,
            StandardItem {
                label: "Quit".into(),
                activate: Box::new(|item: &mut Self| {
                    let _ = item.requests.try_send(Request::Quit);
                }),
                ..Default::default()
            }
            .into(),
        ]
    }
    fn activate(&mut self, _: i32, _: i32) {
        let _ = self.requests.try_send(Request::Toggle);
    }
}

async fn run_item(item: TrayItem, mut settings: watch::Receiver<bool>) -> anyhow::Result<()> {
    const WATCHER: &str = "org.kde.StatusNotifierWatcher";
    let connection = Connection::session().await?;
    let bus = DBusProxy::new(&connection).await?;
    let mut changes = bus
        .receive_name_owner_changed_with_args(&[(0, WATCHER)])
        .await?;
    loop {
        let enabled = *settings.borrow_and_update();
        let mut handle = None;
        let owned = bus.name_has_owner(BusName::try_from(WATCHER)?).await?;
        if enabled && owned {
            let tray = TrayItem {
                requests: item.requests.clone(),
                icon: item.icon.clone(),
            };
            match tray.spawn().await {
                Ok(registered) => {
                    let _ = item.requests.try_send(Request::Available(true));
                    handle = Some(registered);
                }
                Err(error) => tracing::warn!(%error, "could not register tray icon"),
            }
        }
        let closed = tokio::select! {
            result = settings.changed() => result.is_err(),
            signal = changes.next() => signal.is_none(),
        };
        if let Some(handle) = handle {
            let _ = item.requests.try_send(Request::Available(false));
            handle.shutdown().await;
        }
        if closed {
            break;
        }
    }
    Ok(())
}

pub(super) struct Controller {
    enabled: watch::Sender<bool>,
    available: bool,
    hidden: bool,
}

impl Controller {
    pub fn new(window: &mut Window, cx: &mut Context<ChatWindow>) -> Self {
        let (enabled, settings) = watch::channel(false);
        let (requests, events) = async_channel::unbounded();
        let image = cx
            .svg_renderer()
            .render_single_frame(include_bytes!("../../defaults/icons/chat.svg"), 1.)
            .expect("bundled chat icon");
        let size = image.size(0);
        let icon = ksni::Icon {
            width: size.width.into(),
            height: size.height.into(),
            data: image
                .as_bytes(0)
                .expect("chat icon pixels")
                .chunks_exact(4)
                .flat_map(|pixel| [pixel[3], 0x13, 0x9d, 0x81])
                .collect(),
        };
        cx.background_executor()
            .spawn(async move {
                if let Err(error) = run_item(TrayItem { requests, icon }, settings).await {
                    tracing::debug!(%error, "tray service unavailable");
                }
            })
            .detach();
        cx.spawn_in(window, async move |this, cx| {
            while let Ok(event) = events.recv().await {
                if this
                    .update_in(cx, |this, window, cx| match event {
                        Request::Available(online) => {
                            this.tray.available = online;
                            if !online && this.tray.hidden {
                                this.tray.hidden = false;
                                window.activate_window();
                            }
                        }
                        Request::Toggle if this.tray.available && *this.tray.enabled.borrow() => {
                            if window.is_window_active() && !this.tray.hidden {
                                this.tray.hide_on_close(window);
                            } else {
                                this.tray.hidden = false;
                                window.activate_window();
                            }
                        }
                        Request::Quit => cx.quit(),
                        Request::Toggle => {}
                    })
                    .is_err()
                {
                    break;
                }
            }
        })
        .detach();
        let view = cx.weak_entity();
        window.on_window_should_close(cx, move |window, cx| {
            view.update(cx, |this, _| !this.tray.hide_on_close(window))
                .unwrap_or(true)
        });
        cx.observe_window_activation(window, |this, window, _| {
            if window.is_window_active() && window.is_visible() {
                this.tray.hidden = false;
            }
        })
        .detach();
        Self {
            enabled,
            available: false,
            hidden: false,
        }
    }

    pub fn set_enabled(&self, enabled: bool) {
        self.enabled.send_if_modified(|previous| {
            let changed = *previous != enabled;
            *previous = enabled;
            changed
        });
    }

    pub fn hide_on_close(&mut self, window: &Window) -> bool {
        if !self.available || !*self.enabled.borrow() {
            return false;
        }
        self.hidden = true;
        window.hide_window();
        true
    }
}

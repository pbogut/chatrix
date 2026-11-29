use crate::{
    backend::Backend,
    bridge,
    config::{self, Kind, Node, Size},
};
use anyhow::{Context as _, Result};
use gpui::{prelude::*, *};
use herdr_shell::{
    ShellRoot, ShellRuntime, Watcher,
    policy::{self, Policy},
};
use notify::Watcher as _;
use std::{collections::BTreeMap, fs, path::PathBuf, rc::Rc};

struct Panel {
    path: PathBuf,
    root: Entity<ShellRoot>,
    _watch: Watcher,
}
pub struct ChatWindow {
    backend: Backend,
    home: PathBuf,
    runtime: Rc<ShellRuntime>,
    frame_runtime: Rc<ShellRuntime>,
    frame_dir: tempfile::TempDir,
    frame: Option<Entity<ShellRoot>>,
    device: String,
    show_settings: bool,
    frame_tx: async_channel::Sender<bool>,
    layout: Node,
    panels: BTreeMap<String, Panel>,
    error: String,
    _layout_watch: notify::RecommendedWatcher,
    tasks: Vec<Task<()>>,
}
impl ChatWindow {
    pub fn new(
        home: PathBuf,
        backend: Backend,
        changed: async_channel::Receiver<()>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Result<Self> {
        let runtime = ShellRuntime::new(cx)?;
        let frame_runtime = ShellRuntime::new_isolated()?;
        let frame_dir = tempfile::Builder::new()
            .prefix("chatrix-account-")
            .tempdir()?;
        config::write_file(
            &frame_dir.path().join("main.js"),
            include_bytes!("../defaults/frame/main.js"),
        )?;
        let (frame_tx, frame_rx) = async_channel::unbounded();
        let (layouts, layout_rx) = async_channel::bounded(1);
        let mut watcher =
            notify::recommended_watcher(move |event: notify::Result<notify::Event>| {
                if let Ok(event) = event
                    && matches!(
                        event.kind,
                        notify::EventKind::Create(_)
                            | notify::EventKind::Modify(_)
                            | notify::EventKind::Remove(_)
                    )
                    && event
                        .paths
                        .iter()
                        .any(|p| p.file_name().is_some_and(|n| n == "layout.json"))
                {
                    let _ = layouts.try_send(());
                }
            })?;
        watcher.watch(&home, notify::RecursiveMode::NonRecursive)?;
        let mut view = Self {
            backend,
            home,
            frame_runtime,
            frame_dir,
            frame: None,
            device: String::new(),
            show_settings: false,
            frame_tx,
            runtime,
            layout: serde_json::from_str(config::DEFAULT_LAYOUT)?,
            panels: BTreeMap::new(),
            error: String::new(),
            _layout_watch: watcher,
            tasks: vec![],
        };
        view.update_frame(window, cx)?;
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while changed.recv().await.is_ok() {
                if this
                    .update_in(cx, |this, window, cx| {
                        if let Err(e) = this.update_frame(window, cx) {
                            this.error = format!("{e:#}");
                        }
                        for panel in this.panels.values() {
                            let _ = this.runtime.refresh(&panel.root, cx);
                        }
                        if let Some(frame) = &this.frame {
                            let _ = this.frame_runtime.refresh(frame, cx);
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    break;
                }
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while let Ok(open) = frame_rx.recv().await {
                if this
                    .update_in(cx, |this, window, cx| {
                        this.show_settings = open;
                        if let Err(e) = this.update_frame(window, cx) {
                            this.error = e.to_string();
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    break;
                }
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while layout_rx.recv().await.is_ok() {
                if this
                    .update_in(cx, |this, window, cx| {
                        if !this.device.is_empty() {
                            this.reload_layout(window, cx);
                        }
                        cx.notify();
                    })
                    .is_err()
                {
                    break;
                }
            }
        }));
        Ok(view)
    }
    fn update_frame(&mut self, window: &mut Window, cx: &mut App) -> Result<()> {
        let device = self.backend.state.read().unwrap().device.clone();
        if self.device != device {
            self.panels.clear();
            self.frame = None;
            self.show_settings = false;
            self.device = device;
            self.runtime = ShellRuntime::replace_default(cx)?;
            if !self.device.is_empty() {
                self.reload_layout(window, cx);
                if self.panels.is_empty() && !self.error.is_empty() {
                    self.load_layout(config::DEFAULT_LAYOUT, true, window, cx)?;
                }
            }
        }
        if self.device.is_empty() || self.show_settings {
            window.set_window_title("Chatrix · Account");
            if self.frame.is_none() {
                policy::set_default(
                    Policy::new()
                        .with_capabilities(herdr_shell::Capabilities::new().clipboard_write(true))
                        .with_host_module(bridge::account(&self.backend, self.frame_tx.clone()))?,
                );
                let result = self
                    .frame_runtime
                    .try_load(self.frame_dir.path(), window, cx);
                policy::set_default(Policy::new());
                self.frame = Some(result?);
            }
        } else {
            self.frame = None;
            window.set_window_title("Chatrix");
        }
        Ok(())
    }
    fn reload_layout(&mut self, window: &mut Window, cx: &mut App) {
        let result = fs::read_to_string(self.home.join("layout.json"))
            .context("read layout.json")
            .and_then(|source| self.load_layout(&source, false, window, cx));
        self.error = result
            .err()
            .map(|e| format!("Layout: {e:#}"))
            .unwrap_or_default();
    }
    fn load_layout(
        &mut self,
        source: &str,
        shipped: bool,
        window: &mut Window,
        cx: &mut App,
    ) -> Result<()> {
        let layout: Node = serde_json::from_str(source)?;
        let mut wanted = BTreeMap::new();
        layout.panels(&self.home, shipped, &mut wanted)?;
        let mut additions = BTreeMap::new();
        for (id, path) in &wanted {
            if self.panels.get(id).is_some_and(|p| &p.path == path) {
                continue;
            }
            policy::set_default(
                Policy::new()
                    .with_host_module(bridge::chat(&self.backend, self.frame_tx.clone()))?,
            );
            let result = self.runtime.try_load(path, window, cx);
            policy::set_default(Policy::new());
            let root = result.with_context(|| format!("load {}", path.display()))?;
            let watch = self.runtime.watch(&root, window, cx)?;
            additions.insert(
                id.clone(),
                Panel {
                    path: path.clone(),
                    root,
                    _watch: watch,
                },
            );
        }
        self.panels.retain(|id, _| wanted.contains_key(id));
        self.panels.append(&mut additions);
        self.layout = layout;
        Ok(())
    }
    fn node(&self, node: &Node, in_column: bool) -> Div {
        let element = match &node.kind {
            Kind::Block { .. } => div().child(self.panels[&node.id].root.clone()),
            Kind::Row { children } => div()
                .flex()
                .flex_row()
                .children(children.iter().map(|n| self.node(n, false))),
            Kind::Column { children } => div()
                .flex()
                .flex_col()
                .children(children.iter().map(|n| self.node(n, true))),
        }
        .min_w_0()
        .min_h_0()
        .overflow_hidden();
        let element = if in_column {
            element.w_full()
        } else {
            element.h_full()
        };
        match node.size {
            Some(Size::Px { px: n }) if in_column => element.h(px(n)).flex_none(),
            Some(Size::Px { px: n }) => element.w(px(n)).flex_none(),
            Some(Size::Weight { weight }) => element.flex_basis(px(0.)).flex_grow(weight),
            None => element.flex_1(),
        }
    }
}
impl Render for ChatWindow {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let state = self.backend.state.read().unwrap();
        let notice = state.notice.clone();
        let account_label = if state.verification["phase"] == "requested" {
            "Device verification requested · Account"
        } else {
            "Account"
        };
        drop(state);
        let frame_tx = self.frame_tx.clone();
        div()
            .flex()
            .flex_col()
            .size_full()
            .bg(rgb(0x202c39))
            .text_color(rgb(0xeef4fa))
            .when(!self.error.is_empty(), |el| el.child(self.error.clone()))
            .when(!notice.is_empty() && self.frame.is_none(), |el| {
                el.child(notice)
            })
            .map(|root| match &self.frame {
                Some(frame) => root.child(frame.clone()),
                None => root
                    .child(
                        div().flex().h(px(26.)).justify_end().px_2().child(
                            div()
                                .id("account")
                                .cursor_pointer()
                                .on_click(cx.listener(move |_, _, _, _| {
                                    let _ = frame_tx.try_send(true);
                                }))
                                .child(account_label),
                        ),
                    )
                    .child(self.node(&self.layout, true)),
            })
    }
}

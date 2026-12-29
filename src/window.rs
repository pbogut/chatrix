use crate::{
    backend::{Backend, Command},
    bridge,
    config::{self, Kind, Node, PanelWidth, Resize, Size},
};
use anyhow::{Context as _, Result};
use gpui::{prelude::*, *};
use herdr_shell::{
    ShellRoot, ShellRuntime, Watcher,
    policy::{self, Policy},
};
use notify::Watcher as _;
mod location;
mod menus;
mod microphone;
mod recorder;
mod share_message;
#[cfg(target_os = "linux")]
mod tray;
mod user_notice;
use std::{cell::Cell, collections::BTreeMap, fs, path::PathBuf, rc::Rc};

actions!(
    chatrix,
    [
        AccountSettings,
        KeyboardSettings,
        ToggleRoomPanel,
        ToggleRoomSwitcher,
        ToggleAccountMenu,
        ToggleSpaceRail,
        OpenHome,
        FocusRoomSearch
    ]
);

struct Panel {
    path: PathBuf,
    root: Entity<ShellRoot>,
    focus: FocusHandle,
    _watch: Watcher,
}

struct ChatDialog {
    name: &'static str,
    panel: Panel,
    previous: Option<FocusHandle>,
    from_room_row: bool,
}

#[derive(Clone, PartialEq, Action)]
#[action(namespace = chatrix, no_json)]
struct SelectSpaceNumber(usize);

#[derive(Clone, PartialEq, Action)]
#[action(namespace = chatrix, no_json)]
struct NavigateRoomList(&'static str);

#[derive(Clone, PartialEq, Action)]
#[action(namespace = chatrix, no_json)]
struct NavigateHistory { forward: bool }

#[derive(Clone, PartialEq, Action)]
#[action(namespace = chatrix, no_json)]
struct JumpTimeline(&'static str);

#[derive(Clone, PartialEq, Action)]
#[action(namespace = chatrix, no_json)]
struct CycleLandmark {
    backwards: bool,
}

// A 12 px grip between two one-pixel rules.
const COLLAPSED_WIDTH: f32 = 14.;

#[derive(Default)]
struct RoomDivider {
    available: Cell<f32>,
    wide_available: Cell<Option<f32>>,
    expanded_percent: Cell<Option<f32>>,
}

#[derive(Clone, Copy)]
struct NarrowRoomWidth {
    width: f32,
    available: f32,
    saved: config::SavedPanelWidth,
}

impl RoomDivider {
    fn measure(&self, available: f32, size: PanelWidth, narrow: bool) {
        self.available.set(available);
        if !narrow {
            self.wide_available.set(Some(available));
        }
        if !size.collapsed {
            self.expanded_percent.set(Some(self.percent(size.width)));
        }
    }

    fn percent(&self, width: f32) -> f32 {
        (100. * width / self.available.get().max(1.)).round()
    }

    fn grip_percent(&self, width: f32, range: Resize) -> Option<u8> {
        // A fractional limit can reject the rounded resize. Element then
        // leaves the previous whole percentage in the device setting.
        let percent = self.percent(width);
        let pixels = self.available.get() * percent / 100.;
        (range.min..=range.max).contains(&pixels).then_some(percent as u8)
    }

    fn reopen(&self, saved: config::SavedPanelWidth, temporary: Option<NarrowRoomWidth>, default: f32, range: Resize) -> f32 {
        if let Some(temp) = temporary {
            if self.available.get() == temp.available {
                return temp.width.clamp(range.min, range.max);
            }
            return self.narrow_width(100. * temp.width / temp.available.max(1.), range);
        }
        let Some(width) = saved.width else { return default };
        // Pixel-only settings include old profiles and direct explorer edits.
        let percent = saved.reopen_percent.map(f32::from).or_else(|| {
            self.wide_available.get().map(|basis| 100. * width / basis.max(1.))
        });
        percent.map_or(width.clamp(range.min, range.max), |p| self.narrow_width(p, range))
    }

    fn narrow_width(&self, percent: f32, range: Resize) -> f32 {
        // Element applies the minimum with the grip present, rounds the
        // share, then replaces the grip with the expanded panel's border.
        let available = self.available.get();
        let minimum = 100. * range.min / (available - COLLAPSED_WIDTH).max(1.);
        let share = percent.max(minimum).round().max(minimum);
        (available * share / 100.).round().clamp(range.min, range.max)
    }
}

#[derive(Clone, Copy)]
struct RoomLayout<'a> {
    room: bool,
    searching: bool,
    details: bool,
    profile_slot: Option<&'a str>,
    maximised: bool,
    timeline: bool,
}

struct PanelDrag {
    id: String,
    start: Pixels,
    initial: PanelWidth,
    current: PanelWidth,
    range: Resize,
    from_right: bool,
}
pub struct ChatWindow {
    #[cfg(target_os = "linux")]
    tray: tray::Controller,
    menu: Option<menus::MenuBar>,
    chat_focus: FocusHandle,
    backend: Backend,
    available_fonts: Vec<String>,
    home: PathBuf,
    runtime: Rc<ShellRuntime>,
    frame_runtime: Rc<ShellRuntime>,
    frame_dir: tempfile::TempDir,
    frame: Option<Entity<ShellRoot>>,
    share_view: Option<AnyView>,
    device: String,
    frame_page: bridge::FramePage,
    pending_link: Option<String>,
    preview_open: bool,
    details_open: bool,
    widget_chat: Option<bool>,
    check_restored_focus: bool,
    focus_before_details: Option<FocusHandle>,
    focus_before_search: Option<FocusHandle>,
    focus_before_press: Option<FocusHandle>,
    focus_before_viewer: Option<FocusHandle>,
    drag: Option<PanelDrag>,
    narrow: bool,
    room_divider: Rc<RoomDivider>,
    narrow_room_width: Option<NarrowRoomWidth>,
    last_notification_sound: Option<std::time::Instant>,
    frame_tx: async_channel::Sender<bridge::FramePage>,
    picker: async_channel::Sender<bridge::FilePicker>,
    native_files: async_channel::Sender<bridge::NativeFilePicker>,
    invite_prompts: async_channel::Sender<bridge::InvitePrompt>,
    widget_prompts: async_channel::Sender<bridge::WidgetRequest>,
    layout: Node,
    panels: BTreeMap<String, Panel>,
    profile_panel: Option<Panel>,
    focus_before_profile: Option<FocusHandle>,
    dialog: Option<ChatDialog>,
    error: String,
    _layout_watch: notify::RecommendedWatcher,
    tasks: Vec<Task<()>>,
}
impl ChatWindow {
    fn deliver_notifications(&mut self, window: &Window, cx: &App) {
        let mut state = self.backend.state.write().unwrap();
        for notice in std::mem::take(&mut state.desktop_notices) {
            if state.device_notifications_enabled() != Some(true)
                || (window.is_window_active()
                    && self.frame.is_none()
                    && self.share_view.is_none()
                    && state.showing_live_chat()
                    && notice.room.as_ref() == Some(&state.selection.room)
                    && (!self.narrow || !state.narrow_navigation))
            {
                continue;
            }
            if state.desktop_settings.sound()
                && notice.sound
                && (notice.room.is_none()
                    || self
                        .last_notification_sound
                        .is_none_or(|t| t.elapsed().as_secs() >= 1))
            {
                self.last_notification_sound = Some(std::time::Instant::now());
                self.backend
                    .dispatch(crate::backend::Command::PlayNotificationSound {
                        device: state.device.clone(),
                        room: notice.room.clone(),
                    });
            }
            if !state.desktop_banners_enabled() {
                continue;
            }
            let title = state
                .rooms
                .iter()
                .find(|r| Some(&r.id) == notice.room.as_ref())
                .map(|r| r.name.as_str())
                .or_else(|| {
                    state
                        .visible_other_rooms()
                        .find(|r| Some(&r.id) == notice.room.as_ref())
                        .map(|r| r.name.as_str())
                })
                .unwrap_or("Chatrix");
            let body = if notice.room.is_none() || state.desktop_settings.show_body() {
                notice.body
            } else {
                "New room activity".into()
            };
            // XDG servers may interpret the body as Pango markup.
            #[cfg(target_os = "linux")]
            let body = body
                .replace('&', "&amp;")
                .replace('<', "&lt;")
                .replace('>', "&gt;");
            cx.show_system_notification(SystemNotification {
                tag: serde_json::json!([state.user, state.device, notice.room])
                    .to_string()
                    .into(),
                title: title.to_owned().into(),
                body: body.into(),
                actions: vec![],
            });
        }
    }
    pub fn new(
        home: PathBuf,
        backend: Backend,
        changed: async_channel::Receiver<()>,
        links: async_channel::Receiver<String>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Result<Self> {
        let runtime = ShellRuntime::new(cx)?;
        let track_appearance = {
            let backend = backend.clone();
            move |window: &Window| {
                backend.set_system_dark(matches!(
                    window.appearance(),
                    WindowAppearance::Dark | WindowAppearance::VibrantDark
                ))
            }
        };
        track_appearance(window);
        window
            .observe_window_appearance(move |window, _| track_appearance(window))
            .detach();
        let frame_runtime = ShellRuntime::new_isolated()?;
        let frame_dir = tempfile::Builder::new()
            .prefix("chatrix-account-")
            .tempdir()?;
        config::write_file(
            &frame_dir.path().join("main.js"),
            include_bytes!("../defaults/frame/main.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("room-state.js"),
            include_bytes!("../defaults/frame/room-state.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("allowed-spaces.js"),
            include_bytes!("../defaults/frame/allowed-spaces.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("keyboard.js"),
            include_bytes!("../defaults/frame/keyboard.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("settings-tabs.js"),
            include_bytes!("../defaults/frame/settings-tabs.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("room-tabs.js"),
            include_bytes!("../defaults/frame/room-tabs.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("bridge-page.js"),
            include_bytes!("../defaults/frame/bridge-page.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("sidebar.js"),
            include_bytes!("../defaults/frame/sidebar.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("security.js"),
            include_bytes!("../defaults/frame/security.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("session-tile.js"),
            include_bytes!("../defaults/frame/session-tile.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("session-filter.js"),
            include_bytes!("../defaults/frame/session-filter.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("session-menu.js"),
            include_bytes!("../defaults/frame/session-menu.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("session-details.js"),
            include_bytes!("../defaults/frame/session-details.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("settings-explorer.js"),
            include_bytes!("../defaults/frame/settings-explorer.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("language.js"),
            include_bytes!("../defaults/shared/language.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("poll-card.js"),
            include_bytes!("../defaults/shared/poll-card.js"),
        )?;
        config::write_file(
            &frame_dir.path().join("image-viewer.js"),
            include_bytes!("../defaults/frame/image-viewer.js"),
        )?;
        let (frame_tx, frame_rx) = async_channel::unbounded();
        let account = frame_tx.clone();
        let chat = frame_tx.clone();
        let handle = window.window_handle();
        let for_notification = backend.clone();
        cx.on_system_notification_response(move |response, cx| {
            let Ok((user, device, room)) =
                serde_json::from_str::<(String, String, String)>(&response.tag)
            else {
                return;
            };
            let state = for_notification.state.read().unwrap();
            if state.user != user || state.device != device {
                return;
            }
            let invited = state
                .visible_other_rooms()
                .any(|r| r.id == room && r.membership == "invited");
            if !invited && !state.rooms.iter().any(|r| r.id == room) {
                return;
            }
            drop(state);
            if invited {
                for_notification
                    .dispatch(Command::ShowRoomListPage(crate::backend::RoomListPage::Invitation(room)));
            } else {
                for_notification.dispatch(Command::OpenNotification(room));
            }
            let _ = chat.try_send(bridge::FramePage::Chat);
            let _ = handle.update(cx, |_, window, _| window.activate_window());
        });
        cx.bind_keys([
            KeyBinding::new("f6", CycleLandmark { backwards: false }, None),
            KeyBinding::new("shift-f6", CycleLandmark { backwards: true }, None),
            KeyBinding::new("alt-up", NavigateRoomList("previous-room"), None),
            KeyBinding::new("alt-down", NavigateRoomList("next-room"), None),
            KeyBinding::new(if cfg!(target_os = "macos") { "cmd-[" } else { "alt-left" }, NavigateHistory { forward: false }, None),
            KeyBinding::new(if cfg!(target_os = "macos") { "cmd-]" } else { "alt-right" }, NavigateHistory { forward: true }, None),
            KeyBinding::new("alt-shift-up", NavigateRoomList("previous-unread-room"), None),
            KeyBinding::new("alt-shift-down", NavigateRoomList("next-unread-room"), None),
            KeyBinding::new("secondary-,", AccountSettings, None),
            KeyBinding::new("secondary-/", KeyboardSettings, None),
            KeyBinding::new("secondary-.", ToggleRoomPanel, None),
            KeyBinding::new("secondary-f", FocusRoomSearch, None),
            KeyBinding::new("secondary-home", JumpTimeline("first-message"), None),
            KeyBinding::new("secondary-end", JumpTimeline("latest-message"), None),
            KeyBinding::new("pageup", JumpTimeline("page-up"), None),
            KeyBinding::new("shift-pageup", JumpTimeline("oldest-unread"), None),
            KeyBinding::new("escape", JumpTimeline("dismiss-read-marker"), None),
            KeyBinding::new("pagedown", JumpTimeline("page-down"), None),
            KeyBinding::new("secondary-home", gpui_base::input::MoveToStart, Some("ChatrixComposer > Input")),
            KeyBinding::new("secondary-end", gpui_base::input::MoveToEnd, Some("ChatrixComposer > Input")),
            KeyBinding::new("secondary-k", ToggleRoomSwitcher, None),
            KeyBinding::new("enter", herdr_shell::action::ShellAction::new("create-room"), Some("ChatrixCreateRoom > Input")),
            KeyBinding::new("escape", herdr_shell::action::ShellAction::new("cancel-create-room"), Some("ChatrixCreateRoom")),
            KeyBinding::new("secondary-`", ToggleAccountMenu, None),
            KeyBinding::new("secondary-shift-d", ToggleSpaceRail, None),
            KeyBinding::new(
                if cfg!(target_os = "macos") { "ctrl-shift-h" } else { "ctrl-alt-h" },
                OpenHome, None,
            ),
        ]);
        cx.bind_keys(["home", "end", "up", "down", "pageup", "pagedown", "escape"].map(|key| {
            KeyBinding::new(key, herdr_shell::action::ShellAction::new(format!("shortcuts-{key}")), Some("ChatrixShortcuts"))
        }));
        cx.bind_keys(["escape", "tab", "shift-tab"].map(|key| {
            KeyBinding::new(key, herdr_shell::action::ShellAction::new("dismiss-session-menu"), Some("ChatrixSessionMenu"))
        }));
        menus::install(cx);
        App::on_action(cx, |action: &CycleLandmark, cx| {
            if let Some(window) = cx.active_window().and_then(|w| w.downcast::<ChatWindow>()) {
                let backwards = action.backwards;
                cx.defer(move |cx| {
                    let _ = window.update(cx, |this, window, cx| this.cycle_landmark(backwards, window, cx));
                });
            }
        });
        cx.bind_keys((1..=9).map(|number| KeyBinding::new(
            &format!("secondary-{number}"), SelectSpaceNumber(number), None,
        )));
        App::on_action(cx, move |_: &AccountSettings, _| {
            let _ = account.try_send(bridge::FramePage::Account);
        });
        let chat_window = cx.weak_entity();
        App::on_action(cx, move |_: &ToggleSpaceRail, cx| {
            let _ = chat_window.read_with(cx, |this, _| {
                if this.frame.is_none() && this.share_view.is_none() && !this.device.is_empty() {
                    let expanded = this.backend.state.read().unwrap().space_rail_expanded;
                    this.backend.expand_space_rail(!expanded);
                }
            });
        });
        let chat_window = cx.weak_entity();
        App::on_action(cx, move |_: &ToggleAccountMenu, cx| {
            let _ = chat_window.read_with(cx, |this, _| {
                if this.frame.is_none() && this.share_view.is_none() && !this.device.is_empty() {
                    let open = this.backend.state.read().unwrap().account_menu_open;
                    this.backend.show_account_menu(!open);
                }
            });
        });
        let chat_window = cx.weak_entity();
        App::on_action(cx, move |_: &ToggleRoomSwitcher, cx| {
            let _ = chat_window.read_with(cx, |this, _| {
                if this.frame.is_none() && this.share_view.is_none() && this.menu.is_none() && !this.device.is_empty() {
                    this.backend.show_room_switcher(this.dialog.as_ref().is_none_or(|d| d.name != "switcher"));
                }
            });
        });
        let chat_window = cx.weak_entity();
        App::on_action(cx, move |action: &NavigateHistory, cx| {
            let _ = chat_window.read_with(cx, |this, _| {
                if this.frame.is_none() && this.share_view.is_none() && this.menu.is_none()
                    && this.profile_panel.is_none() && this.dialog.is_none() && !this.device.is_empty()
                {
                    this.backend.dispatch(Command::NavigateHistory { forward: action.forward });
                }
            });
        });
        let chat_window = cx.weak_entity();
        App::on_action(cx, move |_: &OpenHome, cx| {
            let _ = chat_window.read_with(cx, |this, _| {
                if this.frame.is_none() && this.share_view.is_none() && !this.device.is_empty() {
                    this.backend.dispatch(crate::backend::Command::OpenHome);
                }
            });
        });
        let (picker, pick_rx) = async_channel::bounded::<bridge::FilePicker>(1);
        let (native_files, dialogs) = async_channel::bounded::<bridge::NativeFilePicker>(1);
        let (invite_prompts, invites) = async_channel::bounded::<bridge::InvitePrompt>(1);
        let (widget_prompts, widget_requests) = async_channel::bounded::<bridge::WidgetRequest>(1);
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
            menu: None,
            chat_focus: cx.focus_handle(),
            backend,
            available_fonts: cx.text_system().all_font_names(),
            home,
            frame_runtime,
            frame_dir,
            frame: None,
            share_view: None,
            device: String::new(),
            frame_page: bridge::FramePage::Chat,
            pending_link: None,
            preview_open: false,
            details_open: false,
            widget_chat: None,
            check_restored_focus: false,
            focus_before_details: None,
            focus_before_search: None,
            focus_before_press: None,
            focus_before_viewer: None,
            drag: None,
            narrow: false,
            room_divider: Rc::default(),
            narrow_room_width: None,
            last_notification_sound: None,
            frame_tx,
            picker,
            native_files,
            invite_prompts,
            widget_prompts,
            runtime,
            layout: serde_json::from_str(config::DEFAULT_LAYOUT)?,
            panels: BTreeMap::new(),
            profile_panel: None,
            focus_before_profile: None,
            dialog: None,
            error: String::new(),
            #[cfg(target_os = "linux")]
            tray: tray::Controller::new(window, cx),
            _layout_watch: watcher,
            tasks: vec![],
        };
        view.update_frame(window, cx)?;
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while let Ok(request) = widget_requests.recv().await {
                match request {
                    bridge::WidgetRequest::Load { message, reply } => {
                        let Ok(answer) = this.update_in(cx, |_, window, cx| {
                            window.prompt(PromptLevel::Warning, "Load room widget?", Some(&message),
                                &[PromptButton::cancel("Cancel"), PromptButton::new("Continue")], cx)
                        }) else { break };
                        let _ = reply.send(matches!(answer.await, Ok(1)));
                    }
                    bridge::WidgetRequest::Popout { source, reply } => {
                        let Ok(result) = this.update_in(cx, |this, _, cx| {
                            source.popout_url(&this.backend).map(|url| cx.open_url(url))
                        }) else { break };
                        let _ = reply.send(result);
                    }
                }
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while let Ok(link) = links.recv().await {
                if this
                    .update_in(cx, |this, window, cx| {
                        this.pending_link = Some(link);
                        window.activate_window();
                        if let Err(e) = this.update_frame(window, cx) {
                            this.error = format!("{e:#}");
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
            while let Ok(request) = invites.recv().await {
                let answer = this.update_in(cx, |_, window, cx| {
                    window.prompt(
                        PromptLevel::Warning, "Unable to find profile", Some(&request.message),
                        &[PromptButton::cancel("Close"), PromptButton::new("Invite anyway"),
                          PromptButton::new("Invite anyway and never warn me again")], cx,
                    )
                });
                let Ok(answer) = answer else { break };
                let choice = match answer.await {
                    Ok(1) => Some(false),
                    Ok(2) => Some(true),
                    _ => None,
                };
                let _ = request.reply.send(choice);
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while let Ok(request) = dialogs.recv().await {
                let result = async {
                    match request.dialog {
                        bridge::FileDialog::Save(name) => {
                            let receiver = this.update(cx, |_, cx| {
                                cx.prompt_for_new_path(
                                    &std::env::home_dir().unwrap_or_default(),
                                    Some(&name),
                                )
                            })?;
                            receiver.await?
                        }
                        bridge::FileDialog::Open(prompt) => {
                            let receiver = this.update(cx, |_, cx| {
                                cx.prompt_for_paths(PathPromptOptions {
                                    files: true,
                                    directories: false,
                                    multiple: false,
                                    prompt: Some(prompt.into()),
                                })
                            })?;
                            Ok(receiver.await??.and_then(|mut paths| paths.pop()))
                        }
                    }
                }
                .await;
                let _ = request.reply.send(result);
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            use bridge::FileTarget;
            while let Ok(request) = pick_rx.recv().await {
                let result = async {
                    let (paths, session, backend) = this.update(cx, |this, cx| -> Result<_> {
                        let state = this.backend.state.read().unwrap();
                        if let FileTarget::Attachment(target) = &request.target {
                            anyhow::ensure!(
                                target.can_post(&state),
                                "composer is no longer available"
                            );
                        }
                        Ok((
                            cx.prompt_for_paths(PathPromptOptions {
                                files: true,
                                directories: false,
                                multiple: false,
                                prompt: Some(
                                    if matches!(request.target, FileTarget::Attachment(_)) {
                                        "Attach file"
                                    } else {
                                        "Choose avatar image"
                                    }
                                    .into(),
                                ),
                            }),
                            this.backend.media.session_id().context("sign in first")?,
                            this.backend.clone(),
                        ))
                    })??;
                    let Some(path) = paths.await??.and_then(|mut v| v.pop()) else {
                        return Ok(None);
                    };
                    if let FileTarget::Attachment(target) = &request.target
                        && !target.can_post(&backend.state.read().unwrap())
                    {
                        return Ok(None);
                    }
                    cx.background_executor()
                        .spawn(async move {
                            let (name, bytes) = crate::media::read_chosen_file(&path)?;
                            Ok(Some(match request.target {
                                FileTarget::Attachment(target) => {
                                    backend.media.prepare_attachment(&backend.state, &session, target, name, bytes)?
                                }
                                FileTarget::Avatar { check_mime } => {
                                    if check_mime {
                                        anyhow::ensure!(
                                            mime_guess::from_path(&name).first_or_octet_stream().type_() == mime::IMAGE,
                                            "Choose an image file."
                                        );
                                    }
                                    backend.media.prepare_avatar(&session, &bytes)?
                                }
                            }))
                        })
                        .await
                }
                .await;
                let _ = request.reply.send(result);
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while changed.recv().await.is_ok() {
                if this
                    .update_in(cx, |this, window, cx| {
                        if this.backend.state.read().unwrap().restart_requested {
                            cx.restart();
                            return true;
                        }
                        if let Err(e) = this.update_frame(window, cx) {
                            this.error = format!("{e:#}");
                        }
                        this.deliver_notifications(window, cx);
                        for panel in this.panels.values()
                            .chain(this.profile_panel.iter())
                            .chain(this.dialog.iter().map(|d| &d.panel))
                        {
                            let _ = this.runtime.refresh(&panel.root, cx);
                        }
                        if let Some(frame) = &this.frame {
                            let _ = this.frame_runtime.refresh(frame, cx);
                        }
                        cx.notify();
                        false
                    })
                    .unwrap_or(true)
                {
                    break;
                }
            }
        }));
        view.tasks.push(cx.spawn_in(window, async move |this, cx| {
            while let Ok(page) = frame_rx.recv().await {
                if this
                    .update_in(cx, |this, window, cx| {
                        if let bridge::FramePage::FocusComposer { target, session } = &page {
                            let panel = if target.thread.is_some() { "members" } else { "composer" };
                            if matches!(this.frame_page, bridge::FramePage::Chat)
                                && this.profile_panel.is_none() && this.dialog.is_none()
                                && this.frame.is_none() && this.share_view.is_none() && !this.preview_open
                                && this.menu.is_none() && !window.has_active_prompt()
                                && this.backend.media.session_id().as_ref() == Some(session)
                                && target.is_open(&this.backend.state.read().unwrap())
                                && let Some(panel) = this.panels.get(panel)
                                && this.chat_focus.contains(&panel.focus, window)
                            {
                                ShellRoot::dispatch_root_action(&panel.root, "focus-chat", window, cx);
                            }
                            return;
                        }
                        if (this.frame.is_none() && this.share_view.is_none())
                            || matches!(page, bridge::FramePage::Chat)
                        {
                            if let bridge::FramePage::WidgetPermission(id) = &this.frame_page {
                                let _ = this.backend.answer_widget(id, crate::backend::widget_permissions::Decision {
                                    approve:false, remember:false, selected:Default::default(),
                                });
                            }
                            // The reply menu closes on activation. Return keyboard
                            // jumps to its thread only if the row is still there.
                            if let bridge::FramePage::MessageSource { room, row, history: None, .. } = &this.frame_page
                                && matches!(page, bridge::FramePage::Chat)
                                && row.starts_with("thread-")
                                && this.backend.state.read().unwrap().visible_row(room, row).is_some()
                            {
                                this.focus_before_viewer = this.panels.get("members").map(|p| p.focus.clone());
                            }
                            this.frame_page = page;
                        }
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
        let state = self.backend.state.read().unwrap();
        #[cfg(target_os = "linux")]
        self.tray.set_enabled(state.window_settings.minimize_to_tray());
        state.appearance.apply_native_palette(state.system_dark, &state.preferences, &state.setting_defaults, cx);
        let device = state.device.clone();
        drop(state);
        if self.device != device {
            self.drag = None;
            self.room_divider = Rc::default();
            self.narrow_room_width = None;
            self.focus_before_details = None;
            self.focus_before_press = None;
            self.focus_before_search = None;
            self.focus_before_viewer = None;
            self.panels.clear();
            self.profile_panel = None;
            self.focus_before_profile = None;
            self.dialog = None;
            self.frame = None;
            self.share_view = None;
            if !device.is_empty() || !matches!(self.frame_page, bridge::FramePage::Authenticate { .. }) {
                self.frame_page = bridge::FramePage::Chat;
            }
            self.device = device;
            self.runtime = ShellRuntime::replace_default(cx)?;
            if !self.device.is_empty() {
                self.chat_focus.focus(window, cx);
                self.reload_layout(window, cx);
                if self.panels.is_empty() && !self.error.is_empty() {
                    self.load_layout(config::DEFAULT_LAYOUT, true, window, cx)?;
                }
            }
        }
        if self.pending_link.is_some() && !self.device.is_empty() {
            let state = self.backend.state.read().unwrap();
            let ready = !state.rooms.is_empty() || state.connection == "online";
            drop(state);
            if ready && let Some(link) = self.pending_link.take() {
                self.frame_page = bridge::FramePage::Chat;
                self.backend.dispatch(crate::backend::Command::Room(
                    crate::backend::RoomAction::OpenLink(link),
                ));
            }
        }
        if let bridge::FramePage::Voice(target) | bridge::FramePage::Location(target) =
            &self.frame_page
        {
            let state = self.backend.state.read().unwrap();
            if target.can_post(&state)
                && let Some(session) = self.backend.media.session_id()
            {
                let voice = matches!(self.frame_page, bridge::FramePage::Voice(_));
                if self.share_view.is_none() {
                    let name = state
                        .rooms
                        .iter()
                        .find(|r| r.id == target.room)
                        .map_or(&target.room, |r| &r.name);
                    self.share_view = Some(if voice {
                        cx.new(|_| {
                            recorder::Recorder::new(
                                target.clone(),
                                name.clone(),
                                session,
                                self.backend.clone(),
                                self.frame_tx.clone(),
                            )
                        })
                        .into()
                    } else {
                        cx.new(|_| {
                            location::LocationShare::new(
                                target.clone(),
                                name.clone(),
                                self.backend.clone(),
                                self.frame_tx.clone(),
                            )
                        })
                        .into()
                    });
                    window.blur(cx);
                }
                window.set_window_title(if voice {
                    "Chatrix · Voice message"
                } else {
                    "Chatrix · Current location"
                });
                return Ok(());
            }
            self.frame_page = bridge::FramePage::Chat;
        }
        if let bridge::FramePage::Share { target, session, event_link, link } = &self.frame_page {
            use bridge::ShareTarget;
            let state = self.backend.state.read().unwrap();
            let current = match target {
                ShareTarget::Room(room) | ShareTarget::Message(room) => state.selection.room == *room,
                ShareTarget::Space(room) => state.rooms.iter().any(|entry| entry.id == *room && entry.space),
                ShareTarget::Profile(id) => state.profile.as_ref().is_some_and(|p| p.person.id == *id),
            };
            if current && self.backend.media.session_id().as_ref() == Some(session) {
                if self.share_view.is_none() {
                    self.focus_before_viewer = window.focused(cx);
                    let view = cx.new(|cx| share_message::ShareMessage::new(
                        event_link.clone(), link.clone(), target, &state.setting_defaults,
                        self.frame_tx.clone(), window, cx,
                    ));
                    self.share_view = Some(view.into());
                }
                window.set_window_title(match target {
                    ShareTarget::Room(_) => "Chatrix · Share room",
                    ShareTarget::Message(_) => "Chatrix · Share message",
                    ShareTarget::Space(_) => "Chatrix · Share space",
                    ShareTarget::Profile(_) => "Chatrix · Share profile",
                });
                return Ok(());
            }
            self.frame_page = bridge::FramePage::Chat;
        }
        if self.share_view.take().is_some() && let Some(previous) = self.focus_before_viewer.take() {
            previous.focus(window, cx);
        }
        if let bridge::FramePage::Image(target) = &self.frame_page && !target.is_visible(&self.backend)
        {
            self.frame_page = bridge::FramePage::Chat;
        }
        if let bridge::FramePage::Stickers { target, session, .. } = &self.frame_page
            && (self.backend.media.session_id().as_ref() != Some(session) || !target.can_post(&self.backend.state.read().unwrap()))
        {
            self.frame_page = bridge::FramePage::Chat;
        }
        let permission = self.backend.state.read().unwrap().widget_permission.as_ref().map(|p| p.id.clone());
        if let bridge::FramePage::WidgetPermission(id) = &self.frame_page
            && permission.as_ref() != Some(id)
        {
            self.frame = None;
            self.frame_page = bridge::FramePage::Chat;
        }
        if matches!(self.frame_page, bridge::FramePage::Chat) && let Some(id) = permission {
            self.frame = None;
            self.frame_page = bridge::FramePage::WidgetPermission(id);
            window.activate_window();
        }
        // A room-list invitation may target a different room than the open chat.
        if let bridge::FramePage::EmailInvite { room, session, .. } = &self.frame_page
            && (self.backend.media.session_id().as_ref() != Some(session)
                || !self.backend.state.read().unwrap().rooms.iter().any(|r| r.id == *room && r.can_invite_by_email))
        {
            self.frame_page = bridge::FramePage::Chat;
        }
        if let bridge::FramePage::MessageSource { room, session, .. } | bridge::FramePage::RoomExport { room, session, .. }
            | bridge::FramePage::Integrations { room, session, .. }
            | bridge::FramePage::ComposerInfo { room, session, .. } = &self.frame_page
            && (self.backend.media.session_id().as_ref() != Some(session)
                || self.backend.state.read().unwrap().selection.room != *room)
        {
            self.frame_page = bridge::FramePage::Chat;
        }
        // Keep the dialog (including its scroll position) behind a read-only
        // version source. A redaction or permission change invalidates it.
        if let bridge::FramePage::MessageSource { room, row, history: Some(revision), .. } = &self.frame_page
            && self.backend.state.read().unwrap().edit_source_revision(room, row) != Some(*revision)
        {
            self.frame_page = bridge::FramePage::Chat;
        }
        let version_source = matches!(self.frame_page, bridge::FramePage::MessageSource { history: Some(_), .. });
        // Cancelling registration from a guest knock returns to the same
        // directory results without sending the search a second time.
        let guest_picker = matches!(self.frame_page, bridge::FramePage::Authenticate { .. })
            && self.dialog.as_ref().is_some_and(|dialog| dialog.name == "switcher")
            && self.backend.state.read().unwrap().guest;
        // Ctrl+/ can start inside a dialog. Keep its input and focus handles
        // alive until the shortcut list closes or the dialog loses its target.
        let shortcuts = matches!(self.frame_page, bridge::FramePage::Keyboard);
        // Focus may have moved while /event was in flight. Let history
        // select the inspected version before saving the return handle.
        if version_source && self.frame.is_none()
            && let Some(dialog) = self.dialog.as_ref().filter(|d| d.name == "edits")
        {
            ShellRoot::dispatch_root_action(&dialog.panel.root, "focus-inspected-version", window, cx);
        }
        self.runtime.set_focus_enabled(!shortcuts && !version_source);
        let keep_dialog = version_source || guest_picker || shortcuts;
        if self.device.is_empty() || !matches!(self.frame_page, bridge::FramePage::Chat) {
            window.set_window_title(match self.frame_page {
                bridge::FramePage::Image(_) => "Chatrix · Image viewer",
                bridge::FramePage::MessageSource { .. } => "Chatrix · View source",
                bridge::FramePage::RoomExport { .. } => "Chatrix · Export chat",
                bridge::FramePage::EmailInvite { .. } => "Chatrix · Email invitation",
                bridge::FramePage::ComposerInfo { .. } => "Chatrix · Command",
                bridge::FramePage::Integrations { .. } => "Chatrix · Integrations",
                bridge::FramePage::Stickers { .. } => "Chatrix · Stickers",
                bridge::FramePage::WidgetPermission(_) => "Chatrix · Widget permissions",
                _ => "Chatrix · Account",
            });
            if self.frame.is_none() {
                if keep_dialog {
                    self.focus_before_viewer = window.focused(cx);
                } else if matches!(self.frame_page, bridge::FramePage::Image(_)) {
                    self.focus_before_viewer = window.take_focus_before_click(cx).or_else(|| window.focused(cx));
                }
                self.backend.show_account_menu(false);
                policy::set_default(
                    Policy::new()
                        .with_capabilities(herdr_shell::Capabilities::new().clipboard_write(true))
                        .with_host_module(bridge::account(
                            &self.backend,
                            self.frame_tx.clone(),
                            self.frame_page.clone(),
                            self.picker.clone(),
                            self.native_files.clone(),
                            window.gpu_specs(),
                        ))?,
                );
                let result = self
                    .frame_runtime
                    .try_load(self.frame_dir.path(), window, cx);
                policy::set_default(Policy::new());
                self.frame = Some(result?);
            }
        } else {
            if self.frame.take().is_some() {
                if let Some(previous) = self.focus_before_viewer.take() {
                    previous.focus(window, cx);
                    self.check_restored_focus = true;
                } else {
                    // The settings editor can still own keyboard focus when its view is removed.
                    self.chat_focus.focus(window, cx);
                }
                self.backend
                    .dispatch(crate::backend::Command::ClosePollHistory);
            }
            window.set_window_title("Chatrix");
        }
        if self.backend.state.read().unwrap().profile.is_some() {
            if self.profile_panel.is_none() {
                self.focus_before_profile = window.focused(cx);
                self.profile_panel = Some(self.overlay_panel("profile", window, cx)?);
            }
        } else if self.profile_panel.take().is_some()
            && let Some(focus) = self.focus_before_profile.take()
            && self.frame.is_none()
        {
            window.focus(&focus, cx);
            self.check_restored_focus = true;
        }
        let state = self.backend.state.read().unwrap();
        let details_open = state.room_panel.is_some();
        let preview = matches!(state.room_list_page, crate::backend::RoomListPage::LinkedRoom(_));
        let searching = state.room_search_request.is_some();
        let dialog = if (self.frame.is_some() && !keep_dialog) || self.share_view.is_some() {
            None
        } else if state.room_switcher_open {
            Some("switcher")
        } else if state.edit_history_open() {
            Some("edits")
        } else if state.forward_row().is_some() {
            Some("forward")
        } else {
            None
        };
        let dismiss_edits = state.edit_history_open() && dialog.is_none();
        let dismiss_forward = dialog.is_none() && state.forward_row().is_some();
        drop(state);
        if dismiss_edits { self.backend.show_message_edits(None); }
        if dismiss_forward { self.backend.show_forward(None); }
        // The focused preview control disappears when the room returns.
        if self.preview_open && !preview && self.frame.is_none() && self.profile_panel.is_none()
            && dialog.is_none() && !self.device.is_empty()
        {
            self.chat_focus.focus(window, cx);
        }
        self.preview_open = preview;
        if self.dialog.as_ref().map(|d| d.name) != dialog {
            let (previous, from_room_row) = match self.dialog.take() {
                Some(old) => (old.previous, old.from_room_row),
                None => (window.focused(cx), self.room_row_focused(window, cx)),
            };
            if let Some(name) = dialog {
                self.dialog = Some(ChatDialog { name, panel: self.overlay_panel(name, window, cx)?, previous, from_room_row });
            } else if shortcuts {
                // The event and its trigger can both disappear while hidden.
                // Fall back to the chat root when Keyboard closes.
                self.focus_before_viewer = None;
            } else if let Some(focus) = previous && self.frame.is_none() {
                window.focus(&focus, cx);
                self.check_restored_focus = true;
                if from_room_row && !window.has_rendered_focus() {
                    self.focus_after_navigation();
                }
            }
        }
        if searching && self.focus_before_search.is_none() {
            self.focus_before_search = window.focused(cx);
        } else if !searching
            && let Some(focus) = self.focus_before_search.take()
            && self.frame.is_none()
            && !self.device.is_empty()
        {
            window.focus(&focus, cx);
            self.check_restored_focus = true;
        }
        if details_open != self.details_open {
            if details_open {
                self.focus_before_details = self
                    .focus_before_press
                    .take()
                    .or_else(|| window.focused(cx));
            } else if let Some(focus) = self.focus_before_details.take()
                && self.frame.is_none()
                && !self.device.is_empty()
            {
                window.focus(&focus, cx);
                self.check_restored_focus = true;
            }
            self.details_open = details_open;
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
            additions.insert(id.clone(), self.load_panel(path.clone(), window, cx)?);
        }
        self.panels.retain(|id, _| wanted.contains_key(id));
        self.panels.append(&mut additions);
        fn fit_panels(node: &Node, panels: &BTreeMap<String, Panel>, cx: &mut App) {
            match &node.kind {
                Kind::Block { .. } => {
                    if let Some(panel) = panels.get(&node.id) {
                        panel.root.update(cx, |root, cx| {
                            root.set_fit_content(matches!(node.size, Some(Size::Content { .. })), cx);
                        });
                    }
                }
                Kind::Row { children } | Kind::Column { children } => {
                    for child in children { fit_panels(child, panels, cx); }
                }
            }
        }
        fit_panels(&layout, &self.panels, cx);
        self.backend.set_panel_availability(
            layout.find_condition(config::VisibleWhen::RoomDetails).is_some(),
            layout.find_condition(config::VisibleWhen::MaximisedWidget).is_some(),
            layout.room_list_size(),
        );
        self.layout = layout;
        Ok(())
    }
    fn load_panel(&self, path: PathBuf, window: &mut Window, cx: &mut App) -> Result<Panel> {
        policy::set_default(
            Policy::new()
                .with_capabilities(herdr_shell::Capabilities::new().clipboard_write(true))
                .with_host_module(bridge::chat(
                    &self.backend,
                    self.frame_tx.clone(),
                    self.picker.clone(),
                    self.native_files.clone(),
                    self.invite_prompts.clone(),
                    self.widget_prompts.clone(),
                    cfg!(target_os = "linux") && cx.compositor_name() == "X11",
                ))?,
        );
        let result = self.runtime.try_load(&path, window, cx);
        policy::set_default(Policy::new());
        let root = result.with_context(|| format!("load {}", path.display()))?;
        let watch = self.runtime.watch(&root, window, cx)?;
        Ok(Panel {
            path,
            root,
            focus: cx.focus_handle(),
            _watch: watch,
        })
    }
    fn overlay_panel(&self, name: &str, window: &mut Window, cx: &mut App) -> Result<Panel> {
        let personal = self.home.join("mods").join(name);
        let path = if personal.is_dir() {
            personal
        } else {
            self.home.join("shipped/mods").join(name)
        };
        self.load_panel(path, window, cx)
    }
    fn drop_attachment(&mut self, paths: &ExternalPaths, thread: bool, cx: &mut Context<Self>) {
        let [path] = paths.paths() else {
            self.error = "Drop one file at a time".into();
            cx.notify();
            return;
        };
        let path = path.clone();
        self.stage_attachment(thread, move || crate::media::read_chosen_file(&path), cx);
    }

    fn paste_attachment(
        &mut self,
        thread: bool,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        // The right panel also contains search, report and edit fields.
        if thread && !window.context_stack().iter().any(|key| key.contains("ChatrixComposer")) {
            return;
        }
        let Some(item) = cx.read_from_clipboard() else {
            return;
        };
        for entry in item.entries {
            match entry {
                ClipboardEntry::Image(image) => {
                    cx.stop_propagation();
                    self.stage_attachment(
                        thread,
                        move || {
                            Ok((
                                format!("clipboard.{}", image.format.extension()),
                                image.bytes,
                            ))
                        },
                        cx,
                    );
                    return;
                }
                ClipboardEntry::ExternalPaths(paths) => {
                    cx.stop_propagation();
                    self.drop_attachment(&paths, thread, cx);
                    return;
                }
                ClipboardEntry::String(_) => {}
            }
        }
    }

    fn stage_attachment(
        &mut self,
        thread: bool,
        read: impl FnOnce() -> Result<(String, Vec<u8>)> + Send + 'static,
        cx: &mut Context<Self>,
    ) {
        let Some(session) = self.backend.media.session_id() else {
            return;
        };
        let target = {
            let state = self.backend.state.read().unwrap();
            if !state.composer_available() {
                return;
            }
            let mut target = crate::media::AttachmentTarget::room(state.selection.room.clone());
            if thread {
                let Some(conversation) = &state.conversation else { return };
                let Ok(root) = matrix_sdk::ruma::EventId::parse(&conversation.root) else { return };
                target.thread = Some(root);
            }
            target
        };
        let backend = self.backend.clone();
        self.error.clear();
        cx.spawn(async move |this, cx| {
            let result = cx
                .background_executor()
                .spawn(async move {
                    let (name, bytes) = read()?;
                    backend.media.prepare_attachment(&backend.state, &session, target, name, bytes)
                })
                .await;
            if let Err(e) = result {
                let _ = this.update(cx, |this, cx| {
                    this.error = format!("Attachment: {e:#}");
                    cx.notify();
                });
            }
        })
        .detach();
    }

    fn scroll_timeline(&self, name: &str, window: &mut Window, cx: &mut Context<Self>) {
        let contexts = window.context_stack();
        if contexts.iter().any(|key| key.contains("ChatrixWidget")) {
            return;
        }
        if name == "dismiss-read-marker" && !["timeline", "composer"].iter().any(|id|
            self.panels.get(*id).is_some_and(|p| p.focus.contains_focused(window, cx)))
        {
            return;
        }
        let paging_composer = matches!(name, "page-up" | "page-down" | "oldest-unread" | "dismiss-read-marker")
            && contexts.iter().any(|key| key.contains("ChatrixComposer"));
        if self.frame.is_some() || self.share_view.is_some() || self.menu.is_some()
            || self.dialog.is_some() || self.profile_panel.is_some()
            || window.has_active_prompt() || (!paging_composer && contexts.iter().any(|key| key.contains("Input")))
        {
            return;
        }
        let in_thread = name != "oldest-unread" && self.backend.state.read().unwrap().conversation.is_some()
            && self.panels.get("members").is_some_and(|panel| panel.focus.contains_focused(window, cx));
        if let Some(panel) = self.panels.get(if in_thread { "members" } else { "timeline" })
            && self.chat_focus.contains(&panel.focus, window)
            && ShellRoot::dispatch_root_action(&panel.root, name, window, cx)
        {
            cx.stop_propagation();
        }
    }

    fn room_row_focused(&self, window: &Window, cx: &App) -> bool {
        self.panels.get("rooms").is_some_and(|panel| panel.focus.contains_focused(window, cx))
            && window.context_stack().iter().any(|key| key.contains("ChatrixRoomRows"))
    }

    fn focus_after_navigation(&self) {
        let state = self.backend.state.read().unwrap();
        if !state.selection.room.is_empty() && state.room_search_request.is_none()
            && !(self.narrow && state.room_panel.is_some())
            && let Some(session) = self.backend.media.session_id()
        {
            let target = crate::media::AttachmentTarget::room(state.selection.room.clone());
            let _ = self.frame_tx.try_send(bridge::FramePage::FocusComposer { target, session });
        }
    }

    fn cycle_landmark(&mut self, backwards: bool, window: &mut Window, cx: &mut Context<Self>) {
        if self.device.is_empty() || self.frame.is_some() || self.share_view.is_some() || self.profile_panel.is_some()
            || self.dialog.is_some() || self.menu.is_some() || window.has_active_prompt()
        {
            return;
        }
        let focus_timeline = {
            let state = self.backend.state.read().unwrap();
            state.selection.room.is_empty() || state.room_search_request.is_some()
        };
        let stops = [
            ("spaces", "focus-active-space"),
            ("rooms", "focus-room-search"),
            ("rooms", "focus-room-row"),
            (if focus_timeline { "timeline" } else { "composer" }, "focus-chat"),
        ];
        let in_search = window.context_stack().iter().any(|key| key.contains("ChatrixRoomListSearch"));
        let current = stops.iter().position(|(id, name)| {
            (*name != "focus-room-search" || in_search)
                && self.panels.get(*id).is_some_and(|p| p.focus.contains_focused(window, cx))
        });
        let count = stops.len();
        let step = if backwards { count - 1 } else { 1 };
        let start = current.unwrap_or(count - 1);
        for offset in 1..=count {
            let (id, name) = stops[(start + step * offset) % count];
            if let Some(panel) = self.panels.get(id)
                && self.chat_focus.contains(&panel.focus, window)
                && ShellRoot::dispatch_root_action(&panel.root, name, window, cx)
            {
                break;
            }
        }
    }

    fn node(
        &self,
        node: &Node,
        in_column: bool,
        layout: RoomLayout<'_>,
        row_width: Option<Rc<Cell<f32>>>,
        cx: &Context<Self>,
    ) -> Div {
        use crate::config::VisibleWhen;
        let RoomLayout { room, searching, details, profile_slot, maximised, timeline } = layout;
        let visible = |child: &&Node| match child.when {
            Some(VisibleWhen::RoomDetails) => room && (details || profile_slot == Some(child.id.as_str())),
            Some(VisibleWhen::Room) => room,
            Some(VisibleWhen::RoomConversation) => room && !searching,
            Some(VisibleWhen::MainRoom) => room && !maximised,
            Some(VisibleWhen::MaximisedWidget) => room && maximised,
            Some(VisibleWhen::ChatTimeline) => timeline,
            None => true,
        };
        let profile = self.profile_panel.as_ref().filter(|_| profile_slot == Some(node.id.as_str()));
        let thread = profile.is_none() && node.id == "members" && self.backend.state.read().unwrap().conversation.is_some();
        let element = match &node.kind {
            _ if profile.is_some() && !details => div(),
            Kind::Block { .. } => div().when_some(self.panels.get(&node.id), |el, panel| {
                el.track_focus(&panel.focus).child(panel.root.clone())
            }),
            Kind::Row { children } => {
                let measured = children
                    .iter()
                    .any(|n| matches!(n.when, Some(VisibleWhen::RoomDetails)) && n.resize.is_some()
                        || maximised && matches!(n.when, Some(VisibleWhen::ChatTimeline)))
                    .then(|| Rc::new(Cell::new(0.)));
                div()
                    .flex()
                    .flex_row()
                    .children(
                        children
                            .iter()
                            .filter(visible)
                            .map(|n| self.node(n, false, layout, measured.clone(), cx)),
                    )
                    .when_some(measured, |el, width| {
                        el.on_paint(move |bounds, _, _| width.set(bounds.size.width.into()))
                    })
            }
            Kind::Column { children } => div().flex().flex_col().children(
                children
                    .iter()
                    .filter(visible)
                    .map(|n| self.node(n, true, layout, None, cx)),
            ),
        }
        // Keep an existing card mounted so Back can restore its scroll position and focus.
        .when_some(profile, |el, panel| {
            el.relative().child(div().absolute().inset_0().occlude().child(panel.root.clone()))
        })
        .when((node.id == "chat" && timeline && !searching) || thread, |el| {
            el.on_drop(cx.listener(move |this, paths, _, cx| this.drop_attachment(paths, thread, cx)))
        })
        .when(node.id == "timeline" && searching, |el| {
            el.capture_action(cx.listener(|this, _: &gpui_base::input::Escape, _, cx| {
                cx.stop_propagation();
                this.backend.show_room_search(false, None);
            }))
        })
        .when(node.id == "composer" || thread, |el| {
            el.capture_action(cx.listener(move |this, _: &gpui_base::input::Paste, window, cx| {
                this.paste_attachment(thread, window, cx)
            }))
        })
        .min_w_0()
        .min_h_0()
        .overflow_hidden();
        let element = if in_column {
            element.w_full()
        } else {
            element.h_full()
        };
        if matches!(node.when, Some(VisibleWhen::RoomDetails)) && self.narrow {
            let width = match node.size {
                Some(Size::Px { px }) => px,
                _ => 320.,
            };
            return element
                .absolute()
                .right_0()
                .top_0()
                .bottom_0()
                .w(px(width))
                .max_w_full()
                .occlude();
        }
        let chat_on_right = matches!(node.when, Some(VisibleWhen::ChatTimeline)) && maximised && !in_column;
        if chat_on_right && self.narrow {
            return element.w(px(420.)).max_w(relative(0.5)).flex_none();
        }
        let (size, resize) = if chat_on_right {
            (Some(Size::Px { px: 420. }), Some(Resize { min: 320., max: f32::MAX }))
        } else {
            (node.size, node.resize)
        };
        match size {
            Some(Size::Content { content }) => {
                if in_column {
                    element.h_auto().min_h(px(content.min_px)).max_h(px(content.max_px))
                } else {
                    element.w_auto().min_w(px(content.min_px)).max_w(px(content.max_px))
                }.flex_none()
            }
            Some(Size::TextScaled { em, min_px }) => {
                let font_delta = self.backend.state.read().unwrap().appearance.font_delta.unwrap_or(0);
                let extent = px(min_px.max(em * (16. + f32::from(font_delta))));
                if in_column { element.h(extent) } else { element.w(extent) }.flex_none()
            }
            Some(Size::SpaceRail { px: width, expanded_rail_px }) => {
                let expanded = self.backend.state.read().unwrap().space_rail_expanded;
                element.w(px(if expanded { expanded_rail_px } else { width })).flex_none()
            }
            Some(Size::Px { px: n }) if in_column => element.h(px(n)).flex_none(),
            Some(Size::Px { px: width }) if resize.is_some() => {
                let range = resize.unwrap();
                let from_right = chat_on_right || matches!(node.when, Some(VisibleWhen::RoomDetails));
                let id = node.id.clone();
                let state = self.backend.state.read().unwrap();
                let saved = state
                    .selection
                    .widths
                    .get(&id)
                    .copied()
                    .unwrap_or_default();
                let mut size = saved.resolve(width, range);
                let rooms = id == "rooms" && !from_right;
                if from_right {
                    size.collapsed = false;
                } else if self.narrow {
                    size.collapsed = !state.narrow_navigation;
                    if rooms && !size.collapsed {
                        size.width = self.room_divider.reopen(saved, self.narrow_room_width, width, range);
                    }
                } else if id == "rooms"
                    && !matches!(state.room_list_page, crate::backend::RoomListPage::Rooms)
                {
                    size.collapsed = false;
                }
                let narrow = self.narrow;
                if let Some(drag) = self.drag.as_ref().filter(|d| d.id == id) {
                    size = drag.current;
                }
                let colors = gpui_base::Theme::global(cx).tokens.colors;
                let handle = div()
                    .id(SharedString::from(format!("resize-{id}")))
                    .role(Role::Splitter)
                    .aria_label(if chat_on_right { "Resize chat beside widget".to_owned() } else { format!("Resize {id}") })
                    .absolute()
                    .map(|el| {
                        if from_right {
                            el.left_0()
                        } else {
                            el.right_0()
                        }
                    })
                    .top_0()
                    .bottom_0()
                    .w(px(if size.collapsed { COLLAPSED_WIDTH } else { 6. }))
                    .flex()
                    .items_center()
                    .justify_center()
                    .cursor_col_resize()
                    .occlude()
                    .map(|el| {
                        if size.collapsed {
                            let stroke = || div().w(px(1.)).h(px(12.)).bg(colors.foreground);
                            el.bg(colors.surface).border_x_1().border_color(colors.secondary)
                                .gap(px(2.)).child(stroke()).child(stroke())
                                .hover(|el| el.bg(colors.accent))
                                .focus_visible(|el| el.bg(colors.accent).border_color(colors.primary))
                        } else if rooms {
                            el.border_r_1().border_color(colors.secondary)
                                .hover(|el| el.border_r_2().border_color(colors.border))
                                .focus_visible(|el| el.border_r_2().border_color(colors.primary))
                        } else {
                            el.hover(|el| el.bg(hsla(0.45, 0.45, 0.50, 0.25)))
                        }
                    })
                    .when(rooms, |el| {
                        el.tab_index(0)
                            .aria_orientation(Orientation::Vertical)
                            .aria_min_numeric_value(0.)
                            .aria_max_numeric_value(range.max.into())
                            .aria_numeric_value(if size.collapsed { 0. } else { size.width.into() })
                            .on_key_down(cx.listener(move |this, event: &KeyDownEvent, _, cx| {
                                if event.keystroke.modifiers.modified() || this.drag.is_some() {
                                    return;
                                }
                                let mut next = size;
                                let divider = &this.room_divider;
                                let step = (divider.available.get() * 0.05).round().max(1.);
                                let min = if this.narrow { divider.narrow_width(0., range) } else { range.min };
                                match event.keystroke.key.as_str() {
                                    "enter" if this.narrow && size.collapsed => {
                                        next.collapsed = false;
                                        next.width = if this.narrow_room_width.is_some() {
                                            divider.reopen(saved, this.narrow_room_width, width, range)
                                        } else {
                                            divider.narrow_width(divider.expanded_percent.get().unwrap_or(0.), range)
                                        };
                                    }
                                    "enter" => next.collapsed = !size.collapsed,
                                    "home" => next.collapsed = true,
                                    "end" => next = PanelWidth { width: range.max, collapsed: false },
                                    "left" if size.width <= min => next.collapsed = true,
                                    "left" if !size.collapsed => next.width = (size.width - step).max(min),
                                    "right" if size.collapsed => next = PanelWidth { width: min, collapsed: false },
                                    "right" => next.width = (size.width + step).min(range.max),
                                    _ => return,
                                }
                                cx.stop_propagation();
                                if next != size {
                                    this.finish_resize("rooms".into(), size, next);
                                    cx.notify();
                                }
                            }))
                    })
                    .on_mouse_down(
                        MouseButton::Left,
                        cx.listener(move |this, event: &MouseDownEvent, _, cx| {
                            if !from_right && event.click_count == 2 && !size.collapsed {
                                this.finish_resize(
                                    id.clone(),
                                    size,
                                    PanelWidth {
                                        collapsed: true,
                                        ..size
                                    },
                                );
                            } else {
                                let mut range = range;
                                let mut initial = size;
                                if rooms && this.narrow && size.collapsed {
                                    initial.width = this.room_divider.reopen(saved, this.narrow_room_width, width, range);
                                }
                                if from_right && let Some(width) = &row_width {
                                    range.max = (width.get() / 2.).clamp(range.min, range.max);
                                    initial.width = initial.width.min(range.max);
                                }
                                this.drag = Some(PanelDrag {
                                    id: id.clone(),
                                    range,
                                    start: event.position.x,
                                    initial,
                                    current: initial,
                                    from_right,
                                });
                            }
                            cx.stop_propagation();
                            cx.notify();
                        }),
                    );
                let panel = if size.collapsed {
                    div().h_full()
                } else {
                    element
                };
                panel
                    .relative()
                    .when(rooms, |el| {
                        let divider = self.room_divider.clone();
                        // The space rail sits outside the resizable group.
                        el.on_paint(move |bounds, window, _| {
                            let available = window.viewport_size().width - bounds.origin.x;
                            divider.measure(available.into(), size, narrow);
                        })
                    })
                    .w(px(if size.collapsed { COLLAPSED_WIDTH } else { size.width }))
                    .when(from_right, |el| {
                        el.min_w(px(range.min)).max_w(relative(0.5))
                    })
                    .flex_none()
                    .child(handle)
            }
            Some(Size::Px { px: n }) => element.w(px(n)).flex_none(),
            Some(Size::Weight { weight }) => element.flex_basis(px(0.)).flex_grow(weight),
            None => element.flex_1(),
        }
    }
    fn finish_resize(&mut self, id: String, initial: PanelWidth, width: PanelWidth) {
        if self.narrow {
            if id == "rooms" {
                // A space can open the list without going through this handler.
                let expanded = if width.collapsed { initial.width } else { width.width };
                self.narrow_room_width = Some(NarrowRoomWidth {
                    width: expanded,
                    available: self.room_divider.available.get(),
                    saved: self.backend.state.read().unwrap().selection.widths.get("rooms").copied().unwrap_or_default(),
                });
            }
            self.backend.narrow_navigation(!width.collapsed);
        } else {
            let changed = initial.width != width.width;
            let reopen_percent = if id == "rooms" && changed {
                self.layout.room_list_size().and_then(|(_, range)| {
                    self.room_divider.grip_percent(width.width, range)
                })
            } else {
                None
            };
            let changes = config::SavedPanelWidth {
                width: changed.then_some(width.width),
                reopen_percent,
                collapsed: (initial.collapsed != width.collapsed).then_some(width.collapsed),
            };
            self.backend.dispatch(crate::backend::Command::PanelWidth(id, changes));
        }
    }
    fn drag_move(&mut self, event: &MouseMoveEvent, _: &mut Window, cx: &mut Context<Self>) {
        let Some(drag) = &mut self.drag else {
            return;
        };
        if !event.dragging() {
            self.drag = None;
            return;
        }
        let delta: f32 = (event.position.x - drag.start).into();
        if delta.abs() < 2. {
            return;
        }
        let size = if drag.from_right {
            drag.initial.width - delta
        } else if drag.initial.collapsed {
            delta + COLLAPSED_WIDTH
        } else {
            drag.initial.width + delta
        };
        let collapsed = !drag.from_right && size < drag.range.min / 2.;
        drag.current = PanelWidth {
            collapsed,
            width: if collapsed {
                drag.initial.width
            } else {
                size.round().clamp(drag.range.min, drag.range.max)
            },
        };
        cx.notify();
    }
    fn drag_end(&mut self, event: &MouseUpEvent, _: &mut Window, cx: &mut Context<Self>) {
        if let Some(mut drag) = self.drag.take() {
            if drag.initial.collapsed && (event.position.x - drag.start).abs() < px(2.) {
                drag.current.collapsed = false;
            } else if self.narrow && drag.id == "rooms" && !drag.current.collapsed
                && drag.current != drag.initial
            {
                let percent = self.room_divider.percent(drag.current.width);
                drag.current.width = self.room_divider.narrow_width(percent, drag.range);
            }
            if drag.current != drag.initial {
                self.finish_resize(drag.id, drag.initial, drag.current);
            }
            cx.notify();
        }
    }
}
impl Render for ChatWindow {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let narrow = window.viewport_size().width <= px(768.);
        let resizing_row = narrow != self.narrow && self.room_row_focused(window, cx);
        if narrow != self.narrow {
            self.narrow = narrow;
            self.narrow_room_width = None;
            self.drag = None;
            self.backend.narrow_navigation(false);
        }
        let state = self.backend.state.read().unwrap();
        if self.narrow_room_width.is_some_and(|temp| {
            temp.saved != state.selection.widths.get("rooms").copied().unwrap_or_default()
        }) {
            self.narrow_room_width = None;
        }
        let notice = state.notice.clone();
        let user_notice = state.user_notice.clone();
        let update = state.update.clone();
        let session_reminder = state.session_reminders.current();
        let notification_prompt = state.notification_prompt();
        let analytics_prompt = !state.guest && state.analytics_host.is_some() && state.connection == "online"
            && state.legacy_analytics() != Some(false)
            && state.analytics.as_ref().is_some_and(|c| c.enabled.is_none());
        let analytics_owner = state.analytics_owner.clone();
        let legacy_analytics = state.legacy_analytics() == Some(true);
        let dark = state.appearance.dark(state.system_dark, &state.preferences, &state.setting_defaults);
        let font = state.appearance.ui_font(&self.available_fonts);
        let base_size = 16. + f32::from(state.appearance.font_delta.unwrap_or(0));
        let preview = matches!(state.room_list_page, crate::backend::RoomListPage::LinkedRoom(_));
        // Narrow details float over the search field and its Close button.
        // Keep the selected card mounted in state for when search ends.
        let searching = state.room_search_request.is_some();
        let details = !preview && state.room_panel.is_some() && !(narrow && searching);
        let maximised = !preview && !searching && state.has_maximised_widget();
        let room = !state.selection.room.is_empty();
        let timeline = !maximised || !state.widget_hides_chat();
        let profile_slot = if self.profile_panel.is_some() && room && !preview && (!maximised || details) {
            self.layout.find_condition(config::VisibleWhen::RoomDetails)
        } else {
            None
        };
        let layout = RoomLayout { room, searching, details, profile_slot, maximised, timeline };
        let requested = state.verification["phase"] == "requested";
        // A redraw can see the backend selection before update_frame removes
        // the picker and restores its previous focus. Let that update mount
        // the chat before consuming the new composer's focus request.
        let closing_picker = !state.room_switcher_open
            && self.dialog.as_ref().is_some_and(|dialog| dialog.name == "switcher");
        let focus_draft = state.focus_draft.is_some() && !closing_picker;
        drop(state);
        // Full-window viewers temporarily replace the measured lists. Keep
        // their keyed positions and focus handles until chat renders again.
        if matches!(self.frame_page, bridge::FramePage::Keyboard | bridge::FramePage::Image(_)
            | bridge::FramePage::MessageSource { .. })
        {
            herdr_shell::retain_navigation_state(window);
        }
        // Give a newly mounted composer first choice of focus. A fallback to
        // the chat root below is not a newer user focus change.
        if focus_draft
            && let Some(target) = self.backend.state.write().unwrap().focus_draft.take()
            && !preview && (timeline && !searching || target.thread.is_some())
            && let Some(session) = self.backend.media.session_id()
        {
            let tx = self.frame_tx.clone();
            let previous = window.focused(cx);
            window.on_next_frame(move |window, cx| {
                if window.focused(cx).is_none_or(|focus| Some(focus) == previous) {
                    let _ = tx.try_send(bridge::FramePage::FocusComposer { target, session });
                }
            });
        }
        // A layout change or redaction can remove the previous focus target.
        // Check the remounted tree without stealing focus from a newer target.
        let widget_chat = maximised.then_some(timeline);
        if std::mem::take(&mut self.check_restored_focus) || self.widget_chat != widget_chat || resizing_row {
            self.widget_chat = widget_chat;
            if self.frame.is_none() && self.share_view.is_none() && self.menu.is_none() && !window.has_active_prompt()
            {
                let overlay = self.dialog.as_ref().map(|d| &d.panel).or(self.profile_panel.as_ref())
                    .map(|panel| panel.root.downgrade());
                let root = self.chat_focus.clone();
                let previous = window.focused(cx);
                // Crossing the breakpoint can hide a row in either direction.
                // The filter and popups keep their own focus for reopening.
                let composer = self.panels.get("composer").filter(|_| {
                    resizing_row && overlay.is_none() && !searching && !preview && !(narrow && details)
                }).map(|panel| (panel.focus.clone(), panel.root.downgrade()));
                window.on_next_frame(move |window, cx| {
                    if !window.has_rendered_focus()
                        && window.focused(cx).is_none_or(|focus| Some(focus) == previous)
                    {
                        if let Some(panel) = overlay.and_then(|panel| panel.upgrade())
                            && ShellRoot::dispatch_root_action(&panel, "focus-overlay", window, cx)
                        {
                            return;
                        }
                        if let Some((focus, panel)) = composer
                            && root.contains(&focus, window)
                            && let Some(panel) = panel.upgrade()
                            && ShellRoot::dispatch_root_action(&panel, "focus-chat", window, cx)
                        {
                            return;
                        }
                        root.focus(window, cx);
                    }
                });
            }
        }
        if let Some(view) = &self.share_view && !matches!(self.frame_page, bridge::FramePage::Share { .. }) {
            let content = div()
                .size_full()
                .font(font)
                .text_size(px(base_size))
                .bg(rgb(if dark { 0x101317 } else { 0xffffff }))
                .text_color(rgb(if dark { 0xecedef } else { 0x17191c }))
                .child(view.clone());
            return self.with_menus(content, dark, cx);
        }
        let frame_tx = self.frame_tx.clone();
        let content = div()
            .track_focus(&self.chat_focus)
            .capture_action(cx.listener(|this, action: &NavigateRoomList, window, cx| {
                if this.frame.is_none() && this.profile_panel.is_none() && this.dialog.is_none()
                    && !this.device.is_empty()
                    && let Some(panel) = this.panels.get("rooms")
                    && ShellRoot::dispatch_root_action(&panel.root, action.0, window, cx)
                {
                    cx.stop_propagation();
                }
            }))
            .capture_action(cx.listener(|this, action: &SelectSpaceNumber, window, cx| {
                if this.frame.is_some() || this.device.is_empty() {
                    return;
                }
                let state = this.backend.state.read().unwrap();
                if let Some(id) = state.space_order().get(action.0 - 1) {
                    this.backend.dispatch(crate::backend::Command::SelectSpace((*id).to_owned()));
                    drop(state);
                    if this.narrow && window.context_stack().iter().any(|key| key.contains("ChatrixSpaceRow")) {
                        this.focus_after_navigation();
                    }
                }
                cx.stop_propagation();
            }))
            .capture_action(cx.listener(|this, action: &JumpTimeline, window, cx| this.scroll_timeline(action.0, window, cx)))
            .capture_action(cx.listener(|this, _: &gpui_base::input::MovePageUp, window, cx| this.scroll_timeline("page-up", window, cx)))
            .capture_action(cx.listener(|this, _: &gpui_base::input::MovePageDown, window, cx| this.scroll_timeline("page-down", window, cx)))
            .capture_action(cx.listener(|this, _: &FocusRoomSearch, _, cx| {
                let s = this.backend.state.read().unwrap();
                if this.frame.is_none()
                    && !s.selection.room.is_empty()
                    && !matches!(s.room_list_page, crate::backend::RoomListPage::LinkedRoom(_))
                    && s.appearance.ctrl_f_for_search(&s.preferences, &s.setting_defaults)
                {
                    drop(s);
                    cx.stop_propagation();
                    this.backend.show_room_search(true, None);
                }
            }))
            .on_action(cx.listener(|this, _: &KeyboardSettings, _, _| {
                if !this.device.is_empty() && this.frame.is_none() {
                    let _ = this.frame_tx.try_send(bridge::FramePage::Keyboard);
                }
            }))
            .on_action(cx.listener(|this, _: &ToggleRoomPanel, window, cx| {
                let state = this.backend.state.read().unwrap();
                if this.frame.is_some() || !state.has_room_panel || state.selection.room.is_empty()
                {
                    return;
                }
                if this.narrow && state.room_search_request.is_some() {
                    let restore = state.room_panel.is_some();
                    drop(state);
                    this.backend.show_room_search(false, None);
                    if !restore {
                        this.backend.dispatch(Command::ReopenRoomPanel);
                    }
                    return;
                }
                let command = if state.active_room_panel().is_some() {
                    Command::ShowRoomPanel(None)
                } else {
                    this.focus_before_press = window.focused(cx);
                    Command::ReopenRoomPanel
                };
                drop(state);
                this.backend.dispatch(command);
            }))
            .on_mouse_move(cx.listener(Self::drag_move))
            .on_mouse_up(MouseButton::Left, cx.listener(Self::drag_end))
            .on_mouse_up_out(MouseButton::Left, cx.listener(Self::drag_end))
            .capture_any_mouse_down(cx.listener(|this, _, window, cx| {
                if !this.details_open {
                    this.focus_before_press = window.focused(cx);
                }
            }))
            .flex()
            .flex_col()
            .size_full()
            .font(font.clone())
            .text_size(px(base_size))
            .bg(rgb(if dark { 0x101317 } else { 0xffffff }))
            .text_color(rgb(if dark { 0xecedef } else { 0x17191c }))
            .when(!self.error.is_empty(), |el| el.child(self.error.clone()))
            .when(!notice.is_empty() && self.frame.is_none(), |el| {
                el.child(notice)
            })
            .map(|root| match &self.frame {
                Some(frame) => root.child(frame.clone()),
                None => root
                    .when_some(user_notice, |el, notice| el.child(user_notice::banner(notice, dark, cx)))
                    .when_some(update, |el, update| el.child(user_notice::update_banner(update, dark, cx)))
                    .when_some(session_reminder, |el, reminder| el.child(user_notice::sessions(reminder, dark, cx)))
                    .when_some(notification_prompt, |el, title| el.child(user_notice::notifications(title, dark, cx)))
                    .when(analytics_prompt, |el| el.child(user_notice::analytics(analytics_owner, legacy_analytics, dark, cx)))
                    .when(requested, |el| {
                        el.child(
                            div().flex().h(px(26.)).justify_end().px_2().child(
                                div()
                                    .id("account")
                                    .cursor_pointer()
                                    .on_click(cx.listener(move |_, _, _, _| {
                                        let _ = frame_tx.try_send(bridge::FramePage::Account);
                                    }))
                                    .child("Device verification requested · Account"),
                            ),
                        )
                    })
                    .child(self.node(&self.layout, true, layout, None, cx).relative())
                    .when_some(self.profile_panel.as_ref().filter(|_| profile_slot.is_none()), |root, panel| {
                        root.child(
                            div()
                                .absolute()
                                .right_0()
                                .top(px(if requested { 26. } else { 0. }))
                                .bottom_0()
                                .w(px(320.))
                                .max_w_full()
                                .occlude()
                                .child(panel.root.clone()),
                        )
                    })
                    .when_some(self.dialog.as_ref(), |root, dialog| {
                        let overlay = div().absolute().inset_0().occlude().bg(black().opacity(0.45));
                        root.child(overlay.child(dialog.panel.root.clone()))
                    }),
            });
        // Keep the measured lists mounted while sharing a permalink. Removing
        // the chat for even one frame loses its scroll position.
        let content = if let Some(view) = &self.share_view {
            div().size_full().relative().child(content).child(
                div().absolute().inset_0().occlude().bg(black().opacity(0.45))
                    .flex().items_center().justify_center().p(px(8.))
                    .font(font).text_size(px(base_size))
                    .child(div().w(px(520.)).max_w_full().max_h_full().rounded(px(36.))
                        .border_1().border_color(gpui_base::Theme::global(cx).tokens.colors.border)
                        .bg(rgba(0x80808033)).p(px(11.))
                        .child(view.clone())),
            )
        } else {
            content
        };
        self.with_menus(content, dark, cx)
    }
}

#[cfg(test)]
mod room_divider_tests {
    use super::{NarrowRoomWidth, PanelWidth, Resize, RoomDivider, config::SavedPanelWidth};

    #[test]
    fn a_pixel_edit_while_collapsed_replaces_the_grip_share() {
        let divider = RoomDivider::default();
        let range = Resize { min: 200., max: 372. };
        let mut saved = SavedPanelWidth { width: Some(333.), ..Default::default() };
        divider.measure(832., saved.resolve(372., range), false);
        saved.collapsed = Some(true);
        saved.width = Some(250.);
        divider.measure(832., saved.resolve(372., range), false);
        divider.measure(572., saved.resolve(372., range), true);
        assert_eq!(divider.reopen(saved, None, 372., range), 206.);
        assert_eq!(divider.expanded_percent.get(), Some(40.));
        divider.measure(700., saved.resolve(372., range), true);
        let temp = NarrowRoomWidth { width: 229., available: 572., saved };
        assert_eq!(divider.reopen(saved, Some(temp), 372., range), 280.);
    }

    #[test]
    fn a_grip_click_and_enter_remember_different_shares() {
        let divider = RoomDivider::default();
        let size = PanelWidth { width: 372., collapsed: false };
        let range = Resize { min: 200., max: 372. };
        divider.measure(1052., size, false);
        assert_eq!(divider.expanded_percent.get(), Some(35.));
        let saved = divider.grip_percent(size.width, range);
        assert_eq!(saved, Some(35));
        assert_eq!(divider.grip_percent(range.min, range), None);
        divider.measure(701., size, false);
        divider.measure(700., PanelWidth { collapsed: true, ..size }, true);
        assert_eq!(divider.narrow_width(saved.unwrap().into(), range), 245.);
        assert_eq!(divider.narrow_width(divider.expanded_percent.get().unwrap(), range), 371.);
        divider.measure(572., size, true);
        divider.measure(572., PanelWidth { collapsed: true, ..size }, true);
        assert_eq!(divider.expanded_percent.get(), Some(65.));
    }

    #[test]
    fn narrow_percentages_use_the_measured_group_and_layout_limits() {
        let divider = RoomDivider::default();
        let range = Resize { min: 200., max: 372. };
        divider.available.set(572.);
        for percent in [19., 25., 35.] {
            assert_eq!(divider.narrow_width(percent, range), 206.);
        }
        assert_eq!(divider.narrow_width(47.7, range), 275.);
        divider.available.set(700.);
        assert_eq!(divider.narrow_width(35., range), 245.);
        let personal = Resize { min: 240., max: 340. };
        assert_eq!(divider.narrow_width(50., personal), 340.);
        divider.available.set(458.);
        assert_eq!(divider.narrow_width(25., personal), 248.);
    }
}

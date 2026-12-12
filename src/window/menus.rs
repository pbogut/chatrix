use super::{AccountSettings, ChatWindow};
use gpui::{prelude::*, *};
use gpui_base::input;

actions!(
    chatrix,
    [
        ToggleFullScreen,
        MinimizeWindow,
        CloseWindow,
        QuitApplication,
        OpenHelp,
        ApplicationMenu
    ]
);

pub(super) fn install(cx: &mut App) {
    window_command::<ApplicationMenu>(cx, |this, window, cx| {
        if this.menu.is_some() {
            this.dismiss_menu(window, cx);
        } else {
            this.menu = MenuBar::open(0, window, cx);
            cx.notify();
        }
    });
    window_command::<ToggleFullScreen>(cx, |_, window, _| window.toggle_fullscreen());
    window_command::<MinimizeWindow>(cx, |_, window, _| window.minimize_window());
    window_command::<CloseWindow>(cx, |_this, window, _| {
        #[cfg(target_os = "linux")]
        if _this.tray.hide_on_close(window) { return; }
        window.remove_window();
    });
    window_command::<OpenHelp>(cx, |this, _, cx| cx.open_url(&this.backend.help_url));
    window_command::<QuitApplication>(cx, |this, window, cx| {
        if !this
            .backend
            .state
            .read()
            .unwrap()
            .window_settings
            .warn_before_exit()
        {
            cx.quit();
            return;
        }
        let answer = window.prompt(
            PromptLevel::Warning,
            "Quit Chatrix?",
            None,
            &[PromptButton::cancel("Cancel"), PromptButton::ok("Quit")],
            cx,
        );
        cx.spawn(async move |_, cx| {
            if answer.await == Ok(1) {
                cx.update(|app| app.quit());
            }
        })
        .detach();
    });
    let edit = Menu::new("Edit").items([
        MenuItem::os_action("Undo", input::Undo, OsAction::Undo),
        MenuItem::os_action("Redo", input::Redo, OsAction::Redo),
        MenuItem::separator(),
        MenuItem::os_action("Cut", input::Cut, OsAction::Cut),
        MenuItem::os_action("Copy", input::Copy, OsAction::Copy),
        MenuItem::os_action("Paste", input::Paste, OsAction::Paste),
        MenuItem::action("Paste and Match Style", input::PasteAndMatchStyle),
        MenuItem::action("Delete", input::Delete),
        MenuItem::os_action("Select All", input::SelectAll, OsAction::SelectAll),
    ]);
    let preferences = MenuItem::action("Preferences", AccountSettings);
    let fullscreen = MenuItem::action("Toggle Full Screen", ToggleFullScreen);
    let help = Menu::new("Help").items([MenuItem::action("Chatrix Help", OpenHelp)]);
    let quit = MenuItem::action("Quit Chatrix", QuitApplication);
    let window = Menu::new("Window").items([
        MenuItem::action("Minimize", MinimizeWindow),
        MenuItem::action("Close", CloseWindow),
    ]);
    if cfg!(target_os = "macos") {
        cx.set_menus([
            Menu::new("Chatrix").items([preferences, MenuItem::separator(), quit]),
            edit,
            Menu::new("View").items([fullscreen]),
            window,
            help,
        ]);
    } else {
        cx.set_menus([
            Menu::new("File").items([quit]),
            edit,
            Menu::new("View").items([preferences, fullscreen]),
            window,
            help,
        ]);
        cx.bind_keys([
            KeyBinding::new("alt", ApplicationMenu, None),
            KeyBinding::new("f10", ApplicationMenu, None),
            KeyBinding::new("alt-f4", QuitApplication, None),
        ]);
    }
    cx.bind_keys([
        KeyBinding::new("secondary-q", QuitApplication, None),
        KeyBinding::new(
            if cfg!(target_os = "macos") { "alt-cmd-shift-v" } else { "ctrl-shift-v" },
            input::PasteAndMatchStyle,
            Some("Input"),
        ),
    ]);
    cx.bind_keys([KeyBinding::new(
        if cfg!(target_os = "macos") {
            "ctrl-cmd-f"
        } else {
            "f11"
        },
        ToggleFullScreen,
        None,
    )]);
}

fn window_command<A: Action>(
    cx: &mut App,
    run: fn(&mut ChatWindow, &mut Window, &mut Context<ChatWindow>),
) {
    cx.on_action(move |_: &A, cx| {
        if let Some(window) = cx
            .active_window()
            .and_then(|handle| handle.downcast::<ChatWindow>())
        {
            cx.defer(move |cx| {
                let _ = window.update(cx, run);
            });
        }
    });
}

/// GPUI supplies a system menu on macOS. Its Linux and Windows backends
/// retain the same menu definitions for the application to draw.
pub(super) struct MenuBar {
    focus: FocusHandle,
    previous: Option<FocusHandle>,
    menus: Vec<OwnedMenu>,
    selected: usize,
    item: usize,
}

impl MenuBar {
    fn open(selected: usize, window: &mut Window, cx: &mut App) -> Option<Self> {
        let menus = cx.get_menus().filter(|menus| !menus.is_empty())?;
        let previous = window.focused(cx);
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        Some(Self {
            focus,
            previous,
            menus,
            selected,
            item: 0,
        })
    }

    fn items(&self) -> impl Iterator<Item = (&str, &dyn Action)> {
        self.menus[self.selected]
            .items
            .iter()
            .filter_map(|item| match item {
                OwnedMenuItem::Action { name, action, .. } => Some((name.as_str(), &**action)),
                _ => None,
            })
    }
}

impl ChatWindow {
    fn dismiss_menu(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if let Some(menu) = self.menu.take() {
            if let Some(previous) = menu.previous {
                previous.focus(window, cx);
            } else {
                window.blur(cx);
            }
            cx.notify();
        }
    }

    fn menu_command(&mut self, index: usize, window: &mut Window, cx: &mut Context<Self>) {
        let action = self.menu.as_ref().and_then(|menu| {
            menu.items()
                .nth(index)
                .map(|(_, action)| action.boxed_clone())
        });
        self.dismiss_menu(window, cx);
        if let Some(action) = action {
            window.dispatch_action(action, cx);
        }
    }

    fn menu_key(&mut self, event: &KeyDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        let Some(menu) = &mut self.menu else { return };
        let groups = menu.menus.len();
        let count = menu.items().count();
        match event.keystroke.key.as_str() {
            "left" | "right" => {
                let delta = if event.keystroke.key == "right" {
                    1
                } else {
                    groups - 1
                };
                menu.selected = (menu.selected + delta) % groups;
                menu.item = 0;
            }
            "up" if count > 0 => menu.item = (menu.item + count - 1) % count,
            "down" if count > 0 => menu.item = (menu.item + 1) % count,
            "enter" | "space" => {
                let index = menu.item;
                self.menu_command(index, window, cx);
            }
            "escape" | "f10" => self.dismiss_menu(window, cx),
            _ => return,
        }
        cx.stop_propagation();
        cx.notify();
    }

    pub(super) fn with_menus(&self, root: Div, dark: bool, cx: &mut Context<Self>) -> Div {
        let settings = self.backend.state.read().unwrap().window_settings;
        let pinned = !cfg!(target_os = "macos") && settings.always_show_menu_bar();
        let panel = rgb(if dark { 0x202329 } else { 0xf7f9fa });
        let selected = rgb(if dark { 0x383c42 } else { 0xd7dce3 });
        root.when(pinned, |root| root.pt(px(28.)))
            .when(pinned || self.menu.is_some(), |root| {
                let menus = cx.get_menus().unwrap_or_default();
                let labels = menus
                    .iter()
                    .enumerate()
                    .map(|(i, group)| {
                        div()
                            .id(("menu", i))
                            .role(Role::MenuItem)
                            .aria_label(group.name.clone())
                            .w(px(78.))
                            .px_2()
                            .py_1()
                            .cursor_pointer()
                            .when(
                                self.menu.as_ref().is_some_and(|menu| i == menu.selected),
                                |el| el.bg(selected),
                            )
                            .on_mouse_down(MouseButton::Left, |_, window, _| {
                                window.prevent_default()
                            })
                            .on_click(cx.listener(move |this, _, window, cx| {
                                cx.stop_propagation();
                                if let Some(menu) = &mut this.menu {
                                    menu.selected = i;
                                    menu.item = 0;
                                } else {
                                    this.menu = MenuBar::open(i, window, cx);
                                }
                                cx.notify();
                            }))
                            .child(group.name.clone())
                    })
                    .collect::<Vec<_>>();
                let bar = div()
                    .id("desktop-menubar")
                    .flex()
                    .h(px(28.))
                    .w_full()
                    .occlude()
                    .role(Role::MenuBar)
                    .bg(panel)
                    .children(labels);
                let Some(menu) = self.menu.as_ref() else {
                    return root.child(bar.absolute().left_0().top_0());
                };
                let commands = menu
                    .items()
                    .enumerate()
                    .map(|(i, (name, _))| {
                        div()
                            .id(("menu-item", i))
                            .role(Role::MenuItem)
                            .aria_label(name.to_owned())
                            .px_2()
                            .py_1()
                            .cursor_pointer()
                            .hover(|el| el.bg(selected))
                            .when(i == menu.item, |el| el.bg(selected))
                            .on_click(cx.listener(move |this, _, window, cx| {
                                cx.stop_propagation();
                                this.menu_command(i, window, cx)
                            }))
                            .child(name.to_owned())
                    })
                    .collect::<Vec<_>>();
                root.child(
                    div()
                        .id("application-menu")
                        .absolute()
                        .inset_0()
                        .occlude()
                        .track_focus(&menu.focus)
                        .capture_key_down(cx.listener(Self::menu_key))
                        .on_click(cx.listener(|this, _, window, cx| this.dismiss_menu(window, cx)))
                        .child(bar)
                        .child(
                            div()
                                .id("desktop-menu-items")
                                .relative()
                                .ml(px(78. * menu.selected as f32))
                                .w(px(200.))
                                .role(Role::Menu)
                                .bg(panel)
                                .p_1()
                                .children(commands),
                        ),
                )
            })
    }
}

//! GTK stays in the renderer. Nothing from the page gets a native window
//! above the chat, and no desktop or parent window ID crosses the pipe.
use super::{Input, MAX_SIDE};
use gtk::{gdk, glib::translate::IntoGlibPtr, prelude::*};
use std::{
    cell::{Cell, RefCell},
    io::Write,
    rc::Rc,
    time::{Duration, Instant},
};
use webkit2gtk::{
    AuthenticationRequestExt, ColorChooserRequestExt, FileChooserRequestExt, OptionMenuExt,
    SettingsExt, SnapshotOptions, SnapshotRegion, WebViewExt,
};
use wry::{WebViewBuilderExtUnix, WebViewExtUnix};

pub struct Surface {
    window: gtk::OffscreenWindow,
    pending: Rc<Cell<bool>>,
    previous: Rc<RefCell<Snapshot>>,
}

#[derive(Default)]
struct Snapshot {
    generation: u64,
    pixels: Vec<u8>,
    captured: Option<Instant>,
}

impl Snapshot {
    // Both input and late capture callbacks check this deadline. After a
    // stall only GPUI can resume input, by requesting a new generation
    // and displaying it before accepting a new click.
    fn expire(&mut self) {
        if self
            .captured
            .is_some_and(|t| t.elapsed() > Duration::from_secs(1))
        {
            self.invalidate();
        }
    }

    fn invalidate(&mut self) {
        if self.captured.take().is_some() {
            println!("expired:{}", self.generation);
        }
    }

    fn accepts(&self, generation: u64) -> bool {
        self.generation == generation && self.captured.is_some()
    }

    fn refresh(&mut self, generation: u64, data: &[u8]) -> bool {
        self.expire();
        if self.generation == generation && self.captured.is_none() {
            return false;
        }
        self.captured = Some(Instant::now());
        if self.generation == generation && self.pixels == data {
            return false;
        }
        self.generation = generation;
        self.pixels.clear();
        self.pixels.extend_from_slice(data);
        true
    }
}

impl Surface {
    pub fn new() -> Option<Self> {
        let display = gdk::Display::default()?;
        if display.type_().name() != "GdkX11Display" || cfg!(target_endian = "big") {
            return None;
        }
        let window = gtk::OffscreenWindow::new();
        if window.scale_factor() != 1 {
            return None;
        }
        Some(Self {
            window,
            pending: Default::default(),
            previous: Default::default(),
        })
    }

    pub fn build<'a>(&'a self, builder: wry::WebViewBuilder<'a>) -> anyhow::Result<wry::WebView> {
        let view = builder.build_gtk(&self.window)?;
        let web = view.webview();
        if let Some(settings) = WebViewExt::settings(&web) {
            settings
                .set_hardware_acceleration_policy(webkit2gtk::HardwareAccelerationPolicy::Never);
        }
        // Do not let a control in the offscreen page put a GTK dialog
        // outside the tile, including while Chatrix is asking for consent.
        web.connect_context_menu(|_, _, _, _| true);
        web.connect_script_dialog(|_, _| true);
        web.connect_print(|_, _| true);
        web.connect_show_option_menu(|_, menu, _, _| {
            menu.close();
            true
        });
        web.connect_run_color_chooser(|_, request| {
            request.cancel();
            true
        });
        web.connect_run_file_chooser(|_, request| {
            request.cancel();
            true
        });
        web.connect_authenticate(|_, request| {
            request.cancel();
            true
        });
        self.window.show_all();
        Ok(view)
    }

    pub fn handle(&self, input: Input, view: &wry::WebView) {
        let web = view.webview();
        let Some(window) = web.window() else { return };
        let Some(seat) = window.display().default_seat() else {
            return;
        };
        self.previous.borrow_mut().expire();
        match input {
            Input::Paint(w, h, generation) => {
                if !(1..=MAX_SIDE).contains(&w) || !(1..=MAX_SIDE).contains(&h) {
                    return;
                }
                if web.allocated_width() != w as i32 || web.allocated_height() != h as i32 {
                    self.window.set_size_request(w as i32, h as i32);
                    return;
                }
                if self.pending.replace(true) {
                    return;
                }
                // GTK's offscreen pixbuf can miss WebKit's composited layers.
                // Request the visible viewport from WebKit itself, one at a time.
                let pending = self.pending.clone();
                let previous = self.previous.clone();
                web.snapshot(
                    SnapshotRegion::Visible,
                    SnapshotOptions::NONE,
                    gtk::gio::Cancellable::NONE,
                    move |result| {
                        pending.set(false);
                        let Ok(surface) = result else { return };
                        let Ok(image) = surface.map_to_image(None) else {
                            return;
                        };
                        if image.width() != w as i32 || image.height() != h as i32 {
                            return;
                        }
                        let _ = image.with_data(|data| {
                            if data.len() != (w * h * 4) as usize
                                || !previous.borrow_mut().refresh(generation, data)
                            {
                                return;
                            }
                            let mut out = std::io::stdout().lock();
                            let _ = writeln!(out, "frame:{generation},{w},{h}")
                                .and_then(|_| out.write_all(data))
                                .and_then(|_| out.flush());
                        });
                    },
                );
            }
            Input::Click(p) | Input::Wheel(p, ..) => {
                if !self.previous.borrow().accepts(p.generation)
                    || p.x >= p.width
                    || p.y >= p.height
                {
                    return;
                }
                if web.allocated_width() != p.width as i32
                    || web.allocated_height() != p.height as i32
                {
                    self.previous.borrow_mut().invalidate();
                    return;
                }
                if let Input::Wheel(_, dx, dy, mods) = input {
                    let mut event = gdk::Event::new(gdk::EventType::Scroll);
                    let scroll = event.downcast_mut::<gdk::EventScroll>().unwrap().as_mut();
                    scroll.window = window.clone().into_glib_ptr();
                    scroll.x = p.x.into();
                    scroll.y = p.y.into();
                    scroll.x_root = scroll.x;
                    scroll.y_root = scroll.y;
                    scroll.direction = gdk::ffi::GDK_SCROLL_SMOOTH;
                    if mods.control {
                        scroll.state |= gdk::ffi::GDK_CONTROL_MASK;
                    }
                    if mods.alt {
                        scroll.state |= gdk::ffi::GDK_MOD1_MASK;
                    }
                    if mods.platform {
                        scroll.state |= gdk::ffi::GDK_META_MASK;
                    }
                    // Undo GPUI X11's axis swap. WebKitGTK applies its own
                    // when it sees Shift on the native event.
                    (scroll.delta_x, scroll.delta_y) = if mods.shift {
                        scroll.state |= gdk::ffi::GDK_SHIFT_MASK;
                        (dy, dx)
                    } else {
                        (dx, dy)
                    };
                    event.set_device(seat.pointer().as_ref());
                    web.event(&event);
                    return;
                }
                web.grab_focus();
                for kind in [gdk::EventType::ButtonPress, gdk::EventType::ButtonRelease] {
                    let mut event = gdk::Event::new(kind);
                    let button = event.downcast_mut::<gdk::EventButton>().unwrap().as_mut();
                    // GdkEvent owns and releases this reference.
                    button.window = window.clone().into_glib_ptr();
                    button.x = p.x.into();
                    button.y = p.y.into();
                    button.button = 1;
                    event.set_device(seat.pointer().as_ref());
                    web.event(&event);
                }
            }
            Input::Key(key, generation) => {
                if !self.previous.borrow().accepts(generation) {
                    return;
                }
                let sym = match key.as_str() {
                    "backspace" => gdk::keys::constants::BackSpace,
                    "enter" => gdk::keys::constants::Return,
                    "space" => gdk::keys::constants::space,
                    _ if key.chars().count() == 1 => {
                        gdk::keys::Key::from_unicode(key.chars().next().unwrap())
                    }
                    _ => return,
                };
                for kind in [gdk::EventType::KeyPress, gdk::EventType::KeyRelease] {
                    let mut event = gdk::Event::new(kind);
                    let key = event.downcast_mut::<gdk::EventKey>().unwrap().as_mut();
                    key.window = window.clone().into_glib_ptr();
                    key.keyval = *sym;
                    event.set_device(seat.keyboard().as_ref());
                    web.event(&event);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{Duration, Instant, Snapshot};

    #[test]
    fn late_capture_cannot_revive_input_from_the_frozen_page() {
        let mut frame = Snapshot::default();
        assert!(frame.refresh(1, &[1]));
        assert!(!frame.refresh(1, &[1]));
        assert!(frame.accepts(1));
        frame.captured = Some(Instant::now() - Duration::from_secs(2));
        assert!(!frame.refresh(1, &[2]));
        assert!(!frame.accepts(1));
        assert!(frame.refresh(2, &[1]));
        assert!(frame.accepts(2));
        assert!(!frame.accepts(1));
    }
}

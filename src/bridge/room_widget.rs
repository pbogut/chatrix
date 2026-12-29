use crate::{
    backend::Backend,
    widget_viewer::{Inline, Input, MAX_SIDE},
};
use gpui::{prelude::*, *};
use gpui_base::ElementExt;
use herdr_shell::{ComponentArgs, HostValue};
use std::{
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
    },
    time::Duration,
};

pub(super) fn build(mut args: ComponentArgs<'_>, backend: &Backend) -> AnyElement {
    let state = backend.state.read().unwrap();
    let prop = |key| args.props().get(key).and_then(HostValue::as_str);
    let Some(widget) = state.inline_widget.as_ref().filter(|w| {
        prop("roomId") == Some(&w.room)
            && prop("eventId") == Some(&w.event)
            && state.selection.room == w.room
            && state
                .room_widgets
                .as_ref()
                .is_some_and(|r| r.has_tile(&w.event))
    }) else {
        return div()
            .size_full()
            .children(args.take_children())
            .into_any_element();
    };
    Tile {
        id: format!("{}:{}", args.id(), widget.viewer).into(),
        widget: widget.clone(),
    }
    .into_any_element()
}

#[derive(IntoElement)]
struct Tile {
    id: SharedString,
    widget: Inline,
}

impl RenderOnce for Tile {
    fn render(self, window: &mut Window, cx: &mut App) -> impl IntoElement {
        let view = window.use_keyed_state(self.id, cx, |window, cx| {
            cx.new(|cx| Live::new(self.widget, window, cx))
        });
        view.read(cx).clone()
    }
}

struct Live {
    input: async_channel::Sender<Input>,
    frame: Option<Arc<RenderImage>>,
    bounds: Bounds<Pixels>,
    focus: FocusHandle,
    owns_view: bool,
    generation: u64,
    frame_generation: u64,
    clicked: bool,
    _keys: Subscription,
    _paint: Task<()>,
}

impl Live {
    fn new(mut widget: Inline, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let focus = cx.focus_handle();
        cx.on_blur(&focus, window, |this, _, _| this.clicked = false)
            .detach();
        // GPUI resolves key bindings before on_key_down. A mod's printable
        // shortcut must not run when the user types into the page.
        let view = cx.weak_entity();
        let keys = cx.intercept_keystrokes(move |event, window, cx| {
            let Some(view) = view.upgrade() else { return };
            let live = view.read(cx);
            let stroke = &event.keystroke;
            let mods = stroke.modifiers;
            if !live.focus.is_focused(window)
                || !event
                    .context_stack
                    .iter()
                    .any(|k| k.contains("ChatrixWidget"))
                || window.has_active_prompt()
                || mods.control
                || mods.platform
                || mods.alt
            {
                return;
            }
            let text = stroke.key_char.as_ref().unwrap_or(&stroke.key);
            if text.chars().count() == 1 || matches!(text.as_str(), "backspace" | "enter" | "space")
            {
                if live.owns_view && live.clicked {
                    let _ = live
                        .input
                        .try_send(Input::Key(text.clone(), live.generation));
                }
                cx.stop_propagation();
            }
        });
        cx.observe_window_visibility(window, |this, visibility, _, cx| {
            if visibility.is_visible() {
                cx.notify();
            } else {
                this.set_bounds(Bounds::default());
            }
        })
        .detach();
        let mounted = widget.mounted.clone();
        cx.on_release(move |this, cx| {
            if this.owns_view {
                mounted.store(false, Ordering::Release);
            }
            if let Some(frame) = this.frame.take() {
                cx.drop_image(frame, None);
            }
        })
        .detach();
        let input = widget.input.clone();
        let paint = cx.spawn(async move |this, cx| {
            while !widget.input.is_closed() {
                if this
                    .update(cx, |this, cx| this.paint(&mut widget, cx))
                    .is_err()
                {
                    break;
                }
                cx.background_executor()
                    .timer(Duration::from_millis(80))
                    .await;
            }
        });
        Self {
            input,
            frame: None,
            bounds: Bounds::default(),
            focus,
            owns_view: false,
            generation: 0,
            frame_generation: 0,
            clicked: false,
            _keys: keys,
            _paint: paint,
        }
    }

    fn paint(&mut self, widget: &mut Inline, cx: &mut Context<Self>) {
        let (w, h) = self.size();
        if w == 0 || h == 0 {
            if self.owns_view {
                self.owns_view = false;
                widget.mounted.store(false, Ordering::Release);
                if let Some(old) = self.frame.take() {
                    cx.drop_image(old, None);
                    cx.notify();
                }
            }
            return;
        }
        // A personal layout can mount the same event twice. Only one
        // visible tile may size the page and receive input.
        if !self.owns_view && widget.mounted.swap(true, Ordering::AcqRel) {
            return;
        }
        self.owns_view = true;
        let (generation, frame) = widget.frames.borrow_and_update().clone();
        if generation == self.generation && (frame.is_none() || self.frame != frame) {
            if frame.is_none() {
                self.invalidate();
            } else {
                self.frame_generation = generation;
            }
            if let Some(old) = std::mem::replace(&mut self.frame, frame) {
                cx.drop_image(old, None);
            }
            cx.notify();
        }
        let _ = self.input.try_send(Input::Paint(w, h, self.generation));
    }

    fn invalidate(&mut self) {
        static NEXT: AtomicU64 = AtomicU64::new(1);
        self.generation = NEXT.fetch_add(1, Ordering::Relaxed);
        self.clicked = false;
    }

    fn set_bounds(&mut self, bounds: Bounds<Pixels>) {
        // A newly mounted tile must wait for a fresh snapshot, even at
        // the same size. The page may have changed behind settings.
        if self.bounds.size != bounds.size {
            self.invalidate();
        }
        self.bounds = bounds;
    }

    fn size(&self) -> (u32, u32) {
        viewport(self.bounds.size)
    }
}

fn viewport(bounds: Size<Pixels>) -> (u32, u32) {
    let (w, h) = (f32::from(bounds.width), f32::from(bounds.height));
    let scale = (w.max(h) / MAX_SIDE as f32).max(1.);
    ((w / scale).round() as u32, (h / scale).round() as u32)
}

impl Render for Live {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let view = cx.entity();
        let generation = self.frame_generation;
        div()
            .id("live-widget")
            .size_full()
            .overflow_hidden()
            .occlude()
            .track_focus(&self.focus)
            .key_context("ChatrixWidget")
            .relative()
            .on_prepaint(move |bounds, window, cx| {
                view.update(cx, |this, _| {
                    this.set_bounds(
                        if window.is_visible() && bounds.intersects(&window.content_mask().bounds) {
                            bounds
                        } else {
                            Bounds::default()
                        },
                    );
                });
            })
            .when_some(self.frame.clone(), |d, frame| {
                d.child(img(frame).size_full().object_fit(ObjectFit::Fill))
            })
            // A border on the tile itself would resize WebKit on focus.
            .when(self.clicked && self.focus.is_focused(window), |d| {
                d.child(
                    div()
                        .absolute()
                        .inset_0()
                        .border_1()
                        .border_color(rgb(0x368bd6)),
                )
            })
            .on_any_mouse_down(
                cx.listener(move |this, event: &MouseDownEvent, window, cx| {
                    window.prevent_default();
                    cx.stop_propagation();
                    if event.button != MouseButton::Left || window.has_active_prompt() {
                        return;
                    }
                    // Even while waiting for a fresh frame, typing after
                    // a click here must not edit or send the chat draft.
                    this.focus.focus(window, cx);
                    this.clicked = false;
                    cx.notify();
                    let (w, h) = this.size();
                    if !this.owns_view
                        || this.generation != generation
                        || !this
                            .frame
                            .as_ref()
                            .is_some_and(|frame| frame.size(0) == size(w.into(), h.into()))
                    {
                        return;
                    }
                    let p = event.position - this.bounds.origin;
                    let x = p.x / this.bounds.size.width * w as f32;
                    let y = p.y / this.bounds.size.height * h as f32;
                    this.clicked = this
                        .input
                        .try_send(Input::Click(x as u32, y as u32, w, h, generation))
                        .is_ok();
                }),
            )
            // Releases also carry the typed character on X11. Keep them
            // off the enclosing mod's key handlers, just like presses.
            .on_key_up(|_, _, cx| cx.stop_propagation())
    }
}

#[cfg(test)]
mod tests {
    use super::viewport;
    use gpui::{Size, px, size};

    #[test]
    fn viewport_preserves_proportions_at_the_frame_limit() {
        assert_eq!(viewport(size(px(312.), px(611.))), (312, 611));
        assert_eq!(viewport(size(px(3072.), px(1440.))), (2048, 960));
        assert_eq!(viewport(size(px(1440.), px(3072.))), (960, 2048));
        assert_eq!(viewport(Size::default()), (0, 0));
    }
}

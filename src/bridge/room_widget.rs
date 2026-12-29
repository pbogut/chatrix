use crate::{
    backend::Backend,
    widget_viewer::{Inline, Input, MAX_SIDE, Pointer},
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
    let Some(widget) = Inline::current(&state)
        .filter(|w| prop("roomId") == Some(&w.room) && prop("eventId") == Some(&w.event))
    else {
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

    fn pointer(&self, position: Point<Pixels>, generation: u64) -> Option<Pointer> {
        if !self.owns_view || self.generation != generation {
            return None;
        }
        let p = map_pointer(self.bounds, position, generation)?;
        (self.frame.as_ref()?.size(0) == size(p.width.into(), p.height.into())).then_some(p)
    }
}

fn viewport(bounds: Size<Pixels>) -> (u32, u32) {
    let (w, h) = (f32::from(bounds.width), f32::from(bounds.height));
    let scale = (w.max(h) / MAX_SIDE as f32).max(1.);
    ((w / scale).round() as u32, (h / scale).round() as u32)
}

fn map_pointer(
    bounds: Bounds<Pixels>,
    position: Point<Pixels>,
    generation: u64,
) -> Option<Pointer> {
    if !bounds.contains(&position) {
        return None;
    }
    let (width, height) = viewport(bounds.size);
    let offset = position - bounds.origin;
    let x = (offset.x / bounds.size.width * width as f32) as u32;
    let y = (offset.y / bounds.size.height * height as f32) as u32;
    (x < width && y < height).then_some(Pointer {
        x,
        y,
        width,
        height,
        generation,
    })
}

fn wheel_ticks(delta: ScrollDelta, bounds: Size<Pixels>, shift: bool) -> Option<(f64, f64)> {
    // Undo GPUI X11's Shift swap. WebKitGTK swaps both the deltas and their
    // per-axis pixel steps, so convert to native axes before counting ticks.
    let axes = |x, y| if shift { (y, x) } else { (x, y) };
    let (dx, dy) = match delta {
        // GPUI X11 reports three lines per notch. GTK uses the opposite sign.
        ScrollDelta::Lines(d) => axes(-f64::from(d.x) / 3., -f64::from(d.y) / 3.),
        ScrollDelta::Pixels(d) => {
            let (w, h) = viewport(bounds);
            let (x, y) = axes(
                f64::from(d.x / bounds.width) * f64::from(w),
                f64::from(d.y / bounds.height) * f64::from(h),
            );
            // WebKitGTK's Scrollbar::pixelsPerLineStep for a mouse.
            let step = |extent| f64::from(extent).powf(2. / 3.).floor();
            (-x / step(w), -y / step(h))
        }
    };
    (dx.is_finite() && dy.is_finite() && (dx != 0. || dy != 0.)).then_some((dx, dy))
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
                    if let Some(p) = this.pointer(event.position, generation) {
                        this.clicked = this.input.try_send(Input::Click(p)).is_ok();
                    }
                }),
            )
            .on_scroll_wheel(
                cx.listener(move |this, event: &ScrollWheelEvent, window, cx| {
                    // Keep the wheel inside the tile even at a scroll boundary.
                    // Hovering never transfers keyboard focus to the page.
                    window.prevent_default();
                    cx.stop_propagation();
                    if window.is_visible()
                        && !window.has_active_prompt()
                        && let Some(p) = this.pointer(event.position, generation)
                        && let Some((dx, dy)) =
                            wheel_ticks(event.delta, this.bounds.size, event.shift)
                    {
                        let _ = this
                            .input
                            .try_send(Input::Wheel(p, dx, dy, event.modifiers));
                    }
                }),
            )
            // Releases also carry the typed character on X11. Keep them
            // off the enclosing mod's key handlers, just like presses.
            .on_key_up(|_, _, cx| cx.stop_propagation())
    }
}

#[cfg(test)]
mod tests {
    use super::{map_pointer, viewport, wheel_ticks};
    use gpui::{Bounds, ScrollDelta, Size, point, px, size};

    #[test]
    fn pointer_tracks_the_scaled_page_and_excludes_the_adjacent_chat() {
        let tile = Bounds::new(point(px(450.), px(110.)), size(px(3072.), px(1440.)));
        let p = map_pointer(tile, point(px(1986.), px(470.)), 9).unwrap();
        assert_eq!(
            (p.x, p.y, p.width, p.height, p.generation),
            (1024, 240, 2048, 960, 9)
        );
        for (x, y) in [(449., 110.), (450., 109.), (3522., 110.), (450., 1550.)] {
            assert!(map_pointer(tile, point(px(x), px(y)), 9).is_none());
        }
        assert!(map_pointer(Bounds::default(), point(px(0.), px(0.)), 9).is_none());
    }

    #[test]
    fn wheel_preserves_fractional_ticks_and_scales_pixel_motion_on_both_axes() {
        let bounds = size(px(4096.), px(2048.));
        let lines = |x, y| wheel_ticks(ScrollDelta::Lines(point(x, y)), bounds, false);
        assert_eq!(lines(1.5, -3.), Some((-0.5, 1.)));
        assert_eq!(lines(-3., 6.), Some((1., -2.)));
        assert_eq!(lines(0., 0.), None);
        assert_eq!(lines(f32::NAN, 1.), None);
        // 2048 and 1024 px viewports take 161 and 101 px per tick.
        let pixels = ScrollDelta::Pixels(point(px(-161.), px(202.)));
        assert_eq!(wheel_ticks(pixels, bounds, false), Some((0.5, -1.)));
        let shifted = ScrollDelta::Pixels(point(px(-202.), px(161.)));
        assert_eq!(wheel_ticks(shifted, bounds, true), Some((-0.5, 1.)));
        let shifted = ScrollDelta::Lines(point(-3., 0.));
        assert_eq!(wheel_ticks(shifted, bounds, true), Some((0., 1.)));
    }

    #[test]
    fn viewport_preserves_proportions_at_the_frame_limit() {
        assert_eq!(viewport(size(px(312.), px(611.))), (312, 611));
        assert_eq!(viewport(size(px(3072.), px(1440.))), (2048, 960));
        assert_eq!(viewport(size(px(1440.), px(3072.))), (960, 2048));
        assert_eq!(viewport(Size::default()), (0, 0));
    }
}

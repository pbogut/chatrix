//! `v_virtual_list` / `h_virtual_list` — the one component that enters the VM
//! on a frame's budget.
//!
//! Every other binding in this directory turns a finished description into
//! elements and never calls script again. A virtualized list cannot: which rows
//! exist depends on where the list has been scrolled, and GPUI only knows that
//! during layout. So base's `render_items` closure runs from inside layout and
//! prepaint — once to measure a representative item, once to place the visible
//! window — and each of those calls reaches the script.
//!
//! The exception is stated in full in [`crate::materialize`]'s module comment,
//! along with what confines it. This file is about the two decisions the
//! confinement forced.
//!
//! # A row cannot register a handler
//!
//! The natural script for a list is `row.on_click(...)`, one handler per row.
//! It cannot work here, and the reason is worth writing down because it is not
//! obvious from either side.
//!
//! Callbacks belong to the snapshot that registered them: a generation is
//! opened when a script render begins, committed when it succeeds, and retired
//! when the snapshot drops. That lifetime is exactly right for a description
//! that stands until script state changes — and exactly wrong for a row, which
//! is rebuilt on every frame the list is on screen. Twenty visible rows over a
//! thousand frames of scrolling would leave twenty thousand persistent
//! JavaScript functions in the arena, unreachable and unreleased, for as long
//! as the view stood.
//!
//! So registering one is refused where it is written, and the list carries a
//! single `on_item_click((key, cx) => …)` instead — registered from the view's
//! `render()`, in the ordinary way, with the ordinary lifetime. The key comes
//! from the list's required `get_key(index)` and is captured with the hit box.
//! An event delivered from an older frame therefore still identifies the item
//! that owned that box rather than whichever item later moved into its index.
//!
//! A button inside a row can provide its own `item_action` key. It calls the
//! same list handler and stops the click before it reaches the containing row.
//!
//! # The geometry is base's, the pairing is by name
//!
//! Base's `VirtualList` paints no scrollbar of its own — its showcase puts one
//! beside it — so the bar is an explicit [`Scrollbar`] the script places, paired
//! with the list by the id both were given. See
//! [`crate::materialize::components::scrollbar`] for how that pairing works;
//! all this file does is make sure the position the list scrolls is the one
//! filed under its name.
//!
//! [`Scrollbar`]: gpui_base::Scrollbar

use std::{
    cell::{Cell, RefCell},
    ops::Range,
    rc::{Rc, Weak},
};

use gpui::{
    AnyElement, App, AppContext as _, Axis, Bounds, Context, ElementId, Empty, EntityId, GlobalElementId, InspectorElementId,
    InteractiveElement as _, IntoElement, MouseButton, ParentElement as _, Pixels, Refineable as _, Render, SharedString,
    StatefulInteractiveElement as _, StyleRefinement, Styled as _, Window, canvas, div,
};
use gpui_base::{VirtualListScrollHandle, h_virtual_list, v_virtual_list};

use crate::{
    engine::ShellRuntime,
    materialize::{
        Behavior, Children, StateStyles,
        components::scrollbar::{SharedScroll, shared_scroll_position},
        materialize_subtree, warn_ignored_key, warn_unhonoured_a11y,
    },
    spec::{CallbackId, VirtualListSpec},
};

/// The entity base's constructor takes.
///
/// `v_virtual_list(view, …)` calls `view.update(cx, …)` for one reason: to hand
/// the item renderer a `Context`. The shell has nothing to put there — its
/// renderer reads no Rust state at all, only a runtime and a callback id, and
/// it captures both — so this is a placeholder, kept in window element state
/// under the list's own name so that it is the same entity every frame.
///
/// Deliberately *not* the `ScriptView`. That would mean taking a mutable borrow
/// of the view from inside GPUI's layout pass, on behalf of a closure that
/// never reads it — a borrow whose safety the shell would then have to keep
/// arguing for every time a list ended up nested inside something.
/// The two things a script can put on any lazy list that it cannot honour.
///
/// Shared with [`super::list`], which has the same two: what a list draws is
/// whatever its item renderer returns, and the list itself has no hit state.
pub(in crate::materialize) fn warn_lazy_list_misuse(
    name: &str,
    children: &Children,
    states: &StateStyles,
) {
    if !children.is_empty() {
        tracing::warn!(
            "children are dropped on a {name}: its contents are whatever the item renderer \
             returns"
        );
    }
    if states.hover.is_some() || states.active.is_some() || states.focus.is_some() {
        tracing::warn!(
            "state styles are ignored on a {name}: it has no interactive state of its own. \
             Put them on the rows the item renderer returns, or on an element around the list"
        );
    }
}

/// A floating control above a row can fall outside the list's clip. Only
/// defer a displaced control: the rows below it would otherwise paint over
/// its buttons. Keep the original layout so hovering never moves a message.
pub(in crate::materialize) struct RowOverlay(pub(in crate::materialize) Option<AnyElement>);

impl IntoElement for RowOverlay {
    type Element = Self;
    fn into_element(self) -> Self { self }
}

impl gpui::Element for RowOverlay {
    type RequestLayoutState = ();
    type PrepaintState = ();

    fn id(&self) -> Option<ElementId> { None }
    fn source_location(&self) -> Option<&'static std::panic::Location<'static>> { None }

    fn request_layout(
        &mut self, _: Option<&GlobalElementId>, _: Option<&InspectorElementId>, window: &mut Window, cx: &mut App,
    ) -> (gpui::LayoutId, ()) {
        (self.0.as_mut().unwrap().request_layout(window, cx), ())
    }

    fn prepaint(
        &mut self, _: Option<&GlobalElementId>, _: Option<&InspectorElementId>, bounds: Bounds<Pixels>,
        _: &mut (), window: &mut Window, cx: &mut App,
    ) {
        let clip = window.content_mask();
        if bounds.top() < clip.bounds.top() && bounds.size.height <= clip.bounds.size.height {
            let mut offset = window.element_offset();
            offset.y += clip.bounds.top() - bounds.top();
            window.defer_draw(self.0.take().unwrap(), offset, 0, Some(clip));
        } else {
            self.0.as_mut().unwrap().prepaint(window, cx);
        }
    }

    fn paint(
        &mut self, _: Option<&GlobalElementId>, _: Option<&InspectorElementId>, _: Bounds<Pixels>,
        _: &mut (), _: &mut (), window: &mut Window, cx: &mut App,
    ) {
        if let Some(child) = &mut self.0 {
            child.paint(window, cx);
        }
    }
}

struct VirtualItems;

impl Render for VirtualItems {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        Empty
    }
}

#[allow(clippy::too_many_arguments)]
pub(in crate::materialize) fn virtual_list(
    runtime: &Rc<ShellRuntime>,
    spec: &VirtualListSpec,
    refinement: StyleRefinement,
    behavior: Behavior,
    states: StateStyles,
    children: Children,
    window: &mut Window,
    cx: &mut App,
) -> AnyElement {
    let name = match spec.axis() {
        Axis::Vertical => "v_virtual_list",
        Axis::Horizontal => "h_virtual_list",
    };
    warn_ignored_key(&behavior, name);
    // `VirtualList` is an `Element` with a `Styled` impl and nothing else: no
    // `Interactivity` of its own is reachable, so there is no focus handle,
    // role or hit state for any of this to land on.
    warn_unhonoured_a11y(&behavior, name, &[]);
    warn_lazy_list_misuse(name, &children, &states);

    let identity = ElementId::Name(SharedString::from(spec.id().to_owned()));
    let scroll = scroll_position(runtime, &behavior, &identity, window, cx);
    let host = window.use_keyed_state((identity.clone(), "virtual-list"), cx, |_, _| VirtualItems);

    // Weak, so an element outliving its runtime renders nothing rather than
    // keeping the VM alive for the length of a frame.
    let weak = Rc::downgrade(runtime);
    let get_key = spec.get_key();
    let render_items = spec.render_items();
    let handlers = ItemHandlers {
        click: behavior.on_item_click,
        hover: behavior.on_item_hover,
        focus: behavior.on_focused_item.map(|id| {
            FocusedItem::new(id, &identity, weak.clone(), window, cx)
        }),
        secondary_click: behavior
            .on_item_secondary_click
            .map(|callback| (callback, host.entity_id())),
        reorder: None,
        visible: None,
        range: None,
        dwell: None,
    };
    let describe = move |_: &mut VirtualItems,
                         range: Range<usize>,
                         window: &mut Window,
                         cx: &mut Context<VirtualItems>| {
        render_range(&weak, get_key, render_items, &handlers, range, window, cx)
    };

    let sizes = spec.sizes().clone();
    let mut list = match spec.axis() {
        Axis::Vertical => v_virtual_list(host, identity, sizes, describe),
        Axis::Horizontal => h_virtual_list(host, identity, sizes, describe),
    }
    .track_scroll(&scroll);

    if let Some(index) = behavior.item_to_measure_index {
        list = list.with_item_to_measure_index(index);
    }

    list.style().refine(&refinement);
    list.into_any_element()
}

/// The scroll position this list drives, which is also the one a `Scrollbar`
/// naming the same id will find.
///
/// The wrapper is retained rather than rebuilt each frame because it carries
/// more than an offset: the item count, the content size measured during the
/// last prepaint, and any pending `scroll_to_item`. A fresh one every frame
/// would drop all three, and `scroll_to_item` would never fire — the request is
/// made between two frames and consumed by the next.
///
/// The write-through at the end is the pairing. A `Scrollbar` looks its
/// position up by name, and that lookup would otherwise create an unrelated
/// one: a bar laid out, painted, hit-tested and completely inert. A bar
/// materialized *before* the list in the very first frame reads the value it
/// created rather than this one, and picks this one up on the next frame —
/// which is also the first frame in which anything has a size to scroll.
fn scroll_position(
    runtime: &Rc<ShellRuntime>,
    behavior: &Behavior,
    identity: &ElementId,
    window: &mut Window,
    cx: &mut App,
) -> VirtualListScrollHandle {
    let owned = behavior.virtual_scroll.and_then(|handle| {
        let entities = runtime.entities();
        let scroll = entities.virtual_scroll(handle);
        if scroll.is_none() {
            tracing::error!("virtual list scroll handle {handle} is no longer live");
        } else {
            entities.record_scroll_layout(handle);
        }
        scroll
    });

    let scroll = owned.unwrap_or_else(|| {
        window
            .use_keyed_state((identity.clone(), "virtual-list-scroll"), cx, |_, _| {
                VirtualListScrollHandle::new()
            })
            .read(cx)
            .clone()
    });

    shared_scroll_position(identity, window, cx).update(cx, |shared, _| {
        *shared = SharedScroll::Handle(scroll.base_handle().clone())
    });

    scroll
}

/// Describes one window of items and turns it into elements.
///
/// Both halves are timed together because from a frame's point of view they are
/// one cost, and both are the frame's: see [`crate::metrics`].
pub(super) fn render_range(
    runtime: &Weak<ShellRuntime>,
    get_key: CallbackId,
    render_items: CallbackId,
    handlers: &ItemHandlers,
    range: Range<usize>,
    window: &mut Window,
    cx: &mut App,
) -> Vec<AnyElement> {
    let Some(runtime) = runtime.upgrade() else {
        return Vec::new();
    };

    runtime.metrics().time_frame_script(|| {
        let Some(described) = runtime.render_virtual_items(
            render_items,
            get_key,
            (handlers.click, handlers.hover),
            range.clone(),
            window,
            cx,
        ) else {
            return Vec::new();
        };

        // Base zips the returned elements against the range, so a short answer
        // silently leaves the tail of the window blank and a long one silently
        // drops the surplus. Neither reads as "the renderer returned the wrong
        // number of rows", which is what it is.
        if described.roots().len() != range.len() {
            tracing::warn!(
                "a virtual list's item renderer returned {} elements for items {}..{}; it is \
                 called once per visible range and must return one element per item in it",
                described.roots().len(),
                range.start,
                range.end
            );
        }

        described
            .roots()
            .iter()
            .zip(described.keys())
            .zip(range)
            .map(|((root, key), index)| {
                let item = materialize_subtree(&runtime, described.arena(), *root, window, cx);
                let item = if let Some((_, list)) = handlers.secondary_click {
                    gpui_base::TextSelection::list_item(list, index as u32, item).into_any_element()
                } else {
                    item
                };
                if handlers.is_empty() {
                    item
                } else {
                    clickable(item, key.clone(), index, handlers, &runtime)
                }
            })
            .collect()
    })
}

/// A list with no handlers gets its rows exactly as the renderer built them.
#[derive(Default)]
pub(in crate::materialize) struct ItemHandlers {
    /// `on_item_click`: the key, on a click.
    pub(in crate::materialize) click: Option<CallbackId>,
    pub(in crate::materialize) hover: Option<CallbackId>,
    pub(super) focus: Option<FocusedItem>,
    /// `on_item_secondary_click`: the key and the press, on a right press.
    pub(in crate::materialize) secondary_click: Option<(CallbackId, EntityId)>,
    pub(super) visible: Option<VisibleItem>,
    pub(super) range: Option<VisibleRange>,
    pub(super) dwell: Option<super::list_dwell::Observation>,
    pub(super) reorder: Option<(gpui::Entity<Cell<Option<CallbackId>>>, Rc<crate::spec::ListReorder>)>,
}

impl ItemHandlers {
    fn is_empty(&self) -> bool {
        self.click.is_none()
            && self.hover.is_none()
            && self.focus.is_none()
            && self.secondary_click.is_none()
            && self.visible.is_none()
            && self.range.is_none()
            && self.dwell.is_none()
            && self.reorder.is_none()
    }
}

#[derive(Clone)]
pub(super) struct FocusedItem(Rc<RefCell<Option<String>>>);

impl FocusedItem {
    pub(super) fn new(
        callback: CallbackId,
        id: &ElementId,
        runtime: Weak<ShellRuntime>,
        window: &mut Window,
        cx: &mut App,
    ) -> Self {
        let last = window.use_keyed_state((id.clone(), "item-focus"), cx, |_, _| None);
        let current = Self(Default::default());
        let painted = current.clone();
        // Compare once after paint, including frames where the list became empty.
        window.defer(cx, move |window, cx| {
            let key = painted.0.take();
            if &key != last.read(cx) && let Some(runtime) = runtime.upgrade() {
                last.update(cx, |last, _| *last = key.clone());
                runtime.dispatch_host_event(
                    callback,
                    key.map_or(crate::HostValue::Null, Into::into),
                    window,
                    cx,
                );
            }
        });
        current
    }
}

#[derive(Clone)]
pub(super) struct VisibleItem {
    pub callback: CallbackId,
    pub pending: Rc<RefCell<Option<String>>>,
    pub last: Rc<RefCell<Option<String>>>,
}

#[derive(Clone)]
pub(super) struct VisibleRange {
    pub callback: CallbackId,
    pub count: usize,
    pub pending: Rc<Cell<Option<(usize, usize, bool)>>>,
    pub last: Rc<Cell<Option<(usize, usize, bool)>>>,
}

impl VisibleRange {
    fn observe(
        self,
        index: usize,
        bottom_visible: bool,
        runtime: Weak<ShellRuntime>,
        window: &mut Window,
        cx: &mut App,
    ) {
        let at_end = index + 1 == self.count && bottom_visible;
        if let Some((first, last, end)) = self.pending.get() {
            self.pending.set(Some((first.min(index), last.max(index), end || at_end)));
            return;
        }
        self.pending.set(Some((index, index, at_end)));
        window.defer(cx, move |window, cx| {
            let Some(range) = self.pending.take() else { return };
            if self.last.replace(Some(range)) != Some(range)
                && let Some(runtime) = runtime.upgrade()
            {
                let (first, last, at_end) = range;
                let range = crate::HostValue::Object(vec![
                    ("first".into(), (first as f64).into()),
                    ("last".into(), (last as f64).into()),
                    ("atEnd".into(), at_end.into()),
                ]);
                runtime.dispatch_host_event(self.callback, range, window, cx);
            }
        });
    }
}

#[derive(Clone)]
struct DraggedRow {
    list: EntityId,
    key: String,
    label: SharedString,
}

impl Render for DraggedRow {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let colors = gpui_base::Theme::global(cx).tokens.colors;
        div()
            .px_2().py_1().rounded_md()
            .bg(colors.surface)
            .text_color(colors.surface_foreground)
            .border_1().border_color(colors.border)
            .child(self.label.clone())
    }
}

/// Wraps one row in the hit box that reports its stable domain key.
///
/// Only when the script asked for it: a list with no row handler gets its rows
/// exactly as the renderer built them.
///
/// The key also becomes the row's element identity; index remains only the
/// current coordinate used to ask the renderer for a window.
///
/// The box is `size_full` so that the whole row is clickable rather than only
/// the text in it. Under the definite space base gives each item during
/// prepaint that is the row's own box; under the min-content space it uses to
/// *measure* an item, a percentage has no parent size to resolve against and
/// falls back to the content, so the wrapper cannot inflate the size the list
/// infers for its cross axis.
///
/// A secondary press is reported with the row's own box, the way a press on
/// any other element is reported with that element's, so `local_position`
/// means the same thing in both handlers.
fn clickable(
    item: AnyElement,
    key: String,
    index: usize,
    handlers: &ItemHandlers,
    runtime: &Rc<ShellRuntime>,
) -> AnyElement {
    let mut row = div();
    if let Some(focus) = handlers.focus.clone() {
        let key = key.clone();
        row = row.on_paint(move |_, window, _| {
            if window.painting_focused_subtree() {
                focus.0.replace(Some(key));
            }
        });
    }
    let mut row = row
        .id(ElementId::Name(SharedString::from(format!(
            "gpui-shell-virtual-item:{key}"
        ))))
        .size_full();
    if let Some((state, reorder)) = &handlers.reorder {
        let list = state.entity_id();
        let label = reorder.labels.get(&key);
        if let Some(label) = label {
            let drag = DraggedRow { list, key: key.clone(), label: label.clone().into() };
            let state = state.clone();
            let runtime = Rc::downgrade(runtime);
            row = row.on_drag(drag, move |item, _, window, cx| {
                if let Some(callback) = state.read(cx).get() && let Some(runtime) = runtime.upgrade() {
                    runtime.dispatch_host_event(callback, item.key.clone().into(), window, cx);
                }
                let origin = window.window_handle();
                let escape = cx.intercept_keystrokes(move |event, window, cx| {
                    if event.keystroke.key == "escape" && window.window_handle() == origin && cx.stop_active_drag(window) {
                        cx.stop_propagation();
                    }
                });
                let state = state.downgrade();
                let runtime = runtime.clone();
                cx.new(|cx| {
                    cx.on_release_in(window, move |_, window, cx| {
                        drop(escape);
                        if let Some(state) = state.upgrade()
                            && let Some(callback) = state.read(cx).get()
                            && let Some(runtime) = runtime.upgrade()
                        {
                            runtime.dispatch_host_event(callback, crate::HostValue::Null, window, cx);
                        }
                    }).detach();
                    item.clone()
                })
            }).drag_threshold(gpui::px(5.));
        }
        if reorder.targets.as_ref().map_or(label.is_some(), |keys| keys.contains(&key)) {
            let target = key.clone();
            let callback = reorder.callback;
            let runtime = Rc::downgrade(runtime);
            row = row
                .can_drop(move |drag, _, _| {
                    drag.downcast_ref::<DraggedRow>().is_some_and(|r| r.list == list)
                })
                .drag_over::<DraggedRow>(|style, _, _, cx| style.bg(gpui_base::Theme::global(cx).tokens.colors.secondary))
                .on_drop(move |source: &DraggedRow, window, cx| {
                    if source.list == list && source.key != target && let Some(runtime) = runtime.upgrade() {
                        runtime.dispatch_item_reorder(callback, &source.key, &target, window, cx);
                    }
                });
        }
    }
    if handlers.visible.is_some() || handlers.dwell.is_some() || handlers.range.is_some() {
        let visible = handlers.visible.clone();
        let dwell = handlers.dwell.clone();
        let range = handlers.range.clone();
        let runtime = Rc::downgrade(runtime);
        let key = key.clone();
        row = row.child(
            canvas(
                |_, _, _| (),
                move |bounds, _, window, cx| {
                    let clip = window.content_mask().bounds;
                    if let Some(range) = range && bounds.intersects(&clip) {
                        let bottom_visible = bounds.bottom() <= clip.bottom() + gpui::px(1.);
                        range.observe(index, bottom_visible, runtime.clone(), window, cx);
                    }
                    if let Some(dwell) = dwell && bounds.intersects(&clip) {
                        dwell.paint(&key, window, cx);
                    }
                    let Some(visible) = visible else { return };
                    if !window.is_window_active() {
                        visible.last.borrow_mut().take();
                        return;
                    }
                    if bounds.bottom() > clip.bottom() || !bounds.intersects(&clip) {
                        return;
                    }
                    // List paints in row order. Deliver just the final visible key,
                    // outside paint, even when dozens of small rows share the viewport.
                    if visible.pending.replace(Some(key)).is_none() {
                        window.defer(cx, move |window, cx| {
                            if let Some(key) = visible.pending.take()
                                && visible.last.borrow().as_deref() != Some(&key)
                                && window.is_window_active()
                                && let Some(runtime) = runtime.upgrade()
                            {
                                visible.last.replace(Some(key.clone()));
                                runtime.dispatch_item_key(visible.callback, &key, window, cx);
                            }
                        });
                    }
                },
            )
            .absolute()
            .size_full(),
        );
    }
    if let Some((callback, list)) = handlers.secondary_click {
        let runtime = Rc::downgrade(runtime);
        let key = key.clone();
        let bounds = Rc::new(Cell::new(None::<Bounds<Pixels>>));
        let writer = Rc::clone(&bounds);
        row = row
            // Captured at paint rather than prepaint, and attached before the
            // row's content. Paint runs once, for the box that is actually on
            // screen, where a prepaint capture also sees the passes that only
            // measure. And an absolute child with no inset sits at its static
            // position -- where it would have been in flow -- so placed after
            // the content it would land one row down, and report a press ten
            // pixels into a row as thirty pixels above it.
            .child(
                canvas(
                    |_, _, _| (),
                    move |bounds, _, _, _| writer.set(Some(bounds)),
                )
                .absolute()
                .size_full(),
            )
            .on_mouse_down(MouseButton::Right, move |event, window, cx| {
                if let Some(runtime) = runtime.upgrade() {
                    runtime.dispatch_item_mouse_button(
                        callback,
                        &key,
                        event.button,
                        event.position,
                        event.click_count,
                        event.modifiers,
                        bounds.get(),
                        gpui_base::TextSelection::list_selection(list, window, cx),
                        window,
                        cx,
                    );
                }
            });
    }
    row = row.child(item);
    if let Some(callback) = handlers.hover {
        let runtime = Rc::downgrade(runtime);
        let key = key.clone();
        row = row.on_hover(move |hovered, window, cx| {
            if let Some(runtime) = runtime.upgrade() {
                runtime.dispatch_item_hover(callback, &key, *hovered, window, cx);
            }
        });
    }
    if let Some(callback) = handlers.click {
        let runtime = Rc::downgrade(runtime);
        let key = key.clone();
        let boundary = handlers.secondary_click.map(|(_, id)| id);
        row = row.on_click(move |_, window, cx| {
            if boundary.is_some_and(|id| {
                gpui_base::TextSelection::list_selection(id, window, cx).is_some()
            }) {
                return;
            }
            if let Some(runtime) = runtime.upgrade() {
                runtime.dispatch_item_key(callback, &key, window, cx);
            }
        });
    }
    row.into_any_element()
}

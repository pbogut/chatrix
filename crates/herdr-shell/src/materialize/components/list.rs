//! `list` and `uniform_list`: GPUI's own lazy lists, driven from script.
//!
//! A [`VirtualList`](crate::spec::Component::VirtualList) is base's: the script
//! states every item's extent and base places the items by the table. These
//! two are GPUI's, and the difference is who measures. `uniform_list` measures
//! one item and places every row by it; `list` measures each item it draws and
//! keeps the sizes, so rows of unequal, unstated height still scroll as one
//! collection. Both draw only what is on screen, and both reach the script the
//! way the virtual list does — one renderer, called with the visible range from
//! inside layout — so the confinement recorded in [`crate::materialize`] holds
//! for them unchanged.
//!
//! Neither takes a `VirtualListScrollHandle`: the position is GPUI's own state,
//! kept under the id the list was built with. That id is also the name a
//! `Scrollbar` pairs with, through the same shared slot a scroll area uses.

use std::{
    cell::{Cell, RefCell},
    rc::Rc,
};

use gpui::{
    list as gpui_list, px, uniform_list, AnyElement, App, ElementId, Empty, IntoElement,
    ListAlignment, ListState, Refineable as _, SharedString, StyleRefinement, Styled as _,
    UniformListScrollHandle, Window,
};

use crate::{
    engine::ShellRuntime,
    materialize::{
        components::{
            scrollbar::{shared_scroll_position, SharedScroll},
            virtual_list::{render_range, warn_lazy_list_misuse, ItemHandlers, VisibleItem, VisibleRange},
        },
        warn_ignored_key, warn_unhonoured_a11y, Behavior, Children, StateStyles,
    },
    spec::{ListKind, ListSpec},
};

/// How far past the viewport a `list` draws and measures, in pixels.
///
/// GPUI's list can only scroll into what it has measured, and it measures by
/// drawing: with nothing drawn past the viewport, a list whose last drawn row
/// ends exactly at the bottom edge has nowhere to scroll to and never asks
/// for more. A band below the fold keeps a wheel notch or a bar drag inside
/// measured ground, and each frame it moves measures the next band. Kept to
/// a few rows rather than the screenful GPUI's own callers use: every item in
/// the band is a script render per frame, and the whole point of the list is
/// to leave an item a screen away undrawn.
const LIST_OVERDRAW: gpui::Pixels = px(160.);

pub(in crate::materialize) fn retain_scroll_positions(window: &mut Window) {
    window.retain_keyed_state::<MeasuredItems>();
    window.retain_keyed_state::<UniformListScrollHandle>();
}

/// The retained side of a `list`: GPUI's measurements, and the count they were
/// taken for, so a collection that grew or shrank is spliced rather than
/// re-measured from nothing.
struct MeasuredItems {
    state: ListState,
    item_count: usize,
    first_index: i32,
    scroll_to: Option<usize>,
    page: Option<i32>,
    last_visible: Rc<RefCell<Option<String>>>,
    last_range: Rc<Cell<Option<(usize, usize, bool)>>>,
}

#[allow(clippy::too_many_arguments)]
pub(in crate::materialize) fn list(
    runtime: &Rc<ShellRuntime>,
    spec: &ListSpec,
    refinement: StyleRefinement,
    behavior: Behavior,
    states: StateStyles,
    children: Children,
    window: &mut Window,
    cx: &mut App,
) -> AnyElement {
    let name = match spec.kind() {
        ListKind::Measured => "list",
        ListKind::Uniform => "uniform_list",
    };
    warn_ignored_key(&behavior, name);
    warn_unhonoured_a11y(&behavior, name, &[]);
    warn_lazy_list_misuse(name, &children, &states);
    if behavior.virtual_scroll.is_some() {
        tracing::warn!(
            "track_scroll is ignored on a {name}: its scroll position is GPUI's own, filed \
             under the id it was built with, which is where a Scrollbar of that name finds it"
        );
    }

    let identity = ElementId::Name(SharedString::from(spec.id().to_owned()));
    let weak = Rc::downgrade(runtime);
    let get_key = spec.get_key();
    let render_items = spec.render_items();
    let mut handlers = ItemHandlers {
        click: behavior.on_item_click,
        hover: behavior.on_item_hover,
        focus: behavior.on_focused_item.map(|id| {
            super::virtual_list::FocusedItem::new(id, &identity, weak.clone(), window, cx)
        }),
        secondary_click: behavior.on_item_secondary_click.map(|callback| {
            let boundary =
                window.use_keyed_state((identity.clone(), "item-selection"), cx, |_, _| ());
            (callback, boundary.entity_id())
        }),
        reorder: spec.reorder.as_ref().map(|reorder| {
            // End the drag through the latest render's callback. Folding the list
            // at drag start retires the callback that began it.
            let list = window.use_keyed_state((identity.clone(), "reorder"), cx, |_, _| Cell::new(None));
            list.read(cx).set(reorder.drag_change);
            (list, reorder.clone())
        }),
        visible: None,
        range: None,
        dwell: None,
    };
    let item_count = spec.item_count();

    match spec.kind() {
        ListKind::Uniform => {
            let scroll = window
                .use_keyed_state((identity.clone(), "uniform-list-scroll"), cx, |_, _| {
                    UniformListScrollHandle::new()
                })
                .read(cx)
                .clone();
            shared_scroll_position(&identity.clone(), window, cx).update(cx, |shared, _| {
                *shared = SharedScroll::Uniform(scroll.clone())
            });

            let mut list = uniform_list(identity.clone(), item_count, move |range, window, cx| {
                render_range(&weak, get_key, render_items, &handlers, range, window, cx)
            })
            .track_scroll(&scroll)
            // Base's virtual list fills its box unless told otherwise; the
            // same default here, so a list dropped into a sized column shows
            // rows rather than a zero-height strip. The refinement may say
            // otherwise.
            .size_full();
            if let Some(index) = behavior.item_to_measure_index {
                list = list.with_width_from_item(Some(index));
            }
            list.style().refine(&refinement);
            list.into_any_element()
        }
        ListKind::Measured => {
            if behavior.item_to_measure_index.is_some() {
                tracing::warn!(
                    "with_item_to_measure_index is ignored on a list: it measures every item \
                     it draws, so there is no one item the rest are sized from. It is \
                     uniform_list that takes one"
                );
            }
            let (key, alignment) = if spec.align_bottom {
                ("bottom-list-state", ListAlignment::Bottom)
            } else {
                ("list-state", ListAlignment::Top)
            };
            let retained = window.use_keyed_state((identity.clone(), key), cx, |_, _| {
                let state = ListState::new(item_count, alignment, LIST_OVERDRAW);
                if spec.follow_tail {
                    state.set_follow_mode(gpui::FollowMode::Tail);
                }
                MeasuredItems {
                    state,
                    item_count,
                    first_index: spec.first_index,
                    scroll_to: None,
                    page: spec.page,
                    last_visible: Default::default(),
                    last_range: Default::default(),
                }
            });
            let state = retained.update(cx, |retained, _| {
                if spec.follow_tail {
                    // Preserve the reader's anchor when pagination prepends history.
                    let prepended =
                        retained.first_index.saturating_sub(spec.first_index).max(0) as usize;
                    let prepended = prepended.min(item_count);
                    if prepended > 0 {
                        retained.state.splice(0..0, prepended);
                    }
                    let previous = retained.item_count + prepended;
                    if previous != item_count {
                        retained.state.splice(
                            previous.min(item_count)..previous,
                            item_count.saturating_sub(previous),
                        );
                    }
                    retained.first_index = spec.first_index;
                    retained.item_count = item_count;
                } else if retained.item_count != item_count {
                    // Every item is a new one as far as the measurements go;
                    // what survives is the scroll position, which `reset`
                    // would throw away.
                    retained.state.splice(0..retained.item_count, item_count);
                    retained.item_count = item_count;
                }
                retained.state.measure_previous_page(spec.page.is_some() || spec.viewport_fraction > 0.);
                if let (Some(previous), Some(page)) = (retained.page, spec.page)
                    && previous != page
                {
                    let distance = retained.state.viewport_bounds().size.height * 0.9;
                    let delta = if page > previous { distance } else { -distance };
                    if spec.align_bottom {
                        // A pinned bottom list's logical anchor is past the last
                        // item. Page from the visible top instead.
                        let mut offset = retained.state.scroll_px_offset_for_scrollbar();
                        offset.y -= delta;
                        retained.state.set_offset_from_scrollbar(offset);
                    } else {
                        retained.state.scroll_by(delta);
                    }
                }
                retained.page = spec.page;
                if spec.scroll_to != retained.scroll_to {
                    retained.scroll_to = spec.scroll_to;
                    if spec.follow_tail && spec.scroll_to == Some(item_count) {
                        retained.state.set_follow_mode(gpui::FollowMode::Tail);
                    } else if let Some(item_ix) = spec.scroll_to {
                        retained.state.scroll_to(gpui::ListOffset {
                            item_ix,
                            offset_in_item: px(0.),
                        });
                        // The target and the rows above it need their actual
                        // heights, including on the first frame of a new list.
                        let fraction = spec.viewport_fraction;
                        if fraction > 0. && item_ix < item_count {
                            let state = retained.state.clone();
                            window.on_next_frame(move |window, _| {
                                if let Some(item) = state.bounds_for_item(item_ix) {
                                    let viewport = state.viewport_bounds();
                                    let distance = item.top() - viewport.top() - viewport.size.height * fraction;
                                    state.scroll_by(distance);
                                    window.refresh();
                                }
                            });
                        }
                    }
                }
                retained.state.clone()
            });
            shared_scroll_position(&identity.clone(), window, cx)
                .update(cx, |shared, _| *shared = SharedScroll::List(state.clone()));
            handlers.visible = behavior.on_last_visible_item.map(|callback| VisibleItem {
                callback,
                pending: Default::default(),
                last: retained.read(cx).last_visible.clone(),
            });
            handlers.range = behavior.on_visible_range.map(|callback| VisibleRange {
                callback,
                count: item_count,
                pending: Default::default(),
                last: retained.read(cx).last_range.clone(),
            });
            handlers.dwell = spec.dwell.clone().map(|options| super::list_dwell::Observation::new(
                identity.clone(), options, weak.clone(), window, cx
            ));

            let mut list = gpui_list(state, move |index, window, cx| {
                render_range(
                    &weak,
                    get_key,
                    render_items,
                    &handlers,
                    index..index + 1,
                    window,
                    cx,
                )
                .into_iter()
                .next()
                .unwrap_or_else(|| Empty.into_any_element())
            })
            .size_full();
            list.style().refine(&refinement);
            list.into_any_element()
        }
    }
}

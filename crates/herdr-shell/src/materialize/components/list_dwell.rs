use std::{cell::RefCell, rc::{Rc, Weak}, time::{Duration, Instant}};

use gpui::{App, Context, ElementId, Subscription, Task, WeakEntity, Window};
use crate::{engine::ShellRuntime, spec::ListDwell};

#[derive(Default)]
struct Clock {
    started: Option<(Instant, Duration)>,
    reported: Option<String>,
    wake: Option<Task<()>>,
    subscriptions: Vec<Subscription>,
}

impl Clock {
    fn reset(&mut self) {
        self.started = None;
        self.reported = None;
        self.wake = None;
    }

    fn elapsed(&mut self, delay: Duration, idle_in: Duration, window: &mut Window, cx: &mut Context<Self>) -> bool {
        let (start, previous) = self.started.get_or_insert_with(|| (Instant::now(), delay));
        if *previous != delay {
            *previous = delay;
            *start = Instant::now();
            self.wake = None;
        }
        let remaining = delay.saturating_sub(start.elapsed());
        if remaining.is_zero() {
            self.started = None;
            self.wake = None;
            return true;
        }
        if self.wake.is_none() {
            let timer = cx.background_executor().timer(remaining.min(idle_in));
            self.wake = Some(cx.spawn_in(window, async move |this, cx| {
                timer.await;
                let _ = this.update_in(cx, |clock, window, _| {
                    clock.wake = None;
                    window.refresh();
                });
            }));
        }
        false
    }
}

#[derive(Clone)]
pub(super) struct Observation {
    spec: Rc<ListDwell>,
    clock: WeakEntity<Clock>,
    pending: Rc<RefCell<Option<(String, bool)>>>,
    runtime: Weak<ShellRuntime>,
}

impl Observation {
    pub fn new(id: ElementId, spec: Rc<ListDwell>, runtime: Weak<ShellRuntime>, window: &mut Window, cx: &mut App) -> Self {
        let clock = window.use_keyed_state((id, "dwell"), cx, |window, cx: &mut Context<Clock>| {
            let mut clock = Clock::default();
            clock.subscriptions.push(cx.observe_window_activation(window, |clock, _, _| clock.reset()));
            clock.subscriptions.push(cx.observe_window_visibility(window, |clock, _, _, _| clock.reset()));
            clock
        });
        Self { spec, clock: clock.downgrade(), runtime, pending: Default::default() }
    }

    /// Rows paint in order. Collect even a partially visible last row; timer
    /// expiry only requests a paint, so it cannot deliver from a closed list.
    pub fn paint(&self, key: &str, window: &mut Window, cx: &mut App) {
        let watched = self.spec.watch_key.as_deref() == Some(key);
        if let Some((last, in_view)) = self.pending.borrow_mut().as_mut() {
            last.clear();
            last.push_str(key);
            *in_view |= watched;
            return;
        }
        self.pending.replace(Some((key.to_owned(), watched)));
        let observation = self.clone();
        window.defer(cx, move |window, cx| {
            let Some((last, watched)) = observation.pending.take() else { return };
            let spec = &observation.spec;
            let idle_in = spec.idle_ms.map_or(Duration::MAX, |ms| window.remaining_active_time(Duration::from_millis(ms.into())));
            let deliver = observation.clock.update(cx, |clock, cx| {
                if idle_in.is_zero() || !window.is_window_active() || !window.visibility().is_visible() || window.has_active_prompt() {
                    clock.reset();
                    return false;
                }
                if clock.reported.as_deref() == Some(&last) {
                    clock.started = None;
                    clock.wake = None;
                    return false;
                }
                let delay = if watched { spec.visible_ms } else { spec.offscreen_ms };
                if !clock.elapsed(Duration::from_millis(delay.into()), idle_in, window, cx) {
                    return false;
                }
                clock.reported = Some(last.clone());
                true
            }).unwrap_or(false);
            if deliver && let Some(runtime) = observation.runtime.upgrade() {
                runtime.dispatch_item_key(spec.callback, &last, window, cx);
            }
        });
    }
}

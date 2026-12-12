use std::{cell::RefCell, rc::Rc};

use herdr_shell::{current_phase, with_current_app, HostModule, ScopePhase};
use serde_json::{json, Value};

use crate::backend::{Backend, Rows, State};

struct TimelineFrame {
    user: String,
    device: String,
    room: String,
    rows: Rows,
    marker: Option<Value>,
    navigation: Value,
}

impl TimelineFrame {
    fn matches(&self, state: &State) -> bool {
        self.user == state.user
            && self.device == state.device
            && (self.room == state.selection.room || current_phase() == Some(ScopePhase::Layout))
    }

    fn capture(state: &State) -> Self {
        Self {
            user: state.user.clone(),
            device: state.device.clone(),
            room: state.selection.room.clone(),
            rows: state.timeline_rows().clone(),
            marker: state.read_marker_position(),
            navigation: json!(state.navigation),
        }
    }
}

pub(super) fn register(mut module: HostModule, backend: &Backend) -> HostModule {
    // GPUI measures lazy rows one at a time. If sync moves a divider between
    // two measurements, the same event can otherwise get painted twice.
    // A room switch can finish while GPUI is measuring the old list. Finish
    // that layout with its original rows. A new render or event sees the new
    // room, and a session change always invalidates the snapshot.
    let frame = Rc::new(RefCell::new(None::<Rc<TimelineFrame>>));
    for name in [
        "timelineLength",
        "timelineIndex",
        "timelineItem",
        "timelineNavigation",
        "readMarkerRow",
        "readMarkerPosition",
    ] {
        let state = backend.state.clone();
        let frame = frame.clone();
        module = module.function(name, move |args| {
            let state = state.read().unwrap();
            let cached = frame.borrow().clone();
            let snapshot = cached
                .filter(|snapshot| snapshot.matches(&state))
                .unwrap_or_else(|| {
                    let snapshot = Rc::new(TimelineFrame::capture(&state));
                    let frame = frame.clone();
                    with_current_app(|cx| {
                        frame.replace(Some(snapshot.clone()));
                        cx.defer(move |_| {
                            frame.borrow_mut().take();
                        })
                    });
                    snapshot
                });
            let rows = &snapshot.rows;
            Ok(super::host(match name {
                "timelineLength" => json!(rows.len()),
                "timelineIndex" => {
                    let id = args.string(0)?;
                    json!(rows.iter().position(|row| row.id == id))
                }
                "timelineItem" => json!(rows
                    .get(args.integer(0)? as usize)
                    .map(|r| state.display_row_in(&snapshot.room, r))),
                "timelineNavigation" => snapshot.navigation.clone(),
                "readMarkerRow" => json!(rows
                    .iter()
                    .find(|r| r.divider == Some("read"))
                    .map(|r| &r.id)),
                "readMarkerPosition" => json!(snapshot.marker),
                _ => unreachable!(),
            }))
        });
    }
    module
}

use super::{Actor, Room, RoomPanel, SavedRoomPanel, State};
use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::OwnedEventId;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct History {
    is_open: bool,
    history: Vec<Card>,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Card {
    phase: Phase,
    #[serde(default)]
    state: CardState,
}

#[derive(Clone, Copy, Serialize, Deserialize)]
enum Phase {
    RoomSummary,
    MemberList,
    FilePanel,
    PinnedMessages,
    Extensions,
    Widget,
    ThreadPanel,
    ThreadView,
    Timeline,
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct CardState {
    #[serde(skip_serializing_if = "Option::is_none")]
    widget_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    thread_head_event_id: Option<OwnedEventId>,
}

impl SavedRoomPanel {
    pub(super) fn open(page: RoomPanel) -> Self {
        Self { page, open: true, widget: None, thread: None, cards: None }
    }

    fn history(&self, state: &State, room: &str) -> History {
        use Phase::*;
        let history = self.cards.clone().unwrap_or_else(|| {
            let mut cards = Vec::new();
            let mut push = |phase| cards.push(Card { phase, state: CardState::default() });
            match self.page {
                RoomPanel::Timeline => push(Timeline),
                RoomPanel::Info => push(RoomSummary),
                RoomPanel::Files => push(FilePanel),
                RoomPanel::People => { push(RoomSummary); push(MemberList); }
                RoomPanel::Pins => { push(RoomSummary); push(PinnedMessages); }
                RoomPanel::Threads => {
                    push(RoomSummary);
                    push(ThreadPanel);
                    if let Some(root) = &self.thread {
                        cards.push(Card { phase: ThreadView, state: CardState {
                            thread_head_event_id: Some(root.clone()), ..Default::default()
                        }});
                    }
                }
                RoomPanel::Extensions => {
                    push(Extensions);
                    if room == state.selection.room && let Some(event) = &self.widget
                        && let Some(review) = state.room_widgets.as_ref().and_then(|w| w.load_review(event.as_str()))
                    {
                        cards.push(Card { phase: Widget, state: CardState {
                            widget_id: Some(review.id), ..Default::default()
                        }});
                    }
                }
            }
            cards
        });
        History { is_open: self.open, history }
    }
}

impl History {
    fn validate(&self) -> Result<()> {
        ensure!(!self.history.is_empty() || !self.is_open, "an open panel needs a card");
        for card in &self.history {
            ensure!(matches!(card.phase, Phase::ThreadView) == card.state.thread_head_event_id.is_some(),
                "only ThreadView requires threadHeadEventId");
            ensure!(matches!(card.phase, Phase::Widget) == card.state.widget_id.is_some()
                && card.state.widget_id.as_ref().is_none_or(|id| !id.is_empty()),
                "only Widget requires a nonempty widgetId");
        }
        Ok(())
    }

    fn into_panel(self, state: &State, room: &str) -> Result<SavedRoomPanel> {
        use Phase::*;
        let mut panel = SavedRoomPanel::open(RoomPanel::Info);
        panel.open = self.is_open;
        if let Some(card) = self.history.last() {
            panel.page = match card.phase {
                Timeline => {
                    ensure!(state.selection.room == room && state.has_maximised_widget(),
                        "maximise a widget in this room before choosing Chat");
                    RoomPanel::Timeline
                }
                RoomSummary => RoomPanel::Info,
                MemberList => RoomPanel::People,
                FilePanel => RoomPanel::Files,
                PinnedMessages => RoomPanel::Pins,
                ThreadPanel | ThreadView => {
                    ensure!(!state.guest, "sign in to view threads");
                    panel.thread = card.state.thread_head_event_id.clone();
                    RoomPanel::Threads
                }
                Extensions | Widget => {
                    ensure!(state.setting_defaults.widgets != Some(false), "widgets disabled by deployment");
                    if let Some(id) = &card.state.widget_id {
                        ensure!(state.selection.room == room, "open this room before choosing a widget");
                        panel.widget = Some(state.room_widgets.as_ref().and_then(|w| w.panel_event(id))
                            .context("choose an available widget from Extensions")?);
                    }
                    RoomPanel::Extensions
                }
            };
        }
        panel.cards = Some(self.history);
        Ok(panel)
    }
}

impl State {
    pub fn has_maximised_widget(&self) -> bool {
        self.has_widget_panel && self.room_widgets.as_ref().is_some_and(|w| w.maximised.is_some())
    }

    pub fn widget_hides_chat(&self) -> bool {
        // Event navigation can check this before it dismisses a room preview.
        self.has_room_panel && self.has_maximised_widget()
            && !matches!(self.active_room_panel(), Some(RoomPanel::Timeline))
    }

    // A remote placement can arrive while People or another card is open.
    // Keep that card. When chat moves back to the centre, Ctrl+. opens Room info.
    pub(super) fn sync_widget_chat(&mut self) -> bool {
        let maximised = self.has_maximised_widget();
        if !self.has_room_panel || !self.has_widget_panel {
            return false;
        }
        let room = &self.selection.room;
        let chat = self.selection.room_panels.get(room).is_some_and(|p| matches!(p.page, RoomPanel::Timeline));
        if maximised && self.room_panel.is_none() && !chat {
            self.selection.room_panels.insert(room.clone(), SavedRoomPanel::open(RoomPanel::Timeline));
        } else if !maximised && chat {
            self.selection.room_panels.insert(room.clone(), SavedRoomPanel {
                open: false, ..SavedRoomPanel::open(RoomPanel::Info)
            });
        } else {
            return false;
        }
        true
    }

    // Chat uses the existing timeline and composer, not the room-details mod.
    // A maximised layout arriving from another device starts with Chat visible.
    pub fn active_room_panel(&self) -> Option<RoomPanel> {
        if self.room_panel.is_some() || !self.has_room_panel || !self.has_maximised_widget()
            || self.room_search_request.is_some()
            || matches!(self.room_list_page, super::RoomListPage::LinkedRoom(_))
        {
            return self.room_panel;
        }
        self.selection.room_panels.get(&self.selection.room)
            .is_none_or(|p| p.open && matches!(p.page, RoomPanel::Timeline))
            .then_some(RoomPanel::Timeline)
    }

    pub(super) fn add_panel_settings(&self, settings: &mut Value, room: Option<&Room>) {
        let global = &self.selection.global_panel;
        let current = room.and_then(|r| self.selection.room_panels.get(&r.id).map(|p| p.history(self, &r.id)));
        settings["RightPanel.phasesGlobal"] = json!({
            "type":"panelHistory", "scopes":["device"], "default":null,
            "device":global, "effective":global, "locked":!self.has_room_panel,
            "lockReason":"This layout has no right panel.",
        });
        settings["RightPanel.phases"] = json!({
            "type":"panelHistory", "scopes":["roomDevice"], "default":null,
            "roomDevice":current, "global":null, "effective":current, "locked":!self.has_room_panel || room.is_none(),
            "lockReason":"Choose a joined room in a layout with a right panel.",
        });
    }
}

impl Actor {
    pub(super) async fn show_widget_chat(&mut self, room: &str) -> Result<()> {
        self.handle.edit(|s| {
            s.selection.room_panels.insert(room.into(), SavedRoomPanel::open(RoomPanel::Timeline));
            s.room_panel = None;
        });
        self.save_selection()?;
        self.refresh_room_panel().await
    }

    pub(super) fn save_panel_history(&self, room: Option<&str>, value: &str) -> Result<()> {
        let history: Option<History> = serde_json::from_str(value)?;
        if let Some(history) = &history { history.validate()?; }
        let state = self.handle.state.read().unwrap();
        ensure!(state.has_room_panel, "this layout has no right panel");
        let mut next = state.saved_selection();
        if let Some(room) = room {
            ensure!(state.rooms.iter().any(|r| r.id == room), "join this room first");
            if let Some(history) = history {
                next.selection.room_panels.insert(room.into(), history.into_panel(&state, room)?);
            } else {
                next.selection.room_panels.remove(room);
            }
        } else {
            // Element saves this separately and never falls back to it for a room.
            next.selection.global_panel = history;
        }
        self.write_selection(&next).context("could not save panel history")?;
        drop(state);
        self.handle.edit(|state| {
            state.selection.global_panel = next.selection.global_panel;
            state.selection.room_panels = next.selection.room_panels;
        });
        Ok(())
    }
}

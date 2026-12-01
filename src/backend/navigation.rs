use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    RoomState,
    ruma::{
        EventId, MatrixToUri, MatrixUri, OwnedEventId, OwnedRoomId, OwnedServerName, RoomId,
        matrix_uri::MatrixId,
    },
};
use serde::Serialize;

use super::{Actor, People, RoomListPage, State};

#[derive(Clone, Serialize, serde::Deserialize)]
pub struct LinkedRoom {
    pub room: OwnedRoomId,
    event: Option<OwnedEventId>,
    via: Vec<OwnedServerName>,
}

#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TimelineNavigation {
    pub(super) generation: u64,
    pub(super) historical: bool,
    pub(super) at_end: bool,
    revision: u64,
    target: Option<String>,
}

impl TimelineNavigation {
    pub(super) fn replace(&mut self, historical: bool) {
        self.generation += 1;
        self.historical = historical;
        self.at_end = false;
        self.target = None;
    }

    fn reveal(&mut self, row: String) {
        self.revision += 1;
        self.target = Some(row);
    }
}

impl State {
    fn event_row(&self, room: &str, event: &EventId) -> Option<String> {
        if self.selection.room != room {
            return None;
        }
        self.timeline_rows()
            .iter()
            .find(|r| r.event_id.as_deref() == Some(event.as_str()))
            .map(|r| r.id.clone())
    }
}

impl Actor {
    pub(super) async fn open_link(&mut self, link: &str) -> Result<()> {
        let link = link.trim();
        let (target, mut via) = if link.starts_with("https://matrix.to/") {
            let uri = MatrixToUri::parse(link).context("invalid matrix.to link")?;
            (uri.id().clone(), uri.via().to_vec())
        } else {
            let uri =
                MatrixUri::parse(link).context("enter a matrix: or https://matrix.to/ link")?;
            (uri.id().clone(), uri.via().to_vec())
        };
        let (id, event) = match target {
            MatrixId::User(user) => {
                self.people(People::Open(user.to_string())).await?;
                self.handle.edit(|s| {
                    s.room_list_page = RoomListPage::Rooms;
                    s.narrow_navigation = false;
                });
                return Ok(());
            }
            MatrixId::Room(id) => (id.into(), None),
            MatrixId::RoomAlias(alias) => (alias.into(), None),
            MatrixId::Event(room, event) => (room, Some(event)),
            _ => anyhow::bail!("unsupported Matrix link"),
        };
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room_id = match <&RoomId>::try_from(&*id) {
            Ok(id) => id.to_owned(),
            Err(alias) => {
                let resolved = client.resolve_room_alias(alias).await?;
                for server in resolved.servers {
                    if !via.contains(&server) {
                        via.push(server);
                    }
                }
                resolved.room_id
            }
        };
        if let Some(room) = client
            .get_room(&room_id)
            .filter(|r| r.state() == RoomState::Joined)
        {
            self.visit_linked_room(&room, event.as_deref()).await
        } else {
            self.handle
                .show_room_list_page(RoomListPage::LinkedRoom(LinkedRoom {
                    room: room_id,
                    event,
                    via,
                }));
            Ok(())
        }
    }

    pub(super) async fn join_linked_room(&mut self, expected: &str) -> Result<()> {
        let RoomListPage::LinkedRoom(link) =
            self.handle.state.read().unwrap().room_list_page.clone()
        else {
            anyhow::bail!("open a room link first");
        };
        ensure!(link.room.as_str() == expected, "room link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room = client
            .join_room_by_id_or_alias((&*link.room).into(), &link.via)
            .await?;
        self.open_joined(&room).await?;
        self.visit_linked_room(&room, link.event.as_deref()).await
    }

    async fn visit_linked_room(
        &mut self,
        room: &matrix_sdk::Room,
        event: Option<&EventId>,
    ) -> Result<()> {
        let id = room.room_id().as_str();
        if let Some(event) = event {
            self.open_event(id, event.as_str()).await?;
        } else if !room.is_space() {
            self.select(id).await?;
        }
        self.handle.edit(|s| {
            if room.is_space() {
                s.selection.space = id.to_owned();
            }
            s.narrow_navigation = room.is_space();
            s.room_list_page = RoomListPage::Rooms;
            s.profile = None;
        });
        self.save_selection()
    }

    pub(super) async fn open_event(&mut self, room: &str, event: &str) -> Result<()> {
        let entering_room = self.timeline(room).is_err();
        let event = EventId::parse(event)?;
        let loaded = self.handle.state.read().unwrap().event_row(room, &event);
        let row = if let Some(row) = loaded {
            row
        } else {
            Box::pin(self.open_timeline(room, Some(&event))).await?;
            self.handle
                .state
                .read()
                .unwrap()
                .event_row(room, &event)
                .context("event is not visible in this room")?
        };
        self.handle.edit(|s| {
            s.navigation.reveal(row);
            s.room_search_request = None;
            s.narrow_navigation = false;
        });
        if entering_room {
            self.record_visit(room)?;
        }
        Ok(())
    }

    pub(super) async fn later_events(&self, room: &str) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().navigation.historical,
            "already viewing live messages"
        );
        let at_end = self.timeline(room)?.paginate_forwards(40).await?;
        self.handle.edit(|s| s.navigation.at_end = at_end);
        Ok(())
    }
}

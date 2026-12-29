use super::{Backend, Command, HostError, HostModule, HostValue, NativeFilePicker, Sender, host, json, save_attachment};
use crate::backend::{Member, Room, RoomListPage, Row, State};

#[derive(Clone)]
enum Source {
    Message { event: String, thread: Option<String> },
    Preview { event: String, generation: u64 },
    RoomAvatar,
    ProfileAvatar { user: String },
}

#[derive(Clone)]
pub struct ImageTarget {
    room: String,
    session: String,
    image: String,
    source: Source,
}

fn current_room<'a>(state: &'a State, room: &str) -> Option<&'a Room> {
    if state.selection.room != room || matches!(state.room_list_page, RoomListPage::LinkedRoom(_)) {
        return None;
    }
    state.rooms.iter().find(|r| r.id == room && !r.direct && !r.space)
}

impl ImageTarget {
    pub(super) fn new(backend: &Backend, room: &str, event: &str, thread: Option<&str>) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = state.image_attachment(room, event).and_then(|row| row.large_image.clone())
            .ok_or_else(|| HostError::new("image is no longer visible"))?;
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        let source = Source::Message { event: event.into(), thread: thread.map(str::to_owned) };
        Ok(Self { room: room.into(), session, image, source })
    }

    pub(super) fn room_avatar(backend: &Backend, room: &str) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = current_room(&state, room).and_then(|r| r.avatar.clone())
            .ok_or_else(|| HostError::new("room picture is no longer available"))?;
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        Ok(Self { room: room.into(), session, image, source: Source::RoomAvatar })
    }

    fn avatar_room<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a Room> {
        if !matches!(self.source, Source::RoomAvatar) { return None; }
        current_room(state, &self.room).filter(|r| r.avatar.as_ref() == Some(&self.image)
            && backend.media.session_id().as_ref() == Some(&self.session))
    }

    pub(super) fn profile_avatar(backend: &Backend, user: &str) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = state.profile.as_ref().filter(|p| p.person.id == user)
            .and_then(|p| p.person.avatar.clone())
            .ok_or_else(|| HostError::new("profile picture is no longer available"))?;
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        let source = Source::ProfileAvatar { user: user.into() };
        Ok(Self { room: state.selection.room.clone(), session, image, source })
    }

    fn avatar_person<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a Member> {
        let Source::ProfileAvatar { user } = &self.source else { return None; };
        state.profile.as_ref().map(|p| &p.person).filter(|p| &p.id == user
            && p.avatar.as_ref() == Some(&self.image) && state.selection.room == self.room
            && backend.media.session_id().as_ref() == Some(&self.session))
    }

    pub(super) fn preview(backend: &Backend, room: &str, event: &str) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = state.preview_images.get(event).and_then(|message| message["image"]["id"].as_str())
            .ok_or_else(|| HostError::new("image preview is no longer available"))?.to_owned();
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        let source = Source::Preview { event: event.into(), generation: state.preview_generation };
        let target = Self { room: room.into(), session, image, source };
        target.preview_message(&state, backend).ok_or_else(|| HostError::new("image preview is no longer visible"))?;
        Ok(target)
    }

    fn preview_message<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a serde_json::Value> {
        let Source::Preview { event, generation } = &self.source else { return None; };
        if *generation != state.preview_generation
            || backend.media.session_id().as_ref() != Some(&self.session)
            || !matches!(&state.room_list_page, crate::backend::RoomListPage::LinkedRoom(link) if link.room.as_str() == self.room) {
            return None;
        }
        state.preview_images.get(event).filter(|message|
            message["image"]["id"].as_str() == Some(&self.image)
                && state.preview_visible(&self.room, message["sender"].as_str().unwrap_or(""), Some(event)))
    }

    fn row<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a Row> {
        let Source::Message { event, .. } = &self.source else { return None; };
        state.image_attachment(&self.room, event).filter(|row|
            row.large_image.as_ref() == Some(&self.image) && backend.media.session_id().as_ref() == Some(&self.session))
    }

    pub fn is_visible(&self, backend: &Backend) -> bool {
        let state = backend.state.read().unwrap();
        self.row(&state, backend).is_some() || self.preview_message(&state, backend).is_some()
            || self.avatar_room(&state, backend).is_some() || self.avatar_person(&state, backend).is_some()
    }

    pub(super) async fn save_preview(&self, backend: &Backend, picker: Sender<NativeFilePicker>) -> Result<HostValue, HostError> {
        let file = {
            let state = backend.state.read().unwrap();
            let label = if let Some(room) = self.avatar_room(&state, backend) {
                &room.name
            } else if let Some(person) = self.avatar_person(&state, backend) {
                &person.name
            } else {
                let message = self.preview_message(&state, backend)
                    .ok_or_else(|| HostError::new("image preview is no longer visible"))?;
                message["body"].as_str().unwrap_or("image")
            };
            backend.media.image_download(&self.image, label)
                .ok_or_else(|| HostError::new("image preview is no longer available"))?
        };
        let (reply, rx) = tokio::sync::oneshot::channel();
        picker.try_send(NativeFilePicker { dialog: super::FileDialog::Save(file.name.clone()), reply })
            .map_err(|_| HostError::new("file chooser busy"))?;
        let Some(path) = rx.await.map_err(|_| HostError::new("window closed"))?
            .map_err(|error| HostError::new(error.to_string()))? else { return Ok(HostValue::Bool(false)); };
        if let Source::Preview { event, .. } = &self.source {
            backend.request(Command::Room(crate::backend::RoomAction::PreparePreviewImage {
                room: self.room.clone(), event: event.clone(),
            })).await.map_err(|error| HostError::new(error.to_string()))?;
        }
        if !self.is_visible(backend) { return Err(HostError::new("image preview changed")); }
        backend.media.save_download(self.session.clone(), file, path).await
            .map_err(|error| HostError::new(format!("{error:#}")))?;
        Ok(HostValue::Bool(true))
    }
}

pub(super) fn controls(target: Option<ImageTarget>, backend: &Backend, picker: Sender<NativeFilePicker>) -> HostModule {
    let display = target.clone();
    let display_backend = backend.clone();
    let sender = target.clone();
    let people = backend.clone();
    let jump = target.clone();
    let navigation = backend.clone();
    let actions = target.clone();
    let menus = backend.clone();
    let files = backend.clone();
    HostModule::new("account")
        .function("imageViewer", move |args| {
            let Some(target) = &display else { return Ok(HostValue::Null) };
            let state = display_backend.state.read().unwrap();
            let timestamp = |ts| state.format_timestamp(ts, state.appearance.timezone());
            let turns = args.integer(1)?.rem_euclid(4) as u8;
            if let Some(person) = target.avatar_person(&state, &display_backend) {
                return Ok(host(json!({"title":"Profile picture", "name":person.name, "sender":person.id,
                    "avatar":person.avatar, "canShowActions":false, "canViewInRoom":false,
                    "picture":display_backend.media.viewer_image(&target.image, None, turns)})));
            }
            if let Some(room) = target.avatar_room(&state, &display_backend) {
                return Ok(host(json!({"title":"Room picture", "name":room.name, "sender":room.id,
                    "avatar":room.avatar, "canShowActions":false, "canViewInRoom":false,
                    "picture":display_backend.media.viewer_image(&target.image, None, turns)})));
            }
            if let Some(message) = target.preview_message(&state, &display_backend) {
                let animation = message["image"]["animatedId"].as_str().filter(|_| args.boolean(0).unwrap_or(false));
                let timestamp = message["timestamp"].as_i64().and_then(timestamp);
                return Ok(host(json!({"title":message["body"], "name":message["sender"], "sender":message["sender"],
                    "avatar":null, "timestamp":timestamp, "canShowActions":false, "canDownload":true, "canViewInRoom":false,
                    "picture":display_backend.media.viewer_image(&target.image, animation, turns)})));
            }
            let Some(row) = target.row(&state, &display_backend) else { return Ok(HostValue::Null) };
            let Source::Message { event, thread } = &target.source else { return Ok(HostValue::Null) };
            let animation = row.animated_image.as_deref().filter(|_| args.boolean(0).unwrap_or(false));
            let timestamp = row.timestamp.and_then(|ts| timestamp(ts.try_into().ok()?));
            let name = state.contacts.get(&row.sender).unwrap_or(&row.name);
            let title = row.formatted_body.as_deref().map(crate::spoilers::concealed_text);
            let dark = state.appearance.dark(state.system_dark, &state.preferences, &state.setting_defaults);
            Ok(host(json!({"title":title.as_deref().unwrap_or(&row.body), "name":name, "sender":row.sender, "avatar":row.avatar,
                "fallback":crate::appearance::avatar_fallback(&row.sender, name, dark), "canViewSender":!state.guest,
                "timestamp":timestamp, "canShowActions":state.menu_row(&target.room, event, thread.as_deref()).is_some(),
                "picture":display_backend.media.viewer_image(&target.image, animation, turns)})))
        })
        .async_function("viewImageSender", move |_| {
            let state = people.state.read().unwrap();
            let row = sender.as_ref().filter(|_| !state.guest)
                .and_then(|target| target.row(&state, &people))
                .ok_or_else(|| HostError::new("image sender is no longer available"))?;
            let command = Command::People(super::People::Open(row.sender.clone()));
            let backend = people.clone();
            Ok(async move { super::execute(backend, command).await })
        })
        .function("imageMessageActions", move |_| {
            let target = actions.as_ref().filter(|t| t.is_visible(&menus))
                .ok_or_else(|| HostError::new("image is no longer visible"))?;
            let Source::Message { event, thread } = &target.source else { return Err(HostError::new("open a message first")); };
            menus.show_image_menu(&target.room, event, thread.as_deref(), &target.image)
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .async_function("viewImageInRoom", move |_| {
            let target = jump.as_ref().filter(|t| t.is_visible(&navigation))
                .ok_or_else(|| HostError::new("image is no longer visible"))?;
            let Source::Message { event, .. } = &target.source else { return Err(HostError::new("open a message first")); };
            let command = Command::OpenEvent(target.room.clone(), event.clone());
            let backend = navigation.clone();
            Ok(async move {
                backend.request(command).await.map_err(|e| HostError::new(e.to_string()))?;
                Ok(HostValue::Null)
            })
        })
        .async_function("saveViewerImage", move |_| {
            let target = target.clone().ok_or_else(|| HostError::new("open an image first"))?;
            let backend = files.clone();
            let picker = picker.clone();
            Ok(async move {
                if !matches!(target.source, Source::Message { .. }) { return target.save_preview(&backend, picker).await; }
                save_attachment(picker, backend.media.clone(), target.session.clone(), || {
                    target.row(&backend.state.read().unwrap(), &backend)?.attachment.clone()
                }).await
            })
        })
}

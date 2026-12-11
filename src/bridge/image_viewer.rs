use super::{Backend, Command, HostError, HostModule, HostValue, NativeFilePicker, Sender, host, json, save_attachment};
use crate::backend::{Row, State};

#[derive(Clone)]
pub struct ImageTarget {
    room: String,
    event: String,
    session: String,
    image: String,
    thread: Option<String>,
    preview_generation: Option<u64>,
}

impl ImageTarget {
    pub(super) fn new(backend: &Backend, room: &str, event: &str, thread: Option<&str>) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = state.image_attachment(room, event).and_then(|row| row.large_image.clone())
            .ok_or_else(|| HostError::new("image is no longer visible"))?;
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        Ok(Self { room: room.into(), event: event.into(), session, image, thread: thread.map(str::to_owned), preview_generation: None })
    }

    pub(super) fn preview(backend: &Backend, room: &str, event: &str) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = state.preview_images.get(event).and_then(|message| message["image"]["id"].as_str())
            .ok_or_else(|| HostError::new("image preview is no longer available"))?.to_owned();
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        let target = Self { room: room.into(), event: event.into(), session, image, thread: None,
            preview_generation: Some(state.preview_generation) };
        target.preview_message(&state, backend).ok_or_else(|| HostError::new("image preview is no longer visible"))?;
        Ok(target)
    }

    fn preview_message<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a serde_json::Value> {
        if self.preview_generation != Some(state.preview_generation)
            || backend.media.session_id().as_ref() != Some(&self.session)
            || !matches!(&state.room_list_page, crate::backend::RoomListPage::LinkedRoom(link) if link.room.as_str() == self.room) {
            return None;
        }
        state.preview_images.get(&self.event).filter(|message|
            message["image"]["id"].as_str() == Some(&self.image)
                && state.preview_visible(&self.room, message["sender"].as_str().unwrap_or(""), Some(&self.event)))
    }

    fn row<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a Row> {
        if self.preview_generation.is_some() { return None; }
        state.image_attachment(&self.room, &self.event).filter(|row|
            row.large_image.as_ref() == Some(&self.image) && backend.media.session_id().as_ref() == Some(&self.session))
    }

    pub fn is_visible(&self, backend: &Backend) -> bool {
        let state = backend.state.read().unwrap();
        self.row(&state, backend).is_some() || self.preview_message(&state, backend).is_some()
    }

    pub(super) async fn save_preview(&self, backend: &Backend, picker: Sender<NativeFilePicker>) -> Result<HostValue, HostError> {
        let file = {
            let state = backend.state.read().unwrap();
            let message = self.preview_message(&state, backend)
                .ok_or_else(|| HostError::new("image preview is no longer visible"))?;
            backend.media.image_download(&self.image, message["body"].as_str().unwrap_or("image"))
                .ok_or_else(|| HostError::new("image preview is no longer available"))?
        };
        let (reply, rx) = tokio::sync::oneshot::channel();
        picker.try_send(NativeFilePicker { dialog: super::FileDialog::Save(file.name.clone()), reply })
            .map_err(|_| HostError::new("file chooser busy"))?;
        let Some(path) = rx.await.map_err(|_| HostError::new("window closed"))?
            .map_err(|error| HostError::new(error.to_string()))? else { return Ok(HostValue::Bool(false)); };
        backend.request(Command::Room(crate::backend::RoomAction::PreparePreviewImage {
            room: self.room.clone(), event: self.event.clone(),
        })).await.map_err(|error| HostError::new(error.to_string()))?;
        if !self.is_visible(backend) { return Err(HostError::new("image preview changed")); }
        backend.media.save_download(self.session.clone(), file, path).await
            .map_err(|error| HostError::new(format!("{error:#}")))?;
        Ok(HostValue::Bool(true))
    }
}

pub(super) fn controls(target: Option<ImageTarget>, backend: &Backend, picker: Sender<NativeFilePicker>) -> HostModule {
    let display = target.clone();
    let display_backend = backend.clone();
    let jump = target.clone();
    let navigation = backend.clone();
    let actions = target.clone();
    let menus = backend.clone();
    let files = backend.clone();
    HostModule::new("account")
        .function("imageViewer", move |args| {
            let Some(target) = &display else { return Ok(HostValue::Null) };
            let state = display_backend.state.read().unwrap();
            if let Some(message) = target.preview_message(&state, &display_backend) {
                let animation = message["image"]["animatedId"].as_str().filter(|_| args.boolean(0).unwrap_or(false));
                let turns = args.integer(1)?.rem_euclid(4) as u8;
                let timestamp = message["timestamp"].as_i64().and_then(|ts| crate::timezone::format(ts,
                    state.appearance.timezone(), state.preferences.twelve_hour.unwrap_or(state.setting_defaults.twelve_hour)));
                return Ok(host(json!({"title":message["body"], "name":message["sender"], "sender":message["sender"],
                    "avatar":null, "timestamp":timestamp, "canShowActions":false, "canDownload":true, "canViewInRoom":false,
                    "picture":display_backend.media.viewer_image(&target.image, animation, turns)})));
            }
            let Some(row) = target.row(&state, &display_backend) else { return Ok(HostValue::Null) };
            let animation = row.animated_image.as_deref().filter(|_| args.boolean(0).unwrap_or(false));
            let turns = args.integer(1)?.rem_euclid(4) as u8;
            let timestamp = row.timestamp.and_then(|ts| crate::timezone::format(ts.try_into().ok()?,
                state.appearance.timezone(), state.preferences.twelve_hour.unwrap_or(state.setting_defaults.twelve_hour)));
            let name = state.contacts.get(&row.sender).unwrap_or(&row.name);
            Ok(host(json!({"title":row.body, "name":name, "sender":row.sender, "avatar":row.avatar,
                "timestamp":timestamp, "canShowActions":state.menu_row(&target.room, &target.event, target.thread.as_deref()).is_some(),
                "picture":display_backend.media.viewer_image(&target.image, animation, turns)})))
        })
        .function("imageMessageActions", move |_| {
            let target = actions.as_ref().filter(|t| t.is_visible(&menus))
                .ok_or_else(|| HostError::new("image is no longer visible"))?;
            menus.show_image_menu(&target.room, &target.event, target.thread.as_deref(), &target.image)
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .async_function("viewImageInRoom", move |_| {
            let target = jump.as_ref().filter(|t| t.preview_generation.is_none() && t.is_visible(&navigation))
                .ok_or_else(|| HostError::new("image is no longer visible"))?;
            let command = Command::OpenEvent(target.room.clone(), target.event.clone());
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
                if target.preview_generation.is_some() { return target.save_preview(&backend, picker).await; }
                let file = target.row(&backend.state.read().unwrap(), &backend).and_then(|row| row.attachment.clone())
                    .ok_or_else(|| HostError::new("image is no longer available"))?;
                save_attachment(picker, backend.media.clone(), target.session.clone(), file).await
            })
        })
}

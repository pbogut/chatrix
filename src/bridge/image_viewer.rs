use super::{Backend, Command, HostError, HostModule, HostValue, NativeFilePicker, Sender, host, json, save_attachment};
use crate::backend::{Row, State};

#[derive(Clone)]
pub struct ImageTarget {
    room: String,
    event: String,
    session: String,
    image: String,
    thread: Option<String>,
}

impl ImageTarget {
    pub(super) fn new(backend: &Backend, room: &str, event: &str, thread: Option<&str>) -> Result<Self, HostError> {
        let state = backend.state.read().unwrap();
        let image = state.image_attachment(room, event).and_then(|row| row.large_image.clone())
            .ok_or_else(|| HostError::new("image is no longer visible"))?;
        let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
        Ok(Self { room: room.into(), event: event.into(), session, image, thread: thread.map(str::to_owned) })
    }

    fn row<'a>(&self, state: &'a State, backend: &Backend) -> Option<&'a Row> {
        state.image_attachment(&self.room, &self.event).filter(|row|
            row.large_image.as_ref() == Some(&self.image) && backend.media.session_id().as_ref() == Some(&self.session))
    }

    pub fn is_visible(&self, backend: &Backend) -> bool {
        self.row(&backend.state.read().unwrap(), backend).is_some()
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
            let target = jump.as_ref().filter(|t| t.is_visible(&navigation))
                .ok_or_else(|| HostError::new("image is no longer visible"))?;
            let command = Command::OpenEvent(target.room.clone(), target.event.clone());
            let backend = navigation.clone();
            Ok(async move {
                backend.request(command).await.map_err(|e| HostError::new(e.to_string()))?;
                Ok(HostValue::Null)
            })
        })
        .async_function("saveViewerImage", move |_| {
            let target = target.as_ref().ok_or_else(|| HostError::new("open an image first"))?;
            let state = files.state.read().unwrap();
            let file = target.row(&state, &files).and_then(|row| row.attachment.clone())
                .ok_or_else(|| HostError::new("image is no longer available"))?;
            Ok(save_attachment(picker.clone(), files.media.clone(), target.session.clone(), file))
        })
}

use crate::backend::{Backend, RoomListPage};
use gpui::{prelude::*, *};
use gpui_base::ElementExt;
use herdr_shell::{ComponentArgs, HostValue};
use std::sync::Arc;

pub(super) fn build(mut args: ComponentArgs<'_>, backend: &Backend) -> AnyElement {
    let poster = div().children(args.take_children());
    let props = args.props();
    let id = |key| props.get(key).and_then(HostValue::as_str);
    let (Some(room), Some(event)) = (id("roomId"), id("eventId")) else {
        return poster.into_any_element();
    };
    let state = backend.state.read().unwrap();
    let preview = props.get("preview").and_then(HostValue::as_bool) == Some(true);
    let (file, dimensions, source) = if preview {
        if !matches!(&state.room_list_page, RoomListPage::LinkedRoom(link) if link.room.as_str() == room) {
            return div().into_any_element();
        }
        let Some(update) = state.preview_update.as_ref() else { return poster.into_any_element(); };
        if update.error.is_some() { return div().into_any_element(); }
        let message = update.page.as_ref().and_then(|page| page["messages"].as_array())
            .into_iter().flatten().chain(update.history.iter()).find(|message| message["eventId"] == event);
        let Some(message) = message else { return poster.into_any_element(); };
        if !state.preview_visible(room, message["sender"].as_str().unwrap_or(""), Some(event)) {
            return div().into_any_element();
        }
        let Some(id) = message["video"]["id"].as_str() else { return div().into_any_element(); };
        let Some(file) = backend.media.registered_download(id).filter(|file| file.video)
        else { return div().into_any_element(); };
        let dimensions = serde_json::from_value::<Option<(u64, u64)>>(message["video"]["dimensions"].clone()).ok().flatten();
        (file, dimensions, format!("preview:{}:{id}", state.preview_generation))
    } else {
        let Some(row) = state.media_row(room, event) else { return div().into_any_element(); };
        if !state.preview_visible(room, &row.sender, Some(event)) {
            return div().into_any_element();
        }
        let Some(file) = row.attachment.as_ref().filter(|file| file.video) else {
            return poster.into_any_element();
        };
        (file.clone(), row.dimensions, String::new())
    };
    if !state
        .appearance
        .autoplay_video(&state.preferences, &state.setting_defaults)
    {
        return poster.into_any_element();
    }
    let large = props.get("large").and_then(HostValue::as_bool) == Some(true);
    let (w, h) = dimensions
        .filter(|(w, h)| *w > 0 && *h > 0)
        .unwrap_or((320, 240));
    let (max_w, max_h) = if large {
        (800., 600.)
    } else if h > w {
        (183., 324.)
    } else {
        (324., 324.)
    };
    let limit = |name, default: f64| {
        props.get(name).and_then(HostValue::as_number)
            .filter(|n| n.is_finite() && *n >= 1.).unwrap_or(default).min(default)
    };
    let scale = (limit("maxWidth", max_w) / w as f64)
        .min(limit("maxHeight", max_h) / h as f64).min(1.);
    let size = (
        (w as f64 * scale).round().max(1.) as u32,
        (h as f64 * scale).round().max(1.) as u32,
    );
    VideoPreview {
        id: format!("{}:{room}:{event}:{source}:{}x{}", args.id(), size.0, size.1).into(),
        file,
        media: backend.media.clone(),
        size,
        poster,
    }
    .into_any_element()
}

#[derive(IntoElement)]
struct VideoPreview {
    id: SharedString,
    file: crate::media::Download,
    media: crate::media::Media,
    size: (u32, u32),
    poster: Div,
}

impl RenderOnce for VideoPreview {
    fn render(self, window: &mut Window, cx: &mut App) -> impl IntoElement {
        let (w, h) = self.size;
        let view = window.use_keyed_state(self.id, cx, |window, cx| {
            cx.new(|cx| Frames::new(window, cx))
        });
        let view = view.read(cx).clone();
        self.poster
            .relative()
            .w(px(w as f32))
            .h(px(h as f32))
            .max_w_full()
            .overflow_hidden()
            .child(div().absolute().inset_0().child(view.clone()))
            .on_prepaint(move |bounds, window, cx| {
                let visible =
                    window.is_visible() && bounds.intersects(&window.content_mask().bounds);
                view.update(cx, |state, cx| {
                    if !visible {
                        state.stop(cx);
                    } else if state.receive.is_none()
                        && let Some(frames) = self.media.muted_video_frames(&self.file, w, h)
                    {
                        state.start(frames, cx);
                    }
                });
            })
    }
}

struct Frames {
    frame: Option<Arc<RenderImage>>,
    receive: Option<Task<()>>,
}

impl Frames {
    fn new(window: &mut Window, cx: &mut Context<Self>) -> Self {
        cx.observe_window_visibility(window, |this, visibility, _, cx| {
            if visibility.is_visible() {
                cx.notify();
            } else {
                this.stop(cx);
            }
        })
        .detach();
        cx.on_release(|this, cx| {
            if let Some(last) = this.frame.take() {
                cx.drop_image(last, None);
            }
        })
        .detach();
        Self {
            frame: None,
            receive: None,
        }
    }

    fn stop(&mut self, cx: &mut Context<Self>) {
        self.receive.take();
        if let Some(frame) = self.frame.take() {
            cx.drop_image(frame, None);
            cx.notify();
        }
    }

    fn start(&mut self, frames: async_channel::Receiver<image::Frame>, cx: &mut Context<Self>) {
        self.receive = Some(cx.spawn(async move |this, cx| {
            while let Ok(frame) = frames.recv().await {
                let updated = this.update(cx, |this, cx| {
                    if let Some(old) = this.frame.replace(Arc::new(RenderImage::new([frame]))) {
                        cx.drop_image(old, None);
                    }
                    cx.notify();
                });
                if updated.is_err() {
                    break;
                }
            }
        }));
    }
}

impl Render for Frames {
    fn render(&mut self, _: &mut Window, _: &mut Context<Self>) -> impl IntoElement {
        div().size_full().when_some(self.frame.clone(), |d, frame| {
            d.child(img(frame).size_full().object_fit(ObjectFit::Contain))
        })
    }
}

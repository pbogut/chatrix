use crate::backend::{Backend, Command, PreviewAudioTarget, RoomAction};
use gpui::{prelude::*, *};
use gpui_base::{
    Slider, SliderIndicator, SliderThumb, SliderTrack,
    slider::{SliderEvent, SliderState},
};
use herdr_shell::{ComponentArgs, HostValue};
use std::time::Duration;

pub(super) fn build(args: ComponentArgs<'_>, backend: &Backend) -> AnyElement {
    let text = |key| args.props().get(key).and_then(HostValue::as_str);
    let (Some(room), Some(event)) = (text("roomId"), text("eventId")) else {
        return div().into_any_element();
    };
    let color = |key, fallback| {
        text(key)
            .and_then(|s| Rgba::try_from(s).ok())
            .unwrap_or(fallback)
    };
    let percent = args.props().get("percent").and_then(HostValue::as_number);
    let preview = if args.props().get("preview").and_then(HostValue::as_bool) == Some(true) {
        let Some(target) =
            backend
                .state
                .read()
                .unwrap()
                .preview_audio_target(room, event, text("audioId"))
        else {
            return div().into_any_element();
        };
        Some(target)
    } else {
        None
    };
    // Key the release handler by the route and recording captured at render time.
    let key = preview
        .as_ref()
        .map(|t| format!("{}:{}", t.generation, t.id))
        .unwrap_or_default();
    AudioSeekBar {
        id: format!("{}:{room}:{event}:{key}", args.id()).into(),
        room: room.to_owned(),
        event: event.to_owned(),
        backend: backend.clone(),
        preview,
        duration_ms: args
            .props()
            .get("durationMs")
            .and_then(HostValue::as_number)
            .filter(|value| value.is_finite() && *value >= 0.)
            .map(|value| value as u64),
        percent: percent
            .filter(|n| n.is_finite())
            .map(|n| n.clamp(0., 100.) as f32),
        label: text("label").unwrap_or("Seek audio").to_owned(),
        accent: color("accent", rgb(0x1967ab)),
        track: color("track", rgb(0x808080)),
    }
    .into_any_element()
}

#[derive(IntoElement)]
struct AudioSeekBar {
    id: SharedString,
    room: String,
    event: String,
    backend: Backend,
    preview: Option<PreviewAudioTarget>,
    duration_ms: Option<u64>,
    percent: Option<f32>,
    label: String,
    accent: Rgba,
    track: Rgba,
}

impl RenderOnce for AudioSeekBar {
    fn render(self, window: &mut Window, cx: &mut App) -> impl IntoElement {
        let Self {
            id,
            room,
            event,
            backend,
            preview,
            duration_ms,
            percent,
            label,
            accent,
            track,
        } = self;
        let enabled = percent.is_some();
        let percent = percent.unwrap_or_default();
        let slider = window.use_keyed_state(id.clone(), cx, |_, cx: &mut Context<SliderState>| {
            cx.subscribe(&cx.entity(), move |_, _, change, _| {
                if let SliderEvent::Release(value) = change {
                    if let Some(target) = &preview {
                        let Some(file) = backend.media.registered_download(&target.id) else {
                            return;
                        };
                        let playback = backend.media.audio_playback(Some((&room, &event, &file)));
                        if playback["status"] != "loading"
                            && let Some(duration) = playback["durationMs"].as_u64().or(duration_ms)
                        {
                            backend.dispatch(Command::Room(RoomAction::SeekPreviewAudio {
                                target: target.clone(),
                                position: (f64::from(value.end()) * duration as f64 / 100.).round()
                                    as u64,
                            }));
                        }
                        return;
                    }
                    let state = backend.state.read().unwrap();
                    let Some(file) = state.download(&room, &event) else {
                        return;
                    };
                    let playback = backend.media.audio_playback(Some((&room, &event, file)));
                    if playback["status"] == "loading" {
                        return;
                    }
                    if let Some(duration) = playback["durationMs"].as_u64().or(file.duration_ms) {
                        let time = Duration::from_millis(
                            (f64::from(value.end()) * duration as f64 / 100.).round() as u64,
                        );
                        if let Err(e) = backend.media.seek_audio(&room, &event, file, time) {
                            tracing::warn!("Seeking audio attachment: {e}");
                        }
                    }
                }
            })
            .detach();
            SliderState::new().default_value(percent)
        });
        if !slider.read(cx).is_dragging() && slider.read(cx).value().end() != percent {
            slider.update(cx, |s, cx| s.set_value(percent, window, cx));
        }
        let fraction = relative(slider.read(cx).percentage().end);
        let thumb = SliderThumb::new(&slider)
            .disabled(!enabled)
            .absolute()
            .left(fraction)
            .top(px(-3.))
            .ml(px(-5.))
            .size(px(10.))
            .rounded_full()
            .bg(accent);
        let indicator = SliderIndicator::new(&slider)
            .relative()
            .w_full()
            .h(px(4.))
            .rounded_full()
            .bg(track)
            .child(div().h_full().w(fraction).rounded_full().bg(accent))
            .child(thumb);
        let bar = Slider::new(&slider)
            .disabled(!enabled)
            .accessibility_label(label)
            .w_full()
            .child(
                SliderTrack::new(&slider)
                    .disabled(!enabled)
                    .relative()
                    .w_full()
                    .py(px(8.))
                    .child(indicator),
            );
        div()
            .id(id)
            .w(px(150.))
            .max_w_full()
            .px(px(5.))
            .when(!enabled, |d| d.opacity(0.5))
            .on_click(|_, _, cx| cx.stop_propagation())
            .child(bar)
    }
}

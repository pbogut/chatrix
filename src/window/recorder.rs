use super::microphone::Capture;
use crate::{
    backend::Backend,
    bridge::FramePage,
    media::{AttachmentTarget, voice::Clip},
};
use anyhow::Result;
use gpui::{prelude::*, *};
use gpui_base::Button;
use std::time::Duration;

enum Phase {
    Ready,
    Recording(Capture),
    Encoding,
    Review(Clip),
}

pub(super) struct Recorder {
    target: AttachmentTarget,
    destination: String,
    session: String,
    backend: Backend,
    close: async_channel::Sender<FramePage>,
    phase: Phase,
    preview: Option<(rodio::OutputStream, rodio::Sink)>,
    tick: Option<Task<()>>,
    error: String,
}

impl Recorder {
    pub fn new(
        target: AttachmentTarget,
        name: String,
        session: String,
        backend: Backend,
        close: async_channel::Sender<FramePage>,
    ) -> Self {
        let destination = if target.thread.is_some() {
            format!("Thread in {name}")
        } else {
            name
        };
        Self {
            target,
            destination,
            session,
            backend,
            close,
            phase: Phase::Ready,
            preview: None,
            tick: None,
            error: String::new(),
        }
    }

    fn track(&mut self, cx: &mut Context<Self>) {
        self.tick = Some(cx.spawn(async |this, cx| {
            loop {
                cx.background_executor().timer(Duration::from_millis(200)).await;
                if !this.update(cx, Self::refresh).unwrap_or(false) {
                    break;
                }
            }
        }));
    }

    fn refresh(&mut self, cx: &mut Context<Self>) -> bool {
        if matches!(&self.phase, Phase::Recording(capture) if capture.finished()) {
            self.stop(cx);
        }
        if self.preview.as_ref().is_some_and(|(_, sink)| sink.empty()) {
            self.preview = None;
        }
        cx.notify();
        matches!(self.phase, Phase::Recording(_)) || self.preview.is_some()
    }

    fn stop(&mut self, cx: &mut Context<Self>) {
        let Phase::Recording(input) = std::mem::replace(&mut self.phase, Phase::Encoding) else {
            return;
        };
        let data = input.stop();
        cx.spawn(async move |this, cx| {
            let clip = cx
                .background_executor()
                .spawn(async move {
                    let (samples, rate) = data?;
                    Clip::encode(samples, rate)
                })
                .await;
            let _ = this.update(cx, |this, cx| {
                this.phase = match clip {
                    Ok(clip) => Phase::Review(clip),
                    Err(err) => {
                        this.error = format!("{err:#}");
                        Phase::Ready
                    }
                };
                cx.notify();
            });
        })
        .detach();
    }

    fn act(&mut self, action: &str, cx: &mut Context<Self>) -> Result<()> {
        match (&self.phase, action) {
            (_, "Cancel") => {
                self.close.try_send(FramePage::Chat)?;
            }
            (Phase::Ready | Phase::Review(_), "Start recording" | "Record again") => {
                self.preview = None;
                self.backend.media.stop_playback();
                self.phase = Phase::Recording(Capture::start()?);
                self.track(cx);
            }
            (Phase::Recording(_), "Stop recording") => self.stop(cx),
            (Phase::Review(clip), "Listen") => {
                self.preview = Some(clip.listen()?);
                self.track(cx);
            }
            (Phase::Review(_), "Stop preview") => self.preview = None,
            (Phase::Review(clip), "Use recording") => {
                let state = self.backend.state.read().unwrap();
                anyhow::ensure!(self.target.can_post(&state), "composer is no longer available");
                self.backend.media
                    .prepare_voice(&self.session, self.target.clone(), clip)?;
                self.close.try_send(FramePage::Chat)?;
            }
            _ => {}
        }
        Ok(())
    }
}

impl Render for Recorder {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let button = |name: &'static str| {
            Button::new(name)
                .accessibility_label(name)
                .border_1()
                .rounded_md()
                .py_1()
                .px_2()
                .child(name)
                .on_click(cx.listener(move |this, _, _, cx| {
                    this.error.clear();
                    if let Err(err) = this.act(name, cx) {
                        this.error = format!("{err:#}");
                    }
                    cx.notify();
                }))
        };
        let clock = |duration: Duration| {
            format!("{}:{:02}", duration.as_secs() / 60, duration.as_secs() % 60)
        };
        let content = div()
            .flex()
            .flex_col()
            .gap_3()
            .p_5()
            .max_w(px(520.))
            .child(div().text_xl().child("Voice message"))
            .child(self.destination.clone());
        let content = match &self.phase {
            Phase::Ready => content
                .child(
                    "Use the microphone to record a message. You can listen before attaching it.",
                )
                .child(button("Start recording")),
            Phase::Recording(input) => content
                .child(format!("Recording {}", clock(input.elapsed())))
                .child(button("Stop recording")),
            Phase::Encoding => content.child("Preparing recording…"),
            Phase::Review(clip) => content
                .child(format!(
                    "Recording length {}",
                    clock(clip.info.duration.unwrap_or_default())
                ))
                .child(
                    div()
                        .flex()
                        .gap_2()
                        .child(button(if self.preview.is_some() {
                            "Stop preview"
                        } else {
                            "Listen"
                        }))
                        .child(button("Record again"))
                        .child(button("Use recording")),
                ),
        };
        div().flex().size_full().justify_center().child(
            content
                .child(button("Cancel"))
                .when(!self.error.is_empty(), |el| el.child(self.error.clone())),
        )
    }
}

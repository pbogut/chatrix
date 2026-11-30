use super::{Download, Media, MediaFormat, MediaRequestParameters, MediaSource};
use anyhow::{Context, Result, ensure};
use rodio::{Decoder, OutputStreamBuilder, Sink, Source};
use serde_json::{Value, json};
use std::{io::Cursor, sync::Arc};

fn decode(bytes: Vec<u8>) -> Result<Box<dyn Source + Send>> {
    // OpusHead begins the first packet, just after the first Ogg page's segment table.
    if bytes.starts_with(b"OggS")
        && bytes.get(26).is_some_and(|n| {
            bytes
                .get(27 + *n as usize..)
                .is_some_and(|p| p.starts_with(b"OpusHead"))
        })
    {
        return Ok(Box::new(opus_source(bytes)?));
    }
    Ok(Box::new(
        Decoder::try_from(Cursor::new(bytes)).context("unsupported audio format")?,
    ))
}

pub(super) fn opus_source(bytes: Vec<u8>) -> Result<impl Source + Send> {
    use symphonia::core::{
        audio::SampleBuffer,
        codecs::{CODEC_TYPE_OPUS, Decoder as _},
        formats::FormatOptions,
        io::MediaSourceStream,
        probe::Hint,
    };
    let input = MediaSourceStream::new(Box::new(Cursor::new(bytes)), Default::default());
    let options = FormatOptions {
        enable_gapless: true,
        ..Default::default()
    };
    let mut format = symphonia::default::get_probe()
        .format(&Hint::new(), input, &options, &Default::default())?
        .format;
    let track = format
        .tracks()
        .iter()
        .find(|t| t.codec_params.codec == CODEC_TYPE_OPUS)
        .context("missing Opus track")?;
    let track_id = track.id;
    let mut codec =
        symphonia_adapter_libopus::OpusDecoder::try_new(&track.codec_params, &Default::default())?;
    let mut next = move || -> Result<rodio::buffer::SamplesBuffer> {
        loop {
            let packet = format.next_packet()?;
            if packet.track_id() != track_id {
                continue;
            }
            let frames = codec.decode(&packet)?;
            if frames.frames() == 0 {
                continue;
            }
            let spec = *frames.spec();
            let mut samples = SampleBuffer::<f32>::new(frames.capacity() as u64, spec);
            samples.copy_interleaved_ref(frames);
            return Ok(rodio::buffer::SamplesBuffer::new(
                spec.channels.count() as u16,
                spec.rate,
                samples.samples(),
            ));
        }
    };
    let first = next().context("decode Opus audio")?;
    Ok(rodio::source::from_iter(
        std::iter::once(first).chain(std::iter::from_fn(move || next().ok())),
    ))
}

pub(super) struct Playback {
    event: String,
    request: String,
    sink: Option<Arc<Sink>>,
    error: Option<String>,
    task: tokio::task::AbortHandle,
}

impl Drop for Playback {
    fn drop(&mut self) {
        self.task.abort();
        if let Some(sink) = &self.sink {
            sink.stop();
        }
    }
}

impl Media {
    pub fn audio_playback(&self) -> Value {
        let guard = self.session.lock().unwrap();
        let Some(playback) = guard.as_ref().and_then(|s| s.playback.as_ref()) else {
            return Value::Null;
        };
        let status = match &playback.sink {
            Some(sink) if sink.is_paused() => "paused",
            Some(_) => "playing",
            None if playback.error.is_some() => "failed",
            None => "loading",
        };
        json!({"event":playback.event, "status":status, "error": playback.error})
    }

    pub fn stop_playback(&self) {
        if let Some(s) = self.session.lock().unwrap().as_mut() {
            s.playback = None;
            s.video = None;
        }
    }

    pub fn toggle_audio(&self, event: &str, file: &Download) -> Result<()> {
        ensure!(file.audio, "this message has no audio");
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut().context("sign in first")?;
        session.video = None;
        if let Some(current) = session
            .playback
            .as_ref()
            .filter(|p| p.event == event && p.error.is_none())
        {
            if let Some(sink) = &current.sink {
                if sink.is_paused() {
                    sink.play();
                } else {
                    sink.pause();
                }
            } else {
                session.playback = None;
            }
            let _ = self.changed.try_send(());
            return Ok(());
        }

        let request = matrix_sdk::ruma::TransactionId::new().to_string();
        let client = session.client.clone();
        let source = file.source.clone();
        let media = self.clone();
        let worker = request.clone();
        let task = self.runtime.spawn(async move {
            let result = media.play_audio(client, source, &worker).await;
            let mut guard = media.session.lock().unwrap();
            if let Some(session) = guard.as_mut()
                && let Some(current) = session.playback.as_mut().filter(|p| p.request == worker)
            {
                match result {
                    Ok(()) => session.playback = None,
                    Err(e) => current.error = Some(format!("{e:#}")),
                }
                let _ = media.changed.try_send(());
            }
        });
        session.playback = Some(Playback {
            event: event.to_owned(),
            request,
            sink: None,
            error: None,
            task: task.abort_handle(),
        });
        let _ = self.changed.try_send(());
        Ok(())
    }

    async fn play_audio(
        &self,
        client: matrix_sdk::Client,
        source: MediaSource,
        request: &str,
    ) -> Result<()> {
        let cache = matches!(source, MediaSource::Plain(_));
        let bytes = client
            .media()
            .get_media_content(
                &MediaRequestParameters {
                    source,
                    format: MediaFormat::File,
                },
                cache,
            )
            .await?;
        let media = self.clone();
        let request = request.to_owned();
        tokio::task::spawn_blocking(move || {
            let decoder = decode(bytes)?;
            let mut output =
                OutputStreamBuilder::open_default_stream().context("open audio output")?;
            output.log_on_drop(false);
            let sink = Arc::new(Sink::connect_new(output.mixer()));
            {
                let mut guard = media.session.lock().unwrap();
                let Some(current) = guard
                    .as_mut()
                    .and_then(|s| s.playback.as_mut())
                    .filter(|p| p.request == request)
                else {
                    return Ok(());
                };
                current.sink = Some(sink.clone());
                sink.append(decoder);
            }
            let _ = media.changed.try_send(());
            sink.sleep_until_end();
            Ok(())
        })
        .await?
    }
}

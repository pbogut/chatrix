use super::{Download, Media, MediaFormat, MediaRequestParameters, MediaSource};
use anyhow::{Context, Result, ensure};
use rodio::{Decoder, OutputStreamBuilder, Sink, Source};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    io::Cursor,
    path::{Path, PathBuf},
    sync::Arc,
    time::Duration,
};

fn is_opus(bytes: &[u8]) -> bool {
    // OpusHead begins the first packet, just after the first Ogg page's segment table.
    bytes.starts_with(b"OggS")
        && bytes.get(26).is_some_and(|n| {
            bytes
                .get(27 + *n as usize..)
                .is_some_and(|p| p.starts_with(b"OpusHead"))
        })
}

struct Decoded {
    source: Box<dyn Source + Send>,
    duration: Option<Duration>,
}

fn decode(bytes: Arc<[u8]>) -> Result<Decoded> {
    if is_opus(&bytes) {
        let (source, duration) = opus_source(bytes)?;
        return Ok(Decoded {
            source: Box::new(source),
            duration,
        });
    }
    let source = Decoder::builder()
        .with_byte_len(bytes.len() as u64)
        .with_data(Cursor::new(bytes))
        .build()
        .context("unsupported audio format")?;
    Ok(Decoded {
        duration: source.total_duration(),
        source: Box::new(source),
    })
}

pub(super) fn duration(bytes: Arc<[u8]>) -> Option<Duration> {
    decode(bytes).ok()?.duration
}

pub(super) fn opus_source(bytes: Arc<[u8]>) -> Result<(impl Source + Send, Option<Duration>)> {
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
    let duration = track
        .codec_params
        .n_frames
        .zip(track.codec_params.time_base)
        .and_then(|(frames, base)| {
            let time = base.calc_time(frames);
            Duration::from_secs(time.seconds).checked_add(Duration::from_secs_f64(time.frac))
        });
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
    Ok((
        rodio::source::from_iter(
            std::iter::once(first).chain(std::iter::from_fn(move || next().ok())),
        ),
        duration,
    ))
}

pub(super) struct Playback {
    room: String,
    event: String,
    file: Download,
    decoding: bool,
    duration_ms: Option<u64>,
    bytes: Option<Arc<[u8]>>,
    offset: Duration,
    request: String,
    sink: Option<Arc<Sink>>,
    error: Option<String>,
    task: tokio::task::AbortHandle,
}

impl Playback {
    fn matches(&self, room: &str, event: &str, file: &Download) -> bool {
        // An edit can replace the recording without changing the event ID.
        self.room == room && self.event == event && self.file.same_source(file)
    }
}

#[derive(Default)]
struct StartAt {
    position: Duration,
    paused: bool,
    bytes: Option<Arc<[u8]>>,
}

pub(super) struct VoiceClocks {
    file: PathBuf,
    rooms: BTreeMap<String, BTreeMap<String, u64>>,
}

impl VoiceClocks {
    pub(super) fn load(directory: &Path) -> Self {
        let file = directory.join("voice-positions.json");
        let rooms = match std::fs::read(&file) {
            Ok(bytes) => serde_json::from_slice(&bytes).unwrap_or_else(|e| {
                tracing::warn!("Reading saved voice message positions: {e}");
                BTreeMap::new()
            }),
            Err(error) => {
                if error.kind() != std::io::ErrorKind::NotFound {
                    tracing::warn!("Reading saved voice message positions: {error}");
                }
                BTreeMap::new()
            }
        };
        Self { file, rooms }
    }

    fn position(&self, room: &str, event: &str) -> u64 {
        self.rooms
            .get(room)
            .and_then(|events| events.get(event))
            .copied()
            .unwrap_or(0)
    }

    fn save(&mut self, playback: &Playback, finished: bool) -> Result<()> {
        if !playback.file.voice {
            return Ok(());
        }
        let position = match &playback.sink {
            // Replacement can invalidate a saved position before decoding finishes.
            _ if finished => 0,
            Some(sink) if sink.empty() => 0,
            Some(sink) => (playback.offset + sink.get_pos()).as_millis() as u64,
            None => return Ok(()),
        };
        if self.position(&playback.room, &playback.event) == position {
            return Ok(());
        }
        let mut rooms = self.rooms.clone();
        let events = rooms.entry(playback.room.clone()).or_default();
        if position == 0 {
            events.remove(&playback.event);
            if events.is_empty() {
                rooms.remove(&playback.room);
            }
        } else {
            events.insert(playback.event.clone(), position);
        }
        crate::config::write_file(&self.file, &serde_json::to_vec(&rooms)?)?;
        self.rooms = rooms;
        Ok(())
    }
}

impl super::Session {
    pub(super) fn stop_audio(&mut self, finished: bool) {
        if let Some(current) = self.playback.take()
            && let Err(e) = self.voice_clocks.save(&current, finished)
        {
            tracing::warn!("Saving voice message position: {e}");
        }
    }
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
    pub fn audio_playback(&self, target: Option<(&str, &str)>) -> Value {
        let guard = self.session.lock().unwrap();
        let Some(session) = guard.as_ref() else {
            return Value::Null;
        };
        let Some(playback) = session
            .playback
            .as_ref()
            .filter(|p| target.is_none_or(|(room, event)| p.room == room && p.event == event))
        else {
            if let Some((room, event)) = target {
                let position = session.voice_clocks.position(room, event);
                if position > 0 {
                    return json!({"event":event, "status":"paused", "decoding":false, "error":null, "positionMs":position, "durationMs":null});
                }
            }
            return Value::Null;
        };
        let status = match &playback.sink {
            Some(sink) if sink.is_paused() => "paused",
            Some(_) => "playing",
            None if playback.error.is_some() => "failed",
            None => "loading",
        };
        let position = playback.offset
            + playback
                .sink
                .as_ref()
                .map_or(Duration::ZERO, |s| s.get_pos());
        json!({"event":playback.event, "status":status, "error": playback.error, "positionMs":position.as_millis() as u64,
            "durationMs":playback.duration_ms, "decoding":playback.decoding && status == "loading"})
    }

    pub fn stop_playback(&self) {
        if let Some(s) = self.session.lock().unwrap().as_mut() {
            s.stop_audio(false);
            s.video = None;
        }
    }

    pub fn stop_replaced_audio(&self, state: &crate::backend::State) {
        // Closing a panel can remove the row without replacing its recording.
        let mut guard = self.session.lock().unwrap();
        if let Some(session) = guard.as_mut()
            && let Some(current) = &session.playback
            && let Some(file) = state.download(&current.room, &current.event)
            && !current.file.same_source(file)
        {
            session.stop_audio(true);
        }
    }

    pub fn toggle_audio(&self, room: &str, event: &str, file: &Download) -> Result<()> {
        ensure!(file.audio, "this message has no audio");
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut().context("sign in first")?;
        session.video = None;
        if let Some(current) = session
            .playback
            .as_ref()
            .filter(|p| p.error.is_none() && p.matches(room, event, file))
        {
            if let Some(sink) = &current.sink {
                if sink.is_paused() {
                    sink.play();
                } else {
                    sink.pause();
                    session.voice_clocks.save(current, false)?;
                }
            } else if !current.decoding {
                session.playback = None;
            }
            let _ = self.changed.try_send(());
            return Ok(());
        }

        let offset = Duration::from_millis(if file.voice {
            session.voice_clocks.position(room, event)
        } else {
            0
        });
        self.start_audio(
            session,
            room,
            event,
            file,
            StartAt {
                position: offset,
                ..Default::default()
            },
        );
        Ok(())
    }

    pub fn seek_audio(
        &self,
        room: &str,
        event: &str,
        file: &Download,
        position: Duration,
    ) -> Result<()> {
        ensure!(file.audio, "this message has no audio");
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut().context("sign in first")?;
        let current = session
            .playback
            .as_ref()
            .filter(|p| p.matches(room, event, file));
        if current.is_some_and(|p| p.sink.is_none() && p.error.is_none()) {
            return Ok(());
        }
        let start = StartAt {
            // Clamp after decoding. The saved position can exceed the sender's duration.
            position,
            paused: current
                .and_then(|p| p.sink.as_ref())
                .is_none_or(|s| s.is_paused()),
            bytes: current.and_then(|p| p.bytes.clone()),
        };
        session.video = None;
        self.start_audio(session, room, event, file, start);
        Ok(())
    }

    fn start_audio(
        &self,
        session: &mut super::Session,
        room: &str,
        event: &str,
        file: &Download,
        start: StartAt,
    ) {
        session.stop_audio(false);
        let offset = start.position;
        let advertised_duration = file.duration_ms.map(Duration::from_millis);
        let request = matrix_sdk::ruma::TransactionId::new().to_string();
        let client = session.client.clone();
        let source = file.source.clone();
        let media = self.clone();
        let worker = request.clone();
        let task = self.runtime.spawn(async move {
            let result = media
                .play_audio(client, source, &worker, start, advertised_duration)
                .await;
            let mut guard = media.session.lock().unwrap();
            if let Some(session) = guard.as_mut()
                && let Some(current) = session.playback.as_mut().filter(|p| p.request == worker)
            {
                match result {
                    Ok(()) => session.stop_audio(true),
                    Err(e) => current.error = Some(format!("{e:#}")),
                }
                let _ = media.changed.try_send(());
            }
        });
        session.playback = Some(Playback {
            room: room.to_owned(),
            event: event.to_owned(),
            file: file.clone(),
            decoding: false,
            duration_ms: file.duration_ms,
            bytes: None,
            offset,
            request,
            sink: None,
            error: None,
            task: task.abort_handle(),
        });
        let _ = self.changed.try_send(());
    }

    async fn play_audio(
        &self,
        client: matrix_sdk::Client,
        source: MediaSource,
        request: &str,
        start: StartAt,
        advertised_duration: Option<Duration>,
    ) -> Result<()> {
        let cache = matches!(source, MediaSource::Plain(_));
        let bytes = match start.bytes {
            Some(bytes) => bytes,
            None => client
                .media()
                .get_media_content(
                    &MediaRequestParameters {
                        source,
                        format: MediaFormat::File,
                    },
                    cache,
                )
                .await?
                .into(),
        };
        let media = self.clone();
        let request = request.to_owned();
        {
            let mut session = self.session.lock().unwrap();
            let Some(playback) = session
                .as_mut()
                .and_then(|s| s.playback.as_mut())
                .filter(|p| p.request == request)
            else {
                return Ok(());
            };
            playback.decoding = true;
        }
        let _ = self.changed.try_send(());
        tokio::task::spawn_blocking(move || {
            let Decoded {
                source: mut decoder,
                duration,
            } = decode(bytes.clone())?;
            let duration = duration.or(advertised_duration);
            let offset = duration.map_or(start.position, |d| start.position.min(d));
            // FromIter can seek only within its current Opus packet. Skip from the
            // beginning for that decoder; containers with a seek index use it.
            if !offset.is_zero() {
                if is_opus(&bytes) {
                    decoder = Box::new(decoder.skip_duration(offset));
                } else if decoder.try_seek(offset).is_err() {
                    decoder = Box::new(decode(bytes.clone())?.source.skip_duration(offset));
                }
            }
            let mut output =
                OutputStreamBuilder::open_default_stream().context("open audio output")?;
            output.log_on_drop(false);
            let sink = Arc::new(Sink::connect_new(output.mixer()));
            if start.paused {
                sink.pause();
            }
            {
                let mut guard = media.session.lock().unwrap();
                let Some(session) = guard.as_mut() else {
                    return Ok(());
                };
                let Some(current) = session.playback.as_mut().filter(|p| p.request == request)
                else {
                    return Ok(());
                };
                current.sink = Some(sink.clone());
                current.offset = offset;
                current.bytes = Some(bytes);
                current.duration_ms = duration
                    .and_then(|d| d.as_millis().try_into().ok())
                    .or(current.duration_ms);
                let changed = media.changed.clone();
                sink.append(
                    decoder.periodic_access(Duration::from_millis(500), move |_| {
                        let _ = changed.try_send(());
                    }),
                );
                if start.paused
                    && let Err(e) = session.voice_clocks.save(current, false)
                {
                    tracing::warn!("Saving voice message position: {e}");
                }
            }
            let _ = media.changed.try_send(());
            sink.sleep_until_end();
            Ok(())
        })
        .await?
    }
}

use super::{Download, Media, MediaFormat, MediaRequestParameters, MediaSource};
use anyhow::{Context, Result, ensure};
use rodio::{Decoder, OutputStreamBuilder, Sink, Source};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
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
    preview: bool,
}

enum AudioFile<'a> {
    Joined(&'a Download),
    Preview { id: &'a str, was_playing: bool },
}

pub(super) struct VoiceClocks {
    file: PathBuf,
    rooms: BTreeMap<String, BTreeMap<String, VoicePosition>>,
}

#[derive(Clone, serde::Deserialize, serde::Serialize, PartialEq)]
#[serde(untagged)]
enum VoicePosition {
    Recording { position_ms: u64, source: String },
    Legacy(u64),
}

fn source_hash(file: &Download) -> String {
    // The opaque download ID changes on restart. Never persist an encryption descriptor.
    hex::encode(Sha256::digest(serde_json::to_vec(&file.source).unwrap()))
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

    fn get(&self, room: &str, event: &str) -> Option<&VoicePosition> {
        self.rooms.get(room)?.get(event)
    }

    fn position(&self, room: &str, event: &str, file: &Download) -> u64 {
        if !file.voice {
            return 0;
        }
        match self.get(room, event) {
            Some(VoicePosition::Recording {
                position_ms,
                source,
            }) if *source == source_hash(file) => *position_ms,
            Some(VoicePosition::Legacy(ms)) => *ms,
            _ => 0,
        }
    }

    fn check_preview(&mut self, room: &str, event: &str, file: Option<&Download>) -> Result<()> {
        // Old numeric positions lack a source. They cannot establish that a
        // recording in a reopened preview is the one the listener paused.
        if let Some(position) = self.get(room, event)
            && !matches!(position, VoicePosition::Recording { source, .. }
                if file.is_some_and(|f| f.voice && *source == source_hash(f)))
        {
            self.set(room, event, None)?;
        }
        Ok(())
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
        let value = (position != 0).then(|| VoicePosition::Recording {
            position_ms: position,
            source: source_hash(&playback.file),
        });
        self.set(&playback.room, &playback.event, value)
    }

    fn set(&mut self, room: &str, event: &str, value: Option<VoicePosition>) -> Result<()> {
        if self.get(room, event) == value.as_ref() {
            return Ok(());
        }
        let mut rooms = self.rooms.clone();
        let events = rooms.entry(room.to_owned()).or_default();
        if let Some(position) = value {
            events.insert(event.to_owned(), position);
        } else {
            events.remove(event);
            if events.is_empty() {
                rooms.remove(room);
            }
        }
        crate::config::write_file(&self.file, &serde_json::to_vec(&rooms)?)?;
        self.rooms = rooms;
        Ok(())
    }

    fn forget_room(&mut self, room: &str) -> Result<()> {
        if self.rooms.remove(room).is_some() {
            crate::config::write_file(&self.file, &serde_json::to_vec(&self.rooms)?)?;
        }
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
    pub fn access_denied(error: &anyhow::Error) -> bool {
        error
            .downcast_ref::<matrix_sdk::HttpError>()
            .and_then(|e| e.as_client_api_error())
            .or_else(|| {
                error
                    .downcast_ref::<matrix_sdk::Error>()?
                    .as_client_api_error()
            })
            .is_some_and(|e| matches!(e.status_code.as_u16(), 401 | 403 | 404 | 410))
    }

    pub fn audio_playback(&self, target: Option<(&str, &str, &Download)>) -> Value {
        let guard = self.session.lock().unwrap();
        let Some(session) = guard.as_ref() else {
            return Value::Null;
        };
        let Some(playback) = session
            .playback
            .as_ref()
            .filter(|p| target.is_none_or(|(room, event, file)| p.matches(room, event, file)))
        else {
            if let Some((room, event, file)) = target {
                let position = session.voice_clocks.position(room, event, file);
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

    pub fn check_preview_audio(&self, room: &str, event: &str, id: Option<&str>) {
        let mut guard = self.session.lock().unwrap();
        let Some(session) = guard.as_mut() else {
            return;
        };
        let file = id.and_then(|id| session.downloads.get(id));
        if session.playback.as_ref().is_some_and(|p| {
            p.room == room
                && p.event == event
                && file.is_none_or(|f| !p.file.same_source(f) || p.file.voice != f.voice)
        }) {
            session.playback = None;
        }
        if let Err(e) = session.voice_clocks.check_preview(room, event, file) {
            tracing::warn!("Clearing preview voice position: {e}");
        }
    }

    pub fn deny_preview_room(&self, room: &str) {
        let mut guard = self.session.lock().unwrap();
        let Some(session) = guard.as_mut() else {
            return;
        };
        if session.playback.as_ref().is_some_and(|p| p.room == room) {
            session.playback = None;
        }
        // A denied refresh can arrive before any events have loaded on reopen.
        if let Err(e) = session.voice_clocks.forget_room(room) {
            tracing::warn!("Clearing inaccessible room voice positions: {e}");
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
        self.audio_action(room, event, AudioFile::Joined(file), None)
    }

    pub fn seek_audio(
        &self,
        room: &str,
        event: &str,
        file: &Download,
        position: Duration,
    ) -> Result<()> {
        self.audio_action(room, event, AudioFile::Joined(file), Some(position))
    }

    pub fn preview_audio(
        &self,
        room: &str,
        event: &str,
        id: &str,
        position: Option<Duration>,
        was_playing: bool,
    ) -> Result<()> {
        self.audio_action(
            room,
            event,
            AudioFile::Preview { id, was_playing },
            position,
        )
    }

    fn audio_action(
        &self,
        room: &str,
        event: &str,
        source: AudioFile<'_>,
        position: Option<Duration>,
    ) -> Result<()> {
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut().context("sign in first")?;
        // Resolve the session-scoped handle under the same lock as playback.
        let preview_file;
        let (file, preview, was_playing) = match source {
            AudioFile::Joined(file) => (file, false, false),
            AudioFile::Preview { id, was_playing } => {
                preview_file = session
                    .downloads
                    .get(id)
                    .context("audio preview changed")?
                    .clone();
                (&preview_file, true, was_playing)
            }
        };
        ensure!(file.audio, "this message has no audio");
        let current = session
            .playback
            .as_ref()
            .filter(|p| p.matches(room, event, file));
        let start = if let Some(position) = position {
            if current.is_some_and(|p| p.sink.is_none() && p.error.is_none()) {
                return Ok(());
            }
            StartAt {
                // Clamp after decoding. The saved position can exceed the sender's duration.
                position,
                paused: current
                    .and_then(|p| p.sink.as_ref())
                    .map_or(!was_playing, |s| s.is_paused()),
                bytes: current.and_then(|p| p.bytes.clone()),
                preview,
            }
        } else if preview
            && let Some(current) = current
            && let Some(sink) = &current.sink
            && sink.is_paused()
        {
            // A readable event can outlive permission to download its media.
            // Reopen the recording before letting a paused preview emit sound.
            StartAt {
                position: current.offset + sink.get_pos(),
                preview,
                ..Default::default()
            }
        } else if let Some(current) = current.filter(|p| p.error.is_none()) {
            session.video = None;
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
        } else {
            StartAt {
                position: Duration::from_millis(session.voice_clocks.position(room, event, file)),
                preview,
                ..Default::default()
            }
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
        let preview = start.preview;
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
                    Err(e) => {
                        if preview && Self::access_denied(&e) {
                            current.offset = Duration::ZERO;
                            if let Err(e) = session.voice_clocks.save(current, true) {
                                tracing::warn!("Clearing inaccessible voice position: {e}");
                            }
                        }
                        current.error = Some(format!("{e:#}"));
                    }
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
        // A preview must still have download permission on seek and resume.
        let cache = !start.preview && matches!(source, MediaSource::Plain(_));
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
                current.bytes = (!start.preview).then_some(bytes);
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

#[cfg(test)]
mod tests {
    use super::*;

    fn voice_file() -> Result<Download> {
        Download::from_message(&serde_json::from_value(json!({
            "msgtype":"m.audio", "body":"Voice.ogg", "url":"mxc://example.org/original",
            "org.matrix.msc1767.audio":{"duration":9000}, "org.matrix.msc3245.voice":{}
        }))?)
        .context("missing voice fixture")
    }

    #[test]
    fn preview_resume_requires_the_same_recording_after_restart() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let room = "!gallery:example.org";
        let event = "$voice";
        let mut file = voice_file()?;
        let mut clocks = VoiceClocks::load(dir.path());
        clocks.set(
            room,
            event,
            Some(VoicePosition::Recording {
                position_ms: 5000,
                source: source_hash(&file),
            }),
        )?;
        assert!(!std::fs::read_to_string(&clocks.file)?.contains("mxc://"));
        let mut clocks = VoiceClocks::load(dir.path());
        file.duration_ms = Some(3000);
        clocks.check_preview(room, event, Some(&file))?;
        assert_eq!(clocks.position(room, event, &file), 5000);
        file.source = MediaSource::Plain("mxc://example.org/replacement".into());
        assert_eq!(clocks.position(room, event, &file), 0);
        clocks.check_preview(room, event, Some(&file))?;
        assert!(VoiceClocks::load(dir.path()).get(room, event).is_none());
        Ok(())
    }

    #[test]
    fn preview_drops_unverifiable_progress_only_for_the_affected_event() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let room = "!gallery:example.org";
        let file = voice_file()?;
        let mut clocks = VoiceClocks::load(dir.path());
        clocks.set(room, "$legacy", Some(VoicePosition::Legacy(4000)))?;
        let saved = VoicePosition::Recording {
            position_ms: 5000,
            source: source_hash(&file),
        };
        clocks.set(room, "$hidden", Some(saved.clone()))?;
        clocks.set(room, "$other", Some(saved))?;
        let mut clocks = VoiceClocks::load(dir.path());
        assert_eq!(clocks.position(room, "$legacy", &file), 4000);
        clocks.check_preview(room, "$legacy", Some(&file))?;
        clocks.check_preview(room, "$hidden", None)?;
        let mut clocks = VoiceClocks::load(dir.path());
        assert!(clocks.get(room, "$legacy").is_none());
        assert!(clocks.get(room, "$hidden").is_none());
        assert_eq!(clocks.position(room, "$other", &file), 5000);
        clocks.set(
            "!other:example.org",
            "$voice",
            Some(VoicePosition::Legacy(2)),
        )?;
        clocks.forget_room(room)?;
        let clocks = VoiceClocks::load(dir.path());
        assert!(clocks.get(room, "$other").is_none());
        assert_eq!(clocks.position("!other:example.org", "$voice", &file), 2);
        Ok(())
    }
}

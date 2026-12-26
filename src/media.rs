use anyhow::{Result, ensure};
use gpui::{AssetSource, SharedString};
use matrix_sdk::{
    Client,
    attachment::BaseAudioInfo,
    media::{MediaFormat, MediaRequestParameters, MediaThumbnailSettings},
    ruma::{OwnedMxcUri, OwnedRoomId, RoomId, TransactionId, events::room::MediaSource},
};
use std::{
    borrow::Cow,
    collections::HashMap,
    io::Cursor,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

mod audio;
mod chat_export;
mod link_preview;
mod rotation;
pub use chat_export::ExportLocks;
mod video;
pub mod voice;

/// Picked and dropped files use the same upload limit.
pub fn read_chosen_file(path: &std::path::Path) -> Result<(String, Vec<u8>)> {
    use std::io::Read;
    ensure!(path.metadata()?.is_file(), "select a regular file");
    let name = path
        .file_name()
        .ok_or_else(|| anyhow::anyhow!("missing filename"))?
        .to_string_lossy()
        .into_owned();
    let mut bytes = Vec::new();
    std::fs::File::open(path)?
        .take(MEMORY_BUDGET as u64 + 1)
        .read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= MEMORY_BUDGET, "file exceeds 32 MiB");
    Ok((name, bytes))
}

#[derive(Clone, serde::Serialize)]
pub struct Download {
    pub name: String,
    pub audio: bool,
    pub video: bool,
    pub voice: bool,
    pub waveform: Vec<f64>,
    #[serde(rename = "durationMs")]
    pub duration_ms: Option<u64>,
    #[serde(skip)]
    source: MediaSource,
}

impl Download {
    pub fn same_source(&self, other: &Self) -> bool {
        // An encrypted attachment can change keys without changing its MXC URI.
        matches!((serde_json::to_value(&self.source), serde_json::to_value(&other.source)),
            (Ok(a), Ok(b)) if a == b)
    }

    pub fn from_message(
        message: &matrix_sdk::ruma::events::room::message::MessageType,
    ) -> Option<Self> {
        use matrix_sdk::ruma::events::room::message::MessageType::*;
        let (name, source) = match message {
            Image(c) => (c.filename(), &c.source),
            Audio(c) => (c.filename(), &c.source),
            Video(c) => (c.filename(), &c.source),
            File(c) => (c.filename(), &c.source),
            _ => return None,
        };
        let name = Self::safe_name(name);
        let mut waveform = Vec::new();
        let mut duration_ms = None;
        if let Audio(c) = message {
            duration_ms = c.info.as_ref().and_then(|i| i.duration)
                .or_else(|| c.audio.as_ref().map(|a| a.duration))
                .and_then(|d| d.as_millis().try_into().ok());
            if let Some(audio) = c.audio.as_ref().filter(|a| c.voice.is_some() && !a.waveform.is_empty()) {
                // Element's playback display has 39 bars. Keep the peak in each interval.
                let samples = &audio.waveform;
                waveform = (0..39).map(|index| {
                    let start = index * samples.len() / 39;
                    let end = ((index + 1) * samples.len() / 39).max(start + 1);
                    samples[start..end].iter().map(|s| u64::from(s.get())).max().unwrap_or(0) as f64 / 1024.
                }).collect();
            }
        }
        Some(Self {
            name,
            audio: matches!(message, Audio(_)),
            video: matches!(message, Video(_)),
            voice: matches!(message, Audio(c) if c.voice.is_some()),
            waveform,
            duration_ms,
            source: source.clone(),
        })
    }

    fn safe_name(name: &str) -> String {
        let name = name.rsplit(['/', '\\']).next().unwrap_or("").trim();
        let name = if name.is_empty()
            || name.starts_with('.')
            || name.len() > 240
            || name.contains(|c: char| c.is_control() || "<>:\"|?*".contains(c))
        {
            "attachment"
        } else {
            name
        };
        name.to_owned()
    }
}

/// Only sources registered by the SDK can be requested by mods. Neither the
/// encryption descriptor nor a path to the SDK's media cache crosses the JS API.
#[derive(Clone)]
pub struct Media {
    session: Arc<Mutex<Option<Session>>>,
    runtime: tokio::runtime::Handle,
    changed: async_channel::Sender<()>,
    permits: Arc<tokio::sync::Semaphore>,
    preview_permits: Arc<tokio::sync::Semaphore>,
    video_permits: Arc<tokio::sync::Semaphore>,
}

struct Session {
    id: String,
    client: Client,
    low_bandwidth: bool,
    by_source: HashMap<String, String>,
    images: HashMap<String, Entry>,
    downloads: HashMap<String, Download>,
    link_previews: link_preview::Cache,
    ready_bytes: usize,
    draft: Option<AvatarDraft>,
    attachments: HashMap<AttachmentTarget, Attachment>,
    voice_clocks: audio::VoiceClocks,
    playback: Option<audio::Playback>,
    video: Option<tokio::sync::oneshot::Sender<()>>,
}

struct AvatarDraft {
    id: String,
    png: Vec<u8>,
    // Upload and publication are separate requests. Only this room can
    // reuse its upload, and only while this selection is still current.
    uploaded: Option<(OwnedRoomId, OwnedMxcUri)>,
}

#[derive(Clone, PartialEq, Eq, Hash)]
pub struct AttachmentTarget {
    pub room: String,
    pub thread: Option<matrix_sdk::ruma::OwnedEventId>,
}

impl AttachmentTarget {
    pub fn is_open(&self, state: &crate::backend::State) -> bool {
        !self.room.is_empty()
            && self.room == state.selection.room
            && self.thread.as_ref().is_none_or(|id| {
                state
                    .conversation
                    .as_ref()
                    .is_some_and(|c| c.root == id.as_str())
            })
    }
    pub fn can_post(&self, state: &crate::backend::State) -> bool {
        self.is_open(state) && state.composer_available()
    }

    pub fn room(room: String) -> Self {
        Self { room, thread: None }
    }
}

pub struct Attachment {
    pub id: String,
    pub name: String,
    pub mime: mime::Mime,
    pub bytes: Arc<[u8]>,
    preview: Option<ImagePreview>,
    duration: Option<Duration>,
    voice: Option<BaseAudioInfo>,
}

struct ImagePreview {
    png: Vec<u8>,
    original: (u32, u32),
    dimensions: (u32, u32),
    video_duration: Option<Duration>,
}

impl Attachment {
    pub fn widget_image(bytes: &[u8]) -> Result<Self> {
        // Keep only decoded pixels from the widget and generate the preview off the UI thread.
        let png = thumbnail_png(bytes, 16384)?;
        let preview = image_preview(&png, 360)?;
        Ok(Self {
            id: TransactionId::new().to_string(),
            name: "Widget screenshot.png".into(),
            mime: mime::IMAGE_PNG,
            preview: Some(preview),
            bytes: png.into(),
            duration: None,
            voice: None,
        })
    }

    pub fn upload_config(&self) -> matrix_sdk_ui::timeline::AttachmentConfig {
        use matrix_sdk::attachment::{AttachmentInfo, BaseImageInfo, BaseVideoInfo, Thumbnail};
        let mut config = matrix_sdk_ui::timeline::AttachmentConfig::default();
        if let Some(info) = &self.voice {
            config.info = Some(AttachmentInfo::Voice(info.clone()));
        } else if self.mime.type_() == mime::AUDIO {
            config.info = Some(AttachmentInfo::Audio(BaseAudioInfo {
                duration: self.duration,
                size: self.bytes.len().try_into().ok(),
                waveform: None,
            }));
        }
        if let Some(preview) = &self.preview {
            let width = Some(preview.original.0.into());
            let height = Some(preview.original.1.into());
            let size = self.bytes.len().try_into().ok();
            let video = self.mime.type_() == mime::VIDEO;
            config.info = Some(if video {
                AttachmentInfo::Video(BaseVideoInfo {
                    width,
                    height,
                    size,
                    duration: preview.video_duration,
                    ..Default::default()
                })
            } else {
                AttachmentInfo::Image(BaseImageInfo {
                    width,
                    height,
                    size,
                    ..Default::default()
                })
            });
            if video || preview.dimensions != preview.original {
                config.thumbnail = Some(Thumbnail {
                    data: preview.png.clone(),
                    width: preview.dimensions.0.into(),
                    height: preview.dimensions.1.into(),
                    size: u32::try_from(preview.png.len())
                        .expect("bounded thumbnail")
                        .into(),
                    content_type: mime::IMAGE_PNG,
                });
            }
        }
        config
    }
}

struct Entry {
    request: MediaRequestParameters,
    preview: Preview,
    state: Load,
}

#[derive(Clone, Copy, Debug)]
enum Preview {
    Avatar(u32),
    Still(u32),
    Viewer,
    Gif,
}

enum Load {
    Available,
    Loading,
    Ready { bytes: Vec<u8>, dimensions: (u32, u32), used: Instant },
    Failed(Instant),
}

#[derive(Default, serde::Serialize)]
pub struct ViewerPicture {
    asset: Option<String>,
    dimensions: Option<(u32, u32)>,
    failed: bool,
}

const PREFIX: &str = "matrix-images/";
const MEMORY_BUDGET: usize = 32 * 1024 * 1024;

impl Media {
    pub fn new(runtime: tokio::runtime::Handle, changed: async_channel::Sender<()>) -> Self {
        Self {
            session: Default::default(),
            runtime,
            changed,
            permits: Arc::new(tokio::sync::Semaphore::new(4)),
            preview_permits: Arc::new(tokio::sync::Semaphore::new(4)),
            video_permits: Arc::new(tokio::sync::Semaphore::new(4)),
        }
    }

    pub fn attach(&self, account: &crate::session::Account) {
        *self.session.lock().unwrap() = Some(Session {
            id: TransactionId::new().to_string(),
            client: account.client.clone(),
            low_bandwidth: false,
            by_source: Default::default(),
            images: Default::default(),
            downloads: Default::default(),
            link_previews: Default::default(),
            ready_bytes: 0,
            draft: None,
            attachments: HashMap::new(),
            voice_clocks: audio::VoiceClocks::load(&account.directory),
            playback: None,
            video: None,
        });
    }

    pub fn clear(&self) {
        *self.session.lock().unwrap() = None;
    }

    pub fn session_id(&self) -> Option<String> {
        self.session.lock().unwrap().as_ref().map(|s| s.id.clone())
    }
    fn session_client(&self, id: &str) -> Result<Client> {
        self.session.lock().unwrap().as_ref().filter(|s| s.id == id)
            .map(|s| s.client.clone()).ok_or_else(|| anyhow::anyhow!("account changed"))
    }

    fn save_file(&self, session: &str, path: &std::path::Path,
                 write: impl FnOnce(&mut std::fs::File) -> Result<()>) -> Result<()> {
        let parent = path.parent().ok_or_else(|| anyhow::anyhow!("missing destination folder"))?;
        let mut temp = tempfile::NamedTempFile::new_in(parent)?;
        write(temp.as_file_mut())?;
        let current = self.session.lock().unwrap();
        ensure!(current.as_ref().is_some_and(|s| s.id == session), "account changed");
        temp.persist(path)?;
        Ok(())
    }
    pub fn has_staged_attachments(&self) -> bool {
        self.session.lock().unwrap().as_ref().is_some_and(|s| !s.attachments.is_empty())
    }

    pub async fn save_download(
        &self,
        session: String,
        file: Download,
        path: std::path::PathBuf,
    ) -> Result<()> {
        self.save_download_with_cache(session, file, path, true).await
    }

    pub async fn save_download_with_cache(
        &self,
        session: String,
        file: Download,
        path: std::path::PathBuf,
        allow_cache: bool,
    ) -> Result<()> {
        let client = self.session_client(&session)?;
        let media = self.clone();
        self.runtime
            .spawn(async move {
                let use_cache = allow_cache && matches!(&file.source, MediaSource::Plain(_));
                let request = MediaRequestParameters {
                    source: file.source,
                    format: MediaFormat::File,
                };
                let bytes = client
                    .media()
                    .get_media_content(&request, use_cache)
                    .await?;
                tokio::task::spawn_blocking(move || {
                    use std::io::Write;
                    media.save_file(&session, &path, |f| Ok(f.write_all(&bytes)?))
                })
                .await?
            })
            .await?
    }

    pub fn prepare_avatar(&self, session: &str, bytes: &[u8]) -> Result<String> {
        let png = thumbnail_png(bytes, 512)?;
        let mut guard = self.session.lock().unwrap();
        let s = guard
            .as_mut()
            .filter(|s| s.id == session)
            .ok_or_else(|| anyhow::anyhow!("account changed"))?;
        let id = TransactionId::new().to_string();
        s.draft = Some(AvatarDraft { id: id.clone(), png, uploaded: None });
        Ok(id)
    }

    pub fn prepare_attachment(
        &self,
        state: &std::sync::RwLock<crate::backend::State>,
        session: &str,
        target: AttachmentTarget,
        name: String,
        bytes: Vec<u8>,
    ) -> Result<String> {
        ensure!(bytes.len() <= MEMORY_BUDGET, "file exceeds 32 MiB");
        let mime = mime_guess::from_path(&name).first_or_octet_stream();
        let preview = if mime.type_() == mime::IMAGE {
            image_preview(&bytes, 360).ok()
        } else if mime.type_() == mime::VIDEO {
            video::poster(&bytes).ok()
        } else {
            None
        };
        let bytes: Arc<[u8]> = bytes.into();
        let duration = if mime.type_() == mime::AUDIO { audio::duration(bytes.clone()) } else { None };
        // Decoding a poster or audio file may outlive the writable composer.
        let state = state.read().unwrap();
        ensure!(target.can_post(&state), "composer is no longer available");
        self.stage(
            session,
            target,
            true,
            Attachment {
                id: TransactionId::new().to_string(),
                name,
                mime,
                preview,
                bytes,
                duration,
                voice: None,
            },
        )
    }

    pub fn stage_widget_image(&self, session: &str, room: String, file: Attachment) -> Result<()> {
        self.stage(session, AttachmentTarget::room(room), false, file)?;
        Ok(())
    }

    pub fn prepare_voice(
        &self,
        session: &str,
        target: AttachmentTarget,
        clip: &voice::Clip,
    ) -> Result<String> {
        self.stage(
            session,
            target,
            false,
            Attachment {
                id: TransactionId::new().to_string(),
                name: "Voice message.ogg".into(),
                mime: "audio/ogg".parse().unwrap(),
                preview: None,
                bytes: clip.bytes.clone(),
                duration: clip.info.duration,
                voice: Some(clip.info.clone()),
            },
        )
    }

    fn stage(&self, session: &str, target: AttachmentTarget, replace: bool, file: Attachment) -> Result<String> {
        let mut guard = self.session.lock().unwrap();
        let s = guard
            .as_mut()
            .filter(|s| s.id == session)
            .ok_or_else(|| anyhow::anyhow!("account changed"))?;
        let other_bytes: usize = s
            .attachments
            .iter()
            .filter(|(key, _)| **key != target)
            .map(|(_, file)| file.bytes.len() + file.preview.as_ref().map_or(0, |p| p.png.len()))
            .sum();
        ensure!(
            other_bytes + file.bytes.len() + file.preview.as_ref().map_or(0, |p| p.png.len())
                <= MEMORY_BUDGET,
            "send or discard another draft attachment first"
        );
        ensure!(
            replace || !s.attachments.contains_key(&target),
            "send or remove the existing attachment first"
        );
        let id = file.id.clone();
        s.attachments.insert(target, file);
        let _ = self.changed.try_send(());
        Ok(id)
    }

    pub fn attachment<T>(
        &self,
        target: &AttachmentTarget,
        read: impl FnOnce(&Attachment) -> T,
    ) -> Option<T> {
        self.session
            .lock()
            .unwrap()
            .as_ref()?
            .attachments
            .get(target)
            .map(read)
    }

    pub fn discard_attachment(&self, target: &AttachmentTarget, id: &str) {
        if let Some(s) = self.session.lock().unwrap().as_mut()
            && s.attachments.get(target).is_some_and(|file| file.id == id)
        {
            s.attachments.remove(target);
            let _ = self.changed.try_send(());
        }
    }

    pub fn avatar_draft(&self, id: &str) -> Result<Vec<u8>> {
        self.session
            .lock()
            .unwrap()
            .as_ref()
            .and_then(|s| s.draft.as_ref())
            .filter(|draft| draft.id == id)
            .map(|draft| draft.png.clone())
            .ok_or_else(|| anyhow::anyhow!("choose an image first"))
    }

    pub fn room_avatar_upload(&self, room: &RoomId) -> Option<(String, OwnedMxcUri)> {
        let guard = self.session.lock().unwrap();
        let draft = guard.as_ref()?.draft.as_ref()?;
        let (target, uri) = draft.uploaded.as_ref()?;
        (target == room).then(|| (draft.id.clone(), uri.clone()))
    }

    pub fn remember_room_avatar(&self, id: &str, room: &RoomId, uri: &OwnedMxcUri) -> Result<()> {
        let mut guard = self.session.lock().unwrap();
        let draft = guard.as_mut().and_then(|s| s.draft.as_mut())
            .filter(|draft| draft.id == id)
            .ok_or_else(|| anyhow::anyhow!("picture selection changed"))?;
        draft.uploaded = Some((room.to_owned(), uri.clone()));
        Ok(())
    }

    pub fn avatar(&self, uri: Option<OwnedMxcUri>) -> Option<String> {
        self.session
            .lock()
            .unwrap()
            .as_mut()?
            .register(MediaSource::Plain(uri?), Preview::Avatar(64))
    }

    pub fn avatar_thumbnail(&self, id: &str, edge: u32) -> Option<String> {
        let variant = {
            let mut guard = self.session.lock().unwrap();
            let session = guard.as_mut()?;
            let source = session.images.get(id)?.request.source.clone();
            session.register(source, Preview::Avatar(edge))?
        };
        self.thumbnail(&variant)
    }

    pub fn register(&self, source: MediaSource, edge: u32) -> Option<String> {
        self.session
            .lock()
            .unwrap()
            .as_mut()?
            .register(source, Preview::Still(edge))
    }

    pub fn image_download(&self, id: &str, label: &str) -> Option<Download> {
        let guard = self.session.lock().unwrap();
        let entry = guard.as_ref()?.images.get(id)?;
        Some(Download {
            name: Download::safe_name(label), audio: false, video: false, voice: false, waveform: Vec::new(), duration_ms: None,
            source: entry.request.source.clone(),
        })
    }

    pub fn register_download(&self, file: Download) -> Option<String> {
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut()?;
        let key = format!("download:{}:{}", serde_json::to_string(&file).ok()?, serde_json::to_string(&file.source).ok()?);
        if let Some(id) = session.by_source.get(&key) { return Some(id.clone()); }
        let id = TransactionId::new().to_string();
        session.downloads.insert(id.clone(), file);
        session.by_source.insert(key, id.clone());
        Some(id)
    }

    pub fn registered_download(&self, id: &str) -> Option<Download> {
        self.session.lock().unwrap().as_ref()?.downloads.get(id).cloned()
    }

    pub fn register_gif(&self, source: MediaSource) -> Option<String> {
        self.session.lock().unwrap().as_mut()?.register(source, Preview::Gif)
    }

    /// Fetch the original for the viewer; bound its display copy independently of the download.
    pub fn viewer_image(&self, id: &str, animation: Option<&str>, turns: u8) -> Option<ViewerPicture> {
        if let Some(id) = animation
            && let Some(asset) = self.thumbnail(id)
        {
            return self.viewer_picture(id, Some(asset), turns);
        }
        let variant = {
            let mut guard = self.session.lock().unwrap();
            let session = guard.as_mut()?;
            let source = session.images.get(id)?.request.source.clone();
            session.register(source, Preview::Viewer)?
        };
        let asset = self.thumbnail(&variant);
        self.viewer_picture(&variant, asset, turns)
    }

    fn viewer_picture(&self, id: &str, asset: Option<String>, turns: u8) -> Option<ViewerPicture> {
        let session = self.session.lock().unwrap();
        let entry = session.as_ref()?.images.get(id)?;
        Some(match entry.state {
            Load::Ready { dimensions: (w, h), .. } => {
                let dimensions = if turns % 2 == 1 { (h, w) } else { (w, h) };
                let asset = asset.map(|path| if turns == 0 { path } else {
                    format!("{PREFIX}{turns}/{}", path.trim_start_matches(PREFIX))
                });
                ViewerPicture { asset, dimensions: Some(dimensions), failed: false }
            }
            Load::Failed(_) => ViewerPicture { failed: true, ..Default::default() },
            _ => ViewerPicture::default(),
        })
    }
}

impl Session {
    fn register(&mut self, source: MediaSource, preview: Preview) -> Option<String> {
        // Include the entire encryption descriptor in the identity: two events
        // referring to the same MXC URI need not carry the same decryption key.
        let key = format!("{preview:?}:{}", serde_json::to_string(&source).ok()?);
        if let Some(id) = self.by_source.get(&key) {
            return Some(id.clone());
        }
        let id = TransactionId::new().to_string();
        let format = match (&source, preview) {
            (MediaSource::Encrypted(_), _) | (_, Preview::Gif | Preview::Viewer) => MediaFormat::File,
            (_, Preview::Avatar(edge)) => MediaFormat::Thumbnail(MediaThumbnailSettings::with_method(
                matrix_sdk::ruma::api::client::media::get_content_thumbnail::v3::Method::Crop,
                edge.into(),
                edge.into(),
            )),
            (_, Preview::Still(edge)) => MediaFormat::Thumbnail(MediaThumbnailSettings::new(edge.into(), edge.into())),
        };
        self.images.insert(
            id.clone(),
            Entry {
                request: MediaRequestParameters { source, format },
                preview,
                state: Load::Available,
            },
        );
        self.by_source.insert(key, id.clone());
        Some(id)
    }
}

impl Media {
    pub fn set_low_bandwidth(&self, low: bool) {
        if let Some(session) = self.session.lock().unwrap().as_mut() {
            session.low_bandwidth = low;
        }
    }

    pub fn thumbnail(&self, id: &str) -> Option<String> {
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut()?;
        if session.local_preview(id).is_some() {
            return Some(format!("{PREFIX}{id}.png"));
        }
        let entry = session.images.get_mut(id)?;
        if session.low_bandwidth && matches!(entry.preview, Preview::Avatar(_)) {
            return None;
        }
        match &mut entry.state {
            Load::Ready { used, .. } => {
                *used = Instant::now();
                let extension = if matches!(entry.preview, Preview::Gif) { "gif" } else { "png" };
                return Some(format!("{PREFIX}{id}.{extension}"));
            }
            Load::Loading => return None,
            Load::Failed(at) if at.elapsed() < Duration::from_secs(60) => return None,
            _ => {}
        }
        entry.state = Load::Loading;
        let (request, preview) = (entry.request.clone(), entry.preview);
        let client = session.client.clone();
        let id = id.to_owned();
        let media = self.clone();
        self.runtime.spawn(async move {
            let _permit = media.permits.acquire().await.expect("media queue is open");
            {
                let mut guard = media.session.lock().unwrap();
                let Some(session) = guard.as_mut() else { return };
                let Some(entry) = session.images.get_mut(&id) else { return };
                if session.low_bandwidth && matches!(preview, Preview::Avatar(_)) {
                    entry.state = Load::Available;
                    return;
                }
            }
            let result = async {
                // SDK caches decrypted content by MXC. Files with different
                // encryption descriptors must each pass SDK integrity checks.
                let cache = matches!(request.source, MediaSource::Plain(_));
                let bytes = client.media().get_media_content(&request, cache).await?;
                tokio::task::spawn_blocking(move || match preview {
                    Preview::Gif => checked_gif(bytes),
                    Preview::Viewer => display_png(&bytes, 2048),
                    Preview::Avatar(edge) | Preview::Still(edge) => display_png(&bytes, edge),
                }).await?
            }
            .await;
            if let Some(s) = media.session.lock().unwrap().as_mut()
                && let Some(entry) = s.images.get_mut(&id)
            {
                entry.state = if let Ok((bytes, dimensions)) = result {
                    s.ready_bytes += bytes.len();
                    Load::Ready {
                        bytes,
                        dimensions,
                        used: Instant::now(),
                    }
                } else {
                    Load::Failed(Instant::now())
                };
                while s.ready_bytes > MEMORY_BUDGET {
                    let oldest = s
                        .images
                        .values_mut()
                        .filter(|e| matches!(e.state, Load::Ready { .. }))
                        .min_by_key(|e| match &e.state {
                            Load::Ready { used, .. } => *used,
                            _ => unreachable!(),
                        })
                        .expect("nonempty image cache");
                    if let Load::Ready { bytes, .. } =
                        std::mem::replace(&mut oldest.state, Load::Available)
                    {
                        s.ready_bytes -= bytes.len();
                    }
                }
                let _ = media.changed.try_send(());
            }
        });
        None
    }
}

impl Session {
    fn local_preview(&self, id: &str) -> Option<&Vec<u8>> {
        if let Some(draft) = self.draft.as_ref().filter(|draft| draft.id == id) {
            return Some(&draft.png);
        }
        self.attachments
            .values()
            .find(|file| file.id == id)?
            .preview
            .as_ref()
            .map(|p| &p.png)
    }
}

pub fn thumbnail_png(bytes: &[u8], edge: u32) -> Result<Vec<u8>> {
    Ok(image_preview(bytes, edge)?.png)
}

fn display_png(bytes: &[u8], edge: u32) -> Result<(Vec<u8>, (u32, u32))> {
    let preview = image_preview(bytes, edge)?;
    Ok((preview.png, preview.original))
}

/// GPUI keeps one full RGBA canvas per frame. Count them without allocating
/// their pixels; the ordinary still preview remains usable above the budget.
fn checked_gif(bytes: Vec<u8>) -> Result<(Vec<u8>, (u32, u32))> {
    ensure!(bytes.len() <= MEMORY_BUDGET, "GIF exceeds the media budget");
    let mut options = gif::DecodeOptions::new();
    options.skip_frame_decoding(true);
    options.check_frame_consistency(true);
    let mut reader = options.read_info(bytes.as_slice())?;
    let dimensions = (u32::from(reader.width()), u32::from(reader.height()));
    let pixels = u64::from(dimensions.0) * u64::from(dimensions.1);
    ensure!(pixels > 0, "empty GIF canvas");
    let mut frames = 0;
    while reader.read_next_frame()?.is_some() {
        frames += 1;
        ensure!(
            frames <= 1024 && frames * pixels * 4 <= MEMORY_BUDGET as u64,
            "GIF exceeds the decoded frame budget"
        );
    }
    ensure!(frames > 0, "empty GIF");
    Ok((bytes, dimensions))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gif_budget_counts_full_canvases_for_partial_frames() -> Result<()> {
        let gif = |count| -> Result<Vec<u8>> {
            let mut bytes = Vec::new();
            let mut encoder = gif::Encoder::new(&mut bytes, 2048, 2048, &[0, 0, 0, 255, 255, 255])?;
            for _ in 0..count {
                encoder.write_frame(&gif::Frame {
                    width: 1,
                    height: 1,
                    buffer: Cow::Borrowed(&[1]),
                    ..Default::default()
                })?;
            }
            drop(encoder);
            Ok(bytes)
        };
        assert!(checked_gif(gif(2)?).is_ok());
        assert!(checked_gif(gif(3)?).is_err());
        Ok(())
    }
}

fn image_preview(bytes: &[u8], edge: u32) -> Result<ImagePreview> {
    ensure!(bytes.len() <= 32 * 1024 * 1024, "image is too large");
    let mut reader = image::ImageReader::new(Cursor::new(bytes)).with_guessed_format()?;
    let mut limits = image::Limits::default();
    limits.max_alloc = Some(96 * 1024 * 1024);
    limits.max_image_width = Some(16384);
    limits.max_image_height = Some(16384);
    reader.limits(limits);
    let img = reader.decode()?;
    let original = (img.width(), img.height());
    let img = if original.0 > edge || original.1 > edge {
        img.thumbnail(edge, edge)
    } else {
        img
    };
    let dimensions = (img.width(), img.height());
    let mut png = Cursor::new(Vec::new());
    img.write_to(&mut png, image::ImageFormat::Png)?;
    Ok(ImagePreview {
        png: png.into_inner(),
        original,
        dimensions,
        video_duration: None,
    })
}

pub struct Assets {
    pub app: herdr_shell::AppAssets,
    pub media: Media,
}

impl AssetSource for Assets {
    fn load(&self, path: &str) -> Result<Option<Cow<'static, [u8]>>> {
        let Some(name) = path.strip_prefix(PREFIX) else {
            return self.app.load(path);
        };
        let (turns, name) = match name.split_once('/') {
            None => (0, name),
            Some(("1", name)) => (1, name),
            Some(("2", name)) => (2, name),
            Some(("3", name)) => (3, name),
            _ => return Ok(None),
        };
        let Some(id) = name.strip_suffix(".png").or_else(|| name.strip_suffix(".gif")) else {
            return Ok(None);
        };
        let (bytes, preview) = {
            let guard = self.media.session.lock().unwrap();
            let Some(session) = guard.as_ref() else { return Ok(None) };
            if turns == 0 && let Some(bytes) = session.local_preview(id) {
                return Ok(Some(Cow::Owned(bytes.clone())));
            }
            let Some(Entry { state: Load::Ready { bytes, .. }, preview, .. }) = session.images.get(id) else { return Ok(None) };
            (bytes.clone(), *preview)
        };
        let bytes = match (turns, preview) {
            (0, _) => bytes,
            (_, Preview::Gif) => rotation::gif(&bytes, turns)?,
            (_, Preview::Viewer) => rotation::png(&bytes, turns)?,
            _ => return Ok(None),
        };
        Ok(Some(Cow::Owned(bytes)))
    }

    fn list(&self, path: &str) -> Result<Vec<SharedString>> {
        self.app.list(path)
    }
    fn image_resource(&self, resource: &gpui::Resource) -> gpui::Resource {
        self.app.image_resource(resource)
    }
}

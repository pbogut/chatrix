use anyhow::{Result, ensure};
use gpui::{AssetSource, SharedString};
use matrix_sdk::{
    Client,
    media::{MediaFormat, MediaRequestParameters, MediaThumbnailSettings},
    ruma::{OwnedMxcUri, TransactionId, events::room::MediaSource},
};
use std::{
    borrow::Cow,
    collections::HashMap,
    io::Cursor,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

/// Only sources registered by the SDK can be requested by mods. Neither the
/// encryption descriptor nor a path to the SDK's media cache crosses the JS API.
#[derive(Clone)]
pub struct Media {
    session: Arc<Mutex<Option<Session>>>,
    runtime: tokio::runtime::Handle,
    changed: async_channel::Sender<()>,
    permits: Arc<tokio::sync::Semaphore>,
}

struct Session {
    client: Client,
    by_source: HashMap<String, String>,
    images: HashMap<String, Entry>,
    ready_bytes: usize,
    draft: Option<(String, Vec<u8>)>,
}

struct Entry {
    request: MediaRequestParameters,
    edge: u32,
    state: Load,
}

enum Load {
    Available,
    Loading,
    Ready { png: Vec<u8>, used: Instant },
    Failed(Instant),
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
        }
    }

    pub fn attach(&self, client: Client) {
        *self.session.lock().unwrap() = Some(Session {
            client,
            by_source: Default::default(),
            images: Default::default(),
            ready_bytes: 0,
            draft: None,
        });
    }

    pub fn clear(&self) {
        *self.session.lock().unwrap() = None;
    }

    pub fn prepare_avatar(&self, device: &str, bytes: &[u8]) -> Result<String> {
        let png = thumbnail_png(bytes, 512)?;
        let mut guard = self.session.lock().unwrap();
        let s = guard
            .as_mut()
            .filter(|s| s.client.device_id().is_some_and(|d| d.as_str() == device))
            .ok_or_else(|| anyhow::anyhow!("account changed"))?;
        let id = TransactionId::new().to_string();
        s.draft = Some((id.clone(), png));
        Ok(id)
    }

    pub fn avatar_draft(&self, id: &str) -> Result<Vec<u8>> {
        self.session
            .lock()
            .unwrap()
            .as_ref()
            .and_then(|s| s.draft.as_ref())
            .filter(|(key, _)| key == id)
            .map(|(_, bytes)| bytes.clone())
            .ok_or_else(|| anyhow::anyhow!("choose an image first"))
    }

    pub fn avatar(&self, uri: Option<OwnedMxcUri>) -> Option<String> {
        self.register(MediaSource::Plain(uri?), 64)
    }

    pub fn register(&self, source: MediaSource, edge: u32) -> Option<String> {
        // Include the entire encryption descriptor in the identity: two events
        // referring to the same MXC URI need not carry the same decryption key.
        let key = format!("{edge}:{}", serde_json::to_string(&source).ok()?);
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut()?;
        if let Some(id) = session.by_source.get(&key) {
            return Some(id.clone());
        }
        let id = TransactionId::new().to_string();
        let format = match &source {
            MediaSource::Encrypted(_) => MediaFormat::File,
            _ => MediaFormat::Thumbnail(MediaThumbnailSettings::new(edge.into(), edge.into())),
        };
        session.images.insert(
            id.clone(),
            Entry {
                request: MediaRequestParameters { source, format },
                edge,
                state: Load::Available,
            },
        );
        session.by_source.insert(key, id.clone());
        Some(id)
    }

    pub fn thumbnail(&self, id: &str) -> Option<String> {
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut()?;
        if session.draft.as_ref().is_some_and(|(key, _)| key == id) {
            return Some(format!("{PREFIX}{id}.png"));
        }
        let entry = session.images.get_mut(id)?;
        match &mut entry.state {
            Load::Ready { used, .. } => {
                *used = Instant::now();
                return Some(format!("{PREFIX}{id}.png"));
            }
            Load::Loading => return None,
            Load::Failed(at) if at.elapsed() < Duration::from_secs(60) => return None,
            _ => {}
        }
        entry.state = Load::Loading;
        let (request, edge) = (entry.request.clone(), entry.edge);
        let client = session.client.clone();
        let id = id.to_owned();
        let media = self.clone();
        self.runtime.spawn(async move {
            let _permit = media.permits.acquire().await.expect("media queue is open");
            if media
                .session
                .lock()
                .unwrap()
                .as_ref()
                .is_none_or(|s| !s.images.contains_key(&id))
            {
                return;
            }
            let result: Result<Vec<u8>> = async {
                // SDK caches decrypted content by MXC. Files with different
                // encryption descriptors must each pass SDK integrity checks.
                let cache = matches!(request.source, MediaSource::Plain(_));
                let bytes = client.media().get_media_content(&request, cache).await?;
                tokio::task::spawn_blocking(move || thumbnail_png(&bytes, edge)).await?
            }
            .await;
            if let Some(s) = media.session.lock().unwrap().as_mut()
                && let Some(entry) = s.images.get_mut(&id)
            {
                entry.state = if let Ok(png) = result {
                    s.ready_bytes += png.len();
                    Load::Ready {
                        png,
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
                    if let Load::Ready { png, .. } =
                        std::mem::replace(&mut oldest.state, Load::Available)
                    {
                        s.ready_bytes -= png.len();
                    }
                }
                let _ = media.changed.try_send(());
            }
        });
        None
    }
}

pub fn thumbnail_png(bytes: &[u8], edge: u32) -> Result<Vec<u8>> {
    ensure!(bytes.len() <= 32 * 1024 * 1024, "image is too large");
    let mut reader = image::ImageReader::new(Cursor::new(bytes)).with_guessed_format()?;
    let mut limits = image::Limits::default();
    limits.max_alloc = Some(96 * 1024 * 1024);
    limits.max_image_width = Some(16384);
    limits.max_image_height = Some(16384);
    reader.limits(limits);
    let img = reader.decode()?;
    let mut png = Cursor::new(Vec::new());
    img.thumbnail(edge, edge)
        .write_to(&mut png, image::ImageFormat::Png)?;
    Ok(png.into_inner())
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
        let Some(id) = name.strip_suffix(".png") else {
            return Ok(None);
        };
        let guard = self.media.session.lock().unwrap();
        if let Some((_, png)) = guard
            .as_ref()
            .and_then(|s| s.draft.as_ref())
            .filter(|(key, _)| key == id)
        {
            return Ok(Some(Cow::Owned(png.clone())));
        }
        Ok(guard
            .as_ref()
            .and_then(|s| s.images.get(id))
            .and_then(|e| match &e.state {
                Load::Ready { png, .. } => Some(Cow::Owned(png.clone())),
                _ => None,
            }))
    }

    fn list(&self, path: &str) -> Result<Vec<SharedString>> {
        self.app.list(path)
    }
    fn image_resource(&self, resource: &gpui::Resource) -> gpui::Resource {
        self.app.image_resource(resource)
    }
}

use crate::media::Download;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    media::{MediaFormat, MediaRequestParameters},
    ruma::events::room::MediaSource,
};
use matrix_sdk_ui::timeline::TimelineItem;
use std::{collections::BTreeMap, fs::File, io, path::Path, sync::Arc};
use tokio::sync::watch;
use zip::{ZipWriter, write::SimpleFileOptions};

pub(super) struct Files {
    directory: tempfile::TempDir,
    pub paths: BTreeMap<String, String>,
    pub omitted: usize,
}

impl Files {
    pub async fn fetch(
        room: &Room,
        items: &[Arc<TimelineItem>],
        directory: &Path,
        mut remaining: u64,
        cancel: &watch::Receiver<()>,
        progress: &impl Fn(String),
    ) -> Result<Self> {
        let mut staging = tempfile::Builder::new();
        staging.prefix(".chatrix-export-");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            staging.permissions(std::fs::Permissions::from_mode(0o700));
        }
        let directory = staging.tempdir_in(directory)?;
        let mut files = Self {
            directory,
            paths: BTreeMap::new(),
            omitted: 0,
        };
        for item in items {
            ensure!(
                matches!(cancel.has_changed(), Ok(false)),
                "Export cancelled"
            );
            let Some(event) = item.as_event() else {
                continue;
            };
            let Some(id) = event.event_id() else { continue };
            let source = if let Some(sticker) = event.content().as_sticker() {
                let c = sticker.content();
                Some((
                    format!("{}.png", c.body),
                    c.source.clone().into(),
                    c.info.size.map(u64::from),
                ))
            } else {
                event.content().as_message().and_then(|m| {
                    let file = Download::from_message(m.msgtype())?;
                    let size = event
                        .latest_json()?
                        .get_field::<serde_json::Value>("content")
                        .ok()
                        .flatten()
                        .and_then(|c| c.pointer("/info/size").and_then(|size| size.as_u64()));
                    Some((file.name, file.source, size))
                })
            };
            let Some((name, source, size)) = source else {
                continue;
            };
            progress(format!("Collecting attachment {}", files.paths.len() + files.omitted + 1));
            if remaining == 0 || size.is_some_and(|s| s > remaining) {
                files.omitted += 1;
                continue;
            }
            let use_cache = matches!(source, MediaSource::Plain(_));
            let request = MediaRequestParameters {
                source,
                format: MediaFormat::File,
            };
            let bytes = room
                .client()
                .media()
                .get_media_content(&request, use_cache)
                .await;
            let Some(bytes) = bytes.ok().filter(|b| b.len() as u64 <= remaining) else {
                files.omitted += 1;
                continue;
            };
            remaining -= bytes.len() as u64;
            // The archive path is also a relative HTML link. Keep it one ASCII path component.
            let basename: String = name
                .chars()
                .take(180)
                .map(|c| {
                    if c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_') {
                        c
                    } else {
                        '_'
                    }
                })
                .collect();
            let name = format!("{}-{basename}", files.paths.len() + 1);
            tokio::fs::write(files.directory.path().join(&name), bytes).await?;
            files
                .paths
                .insert(id.to_string(), format!("attachments/{name}"));
        }
        Ok(files)
    }

    pub fn append(
        &self,
        zip: &mut ZipWriter<&mut File>,
        cancel: &watch::Receiver<()>,
    ) -> Result<()> {
        for path in self.paths.values() {
            ensure!(
                matches!(cancel.has_changed(), Ok(false)),
                "Export cancelled"
            );
            let file = Path::new(path)
                .file_name()
                .context("missing attachment name")?;
            zip.start_file(path, SimpleFileOptions::default())?;
            io::copy(&mut File::open(self.directory.path().join(file))?, zip)?;
        }
        Ok(())
    }
}

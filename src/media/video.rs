use super::{Download, Media, MediaFormat, MediaRequestParameters, MediaSource};
use anyhow::{Context, Result, ensure};
use std::io::{Seek, Write};
use std::process::Stdio;

impl Media {
    pub fn play_video(&self, file: &Download) -> Result<tokio::task::JoinHandle<Result<()>>> {
        ensure!(file.video, "this message has no video");
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut().context("sign in first")?;
        let client = session.client.clone();
        let source = file.source.clone();
        let (cancel, cancelled) = tokio::sync::oneshot::channel();
        session.video = Some(cancel);
        session.playback = None;
        let _ = self.changed.try_send(());
        Ok(self.runtime.spawn(async move {
            tokio::select! {
                biased;
                _ = cancelled => Ok(()),
                result = play(client, source) => result,
            }
        }))
    }
}

async fn play(client: matrix_sdk::Client, source: MediaSource) -> Result<()> {
    let cache = matches!(source, MediaSource::Plain(_));
    let request = MediaRequestParameters {
        source,
        format: MediaFormat::File,
    };
    let bytes = client.media().get_media_content(&request, cache).await?;
    // A seekable, anonymous file also plays MP4s with the index at the end.
    let input = tokio::task::spawn_blocking(move || -> std::io::Result<_> {
        let mut file = tempfile::tempfile()?;
        file.write_all(&bytes)?;
        file.rewind()?;
        Ok(file)
    })
    .await??;
    let status = tokio::process::Command::new("mpv")
        .args([
            "--no-config", "--no-terminal", "--no-load-scripts", "--no-ytdl",
            "--no-autoload-files", "--no-access-references", "--demuxer=lavf",
            "--demuxer-lavf-o=protocol_whitelist=fd",
            "--demuxer-lavf-o-append=format_whitelist=\"mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,ogg,mpeg,mpegts,asf,flv\"",
            "--title=Chatrix video", "fd://0",
        ])
        .stdin(input)
        .stdout(Stdio::null())
        .kill_on_drop(true)
        .status().await.context("open video player (mpv)")?;
    ensure!(status.success(), "could not play this video");
    Ok(())
}

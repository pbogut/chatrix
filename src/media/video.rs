use super::{Download, ImagePreview, Media, MediaFormat, MediaRequestParameters, MediaSource};
use anyhow::{Context, Result, ensure};
use std::io::{Seek, Write};
use std::process::Stdio;

const VIDEO_FORMATS: &str = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,ogg,mpeg,mpegts,asf,flv";

fn input_file(bytes: &[u8]) -> std::io::Result<std::fs::File> {
    // A seekable, anonymous file also handles MP4s with the index at the end.
    let mut file = tempfile::tempfile()?;
    file.write_all(bytes)?;
    file.rewind()?;
    Ok(file)
}

pub(super) fn poster(bytes: &[u8]) -> Result<ImagePreview> {
    use std::{io::Cursor, process::Command, time::Duration};
    let mut file = input_file(bytes)?;
    let input = [
        "-protocol_whitelist",
        "fd",
        "-format_whitelist",
        VIDEO_FORMATS,
        "-i",
        "fd:",
    ];
    let probe = Command::new("ffprobe")
        .args([
            "-v",
            "error",
            "-select_streams",
            "V:0",
            "-show_entries",
            "stream=width,height:stream_side_data=rotation:format=duration",
            "-of",
            "json",
        ])
        .args(input)
        .stdin(file.try_clone()?)
        .stderr(Stdio::null())
        .output()?;
    ensure!(probe.status.success(), "could not read video metadata");
    let metadata: serde_json::Value = serde_json::from_slice(&probe.stdout)?;
    let stream = &metadata["streams"][0];
    let mut width: u32 = serde_json::from_value(stream["width"].clone())?;
    let mut height: u32 = serde_json::from_value(stream["height"].clone())?;
    if stream["side_data_list"].as_array().is_some_and(|list| {
        list.iter().any(|side| {
            side["rotation"]
                .as_i64()
                .is_some_and(|r| r.rem_euclid(180) == 90)
        })
    }) {
        std::mem::swap(&mut width, &mut height);
    }
    let duration = metadata["format"]["duration"]
        .as_str()
        .and_then(|d| Duration::try_from_secs_f64(d.parse().ok()?).ok());
    file.rewind()?;
    let poster = Command::new("ffmpeg")
        .args(["-nostdin", "-v", "error", "-max_pixels", "33554432"])
        .args(input)
        .args([
            "-map",
            "0:V:0",
            "-frames:v",
            "1",
            "-vf",
            "scale=w='min(iw,360)':h='min(ih,360)':force_original_aspect_ratio=decrease",
            "-c:v",
            "png",
            "-f",
            "image2pipe",
            "pipe:1",
        ])
        .stdin(file)
        .stderr(Stdio::null())
        .output()?;
    ensure!(poster.status.success(), "could not decode video preview");
    let dimensions =
        image::ImageReader::with_format(Cursor::new(&poster.stdout), image::ImageFormat::Png)
            .into_dimensions()?;
    Ok(ImagePreview {
        png: poster.stdout,
        dimensions,
        original: (width, height),
        video_duration: duration,
    })
}
impl Media {
    pub fn muted_video_frames(
        &self,
        file: &Download,
        width: u32,
        height: u32,
    ) -> Option<async_channel::Receiver<image::Frame>> {
        let client = self.session.lock().unwrap().as_ref()?.client.clone();
        let source = file.source.clone();
        let permits = self.video_permits.clone();
        let (sender, receiver) = async_channel::bounded(1);
        self.runtime.spawn(async move {
            let play = async {
                let _permit = permits.acquire().await?;
                let input = video_file(client, source).await?;
                stream_frames(input, width, height, &sender).await
            };
            tokio::select! {
                biased;
                _ = sender.closed() => (),
                result = play => if let Err(error) = result { tracing::warn!("Decoding muted video: {error}"); },
            }
        });
        Some(receiver)
    }

    pub fn play_video(&self, file: &Download) -> Result<tokio::task::JoinHandle<Result<()>>> {
        ensure!(file.video, "this message has no video");
        let mut guard = self.session.lock().unwrap();
        let session = guard.as_mut().context("sign in first")?;
        let client = session.client.clone();
        let source = file.source.clone();
        let (cancel, cancelled) = tokio::sync::oneshot::channel();
        session.video = Some(cancel);
        session.stop_audio(false);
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

async fn video_file(client: matrix_sdk::Client, source: MediaSource) -> Result<std::fs::File> {
    let cache = matches!(source, MediaSource::Plain(_));
    let request = MediaRequestParameters {
        source,
        format: MediaFormat::File,
    };
    let bytes = client.media().get_media_content(&request, cache).await?;
    Ok(tokio::task::spawn_blocking(move || input_file(&bytes)).await??)
}

async fn stream_frames(
    input: std::fs::File,
    width: u32,
    height: u32,
    sender: &async_channel::Sender<image::Frame>,
) -> Result<()> {
    use tokio::io::AsyncReadExt;
    let scale = format!(
        "fps=15,scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    );
    let mut child = tokio::process::Command::new("ffmpeg")
        .args([
            "-nostdin",
            "-v",
            "error",
            "-max_pixels",
            "33554432",
            "-threads",
            "2",
            "-protocol_whitelist",
            "fd",
            "-format_whitelist",
            VIDEO_FORMATS,
            "-i",
            "fd:",
            "-map",
            "0:V:0",
            "-an",
            "-sn",
            "-dn",
            "-vf",
            &scale,
            "-threads",
            "1",
            "-pix_fmt",
            "bgra",
            "-f",
            "rawvideo",
            "pipe:1",
        ])
        .stdin(input)
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()?;
    let mut frames = child.stdout.take().context("missing video output")?;
    let mut ticks = tokio::time::interval(std::time::Duration::from_secs_f64(1. / 15.));
    ticks.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    loop {
        let mut pixels = vec![0; width as usize * height as usize * 4];
        match frames.read_exact(&mut pixels).await {
            Ok(_) => (),
            Err(error) if error.kind() == std::io::ErrorKind::UnexpectedEof => break,
            Err(error) => return Err(error.into()),
        }
        ticks.tick().await;
        let frame = image::RgbaImage::from_raw(width, height, pixels)
            .context("invalid frame dimensions")?;
        if sender.send(image::Frame::new(frame)).await.is_err() {
            return Ok(());
        }
    }
    ensure!(child.wait().await?.success(), "video decoder failed");
    Ok(())
}

async fn play(client: matrix_sdk::Client, source: MediaSource) -> Result<()> {
    let input = video_file(client, source).await?;
    let status = tokio::process::Command::new("mpv")
        .args([
            "--no-config",
            "--no-terminal",
            "--no-load-scripts",
            "--no-ytdl",
            "--no-autoload-files",
            "--no-access-references",
            "--demuxer=lavf",
            "--demuxer-lavf-o=protocol_whitelist=fd",
            &format!("--demuxer-lavf-o-append=format_whitelist=\"{VIDEO_FORMATS}\""),
            "--title=Chatrix video",
            "fd://0",
        ])
        .stdin(input)
        .stdout(Stdio::null())
        .kill_on_drop(true)
        .status()
        .await
        .context("open video player (mpv)")?;
    ensure!(status.success(), "could not play this video");
    Ok(())
}

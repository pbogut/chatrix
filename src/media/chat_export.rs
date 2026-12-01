use super::Media;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room, RoomState,
    ruma::{RoomId, UserId},
};
use matrix_sdk_ui::timeline::{EventTimelineItem, RoomExt, TimelineItem};
use serde_json::{Value, json};
use std::{
    collections::HashSet,
    io::{BufWriter, Write},
    path::PathBuf,
    sync::Arc,
};
use tokio::sync::watch;

mod attachments;
use attachments::Files;

#[derive(Clone, Copy, PartialEq, serde::Deserialize, serde::Serialize)]
pub enum ExportFormat {
    Html,
    #[serde(rename = "PlainText")]
    Text,
    Json,
}

#[derive(Clone, Copy, serde::Deserialize, serde::Serialize)]
pub enum RangeChoice {
    Timeline,
    LastNMessages,
    Beginning,
}

#[derive(Clone, Copy)]
pub enum ExportRange {
    Current,
    Last(usize),
    Beginning,
}

pub struct ExportOptions {
    pub format: ExportFormat,
    pub range: ExportRange,
    pub attachment_bytes: Option<u64>,
}

#[derive(Clone, Copy, Default, serde::Deserialize, serde::Serialize)]
#[serde(default, rename_all = "camelCase")]
pub struct ExportLocks {
    format: Option<ExportFormat>,
    range: Option<RangeChoice>,
    number_of_messages: Option<u32>,
    include_attachments: Option<bool>,
    size_mb: Option<u32>,
}

impl ExportLocks {
    pub fn options(
        self,
        format: ExportFormat,
        range: RangeChoice,
        count: &str,
        include: bool,
        size: &str,
    ) -> Result<ExportOptions> {
        let range = match self.range.unwrap_or(range) {
            RangeChoice::Timeline => ExportRange::Current,
            RangeChoice::Beginning => ExportRange::Beginning,
            RangeChoice::LastNMessages => {
                let count = self
                    .number_of_messages
                    .or_else(|| count.parse().ok())
                    .filter(|n| (1..=100_000_000).contains(n))
                    .context("Enter a message count between 1 and 100000000")?;
                ExportRange::Last(count as usize)
            }
        };
        let attachment_bytes = if self.include_attachments.unwrap_or(include) {
            let mb = self
                .size_mb
                .or_else(|| size.parse().ok())
                .filter(|n| (1..=2000).contains(n))
                .context("Enter an attachment limit between 1 and 2000 MB")?;
            Some(u64::from(mb) * 1024 * 1024)
        } else {
            None
        };
        Ok(ExportOptions {
            format: self.format.unwrap_or(format),
            range,
            attachment_bytes,
        })
    }
}

impl ExportFormat {
    pub fn extension(self) -> &'static str {
        match self {
            Self::Html => "html",
            Self::Text => "txt",
            Self::Json => "json",
        }
    }
}

fn effective_event(room: &RoomId, event: &EventTimelineItem) -> Result<Option<Value>> {
    let Some(raw) = event.original_json() else {
        return Ok(None);
    };
    let mut value: Value = raw.deserialize_as()?;
    if event.content().is_redacted() {
        value["content"] = json!({});
        if let Some(unsigned) = value.get_mut("unsigned").and_then(Value::as_object_mut) {
            unsigned.remove("m.relations");
        }
    } else if let Some(edit) = event.latest_edit_json()
        && let Some(content) = edit.get_field::<Value>("content")?
        && let Some(replacement) = content.get("m.new_content")
    {
        value["content"] = replacement.clone();
    }
    value["room_id"] = json!(room);
    Ok(Some(value))
}

fn escape(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

async fn member_name(room: &Room, id: &UserId) -> Result<String> {
    let member = room.get_member_no_sync(id).await?;
    Ok(member
        .as_ref()
        .and_then(|m| m.display_name())
        .unwrap_or(id.as_str())
        .to_owned())
}

async fn history(
    room: &Room,
    range: ExportRange,
    progress: &impl Fn(String),
) -> Result<Vec<Arc<TimelineItem>>> {
    // Room info exports the live timeline even when the chat is showing a search result.
    let client = room.client();
    let cache = client.event_cache().context("room history unavailable")?;
    let (room_cache, _handle) = cache.room(room.room_id()).await?;
    let (events, _subscriber) = room_cache.subscribe().await?;
    let limit = match range {
        ExportRange::Current => events.len(),
        ExportRange::Last(n) => n,
        ExportRange::Beginning => usize::MAX,
    };
    let mut ids: HashSet<_> = events
        .iter()
        .rev()
        .filter_map(|e| e.event_id())
        .take(limit)
        .map(ToOwned::to_owned)
        .collect();
    if !matches!(range, ExportRange::Current) {
        let pagination = room_cache.pagination();
        while ids.len() < limit {
            progress(format!("Loading room history: {} events found", ids.len()));
            let page = pagination
                .run_backwards_once((limit - ids.len()).min(100) as u16)
                .await?;
            for id in page.events.iter().filter_map(|e| e.event_id()) {
                ids.insert(id.to_owned());
                if ids.len() == limit {
                    break;
                }
            }
            if page.reached_start {
                break;
            }
        }
    }
    let items = room.timeline().await?.items().await;
    Ok(items
        .into_iter()
        .filter(|item| {
            item.as_event().is_some_and(|e| {
                e.original_json().is_some() && e.event_id().is_some_and(|id| ids.contains(id))
            })
        })
        .collect())
}

struct Transcript {
    room: Room,
    name: String,
    metadata: Value,
    items: Vec<Arc<TimelineItem>>,
}

impl Transcript {
    async fn read(room: Room, range: ExportRange, progress: &impl Fn(String)) -> Result<Self> {
        let items = history(&room, range, progress).await?;
        let name = room.display_name().await?.to_string();
        let creator = match room.create_content() {
            Some(content) => Some(member_name(&room, &content.creator).await?),
            None => None,
        };
        let metadata = json!({
            "room_name": name, "room_id": room.room_id(),
            "room_creator": creator, "topic": room.topic().unwrap_or_default(),
            "export_date": chrono::Local::now().to_rfc3339(),
            "exported_by": member_name(&room, room.own_user_id()).await?,
        });
        Ok(Self {
            room,
            name,
            metadata,
            items,
        })
    }

    fn write(
        self,
        destination: &mut dyn Write,
        format: ExportFormat,
        media: &Media,
        files: Option<&Files>,
        cancel: &watch::Receiver<()>,
    ) -> Result<()> {
        use matrix_sdk::ruma::html::{HtmlSanitizerMode, RemoveReplyFallback, sanitize_html};
        let Self {
            room,
            name,
            mut metadata,
            items,
        } = self;
        let mut out = BufWriter::new(destination);
        if format == ExportFormat::Html {
            writeln!(
                out,
                "<!doctype html><meta charset=\"utf-8\"><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
            )?;
            writeln!(
                out,
                "<title>{0}</title><style>body{{font:1rem system-ui;max-width:60rem;margin:2rem auto;padding:1rem}}article{{margin:1rem 0}}time{{color:#555}}.body{{white-space:pre-wrap}}</style><h1>{0}</h1>",
                escape(&name)
            )?;
        }
        let mut messages = Vec::new();
        for item in &items {
            ensure!(
                matches!(cancel.has_changed(), Ok(false)),
                "Export cancelled"
            );
            let Some(event) = item.as_event() else {
                continue;
            };
            if format == ExportFormat::Json {
                if let Some(value) = effective_event(room.room_id(), event)? {
                    messages.push(value);
                }
            } else {
                let row = crate::backend::row(item, media, room.own_user_id());
                let path = row.event_id.as_ref().and_then(|id| files?.paths.get(id));
                let sender = if row.name.is_empty() {
                    &row.sender
                } else {
                    &row.name
                };
                let time =
                    chrono::DateTime::from_timestamp_millis(u64::from(event.timestamp().0) as i64)
                        .map(|t| {
                            t.with_timezone(&chrono::Local)
                                .format("%Y-%m-%d %H:%M:%S %:z")
                                .to_string()
                        })
                        .unwrap_or_default();
                if format == ExportFormat::Text {
                    write!(out, "{time} - {sender}: {}", row.body)?;
                    if let Some(path) = path {
                        write!(out, " ({path})")?;
                    }
                    writeln!(out)?;
                } else {
                    let body = row.formatted_body.as_ref().map_or_else(
                        || escape(&row.body),
                        |html| {
                            sanitize_html(html, HtmlSanitizerMode::Strict, RemoveReplyFallback::Yes)
                        },
                    );
                    write!(
                        out,
                        "<article><time>{time}</time> <b>{}</b><div class=\"body\">{body}</div>",
                        escape(sender)
                    )?;
                    if let Some(path) = path {
                        write!(
                            out,
                            "<a download href=\"{}\">Download attachment</a>",
                            escape(path)
                        )?;
                    }
                    writeln!(out, "</article>")?;
                }
            }
        }
        if format == ExportFormat::Json {
            if let Some(files) = files {
                metadata["attachments"] = json!(files.paths);
            }
            metadata["messages"] = Value::Array(messages);
            serde_json::to_writer_pretty(&mut out, &metadata)?;
        }
        out.flush()?;
        ensure!(
            matches!(cancel.has_changed(), Ok(false)),
            "Export cancelled"
        );
        Ok(())
    }
}

impl Media {
    pub async fn export_room(
        &self,
        session: String,
        id: String,
        path: PathBuf,
        options: ExportOptions,
        cancel: watch::Receiver<()>,
        status: watch::Sender<String>,
    ) -> Result<Value> {
        let room = self
            .session_client(&session)?
            .get_room(&RoomId::parse(id)?)
            .filter(|room| room.state() == RoomState::Joined && !room.is_space())
            .context("choose a joined chat room")?;
        let media = self.clone();
        self.runtime.spawn(async move {
            let progress = |text| {
                status.send_replace(text);
                let _ = media.changed.try_send(());
            };
            let work = async {
                let transcript = Transcript::read(room, options.range, &progress).await?;
                let files = match options.attachment_bytes {
                    Some(limit) => Some(Files::fetch(&transcript.room, &transcript.items,
                        path.parent().context("missing export directory")?, limit, &cancel, &progress).await?),
                    None => None,
                };
                Ok::<_, anyhow::Error>((transcript, files))
            };
            let mut interrupted = cancel.clone();
            let (transcript, files) = tokio::select! {
                result = work => result?,
                _ = interrupted.changed() => anyhow::bail!("Export cancelled"),
            };
            progress(format!("Writing {} events to the transcript", transcript.items.len()));
            tokio::task::spawn_blocking(move || {
                let result = json!({"events":transcript.items.len(), "files":files.as_ref().map_or(0, |f| f.paths.len()),
                    "omitted":files.as_ref().map_or(0, |f| f.omitted)});
                media.save_file(&session, &path, |file| {
                    match files {
                        Some(files) => {
                            let mut zip = zip::ZipWriter::new(file);
                            files.append(&mut zip, &cancel)?;
                            zip.start_file(format!("export.{}", options.format.extension()), zip::write::SimpleFileOptions::default())?;
                            transcript.write(&mut zip, options.format, &media, Some(&files), &cancel)?;
                            zip.finish()?;
                        }
                        None => transcript.write(file, options.format, &media, None, &cancel)?,
                    }
                    ensure!(matches!(cancel.has_changed(), Ok(false)), "Export cancelled");
                    Ok(())
                })?;
                Ok(result)
            }).await?
        }).await?
    }
}

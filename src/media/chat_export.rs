use super::Media;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{Room, RoomState, ruma::{RoomId, UserId}};
use matrix_sdk_ui::timeline::{EventTimelineItem, RoomExt};
use serde_json::{Value, json};
use std::{collections::HashSet, io::{BufWriter, Write}, path::PathBuf};
use tokio::sync::watch;

#[derive(Clone, Copy, PartialEq, serde::Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ExportFormat {
    Html,
    Text,
    Json,
}

#[derive(Clone, Copy)]
pub enum ExportRange {
    Current,
    Last(usize),
    Beginning,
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
    let Some(raw) = event.original_json() else { return Ok(None) };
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
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

async fn member_name(room: &Room, id: &UserId) -> Result<String> {
    let member = room.get_member_no_sync(id).await?;
    Ok(member.as_ref().and_then(|m| m.display_name()).unwrap_or(id.as_str()).to_owned())
}

impl Media {
    pub async fn export_room(&self, session: String, id: String, path: PathBuf, format: ExportFormat,
                             range: ExportRange, mut cancel: watch::Receiver<()>) -> Result<usize> {
        let room = self.session_client(&session)?.get_room(&RoomId::parse(id)?)
            .filter(|room| room.state() == RoomState::Joined && !room.is_space())
            .context("choose a joined chat room")?;
        let media = self.clone();
        self.runtime.spawn(async move {
            // Room info exports the live timeline even when the chat is showing a search result.
            let history = async {
                let client = room.client();
                let cache = client.event_cache().context("room history unavailable")?;
                let (room_cache, _handle) = cache.room(room.room_id()).await?;
                let (events, _subscriber) = room_cache.subscribe().await?;
                let limit = match range {
                    ExportRange::Current => events.len(),
                    ExportRange::Last(n) => n,
                    ExportRange::Beginning => usize::MAX,
                };
                let mut ids: HashSet<_> = events.iter().rev().filter_map(|e| e.event_id()).take(limit).map(ToOwned::to_owned).collect();
                if !matches!(range, ExportRange::Current) {
                    let pagination = room_cache.pagination();
                    while ids.len() < limit {
                        let page = pagination.run_backwards_once((limit - ids.len()).min(100) as u16).await?;
                        for id in page.events.iter().filter_map(|e| e.event_id()) {
                            ids.insert(id.to_owned());
                            if ids.len() == limit { break; }
                        }
                        if page.reached_start { break; }
                    }
                }
                let items = room.timeline().await?.items().await;
                Ok::<_, anyhow::Error>((items, ids))
            };
            let (items, ids) = tokio::select! {
                result = history => result?,
                _ = cancel.changed() => anyhow::bail!("Export cancelled"),
            };
            let name = room.display_name().await?.to_string();
            let creator = match room.create_content() {
                Some(content) => Some(member_name(&room, &content.creator).await?),
                None => None,
            };
            let mut metadata = json!({
                "room_name": name, "room_id": room.room_id(),
                "room_creator": creator, "topic": room.topic().unwrap_or_default(),
                "export_date": chrono::Local::now().to_rfc3339(),
                "exported_by": member_name(&room, room.own_user_id()).await?,
            });
            tokio::task::spawn_blocking(move || {
                let mut count = 0;
                media.save_file(&session, &path, |file| {
                    use matrix_sdk::ruma::html::{HtmlSanitizerMode, RemoveReplyFallback, sanitize_html};
                    let mut out = BufWriter::new(file);
                    if format == ExportFormat::Html {
                        writeln!(out, "<!doctype html><meta charset=\"utf-8\"><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">")?;
                        writeln!(out, "<title>{0}</title><style>body{{font:1rem system-ui;max-width:60rem;margin:2rem auto;padding:1rem}}article{{margin:1rem 0}}time{{color:#555}}.body{{white-space:pre-wrap}}</style><h1>{0}</h1>", escape(&name))?;
                    }
                    let mut messages = Vec::new();
                    for item in &items {
                        ensure!(matches!(cancel.has_changed(), Ok(false)), "Export cancelled");
                        let Some(event) = item.as_event().filter(|e| e.original_json().is_some()
                            && e.event_id().is_some_and(|id| ids.contains(id))) else { continue };
                        if format == ExportFormat::Json {
                            if let Some(value) = effective_event(room.room_id(), event)? {
                                messages.push(value);
                            }
                        } else {
                            let row = crate::backend::row(item, &media, room.own_user_id());
                            let sender = if row.name.is_empty() { &row.sender } else { &row.name };
                            let time = chrono::DateTime::from_timestamp_millis(u64::from(event.timestamp().0) as i64)
                                .map(|t| t.with_timezone(&chrono::Local).format("%Y-%m-%d %H:%M:%S %:z").to_string()).unwrap_or_default();
                            if format == ExportFormat::Text {
                                writeln!(out, "{time} - {sender}: {}", row.body)?;
                            } else {
                                let body = row.formatted_body.as_ref().map_or_else(|| escape(&row.body), |html| {
                                    sanitize_html(html, HtmlSanitizerMode::Strict, RemoveReplyFallback::Yes)
                                });
                                writeln!(out, "<article><time>{time}</time> <b>{}</b><div class=\"body\">{body}</div></article>", escape(sender))?;
                            }
                        }
                        count += 1;
                    }
                    if format == ExportFormat::Json {
                        metadata["messages"] = Value::Array(messages);
                        serde_json::to_writer_pretty(&mut out, &metadata)?;
                    }
                    out.flush()?;
                    ensure!(matches!(cancel.has_changed(), Ok(false)), "Export cancelled");
                    Ok(())
                })?;
                Ok(count)
            }).await?
        }).await?
    }
}

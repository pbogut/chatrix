use super::Media;
use anyhow::{Context, Result};
use matrix_sdk::{Room, RoomState, ruma::{RoomId, UserId}};
use matrix_sdk_ui::timeline::RoomExt;
use serde_json::{Value, json};
use std::{io::{BufWriter, Write}, path::PathBuf};

async fn member_name(room: &Room, id: &UserId) -> Result<String> {
    let member = room.get_member_no_sync(id).await?;
    Ok(member.as_ref().and_then(|m| m.display_name()).unwrap_or(id.as_str()).to_owned())
}

impl Media {
    pub async fn export_room(&self, session: String, id: String, path: PathBuf) -> Result<usize> {
        let room = self.session_client(&session)?.get_room(&RoomId::parse(id)?)
            .filter(|room| room.state() == RoomState::Joined && !room.is_space())
            .context("choose a joined chat room")?;
        let media = self.clone();
        self.runtime.spawn(async move {
            // Room info exports the live timeline even when the chat is showing a search result.
            let timeline = room.timeline().await?;
            let items = timeline.items().await;
            let mut messages = Vec::new();
            for item in &items {
                let Some(event) = item.as_event() else { continue };
                let Some(raw) = event.original_json() else { continue };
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
                value["room_id"] = json!(room.room_id());
                messages.push(value);
            }
            let count = messages.len();
            let creator = match room.create_content() {
                Some(content) => Some(member_name(&room, &content.creator).await?),
                None => None,
            };
            let data = json!({
                "room_name": room.display_name().await?.to_string(), "room_id": room.room_id(),
                "room_creator": creator, "topic": room.topic().unwrap_or_default(),
                "export_date": chrono::Local::now().to_rfc3339(),
                "exported_by": member_name(&room, room.own_user_id()).await?,
                "messages": messages,
            });
            tokio::task::spawn_blocking(move || media.save_file(&session, &path, |file| {
                let mut writer = BufWriter::new(file);
                serde_json::to_writer_pretty(&mut writer, &data)?;
                Ok(writer.flush()?)
            })).await??;
            Ok(count)
        }).await?
    }
}

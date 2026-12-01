use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    ruma::{OwnedEventId, events::StateEventType},
};
use matrix_sdk_ui::timeline::EventTimelineItem;
use serde_json::{Value, json};

pub(super) async fn template(
    room: &Room,
    event: &EventTimelineItem,
    local: &Value,
) -> Option<Value> {
    let id = event.event_id()?;
    let kind = local["type"].as_str()?;
    let content = &local["content"];
    if let Some(key) = local.get("state_key").and_then(Value::as_str) {
        let power = room.power_levels().await.ok()?;
        return power
            .user_can_send_state(room.own_user_id(), kind.into())
            .then(|| json!({"type":kind, "stateKey":key, "content":content}));
    }
    if !event.is_own() || event.content().is_redacted() {
        return None;
    }
    let effective = content.get("m.new_content").unwrap_or(content);
    let mut edit = if event.content().as_poll().is_some() {
        effective.clone()
    } else {
        let msgtype = effective["msgtype"].as_str()?;
        let body = effective["body"].as_str()?;
        if !matches!(msgtype, "m.text" | "m.emote") || body.is_empty() {
            return None;
        }
        json!({"msgtype":msgtype, "body":format!(" * {body}")})
    };
    edit["m.new_content"] = effective.clone();
    edit["m.relates_to"] = json!({"rel_type":"m.replace", "event_id":id});
    Some(json!({"type":kind, "content":edit}))
}

pub struct SourceEdit {
    pub session: String,
    pub expected: String,
    pub kind: String,
    pub state_key: Option<String>,
    pub content: Value,
}

pub(super) async fn send_state(
    room: &Room,
    kind: &str,
    key: &str,
    content: Value,
) -> Result<OwnedEventId> {
    let event_type = StateEventType::from(kind);
    ensure!(
        room.power_levels()
            .await?
            .user_can_send_state(room.own_user_id(), event_type.clone()),
        "your role cannot send that state event"
    );
    if event_type == StateEventType::RoomEncryption && !room.encryption_state().is_encrypted() {
        ensure!(
            room.client().cached_room_encryption_policy().await?["force_disable"] != true,
            "your server requires encryption to stay disabled"
        );
    }
    Ok(room
        .send_state_event_raw(kind, key, content)
        .await?
        .event_id)
}

impl SourceEdit {
    pub(super) async fn send(self, room: &Room, event: &EventTimelineItem) -> Result<Value> {
        let raw = event.latest_json().context("event source unavailable")?;
        let latest: Value = raw.deserialize_as()?;
        ensure!(
            latest["event_id"] == self.expected,
            "event changed; reopen its source"
        );
        let editor = template(room, event, &latest)
            .await
            .context("this event cannot be edited")?;
        ensure!(
            self.content.is_object(),
            "Event content must be a JSON object"
        );
        ensure!(!self.kind.trim().is_empty(), "Enter an event type");
        let id = if editor.get("stateKey").is_some() {
            let key = self.state_key.context("Enter a state key")?;
            send_state(room, &self.kind, &key, self.content).await?
        } else {
            ensure!(self.state_key.is_none(), "this is a timeline event");
            ensure!(
                room.power_levels()
                    .await?
                    .user_can_send_message(room.own_user_id(), self.kind.as_str().into()),
                "your role cannot send that event"
            );
            room.send_raw(&self.kind, self.content)
                .await?
                .response
                .event_id
        };
        Ok(json!(id))
    }
}

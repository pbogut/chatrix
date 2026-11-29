use super::{Actor, MessageType};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    room::{
        edit::EditedContent,
        reply::{EnforceThread, Reply},
    },
    ruma::events::room::message::{
        AddMentions, ReplyWithinThread, RoomMessageEventContentWithoutRelation,
    },
};
use matrix_sdk_ui::timeline::SendTarget;
use serde_json::{Value, json};

pub enum MessageAction {
    Reply(String),
    Thread(String),
    Edit(String),
    React(String),
    Remove(String),
    Permalink,
    Retry,
    Cancel,
}

impl Actor {
    pub(super) async fn message_action(
        &self,
        room: &str,
        row: &str,
        action: MessageAction,
    ) -> Result<Value> {
        let timeline = self.timeline(room)?;
        let items = timeline.items().await;
        let event = items
            .iter()
            .find(|item| item.unique_id().0 == row)
            .and_then(|item| item.as_event())
            .context("message is no longer in this timeline")?;
        let id = event.identifier();
        let event_id = || {
            event
                .event_id()
                .map(ToOwned::to_owned)
                .context("message has not been sent yet")
        };
        let text = |body: String| -> Result<_> {
            ensure!(!body.trim().is_empty(), "enter a message");
            Ok(RoomMessageEventContentWithoutRelation::text_plain(body))
        };
        match action {
            MessageAction::Reply(body) => {
                timeline.send_reply(text(body)?, event_id()?).await?;
            }
            MessageAction::Thread(body) => {
                let reply = Reply {
                    event_id: event_id()?,
                    enforce_thread: EnforceThread::Threaded(ReplyWithinThread::No),
                    add_mentions: AddMentions::No,
                };
                let message = timeline.room().make_reply_event(text(body)?, reply).await?;
                timeline.send(message.into()).await?;
            }
            MessageAction::Edit(body) => {
                ensure!(
                    event.is_editable()
                        && event
                            .content()
                            .as_message()
                            .is_some_and(|m| matches!(m.msgtype(), MessageType::Text(_))),
                    "only your text messages can be edited here"
                );
                timeline
                    .edit(&id, EditedContent::RoomMessage(text(body)?))
                    .await?;
            }
            MessageAction::React(key) => {
                ensure!(!key.trim().is_empty(), "enter a reaction");
                return Ok(json!(timeline.toggle_reaction(&id, &key).await?));
            }
            MessageAction::Remove(reason) => {
                let room = timeline.room();
                let power = room.power_levels().await?;
                let allowed = if event.is_own() {
                    power.user_can_redact_own_event(room.own_user_id())
                } else {
                    power.user_can_redact_event_of_other(room.own_user_id())
                };
                ensure!(allowed, "your role cannot remove this message");
                timeline
                    .redact(&id, Some(reason.as_str()).filter(|s| !s.is_empty()))
                    .await?;
            }
            MessageAction::Permalink => {
                return Ok(json!(
                    timeline
                        .room()
                        .matrix_to_event_permalink(event_id()?)
                        .await?
                        .to_string()
                ));
            }
            MessageAction::Retry => {
                ensure!(
                    timeline.retry_send(&id, SendTarget::Event).await?,
                    "nothing to retry"
                );
            }
            MessageAction::Cancel => {
                ensure!(
                    timeline.abort_send(&id, SendTarget::Event).await?,
                    "message already sent"
                );
            }
        }
        Ok(Value::Null)
    }
}

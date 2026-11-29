use super::Actor;
use anyhow::{Context, Result, bail, ensure};
use matrix_sdk::ruma::{
    RoomId,
    api::client::profile::{AvatarUrl, DisplayName},
    events::{StateEventType, room::member::RoomMemberEventContent},
};
use serde_json::{Value, json};

pub enum EditTarget {
    Account,
    Room(String),
    Membership(String),
}

pub enum ProfileEdit {
    Read,
    Name(String),
    Topic(String),
    Avatar(Option<String>),
}

impl Actor {
    pub(super) async fn edit_profile(
        &self,
        target: EditTarget,
        edit: ProfileEdit,
    ) -> Result<Value> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room = match &target {
            EditTarget::Account => {
                let account = client.account();
                match edit {
                    ProfileEdit::Read => {
                        let p = account.fetch_user_profile().await?;
                        return Ok(
                            json!({"name":p.get_static::<DisplayName>()?.unwrap_or_default(),
                            "avatar":self.handle.media.avatar(p.get_static::<AvatarUrl>()?),
                            "canName":true, "canAvatar":true}),
                        );
                    }
                    ProfileEdit::Name(name) => {
                        account
                            .set_display_name(Some(name.trim()).filter(|s| !s.is_empty()))
                            .await?
                    }
                    ProfileEdit::Avatar(Some(id)) => {
                        account
                            .upload_avatar(&mime::IMAGE_PNG, self.handle.media.avatar_draft(&id)?)
                            .await?;
                    }
                    ProfileEdit::Avatar(None) => account.set_avatar_url(None).await?,
                    ProfileEdit::Topic(_) => bail!("only rooms have topics"),
                }
                return Ok(Value::Null);
            }
            EditTarget::Room(id) | EditTarget::Membership(id) => client
                .get_room(&RoomId::parse(id)?)
                .context("room not found")?,
        };
        ensure!(
            room.state() == matrix_sdk::RoomState::Joined,
            "not a joined room"
        );
        let own = room.own_user_id();
        if matches!(target, EditTarget::Membership(_)) {
            let event = room
                .get_state_event_static_for_key::<RoomMemberEventContent, _>(own)
                .await?
                .context("room profile unavailable")?
                .deserialize()?;
            let matrix_sdk::deserialized_responses::SyncOrStrippedState::Sync(
                matrix_sdk::ruma::events::SyncStateEvent::Original(event),
            ) = event
            else {
                bail!("no editable room membership")
            };
            let mut content = event.content;
            match edit {
                ProfileEdit::Read => {
                    return Ok(json!({"name":content.displayname.unwrap_or_default(),
                    "avatar":self.handle.media.avatar(content.avatar_url), "canName":true, "canAvatar":true}));
                }
                ProfileEdit::Name(name) => {
                    content.displayname = Some(name.trim().to_owned()).filter(|v| !v.is_empty())
                }
                ProfileEdit::Avatar(id) => {
                    content.avatar_url = match id {
                        Some(id) => Some(
                            client
                                .media()
                                .upload(
                                    &mime::IMAGE_PNG,
                                    self.handle.media.avatar_draft(&id)?,
                                    None,
                                )
                                .await?
                                .content_uri,
                        ),
                        None => None,
                    }
                }
                ProfileEdit::Topic(_) => bail!("only rooms have topics"),
            }
            room.send_state_event_for_key(own, content).await?;
        } else {
            let member = room
                .get_member_no_sync(own)
                .await?
                .context("room membership unavailable")?;
            let can_name = member.can_send_state(StateEventType::RoomName);
            let can_topic = member.can_send_state(StateEventType::RoomTopic);
            let can_avatar = member.can_send_state(StateEventType::RoomAvatar);
            match edit {
                ProfileEdit::Read => {
                    return Ok(
                        json!({"name":room.name().unwrap_or_default(), "topic":room.topic().unwrap_or_default(),
                    "avatar":self.handle.media.avatar(room.avatar_url()), "canName":can_name, "canTopic":can_topic, "canAvatar":can_avatar}),
                    );
                }
                ProfileEdit::Name(name) if can_name => {
                    room.set_name(name.trim().into()).await?;
                }
                ProfileEdit::Topic(topic) if can_topic => {
                    room.set_room_topic(&topic).await?;
                }
                ProfileEdit::Avatar(Some(id)) if can_avatar => {
                    room.upload_avatar(
                        &mime::IMAGE_PNG,
                        self.handle.media.avatar_draft(&id)?,
                        None,
                    )
                    .await?;
                }
                ProfileEdit::Avatar(None) if can_avatar => {
                    room.remove_avatar().await?;
                }
                _ => bail!("your role cannot change this room setting"),
            }
        }
        Ok(Value::Null)
    }
}

use super::{Actor, Member};
use crate::config::write_file;
use anyhow::{Context, Result, ensure};
use matrix_sdk::ruma::{
    UserId,
    api::client::profile::{AvatarUrl, DisplayName},
    events::room::member::MembershipState,
};
use serde::Serialize;
use serde_json::{Value, json};
use std::{collections::BTreeMap, path::Path};

pub enum People {
    Open(String),
    Search(String),
    Label(String, String),
    Message(String),
    Invite(String, String),
    ConfirmInvite { user: String, room: String, session: String, never_warn: bool },
    Ignore(String, bool),
    Moderate {
        room: String,
        user: String,
        action: Option<Moderation>,
        reason: String,
    },
}

#[derive(Clone, Copy, PartialEq, serde::Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Moderation {
    Kick,
    Ban,
    Unban,
}

#[derive(Serialize)]
pub struct Profile {
    #[serde(flatten)]
    pub person: Member,
    pub shared: Vec<String>,
    pub ignored: bool,
    pub own: bool,
}

pub(super) fn labels(dir: &Path) -> Result<BTreeMap<String, String>> {
    match std::fs::read(dir.join("contacts.json")) {
        Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Default::default()),
        Err(e) => Err(e.into()),
    }
}

impl super::State {
    pub fn prompt_before_invite(&self) -> bool {
        self.appearance.prompt_before_invite
            .or(self.preferences.prompt_before_invite)
            .or(self.setting_defaults.prompt_before_invite)
            .unwrap_or(true)
    }
}

impl Actor {
    pub(super) async fn people(&mut self, action: People) -> Result<Value> {
        let account = self.account.clone().context("sign in first")?;
        let client = &account.client;
        match action {
            People::Open(id) if id.is_empty() => self.handle.edit(|s| s.profile = None),
            People::Open(id) => {
                let user = UserId::parse(&id)?;
                let mut person = self
                    .handle
                    .state
                    .read()
                    .unwrap()
                    .members
                    .iter()
                    .find(|p| p.id == id)
                    .cloned();
                let mut shared = Vec::new();
                for room in client.joined_rooms() {
                    if let Some(member) = room.get_member_no_sync(&user).await?
                        && *member.membership() == MembershipState::Join
                    {
                        shared.push(room.room_id().to_string());
                        person.get_or_insert_with(|| Member {
                            id: id.clone(),
                            name: member.name().into(),
                            avatar: self
                                .handle
                                .media
                                .avatar(member.avatar_url().map(ToOwned::to_owned)),
                        });
                    }
                }
                let person = match person {
                    Some(member) => member,
                    None => {
                        let p = client.account().fetch_user_profile_of(&user).await?;
                        Member {
                            id,
                            name: p
                                .get_static::<DisplayName>()?
                                .unwrap_or_else(|| user.localpart().into()),
                            avatar: self.handle.media.avatar(p.get_static::<AvatarUrl>()?),
                        }
                    }
                };
                let profile = Profile {
                    person,
                    shared,
                    own: client.user_id() == Some(&user),
                    ignored: client.is_user_ignored(&user).await,
                };
                self.handle.edit(|s| s.profile = Some(profile));
            }
            People::Search(query) => {
                let query = query.trim();
                if query.is_empty() {
                    return Ok(json!([]));
                }
                let people: Vec<_> = client
                    .search_users(query, 30)
                    .await?
                    .results
                    .into_iter()
                    .map(|u| Member {
                        name: u
                            .display_name
                            .unwrap_or_else(|| u.user_id.localpart().into()),
                        id: u.user_id.to_string(),
                        avatar: self.handle.media.avatar(u.avatar_url),
                    })
                    .collect();
                return Ok(json!(people));
            }
            People::Moderate {
                room,
                user,
                action,
                reason,
            } => {
                let target = UserId::parse(user)?;
                let room = self.timeline(&room)?.room();
                let own = room.own_user_id();
                let member = room.get_member(&target).await?;
                let membership = member.as_ref().map(|m| m.membership());
                let powers = room.power_levels().await?;
                let mut allowed = Vec::new();
                if own != target && room.state() == matrix_sdk::RoomState::Joined {
                    if membership == Some(&MembershipState::Ban) {
                        if powers.user_can_unban_user(own, &target) {
                            allowed.push(Moderation::Unban);
                        }
                    } else {
                        if matches!(
                            membership,
                            Some(
                                MembershipState::Join
                                    | MembershipState::Invite
                                    | MembershipState::Knock
                            )
                        ) && powers.user_can_kick_user(own, &target)
                        {
                            allowed.push(Moderation::Kick);
                        }
                        if powers.user_can_ban_user(own, &target) {
                            allowed.push(Moderation::Ban);
                        }
                    }
                }
                let Some(action) = action else {
                    return Ok(json!(allowed));
                };
                ensure!(
                    allowed.contains(&action),
                    "your role or this person's membership does not permit that action"
                );
                let reason = Some(reason.trim()).filter(|reason| !reason.is_empty());
                match action {
                    Moderation::Kick => room.kick_user(&target, reason).await?,
                    Moderation::Ban => room.ban_user(&target, reason).await?,
                    Moderation::Unban => room.unban_user(&target, reason).await?,
                }
                self.handle.edit(|s| s.profile = None);
            }
            People::Label(id, value) => {
                UserId::parse(&id)?;
                let mut contacts = labels(&account.directory)?;
                let label = value.trim();
                ensure!(
                    label.chars().count() <= 128,
                    "contact label exceeds 128 characters"
                );
                if label.is_empty() {
                    contacts.remove(&id);
                } else {
                    contacts.insert(id, label.to_owned());
                }
                write_file(
                    &account.directory.join("contacts.json"),
                    &serde_json::to_vec(&contacts)?,
                )?;
                self.handle.edit(|s| s.contacts = contacts);
            }
            People::Message(id) => {
                let user = UserId::parse(id)?;
                let room = match client.get_dm_room(&user) {
                    Some(room) => room,
                    None => {
                        let policy = super::room_creation::RoomCreationPolicy::read(client).await?;
                        if policy.direct.enabled {
                            client.create_dm(&user).await?
                        } else {
                            use matrix_sdk::ruma::api::client::room::create_room::v3::{Request, RoomPreset};
                            let mut request = Request::new();
                            request.is_direct = true;
                            request.invite.push(user);
                            request.preset = Some(RoomPreset::TrustedPrivateChat);
                            client.create_room(request).await?
                        }
                    }
                };
                self.select(room.room_id().as_str()).await?;
                self.handle.edit(|s| {
                    s.profile = None;
                    s.selection.space.clear();
                });
                self.save_selection()?;
            }
            People::Invite(user, room) => return self.invite_person(client, user, room, None).await,
            People::ConfirmInvite { user, room, session, never_warn } => {
                ensure!(self.handle.media.session_id().as_ref() == Some(&session), "session changed");
                return self.invite_person(client, user, room, Some(never_warn)).await;
            }
            People::Ignore(id, ignore) => {
                let user = UserId::parse(&id)?;
                ensure!(client.user_id() != Some(&user), "cannot ignore yourself");
                if ignore {
                    client.account().ignore_user(&user).await?;
                } else {
                    client.account().unignore_user(&user).await?;
                }
                self.handle.edit(|s| {
                    if let Some(p) = &mut s.profile
                        && p.person.id == id
                    {
                        p.ignored = ignore;
                    }
                });
            }
        }
        Ok(Value::Null)
    }

    async fn invite_person(
        &self, client: &matrix_sdk::Client, user: String, room: String, never_warn: Option<bool>,
    ) -> Result<Value> {
        use matrix_sdk::ruma::api::error::ErrorKind;
        let target = UserId::parse(user)?;
        let room = client.get_room(&matrix_sdk::ruma::RoomId::parse(room)?).context("room not found")?;
        ensure!(room.state() == matrix_sdk::RoomState::Joined, "join the room before inviting people");
        ensure!(room.power_levels().await?.user_can_invite(room.own_user_id()), "your role cannot invite people to this room");
        let warn = self.handle.state.read().unwrap().prompt_before_invite();
        if never_warn.is_none() && warn
            && let Err(error) = client.account().fetch_user_profile_of(&target).await
        {
            let reason = match error.client_api_error_kind() {
                Some(ErrorKind::NotFound) => "No profile was found",
                Some(ErrorKind::Forbidden) => "The profile is private",
                _ => return Err(error.into()),
            };
            let name = room.display_name().await?;
            return Ok(json!(format!("{reason} for {target}. Send an invitation to {name} anyway?")));
        } else if never_warn == Some(true) {
            self.set_preferences(crate::preferences::AccountPreferences::change(
                client, "promptBeforeInviteUnknownUsers", "false",
            ).await?);
        }
        room.invite_user_by_id(&target).await?;
        Ok(Value::Null)
    }
}

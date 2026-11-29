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
    Ignore(String, bool),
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
                    None => client.create_dm(&user).await?,
                };
                self.select(room.room_id().as_str()).await?;
                self.handle.edit(|s| {
                    s.profile = None;
                    s.selection.space.clear();
                });
                self.save_selection()?;
            }
            People::Invite(id, room) => {
                self.timeline(&room)?
                    .room()
                    .invite_user_by_id(&UserId::parse(id)?)
                    .await?;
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
}

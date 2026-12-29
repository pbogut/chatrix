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
    JumpToReceipt { user: String, room: String },
    Mention { user: String, room: String },
    ChangePower { user: String, room: String, previous: super::roles::ProfilePower, level: i64 },
    Label(String, String),
    OpenChat(String),
    FirstMessage { recipients: Vec<String>, text: String },
    Invite(String, String),
    RevokeThirdPartyInvite(String, String),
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
    Withdraw,
    Ban,
    Unban,
}

impl Moderation {
    fn allowed(
        room: &matrix_sdk::Room,
        target: &UserId,
        membership: Option<&MembershipState>,
        powers: &matrix_sdk::ruma::events::room::power_levels::RoomPowerLevels,
    ) -> Vec<Self> {
        let own = room.own_user_id();
        if own == target || room.state() != matrix_sdk::RoomState::Joined {
            return Vec::new();
        }
        let mut allowed = Vec::new();
        if membership == Some(&MembershipState::Ban) {
            if powers.user_can_unban_user(own, target) {
                allowed.push(Self::Unban);
            }
            return allowed;
        }
        if powers.user_can_kick_user(own, target) {
            match membership {
                Some(MembershipState::Invite) => allowed.push(Self::Withdraw),
                Some(MembershipState::Join | MembershipState::Knock) => allowed.push(Self::Kick),
                _ => {}
            }
        }
        if powers.user_can_ban_user(own, target) {
            allowed.push(Self::Ban);
        }
        allowed
    }
}

#[derive(Clone, Copy, PartialEq, Serialize)]
#[serde(rename_all = "lowercase")]
enum Verification {
    Checking,
    Unavailable,
    Available,
    Verified,
}

impl Verification {
    async fn cached(client: &matrix_sdk::Client, user: &UserId) -> Self {
        let encryption = client.encryption();
        let Ok(Some(identity)) = encryption.get_user_identity(user).await else {
            return Self::Unavailable;
        };
        if identity.is_verified() {
            Self::Verified
        } else if client.user_id() != Some(user)
            && encryption.get_user_devices(user).await.is_ok_and(|d| d.keys().next().is_some())
        {
            Self::Available
        } else {
            Self::Unavailable
        }
    }
}

#[derive(Serialize)]
pub struct Profile {
    #[serde(flatten)]
    pub person: Member,
    pub shared: Vec<String>,
    pub own: bool,
    pub timezone: Option<String>,
    verification: Verification,
    #[serde(skip)]
    pub(super) lookup: matrix_sdk::ruma::OwnedTransactionId,
    #[serde(skip)]
    pub(super) removal: Option<super::bulk_redaction::Review>,
    #[serde(skip)]
    pub(super) redactions: super::bulk_redaction::Redactions,
    #[serde(skip)]
    receipt_room: Option<String>,
    #[serde(skip)]
    moderation: Option<RoomActions>,
}

#[derive(PartialEq)]
pub struct RoomActions {
    room: String,
    pub actions: Vec<Moderation>,
    pub can_invite: bool,
}

pub(super) fn labels(dir: &Path) -> Result<BTreeMap<String, String>> {
    match std::fs::read(dir.join("contacts.json")) {
        Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Default::default()),
        Err(e) => Err(e.into()),
    }
}

impl super::State {
    pub(super) fn set_ignored_users(&mut self, users: Vec<String>) {
        if self.ignored_users != users {
            self.ignored_users = users;
            self.filtered_rows.take();
        }
    }

    pub fn profile_moderation<'a>(&self, card: &'a Profile) -> Option<&'a RoomActions> {
        if self.guest || matches!(self.room_list_page, super::RoomListPage::LinkedRoom(_)) {
            return None;
        }
        card.moderation.as_ref().filter(|m| m.room == self.selection.room)
    }

    pub fn profile_has_receipt(&self, profile: &Profile) -> bool {
        profile.receipt_room.as_ref() == Some(&self.selection.room)
            && !matches!(self.room_list_page, super::RoomListPage::LinkedRoom(_))
    }

    pub fn prompt_before_invite(&self) -> bool {
        self.appearance.prompt_before_invite
            .or(self.preferences.prompt_before_invite)
            .or(self.setting_defaults.prompt_before_invite)
            .unwrap_or(true)
    }
}

pub(super) async fn lookup(
    backend: &super::Backend, client: &matrix_sdk::Client, session: &str, directory: Option<String>,
) -> Result<Value> {
    let active = || backend.media.session_id().as_deref() == Some(session);
    ensure!(active(), "session changed");
    let profiles = if let Some(query) = directory {
        let query = query.trim();
        if query.is_empty() { return Ok(json!([])); }
        let mut results: Vec<_> = client.search_users(query, 30).await?.results.into_iter()
            .map(|p| (p.user_id, p.display_name, p.avatar_url)).collect();
        // The user directory can omit people who don't share a room.
        if let Ok(user) = UserId::parse(query)
            && !results.iter().any(|(id, ..)| id == &user)
            && active()
            && let Ok(profile) = client.account().fetch_user_profile_of(&user).await
        {
            results.insert(0, (user, profile.get_static::<DisplayName>()?, profile.get_static::<AvatarUrl>()?));
        }
        results
    } else {
        let mut known = BTreeMap::new();
        for room in client.joined_rooms() {
            ensure!(active(), "session changed");
            if !room.direct_targets().is_empty()
                || room.successor_room().is_some_and(|next| super::room_access::joined_replacement(&room, &next.room_id).is_some())
            {
                continue;
            }
            for member in room.members_no_sync(matrix_sdk::RoomMemberships::JOIN).await? {
                if member.user_id() != room.own_user_id() {
                    known.entry(member.user_id().to_owned()).or_insert_with(||
                        (member.display_name().map(str::to_owned), member.avatar_url().map(ToOwned::to_owned)));
                }
            }
        }
        known.into_iter().map(|(id, (name, avatar))| (id, name, avatar)).collect()
    };
    ensure!(active(), "session changed");
    let people: Vec<_> = profiles.into_iter().map(|(id, name, avatar)| Member {
        name: name.unwrap_or_else(|| id.localpart().into()),
        id: id.to_string(),
        avatar: backend.media.avatar(avatar),
    }).collect();
    ensure!(active(), "session changed");
    Ok(json!(people))
}

impl Actor {
    pub(super) async fn refresh_profile_verification(&self, request: Option<matrix_sdk::ruma::OwnedTransactionId>) {
        let Some(account) = self.account.as_ref().filter(|a| !a.guest) else { return };
        let (user, previous) = {
            let state = self.handle.state.read().unwrap();
            let Some(card) = &state.profile else { return };
            if request.is_some_and(|id| id != card.lookup) { return; }
            (card.person.id.clone(), card.verification)
        };
        let Ok(id) = UserId::parse(&user) else { return };
        let verification = Verification::cached(&account.client, &id).await;
        if verification != previous {
            self.handle.edit(|s| {
                if let Some(card) = s.profile.as_mut().filter(|p| p.person.id == user) {
                    card.verification = verification;
                }
            });
        }
    }

    pub(super) async fn refresh_profile_room(&self) {
        let Some(active) = &self.active else { return };
        let room = active.timeline.room();
        let (user, check_receipt, guest) = {
            let state = self.handle.state.read().unwrap();
            let Some(card) = &state.profile else { return };
            if card.own { return; }
            (card.person.id.clone(), !state.profile_has_receipt(card) && !room.is_space(), state.guest)
        };
        let Ok(id) = UserId::parse(&user) else { return };
        // The People lists omit banned and former members. A directory result
        // still needs to distinguish a ban from an available invitation.
        let moderation = if !guest && let Ok(member) = room.get_member_no_sync(&id).await
            && let Ok(powers) = room.power_levels().await
        {
            let membership = member.as_ref().map(|m| m.membership());
            Some(RoomActions {
                room: room.room_id().to_string(),
                actions: Moderation::allowed(room, &id, membership, &powers),
                can_invite: room.state() == matrix_sdk::RoomState::Joined
                    && powers.user_can_invite(room.own_user_id())
                    && !matches!(membership, Some(MembershipState::Ban | MembershipState::Join | MembershipState::Invite)),
            })
        } else {
            None
        };
        // Once a receipt exists, read its latest position only on activation.
        let found = check_receipt && matches!(super::navigation::room_receipt(&active.timeline, &id).await, Ok(Some(_)));
        if found || self.handle.state.read().unwrap().profile.as_ref().is_some_and(|p| p.moderation != moderation) {
            self.handle.edit(|s| {
                if let Some(card) = s.profile.as_mut().filter(|p| p.person.id == user) {
                    card.moderation = moderation;
                    if found { card.receipt_room = Some(room.room_id().to_string()); }
                }
            });
        }
    }

    pub(super) async fn select_direct_chat(&mut self, room: &matrix_sdk::Room) -> Result<()> {
        self.select(room.room_id().as_str()).await?;
        self.handle.edit(|s| {
            s.profile = None;
            s.selection.space.clear();
        });
        self.save_selection()
    }

    pub(super) async fn people(&mut self, action: People) -> Result<Value> {
        let account = self.account.clone().context("sign in first")?;
        let client = &account.client;
        match action {
            People::Open(id) if id.is_empty() => self.handle.edit(|s| s.profile = None),
            People::Open(id) => {
                let user = UserId::parse(&id)?;
                let mut person = {
                    let state = self.handle.state.read().unwrap();
                    state.members.iter().map(|member| &member.person)
                        .chain(&state.invited_members)
                        .find(|p| p.id == id)
                        .cloned()
                };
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
                let fetch_timezone = person.is_some();
                let mut timezone = None;
                let person = match person {
                    Some(member) => member,
                    None => {
                        let p = client.account().fetch_user_profile_of(&user).await?;
                        timezone = super::timezone_profile::read(&p);
                        Member {
                            id,
                            name: p
                                .get_static::<DisplayName>()?
                                .unwrap_or_else(|| user.localpart().into()),
                            avatar: self.handle.media.avatar(p.get_static::<AvatarUrl>()?),
                        }
                    }
                };
                let lookup = matrix_sdk::ruma::TransactionId::new();
                let online = self.handle.state.read().unwrap().connection == "online";
                let verification = if account.guest {
                    Verification::Unavailable
                } else if online && client.user_id() != Some(&user) {
                    Verification::Checking
                } else {
                    Verification::cached(client, &user).await
                };
                let profile = Profile {
                    person,
                    shared,
                    own: client.user_id() == Some(&user),
                    timezone,
                    verification,
                    lookup: lookup.clone(),
                    removal: None,
                    redactions: Default::default(),
                    receipt_room: None,
                    moderation: None,
                };
                self.handle.edit(|s| s.profile = Some(profile));
                if verification == Verification::Checking {
                    // A directory result may not share an encrypted room with us.
                    // Fetch keys off the actor, then read the current store in event order.
                    let client = client.clone();
                    let id = user.clone();
                    let tx = self.handle.tx.clone();
                    let request = lookup.clone();
                    tokio::spawn(async move {
                        let _ = client.encryption().request_user_identity(&id).await;
                        let _ = tx.send(super::Event::ProfileKeys(request));
                    });
                }
                self.refresh_profile_room().await;
                // Cached room profiles open immediately, even when the public profile is unavailable.
                if fetch_timezone && online {
                    let handle = self.handle.clone();
                    let api = client.account();
                    tokio::spawn(async move {
                        if let Ok(public) = api.fetch_user_profile_of(&user).await
                            && let Some(zone) = super::timezone_profile::read(&public)
                        {
                            handle.edit(|s| {
                                if let Some(card) = s.profile.as_mut().filter(|card| card.lookup == lookup) {
                                    card.timezone = Some(zone);
                                }
                            });
                        }
                    });
                }
            }
            People::Mention { user, room } => {
                self.handle.mention_profile(&room, &UserId::parse(user)?)?;
                if self.handle.state.read().unwrap().widget_hides_chat() {
                    Box::pin(self.show_widget_chat(&room)).await?;
                }
            }
            People::JumpToReceipt { user, room } => {
                {
                    let state = self.handle.state.read().unwrap();
                    ensure!(state.selection.room == room && state.profile.as_ref().is_some_and(|p|
                        p.person.id == user && state.profile_has_receipt(p)), "no read receipt for this profile");
                }
                let event = super::navigation::room_receipt(self.timeline(&room)?, &UserId::parse(user)?).await?
                    .context("no read receipt in this room")?;
                Box::pin(self.open_event(&room, event.as_str())).await?;
            }
            People::RevokeThirdPartyInvite(room, event) => {
                ensure!(!account.guest, "sign in to revoke invitations");
                let room = self.timeline(&room)?.room();
                let invite = self.handle.state.read().unwrap().third_party_invites.iter()
                    .find(|invite| invite.event_id == event).cloned().context("invitation no longer pending")?;
                super::third_party_invites::revoke(room, invite).await?;
            }
            People::ChangePower { user, room, previous, level } => {
                ensure!(!account.guest, "sign in to change power levels");
                let power = {
                    let state = self.handle.state.read().unwrap();
                    ensure!(state.selection.room == room && state.profile.as_ref().is_some_and(|p| p.person.id == user)
                        && !matches!(state.room_list_page, super::RoomListPage::LinkedRoom(_)), "profile changed");
                    state.members.iter().find(|m| m.person.id == user)
                        .map(|m| m.power).context("not a joined member")?
                };
                ensure!(power.editable && power == previous, "review the member's current role");
                power.change(self.timeline(&room)?.room(), &UserId::parse(user)?, level).await?;
            }
            People::Moderate {
                room,
                user,
                action,
                reason,
            } => {
                ensure!(!account.guest, "sign in to moderate the room");
                let target = UserId::parse(user)?;
                let room = self.timeline(&room)?.room();
                let member = room.get_member(&target).await?;
                let membership = member.as_ref().map(|m| m.membership());
                let powers = if action.is_some() {
                    super::roles::read_levels(room).await?.1
                } else {
                    room.power_levels().await?
                };
                let allowed = Moderation::allowed(room, &target, membership, &powers);
                let Some(action) = action else {
                    return Ok(json!(allowed));
                };
                // /kick and /remove also apply to invitations. A profile
                // withdrawal must never turn into a kick after acceptance.
                let action = if action == Moderation::Kick && membership == Some(&MembershipState::Invite) {
                    Moderation::Withdraw
                } else {
                    action
                };
                ensure!(
                    allowed.contains(&action),
                    "your role or this person's membership does not permit that action"
                );
                if let Some(expected) = membership {
                    super::membership::check_current(room, &target, expected).await?;
                }
                let reason = Some(reason.trim()).filter(|reason| !reason.is_empty());
                match action {
                    Moderation::Kick | Moderation::Withdraw => room.kick_user(&target, reason).await?,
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
            People::OpenChat(id) => {
                ensure!(!account.guest, "sign in to start a chat");
                let user = UserId::parse(id)?;
                let room = direct_chat(client, &user).await?;
                self.select_direct_chat(&room).await?;
            }
            People::FirstMessage { recipients, text } => {
                ensure!(!account.guest, "sign in to start a chat");
                let message = super::messages::text_content(&text, false)?;
                let mut users = recipients.iter().map(UserId::parse).collect::<Result<Vec<_>, _>>()?;
                users.sort_unstable();
                ensure!(!users.is_empty() && users.iter().all(|u| client.user_id() != Some(u)), "choose another person");
                ensure!(users.windows(2).all(|pair| pair[0] != pair[1]), "choose distinct people");
                let room = if let [user] = users.as_slice() {
                    // A DM may have appeared while the user was composing.
                    let existing = client.get_dm_rooms(user).any(|room| {
                        !room.is_space() && room.active_members_count() <= 2
                            && !room.successor_room().is_some_and(|next| {
                                super::room_access::joined_replacement(&room, &next.room_id).is_some()
                            })
                    });
                    ensure!(!existing, "open the existing chat to send this message");
                    create_direct_chat(client, user).await?
                } else {
                    create_group_chat(client, users).await?
                };
                let id = room.room_id().as_str();
                let target = crate::media::AttachmentTarget::room(id.to_owned());
                // The picker sends literal text. A recalled or recovered
                // "/msg" must not become a command in the room composer.
                let text = if text.trim_start().starts_with('/') { format!("/plain {text}") } else { text };
                let first = self.handle.begin_first_message(&target, text.clone());
                let result: Result<()> = async {
                    super::rooms::wait_for_creation(&room).await?;
                    self.select_direct_chat(&room).await?;
                    // The first sync can contain m.room.create before the power
                    // levels. Check the server before queueing this first send.
                    let (_, levels) = super::roles::read_levels(&room).await?;
                    ensure!(room.state() == matrix_sdk::RoomState::Joined
                        && super::room_access::can_send_messages(&room, &levels),
                        "cannot send messages in this chat");
                    room.send_queue().send(super::RoomMessageEventContent::from(message).into()).await?;
                    Ok(())
                }.await;
                let saved = self.finish_first_message(first, result.is_err()).await;
                let result = if let Err(error) = result {
                    // The invitation already exists. Retry in that chat, never
                    // by resubmitting the room creation form.
                    match saved {
                        Ok(true) => Err(error.context("First message not sent. Draft saved")),
                        Ok(false) => Err(error.context("First message not sent")),
                        Err(save) => Err(save.context(format!("Could not save the unsent draft after: {error}"))),
                    }
                } else {
                    self.record_sent_text(id, text, None, vec![]);
                    Ok(())
                };
                self.handle.edit(|s| {
                    s.room_switcher_open = false;
                    if s.selection.room == id {
                        s.narrow_navigation = false;
                        s.room_list_page = super::RoomListPage::Rooms;
                        s.focus_draft = Some(target);
                    }
                    if let Err(error) = &result {
                        s.draft_notice(id, format!("Chat with {} created. {error:#}", recipients.join(", ")));
                    }
                });
                result.context("Chat created, but the first message was not sent")?;
            }
            People::Invite(user, room) => return self.invite_person(client, &user, &room, None, None).await,
            People::ConfirmInvite { user, room, session, never_warn } => {
                ensure!(self.handle.media.session_id().as_ref() == Some(&session), "session changed");
                return self.invite_person(client, &user, &room, None, Some(never_warn)).await;
            }
            People::Ignore(id, ignore) => {
                ensure!(!account.guest, "sign in to change ignored users");
                let user = UserId::parse(&id)?;
                ensure!(client.user_id() != Some(&user), "cannot ignore yourself");
                let users = set_ignored(client, &user, ignore).await?;
                self.handle.edit(|s| s.set_ignored_users(users));
            }
        }
        Ok(Value::Null)
    }

    pub(super) async fn invite_person(
        &self, client: &matrix_sdk::Client, user: &str, room: &str, reason: Option<&str>, never_warn: Option<bool>,
    ) -> Result<Value> {
        use matrix_sdk::ruma::api::error::ErrorKind;
        ensure!(!self.account.as_ref().context("sign in first")?.guest, "sign in to invite people");
        let target = UserId::parse(user)?;
        let room = client.get_room(&matrix_sdk::ruma::RoomId::parse(room)?).context("room not found")?;
        ensure!(room.state() == matrix_sdk::RoomState::Joined, "join the room before inviting people");
        let lookup = never_warn.is_none() && self.handle.state.read().unwrap().prompt_before_invite();
        if lookup || never_warn == Some(true) {
            check_invite_power(&room).await?;
        }
        if lookup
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
        // Invite power can change during the profile lookup or preference write.
        check_invite_power(&room).await?;
        room.invite_user_by_id_with_reason(&target, reason).await?;
        Ok(Value::Null)
    }
}

async fn check_invite_power(room: &matrix_sdk::Room) -> Result<()> {
    let (_, powers) = super::roles::read_levels(room).await?;
    ensure!(powers.user_can_invite(room.own_user_id()), "your role cannot invite people to this room");
    Ok(())
}

// Another device may have edited the list since the last sync. Preserve
// extensions on the event and the entries belonging to other people.
async fn set_ignored(client: &matrix_sdk::Client, user: &UserId, ignore: bool) -> Result<Vec<String>> {
    use matrix_sdk::ruma::serde::Raw;
    const EVENT: &str = "m.ignored_user_list";
    let account = client.account();
    let mut content: serde_json::Map<String, Value> = account.fetch_account_data(EVENT.into()).await?
        .map(|raw| raw.deserialize_as_unchecked()).transpose()?.unwrap_or_default();
    let users = content.entry("ignored_users").or_insert_with(|| json!({}))
        .as_object_mut().context("invalid ignored user list")?;
    let changed = users.contains_key(user.as_str()) != ignore;
    if changed {
        if ignore {
            users.insert(user.to_string(), json!({}));
        } else {
            users.remove(user.as_str());
        }
    }
    let ids = users.keys().cloned().collect();
    if changed {
        account.set_account_data_raw(EVENT.into(), Raw::new(&content)?.cast_unchecked()).await?;
    }
    Ok(ids)
}

pub(super) async fn direct_chat(client: &matrix_sdk::Client, user: &UserId) -> Result<matrix_sdk::Room> {
    if let Some(room) = client.get_dm_room(user) {
        return Ok(room);
    }
    create_direct_chat(client, user).await
}

async fn create_direct_chat(client: &matrix_sdk::Client, user: &UserId) -> Result<matrix_sdk::Room> {
    let policy = super::room_creation::RoomCreationPolicy::read(client).await?;
    if policy.direct.enabled {
        return Ok(client.create_dm(user).await?);
    }
    use matrix_sdk::ruma::api::client::room::create_room::v3::{Request, RoomPreset};
    let mut request = Request::new();
    request.is_direct = true;
    request.invite.push(user.to_owned());
    request.preset = Some(RoomPreset::TrustedPrivateChat);
    Ok(client.create_room(request).await?)
}

async fn create_group_chat(client: &matrix_sdk::Client, invite: Vec<matrix_sdk::ruma::OwnedUserId>) -> Result<matrix_sdk::Room> {
    use matrix_sdk::ruma::{
        api::client::room::create_room::v3::{Request, RoomPreset},
        events::{InitialStateEvent, room::{
            encryption::RoomEncryptionEventContent,
            history_visibility::{HistoryVisibility, RoomHistoryVisibilityEventContent},
        }},
    };
    let mut request = Request::new();
    request.preset = Some(RoomPreset::PrivateChat);
    request.invite = invite;
    request.initial_state.push(InitialStateEvent::with_empty_state_key(
        RoomHistoryVisibilityEventContent::new(HistoryVisibility::Invited),
    ).to_raw_any());
    if super::room_creation::RoomCreationPolicy::read(client).await?.private.enabled {
        request.initial_state.push(InitialStateEvent::with_empty_state_key(
            RoomEncryptionEventContent::with_recommended_defaults(),
        ).to_raw_any());
    }
    Ok(client.create_room(request).await?)
}

pub(super) async fn mark_direct_chat(room: &matrix_sdk::Room, direct: bool) -> Result<()> {
    use matrix_sdk::{RoomMemberships, ruma::events::direct::DirectEventContent};
    let account = room.client().account();
    let target = if direct {
        let own = room.own_user_id();
        let people = room.members(RoomMemberships::empty()).await?;
        // Prefer joined members, then the oldest membership event in that group.
        let peer = people.iter().filter(|m| m.user_id() != own).min_by_key(|m| {
            (*m.membership() != MembershipState::Join, m.event().origin_server_ts().is_none(), m.event().origin_server_ts())
        });
        Some(peer.map_or(own, |m| m.user_id()).to_owned())
    } else {
        None
    };
    let mut mapping = account.fetch_account_data_static::<DirectEventContent>().await?
        .map(|raw| raw.deserialize()).transpose()?.unwrap_or_default();
    for rooms in mapping.values_mut() {
        rooms.retain(|id| id != room.room_id());
    }
    if let Some(user) = target {
        mapping.entry(user.into()).or_default().push(room.room_id().to_owned());
    }
    account.set_account_data(mapping).await?;
    Ok(())
}

use super::Actor;
use anyhow::{Context, Result, bail, ensure};
use matrix_sdk::ruma::{
    OwnedEventId, OwnedMxcUri, RoomId,
    api::client::{discovery::get_capabilities::v3::Capabilities, profile::{AvatarUrl, DisplayName}},
    events::{
        StateEventType,
        room::{member::{MembershipState, RoomMemberEventContent}, topic::RoomTopicEventContent},
    },
    html::{HtmlSanitizerMode, RemoveReplyFallback, sanitize_html},
    profile::ProfileFieldName,
};
use serde_json::{Value, json};
use std::future::IntoFuture;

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
    AvatarUrl(OwnedMxcUri),
}

fn room_profile_name(name: &str, space: bool) -> &str {
    if space {
        return name;
    }
    // JavaScript String.trim includes BOM and excludes NEXT LINE.
    name.trim_matches(|c: char| c == '\u{feff}' || (c.is_whitespace() && c != '\u{85}'))
}

async fn check_room_edit(room: &matrix_sdk::Room, kind: StateEventType) -> Result<()> {
    // Sync can still show the old role after a slow upload or an earlier write.
    let own = room.own_user_id();
    super::membership::check_current(room, own, &MembershipState::Join).await?;
    let (_, levels) = super::roles::read_levels(room).await?;
    ensure!(
        levels.user_can_send_state(own, kind)
            && (!room.encryption_state().is_state_encrypted()
                || levels.user_can_send_state(own, "m.room.encrypted".into())),
        "your role cannot change this room setting"
    );
    Ok(())
}

async fn write_room_field(
    room: matrix_sdk::Room,
    kind: StateEventType,
    content: Value,
) -> Result<OwnedEventId> {
    check_room_edit(&room, kind.clone()).await?;
    // State encryption needs more stack than the command handler leaves.
    // Await the SDK write, but don't replay it later under stale permissions.
    let sent = tokio::spawn(async move {
        room.send_state_event_raw(&kind.to_string(), "", content)
            .with_request_config(room.client().request_config().disable_retry())
            .await
    }).await??;
    Ok(sent.event_id)
}

async fn synced_event(room: &matrix_sdk::Room, kind: StateEventType) -> Result<Option<String>> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync;
    Ok(match room.get_state_event(kind, "").await? {
        Some(Sync(raw)) => raw.get_field("event_id")?,
        _ => None,
    })
}

// On retry the upload may already be published, even before the next sync.
async fn published_avatar(
    room: &matrix_sdk::Room,
    uri: &OwnedMxcUri,
) -> Result<Option<OwnedEventId>> {
    use matrix_sdk::ruma::{
        api::{client::state::get_state_event_for_key::v3::{Request, StateEventFormat}, error::ErrorKind},
        events::room::encrypted::OriginalSyncRoomEncryptedEvent,
    };
    let encrypted = room.encryption_state().is_state_encrypted();
    let (kind, key) = if encrypted {
        ("m.room.encrypted".into(), "m.room.avatar:".to_owned())
    } else {
        (StateEventType::RoomAvatar, String::new())
    };
    let mut request = Request::new(room.room_id().to_owned(), kind, key);
    request.format = StateEventFormat::Event;
    let raw = match room.client().send(request).await {
        Ok(response) => response.into_event(),
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => return Ok(None),
        Err(e) => return Err(e.into()),
    };
    let content: Option<Value> = if encrypted {
        let clear = room.decrypt_event(raw.cast_ref_unchecked::<OriginalSyncRoomEncryptedEvent>(), None).await?;
        clear.raw().get_field("content")?
    } else {
        raw.get_field("content")?
    };
    if content.is_some_and(|c| c["url"] == uri.as_str()) {
        return Ok(raw.get_field("event_id")?);
    }
    Ok(None)
}

// Some servers advertise Matrix 1.16 but still only send the older per-field
// restrictions. The SDK infers unrestricted profile fields on those servers.
#[allow(deprecated)]
pub(super) fn can_change_avatar(caps: &Capabilities) -> bool {
    caps.set_avatar_url.enabled && caps.profile_fields.as_ref()
        .is_none_or(|fields| fields.can_set_field(&ProfileFieldName::AvatarUrl))
}

#[allow(deprecated)]
fn can_change_name(caps: &Capabilities) -> bool {
    caps.set_displayname.enabled && caps.profile_fields.as_ref()
        .is_none_or(|fields| fields.can_set_field(&ProfileFieldName::DisplayName))
}

pub(super) async fn formatted_topic(room: &matrix_sdk::Room) -> Result<Option<String>> {
    let event = room
        .get_state_event_static::<RoomTopicEventContent>()
        .await?
        .and_then(|raw| raw.deserialize().ok());
    Ok(event
        .as_ref()
        .and_then(|e| e.as_sync()?.as_original())
        .map(|e| &e.content)
        .and_then(|content| content.topic_block.text.find_html())
        .map(|html| sanitize_html(html, HtmlSanitizerMode::Strict, RemoveReplyFallback::No)))
}

impl Actor {
    async fn profile_capabilities(&self, session: &crate::session::Account) -> Result<Capabilities> {
        let caps = session.capabilities().await;
        self.handle.edit(|s| {
            s.can_change_avatar = !session.guest && caps.as_ref().is_ok_and(can_change_avatar);
        });
        caps
    }

    pub(super) async fn check_account_avatar(&self) -> Result<()> {
        let session = self.account.as_ref().context("sign in first")?;
        ensure!(!session.guest, "sign in to change your picture");
        ensure!(can_change_avatar(&self.profile_capabilities(session).await?),
            "this homeserver does not allow changing the profile picture");
        Ok(())
    }

    pub(super) async fn load_own_profile(&self) -> Result<()> {
        let client = &self.account.as_ref().context("sign in first")?.client;
        let profile = client.account().fetch_user_profile().await?;
        let id = client.user_id().context("sign in first")?;
        let identity = super::Member {
            id: id.to_string(),
            name: profile
                .get_static::<DisplayName>()?
                .unwrap_or_else(|| id.localpart().into()),
            avatar: self.handle.media.avatar(profile.get_static::<AvatarUrl>()?),
        };
        let management = client.oauth().cached_server_metadata().await.ok()
            .and_then(|metadata| metadata.account_management_uri).map(|uri| uri.to_string());
        self.handle.edit(|s| {
            s.identity = Some(identity);
            s.account_management = management;
        });
        Ok(())
    }
    async fn upload_avatar(
        &self,
        client: &matrix_sdk::Client,
        id: &str,
        config: Option<matrix_sdk::config::RequestConfig>,
    ) -> Result<OwnedMxcUri> {
        let bytes = self.handle.media.avatar_draft(id)?;
        let size = bytes.len();
        let request = client.media().upload(&mime::IMAGE_PNG, bytes, config);
        let mut progress = request.subscribe_to_send_progress();
        let upload = request.into_future();
        tokio::pin!(upload);
        self.handle.edit(|s| s.avatar_upload = Some((0, size)));
        let result = loop {
            tokio::select! {
                result = &mut upload => break result,
                Some(p) = progress.next() => self.handle.edit(|s| {
                    s.avatar_upload = Some((p.current, p.total.max(size)));
                })
            }
        };
        self.handle.edit(|s| s.avatar_upload = None);
        Ok(result?.content_uri)
    }

    pub(super) async fn edit_profile(
        &self,
        target: EditTarget,
        edit: ProfileEdit,
    ) -> Result<Value> {
        let session = self.account.as_ref().context("sign in first")?;
        let client = &session.client;
        let room = match &target {
            EditTarget::Account => {
                let account = client.account();
                if matches!(edit, ProfileEdit::Avatar(_) | ProfileEdit::AvatarUrl(_)) {
                    self.check_account_avatar().await?;
                }
                let uri = match edit {
                    ProfileEdit::Read => {
                        let caps = self.profile_capabilities(session).await.ok();
                        let p = account.fetch_user_profile().await?;
                        let editable = caps.as_ref().filter(|_| !session.guest);
                        let management = client
                            .oauth()
                            .cached_server_metadata()
                            .await
                            .ok()
                            .and_then(|metadata| metadata.account_management_uri);
                        return Ok(
                            json!({"name":p.get_static::<DisplayName>()?.unwrap_or_default(),
                            "avatar":self.handle.media.avatar(p.get_static::<AvatarUrl>()?),
                            "manageAccount":management,
                            "capabilitiesUnavailable":caps.is_none(),
                            "showIdentifiers":editable.is_some_and(|c| management.is_none() || c.thirdparty_id_changes.enabled),
                            "canName":editable.is_some_and(can_change_name), "canAvatar":editable.is_some_and(can_change_avatar),
                            "canChangePassword":editable.is_some_and(|c| c.change_password.enabled)}),
                        );
                    }
                    ProfileEdit::Name(name) => {
                        ensure!(!session.guest, "sign in to change your display name");
                        ensure!(can_change_name(&self.profile_capabilities(session).await?),
                            "this homeserver does not allow changing the display name");
                        let name = name.trim();
                        account.set_display_name((!name.is_empty()).then_some(name)).await?;
                        let user = client.user_id().context("sign in first")?;
                        self.handle.edit(|s| {
                            if let Some(identity) = &mut s.identity {
                                identity.name = if name.is_empty() { user.localpart() } else { name }.to_owned();
                            }
                        });
                        return Ok(Value::Null);
                    }
                    ProfileEdit::Topic(_) => bail!("only rooms have topics"),
                    ProfileEdit::Avatar(Some(id)) => {
                        let uri = self.upload_avatar(client, &id, None).await?;
                        self.check_account_avatar().await?;
                        Some(uri)
                    }
                    ProfileEdit::AvatarUrl(uri) => Some(uri),
                    ProfileEdit::Avatar(None) => None,
                };
                account.set_avatar_url(uri.as_deref()).await?;
                let avatar = self.handle.media.avatar(uri);
                // Accounts without joined rooms won't get a membership echo.
                self.handle.edit(|s| {
                    if let Some(identity) = &mut s.identity {
                        identity.avatar.clone_from(&avatar);
                    }
                });
                return Ok(json!(avatar));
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
            ensure!(!session.guest, "sign in to edit your room profile");
            let (field, value) = match edit {
                ProfileEdit::Read => {
                    let raw = super::rooms::link_content(&room, StateEventType::RoomMember, own.as_str()).await?;
                    let content: RoomMemberEventContent = serde_json::from_value(raw)?;
                    ensure!(content.membership == MembershipState::Join, "no editable room membership");
                    return Ok(json!({"name":content.displayname.unwrap_or_default(),
                    "avatar":self.handle.media.avatar(content.avatar_url), "canName":true, "canAvatar":true}));
                }
                ProfileEdit::Name(name) => {
                    ("displayname", Some(name.trim().to_owned()).filter(|v| !v.is_empty()))
                }
                ProfileEdit::Avatar(id) => {
                    ("avatar_url", match id {
                        Some(id) => Some(self.upload_avatar(client, &id, None).await?.to_string()),
                        None => None,
                    })
                }
                ProfileEdit::AvatarUrl(uri) => ("avatar_url", Some(uri.to_string())),
                ProfileEdit::Topic(_) => bail!("only rooms have topics"),
            };
            // An upload can outlast a profile change on another device. Merge
            // just this field into the latest joined membership, including extensions.
            let mut raw: Value = super::membership::check_current(&room, own, &MembershipState::Join)
                .await?
                .deserialize_as_unchecked()?;
            if let Some(value) = value {
                raw[field] = value.into();
            } else if let Some(map) = raw.as_object_mut() {
                map.remove(field);
            }
            let avatar = raw["avatar_url"].as_str().map(OwnedMxcUri::from);
            room.send_state_event_raw("m.room.member", own.as_str(), raw).await?;
            return Ok(json!(self.handle.media.avatar(avatar)));
        } else {
            let member = room
                .get_member_no_sync(own)
                .await?
                .context("room membership unavailable")?;
            let can_name = member.can_send_state(StateEventType::RoomName);
            let can_topic = member.can_send_state(StateEventType::RoomTopic);
            let can_avatar = !session.guest && member.can_send_state(StateEventType::RoomAvatar);
            match edit {
                ProfileEdit::Read => {
                    let events = json!({
                        "name": synced_event(&room, StateEventType::RoomName).await?,
                        "avatar": synced_event(&room, StateEventType::RoomAvatar).await?,
                        "topic": synced_event(&room, StateEventType::RoomTopic).await?,
                    });
                    // The SDK's display name trims explicit names and shortens aliases.
                    // Space settings need the full text, including any padding.
                    let explicit_name = room.name();
                    let has_name = explicit_name.is_some();
                    let name = match explicit_name {
                        Some(name) => name,
                        None if !room.is_space() => String::new(),
                        None => match room.canonical_alias() {
                            Some(alias) => alias.to_string(),
                            None => room.display_name().await?.to_string(),
                        },
                    };
                    let avatar = room.avatar_url();
                    // A state PUT can reach the server even if its response is lost.
                    let published = self.handle.media.room_avatar_upload(room.room_id())
                        .filter(|(_, uri)| avatar.as_ref() == Some(uri))
                        .map(|(draft, _)| draft);
                    return Ok(
                        json!({"name":name, "hasName":has_name, "topic":room.topic().unwrap_or_default(), "space":room.is_space(), "events":events,
                    "trustedRecipientOverride":room.trusted_recipient_override().await?,
                    "encryptionHelp":self.deployment.help_encryption_url.as_deref().unwrap_or("https://element.io/help#encryption"),
                    "reportEndpoint":self.deployment.bug_report_endpoint_url,
                    "avatar":self.handle.media.avatar(avatar), "publishedDraft":published,
                    "canName":can_name, "canTopic":can_topic, "canAvatar":can_avatar}),
                    );
                }
                ProfileEdit::Name(name) if can_name => {
                    let name = room_profile_name(&name, room.is_space()).to_owned();
                    let event = write_room_field(room, StateEventType::RoomName, json!({"name":name})).await?;
                    return Ok(json!({"event":event, "value":name}));
                }
                ProfileEdit::Topic(topic) if can_topic => {
                    // The Markdown renderer adds an HTML representation even for "".
                    let content = if topic.is_empty() {
                        RoomTopicEventContent::new(topic)
                    } else {
                        RoomTopicEventContent::markdown(topic)
                    };
                    let event = write_room_field(room, StateEventType::RoomTopic, serde_json::to_value(content)?).await?;
                    return Ok(json!({"event":event}));
                }
                ProfileEdit::Avatar(Some(id)) if can_avatar => {
                    let media = &self.handle.media;
                    let (uri, published) = match media.room_avatar_upload(room.room_id()) {
                        Some((draft, uri)) if draft == id => {
                            let event = published_avatar(&room, &uri).await?;
                            (uri, event)
                        }
                        _ => {
                            check_room_edit(&room, StateEventType::RoomAvatar).await?;
                            // Keep the SDK's five minute timeout for the bounded PNG.
                            let config = client.request_config().disable_retry().timeout(std::time::Duration::from_secs(300));
                            let uri = self.upload_avatar(client, &id, Some(config)).await?;
                            media.remember_room_avatar(&id, room.room_id(), &uri)?;
                            (uri, None)
                        }
                    };
                    let event = match published {
                        Some(event) => event,
                        None => write_room_field(room, StateEventType::RoomAvatar, json!({"url":uri})).await?,
                    };
                    return Ok(json!({"event":event, "value":media.avatar(Some(uri))}));
                }
                ProfileEdit::Avatar(None) if can_avatar => {
                    // The SDK's remove_avatar serializes {"url":null}. Element clears the event with {}.
                    let event = write_room_field(room, StateEventType::RoomAvatar, json!({})).await?;
                    return Ok(json!({"event":event, "value":null}));
                }
                ProfileEdit::AvatarUrl(uri) if can_avatar => {
                    write_room_field(room, StateEventType::RoomAvatar, json!({"url":uri})).await?;
                }
                _ => bail!("your role cannot change this room setting"),
            }
        }
        Ok(Value::Null)
    }
}

#[test]
fn only_room_names_use_javascript_trim() {
    let name = " \u{feff}\u{3000}Mint  garden\u{a0} ";
    assert_eq!(room_profile_name(name, false), "Mint  garden");
    assert_eq!(room_profile_name(name, true), name);
    assert_eq!(room_profile_name(" \u{85} ", false), "\u{85}");
    assert_eq!(room_profile_name("  ", false), "");
    assert_eq!(room_profile_name("  ", true), "  ");
}

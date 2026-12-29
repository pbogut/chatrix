use crate::backend::{Backend, Command, NewRoomAccess, State};
use anyhow::{Context, Result, ensure};
use std::{path::Path, time::Duration};

const PASSWORD: &str = "chatrix-test-password";

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "run scripts/test-synapse --guest-session"]
async fn guest_session_reads_public_history() -> Result<()> {
    use matrix_sdk::{
        config::SyncSettings,
        room::MessagesOptions,
        ruma::{
            api::client::room::create_room::v3::{Request, RoomPreset},
            events::room::message::RoomMessageEventContent,
            serde::Raw,
        },
    };
    let server = std::env::var("CHATRIX_TEST_SERVER")?;
    let owner_data = tempfile::tempdir()?;
    let owner = crate::session::Account::login(owner_data.path(), &server, "alice", PASSWORD).await?;
    let mut request = Request::new();
    request.preset = Some(RoomPreset::PublicChat);
    // Even when the room permits every member to edit access, guests need an account.
    request.power_level_content_override = Some(Raw::new(&serde_json::json!({
        "events": {"m.room.guest_access": 0, "m.room.history_visibility": 0, "m.room.join_rules": 0,
                   "m.room.canonical_alias": 0}
    }))?.cast_unchecked());
    request.initial_state = [
        ("m.room.guest_access", serde_json::json!({"guest_access":"can_join"})),
        ("m.room.history_visibility", serde_json::json!({"history_visibility":"world_readable"})),
    ].into_iter().map(|(kind, content)| Raw::new(&serde_json::json!({
        "type":kind, "state_key":"", "content":content,
    })).map(|raw| raw.cast_unchecked())).collect::<Result<_, _>>()?;
    let room = owner.client.create_room(request).await?;
    let event = room.send(RoomMessageEventContent::text_plain("GuestMarigold")).await?;
    let guest_data = tempfile::tempdir()?;
    let guest = crate::session::NewSession::guest(guest_data.path(), &server).await?;
    ensure!(guest.guest, "guest marker missing");
    let user = guest.client.user_id().context("missing guest user")?.to_owned();
    let preview = guest.client.send(
        matrix_sdk::ruma::api::client::message::get_message_events::v3::Request::backward(
            room.room_id().to_owned(),
        ),
    ).await?;
    ensure!(preview.chunk.iter().any(|entry| entry.get_field::<String>("event_id").ok().flatten().as_deref()
        == Some(event.response.event_id.as_str())), "unjoined public history missing");
    ensure!(guest.client.get_room(room.room_id()).is_none(), "preview created local membership");
    let members = owner.client.send(
        matrix_sdk::ruma::api::client::membership::get_member_events::v3::Request::new(room.room_id().to_owned()),
    ).await?;
    ensure!(!members.chunk.iter().any(|entry| entry.get_field::<String>("state_key").ok().flatten().as_deref()
        == Some(user.as_str())), "preview published guest membership");
    println!("PASS: a guest read world-readable history without creating local or server membership.");
    let mut request = Request::new();
    request.preset = Some(RoomPreset::PublicChat);
    request.initial_state = vec![Raw::new(&serde_json::json!({
        "type":"m.room.history_visibility", "state_key":"", "content":{"history_visibility":"world_readable"},
    }))?.cast_unchecked()];
    let linked = owner.client.create_room(request).await?;
    let before = linked.send(RoomMessageEventContent::text_plain("BeforeMarker")).await?;
    let marker = linked.send(RoomMessageEventContent::text_plain("PreviewMarker")).await?;
    let after = linked.send(RoomMessageEventContent::text_plain("AfterMarker")).await?;
    for index in 0..40 {
        linked.send(RoomMessageEventContent::text_plain(format!("Later{index:02}"))).await?;
    }
    let mut request = matrix_sdk::ruma::api::client::context::get_context::v3::Request::new(
        linked.room_id().to_owned(), marker.response.event_id.clone(),
    );
    request.limit = 4u32.into();
    let context = guest.client.send(request).await?;
    ensure!(context.event.as_ref().and_then(|event| event.get_field::<String>("event_id").ok().flatten())
        .as_deref() == Some(marker.response.event_id.as_str()), "linked event missing from public context");
    ensure!(context.events_before.iter().any(|event| event.get_field::<String>("event_id").ok().flatten()
        .as_deref() == Some(before.response.event_id.as_str())), "earlier context missing");
    ensure!(context.events_after.iter().any(|event| event.get_field::<String>("event_id").ok().flatten()
        .as_deref() == Some(after.response.event_id.as_str())), "later context missing");
    ensure!(guest.client.get_room(linked.room_id()).is_none(), "context created an SDK room");
    let members = owner.client.send(
        matrix_sdk::ruma::api::client::membership::get_member_events::v3::Request::new(linked.room_id().to_owned()),
    ).await?;
    ensure!(!members.chunk.iter().any(|entry| entry.get_field::<String>("state_key").ok().flatten().as_deref()
        == Some(user.as_str())), "context published guest membership");
    println!("PASS: an unjoined guest read an older linked event with surrounding messages without creating an SDK room or membership.");
    use matrix_sdk::ruma::api::client::peeking::listen_to_new_events::v3::Request as PeekRequest;
    let mut request = PeekRequest::new(linked.room_id().to_owned());
    request.timeout = Some(Duration::from_millis(1));
    let initial = guest.client.send(request).await?;
    let streamed = linked.send(RoomMessageEventContent::text_plain("StreamLive")).await?;
    let edit = linked.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.text", "body":"* StreamEdited",
        "m.new_content":{"msgtype":"m.text", "body":"StreamEdited"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":streamed.response.event_id},
    })).await?;
    let redaction = linked.redact(&streamed.response.event_id, None, None).await?;
    let mut request = PeekRequest::new(linked.room_id().to_owned());
    request.from = Some(initial.end.context("missing public stream cursor")?);
    request.timeout = Some(Duration::from_millis(1));
    let streamed_page = guest.client.send(request).await?;
    for event_id in [&streamed.response.event_id, &edit.response.event_id, &redaction.event_id] {
        ensure!(streamed_page.chunk.iter().any(|entry| entry.get_field::<String>("event_id").ok().flatten().as_deref()
            == Some(event_id.as_str())), "public stream missed {event_id}");
    }
    ensure!(guest.client.get_room(linked.room_id()).is_none(), "stream created an SDK room");
    let members = owner.client.send(
        matrix_sdk::ruma::api::client::membership::get_member_events::v3::Request::new(linked.room_id().to_owned()),
    ).await?;
    ensure!(!members.chunk.iter().any(|entry| entry.get_field::<String>("state_key").ok().flatten().as_deref()
        == Some(user.as_str())), "stream published guest membership");
    println!("PASS: an unjoined guest streamed new messages, edits and redactions through /events without creating an SDK room or membership.");
    guest.client.join_room_by_id(room.room_id()).await?;
    // Give the guest real targets and enough power for every moderation action.
    let member_data = tempfile::tempdir()?;
    let member = crate::session::NewSession::guest(member_data.path(), &server).await?;
    member.client.join_room_by_id(room.room_id()).await?;
    owner.client.sync_once(SyncSettings::default()).await?;
    let powers = room.update_power_levels(vec![(&user, 100.into())]).await?;
    let mut request = Request::new();
    request.preset = Some(RoomPreset::PublicChat);
    request.creation_content = Some(Raw::new(&serde_json::json!({"type":"m.space"}))?.cast_unchecked());
    request.initial_state = vec![Raw::new(&serde_json::json!({
        "type":"m.room.guest_access", "state_key":"", "content":{"guest_access":"can_join"},
    }))?.cast_unchecked()];
    let space = owner.client.create_room(request).await?;
    guest.client.join_room_by_id(space.room_id()).await?;
    owner.client.sync_once(SyncSettings::default()).await?;
    space.update_power_levels(vec![(&user, 100.into())]).await?;
    let child = space.send_state_event_raw("m.space.child", room.room_id().as_str(),
        serde_json::json!({"via":["chatrix.test"]})).await?;
    room.ban_user(matrix_sdk::ruma::user_id!("@fern:chatrix.test"), None).await?;
    room.send_state_event_raw("m.room.join_rules", "", serde_json::json!({"join_rule":"knock"})).await?;
    let bob_data = tempfile::tempdir()?;
    let bob = crate::session::Account::login(bob_data.path(), &server, "bob", PASSWORD).await?;
    bob.client.knock(room.room_id().to_owned().into(), None, vec![]).await?;
    guest.client.sync_once(SyncSettings::default()).await?;
    drop(guest);
    let restored = crate::session::Account::restore(guest_data.path(), true).await?.context("missing guest session")?;
    ensure!(restored.guest && restored.client.user_id() == Some(user.as_ref()), "guest session changed");
    restored.client.sync_once(SyncSettings::default()).await?;
    let joined = restored.client.get_room(room.room_id()).context("guest room was not restored")?;
    let history = joined.messages(MessagesOptions::backward()).await?;
    ensure!(history.chunk.iter().any(|entry| entry.raw().get_field::<String>("event_id").ok().flatten().as_deref()
        == Some(event.response.event_id.as_str())), "public history missing");
    println!("PASS: a guest joined a public room, restored the same guest session and read its history.");
    drop(joined);
    drop(restored);
    let deployment = serde_json::from_value(serde_json::json!({
        "show_labs_settings":true, "features":{"feature_mjolnir":true, "feature_ask_to_join":true}
    }))?;
    let (backend, _) = Backend::start(
        guest_data.path().to_owned(), deployment, &tokio::runtime::Handle::current(),
    );
    wait(&backend, "restored guest room", |s| s.rooms.iter().any(|r| r.id == room.room_id().as_str())).await?;
    backend.request(Command::SelectRoom(room.room_id().to_string())).await?;
    wait(&backend, "guest message", |s| s.rows.iter().any(|r| r.body == "GuestMarigold")).await?;
    check_guest_moderation(&backend, &room, member.client.user_id().unwrap(), &powers.event_id).await?;
    let row = backend.state.read().unwrap().rows.iter().find(|r| r.body == "GuestMarigold").unwrap().id.clone();
    use crate::backend::{EditTarget, MessageAction, People, ProfileEdit, RoomAction};
    wait(&backend, "guest space child", |s| s.rooms.iter().any(|r| r.id == space.room_id().as_str()
        && r.child_links.contains_key(room.room_id().as_str()) && !r.can_manage_children)).await?;
    for link in [None, Some(crate::backend::SpaceLink { suggested: true, order: None })] {
        let error = backend.request(Command::Room(RoomAction::SetSpaceChild {
            parent: space.room_id().to_string(), child: room.room_id().to_string(), link,
            expected: child.event_id.to_string(),
        })).await.expect_err("guest changed a space child");
        ensure!(error.to_string() == "sign in to change space children", "{error}");
    }
    let state = owner.client.send(matrix_sdk::ruma::api::client::state::get_state_events::v3::Request::new(
        space.room_id().to_owned())).await?.room_state;
    ensure!(state.iter().any(|e| e.get_field::<String>("event_id").ok().flatten().as_deref()
        == Some(child.event_id.as_str())));
    println!("PASS: a level 100 guest saw a read-only space. Edit and removal kept the original child event.");
    for edit in [ProfileEdit::Name("Marigold".into()), ProfileEdit::Avatar(None)] {
        let error = backend.request(Command::EditProfile(
            EditTarget::Membership(room.room_id().to_string()), edit,
        )).await.expect_err("guest changed the room profile");
        ensure!(error.to_string() == "sign in to edit your room profile", "{error}");
    }
    println!("PASS: the backend rejected guest room profile name and picture changes.");
    for (key, value) in [("guests", "false"), ("history", "shared"), ("join", "invite"), ("encryption", "enable")] {
        let error = backend.request(Command::Room(RoomAction::Access {
            room: room.room_id().to_string(), key: key.into(), value: value.into(),
        })).await.expect_err("guest changed room access");
        ensure!(error.to_string() == "sign in to change room access", "{key}: {error}");
    }
    println!("PASS: Chatrix rejected guest edits to guest access, history, join rules and encryption before checking room powers.");
    for action in ["main", "clear", "advertise", "unlist", "add", "delete"] {
        let error = backend.request(Command::Room(RoomAction::Addresses {
            room: room.room_id().to_string(), action: action.into(),
            address: if action == "add" { "fern" } else { "#fern:chatrix.test" }.into(),
        })).await.expect_err("guest changed room addresses");
        ensure!(error.to_string() == "sign in to change room addresses", "{action}: {error}");
    }
    println!("PASS: Chatrix rejected guest main, alternative and local address changes at power 100.");
    for action in [
        MessageAction::Reply("Guest reply".into(), false, None),
        MessageAction::Thread("Guest thread".into(), false, None),
        MessageAction::React("🌻".into()),
        MessageAction::Forward(room.room_id().to_string()),
        MessageAction::Report("Guest report".into()),
        MessageAction::Vote(vec!["yes".into()]),
    ] {
        let error = backend.request(Command::Message {
            room: room.room_id().to_string(), row: row.clone(), action,
        }).await.expect_err("guest message write accepted");
        ensure!(error.to_string().contains("sign in to interact with messages"), "{error}");
    }
    let error = backend.request(Command::SetPin(room.room_id().to_string(), event.response.event_id.to_string(), true))
        .await.expect_err("guest pin accepted");
    ensure!(error.to_string().contains("sign in to pin messages"), "{error}");
    let error = backend.request(Command::Room(crate::backend::RoomAction::Knock(
        room.room_id().to_string(), "Guest request".into(), None,
    ))).await.expect_err("guest membership request accepted");
    ensure!(error.to_string().contains("sign in to request room membership"), "{error}");
    println!("PASS: guest membership requests were rejected by the backend before publishing a knock.");
    let target = owner.client.user_id().unwrap().to_string();
    for action in [
        People::OpenChat(target.clone()),
        People::FirstMessage { recipients: vec![target.clone()], text: "Hello".into() },
        People::FirstMessage { recipients: vec![target, "@bob:chatrix.test".into()], text: "Hello".into() },
    ] {
        let error = backend.request(Command::People(action))
            .await.expect_err("guest DM accepted");
        ensure!(error.to_string().contains("sign in to start a chat"), "{error}");
    }
    println!("PASS: the backend rejected guest DM creation and group invitations.");
    for (command, reason) in [
        (Command::Room(RoomAction::Create {
            name: "Guest room".into(), access: NewRoomAccess::Preset { public: false }, encrypted: false, federate: true, topic: None,
        }), "create a room"),
        (Command::Room(RoomAction::CreateSpace {
            name: "Guest space".into(), public: false, alias: String::new(),
            topic: String::new(), parent: None, members_can_join: false,
        }), "create a space"),
        (Command::Room(RoomAction::EditDirectoryServer {
            server: matrix_sdk::ruma::ServerName::parse("garden.test")?, add: true,
        }), "edit directory servers"),
        (Command::Room(RoomAction::DirectoryVisibility {
            room: room.room_id().to_string(), published: Some(true),
        }), "change directory visibility"),
        (Command::ClearRoomSearches, "clear recent searches"),
        (Command::ChangePassword("current".into(), "new".into()), "change your password"),
        (Command::EditProfile(EditTarget::Account, ProfileEdit::Name("Iris".into())), "change your display name"),
        (Command::EditProfile(EditTarget::Account, ProfileEdit::Avatar(None)), "change your picture"),
        (Command::AccountIdentifiers(
            matrix_sdk::ruma::thirdparty::Medium::Email,
            crate::backend::IdentifierEdit::Remove("guest@chatrix.test".into()),
        ), "manage contact details"),
        (Command::AccountPreference("mjolnirRooms".into(), "[]".into()), "edit account settings"),
        (Command::AccountPreference("mjolnirPersonalRoom".into(), String::new()), "edit account settings"),
        (Command::AccountPreference("hideJoinLeaves".into(), "true".into()), "edit account settings"),
    ] {
        let error = backend.request(command).await.expect_err("guest write accepted");
        ensure!(error.to_string() == format!("sign in to {reason}"), "{error}");
    }
    for (command, reason) in [
        (Command::SubscribePolicy(room.room_id().to_string(), true), "moderation lists are disabled"),
        (Command::EditPersonalRule("@bot:*".into(), true), "moderation lists are disabled"),
        (Command::Appearance("feature_bridge_state".into(), "true".into()), "experimental settings are unavailable"),
        (Command::DesktopNotifications("feature_notification_settings2".into(), Some(true)), "notification settings beta is unavailable"),
    ] {
        let error = backend.request(command).await.expect_err("guest changed Labs settings");
        ensure!(error.to_string() == reason, "{error}");
    }
    println!("PASS: guests could not write Labs settings or moderation lists even when the deployment enabled Mjolnir.");
    for scope in ["personal", "shared"] {
        let error = backend.request(Command::RoomTimelineSettings {
            room:room.room_id().to_string(), scope:scope.into(), key:"hideJoinLeaves".into(), value:"true".into(),
        }).await.expect_err("guest changed synced timeline settings");
        ensure!(error.to_string() == "sign in to edit synced timeline settings", "{error}");
    }
    println!("PASS: guest timeline changes were rejected at account, personal-room and shared-room scope.");
    backend.request(Command::SelectSearchResult(room.room_id().to_string())).await?;
    println!("PASS: a guest opened an existing room from search. The backend rejected room and space creation, directory edits and clearing account searches.");
    let error = backend.request(Command::Room(crate::backend::RoomAction::JoinLinkedRoom(
        room.room_id().to_string(),
    ))).await.expect_err("guest linked-room join accepted");
    ensure!(error.to_string().contains("sign in to join a linked room"), "{error}");
    println!("PASS: linked-room join commands required authentication for guests.");
    let link = backend.request(Command::Message {
        room: room.room_id().to_string(), row, action: MessageAction::Permalink,
    }).await?;
    ensure!(link.as_str().is_some_and(|link| link.contains(event.response.event_id.as_str())));
    println!("PASS: guest message writes were rejected before enqueueing; reading and copying a permalink remained available.");
    let mut request = Request::new();
    request.preset = Some(RoomPreset::PublicChat);
    request.initial_state = vec![Raw::new(&serde_json::json!({
        "type":"m.room.history_visibility", "state_key":"", "content":{"history_visibility":"world_readable"},
    }))?.cast_unchecked()];
    let public = owner.client.create_room(request).await?;
    for index in 0..31 {
        let content = if index == 30 {
            RoomMessageEventContent::text_html("SecretBlossom", "<span data-mx-spoiler>SecretBlossom</span>")
        } else {
            RoomMessageEventContent::text_plain(format!("Preview{index:02}"))
        };
        let sent = public.send(content).await?;
        if index == 15 { public.redact(&sent.response.event_id, None, None).await?; }
    }
    backend.request(Command::Room(RoomAction::OpenLink(format!(
        "https://matrix.to/#/{}/{}", linked.room_id(), marker.response.event_id,
    )))).await?;
    let context = backend.request(Command::Room(RoomAction::PreviewLinkedRoomEvent {
        room: linked.room_id().to_string(), event: marker.response.event_id.to_string(),
    })).await?;
    let messages = context["messages"].as_array().context("event preview missing")?;
    let bodies: Vec<_> = messages.iter().filter_map(|message| message["body"].as_str()).collect();
    ensure!(bodies.starts_with(&["BeforeMarker", "PreviewMarker", "AfterMarker"]), "context order changed: {bodies:?}");
    ensure!(context["focus"] == marker.response.event_id.as_str(), "context focus missing");
    ensure!(messages.iter().all(|message| message.as_object().is_some_and(|fields| fields.len() == 11)),
        "event preview exposed extra fields");
    let stale = backend.request(Command::Room(RoomAction::PreviewLinkedRoomEvent {
        room: linked.room_id().to_string(), event: after.response.event_id.to_string(),
    })).await.expect_err("stale event link accepted");
    ensure!(stale.to_string().contains("event link changed"), "{stale}");
    let members = owner.client.send(
        matrix_sdk::ruma::api::client::membership::get_member_events::v3::Request::new(linked.room_id().to_owned()),
    ).await?;
    ensure!(!members.chunk.iter().any(|entry| entry.get_field::<String>("state_key").ok().flatten().as_deref()
        == Some(user.as_str())), "event preview API joined the room");
    println!("PASS: the event-preview API returned chronological display text and the linked target without membership, and rejected a different event ID.");
    backend.request(Command::Room(RoomAction::OpenLink(format!("https://matrix.to/#/{}", public.room_id())))).await?;
    let page = backend.request(Command::Room(RoomAction::PreviewLinkedRoomMessages {
        room: public.room_id().to_string(), before: None,
    })).await?;
    let messages = page["messages"].as_array().context("preview messages missing")?;
    ensure!(messages.len() == 30 && messages[0]["body"] == "Preview01", "preview order or page size changed");
    ensure!(messages[29]["body"] == "[Spoiler]" && !page.to_string().contains("SecretBlossom"), "preview revealed a spoiler");
    ensure!(messages[29]["formattedBody"].as_str().is_some_and(|html| html.contains("[Spoiler]")),
        "formatted preview did not conceal the spoiler");
    ensure!(messages.iter().any(|message| message["body"] == "Removed message"), "redacted preview missing");
    let earlier = backend.request(Command::Room(RoomAction::PreviewLinkedRoomMessages {
        room: public.room_id().to_string(), before: Some(page["next"].as_str().context("missing preview cursor")?.into()),
    })).await?;
    ensure!(earlier["messages"].as_array().is_some_and(|messages| messages.len() == 1 && messages[0]["body"] == "Preview00"),
        "earlier preview missing or duplicated");
    let members = owner.client.send(
        matrix_sdk::ruma::api::client::membership::get_member_events::v3::Request::new(public.room_id().to_owned()),
    ).await?;
    ensure!(!members.chunk.iter().any(|entry| entry.get_field::<String>("state_key").ok().flatten().as_deref()
        == Some(user.as_str())), "preview API joined the room");
    ensure!(!backend.state.read().unwrap().rooms.iter().any(|room| room.id == public.room_id().as_str()),
        "preview API added a room to the joined list");
    println!("PASS: the preview API paged through 31 unjoined messages, concealed spoilers and removed text, and created no membership.");
    let spoiler = &messages[29];
    let spoiler_id = spoiler["eventId"].as_str().unwrap();
    let version = spoiler["version"].as_str().unwrap();
    let key = spoiler["spoilers"][0]["key"].as_str().context("missing preview spoiler control")?;
    let reveal = |revealed| Command::Room(RoomAction::PreviewLinkedRoomSpoilers {
        room: public.room_id().to_string(), event: spoiler_id.into(), version: version.into(), revealed,
    });
    let shown = backend.request(reveal(vec![key.into()])).await?;
    ensure!(shown["formattedBody"].as_str().is_some_and(|html| html.contains("SecretBlossom")),
        "explicit reveal did not return spoiler text");
    let hidden = backend.request(reveal(vec![])).await?;
    ensure!(!hidden.to_string().contains("SecretBlossom"), "concealed response retained hidden text");
    public.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.text", "body":"* SecretChanged",
        "m.new_content":{"msgtype":"m.text", "body":"SecretChanged", "format":"org.matrix.custom.html",
            "formatted_body":"<span data-mx-spoiler>SecretChanged</span>"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":spoiler_id},
    })).await?;
    let error = backend.request(reveal(vec![key.into()])).await.expect_err("stale spoiler version revealed");
    ensure!(error.to_string().contains("preview message changed"), "{error}");
    println!("PASS: the shared preview API revealed and concealed a spoiler, then rejected reveal after a hidden-only edit changed its version.");
    let mut png = std::io::Cursor::new(Vec::new());
    image::RgbImage::from_pixel(96, 64, image::Rgb([54u8, 162, 107]))
        .write_to(&mut png, image::ImageFormat::Png)?;
    let original_image = png.into_inner();
    let upload = owner.client.media().upload(&mime::IMAGE_PNG, original_image.clone(), None).await?;
    let thumbnail_uri = upload.content_uri.clone();
    let picture = public.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.image", "body":"PreviewPicture", "url":upload.content_uri,
        "info":{"w":96,"h":64,"mimetype":"image/png"},
    })).await?;
    let page = backend.request(Command::Room(RoomAction::PreviewLinkedRoomMessages {
        room: public.room_id().to_string(), before: None,
    })).await?;
    let image = page["messages"].as_array().unwrap().iter()
        .find(|message| message["eventId"] == picture.response.event_id.as_str()).context("image preview missing")?;
    let image_id = image["image"]["id"].as_str().context("image media handle missing")?;
    ensure!(image["image"]["dimensions"] == serde_json::json!([96,64]), "image dimensions missing");
    ensure!(!image.to_string().contains("mxc://") && image.get("url").is_none(), "raw image source exposed");
    wait(&backend, "guest preview thumbnail", |_| backend.media.thumbnail(image_id).is_some()).await?;
    backend.request(Command::Room(RoomAction::PreparePreviewImage {
        room: public.room_id().to_string(), event: picture.response.event_id.to_string(),
    })).await?;
    wait(&backend, "full-size guest image", |_| serde_json::json!(backend.media.viewer_image(image_id, None, 0))["asset"].is_string()).await?;
    let file = backend.media.image_download(image_id, "../Preview.png").context("preview download missing")?;
    ensure!(file.name == "Preview.png", "preview filename retained a path");
    let saved = guest_data.path().join("preview-original.png");
    backend.media.save_download(backend.media.session_id().context("missing media session")?, file, saved.clone()).await?;
    ensure!(std::fs::read(saved)? == original_image, "preview download changed original bytes");
    println!("PASS: an unjoined guest saved original image bytes with a sanitized suggested filename.");
    let original_file = b"Preview file bytes.\nKeep this trailing newline.\n".to_vec();
    let upload = owner.client.media().upload(&mime::TEXT_PLAIN, original_file.clone(), None).await?;
    let document = public.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.file", "body":"Preview file caption", "filename":"../PreviewNotes.txt", "url":upload.content_uri,
        "info":{"mimetype":"text/plain", "size":original_file.len()},
    })).await?;
    let fetch_file = || Command::Room(RoomAction::PreviewLinkedRoomFile {
        room:public.room_id().to_string(), event:document.response.event_id.to_string(),
    });
    let message = backend.request(fetch_file()).await?;
    ensure!(message["file"]["name"] == "PreviewNotes.txt" && message["file"]["size"] == original_file.len()
        && message["file"]["mimeType"] == "text/plain", "file preview metadata missing");
    ensure!(!message.to_string().contains("mxc://"), "file preview exposed its source");
    let file = backend.media.registered_download(message["file"]["id"].as_str().context("missing file handle")?)
        .context("missing registered file")?;
    let saved = guest_data.path().join("preview-notes.txt");
    backend.media.save_download(backend.media.session_id().context("missing media session")?, file, saved.clone()).await?;
    ensure!(std::fs::read(saved)? == original_file, "file preview download changed original bytes");
    public.redact(&document.response.event_id, None, None).await?;
    backend.request(fetch_file()).await.expect_err("redacted file preview remained downloadable");
    println!("PASS: an unjoined guest read file metadata and saved original bytes through an opaque handle; redaction rejected another download request.");
    let clip = public.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.video", "body":"PreviewClip.mp4", "url":"mxc://chatrix.test/unfetched-video",
        "info":{"mimetype":"video/mp4", "duration":30000, "w":320, "h":180,
            "thumbnail_url":thumbnail_uri, "thumbnail_info":{"mimetype":"image/png", "w":96, "h":64}},
    })).await?;
    let video = backend.request(Command::Room(RoomAction::PreviewLinkedRoomVideo {
        room:public.room_id().to_string(), event:clip.response.event_id.to_string(),
    })).await?;
    ensure!(video["video"]["dimensions"] == serde_json::json!([320,180])
        && video["video"]["durationMs"] == 30000
        && video["video"]["thumbnail"]["dimensions"] == serde_json::json!([96,64]), "video preview metadata missing");
    ensure!(!video.to_string().contains("mxc://"), "video preview exposed a source");
    let thumbnail = video["video"]["thumbnail"]["id"].as_str().context("missing video thumbnail handle")?;
    wait(&backend, "unjoined video thumbnail", |_| backend.media.thumbnail(thumbnail).is_some()).await?;
    println!("PASS: an unjoined guest fetched a video thumbnail through an opaque handle without fetching its video source.");
    let waveform: Vec<u32> = [0, 512, 2048].into_iter().flat_map(|amplitude| [amplitude; 39]).collect();
    let recording = crate::media::voice::Clip::encode(vec![0.; 9 * 48000], 48000)?;
    let upload = owner.client.media().upload(&"audio/ogg".parse()?, recording.bytes.to_vec(), None).await?;
    let voice_content = serde_json::json!({
        "msgtype":"m.audio", "body":"PreviewVoice.ogg", "url":upload.content_uri,
        "org.matrix.msc1767.audio":{"duration":9000,"waveform":waveform}, "org.matrix.msc3245.voice":{},
    });
    let voice = public.send_raw("m.room.message", voice_content.clone()).await?;
    let fetch_voice = || Command::Room(RoomAction::PreviewLinkedRoomAudio {
        room:public.room_id().to_string(), event:voice.response.event_id.to_string(),
    });
    let message = backend.request(fetch_voice()).await?;
    let samples = message["audio"]["waveform"].as_array().context("missing voice waveform")?;
    ensure!(samples.len() == 39 && samples[0] == 0.0 && samples[13] == 0.5 && samples[38] == 1.0,
        "voice waveform was not bounded, resampled and normalized");
    ensure!(message["audio"]["durationMs"] == 9000 && message["audio"]["voice"] == true,
        "voice fallback duration missing");
    ensure!(!message.to_string().contains("mxc://"), "voice waveform exposed its source");
    let voice_id = voice.response.event_id.as_str();
    let target = |id: Option<&str>| backend.state.read().unwrap().preview_audio_target(public.room_id().as_str(), voice_id, id)
        .context("missing preview audio target");
    let original = target(message["audio"]["id"].as_str())?;
    let seek = |target| Command::Room(RoomAction::SeekPreviewAudio { target, position: 5000 });
    backend.request(seek(original.clone())).await?;
    wait(&backend, "paused guest voice seek", |_| backend.media.audio_playback(None)["status"] == "paused").await?;
    ensure!(backend.media.audio_playback(None)["positionMs"] == 5000, "wrong guest seek position");
    let mut stale = original.clone();
    stale.generation = stale.generation.wrapping_sub(1);
    backend.request(seek(stale)).await.expect_err("stale preview generation accepted");
    let mut stale = original.clone();
    stale.id = "different-session".into();
    backend.request(seek(stale)).await.expect_err("stale preview media handle accepted");
    ensure!(backend.media.audio_playback(None)["positionMs"] == 5000, "stale request changed valid playback");
    backend.request(Command::MediaEventOverrides(serde_json::json!({voice_id:false}).to_string())).await?;
    backend.request(seek(original.clone())).await.expect_err("hidden audio accepted");
    ensure!(backend.media.audio_playback(None).is_null(), "hidden preview remained active");
    backend.request(Command::MediaEventOverrides("null".into())).await?;
    let file = backend.media.registered_download(&original.id).context("missing preview audio")?;
    ensure!(backend.media.audio_playback(Some((&original.room, voice_id, &file))).is_null(),
        "restoring visibility brought back a hidden voice position");
    backend.state.write().unwrap().ignored_users.push(message["sender"].as_str().unwrap().into());
    backend.request(seek(original.clone())).await.expect_err("ignored sender accepted");
    backend.state.write().unwrap().ignored_users.clear();
    let mut without_waveform = voice_content;
    without_waveform["org.matrix.msc1767.audio"] = serde_json::json!({"duration":9000});
    public.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.audio", "body":"* PreviewVoice.ogg",
        "m.new_content":without_waveform,
        "m.relates_to":{"rel_type":"m.replace", "event_id":voice.response.event_id},
    })).await?;
    ensure!(backend.request(fetch_voice()).await?["audio"]["waveform"] == serde_json::json!([]),
        "edited voice retained its old waveform");
    backend.request(seek(original.clone())).await?;
    let mut replacement = without_waveform.clone();
    replacement["url"] = serde_json::json!("mxc://chatrix.test/replacement-voice");
    public.send_raw("m.room.message", serde_json::json!({
        "msgtype":"m.audio", "body":"* PreviewVoice.ogg", "m.new_content":replacement,
        "m.relates_to":{"rel_type":"m.replace", "event_id":voice_id},
    })).await?;
    backend.request(seek(original.clone())).await.expect_err("replaced preview source accepted");
    ensure!(backend.media.audio_playback(None).is_null(), "old audio remained active after replacement");
    let updated = backend.request(fetch_voice()).await?;
    ensure!(target(Some(&original.id)).is_err() && target(None).is_err(), "stale mod control retargeted to replacement");
    let edited = target(updated["audio"]["id"].as_str())?;
    ensure!(edited.id != original.id, "replacement retained the old handle");
    // The edit points to a missing MXC, but the event itself remains readable.
    backend.request(seek(edited.clone())).await?;
    wait(&backend, "missing preview media", |_| backend.media.audio_playback(None)["status"] == "failed").await?;
    ensure!(backend.media.audio_playback(None)["positionMs"] == 0, "missing media retained the seek offset");
    backend.media.stop_playback();
    let missing = backend.media.registered_download(&edited.id).context("missing edited audio handle")?;
    ensure!(backend.media.audio_playback(Some((&edited.room, voice_id, &missing))).is_null(),
        "failed media download left Resume available");
    public.redact(&voice.response.event_id, None, None).await?;
    backend.request(seek(edited.clone())).await.expect_err("redacted preview seek accepted");
    backend.request(Command::Room(RoomAction::TogglePreviewAudio(edited))).await.expect_err("redacted preview resumed");
    println!("PASS: an unjoined guest sought to five seconds. Stale routes, hidden media, ignored senders, replacements and redactions blocked playback.");
    println!("PASS: preview voice metadata normalized 117 amplitudes into 39 bounded bars, used the voice duration fallback, concealed the source and removed an edited waveform.");
    public.redact(&picture.response.event_id, None, None).await?;
    wait(&backend, "redacted preview viewer target", |state| state.preview_images.get(picture.response.event_id.as_str())
        .is_some_and(|message| message["image"].is_null())).await?;
    backend.request(Command::Room(RoomAction::PreparePreviewImage {
        room: public.room_id().to_string(), event: picture.response.event_id.to_string(),
    })).await.expect_err("redacted preview image opened");
    let members = owner.client.send(
        matrix_sdk::ruma::api::client::membership::get_member_events::v3::Request::new(public.room_id().to_owned()),
    ).await?;
    ensure!(!members.chunk.iter().any(|entry| entry.get_field::<String>("state_key").ok().flatten().as_deref()
        == Some(user.as_str())), "image preview created membership");
    ensure!(!backend.state.read().unwrap().rooms.iter().any(|room| room.id == public.room_id().as_str()),
        "image preview created a joined room");
    println!("PASS: an unjoined guest fetched thumbnail and full-size images through an opaque media handle; live redaction invalidated the viewer target without exposing its MXC source or creating membership.");
    wait(&backend, "native preview snapshot", |s| s.preview_update.as_ref().is_some_and(|update|
        update.page.as_ref().is_some_and(|page| page["messages"].as_array().is_some_and(|messages|
            messages.iter().any(|message| message["body"] == "Preview29"))))).await?;
    let revision = backend.state.read().unwrap().preview_update.as_ref().unwrap().revision;
    let live = public.send(RoomMessageEventContent::text_plain("PreviewLive")).await?;
    wait(&backend, "live public preview", |s| s.preview_update.as_ref().is_some_and(|update|
        update.revision > revision && update.page.as_ref().is_some_and(|page|
            page["messages"].as_array().is_some_and(|messages|
                messages.iter().any(|message| message["body"] == "PreviewLive"))))).await?;
    public.redact(&live.response.event_id, None, None).await?;
    wait(&backend, "redacted live public preview", |s| s.preview_update.as_ref().is_some_and(|update|
        update.page.as_ref().is_some_and(|page| page["messages"].as_array().is_some_and(|messages|
            messages.iter().any(|message| message["eventId"] == live.response.event_id.as_str()
                && message["body"] == "Removed message"))))).await?;
    let last = public.send_raw("m.room.message", without_waveform).await?;
    let last_id = last.response.event_id.as_str();
    let last_message = backend.request(Command::Room(RoomAction::PreviewLinkedRoomAudio {
        room:original.room.clone(), event:last_id.into(),
    })).await?;
    let last_target = backend.state.read().unwrap().preview_audio_target(
        &original.room, last_id, last_message["audio"]["id"].as_str(),
    ).context("missing last preview target")?;
    backend.request(seek(last_target.clone())).await?;
    wait(&backend, "paused before losing history access", |_| backend.media.audio_playback(None)["status"] == "paused").await?;
    public.send_state_event_raw("m.room.history_visibility", "", serde_json::json!({"history_visibility":"joined"})).await?;
    backend.request(seek(last_target.clone())).await.expect_err("seek accepted after history access was lost");
    backend.request(Command::Room(RoomAction::TogglePreviewAudio(last_target))).await.expect_err("inaccessible audio resumed");
    ensure!(backend.media.audio_playback(Some((&original.room, last_id, &file))).is_null(),
        "lost history access retained a voice position");
    println!("PASS: losing access to public history blocked seeking and cleared the paused recording.");
    backend.request(Command::ShowRoomListPage(crate::backend::RoomListPage::Rooms)).await?;
    backend.request(seek(original)).await.expect_err("seek accepted after closing the preview");
    public.send(RoomMessageEventContent::text_plain("AfterPreviewClosed")).await?;
    tokio::time::sleep(Duration::from_secs(6)).await;
    ensure!(backend.state.read().unwrap().preview_update.is_none(), "closed preview received an update");
    ensure!(backend.state.read().unwrap().preview_images.is_empty(), "closed preview retained viewer targets");
    println!("PASS: one native preview watcher received new and redacted public text; closing the link cleared its snapshot and stopped publication.");
    let private = owner.client.create_room(Request::new()).await?;
    let secret = private.send(RoomMessageEventContent::text_plain("PrivateMarker")).await?;
    backend.request(Command::Room(RoomAction::OpenLink(format!(
        "https://matrix.to/#/{}/{}", private.room_id(), secret.response.event_id,
    )))).await?;
    backend.request(Command::Room(RoomAction::PreviewLinkedRoomEvent {
        room: private.room_id().to_string(), event: secret.response.event_id.to_string(),
    })).await.expect_err("private event context exposed to a guest");
    let stale = backend.request(Command::Room(RoomAction::PreviewLinkedRoomMessages {
        room: public.room_id().to_string(), before: None,
    })).await.expect_err("stale preview accepted");
    ensure!(stale.to_string().contains("room link changed"), "{stale}");
    backend.request(Command::Room(RoomAction::PreviewLinkedRoomMessages {
        room: private.room_id().to_string(), before: None,
    })).await.expect_err("private history exposed to a guest");
    println!("PASS: stale preview requests were rejected, and the homeserver denied private history to the guest.");
    backend.request(Command::Room(backend.leave_action(room.room_id().as_str(), None)?)).await?;
    let membership = owner.client.send(
        matrix_sdk::ruma::api::client::state::get_state_event_for_key::v3::Request::new(
            room.room_id().to_owned(), matrix_sdk::ruma::events::StateEventType::RoomMember, user.to_string(),
        ),
    ).await?.into_content();
    ensure!(membership.get_field::<String>("membership")?.as_deref() == Some("leave"));
    println!("PASS: the restored guest left the joined room. The owner read leave on Synapse.");
    Ok(())
}

async fn check_guest_moderation(
    backend: &Backend, room: &matrix_sdk::Room, member: &matrix_sdk::ruma::UserId, powers: &matrix_sdk::ruma::EventId,
) -> Result<()> {
    use crate::backend::{RoleChange, RoomAction};
    use matrix_sdk::ruma::api::client::state::get_state_events;
    use serde_json::{from_value, json};

    let id = room.room_id().to_string();
    let session = backend.media.session_id().context("missing guest session")?;
    let guest = backend.state.read().unwrap().user.clone();
    let requests = backend.request(Command::Room(RoomAction::MembershipList { room:id.clone(), banned:false })).await?;
    let bans = backend.request(Command::Room(RoomAction::MembershipList { room:id.clone(), banned:true })).await?;
    let roles = backend.request(Command::Room(RoomAction::MemberRoles { room:id.clone(), change:None, refresh:false })).await?;
    let permissions = backend.request(Command::Room(RoomAction::Permissions {
        room:id.clone(), change:None, refresh:false,
    })).await?;
    ensure!(requests[0]["approve"] == true && requests[0]["deny"] == true && bans[0]["unban"] == true,
        "guest lacks moderation power: {requests} {bans}");
    ensure!(roles["maximum"] == 100 && roles["users"].as_array().unwrap().iter().any(|u|
        u["id"] == member.as_str() && u["joined"] == true && u["editable"] == true && u["level"] == 0));
    ensure!(permissions["editable"] == true && permissions["fields"]["kick"]["level"] == 50);

    for (action, row) in [("approve", &requests[0]), ("deny", &requests[0]), ("unban", &bans[0])] {
        let error = backend.request(Command::Room(RoomAction::MembershipDecision {
            room:id.clone(), user:row["id"].as_str().unwrap().into(), event:row["event"].as_str().unwrap().into(),
            action:action.into(),
        })).await.expect_err("guest moderation accepted");
        ensure!(error.to_string() == "sign in to moderate the room", "{action}: {error}");
    }
    for change in [
        RoleChange::Member(from_value(json!({
            "id":member, "previous":0, "level":50, "defaultLevel":0, "maximum":100, "assigned":false, "noAdmin":false,
        }))?),
        RoleChange::AddPrivileged(from_value(json!({
            "members":[[member, 0]], "level":50, "defaultLevel":0, "maximum":100,
        }))?),
    ] {
        let error = backend.request(Command::Room(RoomAction::MemberRoles { room:id.clone(), change:Some(change), refresh:false }))
            .await.expect_err("guest role change accepted");
        ensure!(error.to_string() == "sign in to change power levels", "{error}");
    }
    for rule in ["kick", "event/m.room.tombstone"] {
        let error = backend.request(Command::Room(RoomAction::Permissions {
            room:id.clone(), refresh:false, change:Some(from_value(json!({
                "id":rule, "previous":permissions["fields"][rule], "level":25, "defaultLevel":0, "maximum":100,
            }))?),
        })).await.expect_err("guest permission change accepted");
        ensure!(error.to_string() == "sign in to change room permissions", "{error}");
    }
    let version = backend.request(Command::Room(RoomAction::Version {
        room:id.clone(), action:"read".into(), target:String::new(), invite:false, creators:vec![],
    })).await?;
    ensure!(version["canUpgrade"] == true, "guest lacks tombstone power: {version}");
    for (action, target) in [
        ("upgrade", "12"), ("upgradeCommand", "12"), ("upgradeAccess", "restricted"),
        ("visit", "!replacement:chatrix.test"), ("relink", "!replacement:chatrix.test"),
    ] {
        let error = backend.request(Command::Room(RoomAction::Version {
            room:id.clone(), action:action.into(), target:target.into(), invite:false, creators:vec![],
        })).await.expect_err("guest version action accepted");
        ensure!(error.to_string() == "sign in to manage room upgrades", "{action}: {error}");
    }
    let error = backend.request(Command::Room(RoomAction::ConfirmOwnRole {
        room:id, user:guest, level:None, effective:0,
    })).await.expect_err("guest self-demotion accepted");
    ensure!(error.to_string() == "sign in to change power levels", "{error}");

    let state = room.client().send(get_state_events::v3::Request::new(room.room_id().to_owned())).await?.room_state;
    ensure!(!state.iter().any(|e| e.get_field::<String>("type").ok().flatten().as_deref() == Some("m.room.tombstone")));
    for event in [requests[0]["event"].as_str().unwrap(), bans[0]["event"].as_str().unwrap(), powers.as_str()] {
        ensure!(state.iter().any(|e| e.get_field::<String>("event_id").ok().flatten().as_deref() == Some(event)),
            "guest replaced state event {event}");
    }
    ensure!(backend.state.read().unwrap().guest && backend.media.session_id() == Some(session));
    println!("PASS: a level 100 guest read requests, bans, roles and permissions. Rust blocked moderation, permission edits and upgrade actions. Synapse kept the same events and no tombstone.");
    Ok(())
}

fn plain_text(room: &str, body: &str) -> Command {
    Command::Send {
        room: room.into(),
        body: body.into(),
        root: None,
        markdown: false,
        commands: false,
        mentions: None,
        confirmed_invite: None,
    }
}

async fn wait(b: &Backend, what: &str, check: impl Fn(&State) -> bool) -> Result<()> {
    for _ in 0..800 {
        if check(&b.state.read().unwrap()) {
            return Ok(());
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    let s = b.state.read().unwrap();
    anyhow::bail!(
        "timeout waiting for {what}: {}, {} rooms, {} rows, verification {}, notice {}",
        s.user,
        s.rooms.len(),
        s.rows.len(),
        s.verification,
        s.notice
    )
}

async fn login(dir: &Path, name: &str, server: &str, room: &str) -> Result<Backend> {
    let (b, _) = Backend::start(
        dir.to_owned(),
        Default::default(),
        &tokio::runtime::Handle::current(),
    );
    wait(&b, "account worker", |s| s.ready).await?;
    b.request(Command::Login(server.into(), name.into(), PASSWORD.into()))
        .await?;
    wait(&b, "encrypted room in room list", |s| {
        s.rooms.iter().any(|r| r.id == room)
    })
    .await?;
    b.request(Command::SelectRoom(room.into())).await?;
    Ok(b)
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "run scripts/test-synapse --directory-visibility"]
async fn unsupported_space_listing() -> Result<()> {
    let server = std::env::var("CHATRIX_TEST_SERVER")?;
    ensure!(server.starts_with("http://127.0.0.1:"));
    let data = tempfile::tempdir()?;
    let room = std::env::var("CHATRIX_TEST_ROOM")?;
    let alice = login(data.path(), "alice", &server, &room).await?;
    let space = std::env::var("CHATRIX_TEST_SPACE")?;
    wait(&alice, "unsupported space listing", |s| {
        s.space_listing_supported == Some(false) && s.rooms.iter().any(|r| r.space && r.id == space)
    }).await?;
    for published in [None, Some(true), Some(false)] {
        let error = alice.request(Command::Room(crate::backend::RoomAction::DirectoryVisibility {
            room: space.clone(), published,
        })).await.expect_err("unsupported space directory action succeeded");
        ensure!(error.to_string() == "this space cannot be published here", "{error}");
    }
    Ok(())
}

async fn check_profiles(alice: &Backend, bob: &Backend, room: &str) -> Result<()> {
    use crate::backend::{DeveloperTool, EditTarget, People, ProfileEdit};
    let id = alice.state.read().unwrap().user.clone();
    let session = alice.media.session_id().unwrap();
    let room_target = || EditTarget::Room(room.to_owned());
    let mut png = std::io::Cursor::new(Vec::new());
    let image = image::RgbImage::from_pixel(48, 48, image::Rgb([24u8, 96, 212]));
    image.write_to(&mut png, image::ImageFormat::Png)?;
    let staged = alice.media.prepare_avatar(&session, png.get_ref())?;
    let initial = bob
        .state
        .read()
        .unwrap()
        .rooms
        .iter()
        .find(|r| r.id == room)
        .unwrap()
        .avatar
        .clone();
    alice
        .request(Command::EditProfile(
            room_target(),
            ProfileEdit::Avatar(Some(staged.clone())),
        ))
        .await?;
    wait(bob, "updated room avatar", |s| {
        s.rooms.iter().any(|r| {
            r.id == room
                && r.avatar.is_some()
                && r.avatar != initial
                && bob.media.thumbnail(r.avatar.as_ref().unwrap()).is_some()
        })
    })
    .await?;
    ensure!(
        bob.request(Command::EditProfile(
            room_target(),
            ProfileEdit::Avatar(None)
        ))
        .await
        .is_err()
    );
    alice
        .request(Command::EditProfile(
            room_target(),
            ProfileEdit::Avatar(None),
        ))
        .await?;
    wait(bob, "removed room avatar", |s| {
        s.rooms.iter().any(|r| r.id == room && r.avatar.is_none())
    })
    .await?;
    let state = bob
        .request(Command::DeveloperTool(room.into(), DeveloperTool::State))
        .await?;
    ensure!(
        state["m.room.avatar"][""]["empty"] == true,
        "expected empty m.room.avatar content"
    );
    alice
        .request(Command::EditProfile(
            EditTarget::Account,
            ProfileEdit::Avatar(Some(staged)),
        ))
        .await?;
    alice
        .request(Command::EditProfile(
            EditTarget::Account,
            ProfileEdit::Name("Alice Workshop".into()),
        ))
        .await?;
    wait(bob, "updated member avatar and name", |s| {
        s.members.iter().any(|member| {
            let m = &member.person;
            m.id == id
                && m.name == "Alice Workshop"
                && m.avatar
                    .as_ref()
                    .is_some_and(|r| bob.media.thumbnail(r).is_some())
        })
    })
    .await?;
    alice
        .request(Command::EditProfile(
            EditTarget::Membership(room.to_owned()),
            ProfileEdit::Name("Workshop Host".into()),
        ))
        .await?;
    wait(bob, "room-specific name", |s| {
        s.members
            .iter()
            .any(|m| m.person.id == id && m.person.name == "Workshop Host")
    })
    .await?;
    ensure!(
        alice
            .request(Command::EditProfile(EditTarget::Account, ProfileEdit::Read))
            .await?["name"]
            == "Alice Workshop"
    );
    bob.request(Command::People(People::Label(
        id.clone(),
        "Workshop contact".into(),
    )))
    .await?;
    bob.request(Command::People(People::Open(id.clone())))
        .await?;
    ensure!(
        bob.state
            .read()
            .unwrap()
            .profile
            .as_ref()
            .unwrap()
            .person
            .name
            == "Workshop Host"
    );
    ensure!(alice.state.read().unwrap().contacts.is_empty());
    bob.request(Command::People(People::Label(id, String::new())))
        .await?;
    println!(
        "PASS: live profile and room images, removal fallback, denied room edit, room-specific name and private contact label"
    );
    Ok(())
}

async fn check_attachment(alice: &Backend, bob: &Backend, room: &str) -> Result<()> {
    use gpui::AssetSource;
    let mut png = std::io::Cursor::new(Vec::new());
    let color = image::Rgb([183u8, 93, 41]);
    image::RgbImage::from_pixel(720, 400, color).write_to(&mut png, image::ImageFormat::Png)?;
    let session = alice.media.session_id().unwrap();
    let target = crate::media::AttachmentTarget::room(room.to_owned());
    let stage = |name: &str, bytes| {
        alice
            .media
            .prepare_attachment(&alice.state, &session, target.clone(), name.to_owned(), bytes)
    };
    let invalid = stage("unreadable.png", b"broken image".to_vec())?;
    ensure!(alice.media.thumbnail(&invalid).is_none());
    alice.media.discard_attachment(&target, &invalid);
    let id = stage("ochre.png", png.into_inner())?;
    ensure!(alice.media.thumbnail(&id).is_some() && bob.media.thumbnail(&id).is_none());
    let recipient = matrix_sdk::ruma::UserId::parse(bob.state.read().unwrap().user.clone())?;
    let caption = format!("An ochre swatch for {recipient}");
    let send = || Command::SendAttachment {
        target: target.clone(),
        draft: id.clone(),
        caption: format!("An ochre swatch for {}", crate::mentions::markup(&recipient)),
        mentions: Some(Vec::new()),
    };
    alice.request(send()).await?;
    ensure!(
        alice.request(send()).await.is_err(),
        "sent a consumed draft twice"
    );
    wait(bob, "downloaded encrypted attachment", |s| {
        s.rows.iter().any(|r| {
            r.body == caption
                && r.dimensions == Some((720, 400))
                && r.image
                    .as_ref()
                    .is_some_and(|id| bob.media.thumbnail(id).is_some())
        })
    })
    .await?;
    let image = bob
        .state
        .read()
        .unwrap()
        .rows
        .iter()
        .find(|r| r.body == caption)
        .unwrap()
        .image
        .clone()
        .unwrap();
    let asset = bob.media.thumbnail(&image).unwrap();
    ensure!(alice.media.thumbnail(&image).is_none());
    let assets = crate::media::Assets {
        app: herdr_shell::AppAssets::new(Path::new(".").into()),
        media: bob.media.clone(),
    };
    let data = assets.load(&asset)?.context("thumbnail unavailable")?;
    let decoded = image::load_from_memory(&data)?.to_rgb8();
    ensure!(decoded.dimensions() == (360, 200) && decoded.get_pixel(0, 0) == &color);
    println!(
        "PASS: encrypted attachment with caption decrypted to the original pixel color; draft sent only once; references stayed account-local"
    );
    Ok(())
}

async fn check_room_membership(alice: &Backend, bob: &Backend, workshop: &str) -> Result<()> {
    use crate::backend::{People, RoomAction};
    let invitation = alice
        .state
        .read()
        .unwrap()
        .other_rooms
        .iter()
        .find(|r| r.membership == "invited")
        .context("missing fixture invitation")?
        .id
        .clone();
    alice
        .request(Command::Room(alice.leave_action(&invitation, None)?))
        .await?;
    wait(alice, "declined invitation disappeared", |s| {
        !s.other_rooms
            .iter()
            .any(|r| r.id == invitation && r.membership == "invited")
    })
    .await?;
    let created = alice
        .request(Command::Room(RoomAction::Create {
            name: "Orchard".into(),
            access: NewRoomAccess::Preset { public: true },
            encrypted: true,
            federate: true,
            topic: None,
        }))
        .await?
        .as_str()
        .unwrap()
        .to_owned();
    let found = bob
        .lookup(bob.media.session_id().unwrap(), crate::backend::Lookup::Rooms {
            query: "Orchard".into(),
            next: String::new(),
            instance: None,
            server: None,
            kind: Some(matrix_sdk::ruma::directory::RoomTypeFilter::Default),
        })
        .await?;
    ensure!(
        found["rooms"]
            .as_array()
            .unwrap()
            .iter()
            .any(|r| r["id"] == created)
    );
    alice
        .request(Command::People(People::Invite(
            "@bob:chatrix.test".into(),
            created.clone(),
        )))
        .await?;
    wait(bob, "new invitation on sync", |s| {
        s.other_rooms
            .iter()
            .any(|r| r.id == created && r.membership == "invited")
    })
    .await?;
    // A one-argument personal mod saw the invitation, but its request
    // reaches the actor behind the acceptance from another panel.
    let decline = bob.leave_action(&created, None)?;
    let joining = bob.start_request(Command::Room(RoomAction::Join(created.clone(), None)));
    let declining = bob.start_request(Command::Room(decline));
    joining.await?;
    ensure!(declining.await.unwrap_err().to_string().contains("Membership changed"));
    bob.request(plain_text(&created, "Joined Orchard")).await?;
    wait(alice, "new encrypted room message", |s| {
        s.rows.iter().any(|r| r.body == "Joined Orchard")
    })
    .await?;
    println!("PASS: a queued invitation decline failed after acceptance. Alice received Bob's encrypted Orchard message.");
    let space = alice
        .request(Command::Room(RoomAction::CreateSpace {
            name: "Gardens".into(),
            public: false,
            alias: String::new(),
            topic: String::new(),
            parent: None,
            members_can_join: false,
        }))
        .await
        .context("create private Gardens space")?
        .as_str()
        .context("missing space ID")?
        .to_owned();
    alice
        .request(Command::People(People::Invite(
            "@bob:chatrix.test".into(),
            space.clone(),
        )))
        .await
        .context("invite Bob to Gardens")?;
    wait(bob, "Gardens invitation", |s| {
        s.other_rooms
            .iter()
            .any(|r| r.id == space && r.membership == "invited")
    })
    .await?;
    bob.request(Command::Room(RoomAction::Join(space.clone(), None)))
        .await
        .context("join Gardens")?;
    let change = |backend: &Backend, linked: bool| {
        Command::Room(RoomAction::SetSpaceChild {
            parent: space.clone(),
            child: created.clone(),
            expected: backend.child_event(&space, &created),
            link: linked.then_some(crate::backend::SpaceLink {
                suggested: true,
                order: Some("A".into()),
            }),
        })
    };
    alice
        .request(change(alice, true))
        .await
        .context("link Orchard to Gardens")?;
    wait(bob, "suggested child visible to another member", |s| {
        s.rooms.iter().any(|r| {
            r.id == space
                && !r.can_manage_children
                && r.child_links
                    .get(&created)
                    .is_some_and(|link| link.suggested && link.order.as_deref() == Some("A"))
        })
    })
    .await?;
    ensure!(bob.request(change(bob, false)).await.is_err());
    wait(alice, "own child link", |s| s.rooms.iter().any(|r| r.id == space && r.child_links.contains_key(&created))).await?;
    alice.request(change(alice, false)).await?;
    wait(bob, "unlinked room still joined", |s| {
        s.rooms.iter().any(|r| r.id == created)
            && s.rooms
                .iter()
                .any(|r| r.id == space && !r.children.contains(&created))
    })
    .await?;
    println!(
        "PASS: moderator linked and removed a suggested room; another space member saw both changes and could not remove it"
    );
    bob.request(Command::Room(bob.leave_action(&created, None)?))
        .await?;
    wait(bob, "left room", |s| {
        s.other_rooms
            .iter()
            .any(|r| r.id == created && r.membership == "left")
    })
    .await?;
    bob.request(Command::Room(RoomAction::Forget(created.clone())))
        .await?;
    wait(bob, "room forgotten", |s| {
        !s.other_rooms.iter().any(|r| r.id == created)
    })
    .await?;
    for backend in [alice, bob] {
        backend
            .request(Command::SelectRoom(workshop.to_owned()))
            .await?;
    }
    println!(
        "PASS: create and find a public encrypted room, decline and accept invitations, send, leave and forget"
    );
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "run scripts/test-synapse to provision the disposable accounts"]
async fn live_matrix() -> Result<()> {
    let server = std::env::var("CHATRIX_TEST_SERVER")?;
    ensure!(server.starts_with("http://127.0.0.1:"));
    let room = std::env::var("CHATRIX_TEST_ROOM")?;
    let tmp = tempfile::tempdir()?;
    let alice = login(&tmp.path().join("alice"), "alice", &server, &room).await?;
    let bob = login(&tmp.path().join("bob"), "bob", &server, &room).await?;
    wait(&alice, "space and members", |s| {
        s.rooms
            .iter()
            .any(|r| r.space && r.children.contains(&room))
            && s.members.len() == 2
    })
    .await?;
    let suffix = matrix_sdk::ruma::TransactionId::new().to_string();
    let a = format!("Alice to Bob {suffix}");
    let b = format!("Bob to Alice {suffix}");
    alice.request(plain_text(&room, &a)).await?;
    wait(&bob, "Bob decrypted Alice's message", |s| {
        s.rows.iter().any(|r| r.body == a)
    })
    .await?;
    bob.request(plain_text(&room, &b)).await?;
    wait(&alice, "Alice decrypted Bob's reply", |s| {
        s.rows.iter().any(|r| r.body == b)
    })
    .await?;
    ensure!(
        alice
            .state
            .read()
            .unwrap()
            .rows
            .iter()
            .filter(|r| r.body == a)
            .count()
            == 1
    );
    println!(
        "PASS: encrypted exchange in both directions, one reconciled echo, live space and member data"
    );
    let original_event = bob
        .state
        .read()
        .unwrap()
        .rows
        .iter()
        .find(|r| r.body == a)
        .and_then(|r| r.event_id.clone())
        .context("missing original event ID")?;
    check_event_actions(&alice, &bob, &room).await?;
    check_profiles(&alice, &bob, &room).await?;
    check_attachment(&alice, &bob, &room).await?;
    check_room_membership(&alice, &bob, &room).await?;
    wait(&alice, "named DM uses Bob's member avatar", |s| {
        let bob = s
            .members
            .iter()
            .map(|member| &member.person)
            .find(|m| m.id == "@bob:chatrix.test")
            .and_then(|m| m.avatar.as_ref());
        bob.is_some()
            && s.rooms
                .iter()
                .any(|r| r.direct && r.name == "Workshop DM" && r.avatar.as_ref() == bob)
    })
    .await?;

    let old_key = alice
        .request(Command::EnableRecovery(PASSWORD.into(), Box::default()))
        .await?
        .as_str()
        .context("no recovery key")?
        .to_owned();
    let status = alice.request(Command::EncryptionStatus).await?;
    ensure!(
        status["backedUp"] == true
            && status["uploading"] == true
            && status["recovery"] == "Enabled"
    );
    ensure!(
        status["fingerprint"]
            .as_str()
            .is_some_and(|key| !key.is_empty())
    );
    let recovery_key = alice
        .request(Command::ChangeRecoveryKey(Box::default(), old_key.clone()))
        .await?
        .as_str()
        .context("no replacement key")?
        .to_owned();
    ensure!(old_key != recovery_key);
    let paired = login(&tmp.path().join("paired"), "alice", &server, &room).await?;
    check_room_flags(&alice, &paired, &bob, &room).await?;
    let device = alice.state.read().unwrap().device.clone();
    paired.request(Command::Pair(device)).await?;
    compare_and_confirm(&alice, &paired).await?;
    println!("PASS: paired two devices by comparing and confirming matching SAS values");

    bob.request(Command::EnableRecovery(PASSWORD.into(), Box::default()))
        .await?;
    let bob_id = bob.state.read().unwrap().user.clone();
    alice.request(Command::VerifyContact(bob_id)).await?;
    compare_and_confirm(&bob, &alice).await?;
    println!("PASS: two different accounts verified each other through their DM");

    let paired_id = paired.state.read().unwrap().device.clone();
    alice
        .request(Command::RenameSession(paired_id.clone(), "Laptop".into()))
        .await?;
    let sessions = paired.request(Command::ListSessions).await?;
    ensure!(
        sessions
            .as_array()
            .unwrap()
            .iter()
            .any(|d| d["current"] == true && d["name"] == "Laptop")
    );
    ensure!(
        paired
            .request(Command::EndSessions(
                vec![paired_id.clone()],
                PASSWORD.into()
            ))
            .await
            .is_err()
    );
    alice
        .request(Command::EndSessions(
            vec![paired_id.clone()],
            PASSWORD.into(),
        ))
        .await?;
    ensure!(
        alice
            .request(Command::ListSessions)
            .await?
            .as_array()
            .unwrap()
            .iter()
            .all(|d| d["id"] != paired_id)
    );
    wait(&paired, "revoked device returned to sign in", |s| {
        s.user.is_empty()
    })
    .await?;
    ensure!(!tmp.path().join("paired/session.json").exists());
    println!(
        "PASS: remote session renamed and revoked, current device protected; revoked client cleared local credentials"
    );
    for client in [&alice, &bob] {
        client.request(Command::Logout).await?;
    }
    let recovered = login(&tmp.path().join("recovered"), "alice", &server, &room).await?;
    let original = || {
        recovered
            .state
            .read()
            .unwrap()
            .rows
            .iter()
            .find(|r| r.event_id.as_ref() == Some(&original_event))
            .cloned()
    };
    for _ in 0..4 {
        if original().is_some() {
            break;
        }
        recovered.request(Command::Earlier(room.clone())).await?;
    }
    wait(
        &recovered,
        "original encrypted event before recovery",
        |s| {
            s.rows.iter().any(|r| {
                r.event_id.as_ref() == Some(&original_event)
                    && r.body.contains("Waiting for decryption")
            })
        },
    )
    .await?;
    let missing = original().unwrap().id.clone();
    ensure!(recovered.request(Command::Recover(old_key)).await.is_err());
    recovered.request(Command::Recover(recovery_key)).await?;
    wait(
        &recovered,
        "late key updated the existing timeline row",
        |s| s.rows.iter().any(|r| r.id == missing && r.body == a),
    )
    .await?;
    println!(
        "PASS: fresh device recovered encrypted history after all other devices signed out; late decryption preserved the row ID"
    );
    recovered.request(Command::Logout).await?;
    ensure!(!tmp.path().join("alice/session.json").exists());
    println!("PASS: signed out and removed saved session");
    Ok(())
}

async fn check_event_actions(alice: &Backend, bob: &Backend, room: &str) -> Result<()> {
    use crate::backend::MessageAction;
    alice.request(plain_text(room, "First wording")).await?;
    let mut targets = Vec::new();
    for backend in [alice, bob] {
        wait(backend, "original event", |s| {
            s.rows
                .iter()
                .any(|r| r.body == "First wording" && r.event_id.is_some())
        })
        .await?;
        targets.push(
            backend
                .state
                .read()
                .unwrap()
                .rows
                .iter()
                .find(|r| r.body == "First wording")
                .unwrap()
                .clone(),
        );
    }
    let [a, b] = &targets[..] else { unreachable!() };
    let action = |row: &crate::backend::Row, action| Command::Message {
        room: room.into(),
        row: row.id.clone(),
        action,
    };
    ensure!(
        bob.request(action(
            b,
            MessageAction::Edit("Someone else's edit".into(), false, None, None)
        ))
        .await
        .is_err()
    );
    alice
        .request(action(
            a,
            MessageAction::Edit("Revised wording".into(), false, None, None),
        ))
        .await?;
    wait(bob, "edit updated original row", |s| {
        s.rows
            .iter()
            .any(|r| r.id == b.id && r.edited && r.body == "Revised wording")
    })
    .await?;
    bob.request(action(b, MessageAction::React("🍐".into())))
        .await?;
    wait(alice, "reaction on original event", |s| {
        s.rows
            .iter()
            .any(|r| r.id == a.id && r.reactions.get("🍐") == Some(&1))
    })
    .await?;
    bob.request(action(b, MessageAction::React("🍐".into())))
        .await?;
    wait(alice, "reaction removed", |s| {
        s.rows
            .iter()
            .any(|r| r.id == a.id && r.reactions.is_empty())
    })
    .await?;
    bob.request(action(b, MessageAction::Reply("In response".into(), false, None)))
        .await?;
    wait(alice, "reply relation", |s| {
        s.rows
            .iter()
            .any(|r| r.body == "In response" && r.reply_to == a.event_id)
    })
    .await?;
    let link = alice.request(action(a, MessageAction::Permalink)).await?;
    let pin = |value| Command::SetPin(room.into(), a.event_id.clone().unwrap(), value);
    ensure!(bob.request(pin(true)).await.is_err());
    alice.request(pin(true)).await?;
    for backend in [alice, bob] {
        backend.set_panel_availability(true, false, None);
        backend
            .request(Command::ShowRoomPanel(Some(
                crate::backend::RoomPanel::Pins,
            )))
            .await?;
        wait(backend, "pinned message decrypted in room details", |s| {
            s.pinned_rows.iter().any(|r| r.body == "Revised wording")
        })
        .await?;
    }
    alice.request(pin(false)).await?;
    wait(bob, "removed pin disappears from open panel", |s| {
        !s.pinned_rows
            .iter()
            .any(|r| r.event_id.as_ref() == a.event_id.as_ref())
    })
    .await?;
    for backend in [alice, bob] {
        backend.request(Command::ShowRoomPanel(None)).await?;
    }
    println!(
        "PASS: admin pinned and unpinned an encrypted message; member read the pin and could not change it"
    );
    ensure!(
        bob.request(action(b, MessageAction::Remove(String::new())))
            .await
            .is_err()
    );
    ensure!(
        link.as_str()
            .is_some_and(|url| url.starts_with("https://matrix.to/#/"))
    );
    bob.request(action(
        b,
        MessageAction::Thread("Thread answer".into(), false, None),
    ))
    .await?;
    alice
        .request(action(a, MessageAction::Remove("Superseded".into())))
        .await?;
    wait(bob, "redacted original event", |s| {
        s.rows
            .iter()
            .any(|r| r.id == b.id && r.body == "Message removed")
    })
    .await?;
    println!(
        "PASS: edit in place, reject another author's edit, add/remove reaction, reply to the original event, resolve a permalink and redact"
    );
    Ok(())
}

async fn check_room_flags(
    alice: &Backend,
    paired: &Backend,
    bob: &Backend,
    room: &str,
) -> Result<()> {
    use crate::backend::RoomAction;
    let field = |s: &State, key: &str| {
        s.rooms
            .iter()
            .find(|r| r.id == room)
            .is_some_and(|r| serde_json::json!(r)[key] == true)
    };
    alice
        .request(Command::Room(RoomAction::Favourite(room.into(), true)))
        .await?;
    wait(paired, "favourite synced to second device", |s| {
        field(s, "favourite")
    })
    .await?;
    ensure!(!field(&bob.state.read().unwrap(), "favourite"));
    paired
        .request(Command::Room(RoomAction::LowPriority(room.into(), true)))
        .await?;
    wait(alice, "low priority replaced favourite", |s| {
        field(s, "lowPriority") && !field(s, "favourite")
    })
    .await?;
    paired
        .request(Command::Room(RoomAction::LowPriority(room.into(), false)))
        .await?;
    paired
        .request(Command::Room(RoomAction::MarkUnread(room.into(), true)))
        .await?;
    wait(alice, "marked unread", |s| field(s, "markedUnread")).await?;
    alice
        .request(Command::Room(RoomAction::MarkUnread(room.into(), false)))
        .await?;
    wait(paired, "read marker cleared", |s| !field(s, "markedUnread")).await?;
    bob.request(plain_text(room, "Sidebar preview")).await?;
    wait(alice, "decrypted preview", |s| {
        s.rooms
            .iter()
            .any(|r| r.id == room && serde_json::json!(r)["preview"] == "Sidebar preview")
    })
    .await?;
    println!(
        "PASS: sidebar tags and read markers synced across devices, and the room preview showed the decrypted message"
    );
    Ok(())
}

async fn compare_and_confirm(recipient: &Backend, initiator: &Backend) -> Result<()> {
    wait(recipient, "incoming verification", |s| {
        s.verification["phase"] == "requested"
    })
    .await?;
    let flow = recipient.state.read().unwrap().verification["id"]
        .as_str()
        .unwrap()
        .to_owned();
    recipient.request(Command::Accept(flow.clone())).await?;
    for client in [recipient, initiator] {
        wait(client, "SAS comparison", |s| {
            s.verification["phase"] == "compare"
        })
        .await?;
    }
    ensure!(
        recipient.state.read().unwrap().verification["numbers"]
            == initiator.state.read().unwrap().verification["numbers"]
    );
    recipient.request(Command::Confirm(flow.clone())).await?;
    initiator.request(Command::Confirm(flow)).await?;
    for client in [recipient, initiator] {
        wait(client, "completed verification", |s| {
            s.verification["phase"] == "done"
        })
        .await?;
    }
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "run scripts/test-synapse --interop"]
async fn independent_verification_peer() -> Result<()> {
    let server = std::env::var("CHATRIX_TEST_SERVER")?;
    ensure!(server.starts_with("http://127.0.0.1:"));
    let room = std::env::var("CHATRIX_TEST_ROOM")?;
    let tmp = tempfile::tempdir()?;
    let alice = login(&tmp.path().join("account"), "alice", &server, &room).await?;
    alice
        .request(Command::EnableRecovery(PASSWORD.into(), Box::default()))
        .await?;
    for initiator in ["Chatrix", "peer"] {
        verify_js_device(&alice, &server, initiator).await?;
    }
    Ok(())
}

async fn verify_js_device(alice: &Backend, server: &str, initiator: &str) -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let device = alice.state.read().unwrap().device.clone();
    let mut peer = std::process::Command::new("node")
        .arg(std::env::var("CHATRIX_TEST_PEER")?)
        .arg(server)
        .arg(device)
        .arg(tmp.path())
        .arg(initiator)
        .spawn()?;
    wait(alice, "JS device login", |_| {
        tmp.path().join("peer-device").exists()
    })
    .await?;
    let peer_device = std::fs::read_to_string(tmp.path().join("peer-device"))?;
    for _ in 0..100 {
        alice.request(Command::Devices).await?;
        if alice.state.read().unwrap().devices.contains(&peer_device) {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    ensure!(
        alice.state.read().unwrap().devices.contains(&peer_device),
        "JS device keys not synced"
    );
    if initiator == "peer" {
        std::fs::write(tmp.path().join("discovered"), "ready")?;
        wait(alice, "incoming JS verification request", |s| {
            s.verification["phase"] == "requested"
        })
        .await?;
        let id = alice.state.read().unwrap().verification["id"]
            .as_str()
            .unwrap()
            .to_owned();
        alice.request(Command::Accept(id)).await?;
    } else {
        alice.request(Command::Pair(peer_device)).await?;
    }
    let flow = alice.state.read().unwrap().verification["id"]
        .as_str()
        .unwrap()
        .to_owned();
    wait(alice, "JS peer SAS", |s| {
        s.verification["phase"] == "compare" && tmp.path().join("peer-sas").is_file()
    })
    .await?;
    let peer_sas: serde_json::Value =
        serde_json::from_slice(&std::fs::read(tmp.path().join("peer-sas"))?)?;
    ensure!(peer_sas.is_array() && alice.state.read().unwrap().verification["numbers"] == peer_sas);
    std::fs::write(tmp.path().join("match"), "matched")?;
    alice.request(Command::Confirm(flow)).await?;
    wait(alice, "verified JS peer", |s| {
        s.verification["phase"] == "done"
    })
    .await?;
    ensure!(peer.wait()?.success());
    Ok(())
}

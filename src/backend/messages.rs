use super::{Actor, MessageType, RoomListPage, RoomPanel, Row, State};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    room::{
        edit::EditedContent,
        reply::{EnforceThread, Reply},
    },
    ruma::{
        UserId,
        events::room::{
            message::{AddMentions, LocationMessageEventContent, ReplyWithinThread, RoomMessageEventContentWithoutRelation},
            power_levels::RoomPowerLevels,
        },
    },
};
use matrix_sdk_ui::timeline::SendTarget;
use serde_json::{Value, json};

mod rainbow;

pub(super) fn can_redact(levels: &RoomPowerLevels, user: &UserId, sender: &str) -> bool {
    if sender == user.as_str() {
        levels.user_can_redact_own_event(user)
    } else {
        // Ruma checks both sending m.room.redaction and the redact threshold.
        levels.user_can_redact_event_of_other(user)
    }
}

#[test]
fn redaction_requires_send_power_even_when_redact_is_lower() {
    use matrix_sdk::ruma::{
        events::room::power_levels::RoomPowerLevelsEventContent, room_version_rules::AuthorizationRules,
        user_id,
    };
    let owner = user_id!("@owner:example.org");
    let member = user_id!("@member:example.org");
    let moderator = user_id!("@mod:example.org");
    let check = |events: Value, redact, user: &UserId| {
        let content: RoomPowerLevelsEventContent = serde_json::from_value(json!({
            "users": {"@mod:example.org": 50}, "events_default": 10,
            "events": events, "redact": redact,
        })).unwrap();
        let levels = RoomPowerLevels::new(content.into(), &AuthorizationRules::V12, [owner.to_owned()]);
        (can_redact(&levels, user, user.as_str()), can_redact(&levels, user, owner.as_str()))
    };
    assert_eq!(check(json!({}), 0, member), (false, false));
    assert_eq!(check(json!({"m.room.redaction": 0}), 0, member), (true, true));
    assert_eq!(check(json!({"m.room.redaction": 0}), 50, member), (true, false));
    assert_eq!(check(json!({"m.room.redaction": 51}), 0, moderator), (false, false));
    assert_eq!(check(json!({"m.room.redaction": 50}), 50, moderator), (true, true));
    assert_eq!(check(json!({}), 51, moderator), (true, false));
    assert_eq!(check(json!({}), 49, moderator), (true, true));
}

pub(super) struct ForwardTarget {
    room: String,
    row: String,
    event: String,
}

impl super::Backend {
    pub fn show_forward(&self, target: Option<(&str, &str)>) {
        self.edit(|s| {
            if let Some((room, row)) = target {
                if s.forward.is_some() { return; }
                let Some(event) = s.visible_message(room, row)
                    .filter(|r| r.verification_recipient.is_none()).and_then(|r| r.event_id.clone()) else { return };
                s.forward = Some(ForwardTarget { room: room.into(), row: row.into(), event });
            } else if let Some(target) = s.forward.take()
                && !target.row.starts_with("pin-")
            {
                let thread = s.conversation.as_ref().filter(|_| target.row.starts_with("thread-"));
                s.focus_draft = Some(crate::media::AttachmentTarget {
                    room: target.room,
                    thread: thread.and_then(|c| matrix_sdk::ruma::EventId::parse(&c.root).ok()),
                });
            }
        });
    }
}

impl State {
    pub fn forward_target(&self) -> Value {
        let Some(row) = self.forward_row() else { return Value::Null };
        let mut preview = self.display_row(row);
        if let Some(body) = &row.forward_location {
            preview.to_mut().body = body.clone();
        }
        json!({"room": self.selection.room, "row": preview})
    }

    pub fn forward_row(&self) -> Option<&Row> {
        let target = self.forward.as_ref()?;
        if self.guest || self.room_switcher_open || self.profile.is_some() || self.edit_history_open() {
            return None;
        }
        self.visible_message(&target.room, &target.row)
            .filter(|message| message.event_id.as_ref() == Some(&target.event))
    }

    pub(super) fn visible_message(&self, room: &str, row: &str) -> Option<&Row> {
        self.visible_row(room, row).filter(|r| r.message)
    }

    pub(crate) fn visible_row(&self, room: &str, row: &str) -> Option<&Row> {
        if self.selection.room != room || matches!(self.room_list_page, RoomListPage::LinkedRoom(_)) {
            return None;
        }
        let message = if row.starts_with("pin-") {
            if !matches!(self.room_panel, Some(RoomPanel::Pins)) { return None; }
            self.loaded_pins().find(|r| r.id == row)?
        } else if row.starts_with("thread-") {
            if !matches!(self.room_panel, Some(RoomPanel::Threads)) { return None; }
            self.conversation.as_ref()?.rows.iter().find(|r| r.id == row)?
        } else {
            self.timeline_rows().iter().find(|r| r.id == row)?
        };
        (!self.ignored_users.contains(&message.sender)
            && !self.hidden_by_policy(room, &message.sender, message.event_id.as_deref()))
            .then_some(message)
    }
}

pub(super) fn static_pin_body(location: &LocationMessageEventContent) -> Option<String> {
    (location.asset_type() == matrix_sdk::ruma::events::location::AssetType::Self_)
        .then(|| format!("Location: {}", location.geo_uri()))
}

/// The timeline and Forward use the same body or caption. A filename
/// alone isn't message text and can't trigger a mention.
pub(super) fn message_text(message: &MessageType) -> (Option<&str>, Option<&str>) {
    use matrix_sdk::ruma::events::room::message::MessageFormat;
    let (text, formatted) = match message {
        MessageType::Text(c) => (Some(c.body.as_str()), c.formatted.as_ref()),
        MessageType::Notice(c) => (Some(c.body.as_str()), c.formatted.as_ref()),
        MessageType::Emote(c) => (Some(c.body.as_str()), c.formatted.as_ref()),
        MessageType::Image(c) => (c.caption(), c.formatted_caption()),
        MessageType::File(c) => (c.caption(), c.formatted_caption()),
        MessageType::Audio(c) => (c.caption(), c.formatted_caption()),
        MessageType::Video(c) => (c.caption(), c.formatted_caption()),
        _ => (None, None),
    };
    let html = formatted
        .filter(|f| f.format == MessageFormat::Html && !f.body.trim().is_empty())
        .map(|f| f.body.as_str());
    (text, html)
}

fn forwarded_mentions(
    message: &MessageType,
    sender: &matrix_sdk::ruma::UserId,
) -> matrix_sdk::ruma::events::Mentions {
    use matrix_sdk::ruma::{events::Mentions, html::Html, matrix_uri::MatrixId};

    // A bare user ID such as @room:example.org is not a room notification.
    let at_room = |text: &str| {
        text.split_whitespace().any(|word| {
            word.trim_matches(['(', ')', '[', ']', '"', '\'', ',', '.', ':', '!', '?', ';']) == "@room"
        })
    };
    let mut mentions = Mentions::new();
    let (plain, formatted) = message_text(message);
    let Some(source) = formatted else {
        mentions.room = plain.is_some_and(at_room);
        return mentions;
    };

    let html = Html::parse(source);
    html.sanitize();
    let mut pending: Vec<_> = html.children().collect();
    while let Some(node) = pending.pop() {
        if let Some(text) = node.as_text() {
            mentions.room |= at_room(&text.borrow());
        } else if let Some(element) = node.as_element() {
            let attrs = element.attrs.borrow();
            match element.name.local.as_ref() {
                "mx-reply" | "pre" | "code" => continue,
                "span" | "div" if attrs.iter().any(|a| a.name.local.as_ref() == "data-mx-maths") => continue,
                "a" => {
                    if let Some(href) = attrs.iter().find(|a| a.name.local.as_ref() == "href")
                        && let Ok((target, _)) = super::navigation::parse_link(&href.value)
                    {
                        match target {
                            MatrixId::User(id) => {
                                if id != sender {
                                    mentions.user_ids.insert(id);
                                }
                                continue;
                            }
                            MatrixId::RoomAlias(_) => continue,
                            _ => {}
                        }
                    }
                }
                _ => {}
            }
            pending.extend(node.children());
        }
    }
    mentions
}

#[test]
fn forwarding_does_not_notify_from_plain_ids_fallbacks_or_code() {
    let sender = matrix_sdk::ruma::user_id!("@alice:example.org");
    let plain = MessageType::text_plain("@room:example.org @bob:example.org https://matrix.to/#/@bob:example.org");
    let html = MessageType::text_html(
        "@room",
        r#"<mx-reply><a href="https://matrix.to/#/@bob:example.org">Bob</a></mx-reply>
           <span data-mx-maths="x">@room</span><a href="https://matrix.to/#/%23test:example.org">@room</a>
           <pre>@room</pre><code><a href="matrix:u/bob:example.org">Bob</a></code>"#,
    );
    for msg in [plain, html] {
        assert_eq!(json!(forwarded_mentions(&msg, sender)), json!({}));
    }
}

fn forwarded_message(message: &MessageType) -> MessageType {
    use matrix_sdk::ruma::{MilliSecondsSinceUnixEpoch, events::location::AssetType};

    // “My location” belongs to the original sender. Forward only a static
    // pin, without their description or the old text fallback.
    if let MessageType::Location(location) = message
        && let Some(body) = static_pin_body(location)
    {
        return MessageType::Location(
            LocationMessageEventContent::new(body, location.geo_uri().to_owned())
                .with_asset_type(AssetType::Pin)
                .with_ts(location.ts.unwrap_or_else(MilliSecondsSinceUnixEpoch::now)),
        );
    }
    message.clone()
}

#[derive(Clone, serde::Serialize)]
#[serde(tag = "kind", content = "eventId", rename_all = "lowercase")]
pub(super) enum PinChange {
    Pinned(String),
    Unpinned(String),
    Changed,
}

impl PinChange {
    pub(super) fn between(previous: &[matrix_sdk::ruma::OwnedEventId], current: &[matrix_sdk::ruma::OwnedEventId]) -> Self {
        use std::collections::HashSet;
        // Link only a single addition or removal. A bulk change or reorder
        // belongs to the whole list, even when its length changes by one.
        let before: HashSet<_> = previous.iter().collect();
        let after: HashSet<_> = current.iter().collect();
        let mut added = current.iter().filter(|id| !before.contains(id));
        let mut removed = previous.iter().filter(|id| !after.contains(id));
        match (added.next(), removed.next()) {
            (Some(id), None) if added.next().is_none() => Self::Pinned(id.to_string()),
            (None, Some(id)) if removed.next().is_none() => Self::Unpinned(id.to_string()),
            _ => Self::Changed,
        }
    }
}

pub(super) fn failed_reactions<'a>(
    event: &'a matrix_sdk_ui::timeline::EventTimelineItem,
    user: &'a matrix_sdk::ruma::UserId,
) -> impl Iterator<Item = &'a String> {
    event.reactions().iter().filter_map(move |(key, reactions)| {
        let state = reactions.get(user)?.send_state.as_ref()?;
        (!event.content().is_redacted() && matches!(state,
            matrix_sdk_ui::timeline::EventSendState::SendingFailed { is_recoverable: false, .. }
        )).then_some(key)
    })
}

pub(super) fn source_url(event: &matrix_sdk_ui::timeline::EventTimelineItem) -> Option<String> {
    if event.content().is_redacted() {
        return None;
    }
    #[derive(serde::Deserialize)]
    struct Source {
        external_url: Option<String>,
    }
    #[derive(serde::Deserialize)]
    struct Edit {
        #[serde(rename = "m.new_content")]
        replacement: Source,
    }
    let source = if let Some(raw) = event.latest_edit_json() {
        raw.get_field::<Edit>("content").ok().flatten()?.replacement
    } else {
        event.original_json()?.get_field::<Source>("content").ok().flatten()?
    };
    source.external_url.filter(|url| herdr_shell::is_openable_url(url))
}

pub enum MessageAction {
    Reply(String, bool, Option<Vec<usize>>),
    Thread(String, bool, Option<Vec<usize>>),
    Forward(String),
    Edit(String, bool, Option<Vec<usize>>, Option<String>),
    React(String),
    Remove(String),
    Report(String),
    Permalink,
    ViewSource,
    EditSource(super::source_editor::SourceEdit),
    Vote(Vec<String>),
    EndPoll,
    Retry,
    RetryReactions,
    Cancel,
    MediaPreview(Option<bool>),
}

pub(super) fn related_event(
    raw: &matrix_sdk::ruma::serde::Raw<matrix_sdk::ruma::events::AnySyncTimelineEvent>,
) -> Option<String> {
    use matrix_sdk::ruma::OwnedEventId;
    #[derive(serde::Deserialize)]
    struct Content {
        #[serde(rename = "m.relates_to")]
        relation: Option<Value>,
        redacts: Option<OwnedEventId>,
    }
    let content = raw.get_field::<Content>("content").ok().flatten()?;
    let relation = content.relation.as_ref();
    if let Some(target) = relation.and_then(|r| r.pointer("/m.in_reply_to/event_id").or_else(|| r.get("event_id")))
        .and_then(Value::as_str)
    {
        return matrix_sdk::ruma::EventId::parse(target).ok().map(|id| id.to_string());
    }
    if raw.get_field::<String>("type").ok().flatten().as_deref() != Some("m.room.redaction") {
        return None;
    }
    content.redacts.or_else(|| raw.get_field::<OwnedEventId>("redacts").ok().flatten()).map(|id| id.to_string())
}

pub(super) async fn should_notify_room(room: &matrix_sdk::Room, draft: &str, body: &str, tokens: &[usize]) -> Result<bool> {
    if !crate::mentions::intentional_room(draft, body, tokens) {
        return Ok(false);
    }
    // Permission may have changed since completion, or while sync was offline.
    let (_, levels) = super::roles::read_levels(room).await?;
    Ok(levels.user_can_trigger_room_notification(room.own_user_id()))
}

pub(super) async fn apply_mentions(
    room: &matrix_sdk::Room,
    content: &mut RoomMessageEventContentWithoutRelation,
    draft: &str,
    tokens: Option<&[usize]>,
) -> Result<()> {
    if let Some(tokens) = tokens {
        let notify = should_notify_room(room, draft, content.msgtype.body(), tokens).await?;
        crate::mentions::apply(content, room.own_user_id(), notify, draft);
    } else {
        content.mentions = Some(Default::default());
    }
    Ok(())
}

pub(super) fn text_content(
    body: &str,
    markdown: bool,
) -> Result<RoomMessageEventContentWithoutRelation> {
    ensure!(!body.trim().is_empty(), "enter a message");
    Ok(if markdown {
        RoomMessageEventContentWithoutRelation::text_markdown(body)
    } else {
        RoomMessageEventContentWithoutRelation::text_plain(body)
    })
}

pub(super) enum ComposerAction {
    Send(RoomMessageEventContentWithoutRelation),
    Help,
    DeveloperTools,
    BugReport(String),
    AddWidget(String),
    DiscardSession,
    ReviewDevice { device: String, fingerprint: String },
    Topic,
    SetTopic(String),
    MarkDirect(bool),
    OpenRoom { address: String, join: bool },
    ReviewLeave(Option<String>),
    Invite(matrix_sdk::ruma::OwnedUserId, Option<String>),
    InviteEmail(String),
    Upgrade(matrix_sdk::ruma::RoomVersionId, Vec<matrix_sdk::ruma::OwnedUserId>),
    ChangeRole(matrix_sdk::ruma::OwnedUserId, Option<matrix_sdk::ruma::Int>),
    DirectChat(matrix_sdk::ruma::OwnedUserId, String),
    People(super::People),
    Rename(super::EditTarget, String),
    Avatar(super::EditTarget, Option<matrix_sdk::ruma::OwnedMxcUri>),
}

pub(super) fn composer_action(
    body: &str,
    markdown: bool,
    commands: bool,
    room_context: Option<&str>,
) -> Result<ComposerAction> {
    use RoomMessageEventContentWithoutRelation as Content;
    let Some(command) = body.trim_start().strip_prefix('/').filter(|_| commands) else {
        return text_content(body, markdown).map(ComposerAction::Send);
    };
    if command.starts_with('/') {
        return text_content(command, markdown).map(ComposerAction::Send);
    }
    let (name, arg) = command
        .split_once(char::is_whitespace)
        .unwrap_or((command, ""));
    let arg = arg.trim_start();
    if let Some(content) = super::effects::command(name, arg) {
        room_context.context("use this command in the room composer")?;
        return Ok(ComposerAction::Send(content?));
    }
    let message = match name {
        "help" => return Ok(ComposerAction::Help),
        "devtools" => return Ok(ComposerAction::DeveloperTools),
        "rageshake" | "bugreport" => return Ok(ComposerAction::BugReport(arg.into())),
        "addwidget" => {
            room_context.context("use this command in the room composer")?;
            return Ok(ComposerAction::AddWidget(arg.to_owned()));
        }
        "join" | "j" | "goto" | "view" => {
            room_context.context("use this command in the room composer")?;
            return Ok(ComposerAction::OpenRoom {
                address: arg.into(),
                join: matches!(name, "join" | "j"),
            });
        }
        "converttodm" | "converttoroom" => {
            room_context.context("use this command in the room composer")?;
            ensure!(arg.is_empty(), "Usage: /{name}");
            return Ok(ComposerAction::MarkDirect(name == "converttodm"));
        }
        "part" => {
            room_context.context("use this command in the room composer")?;
            let alias = arg.trim();
            ensure!(alias.is_empty() || (alias.starts_with('#') && !alias.contains(char::is_whitespace)), "Usage: /part [#room:server]");
            return Ok(ComposerAction::ReviewLeave((!alias.is_empty()).then(|| alias.to_owned())));
        }
        "upgraderoom" => {
            room_context.context("use this command in the room composer")?;
            let mut args = arg.split_whitespace();
            let version = args.next().context("Usage: /upgraderoom <version> [@creator:server ...]")?.try_into()?;
            let creators = args.map(crate::mentions::command_user).collect::<Result<Vec<_>>>()
                .context("additional creators must be Matrix user IDs")?;
            return Ok(ComposerAction::Upgrade(version, creators));
        }
        "query" | "msg" => {
            let (id, message) = arg.split_once(char::is_whitespace).unwrap_or((arg, ""));
            let user = crate::mentions::command_user(id).with_context(|| format!("/{name} needs a Matrix user ID"))?;
            let message = message.trim_start();
            ensure!(name == "msg" || message.is_empty(), "Usage: /query @user:server");
            return Ok(ComposerAction::DirectChat(user, message.into()));
        }
        "topic" => {
            room_context.context("use this command in the room composer")?;
            return Ok(if arg.is_empty() { ComposerAction::Topic } else { ComposerAction::SetTopic(arg.into()) });
        }
        "ignore" | "unignore" => {
            let id = crate::mentions::command_user(arg).with_context(|| format!("Usage: /{name} @user:server"))?;
            return Ok(ComposerAction::People(super::People::Ignore(id.to_string(), name == "ignore")));
        }
        "discardsession" => {
            room_context.context("use this command in the room composer")?;
            ensure!(arg.is_empty(), "Usage: /discardsession");
            return Ok(ComposerAction::DiscardSession);
        }
        "verify" => {
            room_context.context("use this command in the room composer")?;
            let mut args = arg.split_whitespace();
            let (Some(device), Some(fingerprint), None) = (args.next(), args.next(), args.next()) else {
                anyhow::bail!("Usage: /verify <device-id> <device-fingerprint>");
            };
            return Ok(ComposerAction::ReviewDevice { device: device.into(), fingerprint: fingerprint.into() });
        }
        "myavatar" | "myroomavatar" | "roomavatar" => {
            let room = room_context.context("use this command in the room composer")?;
            let uri = if arg.trim().is_empty() {
                None
            } else {
                let uri: matrix_sdk::ruma::OwnedMxcUri = arg.trim().into();
                uri.validate().context("enter an mxc:// media URL or leave it empty to choose a picture")?;
                Some(uri)
            };
            let target = match name {
                "myavatar" => super::EditTarget::Account,
                "roomavatar" => super::EditTarget::Room(room.into()),
                _ => super::EditTarget::Membership(room.into()),
            };
            return Ok(ComposerAction::Avatar(target, uri));
        }
        "nick" | "myroomnick" | "roomnick" | "roomname" => {
            let room = room_context.context("use this command in the room composer")?;
            ensure!(!arg.trim().is_empty(), "Usage: /{name} <name>");
            let target = match name {
                "nick" => super::EditTarget::Account,
                "roomname" => super::EditTarget::Room(room.into()),
                _ => super::EditTarget::Membership(room.into()),
            };
            return Ok(ComposerAction::Rename(target, arg.into()));
        }
        "whois" => {
            let user = crate::mentions::command_user(arg).context("Usage: /whois @user:server")?;
            return Ok(ComposerAction::People(super::People::Open(user.to_string())));
        }
        "op" | "deop" => {
            room_context.context("use this command in the room composer")?;
            let usage = if name == "op" { "Usage: /op @user:server [power-level]" } else { "Usage: /deop @user:server" };
            let mut args = arg.split_whitespace();
            let user = crate::mentions::command_user(args.next().context(usage)?).context(usage)?;
            let level = match (name, args.next()) {
                ("op", Some(number)) => Some(matrix_sdk::ruma::Int::try_from(number.parse::<i64>().context(usage)?).context(usage)?),
                ("op", None) => Some(50.into()),
                (_, None) => None,
                _ => anyhow::bail!(usage),
            };
            ensure!(args.next().is_none(), usage);
            return Ok(ComposerAction::ChangeRole(user, level));
        }
        "invite" => {
            room_context.context("use this command in the room composer")?;
            let (user, reason) = arg.split_once(char::is_whitespace).unwrap_or((arg, ""));
            if super::identity_directory::is_email(user) {
                ensure!(reason.trim().is_empty(), "Matrix email invitations do not support a reason");
                return Ok(ComposerAction::InviteEmail(user.into()));
            }
            let user = crate::mentions::command_user(user).context("Usage: /invite @user:server [reason]")?;
            return Ok(ComposerAction::Invite(user, Some(reason.trim()).filter(|s| !s.is_empty()).map(str::to_owned)));
        }
        "remove" | "kick" | "ban" | "unban" => {
            use super::people::Moderation;
            let room = room_context.context("use this command in the room composer")?;
            let (user, reason) = arg.split_once(char::is_whitespace).unwrap_or((arg, ""));
            let reason = reason.trim();
            let action = match name {
                "ban" => Moderation::Ban,
                "unban" => {
                    ensure!(reason.is_empty(), "Usage: /unban @user:server");
                    Moderation::Unban
                }
                _ => Moderation::Kick,
            };
            let user = crate::mentions::command_user(user).with_context(|| format!("/{name} needs a Matrix user ID"))?;
            return Ok(ComposerAction::People(super::People::Moderate {
                room: room.into(),
                user: user.to_string(),
                action: Some(action),
                reason: reason.into(),
            }));
        }
        "plain" => text_content(arg, false),
        "spoiler" => {
            ensure!(!arg.trim().is_empty(), "Usage: /spoiler <message>");
            let html = arg.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('\n', "<br>");
            Ok(Content::text_html(arg, format!("<span data-mx-spoiler>{html}</span>")))
        }
        "rainbow" | "rainbowme" => {
            ensure!(!arg.trim().is_empty(), "Usage: /{name} <message>");
            let html = rainbow::html(arg);
            Ok(if name == "rainbowme" { Content::emote_html(arg, html) } else { Content::text_html(arg, html) })
        }
        "html" => {
            use matrix_sdk::ruma::html::{HtmlSanitizerMode, RemoveReplyFallback, sanitize_html};
            ensure!(!arg.trim().is_empty(), "Usage: /html <message>");
            let html = sanitize_html(arg, HtmlSanitizerMode::Strict, RemoveReplyFallback::No);
            Ok(Content::text_html(arg, html))
        }
        "me" => {
            ensure!(!arg.is_empty(), "enter an action after /me");
            Ok(if markdown {
                Content::emote_markdown(arg)
            } else {
                Content::emote_plain(arg)
            })
        }
        "shrug" | "tableflip" | "unflip" | "lenny" => {
            let prefix = match name {
                "shrug" => r"¯\_(ツ)_/¯",
                "tableflip" => "(╯°□°）╯︵ ┻━┻",
                "unflip" => "┬──┬ ノ( ゜-゜ノ)",
                _ => "( ͡° ͜ʖ ͡°)",
            };
            Ok(Content::text_plain(if arg.is_empty() {
                prefix.into()
            } else {
                format!("{prefix} {arg}")
            }))
        }
        _ => anyhow::bail!("Unknown command /{name}. Start with // to send a literal slash."),
    }?;
    Ok(ComposerAction::Send(message))
}

#[test]
fn effect_prefix_removal_cannot_turn_a_code_sample_into_a_mention() {
    let sender = matrix_sdk::ruma::user_id!("@me:test");
    let sample = crate::mentions::markup(matrix_sdk::ruma::user_id!("@bob:test"));
    let draft = format!("/confetti\n\n    {sample}");
    assert!(crate::mentions::spans(&draft).is_empty());
    let ComposerAction::Send(mut content) = composer_action(&draft, true, true, Some("!a:test")).unwrap()
    else { panic!("expected an effect message") };
    crate::mentions::apply(&mut content, sender, false, &draft);
    assert_eq!(json!(content)["m.mentions"], json!({}));
    assert_eq!(content.msgtype.body(), sample);

    let user = matrix_sdk::ruma::user_id!("@ivy:test");
    let draft = format!("{draft}\n\nHi {}", crate::mentions::markup(user));
    let ComposerAction::Send(mut content) = composer_action(&draft, true, true, Some("!a:test")).unwrap()
    else { panic!("expected an effect message") };
    crate::mentions::apply(&mut content, sender, false, &draft);
    assert_eq!(json!(content)["m.mentions"], json!({"user_ids":[user]}));
    assert_eq!(content.msgtype.body(), format!("{sample}\n\nHi {user}"));
}

#[test]
fn effect_commands_only_notify_for_selected_argument_tokens() {
    let sender = matrix_sdk::ruma::user_id!("@me:test");
    for (argument, selected, expected) in [
        ("Congratulations @room", vec![16], json!({"room":true})),
        ("🎉 @room", vec![3], json!({"room":true})),
        ("Congratulations @room", vec![], json!({})),
        ("Congratulations @room", vec![15], json!({})),
        ("> @room", vec![2], json!({})),
    ] {
        let prefix = " /confetti  ";
        let draft = format!("{prefix}{argument}");
        let start = prefix.encode_utf16().count();
        let tokens: Vec<_> = selected.into_iter().map(|pos| pos + start).collect();
        let ComposerAction::Send(mut content) = composer_action(&draft, true, true, Some("!a:test")).unwrap()
        else { panic!("expected an effect message") };
        let notify = crate::mentions::intentional_room(&draft, content.msgtype.body(), &tokens);
        crate::mentions::apply(&mut content, sender, notify, &draft);
        let wire = json!(content);
        assert_eq!(wire["msgtype"], "nic.custom.confetti");
        assert_eq!(wire["body"], argument);
        assert_eq!(wire["m.mentions"], expected, "{wire}");
    }
}

#[derive(Default, PartialEq, serde::Deserialize, serde::Serialize)]
struct Pins {
    pinned: Vec<matrix_sdk::ruma::OwnedEventId>,
    #[serde(flatten)]
    extra: serde_json::Map<String, Value>,
}

async fn check_reaction_permission(room: &matrix_sdk::Room) -> Result<()> {
    let (_, levels) = super::roles::read_levels(room).await?;
    ensure!(
        levels.user_can_send_message(
            room.own_user_id(),
            matrix_sdk::ruma::events::MessageLikeEventType::Reaction,
        ),
        "your role cannot send reactions"
    );
    Ok(())
}

impl Pins {
    async fn read(room: &matrix_sdk::Room) -> Result<Self> {
        use matrix_sdk::ruma::{
            api::{client::state::get_state_event_for_key, error::ErrorKind},
            events::StateEventType,
        };
        let request = get_state_event_for_key::v3::Request::new(
            room.room_id().to_owned(), StateEventType::RoomPinnedEvents, String::new(),
        );
        match room.client().send(request).await {
            Ok(r) => Ok(r.into_content().deserialize_as_unchecked()?),
            Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => Ok(Self::default()),
            Err(e) => Err(e.into()),
        }
    }
}

impl Actor {
    async fn writable_pins(&self, room_id: &str) -> Result<(&matrix_sdk::Room, Pins)> {
        use matrix_sdk::ruma::events::StateEventType;
        ensure!(!self.account.as_ref().context("sign in first")?.guest, "sign in to pin messages");
        let room = self.timeline(room_id)?.room();
        let pins = Pins::read(room).await?;
        let (_, levels) = super::roles::read_levels(room).await?;
        ensure!(levels.user_can_send_state(room.own_user_id(), StateEventType::RoomPinnedEvents),
            "your role cannot change pinned messages");
        // Another editor may have changed the list or its extensions during the power lookup.
        ensure!(pins == Pins::read(room).await?,
            "Pinned messages changed. Check the list and try again.");
        Ok((room, pins))
    }

    pub(super) async fn unpin_all(&self, room_id: &str, expected: &[String]) -> Result<()> {
        let (room, mut pins) = self.writable_pins(room_id).await?;
        ensure!(pins.pinned.iter().map(|id| id.as_str()).eq(expected.iter().map(String::as_str)),
            "Pinned messages changed. Check the list and try again.");
        if !pins.pinned.is_empty() {
            pins.pinned.clear();
            room.send_state_event_raw("m.room.pinned_events", "", json!(pins)).await?;
        }
        Ok(())
    }

    pub(super) async fn set_pin(&self, room_id: &str, event_id: &str, pin: bool) -> Result<()> {
        let event = matrix_sdk::ruma::EventId::parse(event_id)?;
        if pin {
            let timeline = self.timeline(room_id)?;
            let in_room = timeline.item_by_event_id(&event).await.is_some();
            let in_thread = if !in_room && let Some(thread) = &self.thread_timeline
                && thread.timeline.room().room_id().as_str() == room_id
            {
                thread.timeline.item_by_event_id(&event).await.is_some()
            } else {
                false
            };
            ensure!(
                in_room || in_thread,
                "message is no longer in this room's timeline"
            );
        }
        let (room, mut pins) = self.writable_pins(room_id).await?;
        if pins.pinned.contains(&event) != pin {
            if pin {
                pins.pinned.push(event.clone());
            } else {
                pins.pinned.retain(|p| p != &event);
            }
            room.send_state_event_raw("m.room.pinned_events", "", json!(pins)).await?;
            if pin && let Some(reads) = &self.pin_reads {
                reads.pinned(room, event);
            }
        }
        Ok(())
    }
    pub(super) async fn message_action(
        &self,
        room: &str,
        row: &str,
        action: MessageAction,
        submission: Option<&super::drafts::Submission>,
    ) -> Result<Value> {
        ensure!(
            !self.account.as_ref().context("sign in first")?.guest
                || matches!(&action, MessageAction::Permalink | MessageAction::ViewSource | MessageAction::Cancel),
            "sign in to interact with messages"
        );
        let timeline = self.timeline(room)?;
        let timeline = if row.starts_with("thread-") {
            &self.thread_timeline.as_ref()
                .filter(|t| t.timeline.room().room_id().as_str() == room)
                .context("thread is no longer open")?.timeline
        } else if row.starts_with("pin-") {
            ensure!(matches!(&action, MessageAction::Forward(_) | MessageAction::Remove(_) | MessageAction::Vote(_)),
                "open this message in its timeline first");
            let state = self.handle.state.read().unwrap();
            let pin = state.loaded_pins().find(|r| r.id == row).context("pin is no longer available")?;
            ensure!(!state.display_row(pin).hidden_by_policy, "this message is hidden");
            &self.pins.as_ref().context("pin is no longer available")?.timeline
        } else {
            timeline
        };
        let items = timeline.items().await;
        let event = items
            .iter()
            .find(|item| item.unique_id().0 == row)
            .and_then(|item| item.as_event())
            .context("message is no longer in this timeline")?;
        let id = event.identifier();
        if matches!(&action, MessageAction::Reply(..) | MessageAction::Thread(..) | MessageAction::Edit(..)) {
            let room = timeline.room();
            ensure!(
                super::room_access::can_send_messages(room, &room.power_levels().await?),
                "your role cannot send messages in this room"
            );
        }
        let event_id = || {
            event
                .event_id()
                .map(ToOwned::to_owned)
                .context("message has not been sent yet")
        };
        match action {
            MessageAction::MediaPreview(visible) => {
                let id = event_id()?;
                ensure!(
                    event.content().is_sticker()
                        || self
                            .handle
                            .state
                            .read()
                            .unwrap()
                            .download(room, id.as_str())
                            .is_some(),
                    "this message has no attachment"
                );
                let overrides = super::media_policy::set_event_override(
                    &timeline.room().client(),
                    id.as_str(),
                    visible,
                )
                .await?;
                self.handle.edit(|s| s.media_event_overrides = overrides);
            }
            MessageAction::Vote(answers) => {
                let poll = event
                    .content()
                    .as_poll()
                    .context("this message is not a poll")?;
                super::polls::vote(timeline.room(), poll.results(), event_id()?, answers).await?;
            }
            MessageAction::Forward(destination) => {
                use matrix_sdk::ruma::{
                    RoomId,
                    events::{
                        AnyMessageLikeEventContent, MessageLikeEventContent,
                        room::message::RoomMessageEventContent,
                    },
                };
                let source = event_id()?;
                // Rebuild mentions from the copy. A reply can name its original
                // sender in m.mentions without mentioning them in the body.
                let content: AnyMessageLikeEventContent =
                    if let Some(sticker) = event.content().as_sticker() {
                        let mut content = sticker.content().clone();
                        content.relates_to = None;
                        content.into()
                    } else {
                        let message = event
                            .content()
                            .as_message()
                            .context("this event cannot be forwarded")?;
                        ensure!(!matches!(message.msgtype(), MessageType::VerificationRequest(_)),
                            "verification requests cannot be forwarded");
                        let mut content = RoomMessageEventContent::new(forwarded_message(message.msgtype()));
                        content.mentions = Some(forwarded_mentions(
                            &content.msgtype, timeline.room().own_user_id(),
                        ));
                        content.into()
                    };
                let target = timeline
                    .room()
                    .client()
                    .get_room(&RoomId::parse(destination)?)
                    .context("destination room not found")?;
                ensure!(
                    !target.is_space() && target.state() == matrix_sdk::RoomState::Joined,
                    "choose a joined chat room"
                );
                if target.encryption_state().is_unknown() {
                    target.request_encryption_state().await?;
                }
                let power = target.power_levels().await?;
                ensure!(
                    super::room_access::can_send_messages(&target, &power)
                        && (super::room_access::RoomAccess::encryption(&target) == Some(true)
                            || power.user_can_send_message(target.own_user_id(), content.event_type())),
                    "your role cannot send to this room"
                );
                // Checking the destination can involve a network request. The
                // original can be redacted, unpinned or hidden in the meantime.
                ensure!(self.handle.state.read().unwrap().visible_message(room, row)
                    .is_some_and(|r| r.event_id.as_deref() == Some(source.as_str())),
                    "message is no longer available");
                target.send_queue().send(content).await?;
            }
            MessageAction::Reply(ref body, markdown, ref mentions) | MessageAction::Thread(ref body, markdown, ref mentions) => {
                let thread = matches!(action, MessageAction::Thread(..));
                let reply = Reply {
                    event_id: event_id()?,
                    enforce_thread: if thread {
                        EnforceThread::Threaded(ReplyWithinThread::No)
                    } else if row.starts_with("thread-") {
                        EnforceThread::Threaded(ReplyWithinThread::Yes)
                    } else {
                        EnforceThread::MaybeThreaded
                    },
                    add_mentions: if thread { AddMentions::No } else { AddMentions::Yes },
                };
                let mut content = text_content(body, markdown)?;
                apply_mentions(timeline.room(), &mut content, body, mentions.as_deref()).await?;
                let message = timeline
                    .room()
                    .make_reply_event(content, reply)
                    .await?;
                timeline.send_with_extra_content(message.into(), self.send_timing_metadata()).await?;
            }
            MessageAction::Edit(body, markdown, mentions, _) => {
                let submission = submission.filter(|s| s.matches_edit(&id, event.transaction_id()))
                    .context("the edit target changed")?;
                ensure!(
                    event.is_editable()
                        && event
                            .content()
                            .as_message()
                            .is_some_and(|m| matches!(m.msgtype(), MessageType::Text(_))),
                    "only your text messages can be edited here"
                );
                let mut content = text_content(&body, markdown)?;
                apply_mentions(timeline.room(), &mut content, &body, mentions.as_deref()).await?;
                if event.is_remote_event() {
                    // The SDK edit helper compares against the original event.
                    // Compare with the displayed revision so retaining a mention
                    // introduced by an earlier edit doesn't alert twice.
                    use matrix_sdk::ruma::events::room::message::ReplacementMetadata;
                    let previous = event.content().as_message().and_then(|m| m.mentions()).cloned();
                    let edit = content.make_replacement(ReplacementMetadata::new(event_id()?, previous));
                    timeline.send(edit.into()).await?;
                } else {
                    timeline.edit(&id, EditedContent::RoomMessage(content)).await?;
                }
                if let Some(id) = event.event_id()
                    && let Err(e) = self.finish_message_edit(submission, id).await
                {
                    self.handle.edit(|s| s.notice = format!("Message edited. Could not clear its saved edit: {e}"));
                }
            }
            MessageAction::React(key) => {
                ensure!(!key.trim().is_empty(), "enter a reaction");
                let room = timeline.room();
                if let Some(reaction) = event
                    .reactions()
                    .get(&key)
                    .and_then(|users| users.get(room.own_user_id()))
                {
                    use matrix_sdk_ui::timeline::EventSendState;
                    let sent = matches!(reaction.send_state, None | Some(EventSendState::Sent { .. }));
                    let power = if sent {
                        super::roles::read_levels(room).await?.1
                    } else {
                        room.power_levels().await?
                    };
                    ensure!(
                        power.user_can_redact_own_event(room.own_user_id()),
                        "your role cannot remove this reaction"
                    );
                    if sent {
                        // Don't turn a removal into an addition if sync removed it during the lookup.
                        ensure!(timeline.item_by_event_id(&event_id()?).await.is_some_and(|item|
                            item.reactions().get(&key).is_some_and(|users| users.contains_key(room.own_user_id()))),
                            "reaction is no longer available");
                    }
                } else {
                    check_reaction_permission(room).await?;
                    // Another device may have added this reaction during the lookup.
                    if let Some(target) = event.event_id() {
                        ensure!(
                            timeline.item_by_event_id(target).await.is_some_and(|item| {
                                !item.reactions().get(&key)
                                    .is_some_and(|users| users.contains_key(room.own_user_id()))
                            }),
                            "message or reaction changed; check the message again"
                        );
                    }
                }
                let added = timeline.toggle_reaction(&id, &key).await?;
                if added && emojis::get(&key).is_some() {
                    match super::recent_emoji::record(&room.client(), &key).await {
                        Ok(choices) => self.handle.edit(|s| s.emoji_history = choices),
                        Err(error) => self
                            .handle
                            .edit(|s| s.notice = format!("Saving frequently used emoji: {error}")),
                    }
                }
                return Ok(json!(added));
            }
            MessageAction::Remove(reason) => {
                let room = timeline.room();
                let reason = (!reason.is_empty()).then_some(reason.as_str());
                if let Some(target) = event.event_id() {
                    let (_, levels) = super::roles::read_levels(room).await?;
                    ensure!(can_redact(&levels, room.own_user_id(), event.sender().as_str()),
                        "your role cannot remove this message");
                    ensure!(timeline.item_by_event_id(target).await.is_some_and(|item| !item.content().is_redacted()),
                        "message is no longer available");
                    // Await Synapse's decision so a refusal keeps the confirmation open for retry.
                    room.redact(target, reason, None).await?;
                } else {
                    // Only the SDK can abort a pending echo and handle a racing send.
                    ensure!(room.power_levels().await?.user_can_redact_own_event(room.own_user_id()),
                        "your role cannot remove this message");
                    timeline.redact(&id, reason).await?;
                }
            }
            MessageAction::EndPoll => {
                let room = timeline.room();
                let power = room.power_levels().await?;
                ensure!(can_redact(&power, room.own_user_id(), event.sender().as_str()),
                    "your role cannot end this poll");
                let poll = event
                    .content()
                    .as_poll()
                    .context("this message is not a poll")?;
                room.send_queue()
                    .send(super::polls::end(poll.results(), event_id()?)?.into())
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
            MessageAction::ViewSource => {
                use matrix_sdk::ruma::{OwnedEventId, api::client::room::get_room_event};
                let raw = event.latest_json().context("event source is not available yet")?;
                let local: Value = serde_json::from_str(raw.json().get())?;
                let id = raw.get_field::<OwnedEventId>("event_id")?.context("missing event ID")?;
                let local_source = serde_json::to_string_pretty(&local)?;
                let mut source = json!({"event":id, "room":room});
                source["editor"] = json!(super::source_editor::template(timeline.room(), event, &local).await);
                if let Some(content) = event.original_json().and_then(|e| e.get_field::<Value>("content").ok().flatten())
                    && content["m.relates_to"]["rel_type"] == "m.thread"
                {
                    source["thread"] = content["m.relates_to"]["event_id"].clone();
                }
                if local["type"] == "m.room.encrypted" {
                    source["original"] = local_source.into();
                    source["encrypted"] = true.into();
                } else if event.latest_edit_json().is_none() && event.encryption_info().is_none() {
                    source["original"] = local_source.into();
                } else {
                    // The timeline retains clear JSON. Read the actual wire event,
                    // using the replacement's ID when the message was edited.
                    let room = timeline.room();
                    let client = room.client();
                    let request = get_room_event::v3::Request::new(room.room_id().to_owned(), id);
                    match client.send(request).with_request_config(client.request_config().disable_retry()).await {
                        Ok(response) => {
                            let original: Value = serde_json::from_str(response.event.json().get())?;
                            if original["type"] == "m.room.encrypted" {
                                source["decrypted"] = local_source.into();
                                source["encrypted"] = true.into();
                            }
                            source["original"] = serde_json::to_string_pretty(&original)?.into();
                        }
                        Err(e) => {
                            source["cached"] = local_source.into();
                            source["error"] = format!("Could not load original event: {e}").into();
                        }
                    }
                }
                return Ok(source);
            }
            MessageAction::EditSource(edit) => {
                ensure!(self.handle.media.session_id().as_deref() == Some(&edit.session), "session changed");
                return edit.send(timeline.room(), event).await;
            }
            MessageAction::Report(reason) => {
                ensure!(!reason.trim().is_empty(), "enter a reason for the report");
                timeline
                    .room()
                    .report_content(event_id()?, Some(reason.trim().into()))
                    .await?;
            }
            MessageAction::Retry => {
                ensure!(
                    timeline.retry_send(&id, SendTarget::Event).await?,
                    "nothing to retry"
                );
            }
            MessageAction::RetryReactions => {
                check_reaction_permission(timeline.room()).await?;
                for key in failed_reactions(event, timeline.room().own_user_id()) {
                    timeline.retry_send(&id, SendTarget::Reaction { key: key.clone() }).await?;
                }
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

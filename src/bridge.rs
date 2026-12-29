use crate::backend::{
    Backend, Command, EditRequest, EditTarget, IdentifierEdit, MessageAction, PasswordReset, People, ProfileEdit,
    InviteRule, Lookup, NewRoomAccess, RoomAction,
};
use crate::media::AttachmentTarget;
use async_channel::Sender;
use herdr_shell::{HostArguments, HostError, HostModule, HostValue};
use serde_json::{Value, json};
mod image_viewer;
mod timeline;
mod audio_seek_bar;
mod video_preview;
mod room_widget;
use image_viewer::ImageTarget;

const SHORTCUT_MODIFIER: &str = if cfg!(target_os = "macos") { "Cmd" } else { "Ctrl" };

fn host(value: Value) -> HostValue {
    match value {
        Value::Null => HostValue::Null,
        Value::Bool(b) => HostValue::Bool(b),
        Value::Number(n) => HostValue::Number(n.as_f64().unwrap()),
        Value::String(s) => HostValue::Str(s),
        Value::Array(a) => HostValue::Array(a.into_iter().map(host).collect()),
        Value::Object(o) => HostValue::Object(o.into_iter().map(|(k, v)| (k, host(v))).collect()),
    }
}

fn emoji_suggestions(query: &str) -> Value {
    let query = query.trim().trim_matches(':').to_lowercase();
    if query.is_empty() {
        return json!([]);
    }
    let mut matches: Vec<_> = emojis::iter()
        .filter_map(|emoji| {
            let rank = emoji.shortcodes().filter_map(|code| {
                let offset = code.find(&query)?;
                Some((usize::from(code != query), offset, code.len()))
            }).min().or_else(|| {
                let offset = emoji.name().to_lowercase().find(&query)?;
                Some((2, offset, emoji.name().len()))
            })?;
            Some((rank, emoji))
        })
        .collect();
    matches.sort_by_key(|(rank, _)| *rank);
    Value::Array(matches.into_iter().take(8).map(|(_, emoji)| {
        json!({"emoji":emoji.as_str(), "name":emoji.name(), "shortcode":emoji.shortcode()})
    }).collect())
}

fn optional_text(args: &HostArguments, i: usize) -> Result<Option<&str>, HostError> {
    if args.len() <= i { return Ok(None); }
    let text = args.string(i)?;
    Ok((!text.is_empty()).then_some(text))
}

fn creation_topic(args: &HostArguments, i: usize) -> Result<Option<String>, HostError> {
    // QuickJS passes an explicit `undefined` as HostValue::Null.
    if args.get(i).is_some_and(HostValue::is_null) { return Ok(None); }
    Ok(optional_text(args, i)?.map(str::to_owned))
}

#[test]
fn room_creation_omits_missing_and_empty_topics() {
    let topic = |values: Vec<HostValue>| creation_topic(&HostArguments::new(values), 0);
    assert_eq!(topic(vec![]).unwrap(), None);
    assert_eq!(topic(vec![HostValue::Null]).unwrap(), None);
    assert_eq!(topic(vec!["".into()]).unwrap(), None);
    assert_eq!(topic(vec!["  Fern  ".into()]).unwrap().as_deref(), Some("  Fern  "));
    assert!(topic(vec![false.into()]).is_err());
}

fn server(s: &str) -> Result<matrix_sdk::ruma::OwnedServerName, HostError> {
    matrix_sdk::ruma::ServerName::parse(s)
        .map_err(|e| HostError::new(format!("invalid server name: {e}")))
}

fn attachment_target(
    args: &HostArguments,
    thread_index: usize,
) -> Result<AttachmentTarget, HostError> {
    let thread = if args.len() > thread_index {
        Some(
            matrix_sdk::ruma::EventId::parse(args.string(thread_index)?)
                .map_err(|_| HostError::new("invalid thread root event ID"))?,
        )
    } else {
        None
    };
    Ok(AttachmentTarget {
        room: args.string(0)?.into(),
        thread,
    })
}

fn emoji_catalog() -> Value {
    use emojis::Group::*;
    let groups: &[(&str, &[emojis::Group])] = &[
        ("Smileys & People", &[SmileysAndEmotion, PeopleAndBody]),
        ("Animals & Nature", &[AnimalsAndNature]),
        ("Food & Drink", &[FoodAndDrink]),
        ("Activities", &[Activities]),
        ("Travel & Places", &[TravelAndPlaces]),
        ("Objects", &[Objects]),
        ("Symbols", &[Symbols]),
        ("Flags", &[Flags]),
    ];
    Value::Array(groups.iter().map(|(name, groups)| {
        let choices: Vec<_> = groups.iter().flat_map(|group| group.emojis()).map(|e| {
            json!({"emoji":e.as_str(), "name":e.name(), "shortcodes":e.shortcodes().collect::<Vec<_>>()})
        }).collect();
        json!({"name":name, "choices":choices})
    }).collect())
}

#[derive(Clone)]
pub enum ShareTarget {
    Room(String),
    Message(String),
    Space(String),
    Profile(String),
}

#[derive(Clone, Default)]
pub enum FramePage {
    #[default]
    Chat,
    FocusComposer { target: AttachmentTarget, session: String },
    Account,
    AccountAvatar,
    Labs,
    Mjolnir,
    Keyboard,
    Analytics,
    Sessions,
    Security,
    LinkDevice,
    Feedback,
    ManageAccount,
    Authenticate { register: bool },
    WidgetPermission(String),
    Integrations { room: String, session: String, manager: Option<crate::backend::IntegrationManager>, screen:crate::backend::ManagerScreen },
    Stickers { target: AttachmentTarget, session: String, picker: Option<crate::backend::stickers::Picker>, manager: Option<crate::backend::IntegrationManager> },
    Room { id: String, tab: &'static str },
    Voice(AttachmentTarget),
    Location(AttachmentTarget),
    Share { target: ShareTarget, session: String, event_link: Option<String>, link: String },
    Image(ImageTarget),
    MessageSource { room: String, row: String, session: String, history: Option<u64>, source: Value },
    RoomExport { room: String, session: String, name: String },
    EmailInvite { room: String, session: String, info: Value },
    ComposerInfo { room: String, session: String, info: Value, draft: Option<crate::backend::Submission> },
}

pub fn chat(
    backend: &Backend,
    frame: Sender<FramePage>,
    picker: Sender<FilePicker>,
    native_files: Sender<NativeFilePicker>,
    invite_prompts: Sender<InvitePrompt>,
    widget_prompts: Sender<WidgetRequest>,
    inline_widgets: bool,
) -> HostModule {
    let declarations = crate::config::API
        .trim()
        .strip_prefix("declare module \"chatrix\" {")
        .unwrap()
        .strip_suffix('}')
        .unwrap();
    let media = backend.media.clone();
    let attachments = media.clone();
    let downloads = backend.clone();
    let edit_history = backend.clone();
    let remove_edit = backend.clone();
    let images = backend.clone();
    let image_frame = frame.clone();
    let room_pictures = backend.clone();
    let room_picture_frame = frame.clone();
    let profile_pictures = backend.clone();
    let profile_picture_frame = frame.clone();
    let preview_images = backend.clone();
    let preview_image_frame = frame.clone();
    let preview_downloads = backend.clone();
    let preview_download_picker = native_files.clone();
    let preview_file_downloads = backend.clone();
    let preview_file_picker = native_files.clone();
    let preview_audio_downloads = backend.clone();
    let preview_audio_picker = native_files.clone();
    let preview_video_downloads = backend.clone();
    let preview_video_picker = native_files.clone();
    let audio = backend.clone();
    let seeker = backend.clone();
    let seek_bar = backend.clone();
    let video_preview = backend.clone();
    let room_widget = backend.clone();
    let video = backend.clone();
    let preview_video = backend.clone();
    let playback = backend.clone();
    let preview_playback = backend.clone();
    let recorder = frame.clone();
    let stickers = frame.clone();
    let sticker_backend = backend.clone();
    let composer_frame = frame.clone();
    let manager_frame = frame.clone();
    let manager_backend = backend.clone();
    let composer_invites = invite_prompts.clone();
    let composer_focus = frame.clone();
    let focus_media = backend.media.clone();
    let location = frame.clone();
    let location_state = backend.state.clone();
    let share = frame.clone();
    let share_backend = backend.clone();
    let room_share = frame.clone();
    let room_share_backend = backend.clone();
    let profile_share = frame.clone();
    let profile_share_backend = backend.clone();
    let source_frame = frame.clone();
    let source_backend = backend.clone();
    let export_frame = frame.clone();
    let export_backend = backend.clone();
    let discard = media.clone();
    let drafts = backend.clone();
    let edits = backend.clone();
    let adjacent = backend.clone();
    let edit_focus = backend.clone();
    let message_menus = backend.state.clone();
    let selection = backend.clone();
    let insert = backend.clone();
    let caret = backend.clone();
    let history = backend.clone();
    let typing = backend.clone();
    let previews = backend.clone();
    let sorting = backend.clone();
    let irc_width = backend.clone();
    let section_announcement = backend.clone();
    let home = backend.clone();
    let themes = backend.clone();
    let mention_images = backend.clone();
    let spelling = backend.state.clone();
    let spelling_suggestions = backend.state.clone();
    let spelling_dictionary = backend.clone();
    let mut module = HostModule::new("chatrix")
        .declarations(declarations)
        .component("AudioSeekBar", move |args, _, _| audio_seek_bar::build(args, &seek_bar))
        .component("VideoPreview", move |args, _, _| video_preview::build(args, &video_preview))
        .component("RoomWidget", move |args, _, _| room_widget::build(args, &room_widget))
        .async_function("reviewEmailInvite", {
            let backend = backend.clone();
            let frame = frame.clone();
            move |args| {
                let backend = backend.clone();
                let frame = frame.clone();
                let address = args.string(0)?.to_owned();
                let room = args.string(1)?.to_owned();
                let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
                Ok(async move {
                    let info = backend.request(Command::ReviewEmailInvite { room:room.clone(), address })
                        .await.map_err(|e| HostError::new(format!("{e:#}")))?;
                    if backend.media.session_id().as_ref() != Some(&session) {
                        return Err(HostError::new("session changed"));
                    }
                    frame.try_send(FramePage::EmailInvite { room, session, info })
                        .map_err(|_| HostError::new("window closed"))?;
                    Ok(HostValue::Null)
                })
            }
        })
        .async_function("startGroupChat", {
            let backend = backend.clone();
            move |args| {
                let recipients = string_array(args.value(0)?)?;
                if recipients.len() < 2 { return Err(HostError::new("choose at least two people")); }
                let action = People::FirstMessage { recipients, text: args.string(1)?.into() };
                let backend = backend.clone();
                Ok(async move { execute(backend, Command::People(action)).await })
            }
        })
        .async_function("invitePerson", {
            let backend = backend.clone();
            move |args| {
                let backend = backend.clone();
                let prompts = invite_prompts.clone();
                let user = args.string(0)?.to_owned();
                let room = args.string(1)?.to_owned();
                let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
                Ok(async move {
                    let result = execute(backend.clone(), Command::People(People::Invite(user.clone(), room.clone()))).await?;
                    let HostValue::Str(message) = result else { return Ok(result) };
                    let never_warn = confirm_invitation(&prompts, message).await?;
                    execute(backend, Command::People(People::ConfirmInvite { user, room, session, never_warn })).await
                })
            }
        })
        .async_function("dismissSectionsAnnouncement", move |_| {
            let backend = section_announcement.clone();
            Ok(async move { execute(backend, Command::Room(RoomAction::DismissSectionsAnnouncement)).await })
        })
        .async_function("setIrcDisplayNameWidth", move |args| {
            let backend = irc_width.clone();
            let room = args.string(0)?.to_owned();
            let width = if args.len() > 1 {
                Some(u16::try_from(args.integer(1)?).map_err(|_| HostError::new("invalid sender width"))?)
            } else {
                None
            };
            Ok(async move { execute(backend, Command::IrcDisplayNameWidth { room, width, require_open: true }).await })
        })
        .async_function("setDeviceTheme", move |args| {
            let backend = themes.clone();
            let (key, value) = match args.string(0)? {
                "system" => ("use_system_theme", "true"),
                value @ ("light" | "dark" | "light-high-contrast") => ("selectTheme", value),
                value if value.strip_prefix("custom-").is_some_and(|name| !name.is_empty()) => ("selectTheme", value),
                _ => return Err(HostError::new("choose a built-in or configured theme")),
            };
            let command = Command::Appearance(key.into(), value.into());
            Ok(async move { execute(backend, command).await })
        })
        .async_function("setAllRoomsInHome", move |args| {
            let backend = home.clone();
            let value = if args.is_empty() { String::new() } else { args.boolean(0)?.to_string() };
            Ok(async move {
                execute(backend, Command::AccountPreference("Spaces.allRoomsInHome".into(), value)).await
            })
        })
        .async_function("setRoomListSort", move |args| {
            let backend = sorting.clone();
            let value = args.string(0)?.to_owned();
            Ok(async move {
                execute(
                    backend,
                    Command::Appearance("RoomList.preferredSorting".into(), value),
                )
                .await
            })
        })
        .async_function("setRoomListMessagePreviews", move |args| {
            let backend = previews.clone();
            let value = args.boolean(0)?.to_string();
            Ok(async move { execute(backend, Command::Appearance("RoomList.showMessagePreview".into(), value)).await })
        })
        .function("setTyping", move |args| {
            typing
                .typing_notice(args.string(0)?, args.boolean(1)?)
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .function("setComposerDraft", move |args| {
            drafts
                .set_draft(
                    args.string(0)?,
                    args.string(1)?,
                    args.get(2).filter(|v| !v.is_null()).map(|_| args.string(2)).transpose()?,
                    mention_tokens(args.get(3))?.unwrap_or_default(),
                )
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .function("setMessageEditDraft", move |args| {
            let text = if args.value(2)?.is_null() { None } else { Some(args.string(2)?) };
            edits.set_message_edit(args.string(0)?, args.string(3).ok(), args.string(1)?, text,
                mention_tokens(args.get(4))?.unwrap_or_default())
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .function("moveMessageEdit", move |args| {
            let forward = match args.string(1)? {
                "next" => true,
                "previous" => false,
                _ => return Err(HostError::new("expected previous or next")),
            };
            let from = if args.value(2)?.is_null() { None } else { Some(args.string(2)?) };
            let result = adjacent.move_message_edit(args.string(0)?, args.string(3).ok(), from, forward)
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(host(json!(result)))
        })
        .function("takeMessageEditFocus", move |args| {
            Ok(HostValue::Bool(edit_focus.take_edit_focus(args.string(0)?, args.string(2).ok(), args.string(1)?)))
        })
        .function("takeMessageMenuRequest", move |args| {
            Ok(host(json!(message_menus.write().unwrap().take_message_menu(args.string(0)?, args.string(1).ok()))))
        })
        .function("rememberComposerSelection", move |args| {
            let offset = |index| {
                usize::try_from(args.integer(index)?)
                    .map_err(|_| HostError::new("invalid selection offset"))
            };
            selection.remember_composer_selection(
                args.string(0)?, args.string(1)?, offset(2)?, offset(3)?,
            );
            Ok(HostValue::Null)
        })
        .function("insertComposerText", move |args| {
            insert.insert_composer_text(args.string(0)?, args.string(1)?)
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .function("takeComposerCaret", move |args| {
            Ok(host(json!(caret.take_composer_caret(args.string(0)?))))
        })
        .function("recallComposerDraft", move |args| {
            let older = match args.string(1)? {
                "older" => true,
                "newer" => false,
                _ => return Err(HostError::new("choose older or newer")),
            };
            let recalled = history.recall_draft(attachment_target(args, 2)?, older)
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(host(json!(recalled)))
        })
        .async_function("chooseAttachment", move |args| {
            Ok(pick_file(picker.clone(), FileTarget::Attachment(attachment_target(args, 1)?)))
        })
        .function("audioPlayback", move |args| {
            if args.is_empty() { return Ok(host(playback.media.audio_playback(None))); }
            let room = args.string(0)?;
            let event = args.string(1)?;
            let state = playback.state.read().unwrap();
            let Some(file) = state.download(room, event).filter(|file| file.audio) else {
                return Ok(HostValue::Null);
            };
            Ok(host(playback.media.audio_playback(Some((room, event, file)))))
        })
        .function("previewAudioPlayback", move |args| {
            let room = args.string(0)?;
            let event = args.string(1)?;
            let state = preview_playback.state.read().unwrap();
            let Some(file) = state.preview_track(room, event).and_then(|id| preview_playback.media.registered_download(id)) else {
                return Ok(HostValue::Null);
            };
            Ok(host(preview_playback.media.audio_playback(Some((room, event, &file)))))
        })
        .function("openVoiceRecorder", move |args| {
            recorder.try_send(FramePage::Voice(attachment_target(args, 1)?))
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .function("openStickerPicker", move |args| {
            let target = attachment_target(args, 1)?;
            let state = sticker_backend.state.read().unwrap();
            if !target.can_post(&state) || !state.stickers_enabled() { return Err(HostError::new("stickers unavailable here")); }
            let session = sticker_backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            stickers.try_send(FramePage::Stickers { target, session, picker:state.sticker_picker.clone(), manager:state.integration_manager.clone() })
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .function("openLocationShare", move |args| {
            if location_state.read().unwrap().setting_defaults.location_sharing == Some(false) {
                return Err(HostError::new("location sharing disabled by deployment"));
            }
            location.try_send(FramePage::Location(attachment_target(args, 1)?))
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .function("openRoomExport", move |args| {
            let id = args.string(0)?;
            let s = export_backend.state.read().unwrap();
            let room = s.rooms.iter().find(|r| r.id == id && s.selection.room == id && !r.space)
                .ok_or_else(|| HostError::new("choose the open room"))?;
            let session = export_backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            export_frame.try_send(FramePage::RoomExport { room: id.into(), name: room.name.clone(), session })
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .async_function("openMessageShare", move |args| {
            Ok(open_share(share_backend.clone(), share.clone(), args.string(0)?.to_owned(), Some(args.string(1)?.to_owned())))
        })
        .async_function("openRoomShare", move |args| {
            Ok(open_share(room_share_backend.clone(), room_share.clone(), args.string(0)?.to_owned(), None))
        })
        .function("openProfileShare", move |args| {
            let id = args.string(0)?;
            let state = profile_share_backend.state.read().unwrap();
            if !state.profile.as_ref().is_some_and(|p| p.person.id == id) {
                return Err(HostError::new("choose the open profile"));
            }
            let user = matrix_sdk::ruma::UserId::parse(id).map_err(|_| HostError::new("invalid Matrix ID"))?;
            let session = profile_share_backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            profile_share.try_send(FramePage::Share {
                target: ShareTarget::Profile(id.into()), session, event_link: None, link: user.matrix_to_uri().to_string(),
            }).map_err(|_| HostError::new("share window unavailable"))?;
            Ok(HostValue::Null)
        })
        .async_function("messageEdits", move |args| {
            let backend = edit_history.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let room = args.string(0)?.to_owned();
            let row = args.string(1)?.to_owned();
            let from = args.get(2).filter(|v| !v.is_null()).map(|_| args.string(2).map(str::to_owned)).transpose()?;
            Ok(async move {
                backend.message_edits(session, room, row, EditRequest::Page(from)).await
                    .map(host).map_err(|e| HostError::new(format!("{e:#}")))
            })
        })
        .async_function("removeMessageEdit", move |args| {
            let backend = remove_edit.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let room = args.string(0)?.to_owned();
            let row = args.string(1)?.to_owned();
            let edit = args.string(2)?.to_owned();
            Ok(async move {
                backend.message_edits(session, room, row, EditRequest::Remove(edit)).await
                    .map(host).map_err(|e| HostError::new(format!("{e:#}")))
            })
        })
        .async_function("openMessageSource", move |args| {
            let room = args.string(0)?.to_owned();
            let row = args.string(1)?.to_owned();
            let backend = source_backend.clone();
            let frame = source_frame.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let version = if args.get(2).is_some_and(|v| !v.is_null()) {
                let revision = backend.state.read().unwrap().edit_source_revision(&room, &row)
                    .ok_or_else(|| HostError::new("open message edits with developer mode enabled"))?;
                Some((args.string(2)?.to_owned(), revision))
            } else {
                None
            };
            Ok(async move {
                let (history, source) = if let Some((event, revision)) = version {
                    (Some(revision), backend.message_edits(session.clone(), room.clone(), row.clone(),
                        EditRequest::Source { event, revision }).await)
                } else {
                    (None, backend.request(Command::Message {
                        room: room.clone(), row: row.clone(), action: MessageAction::ViewSource,
                    }).await)
                };
                let source = source.map_err(|e| HostError::new(format!("{e:#}")))?;
                frame.try_send(FramePage::MessageSource { room, row, session, history, source })
                    .map_err(|_| HostError::new("source window unavailable"))?;
                Ok(HostValue::Null)
            })
        })
        .function("toggleAudio", move |args| {
            let room = args.string(0)?;
            let event = args.string(1)?;
            let state = audio.state.read().unwrap();
            let file = state.download(room, event)
                .ok_or_else(|| HostError::new("audio is no longer available"))?;
            audio.media.toggle_audio(room, event, file).map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .function("seekAudio", move |args| {
            let room = args.string(0)?;
            let event = args.string(1)?;
            let ms = args.integer(2)?.max(0) as u64;
            let state = seeker.state.read().unwrap();
            let file = state.download(room, event).ok_or_else(|| HostError::new("audio is no longer available"))?;
            seeker.media.seek_audio(room, event, file, std::time::Duration::from_millis(ms))
                .map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .async_function("playVideo", move |args| {
            let state = video.state.read().unwrap();
            let file = state.download(args.string(0)?, args.string(1)?)
                .ok_or_else(|| HostError::new("video is no longer available"))?;
            let player = video.media.play_video(file).map_err(|e| HostError::new(e.to_string()))?;
            Ok(async move {
                player.await.map_err(|e| HostError::new(e.to_string()))?
                    .map_err(|e| HostError::new(format!("{e:#}")))?;
                Ok(HostValue::Null)
            })
        })
        .async_function("playPreviewVideo", move |args| {
            Ok(play_preview_video(preview_video.clone(), args.string(0)?.to_owned(), args.string(1)?.to_owned()))
        })
        .function("openImage", move |args| {
            let room = args.string(0)?;
            let event = args.string(1)?;
            image_frame.try_send(FramePage::Image(ImageTarget::new(&images, room, event, args.string(2).ok())?))
                .map_err(|_| HostError::new("image viewer unavailable"))?;
            Ok(HostValue::Null)
        })
        .function("openRoomAvatar", move |args| {
            let picture = ImageTarget::room_avatar(&room_pictures, args.string(0)?)?;
            room_picture_frame.try_send(FramePage::Image(picture))
                .map_err(|_| HostError::new("image viewer unavailable"))?;
            Ok(HostValue::Null)
        })
        .function("openProfileAvatar", move |args| {
            let picture = ImageTarget::profile_avatar(&profile_pictures, args.string(0)?)?;
            profile_picture_frame.try_send(FramePage::Image(picture))
                .map_err(|_| HostError::new("image viewer unavailable"))?;
            Ok(HostValue::Null)
        })
        .async_function("openPreviewImage", move |args| {
            let room = args.string(0)?.to_owned();
            let event = args.string(1)?.to_owned();
            let backend = preview_images.clone();
            let frame = preview_image_frame.clone();
            Ok(async move {
                backend.request(Command::Room(crate::backend::RoomAction::PreparePreviewImage {
                    room: room.clone(), event: event.clone(),
                })).await.map_err(|error| HostError::new(error.to_string()))?;
                frame.try_send(FramePage::Image(ImageTarget::preview(&backend, &room, &event)?))
                    .map_err(|_| HostError::new("image viewer unavailable"))?;
                Ok(HostValue::Null)
            })
        })
        .async_function("downloadPreviewImage", move |args| {
            let room = args.string(0)?.to_owned();
            let event = args.string(1)?.to_owned();
            let backend = preview_downloads.clone();
            let picker = preview_download_picker.clone();
            Ok(async move {
                backend.request(Command::Room(crate::backend::RoomAction::PreparePreviewImage {
                    room: room.clone(), event: event.clone(),
                })).await.map_err(|error| HostError::new(error.to_string()))?;
                ImageTarget::preview(&backend, &room, &event)?.save_preview(&backend, picker).await
            })
        })
        .async_function("downloadPreviewFile", move |args| {
            Ok(save_preview_attachment(preview_file_downloads.clone(), preview_file_picker.clone(),
                args.string(0)?.to_owned(), args.string(1)?.to_owned(), PreviewDownload::File))
        })
        .async_function("downloadPreviewAudio", move |args| {
            Ok(save_preview_attachment(preview_audio_downloads.clone(), preview_audio_picker.clone(),
                args.string(0)?.to_owned(), args.string(1)?.to_owned(), PreviewDownload::Audio))
        })
        .async_function("downloadPreviewVideo", move |args| {
            Ok(save_preview_attachment(preview_video_downloads.clone(), preview_video_picker.clone(),
                args.string(0)?.to_owned(), args.string(1)?.to_owned(), PreviewDownload::Video))
        })
        .async_function("downloadAttachment", move |args| {
            let backend = downloads.clone();
            let room = args.string(0)?.to_owned();
            let event = args.string(1)?.to_owned();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            Ok(save_attachment(native_files.clone(), backend.media.clone(), session, move || {
                let state = backend.state.read().unwrap();
                let row = state.media_row(&room, &event)?;
                if row.sticker {
                    // The small image can be a separate thumbnail.
                    backend.media.image_download(row.large_image.as_deref()?, &row.body)
                } else {
                    row.attachment.clone()
                }
            }))
        })
        .function("attachment", move |args| {
            Ok(host(attachments.attachment(&attachment_target(args, 1)?, |f| {
                json!({"id":f.id,"name":f.name,"type":f.mime.as_ref(),"size":f.bytes.len()})
            }).unwrap_or(Value::Null)))
        })
        .function("discardAttachment", move |args| {
            discard.discard_attachment(&attachment_target(args, 2)?, args.string(1)?);
            Ok(HostValue::Null)
        })
        .function("thumbnail", move |args| {
            let id = args.string(0)?;
            let asset = if args.len() > 1 {
                let size = args.integer(1)?;
                if !(1..=512).contains(&size) {
                    return Err(HostError::new("avatar size must be between 1 and 512"));
                }
                media.avatar_thumbnail(id, size as u32)
            } else {
                media.thumbnail(id)
            };
            Ok(host(json!(asset)))
        });
    module = timeline::register(module, backend);
    for name in [
        "rooms",
        "otherRooms",
        "members",
        "invitedMembers",
        "thirdPartyInvites",
        "typingUsers",
        "selectedRoom",
        "selectedRoomEncrypted",
        "selectedRoomCanSendMessages",
        "selectedRoomTombstone",
        "selectedDmTrust",
        "composerDraft",
        "draftRoomMentions",
        "messageEditDraft",
        "composerDraftError",
        "selectedSpace",
        "spaceOrder",
        "spaceTreeOverrides",
        "reportTimelineViewport",
        "formatTimestamp",
        "profile",
        "contacts",
        "contactLabel",
        "presentation",
        "connection",
        "isGuest",
        "reportNotice",
        "sidebar",
        "accountMenuOpen",
        "accountMenuActions",
        "spaceRailExpanded",
        "myProfile",
        "avatarFallback",
        "roomPanel",
        "messageEditsTarget",
        "forwardTarget",
        "roomNotificationMode",
        "roomSearchOpen",
        "roomSearchRequest",
        "roomSearchInitialQuery",
        "searchRoomHistory",
        "canShowSearchMessage",
        "deviceSearchEnabled",
        "roomListPage",
        "linkedRoomPreviewUpdate",
        "previewAudioAvailable",
        "roomCreationPolicy",
        "directoryServers",
        "roomListSections",
        "recentRoomSearches",
        "recentlyViewedRooms",
        "pinnedMessages",
        "pinnedPreviews",
        "roomWidgets",
        "widgetScreenshotEvent",
        "widgetPopoutEvent",
        "openWidgetEvent",
        "roomEffects",
        "roomFiles",
        "mediaPreviewVisible",
        "mediaPreviewOverride",
        "roomThreads",
        "threadActivity",
        "failedSendRooms",
        "threadConversation",
        "hasRoomPanel",
        "hasWidgetPanel",
    ] {
        let state = backend.state.clone();
        let feedback_enabled = backend.feedback_enabled;
        module = module.function(name, move |args| {
            let s = state.read().unwrap();
            Ok(host(match name {
                "presentation" => {
                    let mut presentation = s.appearance
                        .presentation(s.system_dark, &s.preferences, &s.setting_defaults, s.timeline_filter(), &s.selection.room);
                    presentation["language"] = json!(s.window_settings.language(s.configured_language()));
                    presentation["shortcutModifier"] = SHORTCUT_MODIFIER.into();
                    presentation
                }
                "connection" => json!(s.connection),
                "messageEditsTarget" => s.edit_history(),
                "forwardTarget" => s.forward_target(),
                "isGuest" => json!(s.guest),
                "failedSendRooms" => json!(s.send_failures.rooms().filter(|id|
                    s.rooms.iter().any(|room| &room.id == *id)).collect::<Vec<_>>()),
                "formatTimestamp" => {
                    let zone = if args.len() > 1 {
                        Some(args.string(1)?.parse().map_err(|_| HostError::new("unknown timezone"))?)
                    } else { s.appearance.timezone() };
                    json!(s.format_timestamp(args.integer(0)?, zone))
                }
                "reportNotice" => json!(s.report_notice),
                "directoryServers" => s.directory_servers(),
                "sidebar" => s.sidebar(),
                "accountMenuOpen" => json!(s.account_menu_open),
                "accountMenuActions" => json!({"feedback":feedback_enabled, "manageAccount":s.account_management.is_some(),
                    "registration":s.setting_defaults.registration.unwrap_or(true)}),
                "spaceRailExpanded" => json!(s.space_rail_expanded),
                "myProfile" if s.user.is_empty() => Value::Null,
                "myProfile" => {
                    let mut profile = match &s.identity {
                        Some(identity) => json!(identity),
                        None => json!({"id":s.user, "name":s.user, "avatar":null}),
                    };
                    profile["canChangeAvatar"] = s.can_change_avatar.into();
                    profile
                }
                "avatarFallback" => crate::appearance::avatar_fallback(
                    args.string(0)?,
                    args.string(1)?,
                    s.appearance.dark(s.system_dark, &s.preferences, &s.setting_defaults),
                ),
                "roomPanel" => json!(s.active_room_panel()),
                "roomSearchOpen" => json!(s.room_search_request.is_some()),
                "roomSearchRequest" => json!(s.room_search_request.as_ref().map(|r| r.revision)),
                "roomSearchInitialQuery" => json!(s.room_search_request.as_ref().and_then(|r| r.initial_query.as_deref())),
                "searchRoomHistory" => s.search_room_history(args.string(0)?),
                "canShowSearchMessage" => json!(s.can_show_search_message(
                    args.string(0)?, args.string(1)?, args.string(2)?, args.get(3).and_then(HostValue::as_str),
                )),
                "deviceSearchEnabled" => json!(s.event_indexing.unwrap_or(true)),
                "roomListPage" => json!(s.room_list_page),
                "linkedRoomPreviewUpdate" => json!(s.preview_update),
                "previewAudioAvailable" => json!(s.preview_track(args.string(0)?, args.string(1)?) == Some(args.string(2)?)),
                "roomCreationPolicy" => json!(s.room_creation),
                "roomListSections" => json!(s.appearance.room_sections.ordered(
                    &s.preferences.room_sections, &s.setting_defaults.room_sections)),
                "recentRoomSearches" => json!(s.preferences.recent_room_searches.as_deref().unwrap_or_default()),
                "recentlyViewedRooms" => json!(s.viewed_rooms()),
                "pinnedMessages" => json!(s.loaded_pins().map(|r| s.display_row(r)).collect::<Vec<_>>()),
                "pinnedPreviews" => s.pinned_previews(),
                "roomWidgets" => json!(s.room_widgets),
                "widgetScreenshotEvent" => json!(s.screenshot_event()),
                "widgetPopoutEvent" => json!(s.popout_event()),
                "openWidgetEvent" => json!(s.open_widget_event()),
                "roomEffects" => json!(s.effect_names()),
                "roomFiles" => s.room_files(),
                "mediaPreviewVisible" => {
                    let room = args.string(0)?;
                    let sender = args.string(1)?;
                    json!(s.preview_visible(room, sender, args.string(2).ok()))
                }
                "mediaPreviewOverride" => {
                    let id = args.string(0)?;
                    json!(s.media_event_overrides.as_ref().and_then(|choices| choices.get(id)))
                }
                "roomThreads" => s.threads.display(&s),
                "threadActivity" => json!(s.thread_activity),
                "threadConversation" => json!(s.conversation.as_ref().map(|c| c.display(&s))),
                "hasRoomPanel" => json!(s.has_room_panel),
                "hasWidgetPanel" => json!(s.has_widget_panel),
                "profile" => s.profile.as_ref().map_or(Value::Null, |profile| {
                    let mut data = json!(profile);
                    let id = &profile.person.id;
                    data["ignored"] = json!(s.ignored_users.contains(id));
                    data["hasReadReceipt"] = json!(s.profile_has_receipt(profile));
                    let moderation = s.profile_moderation(profile);
                    data["moderation"] = json!(moderation.map_or(&[][..], |m| m.actions.as_slice()));
                    data["canInvite"] = json!(moderation.is_some_and(|m| m.can_invite));
                    let member = s.members.iter().find(|m| &m.person.id == id);
                    data["presence"] = json!(member.and_then(|m| m.presence));
                    data["role"] = json!(member.and_then(|m| m.role));
                    data["power"] = json!(member.map(|m| {
                        let mut power = m.power;
                        if s.guest || matches!(s.room_list_page, crate::backend::RoomListPage::LinkedRoom(_)) {
                            power.editable = false;
                        }
                        power
                    }));
                    data["roomMembership"] = if member.is_some() {
                        json!("join")
                    } else if s.invited_members.iter().any(|m| &m.id == id) {
                        json!("invite")
                    } else {
                        Value::Null
                    };
                    data
                }),
                "contacts" => json!(s.contacts),
                "contactLabel" => json!(s.contacts.get(args.string(0)?)),
                "rooms" => s.display_rooms(),
                "otherRooms" => json!(s.visible_other_rooms().collect::<Vec<_>>()),
                "members" => {
                    let limit = if args.len() == 0 { s.members.len() } else {
                        usize::try_from(args.integer(0)?).map_err(|_| HostError::new("member limit must be nonnegative"))?
                    };
                    json!(&s.members[..limit.min(s.members.len())])
                }
                "invitedMembers" => json!(s.invited_members),
                "thirdPartyInvites" => json!(s.third_party_invites),
                "typingUsers" => {
                    let users = matrix_sdk::ruma::RoomId::parse(&s.selection.room)
                        .ok()
                        .filter(|_| s.shows_typing())
                        .and_then(|room| s.typing_users.get(&room));
                    json!(users.into_iter().flatten()
                        .filter(|id| !s.ignored_users.iter().any(|ignored| ignored == id.as_str()))
                        .collect::<Vec<_>>())
                }
                "selectedRoom" => json!(s.selection.room),
                "selectedDmTrust" => json!(s.dm_trust),
                "selectedRoomEncrypted" => json!(s.rooms.iter().find(|r| r.id == s.selection.room)
                    .and_then(|r| r.access.encrypted)),
                "selectedRoomCanSendMessages" => json!(s.selected_room_can_send_messages()),
                "selectedRoomTombstone" => json!(s.rooms.iter().find(|r| r.id == s.selection.room)
                    .and_then(|r| r.access.tombstone.as_ref())),
                "roomNotificationMode" => {
                    let room = args.string(0)?;
                    json!(s.push_rules.as_ref().map(|rules| crate::backend::room_notification_mode(rules, room)))
                }
                "composerDraft" => json!(s.draft.as_ref().map(|d| &d.text)),
                "draftRoomMentions" => json!(s.draft_room_mentions(args.string(0).ok())),
                "messageEditDraft" => json!(s.message_edit(args.string(0).ok())),
                "composerDraftError" => json!(
                    s.draft
                        .as_ref()
                        .map(|d| d.error.as_str())
                        .unwrap_or_default()
                ),
                "selectedSpace" => json!(s.selection.space),
                "spaceOrder" => json!(s.space_order()),
                "spaceTreeOverrides" => json!(s.selection.space_tree_overrides),
                "reportTimelineViewport" => {
                    if s.window_settings.debug_scroll_panel == Some(true) {
                        let (first, last, at_end) = (args.integer(0)?, args.integer(1)?, args.boolean(2)?);
                        tracing::debug!(target:"chatrix::debug", "scroll: visible {first}..{last}, at end: {at_end}");
                    }
                    Value::Null
                }
                _ => unreachable!(),
            }))
        });
    }
    for name in ["reviewRecentMessages", "removeRecentMessages"] {
        let backend = backend.clone();
        module = module.async_function(name, move |args| {
            let user = args.string(0)?.to_owned();
            let room = args.string(1)?.to_owned();
            let confirmation = if name == "removeRecentMessages" {
                Some((args.string(2)?.to_owned(), args.boolean(3)?))
            } else { None };
            let backend = backend.clone();
            Ok(async move {
                backend.recent_messages(room, user, confirmation).await
                    .map(host).map_err(|e| HostError::new(format!("{e:#}")))
            })
        });
    }
    for name in ["searchPeople", "cachedPeople", "directoryNetworks", "searchRooms"] {
        let backend = backend.clone();
        module = module.async_function(name, move |args| {
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            use matrix_sdk::ruma::directory::RoomTypeFilter;
            let request = match name {
                "searchPeople" => Lookup::People(Some(args.string(0)?.to_owned())),
                "cachedPeople" => Lookup::People(None),
                "directoryNetworks" => Lookup::Networks,
                "searchRooms" => Lookup::Rooms {
                    query: args.string(0)?.into(),
                    next: args.string(1)?.into(),
                    instance: optional_text(args, 2)?.map(str::to_owned),
                    server: optional_text(args, 3)?.map(server).transpose()?,
                    kind: match optional_text(args, 4)? {
                        None => None,
                        Some("room") => Some(RoomTypeFilter::Default),
                        Some("space") => Some(RoomTypeFilter::Space),
                        _ => return Err(HostError::new("unknown directory room type")),
                    },
                },
                _ => unreachable!(),
            };
            let backend = backend.clone();
            Ok(async move {
                backend.lookup(session, request).await.map(host).map_err(|e| HostError::new(format!("{e:#}")))
            })
        });
    }
    for name in [
        "openProfile",
        "jumpToReadReceipt",
        "mentionProfile",
        "setProfilePowerLevel",
        "revokeThirdPartyInvite",
        "setContactLabel",
        "startDM",
        "moderationActions",
        "moderatePerson",
        "setIgnored",
    ] {
        let backend = backend.clone();
        module = module.async_function(name, move |args| {
            let id = args.string(0)?.to_owned();
            let action = match name {
                "openProfile" => People::Open(id),
                "jumpToReadReceipt" => People::JumpToReceipt { user: id, room: args.string(1)?.into() },
                "mentionProfile" => People::Mention { user: id, room: args.string(1)?.into() },
                "setProfilePowerLevel" => {
                    let reviewed = args.value(2)?;
                    let state = backend.state.read().unwrap();
                    let previous = state.members.iter().find(|m| m.person.id == id)
                        .map(|m| m.power).filter(|power| {
                            let current = host(json!(power));
                            ["level", "maximum", "defaultLevel", "messageLevel", "editable"].iter()
                                .all(|key| current.get(key) == reviewed.get(key))
                        }).ok_or_else(|| HostError::new("review the member's current role"))?;
                    People::ChangePower { user: id, room: args.string(1)?.into(), previous, level: args.integer(3)? }
                }
                "revokeThirdPartyInvite" => People::RevokeThirdPartyInvite(id, args.string(1)?.into()),
                "setContactLabel" => People::Label(id, args.string(1)?.into()),
                "startDM" if args.len() > 1 => People::FirstMessage { recipients: vec![id], text: args.string(1)?.into() },
                "startDM" => People::OpenChat(id),
                "moderationActions" | "moderatePerson" => People::Moderate {
                    room: args.string(1)?.into(),
                    user: id,
                    action: if name == "moderatePerson" {
                        Some(
                            serde_json::from_value(json!(args.string(2)?))
                                .map_err(|_| HostError::new("unknown moderation action"))?,
                        )
                    } else {
                        None
                    },
                    reason: if name == "moderatePerson" {
                        args.string(3)?.into()
                    } else {
                        String::new()
                    },
                },
                _ => People::Ignore(id, args.boolean(1)?),
            };
            let backend = backend.clone();
            Ok(async move { execute(backend, Command::People(action)).await })
        });
    }
    let leaving = backend.clone();
    module = module.async_function("leaveRoom", move |args| {
        let version = if args.len() > 1 { Some(args.string(1)?) } else { None };
        let action = leaving.leave_action(args.string(0)?, version);
        let backend = leaving.clone();
        Ok(async move {
            let action = action.map_err(|e| HostError::new(e.to_string()))?;
            execute(backend, Command::Room(action)).await
        })
    });
    for name in [
        "createRoom",
        "createRoomListSection",
        "renameRoomListSection",
        "removeRoomListSection",
        "reorderRoomListSection",
        "moveRoomToSection",
        "createSpace",
        "setSpaceChild",
        "setSpacePeople",
        "removeSpaceChild",
        "selectDirectoryServer",
        "editDirectoryServer",
        "searchMessages",
        "joinRoom",
        "roomLink",
        "threadLink",
        "reportRoom",
        "openMatrixLink",
        "openReplacementRoom",
        "joinLinkedRoom",
        "previewLinkedRoom",
        "previewLinkedRoomMessages",
        "previewLinkedRoomEvent",
        "togglePreviewAudio",
        "seekPreviewAudio",
        "previewLinkedRoomSpoilers",
        "knockRoom",
        "forgetRoom",
        "setFavourite",
        "refreshInvitationTags",
        "setLowPriority",
        "setRoomNotificationMode",
        "markUnread",
        "readThrough",
        "advanceReadMarker",
    ] {
        let backend = backend.clone();
        module = module.async_function(name, move |args| {
            let id = args.string(0)?.to_owned();
            let via = |i| optional_text(args, i)?.map(server).transpose();
            let action = match name {
                "createRoom" => RoomAction::Create {
                    name: id,
                    access: NewRoomAccess::Preset { public: args.boolean(1)? },
                    encrypted: args.boolean(2)?,
                    federate: true,
                    topic: creation_topic(args, 3)?,
                },
                "createRoomListSection" => RoomAction::CreateSection {
                    name: id,
                    space: args.string(1)?.into(),
                },
                "renameRoomListSection" => RoomAction::EditSection { tag: id, name: Some(args.string(1)?.into()) },
                "removeRoomListSection" => RoomAction::EditSection { tag: id, name: None },
                "reorderRoomListSection" => RoomAction::ReorderSection { source: id, target: args.string(1)?.into() },
                "moveRoomToSection" => RoomAction::MoveToSection { room: id, tag: args.string(1)?.into() },
                "createSpace" => RoomAction::CreateSpace {
                    name: id,
                    public: args.boolean(1)?,
                    alias: args.string(2)?.into(),
                    topic: args.string(3)?.into(),
                    parent: optional_text(args, 4)?.map(str::to_owned),
                    members_can_join: if args.len() > 5 { args.boolean(5)? } else { true },
                },
                "selectDirectoryServer" => RoomAction::SelectDirectoryServer(id),
                "editDirectoryServer" => RoomAction::EditDirectoryServer { server: server(id.trim())?, add: args.boolean(1)? },
                "searchMessages" => {
                    let next = args.string(1)?.into();
                    match if args.len() > 2 {
                        args.string(2)?
                    } else {
                        "server"
                    } {
                        "server" => RoomAction::SearchMessages(id, next),
                        "device" => RoomAction::SearchDevice(id, next),
                        _ => return Err(HostError::new("unknown search source")),
                    }
                }
                "setSpaceChild" | "removeSpaceChild" => RoomAction::SetSpaceChild {
                    expected: {
                        let index = if name == "setSpaceChild" { 4 } else { 2 };
                        if args.get(index).is_some_and(|v| !v.is_null()) {
                            args.string(index)?.to_owned()
                        } else {
                            backend.child_event(&id, args.string(1)?)
                        }
                    },
                    parent: id,
                    child: args.string(1)?.to_owned(),
                    link: if name == "setSpaceChild" {
                        Some(crate::backend::SpaceLink {
                            suggested: args.boolean(2)?,
                            order: Some(args.string(3)?.to_owned()).filter(|o| !o.is_empty()),
                        })
                    } else {
                        None
                    },
                },
                "setSpacePeople" => RoomAction::SpacePeople(id, if args.len() > 1 { Some(args.boolean(1)?) } else { None }),
                "joinRoom" => RoomAction::Join(id, via(1)?),
                "roomLink" => RoomAction::Permalink(id),
                "threadLink" => RoomAction::ThreadLink { room: id, root: args.string(1)?.into() },
                "reportRoom" => RoomAction::Report { room: id, reason: args.string(1)?.into() },
                "openMatrixLink" => RoomAction::OpenLink(id),
                "openReplacementRoom" => RoomAction::OpenReplacement { room: id, replacement: args.string(1)?.into() },
                "joinLinkedRoom" => RoomAction::JoinLinkedRoom(id),
                "previewLinkedRoom" => RoomAction::PreviewLinkedRoom(id),
                "previewLinkedRoomMessages" => RoomAction::PreviewLinkedRoomMessages {
                    room: id, before: optional_text(args, 1)?.map(str::to_owned),
                },
                "previewLinkedRoomEvent" => RoomAction::PreviewLinkedRoomEvent {
                    room: id, event: args.string(1)?.into(),
                },
                "togglePreviewAudio" | "seekPreviewAudio" => {
                    let index = if name == "seekPreviewAudio" { 3 } else { 2 };
                    let expected = args.get(index).filter(|v| !v.is_null()).map(|_| args.string(index)).transpose()?;
                    let target = backend.state.read().unwrap().preview_audio_target(&id, args.string(1)?, expected)
                        .ok_or_else(|| HostError::new("audio preview unavailable"))?;
                    if name == "seekPreviewAudio" {
                        RoomAction::SeekPreviewAudio { target, position: args.integer(2)?.max(0) as u64 }
                    } else {
                        RoomAction::TogglePreviewAudio(target)
                    }
                }
                "previewLinkedRoomSpoilers" => RoomAction::PreviewLinkedRoomSpoilers {
                    room: id, event: args.string(1)?.into(), version: args.string(2)?.into(),
                    revealed: string_array(args.value(3)?)?,
                },
                "knockRoom" => RoomAction::Knock(id, args.string(1)?.into(), via(2)?),
                "setFavourite" => RoomAction::Favourite(id, args.boolean(1)?),
                "refreshInvitationTags" => RoomAction::RefreshInvitationTags(id),
                "setLowPriority" => RoomAction::LowPriority(id, args.boolean(1)?),
                "setRoomNotificationMode" => RoomAction::NotificationMode(id, args.string(1)?.into()),
                "markUnread" => RoomAction::MarkUnread(id, args.boolean(1)?),
                "readThrough" if args.len() > 2 => {
                    RoomAction::ReadThread(id, args.string(2)?.into(), args.string(1)?.into())
                }
                "readThrough" => RoomAction::ReadThrough(id, args.string(1)?.into(), crate::backend::ReadPosition::Receipt),
                "advanceReadMarker" => RoomAction::ReadThrough(id, args.string(1)?.into(), crate::backend::ReadPosition::FullyRead),
                _ => RoomAction::Forget(id),
            };
            let backend = backend.clone();
            Ok(async move { execute(backend, Command::Room(action)).await })
        });
    }
    // Capture the edit before another mod can replace it or change the open thread.
    let edit_backend = backend.clone();
    module = module.async_function("editText", move |args| {
        let request = edit_backend.start_request(Command::Message {
            room: args.string(0)?.into(),
            row: args.string(1)?.into(),
            action: MessageAction::Edit(
                args.string(2)?.into(), args.len() > 3 && args.boolean(3)?, mention_tokens(args.get(4))?,
                args.get(5).filter(|v| !v.is_null()).map(|_| args.string(5).map(str::to_owned)).transpose()?,
            ),
        });
        Ok(async move { request.await.map(host).map_err(|e| HostError::new(format!("{e:#}"))) })
    });
    for name in [
        "replyTo",
        "voteInPoll",
        "endPoll",
        "replyInThread",
        "forwardMessage",
        "toggleReaction",
        "redactMessage",
        "reportMessage",
        "messageLink",
        "retryMessage",
        "retryReactions",
        "cancelMessage",
        "setMediaPreview",
    ] {
        let backend = backend.clone();
        module = module.async_function(name, move |args| {
            let action = match name {
                "setMediaPreview" => MessageAction::MediaPreview(if args.len() > 2 {
                    Some(args.boolean(2)?)
                } else {
                    None
                }),
                "voteInPoll" => MessageAction::Vote(string_array(args.value(2)?)?),
                "endPoll" => MessageAction::EndPoll,
                "replyTo" | "replyInThread" => {
                    let body = args.string(2)?.into();
                    let markdown = args.len() > 3 && args.boolean(3)?;
                    let mentions = mention_tokens(args.get(4))?;
                    if name == "replyTo" {
                        MessageAction::Reply(body, markdown, mentions)
                    } else {
                        MessageAction::Thread(body, markdown, mentions)
                    }
                }
                "forwardMessage" => MessageAction::Forward(args.string(2)?.into()),
                "toggleReaction" => MessageAction::React(args.string(2)?.into()),
                "redactMessage" => MessageAction::Remove(args.string(2)?.into()),
                "reportMessage" => MessageAction::Report(args.string(2)?.into()),
                "messageLink" => MessageAction::Permalink,
                "retryMessage" => MessageAction::Retry,
                "retryReactions" => MessageAction::RetryReactions,
                _ => MessageAction::Cancel,
            };
            let command = Command::Message {
                room: args.string(0)?.into(),
                row: args.string(1)?.into(),
                action,
            };
            let backend = backend.clone();
            Ok(async move { execute(backend, command).await })
        });
    }
    for (name, action) in [
        (
            "openThread",
            Command::OpenThread as fn(String, String) -> Command,
        ),
        ("revealPolicyMessage", Command::RevealPolicyMessage),
        ("loadEarlierReplies", Command::EarlierReplies),
    ] {
        let backend = backend.clone();
        module = module.async_function(name, move |args| {
            let command = action(args.string(0)?.into(), args.string(1)?.into());
            let backend = backend.clone();
            Ok(async move { execute(backend, command).await })
        });
    }
    for (name, action) in [
        ("selectRoom", Command::SelectRoom as fn(String) -> Command),
        ("selectRoomSearchResult", Command::SelectSearchResult),
        ("recordEmojiUse", Command::RecordEmoji),
        ("selectSpace", Command::SelectSpace),
        ("loadEarlier", Command::Earlier),
        ("loadMoreThreads", Command::MoreThreads),
    ] {
        let backend = backend.clone();
        module = module.function(name, move |args| {
            backend.dispatch(action(args.string(0)?.to_owned()));
            Ok(HostValue::Null)
        });
    }
    let backend = backend.clone();
    let contacts_backend = backend.clone();
    let upload_backend = backend.clone();
    let verification_frame = frame.clone();
    let settings_frame = frame.clone();
    let settings_rooms = backend.state.clone();
    let account_state = backend.state.clone();
    let feedback_enabled = backend.feedback_enabled;
    let panels = backend.clone();
    let room_list = backend.clone();
    let home = backend.clone();
    let pins = backend.clone();
    let unpin_all = backend.clone();
    let widget_backend = backend.clone();
    let revoke_widget = backend.clone();
    let load_widget = backend.clone();
    let screenshot_widget = backend.clone();
    let popout_widget = backend.clone();
    let popouts = widget_prompts.clone();
    let open_widget = backend.clone();
    let widget_layout = backend.clone();
    let maximise_widget = backend.clone();
    let widget_order = backend.clone();
    let widget_size = backend.clone();
    let widget_height = backend.clone();
    let widget_publish = backend.clone();
    let preview_backend = backend.clone();
    let draft_preview = backend.clone();
    let hide_previews = backend.clone();
    let poll_backend = backend.clone();
    let pins_to_share = backend.clone();
    for name in [
        "loadEarlierHistory",
        "loadEarlierFiles",
        "loadLaterHistory",
        "setThreadListFilter",
        "returnToLive",
        "openTimelineEvent",
        "openReadMarker",
        "dismissReadMarker",
    ] {
        let history = backend.clone();
        module = module.async_function(name, move |args| {
            let room = args.string(0)?.to_owned();
            let command = match name {
                "openTimelineEvent" => Command::OpenEvent(room, args.string(1)?.into()),
                "openReadMarker" => Command::OpenReadMarker(room),
                "dismissReadMarker" => Command::DismissReadMarker(room, args.len() < 2 || args.boolean(1)?),
                "returnToLive" => Command::ReturnToLive(room),
                "setThreadListFilter" => Command::FilterThreads { room, mine: args.boolean(1)? },
                "loadLaterHistory" => Command::Later(room),
                "loadEarlierFiles" => Command::EarlierFiles(room),
                _ => Command::Earlier(room),
            };
            let backend = history.clone();
            Ok(async move { execute(backend, command).await })
        });
    }
    let room_search = backend.clone();
    let switcher = backend.clone();
    let open_edits = backend.clone();
    let close_edits = backend.clone();
    let open_forward = backend.clone();
    let close_forward = backend.clone();
    let recent_searches = backend.clone();
    let emoji_history = backend.state.clone();
    let account_menu = backend.clone();
    let rail = backend.clone();
    let tree = backend.clone();
    module
        .async_function("setSpaceBranchExpanded", move |args| {
            let command = Command::SetSpaceBranchExpanded(string_array(args.value(0)?)?, args.boolean(1)?);
            let backend = tree.clone();
            Ok(async move { execute(backend, command).await })
        })
        .function("expandSpaceRail", move |args| {
            rail.expand_space_rail(args.boolean(0)?);
            Ok(HostValue::Null)
        })
        .function("showAccountMenu", move |args| {
            account_menu.show_account_menu(args.boolean(0)?);
            Ok(HostValue::Null)
        })
        .function("showRoomSwitcher", move |args| {
            switcher.show_room_switcher(args.boolean(0)?);
            Ok(HostValue::Null)
        })
        .function("openForward", move |args| {
            open_forward.show_forward(Some((args.string(0)?, args.string(1)?)));
            Ok(HostValue::Null)
        })
        .function("closeForward", move |_| {
            close_forward.show_forward(None);
            Ok(HostValue::Null)
        })
        .function("openMessageEdits", move |args| {
            open_edits.show_message_edits(Some((args.string(0)?, args.string(1)?)));
            Ok(HostValue::Null)
        })
        .function("closeMessageEdits", move |_| {
            close_edits.show_message_edits(None);
            Ok(HostValue::Null)
        })
        .async_function("clearRecentRoomSearches", move |_| {
            let backend = recent_searches.clone();
            Ok(async move { execute(backend, Command::ClearRoomSearches).await })
        })
        .function("showRoomSearch", move |args| {
            let query = if args.len() > 1 { Some(args.string(1)?) } else { None };
            room_search.show_room_search(args.boolean(0)?, query);
            Ok(HostValue::Null)
        })
        .async_function("createPoll", move |args| {
            let command = Command::CreatePoll {
                target: attachment_target(args, 4)?,
                question: args.string(1)?.into(),
                answers: string_array(args.value(2)?)?,
                hidden: args.boolean(3)?,
            };
            let backend = poll_backend.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("shareLocationPin", move |args| {
            let command = Command::ShareLocation {
                target: attachment_target(args, 4)?,
                asset: matrix_sdk::ruma::events::location::AssetType::Pin,
                latitude: args.number(1)?,
                longitude: args.number(2)?,
                description: args.string(3)?.into(),
            };
            let backend = pins_to_share.clone();
            Ok(async move {execute(backend, command).await})
        })
        .function("openHome", move |_| {
            home.dispatch(Command::OpenHome);
            Ok(HostValue::Null)
        })
        .function("showRoomListPage", move |args| {
            let page =
                if let Some(id) = args.value(0)?.get("invitation").and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::Invitation(id.into())
                } else if let Some(id) = args.value(0)?.get("spacePreferences").and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::SpacePreferences(id.into())
                } else if let Some(id) = args.value(0)?.get("spaceContents").and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::SpaceContents(id.into())
                } else if let Some(id) = args.value(0)?.get("inviteTo").and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::InviteTo(id.into())
                } else if let Some(id) = args.value(0)?.get("createRoomIn").and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::CreateRoomIn(id.into())
                } else if let Some(name) = args.value(0)?.get("createPublicRoom").and_then(|form| form.get("name")).and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::CreatePublicRoom {
                        name: name.into(),
                        request: matrix_sdk::ruma::TransactionId::new().to_string(),
                    }
                } else if let Some(id) = args.value(0)?.get("createSpaceIn").and_then(HostValue::as_str) {
                    crate::backend::RoomListPage::CreateSpaceIn(id.into())
                } else {
                    serde_json::from_value(json!(args.string(0)?))
                        .map_err(|_| HostError::new("unknown room list page"))?
                };
            room_list.dispatch(Command::ShowRoomListPage(page));
            Ok(HostValue::Null)
        })
        .async_function("setMessagePinned", move |args| {
            let cmd = Command::SetPin(
                args.string(0)?.into(),
                args.string(1)?.into(),
                args.boolean(2)?,
            );
            let backend = pins.clone();
            Ok(async move { execute(backend, cmd).await })
        })
        .async_function("unpinAllMessages", move |args| {
            let cmd = Command::UnpinAll(args.string(0)?.into(), string_array(args.value(1)?)?);
            let backend = unpin_all.clone();
            Ok(async move { execute(backend, cmd).await })
        })
        .function("showRoomPanel", move |args| {
            let page = serde_json::from_value(json!(args.string(0)?))
                .map_err(|_| HostError::new("unknown room panel"))?;
            panels.show_room_panel(Some(page));
            Ok(HostValue::Null)
        })
        .function("linkPreviews", move |args| {
            Ok(host(preview_backend.link_previews(args.string(0)?, args.string(1)?, args.string(3).ok(), args.boolean(2)?)))
        })
        .function("composerLinkPreview", move |args| {
            Ok(host(draft_preview.composer_link_preview(args.string(0)?, args.string(1).ok())))
        })
        .async_function("setLinkPreviewsHidden", move |args| {
            let cmd = Command::HideLinkPreviews { room:args.string(0)?.into(), event:args.string(1)?.into(),
                hidden:args.boolean(2)?, thread:args.string(3).ok().map(str::to_owned) };
            let backend = hide_previews.clone();
            Ok(async move { execute(backend, cmd).await })
        })
        .async_function("removeRoomWidget", move |args| {
            let command = Command::RemoveWidget { room: args.string(0)?.into(), id: args.string(1)?.into(), event: args.string(2)?.into() };
            let backend = widget_backend.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("openRoomWidget", move |args| {
            let event = matrix_sdk::ruma::EventId::parse(args.string(1)?).map_err(|e| HostError::new(e.to_string()))?;
            let command = Command::OpenRoomWidget(args.string(0)?.into(), event);
            let backend = open_widget.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("revokeRoomWidgetLoad", move |args| {
            let command = Command::RevokeWidgetLoad { room: args.string(0)?.into(), id: args.string(1)?.into(), event: args.string(2)?.into() };
            let backend = revoke_widget.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("takeWidgetScreenshot", move |args| {
            let room = args.string(0)?.to_owned();
            let event = args.string(1)?.to_owned();
            let backend = screenshot_widget.clone();
            Ok(async move {
                backend.take_widget_screenshot(room, event).await
                    .map_err(|e| HostError::new(format!("{e:#}")))?;
                Ok(HostValue::Null)
            })
        })
        .async_function("popoutRoomWidget", move |args| {
            let room = args.string(0)?.to_owned();
            let event = args.string(1)?.to_owned();
            let backend = popout_widget.clone();
            let requests = popouts.clone();
            Ok(async move {
                let source = backend.prepare_widget_popout(&room, &event).await
                    .map_err(|e| HostError::new(format!("{e:#}")))?;
                let (reply, result) = tokio::sync::oneshot::channel();
                requests.try_send(WidgetRequest::Popout { source: Box::new(source), reply })
                    .map_err(|_| HostError::new("widget window busy"))?;
                result.await.map_err(|_| HostError::new("window closed"))?
                    .map_err(|e| HostError::new(e.to_string()))?;
                Ok(HostValue::Null)
            })
        })
        .async_function("loadRoomWidget", move |args| {
            let room = args.string(0)?.to_owned();
            let event = args.string(1)?.to_owned();
            let inline = inline_widgets && args.len() > 2 && args.boolean(2)?;
            let backend = load_widget.clone();
            let prompts = widget_prompts.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let s = backend.state.read().unwrap();
            if room != s.selection.room { return Err(HostError::new("choose the open room")); }
            let review = s.room_widgets.as_ref().and_then(|w| w.load_review(&event))
                .ok_or_else(|| HostError::new("no loadable widget with this event ID"))?;
            drop(s);
            Ok(async move {
                if !review.allowed {
                    let (reply, answer) = tokio::sync::oneshot::channel();
                    let message = format!("{} wants to load content from {}. It was added or updated by {}.\n\nThe site will see your IP address and may receive your profile, room and device IDs in its URL. Loading does not grant Matrix capabilities or share an OpenID token.",
                        review.name, review.origin, review.sender);
                    prompts.try_send(WidgetRequest::Load { message, reply }).map_err(|_| HostError::new("another widget prompt is open"))?;
                    if !answer.await.unwrap_or(false) { return Ok(HostValue::Null); }
                }
                execute(backend, Command::LoadWidget { room, event, session, origin: review.origin, grant: !review.allowed, inline }).await
            })
        })
        .async_function("setRoomWidgetPinned", move |args| {
            let change = crate::backend::WidgetLayoutChange::Pin(args.boolean(2)?);
            let command = Command::ChangeWidgetLayout { room: args.string(0)?.into(), id: args.string(1)?.into(), change };
            let backend = widget_layout.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("movePinnedRoomWidget", move |args| {
            use crate::backend::WidgetLayoutChange;
            let change = match args.string(2)? {
                "left" => WidgetLayoutChange::MoveLeft,
                "right" => WidgetLayoutChange::MoveRight,
                _ => return Err(HostError::new("choose left or right")),
            };
            let command = Command::ChangeWidgetLayout { room: args.string(0)?.into(), id: args.string(1)?.into(), change };
            let backend = widget_order.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("maximiseRoomWidget", move |args| {
            let command = Command::ChangeWidgetLayout {
                room: args.string(0)?.into(), id: args.string(1)?.into(), change: crate::backend::WidgetLayoutChange::Maximise,
            };
            let backend = maximise_widget.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("resizePinnedWidgetPair", move |args| {
            let change = crate::backend::WidgetLayoutChange::ResizeDivider {
                neighbour: args.string(2)?.into(), fraction: args.number(3)?,
            };
            let command = Command::ChangeWidgetLayout { room: args.string(0)?.into(), id: args.string(1)?.into(), change };
            let backend = widget_size.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("publishRoomWidgetLayout", move |args| {
            let command = Command::PublishWidgetLayout(args.string(0)?.into());
            let backend = widget_publish.clone();
            Ok(async move { execute(backend, command).await })
        })
        .async_function("setPinnedWidgetHeight", move |args| {
            let change = crate::backend::WidgetLayoutChange::Height(args.number(2)?);
            let command = Command::ChangeWidgetLayout { room: args.string(0)?.into(), id: args.string(1)?.into(), change };
            let backend = widget_height.clone();
            Ok(async move { execute(backend, command).await })
        })
        .function("closeRoomPanel", {
            let backend = backend.clone();
            move |_| {
                backend.show_room_panel(None);
                Ok(HostValue::Null)
            }
        })
        .async_function("sendAttachment", move |args| {
            let command = Command::SendAttachment {
                target: attachment_target(args, 4)?,
                draft: args.string(1)?.into(),
                caption: args.string(2)?.into(),
                mentions: mention_tokens(args.get(3))?,
            };
            let request = upload_backend.start_request(command);
            Ok(async move { request.await.map(host).map_err(|e| HostError::new(format!("{e:#}"))) })
        })
        .async_function("verifyContact", move |args| {
            let id = args.string(0)?.to_owned();
            let backend = contacts_backend.clone();
            let frame = verification_frame.clone();
            Ok(async move {
                execute(backend, Command::VerifyContact(id)).await?;
                frame
                    .try_send(FramePage::Account)
                    .map_err(|_| HostError::new("account window closed"))?;
                Ok(HostValue::Null)
            })
        })
        .function("mentionMarkup", |args| {
            let id = matrix_sdk::ruma::UserId::parse(args.string(0)?).map_err(|e| HostError::new(e.to_string()))?;
            Ok(crate::mentions::markup(&id).into())
        })
        .function("mentionSpans", |args| Ok(host(json!(crate::mentions::spans(args.string(0)?)))))
        .function("roomMentionPositions", |args| Ok(host(json!(crate::mentions::room_positions(args.string(0)?)))))
        .function("plainMatrixLinks", |args| Ok(host(Value::Array(crate::mentions::plain_links(args.string(0)?)))))
        .function("checkSpelling", move |args| {
            let appearance = &spelling.read().unwrap().appearance;
            if appearance.spellcheck == Some(false) { return Ok(host(json!([]))); }
            crate::spelling::check(args.string(0)?, &appearance.spelling_languages())
                .map(|mut words| {
                    words.retain(|word| !appearance.spelling_dictionary.contains(&word.word.to_lowercase()));
                    host(json!(words))
                }).map_err(|e| HostError::new(e.to_string()))
        })
        .async_function("addSpellingWord", move |args| {
            let backend = spelling_dictionary.clone();
            let word = args.string(0)?.to_owned();
            Ok(async move { execute(backend, Command::Appearance("learnSpelling".into(), word)).await })
        })
        .function("spellingSuggestions", move |args| {
            let appearance = &spelling_suggestions.read().unwrap().appearance;
            crate::spelling::suggest(args.string(0)?, &appearance.spelling_languages())
                .map(|words| host(json!(words))).map_err(|e| HostError::new(e.to_string()))
        })
        .function("messageMentionImages", move |args| {
            let state = mention_images.state.read().unwrap();
            let show = args.len() < 2 || args.boolean(1)?;
            Ok(host(state.mention_images(args.string(0)?, show, &mention_images.media)))
        })
        .function("messageSpoilers", |args| {
            Ok(host(crate::spoilers::render(args.string(0)?, &string_array(args.value(1)?)?)))
        })
        .function("emojiSuggestions", |args| Ok(host(emoji_suggestions(args.string(0)?))))
        .function("emojiCatalog", |_| Ok(host(emoji_catalog())))
        .function("frequentEmoji", move |_| {
            let s = emoji_history.read().unwrap();
            Ok(host(Value::Array(s.emoji_history.frequent.iter().filter_map(|glyph| {
                let emoji = emojis::get(glyph)?;
                Some(json!({"emoji":glyph, "name":emoji.name(), "shortcode":emoji.shortcode()}))
            }).collect())))
        })
        .async_function("sendText", move |args| {
            let room = args.string(0)?.to_owned();
            let body = args.string(1)?.to_owned();
            let markdown = args.len() > 2 && args.boolean(2)?;
            let root = args.get(3).filter(|v| !v.is_null()).map(|_| args.string(3).map(str::to_owned)).transpose()?;
            let commands = args.len() > 4 && args.boolean(4)?;
            let mentions = mention_tokens(args.get(5))?;
            let backend = backend.clone();
            let frame = composer_frame.clone();
            let prompts = composer_invites.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let destination = room.clone();
            let send = move |confirmed_invite| Command::Send {
                room: destination.clone(), body: body.clone(), root: root.clone(),
                markdown, commands, mentions: mentions.clone(), confirmed_invite,
            };
            let (request, draft) = backend.start_send(send(None));
            Ok(async move {
                let mut info = request.await.map_err(|e| HostError::new(format!("{e:#}")))?;
                if let Some(message) = info["inviteWarning"].as_str() {
                    let choice = confirm_invitation(&prompts, message.to_owned()).await?;
                    info = backend.enqueue_request(send(Some((session.clone(), choice))), draft.clone())
                        .await.map_err(|e| HostError::new(format!("{e:#}")))?;
                }
                if !info.is_null() {
                    frame.try_send(FramePage::ComposerInfo { room, session, info, draft })
                        .map_err(|_| HostError::new("window closed"))?;
                }
                Ok(HostValue::Null)
            })
        })
        .function("focusComposer", move |args| {
            let target = attachment_target(args, 1)?;
            let session = focus_media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            composer_focus.try_send(FramePage::FocusComposer { target, session })
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .function("openIntegrationManager", move |args| {
            let room = args.string(0)?;
            let state = manager_backend.state.read().unwrap();
            if state.guest { return Err(HostError::new("sign in to manage integrations")); }
            if room != state.selection.room || state.setting_defaults.widgets == Some(false) {
                return Err(HostError::new("choose an open room with widgets enabled"));
            }
            let session = manager_backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let screen = if args.len() > 1 {
                let event = args.string(1)?;
                state.room_widgets.as_ref().and_then(|w| w.edit_screen(event))
                    .ok_or_else(|| HostError::new("this widget cannot be edited in the manager"))?
            } else { crate::backend::ManagerScreen::Extensions };
            manager_frame.try_send(FramePage::Integrations { room:room.into(), session, manager:state.integration_manager.clone(), screen })
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .function("openRoomSettings", move |args| {
            let id = args.string(0)?;
            let tab = match args.get(1).filter(|value| !value.is_null()) {
                Some(_) => match args.string(1)? {
                    "security" => "security",
                    "advanced" => "advanced",
                    "general" => "general",
                    "avatar" => "avatar",
                    "topic" => "topic",
                    "notifications" => "notifications",
                    "bridges" => "bridges",
                    "polls" => "polls",
                    "leave" => "leave",
                    "developer" => "developer",
                    _ => return Err(HostError::new("unknown room settings tab")),
                },
                None => "general",
            };
            let state = settings_rooms.read().unwrap();
            let room = state.rooms.iter().find(|r| r.id == id)
                .ok_or_else(|| HostError::new("choose a joined room or space"))?;
            if tab == "bridges" && (room.space || !state.bridge_state_enabled()) {
                return Err(HostError::new("bridge information is unavailable for this room"));
            }
            if tab == "polls" && room.space {
                return Err(HostError::new("choose a joined chat room to view polls"));
            }
            if tab == "notifications" && (state.guest || room.space) {
                return Err(HostError::new("sign in and choose a joined chat room to manage notifications"));
            }
            if tab == "avatar" && (state.guest || !room.access.can_edit_avatar) {
                return Err(HostError::new("you cannot change this room picture"));
            }
            settings_frame
                .try_send(FramePage::Room { id: id.into(), tab })
                .map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
        .function("openSettings", move |args| {
            let page = match args.get(0).filter(|value| !value.is_null()) {
                None => FramePage::Account,
                Some(_) => match args.string(0)? {
                    "account" => FramePage::Account,
                    "avatar" => {
                        let state = account_state.read().unwrap();
                        if state.guest || state.user.is_empty() {
                            return Err(HostError::new("sign in to change your picture"));
                        }
                        FramePage::AccountAvatar
                    }
                    "security" => FramePage::Security,
                    "sessions" => FramePage::Sessions,
                    "labs" => FramePage::Labs,
                    "mjolnir" => FramePage::Mjolnir,
                    "linkDevice" => FramePage::LinkDevice,
                    "feedback" if feedback_enabled => FramePage::Feedback,
                    "feedback" => return Err(HostError::new("feedback is disabled")),
                    "manageAccount" => FramePage::ManageAccount,
                    "signIn" => FramePage::Authenticate { register: false },
                    "register" => FramePage::Authenticate { register: true },
                    _ => return Err(HostError::new("unknown account settings page")),
                },
            };
            frame.try_send(page).map_err(|_| HostError::new("window closed"))?;
            Ok(HostValue::Null)
        })
}

fn mention_tokens(value: Option<&HostValue>) -> Result<Option<Vec<usize>>, HostError> {
    match value {
        None | Some(HostValue::Bool(false)) => Ok(None),
        Some(HostValue::Bool(true)) => Ok(Some(Vec::new())),
        Some(HostValue::Array(items)) => items.iter().map(|v| {
            v.as_number().filter(|n| n.fract() == 0. && *n >= 0. && *n <= u32::MAX as f64)
                .map(|n| n as usize).ok_or_else(|| HostError::new("invalid room mention position"))
        }).collect::<Result<Vec<_>, _>>().map(Some),
        _ => Err(HostError::new("expected a mention flag or room mention positions")),
    }
}

fn string_array(value: &HostValue) -> Result<Vec<String>, HostError> {
    let HostValue::Array(items) = value else {
        return Err(HostError::new("expected a list of strings"));
    };
    items
        .iter()
        .map(|v| {
            v.as_str()
                .map(str::to_owned)
                .ok_or_else(|| HostError::new("expected text in list"))
        })
        .collect()
}

async fn open_share(backend: Backend, frame: Sender<FramePage>, room: String, row: Option<String>) -> Result<HostValue, HostError> {
    let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
    let from_message = row.is_some();
    let sharing_space = !from_message && backend.state.read().unwrap().rooms.iter()
        .any(|entry| entry.id == room && entry.space);
    let command = match row {
        Some(row) => Command::Message { room: room.clone(), row, action: MessageAction::Permalink },
        None => Command::Room(RoomAction::LatestEventLink(room.clone())),
    };
    let event_link = if sharing_space { None } else { match execute(backend.clone(), command).await? {
        HostValue::Str(link) => Some(link),
        HostValue::Null if !from_message => None,
        _ => return Err(HostError::new("could not create an event link")),
    }};
    let HostValue::Str(room_link) = execute(backend, Command::Room(RoomAction::Permalink(room.clone()))).await? else {
        return Err(HostError::new("could not create a room link"));
    };
    let target = if from_message { ShareTarget::Message(room) }
        else if sharing_space { ShareTarget::Space(room) } else { ShareTarget::Room(room) };
    frame.try_send(FramePage::Share { target, session, event_link, link: room_link })
        .map_err(|_| HostError::new("share window unavailable"))?;
    Ok(HostValue::Null)
}

async fn execute(backend: Backend, command: Command) -> Result<HostValue, HostError> {
    backend
        .request(command)
        .await
        .map(host)
        .map_err(|e| HostError::new(format!("{e:#}")))
}

pub struct InvitePrompt {
    pub message: String,
    /// None cancels; true also turns off future warnings on the account.
    pub reply: tokio::sync::oneshot::Sender<Option<bool>>,
}

pub enum WidgetRequest {
    Load { message: String, reply: tokio::sync::oneshot::Sender<bool> },
    Popout {
        source: Box<crate::backend::widget_relay::Source>,
        reply: tokio::sync::oneshot::Sender<anyhow::Result<()>>,
    },
}

async fn confirm_invitation(prompts: &Sender<InvitePrompt>, message: String) -> Result<bool, HostError> {
    let (reply, answer) = tokio::sync::oneshot::channel();
    prompts.try_send(InvitePrompt { message, reply }).map_err(|_| HostError::new("another invitation is pending"))?;
    answer.await.ok().flatten().ok_or_else(|| HostError::new("Invitation cancelled"))
}

pub enum FileTarget {
    Attachment(AttachmentTarget),
    Avatar { check_mime: bool },
}

pub struct FilePicker {
    pub target: FileTarget,
    pub reply: tokio::sync::oneshot::Sender<anyhow::Result<Option<String>>>,
}

async fn pick_file(
    picker: Sender<FilePicker>,
    target: FileTarget,
) -> Result<HostValue, HostError> {
    let (reply, rx) = tokio::sync::oneshot::channel();
    picker
        .try_send(FilePicker { target, reply })
        .map_err(|_| HostError::new("file chooser unavailable"))?;
    let value = rx
        .await
        .map_err(|_| HostError::new("window closed"))?
        .map_err(|e| HostError::new(format!("{e:#}")))?;
    Ok(host(json!(value)))
}

pub enum FileDialog {
    Open(&'static str),
    Save(String),
}
pub struct NativeFilePicker {
    pub dialog: FileDialog,
    pub reply: tokio::sync::oneshot::Sender<anyhow::Result<Option<std::path::PathBuf>>>,
}

async fn save_attachment(
    picker: Sender<NativeFilePicker>,
    media: crate::media::Media,
    session: String,
    resolve: impl Fn() -> Option<crate::media::Download>,
) -> Result<HostValue, HostError> {
    let file = resolve().ok_or_else(|| HostError::new("attachment is no longer available"))?;
    let (reply, rx) = tokio::sync::oneshot::channel();
    picker.try_send(NativeFilePicker { dialog: FileDialog::Save(file.name.clone()), reply })
        .map_err(|_| HostError::new("file chooser busy"))?;
    let Some(path) = rx.await.map_err(|_| HostError::new("window closed"))?
        .map_err(|e| HostError::new(e.to_string()))? else { return Ok(HostValue::Bool(false)) };
    if !resolve().is_some_and(|current| file.same_source(&current)) {
        return Err(HostError::new("attachment changed while choosing a file"));
    }
    media.save_download(session, file, path).await.map_err(|e| HostError::new(format!("{e:#}")))?;
    Ok(HostValue::Bool(true))
}

async fn play_preview_video(backend: Backend, room: String, event: String) -> Result<HostValue, HostError> {
    let generation = backend.state.read().unwrap().preview_generation;
    let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
    let message = backend.request(Command::Room(crate::backend::RoomAction::PreviewLinkedRoomVideo { room, event }))
        .await.map_err(|error| HostError::new(error.to_string()))?;
    let player = {
        let mut state = backend.state.write().unwrap();
        if state.preview_generation != generation || backend.media.session_id().as_ref() != Some(&session) {
            return Err(HostError::new("video preview changed"));
        }
        let file = message["video"]["id"].as_str().and_then(|id| backend.media.registered_download(id))
            .ok_or_else(|| HostError::new("video preview unavailable"))?;
        let player = backend.media.play_video(&file).map_err(|error| HostError::new(error.to_string()))?;
        state.preview_video = Some(message);
        state.preview_audio = None;
        player
    };
    player.await.map_err(|error| HostError::new(error.to_string()))?
        .map_err(|error| HostError::new(format!("{error:#}")))?;
    Ok(HostValue::Null)
}

#[derive(Clone, Copy)]
enum PreviewDownload { File, Audio, Video }

async fn save_preview_attachment(backend: Backend, picker: Sender<NativeFilePicker>, room: String, event: String, target: PreviewDownload) -> Result<HostValue, HostError> {
    use crate::backend::RoomAction;
    let kind = match target { PreviewDownload::File => "file", PreviewDownload::Audio => "audio", PreviewDownload::Video => "video" };
    let generation = backend.state.read().unwrap().preview_generation;
    let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
    let request = || Command::Room(match target {
        PreviewDownload::File => RoomAction::PreviewLinkedRoomFile { room: room.clone(), event: event.clone() },
        PreviewDownload::Audio => RoomAction::PreviewLinkedRoomAudio { room: room.clone(), event: event.clone() },
        PreviewDownload::Video => RoomAction::PreviewLinkedRoomVideo { room: room.clone(), event: event.clone() },
    });
    let message = backend.request(request()).await.map_err(|error| HostError::new(error.to_string()))?;
    let id = message[kind]["id"].as_str().ok_or_else(|| HostError::new("attachment preview unavailable"))?;
    let file = backend.media.registered_download(id).ok_or_else(|| HostError::new("attachment preview unavailable"))?;
    let (reply, rx) = tokio::sync::oneshot::channel();
    picker.try_send(NativeFilePicker { dialog: FileDialog::Save(file.name.clone()), reply })
        .map_err(|_| HostError::new("file chooser busy"))?;
    let Some(path) = rx.await.map_err(|_| HostError::new("window closed"))?
        .map_err(|error| HostError::new(error.to_string()))? else { return Ok(HostValue::Bool(false)); };
    let current = backend.request(request()).await.map_err(|error| HostError::new(error.to_string()))?;
    if backend.state.read().unwrap().preview_generation != generation
        || backend.media.session_id().as_ref() != Some(&session) || current[kind]["id"] != id {
        return Err(HostError::new("attachment preview changed"));
    }
    // Saving a preview recording must also notice revoked download permission.
    let audio = matches!(target, PreviewDownload::Audio);
    if let Err(error) = backend.media.save_download_with_cache(session.clone(), file, path, !audio).await {
        if audio && crate::media::Media::access_denied(&error) {
            let state = backend.state.read().unwrap();
            if state.preview_generation == generation && state.preview_track(&room, &event) == Some(id)
                && backend.media.session_id().as_ref() == Some(&session)
            {
                backend.media.check_preview_audio(&room, &event, None);
            }
        }
        return Err(HostError::new(format!("{error:#}")));
    }
    Ok(HostValue::Bool(true))
}

pub fn account(
    backend: &Backend,
    frame: Sender<FramePage>,
    initial_page: FramePage,
    picker: Sender<FilePicker>,
    account_picker: Sender<NativeFilePicker>,
    renderer: Option<gpui::GpuSpecs>,
) -> HostModule {
    let state = backend.state.clone();
    let media = backend.media.clone();
    let backend = backend.clone();
    let keys = backend.clone();
    let key_picker = account_picker.clone();
    let qr_picker = account_picker.clone();
    let qr_backend = backend.clone();
    let qr_state = state.clone();
    let login_image = state.clone();
    let guests_enabled = backend.guests_enabled;
    let default_federate = backend.default_federate;
    let login_language_selector = backend.login_language_selector;
    let log_picker = account_picker.clone();
    let log_backend = backend.clone();
    let submission = backend.clone();
    let feedback_backend = backend.clone();
    let update_backend = backend.clone();
    let recovery_key = std::rc::Rc::new(std::cell::RefCell::new(None));
    let key_draft = recovery_key.clone();
    let chosen_sound = std::sync::Arc::new(std::sync::Mutex::new(None));
    let sound_draft = chosen_sound.clone();
    let sound_media = media.clone();
    let room_settings = state.clone();
    let room_directory = backend.clone();
    let local_addresses = backend.clone();
    let knock_support = backend.clone();
    let history = state.clone();
    let space_choices = state.clone();
    let account_home = matches!(initial_page, FramePage::Account | FramePage::Labs | FramePage::Mjolnir);
    let labs = matches!(initial_page, FramePage::Labs);
    let mjolnir = matches!(initial_page, FramePage::Mjolnir);
    let keyboard = matches!(initial_page, FramePage::Keyboard);
    let analytics_prompt = matches!(initial_page, FramePage::Analytics);
    let sessions = matches!(initial_page, FramePage::Sessions | FramePage::LinkDevice);
    let security = matches!(initial_page, FramePage::Security);
    let link_device = matches!(initial_page, FramePage::LinkDevice);
    let feedback = matches!(initial_page, FramePage::Feedback);
    let manage_account = matches!(initial_page, FramePage::ManageAccount);
    let account_avatar = matches!(initial_page, FramePage::AccountAvatar);
    let authentication = match initial_page {
        FramePage::Authenticate { register } => Some(if register && state.read().unwrap().setting_defaults.registration != Some(false) {
            "register"
        } else {
            "signIn"
        }),
        _ => None,
    };
    let stickers_page = matches!(initial_page, FramePage::Stickers { .. });
    let manager_page = matches!(initial_page, FramePage::Integrations { .. }) || stickers_page;
    let picker_launch = match &initial_page {
        FramePage::Stickers { target, session, picker:Some(picker), .. } => Some((target.clone(), session.clone(), picker.clone())),
        _ => None,
    };
    let picker_info = picker_launch.as_ref().map(|(_, _, p)| json!({"name":p.name,"origin":p.origin()}));
    let widget_prompt = match &initial_page {
        FramePage::WidgetPermission(id) => state.read().unwrap().widget_permission.as_ref()
            .filter(|prompt| prompt.id == *id).map(|p| json!(p)),
        _ => None,
    };
    let permission_backend = backend.clone();
    let permission_id = widget_prompt.as_ref().and_then(|p| p["id"].as_str()).map(str::to_owned);
    let manager_launch = match &initial_page {
        FramePage::Integrations { room, session, manager:Some(manager), screen } => Some((room.clone(), session.clone(), manager.clone(), screen.clone())),
        FramePage::Stickers { target, session, manager:Some(manager), .. } => Some((target.room.clone(), session.clone(), manager.clone(), crate::backend::ManagerScreen::Stickers)),
        _ => None,
    };
    let manager_dest = manager_launch.as_ref().map(|(_, _, m, screen)| json!({"api":m.api_host(),"ui":m.ui_host(),
        "widget":match screen { crate::backend::ManagerScreen::Edit { name,.. } => Some(name), _ => None }}));
    let manager_edit = manager_launch.as_ref().and_then(|(room, _, _, screen)| match screen {
        crate::backend::ManagerScreen::Edit { event, .. } => Some((room.clone(), event.clone())),
        _ => None,
    });
    let composer_info = match &initial_page {
        FramePage::ComposerInfo { info, .. } | FramePage::EmailInvite { info, .. } => host(info.clone()),
        _ => HostValue::Null,
    };
    let fingerprint_review = match &initial_page {
        FramePage::ComposerInfo { session, info, .. } => info["device"].as_str().zip(info["fingerprint"].as_str())
            .map(|(device, fingerprint)| (session.clone(), device.to_owned(), fingerprint.to_owned())),
        _ => None,
    };
    let verification_backend = backend.clone();
    let email_invite = match &initial_page {
        FramePage::EmailInvite { room, session, info } |
        FramePage::ComposerInfo { room, session, info, .. } if info["emailInvite"].is_object() =>
            serde_json::from_value(info["emailInvite"].clone()).ok()
                .map(|invite| (room.clone(), session.clone(), invite, info["command"].as_str().map(str::to_owned))),
        _ => None,
    };
    let invite_backend = backend.clone();
    let invite_draft = match &initial_page {
        FramePage::ComposerInfo { draft, .. } => draft.clone(),
        _ => None,
    };
    let export = match &initial_page {
        FramePage::RoomExport { room, session, name } => Some((room.clone(), session.clone(), name.clone())),
        _ => None,
    };
    let export_name = export.as_ref().map(|(_, _, name)| name.clone());
    let locks = backend.export_locks;
    let export_backend = backend.clone();
    let export_picker = account_picker.clone();
    let (cancel_export, export_cancelled) = tokio::sync::watch::channel(());
    let (export_status, export_progress) = tokio::sync::watch::channel(String::new());
    let source = match &initial_page {
        FramePage::MessageSource { source, .. } => Some(host(source.clone())),
        _ => None,
    };
    let editable_source = match &initial_page {
        FramePage::MessageSource { room, row, session, history: None, source } if !source["editor"].is_null() =>
            source["event"].as_str().map(|id| (room.clone(), row.clone(), session.clone(), id.to_owned())),
        _ => None,
    };
    let source_backend = backend.clone();
    let viewer = match &initial_page {
        FramePage::Image(target) => Some(target.clone()),
        _ => None,
    };
    let initial_room = match initial_page {
        FramePage::Room { id, tab } => Some((id, tab)),
        _ => None,
    };
    let session_state = backend.state.clone();
    let scoring = backend.clone();
    image_viewer::controls(viewer, &backend, account_picker.clone())
        .async_function("passwordStrength", move |args| {
            use crate::session::PasswordContext;
            let session = scoring.media.session_id();
            let context = match (session.is_some(), args.string(1)?) {
                (true, "change") => PasswordContext::Account(
                    matrix_sdk::ruma::UserId::parse(&scoring.state.read().unwrap().user)
                        .map_err(|_| HostError::new("sign in first"))?),
                (false, "reset") => PasswordContext::Reset,
                (false, "register") => PasswordContext::registration(args.string(2)?),
                _ => return Err(HostError::new("session changed")),
            };
            let password = zeroize::Zeroizing::new(args.string(0)?.to_owned());
            let backend = scoring.clone();
            Ok(async move {
                let result = backend.password_policy.check(context, password).await
                    .map_err(|_| HostError::new("could not check password strength"))?;
                if backend.media.session_id() != session {
                    return Err(HostError::new("session changed"));
                }
                Ok(host(json!(result)))
            })
        })
        .function("widgetPermission", move |_| Ok(host(json!(widget_prompt))))
        .function("answerWidget", move |args| {
            let id = permission_id.as_deref().ok_or_else(|| HostError::new("open a widget permission request first"))?;
            let selected = serde_json::from_str(args.string(1)?).map_err(|_| HostError::new("invalid capability selection"))?;
            let decision = crate::backend::widget_permissions::Decision {approve:args.boolean(0)?, selected, remember:args.boolean(2)?};
            permission_backend.answer_widget(id, decision).map_err(|e| HostError::new(e.to_string()))?;
            Ok(HostValue::Null)
        })
        .function("timezones", |_| Ok(host(json!(chrono_tz::TZ_VARIANTS.iter().map(|tz| tz.name()).collect::<Vec<_>>()))))
        .function("sessionActivity", move |args| {
            let s = session_state.read().unwrap();
            Ok(host(json!(crate::timezone::session_activity(
                args.integer(0)?, chrono::Utc::now(), s.appearance.timezone(),
                s.window_settings.language(s.configured_language()),
            ))))
        })
        .function("composerInfo", move |_| Ok(composer_info.clone()))
        .function("leaveSearchKey", |args| Ok(HostValue::Str(crate::backend::leave_search_key(args.string(0)?))))
        .async_function("confirmEmailInvite", move |_| {
            let (room, session, invitation, body) = email_invite.clone().ok_or_else(|| HostError::new("review an email invitation first"))?;
            let request = invite_backend.enqueue_request(Command::ConfirmEmailInvite { room, session, body, invitation }, invite_draft.clone());
            Ok(async move { request.await.map(host).map_err(|e| HostError::new(format!("{e:#}"))) })
        })
        .async_function("confirmDeviceFingerprint", move |_| {
            let (session, device, fingerprint) = fingerprint_review.clone().ok_or_else(|| HostError::new("open a device verification first"))?;
            let backend = verification_backend.clone();
            Ok(async move { execute(backend, Command::VerifyFingerprint { session, device, fingerprint }).await })
        })
        .function("exportRoomName", move |_| Ok(host(json!(export_name))))
        .function("roomExportLocks", move |_| Ok(host(json!(locks))))
        .function("roomExportProgress", move |_| Ok(host(json!(*export_progress.borrow()))))
        .function("cancelRoomExport", move |_| {
            cancel_export.send_replace(());
            Ok(HostValue::Null)
        })
        .async_function("saveRoomExport", move |args| {
            let (room, session, _) = export.clone().ok_or_else(|| HostError::new("open Export chat first"))?;
            let format = serde_json::from_value(json!(args.string(0)?))
                .map_err(|_| HostError::new("unknown export format"))?;
            let range = serde_json::from_value(json!(args.string(1)?))
                .map_err(|_| HostError::new("unknown export range"))?;
            let options = locks.options(format, range, args.string(2)?, args.boolean(3)?, args.string(4)?)
                .map_err(|e| HostError::new(e.to_string()))?;
            let mut cancel = export_cancelled.clone();
            cancel.borrow_and_update();
            let extension = if options.attachment_bytes.is_some() { "zip" } else { options.format.extension() };
            let backend = export_backend.clone();
            let status = export_status.clone();
            status.send_replace(String::new());
            let (reply, rx) = tokio::sync::oneshot::channel();
            export_picker.try_send(NativeFilePicker { dialog: FileDialog::Save(format!("chat-export.{extension}")), reply })
                .map_err(|_| HostError::new("file chooser busy"))?;
            Ok(async move {
                let path = rx.await.map_err(|_| HostError::new("window closed"))?.map_err(|e| HostError::new(e.to_string()))?;
                let Some(path) = path else { return Ok(HostValue::Null); };
                if backend.state.read().unwrap().selection.room != room { return Err(HostError::new("room changed")); }
                backend.media.export_room(session, room, path, options, cancel, status).await.map(host).map_err(|e| HostError::new(e.to_string()))
            })
        })
        .function("messageSource", move |_| Ok(source.clone().unwrap_or(HostValue::Null)))
        .async_function("sendSourceEdit", move |args| {
            let (room, row, session, expected) = editable_source.clone().ok_or_else(|| HostError::new("no editable event is open"))?;
            let content = serde_json::from_str(args.string(2)?).map_err(|e| HostError::new(format!("Invalid JSON: {e}")))?;
            let edit = crate::backend::source_editor::SourceEdit {
                session, expected, kind: args.string(0)?.to_owned(),
                state_key: if args.value(1)?.is_null() { None } else { Some(args.string(1)?.to_owned()) }, content,
            };
            let backend = source_backend.clone();
            Ok(async move { execute(backend, Command::Message { room, row, action: MessageAction::EditSource(edit) }).await })
        })
        .component("LoginCode", move |_, _, _| {
            use gpui::{IntoElement, ParentElement, Styled};
            let state = login_image.read().unwrap();
            let mut element = gpui::div();
            if let Some(crate::backend::login_qr::Progress::Show { image, side }) = &state.login_qr {
                element = element.child(gpui::img(image.clone()).size(gpui::px(*side)));
            }
            element.into_any_element()
        })
        .component("VerificationCode", move |_, _, _| {
            use gpui::{IntoElement, Styled, ParentElement};
            let image = qr_state.read().unwrap().verification_image.clone();
            match image {
                Some(image) => gpui::div().child(gpui::img(image).size(gpui::px(228.))).into_any_element(),
                None => gpui::div().into_any_element(),
            }
        })
        .async_function("scanQrImage", move |args| {
            let flow = if args.is_empty() { None } else { Some(args.string(0)?.to_owned()) };
            let backend = qr_backend.clone();
            let (reply, rx) = tokio::sync::oneshot::channel();
            let title = if flow.is_some() { "Choose verification QR image" } else { "Choose login QR image" };
            qr_picker.try_send(NativeFilePicker { dialog: FileDialog::Open(title), reply })
                .map_err(|_| HostError::new("file chooser busy"))?;
            Ok(async move {
                let path = rx.await.map_err(|_| HostError::new("window closed"))?.map_err(|e| HostError::new(e.to_string()))?;
                match path {
                    Some(path) => execute(backend, match flow {
                        Some(id) => Command::ScanVerificationQr(id, path),
                        None => Command::ReviewLoginQr(path),
                    }).await,
                    None => Ok(HostValue::Null),
                }
            })
        })
        .async_function("checkUpdates", move |_| {
            let backend = update_backend.clone();
            let feed = backend.update_feed.clone().ok_or_else(|| HostError::new("No update feed configured"))?;
            Ok(async move {
                execute(backend, Command::ClearUpdateDeferral).await?;
                feed.check().await.map(|update| host(json!(update))).map_err(|e| HostError::new(e.to_string()))
            })
        })
        .async_function("sendFeedback", move |args| {
            let collector = feedback_backend.collector.clone().filter(|_| feedback && feedback_backend.feedback_enabled)
                .ok_or_else(|| HostError::new("feedback is disabled"))?;
            let user = feedback_backend.state.read().unwrap().user.clone();
            if user.is_empty() { return Err(HostError::new("sign in first")); }
            let comment = args.string(0)?.to_owned();
            let contact = args.boolean(1)?;
            Ok(async move { collector.feedback(user, comment, contact).await.map(host).map_err(|e| HostError::new(e.to_string())) })
        })
        .async_function("sendDiagnostics", move |args| {
            let collector = submission.collector.clone().ok_or_else(|| HostError::new("remote reporting is disabled"))?;
            let issue = args.string(0)?.to_owned();
            let context = args.string(1)?.to_owned();
            let state = submission.state.read().unwrap();
            if state.device.is_empty() { return Err(HostError::new("sign in first")); }
            let archive = crate::diagnostics::archive(&state).map_err(|e| HostError::new(e.to_string()))?;
            Ok(async move { collector.send(archive, issue, context).await.map(host).map_err(|e| HostError::new(e.to_string())) })
        })
        .async_function("downloadDiagnostics", move |_| {
            let backend = log_backend.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let (reply, rx) = tokio::sync::oneshot::channel();
            log_picker.try_send(NativeFilePicker { dialog: FileDialog::Save("chatrix-diagnostics.log.gz".into()), reply })
                .map_err(|_| HostError::new("file chooser busy"))?;
            Ok(async move {
                let path = rx.await.map_err(|_| HostError::new("window closed"))?.map_err(|e| HostError::new(e.to_string()))?;
                match path {
                    Some(path) => execute(backend, Command::SaveDiagnostics(session, path)).await,
                    None => Ok(HostValue::Null),
                }
            })
        })
        .function("roomPollHistory", move |args| {
            let id = args.string(0)?;
            let state = history.read().unwrap();
            let can_vote = !state.guest && state.rooms.iter().any(|r| r.id == id && r.can_vote);
            Ok(host(json!(state.poll_history.as_ref().and_then(|h| h.page(&state, id, can_vote)))))
        })
        .function("stageRecoveryKey", move |args| {
            let key = args.boolean(0)?.then(matrix_sdk_crypto::secret_storage::SecretStorageKey::new);
            let encoded = key.as_ref().map(|k| k.to_base58());
            *key_draft.borrow_mut() = key;
            Ok(host(json!(encoded)))
        })
        .function("accessSpaces", move |args| {
            let id = args.string(0)?;
            let picker = args.boolean(1)?;
            let state = space_choices.read().unwrap();
            let Some(room) = state.rooms.iter().find(|r| r.id == id) else {
                return Ok(host(json!([])));
            };
            let allowed = room.access.allowed_spaces.iter().map(|id| id.as_str())
                .collect::<std::collections::HashSet<_>>();
            let child_rooms = picker.then(|| state.rooms.iter().filter(|r| !r.space)
                .map(|r| &r.id)
                .chain(state.visible_other_rooms().filter(|r| !r.space && r.membership == "invited").map(|r| &r.id))
                .collect::<std::collections::HashSet<_>>());
            let joined = state.rooms.iter()
                .filter(|r| (picker && r.space && r.id != id) || allowed.contains(r.id.as_str()))
                .map(|r| json!({
                    "id":r.id, "name":r.name, "avatar":r.avatar, "space":r.space,
                    "members":r.joined_member_count,
                    "rooms":child_rooms.as_ref().map(|ids| r.children.iter().filter(|id| ids.contains(id)).count()),
                    "children":picker.then_some(&r.children),
                }));
            let other = state.visible_other_rooms().filter(|r| allowed.contains(r.id.as_str()))
                .map(|r| json!({
                    "id":r.id, "name":r.name, "avatar":r.avatar, "space":r.space,
                    "members":r.joined_member_count,
                }));
            Ok(host(json!(joined.chain(other).collect::<Vec<_>>())))
        })
        .function("roomAccess", move |args| {
            let id = args.string(0)?;
            let state = room_settings.read().unwrap();
            Ok(host(json!(state.rooms.iter().find(|r| r.id == id).map(|r| &r.access))))
        })
        .async_function("canCreateKnockRoom", move |_| {
            let backend = knock_support.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            Ok(async move {
                backend.lookup(session, Lookup::KnockSupport).await.map(host).map_err(|e| HostError::new(e.to_string()))
            })
        })
        .async_function("checkRoomAddress", move |args| {
            let backend = room_directory.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let address = args.string(0)?.to_owned();
            let request = if args.len() > 1 {
                Lookup::PublishedAddress { room: args.string(1)?.to_owned(), address }
            } else {
                Lookup::RoomAddress(address)
            };
            Ok(async move {
                backend.lookup(session, request).await.map(host).map_err(|e| HostError::new(e.to_string()))
            })
        })
        .async_function("hasLocalAddress", move |args| {
            let backend = local_addresses.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let request = Lookup::HasLocalAddress(args.string(0)?.to_owned());
            Ok(async move {
                backend.lookup(session, request).await.map(host).map_err(|e| HostError::new(e.to_string()))
            })
        })
        .async_function("transferRoomKeys", move |a| {
            let export = a.boolean(0)?;
            let passphrase = a.string(1)?.to_owned();
            let backend = keys.clone();
            let session = backend.media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let (reply, rx) = tokio::sync::oneshot::channel();
            let dialog = if export { FileDialog::Save("element-keys.txt".into()) } else { FileDialog::Open("Import room keys") };
            key_picker.try_send(NativeFilePicker { dialog, reply }).map_err(|_| HostError::new("file chooser busy"))?;
            Ok(async move {
                let path = rx.await.map_err(|_| HostError::new("window closed"))?.map_err(|e| HostError::new(e.to_string()))?;
                match path {
                    None => Ok(HostValue::Null),
                    Some(path) => execute(backend, Command::RoomKeys {session, path, passphrase, export}).await,
                }
            })
        })
        .async_function("chooseRoomSound", move |args| {
            let room = args.string(0)?.to_owned();
            let session = sound_media.session_id().ok_or_else(|| HostError::new("sign in first"))?;
            let draft = sound_draft.clone();
            let (reply, rx) = tokio::sync::oneshot::channel();
            account_picker.try_send(NativeFilePicker { dialog: FileDialog::Open("Choose notification sound"), reply })
                .map_err(|_| HostError::new("file chooser busy"))?;
            Ok(async move {
                let path = rx.await.map_err(|_| HostError::new("window closed"))?.map_err(|e| HostError::new(e.to_string()))?;
                let Some(path) = path else { return Ok(HostValue::Null); };
                let name = path.file_name().ok_or_else(|| HostError::new("missing filename"))?.to_string_lossy().into_owned();
                *draft.lock().unwrap() = Some((room, session, path));
                Ok(HostValue::Str(name))
            })
        })
        .function("thumbnail", move |a| {
            Ok(host(json!(media.thumbnail(a.string(0)?))))
        })
        .async_function("chooseAvatar", move |args| {
            let check_mime = !args.is_empty() && args.boolean(0)?;
            Ok(pick_file(picker.clone(), FileTarget::Avatar { check_mime }))
        })
        .function("details", move |args| {
            let s = state.read().unwrap();
            let room = args.string(0).ok();
            let summary = room.and_then(|id| s.rooms.iter().find(|r| r.id == id));
            #[cfg(target_os = "linux")]
            let startup = json!(s.startup);
            #[cfg(not(target_os = "linux"))]
            let startup = Value::Null;
            Ok(host(
                json!({"ready":s.ready, "browserLoginUrl":s.browser_login_url, "user":s.user,"guest":s.guest,"device":s.device, "devices":s.devices,
                "verified":s.verified,"canPairQr":s.can_pair_qr,"verification":s.verification,"notice":s.notice,
                "sessionTrustRevision":s.session_reminders.trust_revision,
                "missingRecoveryKey":s.missing_recovery_key(),
                "loginQr":s.login_qr, "loginQrAvailability":s.login_qr_availability, "guestsEnabled":guests_enabled,
                "loginLanguageSelector":login_language_selector,
                "authentication":authentication,
                "registrationEnabled":s.setting_defaults.registration.unwrap_or(true),
                "passwordResetEnabled":s.setting_defaults.password_reset.unwrap_or(true),
                "blacklistUnverifiedDevices":s.trusted_recipients_only,
                "startup":startup,
                "renderer":renderer.as_ref().filter(|_| cfg!(target_os = "linux")).map(|gpu| json!({
                    "software":gpu.is_software_emulated, "name":gpu.device_name
                })),
                "persistentSearch":s.persistent_search,"searchStorageError":s.search_storage_error,
                "searchResetId":s.search_reset_id,
                "widgetsAvailable":s.setting_defaults.widgets != Some(false),
                "integrationProvisioning":s.integration_provisioning.unwrap_or(true),
                "managerPage":manager_page,"managerDestination":manager_dest,
                "widgetEditExpired":manager_edit.as_ref().is_some_and(|(room, event)|
                    room != &s.selection.room || s.room_widgets.as_ref().and_then(|w| w.edit_screen(event)).is_none()),
                "stickersPage":stickers_page,"stickerPicker":picker_info,
                "managerHost":s.integration_manager.as_ref().map(|m| m.ui_host()),
                "managerApiHost":s.integration_manager.as_ref().map(|m| m.api_host()),
                "timezonePublishing":s.appearance.user_timezone_publish,"timezonePublishingSupported":s.timezone_publishing_supported,
                "timezoneRemovalPending":s.appearance.removing_timezone(),
                "searchCrawl":s.search_crawl,"crawlerDelay":s.crawler_delay_ms,
                "privateReceiptsSupported":s.private_receipts_supported,
                "spaceListingSupported":s.space_listing_supported,
                "desktopNotifications":{
                    "notificationsEnabled":s.desktop_banners_enabled(),
                    "overridden":s.desktop_settings.enabled.is_some(),
                    "notificationBodyEnabled":s.desktop_settings.show_body(),
                    "audioNotificationsEnabled":s.desktop_settings.sound(),
                },
                "deviceNotificationsEnabled":s.device_notifications_enabled(),
                "ignoredUsers":s.ignored_users,
                "hideInviteAvatars":s.account_media_previews.hide_invite_avatars(),
                "urlPreviews":s.url_preview_settings(room),
                "reducedMotion":s.reduced_motion,"chatEffectsDeviceOverride":s.appearance.timeline.show_chat_effects.is_some(),
                "accountChatEffects":s.appearance.timeline.show_chat_effects.or(s.preferences.timeline.show_chat_effects)
                    .or(s.setting_defaults.timeline.show_chat_effects).unwrap_or(true),
                "chatEffectsInherited":s.preferences.timeline.show_chat_effects.is_none(),
                "invitesBlocked":s.invite_policy.blocked(),
                "accountMediaPreviews":s.account_media_previews.media_previews,
                "roomMediaPreviews":summary.and_then(|r| r.media_preview_override.media_previews.as_ref()),
                "settingsRoomName":summary.map(|r| &r.name),
                "roomAvatarFallback":summary.map(|r| crate::appearance::avatar_fallback(
                    r.dm_partner.as_deref().unwrap_or(&r.id), &r.name,
                    s.appearance.dark(s.system_dark, &s.preferences, &s.setting_defaults),
                )),
                "roomStateRevision":s.room_state_revision,
                "scopedSettings":s.scoped_settings(room),
                "hasUnreadRooms":!s.thread_activity.is_empty() || s.rooms.iter().any(|r| !r.space && r.activity.is_unread()),
                "pushRulesRevision":s.push_rules_revision,
                "syncedNotificationsEnabled":s.push_rules.as_ref().and_then(|r| r.override_.get(".m.rule.master")).map(|r| !r.enabled),
                "messageNotificationModes":s.push_rules.as_ref().map(crate::backend::message_notification_modes),
                "keywordSettings":s.push_rules.as_ref().map(crate::backend::keyword_settings),
                "groupedNotifications":s.grouped_notifications(),
                "groupedOverride":s.desktop_settings.grouped.is_some(),
                "labsVisible":s.labs_visible(), "labsFlags":s.labs_flags_visible(),
                "notificationLab":s.notification_lab_visible(),
                "notificationGroups":s.push_rules.as_ref().filter(|_| s.grouped_notifications() && args.len() > 1).map(crate::backend::grouped_settings),
                "syncedRoomMode":room.zip(s.push_rules.as_ref()).map(|(id,rules)| crate::backend::room_notification_mode(rules,id)),
                "settingsRoom":initial_room.as_ref().and_then(|(id, tab)| s.rooms.iter().find(|r| &r.id == id)
                    .map(|r| json!({"id":r.id,"space":r.space,"tab":tab}))),
                "accountSettings":account_home, "keyboardSettings":keyboard, "sessionSettings":sessions, "securitySettings":security, "linkDeviceSettings":link_device,
                "labsSettings":labs, "mjolnirSettings":mjolnir,
                "feedbackSettings":feedback, "manageAccountSettings":manage_account, "avatarSettings":account_avatar,
                "shortcutModifier":SHORTCUT_MODIFIER,
                "advancedSettings":s.setting_defaults.advanced_settings.unwrap_or(true),
                "bridgeState":s.bridge_state_enabled(), "bridgeStateLocked":s.bridge_state_config.is_some(), "bridgeStateInherited":s.appearance.bridge_state.is_none(),
                "mjolnir":s.mjolnir_enabled(), "mjolnirLocked":s.mjolnir_config.is_some(), "mjolnirInherited":s.appearance.mjolnir.is_none(),
                "policyLists":(s.mjolnir_enabled() && args.string(1).ok() == Some("policies")).then_some(&s.policy_lists),
                "thirdPartyId":s.setting_defaults.third_party_id.unwrap_or(true),
                "analyticsAvailable":!s.guest && s.analytics_host.is_some(),
                "analyticsConsent":s.analytics.as_ref().and_then(|c| c.enabled),
                "analyticsPrompt":analytics_prompt, "analyticsHost":s.analytics_host, "analyticsOwner":s.analytics_owner,
                "legacyAnalytics":s.legacy_analytics(), "privacyPolicyUrl":s.privacy_policy_url,
                "recordClientInfo":s.preferences.record_client_info,
                "identityServer":s.identity_server,
                "allowDeactivation":s.setting_defaults.deactivate.unwrap_or(true),
                "roomHistorySettings":s.setting_defaults.room_history_settings.unwrap_or(true),
                "roomCreation":s.room_creation,
                "defaultFederate":default_federate,
                "roomInvites":s.visible_other_rooms().filter(|r| r.membership == "invited" && !r.space).map(|r| &r.id).collect::<Vec<_>>(),
                "room":s.selection.room,"space":s.selection.space, "avatarUpload":s.avatar_upload, "sidebar":s.sidebar(),
                "canChangeAvatar":s.can_change_avatar,
                "presentation":s.appearance.presentation(s.system_dark, &s.preferences, &s.setting_defaults,
                    s.preferences.account_timeline().or(s.setting_defaults.timeline), &s.selection.room)}),
            ))
        })
        .function("closeSettings", move |_| {
            let _ = frame.try_send(FramePage::Chat);
            Ok(HostValue::Null)
        })
        .async_function("perform", move |args: &HostArguments| {
            let arg = |i| args.string(i).map(str::to_owned);
            let cmd = match args.string(0)? {
                "login" => Command::Login(arg(1)?, arg(2)?, arg(3)?),
                "language" => Command::Language(if args.len() > 1 {
                    Some(serde_json::from_value(arg(1)?.into()).map_err(|_| HostError::new("unsupported language"))?)
                } else { None }),
                "guestLogin" => Command::GuestLogin(arg(1)?),
                action @ ("browserLogin" | "prepareRegistration") => Command::BrowserLogin {
                    server: arg(1)?, user: arg(2)?, register: action == "prepareRegistration",
                },
                "cancelBrowserLogin" => Command::CancelBrowserLogin,
                "grantLoginQr" => Command::GrantLoginQr,
                "startLoginQr" => Command::StartLoginQr,
                "checkLoginCode" => Command::CheckLoginCode(arg(1)?),
                "authorizeLoginQr" => Command::AuthorizeLoginQr,
                "cancelLoginQr" => Command::CancelLoginQr,
                "register" => Command::Register(crate::backend::Register::Start {server:arg(1)?, name:arg(2)?, password:arg(3)?}),
                "continueRegistration" => Command::Register(crate::backend::Register::Continue(arg(1)?)),
                "cancelRegistration" => Command::Register(crate::backend::Register::Cancel),
                "requestPasswordReset" => Command::PasswordReset(PasswordReset::Request {server:arg(1)?, address:arg(2)?}),
                "pendingPasswordReset" => Command::PasswordReset(PasswordReset::Pending),
                "finishPasswordReset" => Command::PasswordReset(PasswordReset::Finish {password:arg(1)?, code:arg(2)?, logout_devices:args.boolean(3)?}),
                "cancelPasswordReset" => Command::PasswordReset(PasswordReset::Cancel),
                "reviewLogout" => Command::ReviewLogout,
                "logout" => Command::Logout,
                "deactivate" => Command::Deactivate { erase: args.boolean(1)?,
                    session: if args.len() > 2 { Some(arg(2)?) } else { None },
                    password: if args.len() > 3 { Some(arg(3)?) } else { None } },
                "changePassword" => Command::ChangePassword(arg(1)?, arg(2)?),
                "appearance" => Command::Appearance(arg(1)?, arg(2)?),
                "RightPanel.phasesGlobal" => Command::PanelHistory { room: None, value: arg(1)? },
                "RightPanel.phases" => Command::PanelHistory { room: Some(arg(1)?), value: arg(2)? },
                "RoomList.panelSize" => Command::RoomListWidth(if args.len() > 1 {
                    Some(u32::try_from(args.integer(1)?).map_err(|_| HostError::new("invalid room list width"))?)
                } else { None }),
                "RoomList.isPanelCollapsed" => Command::RoomListCollapsed(if args.len() > 1 {
                    Some(args.boolean(1)?)
                } else { None }),
                "ircDisplayNameWidth" => Command::IrcDisplayNameWidth {
                    room: arg(1)?,
                    width: if args.len() > 2 {
                        Some(u16::try_from(args.integer(2)?).map_err(|_| HostError::new("invalid sender width"))?)
                    } else { None },
                    require_open: false,
                },
                "accountPreference" => Command::AccountPreference(arg(1)?, arg(2)?),
                "spacePeople" => Command::Room(RoomAction::SpacePeople(
                    arg(1)?, if args.len() > 2 { Some(args.boolean(2)?) } else { None },
                )),
                "analyticsConsent" => Command::SetAnalyticsConsent {
                    device: arg(2)?, prompt: analytics_prompt,
                    enabled: if !analytics_prompt && args.get(1).is_some_and(|v| v.is_null()) {
                        None
                    } else { Some(args.boolean(1)?) },
                },
                "integrationProvisioning" => Command::IntegrationProvisioning(match args.string(1)? {
                    "" => None,
                    value => Some(value.parse().map_err(|_| HostError::new("expected true or false"))?),
                }),
                "launchManager" => {
                    let (room, session, reviewed, screen) = manager_launch.clone().ok_or_else(|| HostError::new("review the integration manager first"))?;
                    let terms = if args.len() > 1 {
                        Some(serde_json::from_str(&arg(1)?).map_err(|_| HostError::new("invalid reviewed terms"))?)
                    } else { None };
                    Command::LaunchManager { room, session, reviewed, terms, screen }
                }
                "launchPicker" => {
                    let (target, session, picker) = picker_launch.clone().ok_or_else(|| HostError::new("open the sticker picker first"))?;
                    Command::LaunchPicker { target, session, picker }
                }
                "windowPreference" => Command::WindowPreference(arg(1)?, if args.len() > 2 {
                    Some(args.boolean(2)?)
                } else { None }),
                #[cfg(target_os = "linux")]
                "startup" => Command::Startup(arg(1)?),
                "membershipList" => Command::Room(RoomAction::MembershipList {room:arg(1)?, banned:args.boolean(2)?}),
                "roomNotifications" => Command::Room(RoomAction::NotificationMode(arg(1)?, arg(2)?)),
                "roomSound" => {
                    let room = arg(1)?;
                    use crate::desktop::SoundEdit;
                    let edit = match args.string(2)? {
                        "read" => SoundEdit::Read,
                        "reset" => SoundEdit::Reset,
                        "save" => {
                            let draft = chosen_sound.lock().unwrap();
                            let (_, session, path) = draft.as_ref().filter(|(r, _, _)| r == &room)
                                .ok_or_else(|| HostError::new("choose a sound first"))?;
                            SoundEdit::Save { session:session.clone(), path:path.clone() }
                        }
                        _ => return Err(HostError::new("unknown room sound action")),
                    };
                    Command::Room(RoomAction::Sound(room, edit))
                }
                "markAllRead" => Command::Room(RoomAction::MarkAllRead),
                "testNotification" => Command::TestNotification,
                "membershipDecision" => Command::Room(RoomAction::MembershipDecision {room:arg(1)?, user:arg(2)?, event:arg(3)?, action:arg(4)?}),
                "roomAddresses" => Command::Room(RoomAction::Addresses {room:arg(1)?,action:arg(2)?,address:arg(3)?}),
                "memberRoles" => {
                    let refresh = args.len() > 2 && args.string(2)? == "refresh";
                    let change = if args.len() > 2 && !refresh {
                        Some(crate::backend::RoleChange::Member(serde_json::from_str(args.string(2)?)
                            .map_err(|_| HostError::new("invalid reviewed member"))?))
                    } else { None };
                    Command::Room(RoomAction::MemberRoles {room:arg(1)?, change, refresh})
                },
                "confirmOwnRole" => Command::Room(RoomAction::ConfirmOwnRole {room:arg(1)?, user:arg(2)?, effective:args.integer(3)?,
                    level:if args.len() > 4 { Some(args.integer(4)?) } else { None }}),
                "grantMemberRoles" => Command::Room(RoomAction::MemberRoles {room:arg(1)?,refresh:false,
                    change:Some(crate::backend::RoleChange::AddPrivileged(
                        serde_json::from_str(args.string(2)?).map_err(|_| HostError::new("invalid reviewed members"))?))}),
                "permissions" => {
                    let refresh = args.len() > 2 && args.string(2)? == "refresh";
                    let change = if args.len() > 2 && !refresh {
                        Some(serde_json::from_str(args.string(2)?).map_err(|_| HostError::new("invalid reviewed permission"))?)
                    } else { None };
                    Command::Room(RoomAction::Permissions {room:arg(1)?, change, refresh})
                },
                "roomVersion" => Command::Room(RoomAction::Version {
                    room:arg(1)?, action:arg(2)?, target:arg(3)?, invite:args.len() > 4 && args.boolean(4)?,
                    creators:(5..args.len()).map(arg).collect::<Result<_,_>>()?,
                }),
                "visitRoom" => Command::Room(RoomAction::Join(arg(1)?, None)),
                "visitPredecessor" => Command::Room(RoomAction::OpenLink(arg(1)?)),
                "createRoom" => Command::Room(RoomAction::Create {
                    name:arg(1)?, encrypted:args.boolean(3)?,
                    topic:creation_topic(args, 4)?,
                    federate:args.boolean(6)?,
                    access:match args.string(2)? {
                        "invite" => NewRoomAccess::Invite,
                        "public" => NewRoomAccess::Public { alias:arg(5)? },
                        "knock" => NewRoomAccess::Knock { listed:args.boolean(5)? },
                        _ => return Err(HostError::new("unknown room visibility")),
                    },
                }),
                "resumeRoomQueue" => Command::Room(RoomAction::ResumeRoomQueue(arg(1)?)),
                "discardFailed" => Command::Room(RoomAction::DiscardFailed(arg(1)?, arg(2)?)),
                "leaveOptions" | "leaveSelection" => Command::Room(RoomAction::LeaveFromSettings {
                    room: arg(1)?, selection: if args.string(0)? == "leaveSelection" {
                        Some(serde_json::from_str(&arg(2)?).map_err(|_| HostError::new("invalid leave selection"))?)
                    } else { None },
                }),
                "roomAccess" => Command::Room(RoomAction::Access {room:arg(1)?,key:arg(2)?,value:arg(3)?}),
                "directoryVisibility" => Command::Room(RoomAction::DirectoryVisibility {
                    room: arg(1)?, published: if args.len() > 2 { Some(args.boolean(2)?) } else { None },
                }),
                "devices" => Command::Devices,
                "listSessions" => Command::ListSessions,
                "unignore" => Command::People(People::Ignore(arg(1)?, false)),
                "acceptInvites" | "rejectInvites" => Command::Room(RoomAction::RoomInvitations {
                    accept: args.string(0)? == "acceptInvites",
                    rooms: (1..args.len()).map(arg).collect::<Result<_, _>>()?,
                }),
                "about" => Command::About,
                "clearTimelineCache" => Command::ClearTimelineCache,
                "revealAccessToken" => Command::RevealAccessToken,
                "accountNotifications" => Command::AccountNotifications(arg(1)?),
                "messageNotificationMode" => Command::MessageNotificationMode(arg(1)?, arg(2)?),
                "notificationKeyword" => Command::NotificationKeyword(arg(1)?, arg(2)?),
                "groupedNotification" => Command::GroupedNotification(arg(1)?, arg(2)?),
                "notificationTargets" => Command::NotificationTargets(if args.len() > 1 { Some((arg(1)?, args.boolean(2)?)) } else { None }),
                "disconnectIdentityServer" => Command::SetIdentityServer { expected: Some(arg(1)?), review: None },
                "reviewIdentityServer" => Command::ReviewIdentityServer(arg(1)?),
                "addressSharingStatus" => Command::AddressSharingStatus(
                    serde_json::from_str(args.string(1)?).map_err(|e| HostError::new(e.to_string()))?),
                "unshareAddress" => Command::UnshareAddress {
                    server: arg(1)?, medium: args.string(2)?.into(), address: arg(3)?,
                },
                "requestAddressSharing" => Command::RequestAddressSharing {
                    review: serde_json::from_str(args.string(1)?).map_err(|e| HostError::new(e.to_string()))?,
                    medium: args.string(2)?.into(), address: arg(3)?, country: arg(4)?,
                },
                "publishAddress" => Command::PublishAddress { medium: args.string(1)?.into(), address: arg(2)?, code: arg(3)? },
                "cancelAddressSharing" => Command::CancelAddressSharing,
                "connectIdentityServer" => Command::SetIdentityServer { expected: Some(arg(1)?).filter(|u| !u.is_empty()),
                    review: Some(serde_json::from_str(args.string(2)?).map_err(|e| HostError::new(e.to_string()))?) },
                kind @ ("emailAddresses" | "phoneNumbers") => {
                    use matrix_sdk::ruma::thirdparty::Medium;
                    let phone = kind == "phoneNumbers";
                    Command::AccountIdentifiers(if phone { Medium::Msisdn } else { Medium::Email }, match args.string(1)? {
                        "list" => IdentifierEdit::List,
                        "request" => IdentifierEdit::Request { address: arg(2)?, country: if phone { Some(arg(3)?) } else { None } },
                        "confirm" => IdentifierEdit::Confirm { address:arg(2)?, password:arg(3)?, code:arg(4)? },
                        "remove" => IdentifierEdit::Remove(arg(2)?),
                        "cancel" => IdentifierEdit::Cancel,
                        _ => return Err(HostError::new("unknown contact detail action")),
                    })
                }
                "desktopNotifications" => Command::DesktopNotifications(arg(1)?, if args.len() > 2 { Some(args.boolean(2)?) } else { None }),
                "sessionNotifications" => Command::SessionNotifications {
                    device: arg(1)?,
                    enabled: (args.len() > 2).then(|| args.boolean(2)).transpose()?,
                    target: (args.len() > 3).then(|| arg(3)).transpose()?,
                },
                "renameSession" => Command::RenameSession(arg(1)?, arg(2)?),
                "endSessions" => Command::EndSessions(
                    (2..args.len()).map(arg).collect::<Result<_, _>>()?,
                    arg(1)?,
                ),
                "pair" => Command::Pair(arg(1)?),
                "pairQr" => Command::PairQr(arg(1)?),
                "verifySession" | "verifyCurrentSession" => Command::VerifySession {
                    device: arg(1)?, qr: args.boolean(2)?, current: args.string(0)? == "verifyCurrentSession",
                },
                "showVerificationQr" => Command::ShowVerificationQr(arg(1)?),
                "accept" => Command::Accept(arg(1)?),
                "confirm" => Command::Confirm(arg(1)?),
                "cancel" => Command::Cancel(arg(1)?),
                "recover" => Command::Recover(arg(1)?),
                "inviteAvatars" => Command::InviteAvatars(arg(1)?),
                "blockInvites" => Command::BlockInvites(args.boolean(1)?, InviteRule::Combined),
                "stableInviteBlock" => Command::BlockInvites(args.boolean(1)?, InviteRule::Stable),
                "legacyInviteBlock" => Command::BlockInvites(args.boolean(1)?, InviteRule::Legacy),
                "subscribePolicy" => Command::SubscribePolicy(arg(1)?, args.boolean(2)?),
                "editPersonalRule" => Command::EditPersonalRule(arg(1)?, args.boolean(2)?),
                "mediaPreviews" => Command::MediaPreviews(arg(1)?, arg(2)?),
                "mediaPreviewConfig" => Command::MediaPreviewConfig(arg(1)?, arg(2)?),
                "showMediaEventIds" => Command::MediaEventOverrides(arg(1)?),
                "roomUrlPreviews" => Command::RoomUrlPreviews(arg(1)?, args.boolean(2).ok()),
                "serversInRoom" => Command::DeveloperTool(arg(1)?, crate::backend::DeveloperTool::Servers),
                "allowedWidgets" => Command::WidgetApprovals { room:arg(1)?, scope:arg(2)?, input:arg(3)? },
                "widgetOpenIDPermissions" => Command::WidgetOpenIdPermissions(if args.len() > 1 { Some(arg(1)?) } else { None }),
                "explorerOverrides" => Command::DeveloperTool(arg(1)?, crate::backend::DeveloperTool::ExplorerOverrides {
                    scope:arg(2)?, key:arg(3)?, input:arg(4)?,
                }),
                "exploreRoomState" => Command::DeveloperTool(arg(1)?, crate::backend::DeveloperTool::State),
                "readStateSource" => Command::DeveloperTool(arg(1)?, crate::backend::DeveloperTool::StateEvent(
                    matrix_sdk::ruma::EventId::parse(args.string(2)?).map_err(|e| HostError::new(e.to_string()))?)),
                "editRoomState" => Command::DeveloperTool(arg(1)?, crate::backend::DeveloperTool::EditState {
                    kind:arg(2)?, key:arg(3)?,
                    expected:matrix_sdk::ruma::EventId::parse(args.string(4)?).map_err(|e| HostError::new(e.to_string()))?,
                    content:serde_json::from_str(args.string(5)?).map_err(|e| HostError::new(format!("Invalid JSON: {e}")))?,
                }),
                "roomTimelineSettings" => Command::RoomTimelineSettings {
                    room:arg(1)?, scope:arg(2)?, key:arg(3)?, value:arg(4)?,
                },
                "enableRecovery" | "changeRecoveryKey" => {
                    let key = recovery_key.borrow();
                    let key = key.as_ref().ok_or_else(|| HostError::new("generate a recovery key first"))?;
                    if key.to_base58().split_whitespace().collect::<String>() != args.string(1)?.split_whitespace().collect::<String>() {
                        return Err(HostError::new("The recovery key does not match. Enter the key you saved."));
                    }
                    if args.string(0)? == "enableRecovery" { Command::EnableRecovery(arg(2)?, Box::new(key.clone())) }
                    else { Command::ChangeRecoveryKey(Box::new(key.clone()), arg(2)?) }
                }
                "encryptionStatus" => Command::EncryptionStatus,
                "recipientSettings" => Command::RecipientSettings(arg(1)?),
                "trustedRecipientsOnly" => Command::TrustedRecipientsOnly(if args.len() > 1 {
                    Some(args.boolean(1)?)
                } else { None }),
                "eventIndexing" => Command::EventIndexing(if args.len() > 1 {
                    Some(args.boolean(1)?)
                } else { None }),
                "searchStorage" => Command::SearchStorage(args.boolean(1)?, args.string(2).ok().map(str::to_owned)),
                "resetSearchIndex" => Command::ResetSearchIndex(arg(1)?),
                "searchIndexStats" => Command::SearchIndexStats,
                "crawlerDelay" => Command::CrawlerDelay(if args.len() > 1 {
                    Some(args.string(1)?.trim().parse::<u32>()
                        .map_err(|_| HostError::new("enter a whole number of milliseconds, zero or greater"))?)
                } else { None }),
                "offlineDevice" => Command::OfflineDevice,
                "resetIdentity" => Command::ResetIdentity(if args.len() > 1 { Some(arg(1)?) } else { None }),
                "openPollHistory" => Command::OpenPollHistory(arg(1)?),
                "bridgeCards" => Command::Room(RoomAction::Bridges(arg(1)?)),
                "showBridgeUser" => Command::People(People::Open(arg(1)?)),
                "earlierPolls" => Command::EarlierPolls(arg(1)?),
                "voteFromHistory" => Command::VoteFromHistory {
                    room: arg(1)?, event: arg(2)?, key: arg(3)?, answers: string_array(args.value(4)?)?,
                },
                "closePollHistory" => Command::ClosePollHistory,
                "pollPermalink" => Command::PollPermalink(arg(1)?, arg(2)?),
                "showPollInRoom" => Command::ShowPollInRoom(arg(1)?, arg(2)?),
                "keyStorage" => Command::SetKeyStorage(args.boolean(1)?),
                "checkAccountAvatar" => Command::CheckAccountAvatar,
                "editProfile" => {
                    let target = match args.string(1)? {
                        "account" => EditTarget::Account,
                        "member" => EditTarget::Membership(arg(2)?),
                        "room" => EditTarget::Room(arg(2)?),
                        _ => return Err(HostError::new("unknown profile")),
                    };
                    let edit = match args.string(3)? {
                        "read" => ProfileEdit::Read,
                        "name" => ProfileEdit::Name(arg(4)?),
                        "topic" => ProfileEdit::Topic(arg(4)?),
                        "avatar" => ProfileEdit::Avatar(Some(arg(4)?).filter(|v| !v.is_empty())),
                        _ => return Err(HostError::new("unknown profile field")),
                    };
                    Command::EditProfile(target, edit)
                }
                _ => return Err(HostError::new("unknown account action")),
            };
            let backend = backend.clone();
            Ok(async move { execute(backend, cmd).await })
        })
}

use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, Room, RoomState,
    ruma::{
        EventId, MatrixToUri, MatrixUri, OwnedEventId, OwnedRoomId, OwnedServerName, RoomAliasId,
        RoomId, ServerName, matrix_uri::MatrixId,
    },
};
use serde::Serialize;
use serde_json::Value;

use super::{Actor, Backend, People, RoomListPage, State};

#[derive(Serialize)]
pub struct PreviewUpdate {
    pub revision: u64,
    pub page: Option<serde_json::Value>,
    pub error: Option<String>,
    pub history: Vec<serde_json::Value>,
}

pub(super) struct PreviewTrack {
    id: String,
    sender: String,
    changed: bool,
    available: bool,
}

#[derive(Clone)]
pub struct PreviewAudioTarget {
    pub room: String,
    pub event: String,
    pub id: String,
    pub generation: u64,
}

impl State {
    fn preview_audio_visible(&self, room: &str, event: &str, sender: &str) -> bool {
        !self.hidden_preview_sender(room, sender) && self.preview_visible(room, sender, Some(event))
    }

    pub(crate) fn preview_track(&self, room: &str, event: &str) -> Option<&str> {
        let track = self.preview_tracks.get(event)?;
        (track.available
            && matches!(&self.room_list_page, RoomListPage::LinkedRoom(link) if link.room.as_str() == room)
            && self.preview_audio_visible(room, event, &track.sender))
            .then_some(&track.id)
    }

    pub(crate) fn preview_audio_target(&self, room: &str, event: &str, expected: Option<&str>) -> Option<PreviewAudioTarget> {
        let id = self.preview_track(room, event)?;
        // Older mods only sent the event ID. Once edited, the event alone
        // can't tell us which recording their controls refer to.
        if expected.map_or(self.preview_tracks[event].changed, |shown| shown != id) {
            return None;
        }
        Some(PreviewAudioTarget {
            room: room.into(), event: event.into(),
            id: id.into(),
            generation: self.preview_generation,
        })
    }

    pub(super) fn stop_hidden_preview_audio(&mut self, media: &crate::media::Media) {
        let RoomListPage::LinkedRoom(link) = &self.room_list_page else { return };
        let room = link.room.as_str();
        // A policy change can also hide a paused recording restored from disk.
        for (event, track) in &self.preview_tracks {
            if !self.preview_audio_visible(room, event, &track.sender) {
                media.check_preview_audio(room, event, None);
            }
        }
        if self.preview_audio.as_ref().is_some_and(|event| self.preview_track(room, event).is_none()) {
            self.preview_audio = None;
        }
    }

    fn update_preview_page(&mut self, media: &crate::media::Media, room: &str, page: &Value) {
        for message in page["messages"].as_array().into_iter().flatten() {
            self.update_preview_track(media, room, message);
        }
    }

    fn update_preview_track(&mut self, media: &crate::media::Media, room: &str, message: &Value) {
        let Some(event) = message["eventId"].as_str() else { return };
        if let (Some(id), Some(sender)) = (message["audio"]["id"].as_str(), message["sender"].as_str()) {
            let previous = self.preview_tracks.get(event);
            if previous.is_some_and(|track| track.available && track.id == id && track.sender == sender) {
                return;
            }
            let changed = previous.is_some_and(|track| track.changed || track.id != id || track.sender != sender);
            self.preview_tracks.insert(event.into(), PreviewTrack {
                id: id.into(), sender: sender.into(), changed, available: true,
            });
        } else if let Some(track) = self.preview_tracks.get_mut(event) {
            track.available = false;
            track.changed = true;
        }
        media.check_preview_audio(room, event, self.preview_track(room, event));
    }

    fn preview_audio_error(&mut self, media: &crate::media::Media, room: &str, event: Option<&str>, error: &anyhow::Error) {
        if !matches!(&self.room_list_page, RoomListPage::LinkedRoom(link) if link.room.as_str() == room) { return; }
        let denied = crate::media::Media::access_denied(error);
        if self.preview_audio.as_deref().is_some_and(|active| event.is_none_or(|id| id == active)) {
            self.preview_audio = None;
            if !denied { media.stop_playback(); }
        }
        // A timeout leaves the controls available for a fresh /context check.
        // Missing or unreadable event content also invalidates that one clock.
        if let Some(event) = event {
            if denied || !error.is::<matrix_sdk::HttpError>() {
                if let Some(track) = self.preview_tracks.get_mut(event) { track.available = false; }
                media.check_preview_audio(room, event, None);
            }
        } else if denied {
            for track in self.preview_tracks.values_mut() { track.available = false; }
            media.deny_preview_room(room);
        }
    }
}

async fn preview_messages(client: &Client, media: &crate::media::Media, room: OwnedRoomId, before: Option<String>) -> Result<(serde_json::Value, String)> {
    use matrix_sdk::ruma::api::client::message::get_message_events::v3::Request;
    let mut request = Request::backward(room);
    request.from = before;
    request.limit = 30u32.into();
    request.filter.types = Some(vec!["m.room.message".into()]);
    let page = client.send(request).with_request_config(client.request_config().disable_retry()).await?;
    let messages: Vec<_> = page.chunk.iter().rev().filter_map(|raw| {
        preview_message(media, raw.deserialize_as_unchecked().ok()?)
    }).collect();
    Ok((serde_json::json!({"messages":messages, "next":page.end.filter(|end| end != &page.start)}), page.start))
}

async fn preview_context(client: &Client, media: &crate::media::Media, room: OwnedRoomId, event: OwnedEventId) -> Result<serde_json::Value> {
    use matrix_sdk::ruma::api::client::context::get_context::v3::Request;
    let mut request = Request::new(room, event.clone());
    request.limit = 30u32.into();
    request.filter.types = Some(vec!["m.room.message".into()]);
    let page = client.send(request).with_request_config(client.request_config().disable_retry()).await?;
    let messages: Vec<_> = page.events_before.iter().rev().chain(page.event.iter())
        .chain(page.events_after.iter()).filter_map(|raw| {
            preview_message(media, raw.deserialize_as_unchecked().ok()?)
        }).collect();
    ensure!(messages.iter().any(|message| message["eventId"] == event.as_str()),
        "linked event has no readable message preview");
    Ok(serde_json::json!({"messages":messages, "next":page.start, "focus":event}))
}

pub(super) async fn watch_preview(client: Client, handle: Backend, device: String) {
    use matrix_sdk::ruma::api::client::peeking::listen_to_new_events::v3::Request;
    let mut active_generation = None;
    let mut cursor = None;
    let mut reads = Default::default();
    let mut context_event = None;
    let mut media_events = Vec::new();
    let mut history = Vec::new();
    loop {
        let target = {
            let state = handle.state.read().unwrap();
            match &state.room_list_page {
                RoomListPage::LinkedRoom(link) if state.device == device && state.connection == "online" =>
                    Some((link.room.clone(), state.preview_generation, state.preview_pages.clone(), state.preview_event.clone(),
                         state.preview_images.keys().cloned()
                            .chain(state.preview_audio.clone())
                            .chain(state.preview_video.as_ref().and_then(|message| message["eventId"].as_str()).map(str::to_owned))
                            .collect::<Vec<_>>())),
                _ => None,
            }
        };
        if let Some((room, generation, pages, event, media_ids)) = target {
            if active_generation != Some(generation) {
                active_generation = Some(generation);
                cursor = None; reads = Default::default(); context_event = None; history.clear(); media_events.clear();
            }
            let mut failed_context = None;
            let result: Result<_> = async {
                let mut request = Request::new(room.clone());
                request.from = cursor.clone();
                request.timeout = Some(std::time::Duration::from_millis(1));
                let stream = client.send(request).with_request_config(client.request_config().disable_retry()).await?;
                let changed = stream.chunk.iter().any(|raw| {
                    let Ok(event) = raw.deserialize_as_unchecked::<serde_json::Value>() else { return false; };
                    event["type"] == "m.room.redaction" || event["content"]["m.relates_to"]["rel_type"] == "m.replace"
                });
                let mut refreshed = None;
                if changed || pages != reads || event != context_event || media_ids != media_events {
                    let mut messages = std::collections::BTreeMap::new();
                    let mut add = |page: serde_json::Value| {
                        for message in page["messages"].as_array().into_iter().flatten() {
                            if let Some(id) = message["eventId"].as_str() {
                                messages.insert(id.to_owned(), message.clone());
                            }
                        }
                    };
                    for before in &pages {
                        add(preview_messages(&client, &handle.media, room.clone(), Some(before.clone())).await?.0);
                    }
                    for id in event.iter().map(|e| e.as_str()).chain(media_ids.iter().map(String::as_str)) {
                        add(preview_context(&client, &handle.media, room.clone(), EventId::parse(id)?)
                            .await.inspect_err(|_| failed_context = Some(id.to_owned()))?);
                    }
                    refreshed = Some(messages.into_values().collect());
                }
                let page = preview_messages(&client, &handle.media, room.clone(), None).await?.0;
                Ok((page, stream.end.context("missing public stream cursor")?, refreshed))
            }.await;
            let (page, failure, fresh_history) = match result {
                Ok((page, next, refreshed)) => {
                    cursor = Some(next); reads = pages; context_event = event; media_events = media_ids;
                    let fresh = refreshed.is_some();
                    if let Some(messages) = refreshed { history = messages; }
                    (Some(page), None, fresh)
                }
                Err(error) => {
                    reads.clear(); context_event = None; media_events.clear();
                    (None, Some(error), false)
                }
            };
            handle.edit(|state| {
                if state.device != device || state.preview_generation != generation { return; }
                if let Some(error) = &failure {
                    state.preview_images.clear();
                    // A missing image or linked event says nothing about other recordings.
                    state.preview_audio_error(&handle.media, room.as_str(), failed_context.as_deref(), error);
                    if state.preview_audio.take().is_some() { handle.media.stop_playback(); }
                    if state.preview_video.take().is_some() { handle.media.stop_playback(); }
                } else {
                    // A cached older page must not undo newer checks of the same recording.
                    let older = history.iter().filter(|_| fresh_history);
                    for message in older.chain(page.as_ref().and_then(|p| p["messages"].as_array()).into_iter().flatten()) {
                        if let Some(cached) = message["eventId"].as_str().and_then(|id| state.preview_images.get_mut(id)) {
                            *cached = message.clone();
                        }
                        state.update_preview_track(&handle.media, room.as_str(), message);
                        if state.preview_video.as_ref().is_some_and(|video|
                            video["eventId"] == message["eventId"] && video["video"]["id"] != message["video"]["id"]) {
                            state.preview_video = None;
                            handle.media.stop_playback();
                        }
                    }
                }
                let error = failure.map(|error| error.to_string());
                if state.preview_update.as_ref().is_some_and(|update| update.page == page && update.error == error && update.history == history) {
                    return;
                }
                state.preview_revision = state.preview_revision.wrapping_add(1);
                state.preview_update = Some(PreviewUpdate { revision: state.preview_revision, page, error, history: history.clone() });
            });
        }
        tokio::time::sleep(std::time::Duration::from_secs(5)).await;
    }
}

fn preview_message(media: &crate::media::Media, event: serde_json::Value) -> Option<serde_json::Value> {
    preview_message_with_spoilers(media, event, &[])
}

fn preview_message_with_spoilers(media: &crate::media::Media, event: serde_json::Value, revealed: &[String]) -> Option<serde_json::Value> {
    use sha2::{Digest, Sha256};
    if event["type"] != "m.room.message" || event["content"]["m.relates_to"]["rel_type"] == "m.replace" {
        return None;
    }
    let content = event.pointer("/unsigned/m.relations/m.replace/content/m.new_content")
        .unwrap_or(&event["content"]);
    let (html, controls) = match crate::spoilers::formatted_preview(content, revealed) {
        Some((html, controls)) => (Some(html), controls),
        None => (None, Vec::new()),
    };
    let image = serde_json::from_value::<matrix_sdk::ruma::events::room::message::MessageType>(content.clone())
        .ok().and_then(|message| match message {
            matrix_sdk::ruma::events::room::message::MessageType::Image(image) => {
                let animated_id = image.info.as_ref().and_then(|info| info.mimetype.as_deref())
                    .filter(|mime| mime.eq_ignore_ascii_case("image/gif"))
                    .and_then(|_| media.register_gif(image.source.clone()));
                let id = media.register(image.source, 360)?;
                let dimensions = image.info.as_ref().and_then(|info| info.width.zip(info.height))
                    .filter(|(width, height)| u64::from(*width) > 0 && u64::from(*height) > 0);
                Some(serde_json::json!({"id":id, "animatedId":animated_id, "dimensions":dimensions}))
            }
            _ => None,
        });
    let body = crate::spoilers::preview(content, "Removed message");
    let mut display_content = content.clone();
    if let Some(fields) = display_content.as_object_mut() { fields.insert("body".into(), body.clone().into()); }
    let message = serde_json::from_value::<matrix_sdk::ruma::events::room::message::MessageType>(display_content).ok();
    let file = message.as_ref().and_then(|message| {
            let matrix_sdk::ruma::events::room::message::MessageType::File(content) = &message else { return None; };
            let file = crate::media::Download::from_message(&message)?;
            let name = file.name.clone();
            let id = media.register_download(file)?;
            Some(serde_json::json!({"id":id, "name":name,
                "mimeType":content.info.as_ref().and_then(|info| info.mimetype.as_deref()),
                "size":content.info.as_ref().and_then(|info| info.size)}))
        });
    let audio = message.as_ref().and_then(|message| {
        if !event["unsigned"]["redacted_because"].is_null() { return None; }
        let matrix_sdk::ruma::events::room::message::MessageType::Audio(_) = message else { return None; };
        let mut file = crate::media::Download::from_message(message)?;
        let (name, voice, duration) = (file.name.clone(), file.voice, file.duration_ms);
        // Waveform edits don't change the download or interrupt playback.
        let waveform = std::mem::take(&mut file.waveform);
        let id = media.register_download(file)?;
        Some(serde_json::json!({"id":id, "name":name, "voice":voice, "durationMs":duration, "waveform":waveform}))
    });
    let video = message.as_ref().and_then(|message| {
        let matrix_sdk::ruma::events::room::message::MessageType::Video(content) = message else { return None; };
        let file = crate::media::Download::from_message(message)?;
        let name = file.name.clone();
        let id = media.register_download(file)?;
        let thumbnail = content.info.as_ref().and_then(|info| {
            let id = media.register(info.thumbnail_source.clone()?, 360)?;
            let dimensions = info.thumbnail_info.as_ref().and_then(|thumbnail| thumbnail.width.zip(thumbnail.height));
            Some(serde_json::json!({"id":id, "dimensions":dimensions}))
        });
        Some(serde_json::json!({"id":id, "name":name,
            "durationMs":content.info.as_ref().and_then(|info| info.duration).map(|duration| duration.as_millis() as u64),
            "dimensions":content.info.as_ref().and_then(|info| info.width.zip(info.height)),
            "thumbnail":thumbnail}))
    });
    Some(serde_json::json!({
        "eventId":event["event_id"].as_str()?, "sender":event["sender"].as_str()?,
        "timestamp":event["origin_server_ts"].as_u64()?,
        "body":body,
        "formattedBody":html, "spoilers":controls,
        "version":hex::encode(Sha256::digest(serde_json::to_vec(content).ok()?)),
        "image":image,
        "file":file,
        "audio":audio,
        "video":video,
    }))
}

#[derive(Clone, PartialEq)]
pub(super) struct ChatLocation {
    room: String,
    space: String,
    home: bool,
    event: Option<String>,
    poll_start: Option<String>,
    narrow_navigation: bool,
}

impl ChatLocation {
    pub(super) fn current(state: &State) -> Option<Self> {
        let selection = &state.selection;
        if state.device.is_empty() {
            return None;
        }
        Some(Self {
            room: selection.room.clone(),
            space: selection.space.clone(),
            home: selection.home,
            event: state.navigation.event.clone(),
            poll_start: state.navigation.poll.as_ref().map(|p| p.start.clone()),
            narrow_navigation: state.narrow_navigation,
        })
    }

    fn available(&self, state: &State) -> bool {
        (self.room.is_empty() || state.rooms.iter().any(|r| r.id == self.room))
            && (self.space.is_empty() || state.preferences.sidebar.includes_space(&self.space)
                || state.rooms.iter().any(|r| r.id == self.space && r.space))
    }
}

#[derive(Default)]
pub(super) struct ChatHistory {
    back: Vec<ChatLocation>,
    forward: Vec<ChatLocation>,
}

impl ChatHistory {
    pub(super) fn visit(&mut self, before: Option<ChatLocation>, after: Option<ChatLocation>) {
        if before != after && after.is_some() && let Some(previous) = before {
            if self.back.len() == 100 {
                self.back.remove(0);
            }
            self.back.push(previous);
            self.forward.clear();
        }
    }
}

#[derive(Clone, PartialEq, Serialize, serde::Deserialize)]
pub struct LinkedRoom {
    pub room: OwnedRoomId,
    event: Option<OwnedEventId>,
    via: Vec<OwnedServerName>,
}

pub(super) enum Target<'a> {
    Context(&'a EventId, u16),
    Poll(&'a str, &'a EventId),
}

#[derive(Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TimelineNavigation {
    pub(super) generation: u64,
    /// Displayable peer events received by sync since the room opened.
    pub(super) received: u64,
    pub(super) historical: bool,
    pub(crate) at_start: bool,
    pub(super) at_end: bool,
    revision: u64,
    target: Option<String>,
    viewport_fraction: f32,
    #[serde(skip)]
    event: Option<String>,
    #[serde(skip)]
    pub(super) poll: Option<super::polls::Focus>,
    #[serde(skip)]
    pending_menu: Option<String>,
}

impl TimelineNavigation {
    pub(super) fn clear_target(&mut self) {
        self.poll = None;
        self.target = None;
        self.event = None;
        self.viewport_fraction = 0.;
    }

    pub(super) fn replace(&mut self, historical: bool) {
        self.generation += 1;
        self.historical = historical;
        self.at_start = false;
        self.at_end = false;
        self.clear_target();
        self.pending_menu = None;
    }

    fn reveal(&mut self, row: String, event: String, viewport_fraction: f32) {
        if self.poll.as_ref().is_some_and(|p| p.target() != event) {
            self.poll = None;
        }
        self.revision += 1;
        self.target = Some(row);
        self.viewport_fraction = viewport_fraction;
        self.event = Some(event);
    }

    pub(super) fn reveal_end(&mut self) {
        self.clear_target();
        self.revision += 1;
    }
}

async fn fully_read_event(room: &Room) -> Result<Option<OwnedEventId>> {
    use matrix_sdk::ruma::events::fully_read::FullyReadEventContent;
    let data = room.account_data_static::<FullyReadEventContent>().await?;
    Ok(data.map(|raw| raw.deserialize().map(|event| event.content.event_id)).transpose()?)
}

async fn latest_room_receipt(timeline: &super::Timeline) -> Result<Option<OwnedEventId>> {
    room_receipt(timeline, timeline.room().own_user_id()).await
}

pub(super) async fn room_receipt(timeline: &super::Timeline, user: &matrix_sdk::ruma::UserId) -> Result<Option<OwnedEventId>> {
    use matrix_sdk::ruma::events::receipt::{ReceiptThread, ReceiptType};
    let room = timeline.room();
    // The SDK tracks `main`, including implicit receipts on a sender's own
    // messages. /read_markers also writes unthreaded receipts.
    let mut receipts = Vec::new();
    receipts.extend(timeline.latest_user_read_receipt(user).await);
    receipts.extend(room.load_user_receipt(ReceiptType::Read, &ReceiptThread::Unthreaded, user).await?);
    if user == room.own_user_id() {
        receipts.extend(room.load_user_receipt(ReceiptType::ReadPrivate, &ReceiptThread::Unthreaded, user).await?);
        // A focused /context timeline can cache an older receipt while our
        // live main-room receipt is beyond the loaded page.
        for kind in [ReceiptType::Read, ReceiptType::ReadPrivate] {
            receipts.extend(room.load_user_receipt(kind, &ReceiptThread::Main, user).await?);
        }
    }
    if receipts.len() < 2 { return Ok(receipts.pop().map(|(event, _)| event)); }
    let items = timeline.items().await;
    let position = |id: &OwnedEventId| items.iter().position(|item| {
        item.as_event().and_then(|event| event.event_id()) == Some(id.as_ref())
    });
    Ok(receipts.into_iter().reduce(|a, b| {
        let later = match (position(&a.0), position(&b.0)) {
            (Some(ai), Some(bi)) => bi >= ai,
            _ => b.1.ts >= a.1.ts,
        };
        if later { b } else { a }
    }).map(|(event, _)| event))
}

#[derive(PartialEq)]
pub(super) struct ReadMarker {
    event: OwnedEventId,
    timestamp: Option<u64>,
    from_receipt: bool,
}

impl ReadMarker {
    pub(super) async fn initial(timeline: &super::Timeline) -> Option<Self> {
        let room = timeline.room();
        if let Some(marker) = Self::load(room).await {
            return Some(marker);
        }
        // Snapshot once, before the first paint advances the ordinary receipt.
        let event = latest_room_receipt(timeline).await.ok()??;
        Some(Self::new(room, event, true).await)
    }

    pub(super) async fn load(room: &Room) -> Option<Self> {
        let event = fully_read_event(room).await.ok()??;
        Some(Self::new(room, event, false).await)
    }

    async fn new(room: &Room, event: OwnedEventId, from_receipt: bool) -> Self {
        // The divider is absent at the live end and outside a focused timeline.
        // Use the local event cache to distinguish an older marker from a newer one.
        let timestamp = async {
            let client = room.client();
            let cache = client.event_cache()?;
            let (history, _handle) = cache.room(room.room_id()).await.ok()?;
            let item = history.find_event(&event).await.ok()??;
            item.raw().get_field("origin_server_ts").ok().flatten()
        }.await;
        Self { event, timestamp, from_receipt }
    }

    pub(super) fn place_fallback(&self, rows: &mut super::Rows, visible: impl Fn(&super::Row) -> bool) {
        if !self.from_receipt {
            return;
        }
        // The SDK may already have put its divider at an older `main`
        // receipt. Move that same row rather than displaying two markers.
        let existing = rows.iter().position(|r| r.divider == Some("read"));
        let divider = existing.map(|index| rows.remove(index));
        let Some(index) = rows.iter().position(|r| r.event_id.as_deref() == Some(self.event.as_str())) else {
            return;
        };
        let next = rows.iter().enumerate().skip(index + 1)
            .find(|(_, r)| r.event_id.is_some() && !r.own && visible(r))
            .map(|(i, _)| i);
        if let Some(next) = next {
            rows.insert(next, divider.unwrap_or_else(|| std::sync::Arc::new(super::Row {
                id: format!("read:{}", self.event),
                divider: Some("read"),
                body: "Read up to here".into(),
                ..Default::default()
            })));
        }
    }

    fn position(&self, rows: &super::Rows) -> serde_json::Value {
        let divider = rows.iter().position(|row| row.divider == Some("read"));
        if let Some(i) = divider.or_else(|| rows.iter().position(|r| r.event_id.as_deref() == Some(self.event.as_str()))) {
            return i.into();
        }
        let first = rows.iter().find(|r| r.event_id.is_some()).and_then(|r| r.timestamp);
        match (self.timestamp, first) {
            (Some(marker), Some(first)) if marker >= first => "after".into(),
            _ => "before".into(),
        }
    }
}

impl State {
    pub(crate) fn read_marker_position(&self) -> Option<serde_json::Value> {
        self.read_marker.as_ref().map(|marker| marker.position(self.timeline_rows()))
    }

    pub(crate) fn menu_row(&self, room: &str, event: &str, thread: Option<&str>) -> Option<&super::Row> {
        if self.selection.room != room { return None; }
        let rows = match thread {
            None => self.timeline_rows(),
            Some(root) => &self.conversation.as_ref().filter(|c| c.root == root)?.rows,
        };
        rows.iter().find(|row| row.event_id.as_deref() == Some(event)
            && !self.hidden_by_policy(room, &row.sender, Some(event))).map(AsRef::as_ref)
    }

    fn pending_menu(&mut self, thread: Option<&str>) -> Option<&mut Option<String>> {
        match thread {
            None => Some(&mut self.navigation.pending_menu),
            Some(root) => Some(&mut self.conversation.as_mut().filter(|c| c.root == root)?.pending_menu),
        }
    }

    pub(crate) fn take_message_menu(&mut self, room: &str, thread: Option<&str>) -> Option<String> {
        if self.selection.room != room { return None; }
        let event = self.pending_menu(thread)?.take()?;
        Some(self.menu_row(room, &event, thread)?.id.clone())
    }

    // A replacement /context page can assign new row IDs to the same events.
    pub(super) fn rebind_context(&mut self) {
        self.navigation.at_start = false;
        self.navigation.at_end = false;
        if let Some(event) = self.navigation.event.clone() {
            if let Some(row) = self.timeline_rows().iter()
                .find(|r| r.event_id.as_ref() == Some(&event)).map(|r| r.id.clone())
            {
                if self.navigation.target.as_ref() != Some(&row) {
                    self.navigation.reveal(row, event, self.navigation.viewport_fraction);
                }
            } else {
                self.navigation.clear_target();
            }
        }
        self.rebind_context_edit_history();
    }

    fn event_row(&self, room: &str, event: &EventId) -> Option<String> {
        if self.selection.room != room {
            return None;
        }
        self.timeline_rows()
            .iter()
            .find(|r| r.event_id.as_deref() == Some(event.as_str()))
            .map(|r| r.id.clone())
    }
}

impl super::Backend {
    pub(crate) fn show_image_menu(&self, room: &str, event: &str, thread: Option<&str>, image: &str) -> Result<()> {
        let mut state = self.state.write().unwrap();
        ensure!(state.menu_row(room, event, thread).and_then(|row| row.large_image.as_deref()) == Some(image),
            "image is no longer in this timeline");
        *state.pending_menu(thread).context("timeline closed")? = Some(event.into());
        let _ = self.wake.try_send(());
        Ok(())
    }
}

pub(super) fn parse_link(link: &str) -> Result<(MatrixId, Vec<OwnedServerName>)> {
    if link.starts_with("https://matrix.to/") {
        let uri = MatrixToUri::parse(link).context("invalid matrix.to link")?;
        Ok((uri.id().clone(), uri.via().to_vec()))
    } else {
        let uri = MatrixUri::parse(link).context("enter a matrix: or https://matrix.to/ link")?;
        Ok((uri.id().clone(), uri.via().to_vec()))
    }
}

fn room_alias(client: &Client, address: &str) -> Result<matrix_sdk::ruma::OwnedRoomAliasId> {
    if address.contains(':') {
        return Ok(RoomAliasId::parse(address)?);
    }
    let domain = client.user_id().context("sign in first")?.server_name();
    Ok(RoomAliasId::parse(format!("{address}:{domain}"))?)
}

pub(super) fn joined_room_by_alias(client: &Client, address: &str) -> Result<Room> {
    let alias = room_alias(client, address)?;
    client.joined_rooms().into_iter()
        .find(|room| room.canonical_alias().as_ref() == Some(&alias) || room.alt_aliases().contains(&alias))
        .with_context(|| format!("no joined room advertises {alias}"))
}

impl LinkedRoom {
    pub(super) async fn from_command(client: &Client, args: &str) -> Result<Self> {
        let mut words = args.split_whitespace();
        let address = words
            .next()
            .context("enter a room ID, alias or permalink")?;
        let (target, via) = if address.starts_with('!') {
            let via = words
                .map(ServerName::parse)
                .collect::<Result<Vec<_>, _>>()?;
            (MatrixId::Room(RoomId::parse(address)?), via)
        } else {
            ensure!(words.next().is_none(), "expected one room address");
            if address.starts_with('#') {
                (MatrixId::RoomAlias(room_alias(client, address)?), vec![])
            } else {
                parse_link(address)?
            }
        };
        Self::resolve(client, target, via).await
    }

    async fn resolve(
        client: &Client,
        target: MatrixId,
        mut via: Vec<OwnedServerName>,
    ) -> Result<Self> {
        let (id, event) = match target {
            MatrixId::Room(id) => (id.into(), None),
            MatrixId::RoomAlias(alias) => (alias.into(), None),
            MatrixId::Event(room, event) => (room, Some(event)),
            _ => anyhow::bail!("expected a room or event link"),
        };
        let room_id = match <&RoomId>::try_from(&*id) {
            Ok(id) => id.to_owned(),
            Err(alias) => {
                let resolved = client.resolve_room_alias(alias).await?;
                for server in resolved.servers {
                    if !via.contains(&server) {
                        via.push(server);
                    }
                }
                resolved.room_id
            }
        };
        Ok(Self {
            room: room_id,
            event,
            via,
        })
    }

    pub(super) async fn join_if_needed(&self, client: &Client) -> Result<Option<Room>> {
        if client
            .get_room(&self.room)
            .is_some_and(|r| r.state() == RoomState::Joined)
        {
            return Ok(None);
        }
        let joined = client.join_room_by_id_or_alias((&*self.room).into(), &self.via).await?;
        Ok(Some(joined))
    }
}

impl Actor {
    pub(super) async fn navigate_history(&mut self, forward: bool, client: &Client) -> Result<()> {
        let (current, index, target) = {
            let state = self.handle.state.read().unwrap();
            let Some(current) = ChatLocation::current(&state) else { return Ok(()) };
            let entries = if forward { &self.chat_history.forward } else { &self.chat_history.back };
            let Some(index) = entries.iter().rposition(|l| *l != current && l.available(&state)) else { return Ok(()) };
            (current, index, entries[index].clone())
        };
        if target.room.is_empty() {
            self.close_timeline();
        } else if let (Some(start), Some(event)) = (&target.poll_start, &target.event) {
            // Either event can disappear while we reload the older pages.
            // A stale poll must not trap Back/Forward on the same entry.
            if Box::pin(self.open_poll(&target.room, start, &EventId::parse(event)?)).await.is_err() {
                Box::pin(self.open_timeline(&target.room, None)).await?;
                if current.room != target.room {
                    self.record_visit(&target.room)?;
                }
            }
        } else if let Some(event) = &target.event {
            self.open_event(&target.room, event).await?;
        } else {
            if self.timeline(&target.room).is_ok() && self.handle.state.read().unwrap().navigation.historical {
                Box::pin(self.open_timeline(&target.room, None)).await?;
            }
            if current.room != target.room {
                Box::pin(self.select(&target.room)).await?;
            }
            if current.event.is_some() && current.room == target.room {
                self.handle.edit(|s| s.navigation.reveal_end());
            }
        }
        self.handle.edit(|s| {
            s.narrow_navigation = target.narrow_navigation;
            s.selection.space = target.space;
            s.selection.home = target.home;
            s.room_switcher_open = false;
            s.profile = None;
            s.room_list_page = RoomListPage::Rooms;
        });
        if forward {
            self.chat_history.forward.truncate(index);
            self.chat_history.back.push(current);
        } else {
            self.chat_history.back.truncate(index);
            self.chat_history.forward.push(current);
        }
        self.load_space_members(client);
        self.save_selection()
    }

    pub(super) async fn open_link(&mut self, link: &str) -> Result<()> {
        let (target, via) = parse_link(link.trim())?;
        if let MatrixId::User(user) = target {
            self.people(People::Open(user.to_string())).await?;
            self.handle.edit(|s| {
                s.room_list_page = RoomListPage::Rooms;
                s.narrow_navigation = false;
            });
            return self.save_selection();
        }
        let client = &self.account.as_ref().context("sign in first")?.client;
        let link = LinkedRoom::resolve(client, target, via).await?;
        self.show_linked_room(link, None).await
    }

    pub(super) async fn show_linked_room(
        &mut self,
        link: LinkedRoom,
        newly_joined: Option<Room>,
    ) -> Result<()> {
        if let Some(room) = newly_joined {
            Box::pin(self.open_joined(&room)).await?;
            self.visit_linked_room(&room, link.event.as_deref()).await
        } else if let Some(room) = self
            .account
            .as_ref()
            .context("sign in first")?
            .client
            .get_room(&link.room)
            .filter(|r| r.state() == RoomState::Joined)
        {
            self.visit_linked_room(&room, link.event.as_deref()).await
        } else {
            self.handle
                .show_room_list_page(RoomListPage::LinkedRoom(link));
            self.save_selection()
        }
    }

    pub(super) async fn open_replacement(&mut self, room: &str, expected: &str) -> Result<()> {
        use matrix_sdk::ruma::events::room::{
            create::RoomCreateEventContent, tombstone::RoomTombstoneEventContent,
        };

        let current = self.timeline(room)?.room();
        let event = current.get_state_event_static::<RoomTombstoneEventContent>().await?
            .context("this room has no replacement")?.deserialize()?;
        let event = event.as_sync().and_then(|e| e.as_original()).context("room upgrade removed")?;
        let replacement = &event.content.replacement_room;
        ensure!(replacement.as_str() == expected && expected != room, "room replacement changed");
        let client = current.client();
        let link = LinkedRoom {
            room: replacement.clone(),
            event: None,
            via: vec![event.sender.server_name().to_owned()],
        };
        let joined = link.join_if_needed(&client).await?;
        if joined.is_none() && let Some(next) = client.get_room(replacement) {
            // In an already joined room, start at the creation event when
            // history permits it. A hidden event must not break navigation.
            let create = next.get_state_event_static::<RoomCreateEventContent>().await?
                .and_then(|raw| raw.deserialize().ok());
            if let Some(create) = create.as_ref().and_then(|e| e.as_sync())
                && self.visit_linked_room(&next, Some(create.event_id())).await.is_ok()
            {
                return Ok(());
            }
        }
        self.show_linked_room(link, joined).await
    }

    pub(super) async fn join_linked_room(&mut self, expected: &str) -> Result<()> {
        let RoomListPage::LinkedRoom(link) =
            self.handle.state.read().unwrap().room_list_page.clone()
        else {
            anyhow::bail!("open a room link first");
        };
        ensure!(link.room.as_str() == expected, "room link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let room = link.join_if_needed(client).await?;
        self.show_linked_room(link, room).await
    }

    pub(super) async fn preview_linked_room(&self, expected: &str) -> Result<serde_json::Value> {
        let RoomListPage::LinkedRoom(link) = self.handle.state.read().unwrap().room_list_page.clone()
        else { anyhow::bail!("open a room link first"); };
        ensure!(link.room.as_str() == expected, "room link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let preview = client.get_room_preview((&*link.room).into(), link.via).await?;
        Ok(serde_json::json!({
            "id":preview.room_id, "name":preview.name, "topic":preview.topic,
            "alias":preview.canonical_alias, "members":preview.num_joined_members,
            "avatar":self.handle.media.avatar(preview.avatar_url),
            "worldReadable":preview.is_world_readable,
            "joinRule":preview.join_rule.map(|rule| rule.as_str().to_owned()),
        }))
    }

    fn preview_read<T>(&self, generation: u64, room: &str, event: Option<&str>, result: Result<T>) -> Result<T> {
        result.inspect_err(|error| {
            self.handle.edit(|state| {
                if state.preview_generation == generation {
                    state.preview_audio_error(&self.handle.media, room, event, error);
                }
            });
        })
    }

    pub(super) async fn preview_linked_room_messages(
        &self, expected: &str, before: Option<String>,
    ) -> Result<serde_json::Value> {
        let RoomListPage::LinkedRoom(link) = self.handle.state.read().unwrap().room_list_page.clone()
        else { anyhow::bail!("open a room link first"); };
        ensure!(link.room.as_str() == expected, "room link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let generation = self.handle.state.read().unwrap().preview_generation;
        let result = preview_messages(client, &self.handle.media, link.room, before).await;
        let (page, start) = self.preview_read(generation, expected, None, result)?;
        self.handle.edit(|s| {
            if s.preview_generation == generation {
                s.preview_pages.insert(start);
                s.update_preview_page(&self.handle.media, expected, &page);
            }
        });
        Ok(page)
    }

    pub(super) async fn preview_linked_room_event(
        &self, expected: &str, expected_event: &str,
    ) -> Result<serde_json::Value> {
        let RoomListPage::LinkedRoom(link) = self.handle.state.read().unwrap().room_list_page.clone()
        else { anyhow::bail!("open a room link first"); };
        ensure!(link.room.as_str() == expected, "room link changed");
        let event = link.event.context("open an event link first")?;
        ensure!(event.as_str() == expected_event, "event link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let generation = self.handle.state.read().unwrap().preview_generation;
        let result = preview_context(client, &self.handle.media, link.room, event.clone()).await;
        let page = self.preview_read(generation, expected, Some(expected_event), result)?;
        self.handle.edit(|s| {
            if s.preview_generation == generation {
                s.preview_event = Some(event);
                s.update_preview_page(&self.handle.media, expected, &page);
            }
        });
        Ok(page)
    }

    pub(super) async fn preview_linked_room_spoilers(
        &self, expected: &str, event: &str, version: &str, revealed: Vec<String>,
    ) -> Result<serde_json::Value> {
        let message = self.preview_linked_room_message(expected, event, revealed).await?;
        ensure!(message["version"] == version, "preview message changed; refresh before revealing");
        Ok(message)
    }

    pub(super) async fn preview_linked_room_file(&self, expected: &str, event: &str) -> Result<serde_json::Value> {
        let message = self.preview_linked_room_message(expected, event, Vec::new()).await?;
        ensure!(message["file"]["id"].is_string(), "message has no file attachment");
        Ok(message)
    }

    async fn readable_preview_audio(&self, room: &str, event: &str, generation: u64) -> Result<Value> {
        use matrix_sdk::ruma::api::client::message::get_message_events::v3::Request;
        {
            let state = self.handle.state.read().unwrap();
            ensure!(state.preview_generation == generation
                && matches!(&state.room_list_page, RoomListPage::LinkedRoom(link) if link.room.as_str() == room),
                "room link changed");
        }
        // /context can still serve an old, formerly public event after the
        // room becomes private. Verify access at the live end of history too.
        let client = &self.account.as_ref().context("sign in first")?.client;
        let mut request = Request::backward(RoomId::parse(room)?);
        request.limit = 1u32.into();
        let read = client.send(request).with_request_config(client.request_config().disable_retry()).await;
        self.preview_read(generation, room, None, read.map_err(Into::into))?;
        ensure!(self.handle.state.read().unwrap().preview_generation == generation, "room link changed");
        let result = self.preview_linked_room_message(room, event, Vec::new()).await;
        self.preview_read(generation, room, Some(event), result)
    }

    pub(super) async fn preview_linked_room_audio(&self, expected: &str, event: &str) -> Result<serde_json::Value> {
        let generation = self.handle.state.read().unwrap().preview_generation;
        let message = self.readable_preview_audio(expected, event, generation).await?;
        ensure!(message["eventId"] == event, "audio event changed");
        self.handle.edit(|state| {
            if state.preview_generation == generation {
                state.update_preview_track(&self.handle.media, expected, &message);
            }
        });
        ensure!(message["audio"]["id"].is_string(), "message has no audio attachment");
        let state = self.handle.state.read().unwrap();
        ensure!(state.preview_generation == generation
            && state.preview_track(expected, event) == message["audio"]["id"].as_str(), "audio preview hidden");
        Ok(message)
    }

    pub(super) async fn preview_linked_room_video(&self, expected: &str, event: &str) -> Result<serde_json::Value> {
        let message = self.preview_linked_room_message(expected, event, Vec::new()).await?;
        ensure!(message["video"]["id"].is_string(), "message has no video attachment");
        Ok(message)
    }

    pub(super) async fn preview_audio_action(&self, target: PreviewAudioTarget, position: Option<u64>) -> Result<Value> {
        let PreviewAudioTarget { room, event, id, generation } = target;
        let media = &self.handle.media;
        let session = media.session_id().context("sign in first")?;
        let current = |state: &State| state.preview_generation == generation
            && state.preview_track(&room, &event) == Some(id.as_str())
            && media.session_id().as_ref() == Some(&session);
        ensure!(current(&self.handle.state.read().unwrap()), "audio preview changed");
        // The last seconds can finish while /context is in flight.
        let was_playing = position.is_some() && media.registered_download(&id).is_some_and(|file|
            media.audio_playback(Some((&room, &event, &file)))["status"] == "playing");
        let message = self.readable_preview_audio(&room, &event, generation).await?;
        let mut result = Err(anyhow::anyhow!("audio preview changed"));
        self.handle.edit(|state| {
            if !current(state) { return; }
            if message["eventId"] != event || message["sender"] != state.preview_tracks[&event].sender {
                state.preview_audio_error(media, &room, Some(&event), &anyhow::anyhow!("preview event changed"));
                return;
            }
            if message["audio"]["id"] != id {
                state.update_preview_track(media, &room, &message);
                return;
            }
            let continue_playing = was_playing && state.preview_audio.as_deref() == Some(event.as_str());
            result = media.preview_audio(&room, &event, &id, position.map(std::time::Duration::from_millis), continue_playing);
            if result.is_ok() {
                state.preview_audio = Some(event.clone());
                state.preview_video = None;
            }
        });
        result?;
        Ok(Value::Null)
    }

    async fn preview_linked_room_message(
        &self, expected: &str, event: &str, revealed: Vec<String>,
    ) -> Result<serde_json::Value> {
        use matrix_sdk::ruma::api::client::context::get_context::v3::Request;
        let (link, generation) = {
            let state = self.handle.state.read().unwrap();
            let RoomListPage::LinkedRoom(link) = &state.room_list_page
            else { anyhow::bail!("open a room link first"); };
            (link.clone(), state.preview_generation)
        };
        ensure!(link.room.as_str() == expected, "room link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let mut request = Request::new(link.room, EventId::parse(event)?);
        request.limit = 0u32.into();
        let page = client.send(request).with_request_config(client.request_config().disable_retry()).await?;
        let event = page.event.context("preview message unavailable")?.deserialize_as_unchecked()?;
        let message = preview_message_with_spoilers(&self.handle.media, event, &revealed).context("message has no readable preview")?;
        ensure!(self.handle.state.read().unwrap().preview_generation == generation, "room link changed");
        Ok(message)
    }

    pub(super) async fn prepare_preview_image(&self, expected: &str, event: &str) -> Result<serde_json::Value> {
        let (link, generation) = {
            let state = self.handle.state.read().unwrap();
            let RoomListPage::LinkedRoom(link) = &state.room_list_page
            else { anyhow::bail!("open a room link first"); };
            (link.clone(), state.preview_generation)
        };
        ensure!(link.room.as_str() == expected, "room link changed");
        let client = &self.account.as_ref().context("sign in first")?.client;
        let page = preview_context(client, &self.handle.media, link.room, EventId::parse(event)?).await?;
        let message = page["messages"].as_array().and_then(|messages|
            messages.iter().find(|message| message["eventId"] == event))
            .context("image preview unavailable")?;
        ensure!(message["image"]["id"].is_string(), "message has no image preview");
        self.handle.edit(|state| {
            if state.preview_generation == generation
                && state.preview_visible(expected, message["sender"].as_str().unwrap_or(""), Some(event)) {
                state.preview_images.insert(event.to_owned(), message.clone());
            }
        });
        let state = self.handle.state.read().unwrap();
        ensure!(state.preview_generation == generation && state.preview_images.get(event) == Some(message)
            && state.preview_visible(expected, message["sender"].as_str().unwrap_or(""), Some(event)),
            "image preview is no longer visible");
        Ok(serde_json::Value::Null)
    }

    async fn visit_linked_room(
        &mut self,
        room: &matrix_sdk::Room,
        event: Option<&EventId>,
    ) -> Result<()> {
        let id = room.room_id().as_str();
        if let Some(event) = event {
            self.open_event(id, event.as_str()).await?;
        } else if !room.is_space() {
            self.select(id).await?;
        }
        self.handle.edit(|s| {
            if room.is_space() {
                s.selection.space = id.to_owned();
            }
            s.narrow_navigation = room.is_space();
            s.room_list_page = RoomListPage::Rooms;
            s.profile = None;
        });
        self.save_selection()
    }

    pub(super) async fn open_read_marker(&mut self, room: &str) -> Result<()> {
        let event = fully_read_event(self.timeline(room)?.room()).await?.or_else(|| {
            self.handle.state.read().unwrap().read_marker.as_ref().map(|marker| marker.event.clone())
        });
        if let Some(event) = event {
            self.focus_event(room, event.as_str(), 1. / 3.).await?;
        }
        Ok(())
    }

    pub(super) async fn dismiss_read_marker(&mut self, room: &str, reveal_end: bool) -> Result<()> {
        let timeline = self.timeline(room)?;
        if let Some(event) = latest_room_receipt(timeline).await? {
            let marker = matrix_sdk::room::Receipts::new().fully_read_marker(event);
            timeline.room().send_multiple_receipts(marker).await?;
        }
        if !reveal_end {
            return Ok(());
        }
        if self.handle.state.read().unwrap().navigation.historical {
            self.open_timeline(room, None).await?;
        }
        self.handle.edit(|s| s.navigation.reveal_end());
        Ok(())
    }

    pub(super) async fn open_event(&mut self, room: &str, event: &str) -> Result<()> {
        let reply = {
            let s = self.handle.state.read().unwrap();
            s.loaded_pins().chain(s.gallery.iter().flat_map(|g| &g.rows))
                .find(|r| s.selection.room == room && r.event_id.as_deref() == Some(event))
                .and_then(|r| r.thread_root.clone())
        };
        if let Some(root) = reply {
            ensure!(!self.account.as_ref().context("sign in first")?.guest, "sign in to view threads");
            if self.handle.state.read().unwrap().has_room_panel {
                return Box::pin(self.show_thread(room, EventId::parse(root)?, Some(EventId::parse(event)?))).await;
            }
        }
        self.focus_event(room, event, 0.).await
    }

    async fn focus_event(&mut self, room: &str, event: &str, viewport_fraction: f32) -> Result<()> {
        let entering_room = self.timeline(room).is_err();
        let event = EventId::parse(event)?;
        let loaded = self.handle.state.read().unwrap().event_row(room, &event);
        let row = if let Some(row) = loaded {
            row
        } else {
            // /context splits its limit around the event. A marker needs
            // enough later rows to fill the lower two-thirds of the viewport.
            let context = if viewport_fraction > 0. { 64 } else { 20 };
            Box::pin(self.open_timeline(room, Some(Target::Context(&event, context)))).await?;
            self.handle
                .state
                .read()
                .unwrap()
                .event_row(room, &event)
                .context("event is not visible in this room")?
        };
        self.reveal_event(room, &event, row, viewport_fraction, entering_room).await
    }

    pub(super) async fn open_poll(&mut self, room: &str, start: &str, event: &EventId) -> Result<()> {
        let entering = self.timeline(room).is_err();
        Box::pin(self.open_timeline(room, Some(Target::Poll(start, event)))).await?;
        let row = self.handle.state.read().unwrap().event_row(room, event)
            .context("poll is no longer visible")?;
        self.reveal_event(room, event, row, 0.2, entering).await
    }

    async fn reveal_event(&mut self, room: &str, event: &EventId, row: String, viewport_fraction: f32, entering_room: bool) -> Result<()> {
        self.handle.edit(|s| {
            s.navigation.reveal(row, event.to_string(), viewport_fraction);
            s.room_search_request = None;
            s.narrow_navigation = false;
        });
        if self.handle.state.read().unwrap().widget_hides_chat() {
            Box::pin(self.show_widget_chat(room)).await?;
        }
        if entering_room {
            self.record_visit(room)?;
        }
        Ok(())
    }

    pub(super) async fn later_events(&self, room: &str) -> Result<()> {
        ensure!(
            self.handle.state.read().unwrap().navigation.historical,
            "already viewing live messages"
        );
        let at_end = self.timeline(room)?.paginate_forwards(40).await?;
        self.handle.edit(|s| s.navigation.at_end = at_end);
        Ok(())
    }
}

#[cfg(test)]
#[tokio::test]
async fn preview_audio_retry_keeps_the_original_target_until_rechecked() {
    use matrix_sdk::ruma::api::{
        client::uiaa::UiaaResponse,
        error::{ErrorBody, FromHttpResponseError},
    };
    use reqwest::StatusCode;

    let response = |status| {
        let error = ErrorBody::Json(Value::Null).into_error(status);
        matrix_sdk::HttpError::Api(Box::new(FromHttpResponseError::Server(
            UiaaResponse::MatrixError(error),
        )))
    };
    let room = "!gallery:example.org";
    let event = "$voice";
    let media = crate::media::Media::new(tokio::runtime::Handle::current(), async_channel::bounded(1).0);
    let mut state = State {
        room_list_page: RoomListPage::LinkedRoom(LinkedRoom {
            room: RoomId::parse(room).unwrap(), event: None, via: Vec::new(),
        }),
        ..Default::default()
    };
    let message = |id: &str| serde_json::json!({
        "eventId": event, "sender": "@speaker:example.org", "audio": {"id": id}
    });
    state.update_preview_track(&media, room, &message("original"));
    state.preview_audio = Some(event.into());
    state.preview_audio_error(&media, room, Some(event), &response(StatusCode::TOO_MANY_REQUESTS).into());
    assert!(state.preview_audio.is_none());
    assert_eq!(state.preview_audio_target(room, event, None).unwrap().id, "original");

    state.update_preview_track(&media, room, &message("replacement"));
    assert!(state.preview_audio_target(room, event, Some("original")).is_none());
    assert!(state.preview_audio_target(room, event, None).is_none());
    assert_eq!(state.preview_track(room, event), Some("replacement"));
    state.preview_audio_error(&media, room, None, &response(StatusCode::SERVICE_UNAVAILABLE).into());
    assert_eq!(state.preview_track(room, event), Some("replacement"));
    state.preview_audio_error(&media, room, None, &response(StatusCode::FORBIDDEN).into());
    assert!(state.preview_track(room, event).is_none());
}

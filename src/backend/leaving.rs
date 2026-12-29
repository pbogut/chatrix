use super::{Actor, Backend};
use anyhow::{Context, Result, ensure};
use futures_util::{StreamExt, stream};
use matrix_sdk::{
    Client, Room, RoomState,
    ruma::{
        OwnedUserId, RoomId, UserId,
        api::client::state::get_state_events,
        events::room::power_levels::{
            RoomPowerLevels, RoomPowerLevelsEventContent, RoomPowerLevelsSource, UserPowerLevel,
        },
    },
    send_queue::LocalEchoContent,
};
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    hash::{DefaultHasher, Hash, Hasher},
    time::Duration,
};

struct Review {
    version: String,
    public: bool,
    alone: bool,
    highest: bool,
    admin: bool,
    children: HashSet<String>,
}

// Lazy-loaded sync can omit a peer with equal power. On confirmation, read
// membership, powers, join rules and child links together even if sync lags.
async fn review(room: &Room, confirm: bool) -> Result<Review> {
    let mut members = room.joined_user_ids().await?;
    let mut public = room.is_public() == Some(true);
    let mut children = HashSet::new();
    let power = if !confirm
        && members.len() as u64 == room.joined_members_count()
        && let Ok(levels) = room.power_levels().await
    {
        levels
    } else {
        let client = room.client();
        let response = client
            .send(get_state_events::v3::Request::new(
                room.room_id().to_owned(),
            ))
            .with_request_config(
                client
                    .request_config()
                    .disable_retry()
                    .timeout(Duration::from_secs(8)),
            )
            .await?;
        members.clear();
        public = false;
        let mut source = RoomPowerLevelsSource::None;
        for raw in response.room_state {
            let event: Value = raw.deserialize_as()?;
            let key = event["state_key"].as_str().context("missing state key")?;
            let content = &event["content"];
            match event["type"].as_str() {
                Some("m.room.member") if content["membership"] == "join" => {
                    members.push(OwnedUserId::try_from(key)?)
                }
                Some("m.room.power_levels") if key.is_empty() => {
                    let levels: RoomPowerLevelsEventContent =
                        serde_json::from_value(content.clone())?;
                    source = levels.into();
                }
                Some("m.room.join_rules") if key.is_empty() => {
                    public = content["join_rule"] == "public"
                }
                Some("m.space.child")
                    if content["via"].as_array().is_some_and(|v| !v.is_empty()) =>
                {
                    children.insert(key.to_owned());
                }
                _ => {}
            }
        }
        RoomPowerLevels::new(
            source,
            &room
                .clone_info()
                .room_version_rules_or_default()
                .authorization,
            room.creators().context("room creators unavailable")?,
        )
    };
    summarize(
        room.room_id(),
        room.own_user_id(),
        members,
        &power,
        public,
        children,
    )
}

fn summarize(
    id: &RoomId,
    own: &UserId,
    mut members: Vec<OwnedUserId>,
    power: &RoomPowerLevels,
    public: bool,
    children: HashSet<String>,
) -> Result<Review> {
    ensure!(members.iter().any(|u| u == own), "your membership changed");
    members.sort_unstable();
    let level = power.for_user(own);
    let mut revision = DefaultHasher::new();
    (id, own, public).hash(&mut revision);
    for member in &members {
        member.hash(&mut revision);
        match power.for_user(member) {
            UserPowerLevel::Int(n) => Some(i64::from(n)),
            _ => None,
        }
        .hash(&mut revision);
    }
    Ok(Review {
        version: revision.finish().to_string(),
        public,
        children,
        alone: members.len() == 1,
        highest: members
            .iter()
            .all(|u| u == own || power.for_user(u) < level),
        admin: level >= UserPowerLevel::Int(100.into()),
    })
}

#[test]
fn review_tracks_joined_peers_and_effective_power() {
    use matrix_sdk::ruma::{room_id, room_version_rules::AuthorizationRules, user_id};
    let alice = user_id!("@alice:test");
    let bob = user_id!("@bob:test");
    let ivy = user_id!("@ivy:test");
    let summary = |level: i64, peer: i64, members: &[&UserId]| {
        let content: RoomPowerLevelsEventContent = serde_json::from_value(json!({
            "users": {"@alice:test": level, "@bob:test": peer, "@ivy:test": 150}
        }))
        .unwrap();
        let levels = RoomPowerLevels::new(content.into(), &AuthorizationRules::V11, []);
        summarize(
            room_id!("!garden:test"),
            alice,
            members.iter().map(|u| (*u).to_owned()).collect(),
            &levels,
            false,
            HashSet::new(),
        )
        .unwrap()
    };
    let admin = summary(100, 50, &[alice, bob]);
    assert!(admin.highest && admin.admin && !admin.alone);
    assert_eq!(admin.version, summary(100, 50, &[bob, alice]).version);
    assert_ne!(admin.version, summary(100, 49, &[alice, bob]).version);
    assert_ne!(admin.version, summary(100, 50, &[alice, ivy]).version);
    assert!(!summary(100, 100, &[alice, bob]).highest);
    assert!(!summary(100, 0, &[alice, ivy]).highest);
    let moderator = summary(99, 50, &[bob, alice]);
    assert!(moderator.highest && !moderator.admin);
    assert!(summary(0, 100, &[alice]).alone);
}

pub(super) async fn pending_send(room: &Room) -> Result<Option<Value>> {
    let client = room.client();
    let store = client.state_store();
    let id = room.room_id();
    let queued = store.load_send_queue_requests(id).await?;
    let mut ready = false;
    if queued.is_empty() {
        let dependent = store.load_dependent_queued_requests(id).await?;
        // The SDK marks dependents ready before removing the parent. With
        // no queued parent, an unready dependent is an orphan unless another
        // ready dependent can advance the chain.
        ready = dependent.iter().any(|r| r.parent_key.is_some());
        // A ready request may have been promoted between the two reads.
        if !ready && store.load_send_queue_requests(id).await?.is_empty() {
            return Ok(None);
        }
    }
    let name = room.display_name().await?.to_string();
    // Promotion can fail on a local cache error and leave the worker asleep.
    // Explicit retry wakes it, even if the room queue is already enabled.
    let mut pending = json!({"room":id, "name":name,
            "retry":client.send_queue().is_enabled() && (ready || !room.send_queue().is_enabled()),
            "message":format!("Unsent messages in {name}. Wait for delivery. Retry or delete failed sends before leaving.")});
    if !queued.iter().any(|request| request.is_wedged()) {
        return Ok(Some(pending));
    }
    // A failed vote or reaction need not have its own visible timeline row.
    // Bound lock acquisition on the actor that processes sync and retries.
    let queue = room.send_queue();
    if let Some((token, echo)) = tokio::time::timeout(Duration::from_secs(1), queue.failed_send())
        .await
        .context("send queue busy; try again")??
    {
        let description = match echo.content {
            LocalEchoContent::Event {
                serialized_event, ..
            } => {
                let (raw, kind) = serialized_event.raw();
                raw.get_field::<String>("body")?
                    .map(|body| body.chars().take(80).collect::<String>())
                    .unwrap_or_else(|| kind.to_owned())
            }
            LocalEchoContent::Redaction { .. } => {
                "redaction. Deleting this request may leave the message visible.".into()
            }
            LocalEchoContent::React { .. } => return Ok(Some(pending)),
        };
        pending["failed"] = json!(token);
        pending["description"] = json!(description);
    }
    Ok(Some(pending))
}

pub(super) async fn discard_failed(room: &Room, token: &str) -> Result<()> {
    let queue = room.send_queue();
    let removed = tokio::time::timeout(Duration::from_secs(2), queue.discard_failed(token))
        .await
        .context("send queue busy; check the send before trying again")??;
    ensure!(removed, "failed send changed; check the queue again");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::{
        QueueWedgeError, RoomInfo, SessionMeta, SessionTokens, StateChanges,
        attachment::{AttachmentConfig, Thumbnail},
        authentication::matrix::MatrixSession,
        event_cache::EventCacheError,
        ruma::{
            api::MatrixVersion,
            events::{
                reaction::ReactionEventContent, relation::Annotation,
                room::message::RoomMessageEventContent,
            },
            owned_event_id, owned_user_id, room_id,
        },
        send_queue::RoomSendQueueUpdate,
    };

    // Keep the worker paused so each retry, edit and failure can be placed
    // exactly between the leave review and its confirmation.
    async fn paused_room() -> Result<Room> {
        let client = Client::builder()
            .homeserver_url("http://127.0.0.1:1")
            .server_versions([MatrixVersion::V1_11])
            .build()
            .await?;
        let id = room_id!("!garden:test");
        let mut changes = StateChanges::default();
        changes.add_room(RoomInfo::new(id, RoomState::Joined));
        client.state_store().save_changes(&changes).await?;
        client
            .restore_session(MatrixSession {
                meta: SessionMeta {
                    user_id: owned_user_id!("@bob:test"),
                    device_id: "DEVICE".into(),
                },
                tokens: SessionTokens {
                    access_token: "unused".into(),
                    refresh_token: None,
                },
            })
            .await?;
        client.send_queue().set_enabled(false).await;
        Ok(client.get_room(id).unwrap())
    }

    #[tokio::test]
    async fn forgotten_room_and_thread_can_be_cached_again() -> Result<()> {
        let room = paused_room().await?;
        let client = room.client();
        let cache = client.event_cache().unwrap();
        let id = room.room_id();
        let root = owned_event_id!("$root");
        let (old_room, _) = cache.room(id).await?;
        let (old_thread, _) = cache.thread(id, &root).await?;

        // A global clear keeps subscriptions alive. Declining an invitation
        // forgets just that room, so the next sync must recreate both caches.
        cache.clear_all_rooms().await?;
        old_room.subscribe().await?;
        old_thread.subscribe().await?;
        cache.forget_room(id).await?;
        cache.room(id).await?.0.subscribe().await?;
        cache.thread(id, &root).await?.0.subscribe().await?;
        // A retained handle still has the old channel, even with the same IDs.
        assert!(matches!(
            old_room.subscribe().await,
            Err(EventCacheError::RoomNotFound { room_id }) if room_id == id
        ));
        assert!(matches!(
            old_thread.subscribe().await,
            Err(EventCacheError::ThreadNotFound { room_id, thread_id })
                if room_id == id && thread_id == root
        ));
        Ok(())
    }

    async fn fail_head(room: &Room) -> Result<String> {
        let client = room.client();
        let store = client.state_store();
        let id = room.room_id();
        let head = &store.load_send_queue_requests(id).await?[0];
        store
            .update_send_queue_request_status(
                id,
                &head.transaction_id,
                Some(QueueWedgeError::ExpiredAccessToken),
            )
            .await?;
        let pending = pending_send(room).await?.unwrap();
        Ok(pending["failed"].as_str().unwrap().to_owned())
    }

    #[tokio::test]
    async fn retry_and_repeat_failure_invalidate_delete() -> Result<()> {
        let room = paused_room().await?;
        let queue = room.send_queue();
        let target = owned_event_id!("$target");
        let reaction = ReactionEventContent::new(Annotation::new(target.clone(), "👍".into()));
        for handle in [
            queue
                .send(RoomMessageEventContent::text_plain("Fern").into())
                .await?,
            queue.send(reaction.into()).await?,
            queue.redact(target, None).await?,
        ] {
            let token = fail_head(&room).await?;
            handle.unwedge().await?;
            let (_, mut updates) = queue.subscribe().await?;
            assert!(discard_failed(&room, &token).await.is_err());
            let next = fail_head(&room).await?;
            assert_ne!(token, next);
            assert!(discard_failed(&room, &token).await.is_err());
            assert!(updates.is_empty());
            discard_failed(&room, &next).await?;
            assert!(matches!(
                updates.try_recv()?,
                RoomSendQueueUpdate::CancelledLocalEvent { transaction_id }
                    if transaction_id == handle.transaction_id()
            ));
            assert!(discard_failed(&room, &next).await.is_err());
        }
        assert!(pending_send(&room).await?.is_none());
        Ok(())
    }

    #[tokio::test]
    async fn edited_message_requires_a_fresh_review() -> Result<()> {
        let room = paused_room().await?;
        let handle = room
            .send_queue()
            .send(RoomMessageEventContent::text_plain("Fern").into())
            .await?;
        let token = fail_head(&room).await?;
        assert!(
            handle
                .edit(RoomMessageEventContent::text_plain("Ivy").into())
                .await?
        );
        let current = fail_head(&room).await?;
        assert!(discard_failed(&room, &token).await.is_err());
        assert_eq!(pending_send(&room).await?.unwrap()["description"], "Ivy");
        assert!(
            handle
                .edit(RoomMessageEventContent::text_plain("Fern").into())
                .await?
        );
        let reverted = fail_head(&room).await?;
        assert!(discard_failed(&room, &token).await.is_err());
        assert!(discard_failed(&room, &current).await.is_err());
        discard_failed(&room, &reverted).await?;
        assert!(pending_send(&room).await?.is_none());
        Ok(())
    }

    #[tokio::test]
    async fn failed_file_and_thumbnail_keep_their_chain_until_confirmed() -> Result<()> {
        let room = paused_room().await?;
        let queue = room.send_queue();
        let client = room.client();
        for thumbnail in [false, true] {
            let config = AttachmentConfig::new().thumbnail(thumbnail.then(|| Thumbnail {
                data: vec![1],
                content_type: mime::IMAGE_PNG,
                width: 1u32.into(),
                height: 1u32.into(),
                size: 1u32.into(),
            }));
            let handle = queue
                .send_attachment("Ivy.png", mime::IMAGE_PNG, vec![2], config)
                .await?;
            let token = fail_head(&room).await?;
            handle.unwedge().await?;
            assert!(discard_failed(&room, &token).await.is_err());
            let retry = fail_head(&room).await?;
            assert!(discard_failed(&room, &token).await.is_err());
            assert!(
                handle
                    .edit_media_caption(Some("Leaf".into()), None, None)
                    .await?
            );
            assert!(discard_failed(&room, &retry).await.is_err());
            assert_eq!(pending_send(&room).await?.unwrap()["description"], "Leaf");
            assert!(handle.edit_media_caption(None, None, None).await?);
            let pending = pending_send(&room).await?.unwrap();
            assert_eq!(pending["description"], "Ivy.png");
            assert!(discard_failed(&room, &retry).await.is_err());
            let store = client.state_store();
            let id = room.room_id();
            assert_eq!(
                store.load_dependent_queued_requests(id).await?.len(),
                if thumbnail { 2 } else { 1 }
            );
            let (_, mut updates) = queue.subscribe().await?;
            discard_failed(&room, pending["failed"].as_str().unwrap()).await?;
            assert!(matches!(
                updates.try_recv()?,
                RoomSendQueueUpdate::CancelledLocalEvent { transaction_id }
                    if transaction_id == handle.transaction_id()
            ));
            assert!(store.load_dependent_queued_requests(id).await?.is_empty());
            assert!(store.load_send_queue_requests(id).await?.is_empty());
        }
        Ok(())
    }
}

// Element matches lookalikes and ignores whitespace, accents and invisible marks.
// Only the search keys are folded. Membership changes use the original room IDs.
pub(crate) fn leave_search_key(text: &str) -> String {
    unicode_security::skeleton(&text.to_lowercase())
        .filter(|&ch| {
            !ch.is_whitespace()
                && !matches!(
                    ch,
                    '\u{0300}'..='\u{036f}' | '\u{061c}' | '\u{2000}'..='\u{200f}'
                        | '\u{202a}'..='\u{202f}' | '\u{2062}' | '\u{2063}' | '\u{2800}' | '\u{feff}'
                )
        })
        .flat_map(char::to_lowercase)
        .collect()
}

struct Tree {
    root: Room,
    descendants: Vec<(String, String)>,
    parents: HashMap<String, String>,
}

fn tree(handle: &Backend, client: &Client, id: &str) -> Result<Tree> {
    let root = client
        .get_room(&RoomId::parse(id)?)
        .context("room not found")?;
    ensure!(root.state() == RoomState::Joined, "you have already left");
    // Visit children before their parents. If leaving fails partway, any
    // unfinished subtree remains reachable for another attempt.
    let (descendants, parents) = {
        let state = handle.state.read().unwrap();
        let rooms: HashMap<_, _> = state.rooms.iter().map(|r| (r.id.as_str(), r)).collect();
        let mut seen = HashSet::new();
        let mut pending = vec![(id, false)];
        let mut result = Vec::new();
        let mut parents = HashMap::new();
        while let Some((current, visited)) = pending.pop() {
            let Some(room) = rooms.get(current) else {
                continue;
            };
            if visited {
                if current != id {
                    result.push((room.id.clone(), room.name.clone()));
                }
            } else if seen.insert(current) {
                pending.push((current, true));
                for child in &room.children {
                    if !seen.contains(child.as_str()) {
                        parents.insert(child.clone(), current.to_owned());
                        pending.push((child.as_str(), false));
                    }
                }
            }
        }
        (result, parents)
    };
    Ok(Tree {
        root,
        descendants,
        parents,
    })
}

impl Actor {
    pub(super) async fn leave_from_settings(
        &mut self,
        id: String,
        selected: HashMap<String, String>,
    ) -> Result<Value> {
        let account = self.account.clone().context("sign in first")?;
        let client = &account.client;
        let Tree {
            root,
            descendants,
            parents,
        } = tree(&self.handle, client, &id)?;
        let mut targets = Vec::new();
        let changed = "Membership, power levels or access changed. Cancel and review again.";
        ensure!(selected.contains_key(&id), "missing leave review");
        for (target, name) in descendants
            .into_iter()
            .chain([(id.clone(), root.display_name().await?.to_string())])
        {
            if !selected.contains_key(&target) {
                continue;
            }
            let room = client.get_room(&RoomId::parse(&target)?).context(changed)?;
            ensure!(room.state() == RoomState::Joined, changed);
            if let Some(pending) = pending_send(&room).await? {
                return Ok(pending);
            }
            targets.push((room, name));
        }
        ensure!(
            targets.len() == selected.len(),
            "Space contents changed. Cancel and review again."
        );
        // Validate the entire selection before the first membership write.
        // A nested room can be selected without selecting its parent.
        let mut links = HashMap::new();
        for (room, _) in &targets {
            let current = review(room, true).await?;
            let target = room.room_id().as_str();
            ensure!(selected[target] == current.version, changed);
            if room.is_space() {
                links.insert(target.to_owned(), current.children);
            }
        }
        for target in selected.keys() {
            let mut child = target;
            while let Some(parent) = parents.get(child) {
                if !links.contains_key(parent) {
                    let room = client.get_room(&RoomId::parse(parent)?).context(changed)?;
                    links.insert(parent.clone(), review(&room, true).await?.children);
                }
                ensure!(
                    links[parent].contains(child),
                    "Space contents changed. Cancel and review again."
                );
                child = parent;
            }
        }
        for (room, name) in targets {
            room.leave_only_this_room(RoomState::Joined)
                .await
                .with_context(|| format!("could not leave {name}"))?;
        }
        self.synced(true).await?;
        self.save_selection()?;
        Ok(Value::Null)
    }
}

pub(super) async fn options(handle: &Backend, client: &Client, id: &str) -> Result<Value> {
    let Tree {
        root, descendants, ..
    } = tree(handle, client, id)?;
    let root_review = review(&root, false).await?;
    let children: Vec<_> = stream::iter(descendants)
        .map(|(id, name)| async move {
            let room = client.get_room(&RoomId::parse(&id).ok()?)?;
            if room.state() != RoomState::Joined { return None; }
            // An unavailable child must not prevent a space-only leave.
            let child = review(&room, false).await.ok();
            let mut keys = vec![leave_search_key(&name)];
            for alias in room.canonical_alias().into_iter().chain(room.alt_aliases()) {
                keys.push(leave_search_key(alias.as_str()));
            }
            Some(json!({"id":id, "name":name, "searchKeys":keys,
                "version":child.as_ref().map(|r| &r.version), "highest":child.is_some_and(|r| r.highest)}))
        })
        .buffered(4)
        .filter_map(std::future::ready)
        .collect()
        .await;
    Ok(
        json!({"id":root.room_id(),"name":root.display_name().await?.to_string(),"public":root_review.public,
            "children":children,"space":root.is_space(),"version":root_review.version,"alone":root_review.alone,
            "highest":root_review.highest,"admin":root_review.admin}),
    )
}

#[test]
fn leave_search_matches_accents_spacing_and_lookalikes() {
    assert_eq!(
        leave_search_key(" Pr\u{043e}ject\u{200b} Café "),
        leave_search_key("projectcafe")
    );
    assert_ne!(
        leave_search_key("#green-house"),
        leave_search_key("#greenhouse")
    );
}

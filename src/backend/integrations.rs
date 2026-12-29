use super::terms::{self, Term};
use crate::{config::IntegrationManagerConfig, widget_viewer::loadable_url};
use anyhow::{Context, Result, ensure};
use matrix_sdk::Client;
use reqwest::Url;
use serde_json::{Value, json};

pub(super) enum Connection {
    Open(Url),
    Terms(Vec<Term>),
}

#[derive(Clone)]
pub enum ManagerScreen {
    Extensions,
    Stickers,
    Edit { id: String, event: String, name: String },
}

pub(super) async fn manager_action(
    backend: &super::Backend, room: &matrix_sdk::Room, screen: &mut ManagerScreen, request: &Value, approved: bool,
) -> Result<Value> {
    let has_room = !request["room_id"].is_null();
    ensure!(
        !has_room || request["room_id"] == room.room_id().as_str(),
        "the requested room is not open"
    );
    ensure!(
        room.state() == matrix_sdk::RoomState::Joined,
        "join the room first"
    );
    match request["action"].as_str() {
        Some("get_widgets") => return manager_widgets(room, has_room).await,
        Some("set_widget") => {
            set_widget(backend, room, screen, request, has_room).await?;
            return Ok(json!({"success":true}));
        }
        _ => ensure!(has_room, "missing room ID"),
    }
    match request["action"].as_str() {
        Some("join_rules_state") => state_content(room, "m.room.join_rules", "").await,
        Some(action @ ("bot_options" | "membership_state")) => {
            let user = matrix_sdk::ruma::UserId::parse(request["user_id"].as_str().context("missing user ID")?)?;
            if action == "bot_options" {
                state_content(room, "m.room.bot.options", &format!("_{user}")).await
            } else {
                state_content(room, "m.room.member", user.as_str()).await
            }
        }
        Some("read_events") => read_state(room, request).await,
        Some("set_bot_power") => {
            let user = matrix_sdk::ruma::UserId::parse(request["user_id"].as_str().context("missing user ID")?)?;
            let level = request["level"].as_i64().filter(|n| *n >= 0).context("expected a nonnegative integer power level")?.try_into()?;
            super::roles::set_bot_power(room, &user, level, request["ignoreIfGreater"] == true, approved).await?;
            Ok(json!({"success":true}))
        }
        Some(action @ ("invite" | "kick")) => {
            manager_membership(room, action, request).await?;
            Ok(json!({"success":true}))
        }
        Some("send_event") => {
            let kind = request["type"].as_str().context("missing event type")?;
            ensure!(matches!(kind, "m.widgets" | super::widgets::STATE_TYPE | "io.element.integrations.installations"),
                "this event type cannot be changed by the integration manager");
            let key = request["state_key"].as_str().context("a state key is required")?;
            let event = send_state(backend, room, screen, kind, key, &request["content"]).await?;
            Ok(json!({"room_id":room.room_id(), "event_id":event}))
        }
        Some("set_plumbing_state") => {
            let status = request["status"].as_str().context("missing plumbing status")?;
            send_state(backend, room, screen, "m.room.plumbing", "", &json!({"status":status})).await?;
            Ok(json!({"success":true}))
        }
        Some("set_bot_options") => {
            let user = matrix_sdk::ruma::UserId::parse(request["user_id"].as_str().context("missing user ID")?)?;
            send_state(backend, room, screen, "m.room.bot.options", &format!("_{user}"), &request["content"]).await?;
            Ok(json!({"success":true}))
        }
        Some("get_membership_count") => Ok(room.joined_members_count().into()),
        Some("get_room_enc_state") => Ok(super::room_access::RoomAccess::encryption(room)
            .context("room encryption is not known yet")?
            .into()),
        Some("can_send_event") => {
            let kind = request["event_type"]
                .as_str()
                .context("missing event type")?;
            let state = request["is_state"] == true;
            let allowed = if state && kind == super::widgets::STATE_TYPE {
                super::widgets::can_modify(backend, room).await?
            } else if state {
                room.power_levels_or_default().await.user_can_send_state(room.own_user_id(), kind.into())
            } else {
                room.power_levels_or_default().await.user_can_send_message(room.own_user_id(), kind.into())
            };
            ensure!(allowed, "you do not have permission to send that event");
            Ok(Value::Bool(true))
        }
        _ => anyhow::bail!("unsupported integration manager action"),
    }
}

async fn state_content(room: &matrix_sdk::Room, kind: &str, key: &str) -> Result<Value> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync;
    match room.get_state_event(kind.into(), key).await? {
        Some(Sync(raw)) => Ok(raw.get_field("content")?.unwrap_or(Value::Null)),
        _ => Ok(Value::Null),
    }
}

async fn manager_membership(room: &matrix_sdk::Room, action: &str, request: &Value) -> Result<()> {
    use matrix_sdk::ruma::{
        UserId, api::{client::state::get_state_event_for_key, error::ErrorKind},
        events::{StateEventType, room::member::MembershipState},
    };
    let user = UserId::parse(request["user_id"].as_str().context("missing user ID")?)?;
    let state = get_state_event_for_key::v3::Request::new(room.room_id().to_owned(), StateEventType::RoomMember, user.to_string());
    let membership = match room.client().send(state).await {
        Ok(r) => r.into_content().get_field::<MembershipState>("membership")?,
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => None,
        Err(e) => return Err(e.into()),
    };
    let present = matches!(membership, Some(MembershipState::Join | MembershipState::Invite));
    if action == "invite" {
        if !present {
            let (_, levels) = super::roles::read_levels(room).await?;
            ensure!(levels.user_can_invite(room.own_user_id()), "your role cannot invite people to this room");
            room.invite_user_by_id(&user).await?;
        }
    } else if present || membership == Some(MembershipState::Knock) {
        let (_, levels) = super::roles::read_levels(room).await?;
        ensure!(levels.user_can_kick_user(room.own_user_id(), &user), "your role cannot remove this member");
        let reason = request.get("reason").filter(|v| !v.is_null())
            .map(|v| v.as_str().context("invalid kick reason")).transpose()?;
        room.kick_user(&user, reason).await?;
    }
    Ok(())
}

async fn read_state(room: &matrix_sdk::Room, request: &Value) -> Result<Value> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync;
    let kind = request["type"].as_str().context("missing event type")?;
    ensure!(matches!(kind, "m.room.power_levels" | "m.room.encryption" | "m.room.member" | "m.room.name"
        | "m.widgets" | super::widgets::STATE_TYPE | "io.element.integrations.installations"),
        "this event type cannot be read by the integration manager");
    let limit = match request.get("limit") {
        Some(value) => value.as_f64().filter(|n| *n >= 0.0).context("invalid event limit")? as usize,
        None => usize::MAX,
    };
    let entries = match &request["state_key"] {
        Value::String(key) => room.get_state_event(kind.into(), key).await?.into_iter().collect(),
        Value::Bool(true) => room.get_state_events(kind.into()).await?,
        _ => anyhow::bail!("choose a state key or request all keys"),
    };
    let mut events = Vec::new();
    for entry in entries.into_iter().take(limit) {
        if let Sync(raw) = entry {
            let mut event = raw.deserialize_as_unchecked::<Value>()?;
            event["room_id"] = json!(room.room_id());
            events.push(event);
        }
    }
    Ok(json!({"events":events}))
}

async fn account_widgets(client: &Client) -> Result<serde_json::Map<String, Value>> {
    Ok(client
        .account()
        .fetch_account_data("m.widgets".into())
        .await?
        .map(|r| r.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default())
}

async fn manager_widgets(room: &matrix_sdk::Room, with_room: bool) -> Result<Value> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync;
    let mut list = Vec::new();
    if with_room {
        for event in room
            .get_state_events(super::widgets::STATE_TYPE.into())
            .await?
        {
            if let Sync(raw) = event {
                let mut event = raw.deserialize_as_unchecked::<Value>()?;
                let content = &event["content"];
                if content["url"].as_str().is_some_and(|s| !s.is_empty())
                    && content["type"].as_str().is_some_and(|s| !s.is_empty())
                {
                    event["room_id"] = json!(room.room_id());
                    list.push(event);
                }
            }
        }
    }
    list.extend(account_widgets(&room.client()).await?.into_values());
    Ok(list.into())
}

async fn set_widget(
    backend: &super::Backend, room: &matrix_sdk::Room, screen: &mut ManagerScreen, request: &Value, with_room: bool,
) -> Result<()> {
    use matrix_sdk::ruma::serde::Raw;
    let personal = request["userWidget"].as_bool() == Some(true);
    ensure!(personal || with_room, "a room widget needs a room ID");
    let id = request["widget_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .context("missing widget ID")?;
    let url = request.get("url").context("missing widget URL")?;
    let mut content = json!({});
    if !url.is_null() {
        let url = url.as_str().context("expected a widget URL or null")?;
        ensure!(loadable_url(&Url::parse(url)?), "unsupported widget URL");
        let kind = request["type"]
            .as_str()
            .filter(|s| !s.is_empty())
            .context("missing widget type")?;
        let kind = match (personal, kind) {
            (true, "jitsi") => "m.jitsi",
            (false, "m.jitsi") => "jitsi",
            _ => kind,
        };
        content = json!({"url":url, "type":kind});
        for key in ["name", "data", "avatar_url"] {
            if let Some(value) = request.get(key) {
                ensure!(
                    if key == "data" {
                        value.is_object()
                    } else {
                        value.is_string()
                    },
                    "invalid widget {key}"
                );
                if !personal || key != "avatar_url" {
                    content[key] = value.clone();
                }
            }
        }
    }
    if personal {
        let client = room.client();
        let mut widgets = account_widgets(&client).await?;
        if url.is_null() {
            widgets.remove(id);
        } else {
            content["creatorUserId"] = json!(room.own_user_id());
            content["id"] = id.into();
            widgets.insert(id.into(), json!({
                "id":id, "sender":room.own_user_id(), "state_key":id, "type":"m.widget", "content":content
            }));
        }
        client
            .account()
            .set_account_data_raw("m.widgets".into(), Raw::new(&widgets)?.cast_unchecked())
            .await?;
        return Ok(());
    }
    send_state(backend, room, screen, super::widgets::STATE_TYPE, id, &content).await?;
    Ok(())
}

async fn send_state(
    backend: &super::Backend, room: &matrix_sdk::Room, screen: &mut ManagerScreen,
    kind: &str, key: &str, content: &Value,
) -> Result<matrix_sdk::ruma::OwnedEventId> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState::Sync;
    ensure!(content.is_object(), "state event content must be an object");
    let allowed = if kind == super::widgets::STATE_TYPE {
        super::widgets::can_modify(backend, room).await?
    } else {
        let (_, levels) = super::roles::read_levels(room).await?;
        levels.user_can_send_state(room.own_user_id(), kind.into())
    };
    ensure!(allowed, "your role cannot change {kind} state");
    // Both set_widget and send_event can replace the definition opened via Edit.
    let reviewed = match screen {
        ManagerScreen::Edit { id, event, .. } if kind == super::widgets::STATE_TYPE && id == key => {
            super::widgets::current_definition(room, key, event).await?;
            Some(event)
        }
        _ => None,
    };
    let mut updates = room.subscribe_to_updates();
    let sent = room.send_state_event_raw(kind, key, content).await?.event_id;
    if let Some(event) = reviewed {
        *event = sent.to_string();
    }
    // The manager can ask for its list immediately after receiving success.
    tokio::time::timeout(std::time::Duration::from_secs(10), async {
        loop {
            if let Some(Sync(raw)) = room.get_state_event(kind.into(), key).await?
                && raw.get_field::<String>("event_id")?.as_deref() == Some(sent.as_str())
            {
                return Ok::<(), anyhow::Error>(());
            }
            updates.recv().await?;
        }
    })
    .await
    .context("room state saved; still waiting for sync")??;
    Ok(sent)
}

#[derive(Clone, Debug, PartialEq)]
pub struct Manager {
    api: Url,
    ui: Url,
}

impl Manager {
    fn new(api: &str, ui: &str) -> Option<Self> {
        let api = Url::parse(api).ok()?;
        let ui = Url::parse(ui).ok()?;
        let secure = |url: &Url| {
            loadable_url(url)
                && (url.scheme() == "https"
                    || matches!(url.host_str(), Some("127.0.0.1" | "[::1]" | "localhost")))
        };
        (secure(&api) && secure(&ui) && api.query().is_none() && api.fragment().is_none())
            .then_some(Self { api, ui })
    }

    pub fn ui_host(&self) -> &str {
        self.ui.authority()
    }

    pub fn api_host(&self) -> &str {
        self.api.authority()
    }

    pub(super) fn manages(&self, widget: &Url, config: &IntegrationManagerConfig) -> bool {
        let matches = |url: &Url, base: &Url| url.origin() == base.origin() && url.path().starts_with(base.path());
        if config.integrations_widgets_urls.is_empty() {
            return matches(widget, &self.api);
        }
        let bases = || config.integrations_widgets_urls.iter().filter_map(|s| Url::parse(s).ok()).filter(loadable_url);
        bases().any(|base| matches(widget, &base)) && bases().any(|base| matches(&self.api, &base))
    }

    pub(super) async fn check_current(
        &self,
        client: &Client,
        config: &IntegrationManagerConfig,
    ) -> Result<()> {
        ensure!(
            primary(client, config, true).await?.as_ref() == Some(self),
            "the integration manager changed; review it again"
        );
        let preference = client
            .account()
            .fetch_account_data(super::widgets::PROVISIONING_EVENT.into())
            .await?;
        ensure!(
            preference
                .map(|r| r.get_field::<bool>("enabled"))
                .transpose()?
                .flatten()
                != Some(false),
            "integrations are disabled"
        );
        Ok(())
    }

    pub(super) async fn connect(
        &self,
        room: &matrix_sdk::Room,
        dark: bool,
        reviewed: Option<&[Term]>,
    ) -> Result<Connection> {
        let client = room.client();
        let http = reqwest::Client::builder()
            .timeout(std::time::Duration::from_secs(15))
            .redirect(reqwest::redirect::Policy::none())
            .build()?;
        let endpoint = |path| format!("{}/{}?v=1.1", self.api.as_str().trim_end_matches('/'), path);
        let registration = response(http.post(endpoint("register")).json(&identity_proof(&client).await?)).await?;
        let token = registration["scalar_token"]
            .as_str()
            .filter(|s| !s.is_empty())
            .context("integration manager did not issue a token")?;
        let mut check = Url::parse(&endpoint("account"))?;
        check.query_pairs_mut().append_pair("scalar_token", token);
        let (status, mut account) = read(http.get(check.clone())).await?;
        if account["errcode"] == "M_TERMS_NOT_SIGNED" {
            let endpoint = self.api.join("/_matrix/integrations/v1/terms")?;
            let saved = terms::account_terms(&client).await?;
            let accepted = saved
                .get("accepted")
                .and_then(Value::as_array)
                .map(Vec::as_slice)
                .unwrap_or_default();
            let all = terms::policies(&response(http.get(endpoint.clone())).await?, accepted)?;
            ensure!(
                !all.is_empty(),
                "the integration manager requires terms but supplied none"
            );
            let missing: Vec<_> = all
                .iter()
                .filter(|term| !accepted.iter().any(|a| a.as_str() == Some(&term.url)))
                .cloned()
                .collect();
            if !missing.is_empty() && reviewed != Some(&missing) {
                return Ok(Connection::Terms(missing));
            }
            let urls: Vec<_> = all.iter().map(|t| t.url.as_str()).collect();
            let agreement = http
                .post(endpoint)
                .bearer_auth(token)
                .json(&json!({"user_accepts":urls}))
                .send()
                .await
                .map_err(reqwest::Error::without_url)?;
            ensure!(
                agreement.status().is_success(),
                "integration manager rejected the agreement: {}",
                agreement.status()
            );
            account = response(http.get(check)).await?;
            ensure!(
                account["user_id"] == room.own_user_id().as_str(),
                "integration manager returned a different account"
            );
            terms::record(&client, &all).await?;
        } else {
            ensure!(status.is_success(), "integration manager returned {status}");
        }
        ensure!(
            account["user_id"] == room.own_user_id().as_str(),
            "integration manager returned a different account"
        );
        let mut ui = self.ui.clone();
        let name = room.display_name().await?.to_string();
        ui.query_pairs_mut()
            .append_pair("room_id", room.room_id().as_str())
            .append_pair("room_name", &name)
            .append_pair("theme", if dark { "dark" } else { "light" })
            .append_pair("scalar_token", token);
        Ok(Connection::Open(ui))
    }
}

pub(super) async fn identity_proof(client: &Client) -> Result<Value> {
    let token = client.account().request_openid_token().await?;
    Ok(json!({"access_token":token.access_token, "token_type":token.token_type,
        "matrix_server_name":token.matrix_server_name, "expires_in":token.expires_in.as_secs()}))
}

async fn response(request: reqwest::RequestBuilder) -> Result<Value> {
    let (status, content) = read(request).await?;
    ensure!(status.is_success(), "integration manager returned {status}");
    Ok(content)
}

async fn read(request: reqwest::RequestBuilder) -> Result<(reqwest::StatusCode, Value)> {
    let mut response = request.send().await.map_err(reqwest::Error::without_url)?;
    let status = response.status();
    let mut bytes = Vec::new();
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(reqwest::Error::without_url)?
    {
        ensure!(
            bytes.len() + chunk.len() <= 1024 * 1024,
            "integration manager response too large"
        );
        bytes.extend_from_slice(&chunk);
    }
    let content =
        serde_json::from_slice::<Value>(&bytes).context("invalid integration manager response")?;
    Ok((status, content))
}

pub(super) async fn primary(
    client: &Client,
    config: &IntegrationManagerConfig,
    refresh: bool,
) -> Result<Option<Manager>> {
    let account = client.account();
    let data = if refresh {
        account.fetch_account_data("m.widgets".into()).await?
    } else {
        account.account_data_raw("m.widgets".into()).await?
    };
    let widgets = data
        .map(|r| r.deserialize_as_unchecked::<Value>())
        .transpose()?
        .unwrap_or_default();
    if let Some(widgets) = widgets.as_object() {
        let account = widgets
            .values()
            .filter_map(|widget| {
                let content = &widget["content"];
                if content["type"] != "m.integration_manager" {
                    return None;
                }
                let manager = Manager::new(
                    content["data"]["api_url"].as_str()?,
                    content["url"].as_str()?,
                )?;
                let id = widget["id"]
                    .as_str()
                    .or(widget["state_key"].as_str())
                    .unwrap_or("");
                Some((id.to_lowercase(), manager))
            })
            .min_by(|(a, _), (b, _)| a.cmp(b));
        if let Some((_, manager)) = account {
            return Ok(Some(manager));
        }
    }
    for offer in client.cached_integration_managers().await? {
        if let Some(api) = offer["api_url"].as_str()
            && let Some(manager) = Manager::new(api, offer["ui_url"].as_str().unwrap_or(api))
        {
            return Ok(Some(manager));
        }
    }
    Ok(config
        .integrations_rest_url
        .as_deref()
        .zip(config.integrations_ui_url.as_deref())
        .and_then(|(api, ui)| Manager::new(api, ui)))
}

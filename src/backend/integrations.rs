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

pub(super) async fn room_query(room: &matrix_sdk::Room, request: &Value) -> Result<Value> {
    ensure!(
        request["room_id"] == room.room_id().as_str(),
        "the requested room is not open"
    );
    ensure!(
        room.state() == matrix_sdk::RoomState::Joined,
        "join the room first"
    );
    match request["action"].as_str() {
        Some("get_membership_count") => Ok(room.joined_members_count().into()),
        Some("get_room_enc_state") => Ok(super::room_access::RoomAccess::encryption(room)
            .context("room encryption is not known yet")?
            .into()),
        Some("can_send_event") => {
            let kind = request["event_type"]
                .as_str()
                .context("missing event type")?;
            let levels = room.power_levels_or_default().await;
            let allowed = if request["is_state"].as_bool() == Some(true) {
                levels.user_can_send_state(room.own_user_id(), kind.into())
            } else {
                levels.user_can_send_message(room.own_user_id(), kind.into())
            };
            ensure!(allowed, "you do not have permission to send that event");
            Ok(Value::Bool(true))
        }
        _ => anyhow::bail!("unsupported integration manager action"),
    }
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
        let identity = client.account().request_openid_token().await?;
        let registration = response(http.post(endpoint("register")).json(&json!({
            "access_token":identity.access_token, "token_type":identity.token_type,
            "matrix_server_name":identity.matrix_server_name, "expires_in":identity.expires_in.as_secs()
        }))).await?;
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

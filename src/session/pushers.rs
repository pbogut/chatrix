//! Ruma's Pusher drops MSC3881 fields. Keep the original JSON in Rust and
//! send both requests through the SDK for authentication and token refresh.
use std::{
    borrow::Cow,
    fmt,
    sync::{Arc, Mutex},
};

use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{
        api::{
            BytesBody, EmptyBody, FeatureFlag, IncomingResponse, Metadata, OutgoingRequest,
            SupportedVersions,
            auth_scheme::AccessToken,
            client::push::set_pusher,
            error::{DeserializationError, Error, IntoHttpError},
        },
        exports::http,
        metadata,
    },
};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

const DEVICE: &str = "org.matrix.msc3881.device_id";
const ENABLED: &str = "org.matrix.msc3881.enabled";

#[derive(Clone, Debug)]
struct List;

metadata! {
    @for List,
    method: GET,
    rate_limited: false,
    authentication: AccessToken,
    history: { 1.0 => "/_matrix/client/r0/pushers", 1.1 => "/_matrix/client/v3/pushers", }
}

impl OutgoingRequest for List {
    type Body = EmptyBody;
    type EndpointError = Error;
    type IncomingResponse = Pushers;

    fn try_into_http_request_inner(
        self,
        base: &str,
        versions: Cow<'_, SupportedVersions>,
    ) -> Result<http::Request<Self::Body>, IntoHttpError> {
        Ok(
            http::Request::get(Self::make_endpoint_url(versions, base, &[], "")?)
                .body(EmptyBody)?,
        )
    }
}

#[derive(Deserialize)]
struct Pushers {
    pushers: Vec<Value>,
}

impl IncomingResponse for Pushers {
    type EndpointError = Error;

    fn try_from_http_response_inner(
        response: http::Response<&[u8]>,
    ) -> Result<Self, DeserializationError> {
        Ok(serde_json::from_slice(response.body())?)
    }
}

// The SDK clones requests to replay after token refresh, even with retry
// disabled. Consume the body once so a retry must reload the registration.
#[derive(Clone)]
struct Update(Arc<Mutex<Option<Value>>>);

impl Update {
    fn new(mut registration: Value, enabled: bool) -> Self {
        registration[ENABLED] = enabled.into();
        // Keep the same app's registration on other accounts.
        registration["append"] = true.into();
        Self(Arc::new(Mutex::new(Some(registration))))
    }
}

impl fmt::Debug for Update {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("UpdatePusher")
    }
}

metadata! {
    @for Update,
    method: POST,
    rate_limited: true,
    authentication: AccessToken,
    history: { 1.0 => "/_matrix/client/r0/pushers/set", 1.1 => "/_matrix/client/v3/pushers/set", }
}

impl OutgoingRequest for Update {
    type Body = BytesBody;
    type EndpointError = Error;
    type IncomingResponse = set_pusher::v3::Response;

    fn try_into_http_request_inner(
        self,
        base: &str,
        versions: Cow<'_, SupportedVersions>,
    ) -> Result<http::Request<Self::Body>, IntoHttpError> {
        let body = self.0.lock().unwrap().take().ok_or_else(|| {
            IntoHttpError::authentication(
                "Session refreshed. Check the push destination and try again.",
            )
        })?;
        Ok(
            http::Request::post(Self::make_endpoint_url(versions, base, &[], "")?)
                .header(http::header::CONTENT_TYPE, "application/json")
                .body(BytesBody(serde_json::to_vec(&body)?))?,
        )
    }
}

pub(super) struct Switches {
    pushers: Vec<Value>,
    supported: bool,
}

impl Switches {
    pub(super) async fn load(client: &Client) -> Result<Self> {
        let supported = client
            .unstable_features()
            .await?
            .contains(&FeatureFlag::from("org.matrix.msc3881"));
        let pushers = client.send(List).await?.pushers;
        Ok(Self { pushers, supported })
    }

    fn find(&self, device: &str) -> Result<Option<&Value>> {
        let mut matches = self
            .pushers
            .iter()
            .filter(|p| p[DEVICE] == device && p["kind"] == "http");
        let first = matches.next();
        ensure!(
            matches.next().is_none(),
            "This session has multiple push destinations. Change notifications on that device."
        );
        Ok(first)
    }

    // Identify the reviewed destination without passing a push key to JS.
    fn target(p: &Value) -> Option<String> {
        let ids = (p["app_id"].as_str()?, p["pushkey"].as_str()?);
        Some(hex::encode(Sha256::digest(serde_json::to_vec(&ids).ok()?)))
    }

    pub(super) async fn status(
        &self,
        client: &Client,
        device: &str,
    ) -> Result<(Option<bool>, Option<String>)> {
        if let Some(p) = self.find(device)? {
            return Ok((
                Some(p[ENABLED].as_bool().unwrap_or(true)),
                Self::target(p).filter(|_| self.supported),
            ));
        }
        let local = crate::desktop::device_enabled(client, device).await?;
        Ok((local, local.map(|_| "local".into())))
    }
}

pub(crate) async fn set(
    client: &Client,
    device: &str,
    target: &str,
    enabled: bool,
) -> Result<Option<crate::desktop::DeviceNotifications>> {
    const CHANGED: &str = "The push destination changed. Refresh sessions and try again.";
    ensure!(
        client.device_exists(device.into()).await?,
        "This session has signed out. Refresh sessions."
    );
    let switches = Switches::load(client).await?;
    let registration = switches.find(device)?;
    if target == "local" {
        ensure!(registration.is_none(), CHANGED);
        let change = crate::desktop::DeviceNotificationChange::Set(Some(enabled));
        return crate::desktop::set_device_enabled(client, device, change)
            .await
            .map(Some);
    }
    ensure!(
        switches.supported,
        "this server does not support remote push changes"
    );
    let p = registration
        .filter(|p| Switches::target(p).as_deref() == Some(target))
        .context(CHANGED)?;
    // A replay after backoff could recreate a registration that was removed.
    client
        .send(Update::new(p.clone(), enabled))
        .with_request_config(client.request_config().disable_retry())
        .await?;
    Ok(None)
}

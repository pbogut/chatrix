use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, reqwest,
    ruma::{ClientSecret, OwnedClientSecret, OwnedSessionId, api::client::uiaa, uint},
};
use serde_json::{Value, json};

use crate::config::ServerConfig;
use matrix_sdk::ruma::events::identity_server::IdentityServerEventContent;

pub(super) async fn identity_server(
    client: &Client,
    deployment: Option<&ServerConfig>,
) -> Result<Option<String>> {
    let preference = client
        .account()
        .account_data::<IdentityServerEventContent>()
        .await?
        .map(|raw| raw.deserialize())
        .transpose()?
        .map(|content| content.base_url)
        .unwrap_or_default();
    if !preference.is_undefined() {
        return Ok(preference.into_option());
    }
    Ok(default_identity_server(client, deployment).await)
}

pub(super) async fn default_identity_server(
    client: &Client,
    deployment: Option<&ServerConfig>,
) -> Option<String> {
    client.cached_identity_server().await.or_else(|| {
        deployment
            .and_then(|cfg| cfg.identity_for(client.homeserver().as_str()))
            .map(str::to_owned)
    })
}

pub(super) async fn save_identity_server(
    client: &Client,
    expected: Option<&str>,
    next: Option<&str>,
    deployment: Option<&ServerConfig>,
) -> Result<()> {
    use matrix_sdk::ruma::serde::Raw;
    let account = client.account();
    let mut content: serde_json::Map<String, Value> = account
        .fetch_account_data("m.identity_server".into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default();
    let current = current_identity_server(client, deployment, content.get("base_url")).await;
    ensure!(
        current.as_deref() == expected,
        "the identity server changed; review the current server"
    );
    content.insert("base_url".into(), json!(next));
    account
        .set_account_data_raw(
            "m.identity_server".into(),
            Raw::new(&content)?.cast_unchecked(),
        )
        .await?;
    Ok(())
}

async fn current_identity_server(
    client: &Client,
    deployment: Option<&ServerConfig>,
    value: Option<&Value>,
) -> Option<String> {
    match value {
        Some(value) => value.as_str().map(str::to_owned),
        None => default_identity_server(client, deployment).await,
    }
}

pub(super) async fn fetch_identity_server(
    client: &Client,
    deployment: Option<&ServerConfig>,
) -> Result<Option<String>> {
    let preference: Option<Value> = client
        .account()
        .fetch_account_data("m.identity_server".into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()?;
    Ok(current_identity_server(
        client,
        deployment,
        preference.as_ref().and_then(|p| p.get("base_url")),
    )
    .await)
}

pub enum IdentifierEdit {
    List,
    Request {
        address: String,
        country: Option<String>,
    },
    Confirm {
        address: String,
        password: String,
        code: String,
    },
    Remove(String),
    Cancel,
}

pub enum PasswordReset {
    Pending,
    Request {
        server: String,
        address: String,
    },
    Finish {
        password: String,
        code: String,
        logout_devices: bool,
    },
    Cancel,
}

pub(super) struct PendingValidation {
    pub address: String,
    secret: OwnedClientSecret,
    sid: OwnedSessionId,
    submit_url: Option<String>,
}

// Element accepts dot-separated ASCII atoms and domain labels. A link
// detector can reject short domains or match only a part of the input.
fn valid_account_email(address: &str) -> bool {
    let Some((local, domain)) = address.split_once('@') else {
        return false;
    };
    local.split('.').all(|atom| {
        !atom.is_empty()
            && atom.bytes().all(|b| b.is_ascii_alphanumeric() || b"!#$%&'*+/=?^_`{|}~-".contains(&b))
    }) && domain.contains('.')
        && domain.split('.').all(|label| {
            !label.is_empty()
                && !label.starts_with('-')
                && !label.ends_with('-')
                && label.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
        })
}

impl PendingValidation {
    pub(super) async fn request(
        client: &Client,
        address: &str,
        country: Option<&str>,
    ) -> Result<Self> {
        let address = if country.is_some() { address.trim() } else { address };
        ensure!(!address.is_empty(), "enter the address or number to verify");
        let secret = ClientSecret::new();
        let account = client.account();
        let (sid, submit_url) = if let Some(country) = country {
            let country = country.trim().to_ascii_uppercase();
            ensure!(
                country.len() == 2 && country.bytes().all(|b| b.is_ascii_uppercase()),
                "enter a two-letter country code"
            );
            let response = account
                .request_3pid_msisdn_token(&secret, &country, address, uint!(1))
                .await?;
            (response.sid, response.submit_url)
        } else {
            ensure!(valid_account_email(address), "enter a valid email address");
            let response = account
                .request_3pid_email_token(&secret, address, uint!(1))
                .await?;
            (response.sid, response.submit_url)
        };
        Ok(Self {
            address: address.into(),
            secret,
            sid,
            submit_url,
        })
    }

    pub(super) fn details(&self) -> Value {
        json!({"address":self.address, "needsCode":self.submit_url.is_some()})
    }

    pub(super) async fn request_reset(server: &str, address: &str) -> Result<(Client, Self)> {
        use matrix_sdk::ruma::api::client::account::request_password_change_token_via_email::v3::Request;
        let address = address.trim();
        ensure!(
            !address.is_empty(),
            "enter the email address on your account"
        );
        let client = Client::builder()
            .server_name_or_homeserver_url(server)
            .build()
            .await?;
        let secret = ClientSecret::new();
        let response = client
            .send(Request::new(secret.clone(), address.into(), uint!(1)))
            .await?;
        Ok((
            client,
            Self {
                address: address.into(),
                secret,
                sid: response.sid,
                submit_url: response.submit_url,
            },
        ))
    }

    pub(super) async fn reset_password(
        &mut self,
        client: &Client,
        password: String,
        code: &str,
        logout_devices: bool,
    ) -> Result<()> {
        use matrix_sdk::ruma::api::client::account::change_password::v3::Request;
        ensure!(!password.is_empty(), "enter a new password");
        self.submit_code(client, code).await?;
        let mut request = Request::new(password);
        request.logout_devices = logout_devices;
        request.auth = Some(serde_json::from_value(
            json!({"type":"m.login.email.identity",
            "threepid_creds":{"sid":self.sid, "client_secret":self.secret}}),
        )?);
        if let Err(error) = client.send(request).await {
            ensure!(
                error.as_uiaa_response().is_none(),
                "verify the link in your email first"
            );
            return Err(error.into());
        }
        Ok(())
    }

    async fn submit_code(&mut self, client: &Client, code: &str) -> Result<()> {
        if let Some(endpoint) = &self.submit_url {
            ensure!(!code.trim().is_empty(), "enter the verification code");
            let url = reqwest::Url::parse(endpoint)?;
            ensure!(
                url.scheme() == "https"
                    || (url.scheme() == "http" && url.origin() == client.homeserver().origin()),
                "insecure verification service"
            );
            // This request goes to the verification service. Never attach the Matrix access token.
            let body = json!({"client_secret":self.secret, "sid":self.sid, "token":code.trim()});
            let response = reqwest::Client::builder()
                .redirect(reqwest::redirect::Policy::none())
                .timeout(std::time::Duration::from_secs(30))
                .build()?
                .post(url)
                .header("Content-Type", "application/json")
                .body(body.to_string())
                .send()
                .await?
                .error_for_status()?;
            ensure!(
                serde_json::from_slice::<Value>(&response.bytes().await?)?["success"] == true,
                "verification code rejected"
            );
            self.submit_url = None;
        }
        Ok(())
    }

    pub(super) async fn confirm(
        &mut self,
        client: &Client,
        code: &str,
        password: String,
    ) -> Result<()> {
        self.submit_code(client, code).await?;
        let account = client.account();
        if let Err(error) = account.add_3pid(&self.secret, &self.sid, None).await {
            let Some(info) = error.as_uiaa_response() else {
                return Err(error.into());
            };
            ensure!(
                info.flows.iter().any(|f| f
                    .stages
                    .iter()
                    .all(|s| s == &uiaa::AuthType::Password || info.completed.contains(s))),
                "this homeserver requires another authentication method"
            );
            ensure!(
                !password.is_empty(),
                "enter your current password to confirm this address"
            );
            let user = client.user_id().context("signed out")?;
            let mut auth = uiaa::Password::new(
                uiaa::UserIdentifier::Matrix(uiaa::MatrixUserIdentifier::new(user.to_string())),
                password,
            );
            auth.session.clone_from(&info.session);
            account
                .add_3pid(
                    &self.secret,
                    &self.sid,
                    Some(uiaa::AuthData::Password(auth)),
                )
                .await?;
        }
        Ok(())
    }
}

#[test]
fn account_email_checks_the_whole_address() {
    for address in ["a+b@host.test", "ivy.lee@my-garden.c", "A@b.1a"] {
        assert!(valid_account_email(address), "{address}");
    }
    for address in ["a..b@host.test", "a@localhost", "a@-b.c", "a@b.c-", "a@b.c extra", "a@b@c.d", " a@b.c "] {
        assert!(!valid_account_email(address), "{address}");
    }
}

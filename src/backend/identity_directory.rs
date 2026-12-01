use std::{collections::BTreeMap, time::Duration};

use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{ClientSecret, OwnedClientSecret, OwnedSessionId, serde::Raw, thirdparty::Medium},
};
use reqwest::{RequestBuilder, StatusCode, Url};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

#[derive(Deserialize)]
struct Policy {
    version: String,
    #[serde(flatten)]
    languages: BTreeMap<String, Translation>,
}

#[derive(Deserialize)]
struct Translation {
    name: String,
    url: String,
}

#[derive(Clone, Deserialize, Serialize, PartialEq)]
struct Term {
    name: String,
    version: String,
    url: String,
}

#[derive(Clone, Deserialize, Serialize, PartialEq)]
pub struct DirectoryReview {
    pub url: String,
    terms: Vec<Term>,
}

#[derive(Clone, Deserialize, Serialize)]
pub struct EmailInvitation {
    address: String,
    directory: DirectoryReview,
    connect: bool,
}

impl EmailInvitation {
    async fn destination(
        room: &matrix_sdk::Room,
        deployment: &crate::config::Deployment,
    ) -> Result<(String, bool)> {
        ensure!(
            deployment.setting_defaults.third_party_id != Some(false),
            "email invitations disabled by deployment"
        );
        let (_, powers) = super::roles::read_levels(room).await?;
        ensure!(
            powers.user_can_invite(room.own_user_id()),
            "your role cannot invite people to this room"
        );
        let config = deployment.default_server_config.as_ref();
        let client = room.client();
        let current = super::third_party_ids::fetch_identity_server(&client, config).await?;
        let (url, connect) = match current {
            Some(url) => (url, false),
            None => (super::third_party_ids::default_identity_server(&client, config).await
                .context("connect an identity server in Security & Privacy > Discovery to invite by email")?, true),
        };
        Ok((Directory::new(&url)?.url, connect))
    }

    pub(super) async fn review(
        address: String,
        room: &matrix_sdk::Room,
        deployment: &crate::config::Deployment,
    ) -> Result<Self> {
        let (url, connect) = Self::destination(room, deployment).await?;
        let directory = review(&url).await?;
        Ok(Self {
            address,
            directory,
            connect,
        })
    }

    pub(super) async fn send(
        self,
        room: &matrix_sdk::Room,
        deployment: &crate::config::Deployment,
    ) -> Result<()> {
        use matrix_sdk::ruma::api::client::membership::Invite3pidInit;
        let (url, connect) = Self::destination(room, deployment).await?;
        ensure!(
            url == self.directory.url && (!connect || self.connect),
            "the identity server changed; review the invitation again"
        );
        let client = room.client();
        let token = authorize(&client, &self.directory).await?;
        if connect {
            super::third_party_ids::save_identity_server(
                &client,
                None,
                Some(&url),
                deployment.default_server_config.as_ref(),
            )
            .await?;
        }
        room.invite_user_by_3pid(
            Invite3pidInit {
                id_server: url.trim_start_matches("https://").to_owned(),
                id_access_token: token,
                medium: Medium::Email,
                address: self.address,
            }
            .into(),
        )
        .await?;
        Ok(())
    }
}

pub(super) struct SharingRequest {
    directory: Directory,
    review: DirectoryReview,
    medium: Medium,
    address: String,
    token: String,
    sid: OwnedSessionId,
    secret: OwnedClientSecret,
    submit_url: Option<Url>,
    needs_code: bool,
}

async fn check_address(client: &Client, medium: &Medium, address: &str) -> Result<()> {
    ensure!(
        client
            .account()
            .get_3pids()
            .await?
            .threepids
            .iter()
            .any(|id| id.medium == *medium && id.address == address),
        "this contact detail is no longer on your account"
    );
    Ok(())
}

impl SharingRequest {
    pub(super) async fn start(
        client: &Client,
        current: &str,
        review: DirectoryReview,
        medium: Medium,
        address: String,
        country: &str,
    ) -> Result<Self> {
        let directory = Directory::new(current)?;
        ensure!(
            directory.url == review.url,
            "the current identity server changed"
        );
        check_address(client, &medium, &address).await?;
        let secret = ClientSecret::new();
        let mut body = json!({"client_secret":secret,"send_attempt":1});
        let needs_code = match medium {
            Medium::Email => {
                body["email"] = json!(address);
                false
            }
            Medium::Msisdn => {
                let country = country.trim().to_ascii_uppercase();
                ensure!(
                    country.len() == 2 && country.bytes().all(|b| b.is_ascii_uppercase()),
                    "enter a two-letter country code"
                );
                body["country"] = json!(country);
                body["phone_number"] = json!(format!("+{}", address.trim_start_matches('+')));
                true
            }
            _ => anyhow::bail!("unsupported address type"),
        };
        let token = authorize(client, &review).await?;
        let url = directory.endpoint(&format!("/validate/{medium}/requestToken"));
        let response = read_json(directory.http.post(url).bearer_auth(&token).json(&body)).await?;
        let sid = serde_json::from_value(response["sid"].clone())
            .context("directory did not return a verification session")?;
        let submit_url = response["submit_url"]
            .as_str()
            .map(Url::parse)
            .transpose()?;
        ensure!(
            submit_url.as_ref().is_none_or(|url| url.scheme() == "https"
                && url.username().is_empty()
                && url.password().is_none()),
            "insecure verification service"
        );
        Ok(Self {
            directory,
            review,
            medium,
            address,
            token,
            sid,
            secret,
            submit_url,
            needs_code,
        })
    }

    pub(super) async fn publish(
        &mut self,
        client: &Client,
        current: &str,
        medium: &Medium,
        address: &str,
        code: &str,
    ) -> Result<()> {
        use matrix_sdk::ruma::api::client::account::{IdentityServerInfo, bind_3pid::v3::Request};
        ensure!(
            Directory::new(current)?.url == self.review.url
                && &self.medium == medium
                && self.address == address,
            "the directory or address changed; request verification again"
        );
        check_address(client, medium, address).await?;
        ensure!(
            self.directory.review().await? == self.review,
            "directory terms changed; check address sharing again"
        );
        if self.needs_code {
            ensure!(!code.trim().is_empty(), "enter the verification code");
            let request = if let Some(url) = &self.submit_url {
                self.directory.http.post(url.clone())
            } else {
                self.directory
                    .http
                    .post(self.directory.endpoint("/validate/msisdn/submitToken"))
                    .bearer_auth(&self.token)
            };
            let result = read_json(
                request
                    .json(&json!({"sid":self.sid,"client_secret":self.secret,"token":code.trim()})),
            )
            .await?;
            ensure!(result["success"] == true, "verification code rejected");
            self.needs_code = false;
        }
        let server = self.directory.url.trim_start_matches("https://").to_owned();
        let result = client
            .send(Request::new(
                self.secret.clone(),
                IdentityServerInfo::new(server, self.token.clone()),
                self.sid.clone(),
            ))
            .await;
        if medium == &Medium::Email
            && let Err(error) = &result
            && matches!(
                error.client_api_error_kind(),
                Some(matrix_sdk::ruma::api::error::ErrorKind::ThreepidAuthFailed)
            )
        {
            anyhow::bail!("email not verified yet. Follow the link and try again");
        }
        result?;
        Ok(())
    }
}

struct Directory {
    url: String,
    http: reqwest::Client,
}

impl Directory {
    fn new(address: &str) -> Result<Self> {
        let address = address.trim();
        let url = if address.contains("://") {
            Url::parse(address)
        } else {
            Url::parse(&format!("https://{address}"))
        }?;
        ensure!(
            url.scheme() == "https"
                && url.has_host()
                && url.username().is_empty()
                && url.password().is_none()
                && url.fragment().is_none()
                && url.query().is_none(),
            "enter an HTTPS identity server address without credentials, a query or a fragment"
        );
        Ok(Self {
            url: url.as_str().trim_end_matches('/').to_owned(),
            http: reqwest::Client::builder()
                .https_only(true)
                .redirect(reqwest::redirect::Policy::none())
                .timeout(Duration::from_secs(15))
                .build()?,
        })
    }

    fn endpoint(&self, path: &str) -> String {
        format!("{}/_matrix/identity/v2{path}", self.url)
    }

    async fn review(&self) -> Result<DirectoryReview> {
        read_json(self.http.get(self.endpoint(""))).await?;
        let response = self.http.get(self.endpoint("/terms")).send().await?;
        let mut terms = Vec::new();
        if response.status() != StatusCode::NOT_FOUND {
            let content = response_json(response).await?;
            let policies: BTreeMap<String, Policy> =
                serde_json::from_value(content["policies"].clone())
                    .context("invalid identity server policies")?;
            for policy in policies.into_values() {
                let translation = policy
                    .languages
                    .get("en")
                    .or_else(|| policy.languages.values().next())
                    .context("identity server policy has no translation")?;
                let url = Url::parse(&translation.url)?;
                ensure!(
                    url.scheme() == "https" && !translation.name.trim().is_empty(),
                    "invalid identity server policy link"
                );
                terms.push(Term {
                    name: translation.name.clone(),
                    version: policy.version,
                    url: translation.url.clone(),
                });
            }
        }
        Ok(DirectoryReview {
            url: self.url.clone(),
            terms,
        })
    }
}

async fn response_json(mut response: reqwest::Response) -> Result<Value> {
    ensure!(
        response.status().is_success(),
        "Identity server returned {}",
        response.status()
    );
    let mut bytes = Vec::new();
    while let Some(chunk) = response.chunk().await? {
        ensure!(
            bytes.len() + chunk.len() <= 1024 * 1024,
            "identity server response is too large"
        );
        bytes.extend_from_slice(&chunk);
    }
    Ok(serde_json::from_slice(&bytes)?)
}

async fn read_json(request: RequestBuilder) -> Result<Value> {
    response_json(request.send().await?).await
}

pub(super) async fn review(address: &str) -> Result<DirectoryReview> {
    Directory::new(address)?.review().await
}

pub(super) async fn unshare(
    client: &Client,
    current: &str,
    expected: &str,
    medium: matrix_sdk::ruma::thirdparty::Medium,
    address: String,
) -> Result<()> {
    use matrix_sdk::ruma::api::client::account::{
        ThirdPartyIdRemovalStatus, unbind_3pid::v3::Request,
    };
    ensure!(current == expected, "the current identity server changed");
    let directory = Directory::new(current)?;
    let mut request = Request::new(medium, address);
    request.id_server = Some(directory.url.trim_start_matches("https://").to_owned());
    ensure!(
        client.send(request).await?.id_server_unbind_result == ThirdPartyIdRemovalStatus::Success,
        "the directory did not confirm removal; this address may still be shared"
    );
    Ok(())
}

/// The review and policy links contain no credentials. Authenticate only
/// after confirmation, and keep both OpenID and directory tokens in Rust.
pub(super) async fn authorize(client: &Client, reviewed: &DirectoryReview) -> Result<String> {
    let directory = Directory::new(&reviewed.url)?;
    ensure!(
        &directory.review().await? == reviewed,
        "identity server terms changed; check the server again"
    );
    let openid = client.account().request_openid_token().await?;
    let registration = read_json(directory.http.post(directory.endpoint("/account/register"))
        .json(&json!({"access_token":openid.access_token, "token_type":openid.token_type,
            "matrix_server_name":openid.matrix_server_name, "expires_in":openid.expires_in.as_secs()}))).await?;
    let token = registration["token"]
        .as_str()
        .or_else(|| registration["access_token"].as_str())
        .filter(|s| !s.is_empty())
        .context("identity server did not issue a token")?;
    let urls: Vec<&str> = reviewed
        .terms
        .iter()
        .map(|term| term.url.as_str())
        .collect();
    if !urls.is_empty() {
        read_json(
            directory
                .http
                .post(directory.endpoint("/terms"))
                .bearer_auth(token)
                .json(&json!({"user_accepts":urls})),
        )
        .await?;
    }
    let account = read_json(
        directory
            .http
            .get(directory.endpoint("/account"))
            .bearer_auth(token),
    )
    .await?;
    ensure!(
        account["user_id"].as_str() == client.user_id().map(|id| id.as_str()),
        "identity server returned a different Matrix account"
    );
    if !urls.is_empty() {
        let account = client.account();
        let mut content: Map<String, Value> = account
            .fetch_account_data("m.accepted_terms".into())
            .await?
            .map(|raw| raw.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        let agreed = content
            .entry("accepted")
            .or_insert_with(|| json!([]))
            .as_array_mut()
            .context("invalid accepted policies in account data")?;
        for url in urls {
            if !agreed.iter().any(|v| v.as_str() == Some(url)) {
                agreed.push(url.into());
            }
        }
        account
            .set_account_data_raw(
                "m.accepted_terms".into(),
                Raw::new(&content)?.cast_unchecked(),
            )
            .await?;
    }
    Ok(token.to_owned())
}

pub(super) async fn sharing_status(
    client: &Client,
    current: &str,
    reviewed: &DirectoryReview,
) -> Result<Value> {
    use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
    use sha2::{Digest, Sha256};
    let directory = Directory::new(current)?;
    ensure!(
        directory.url == reviewed.url,
        "the current identity server changed"
    );
    let ids = client.account().get_3pids().await?.threepids;
    if ids.is_empty() {
        return Ok(json!([]));
    }
    let token = authorize(client, reviewed).await?;
    let details = read_json(
        directory
            .http
            .get(directory.endpoint("/hash_details"))
            .bearer_auth(&token),
    )
    .await?;
    let pepper = details["lookup_pepper"]
        .as_str()
        .filter(|p| !p.is_empty())
        .context("directory did not provide a lookup pepper")?;
    ensure!(
        details["algorithms"]
            .as_array()
            .is_some_and(|a| a.iter().any(|s| s == "sha256")),
        "this directory does not support hashed address lookups"
    );
    let hashes: Vec<_> = ids
        .iter()
        .map(|id| {
            let input = format!("{} {} {pepper}", id.address.to_lowercase(), id.medium);
            URL_SAFE_NO_PAD.encode(Sha256::digest(input))
        })
        .collect();
    let lookup = read_json(
        directory
            .http
            .post(directory.endpoint("/lookup"))
            .bearer_auth(&token)
            .json(&json!({"algorithm":"sha256", "pepper":pepper, "addresses":hashes})),
    )
    .await?;
    let mappings = lookup["mappings"]
        .as_object()
        .context("invalid address lookup response")?;
    let user = client.user_id().context("signed out")?.as_str();
    Ok(ids.iter().zip(hashes).map(|(id, hash)| json!({
        "medium":id.medium, "address":id.address, "shared":mappings.get(&hash).and_then(Value::as_str) == Some(user)
    })).collect())
}

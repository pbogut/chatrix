use std::{collections::BTreeMap, time::Duration};

use anyhow::{Context, Result, ensure};
use matrix_sdk::{Client, ruma::serde::Raw};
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

#[derive(Deserialize, Serialize, PartialEq)]
struct Term {
    name: String,
    version: String,
    url: String,
}

#[derive(Deserialize, Serialize, PartialEq)]
pub struct DirectoryReview {
    pub url: String,
    terms: Vec<Term>,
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

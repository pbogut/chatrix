use std::collections::BTreeMap;

use anyhow::{Context, Result, ensure};
use matrix_sdk::{Client, ruma::serde::Raw};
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

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
pub struct Term {
    pub name: String,
    pub version: String,
    pub url: String,
}

/// Prefer a translation the account already accepted, then English, then the
/// first available translation. The URL identifies the agreement in Matrix.
pub(super) fn policies(content: &Value, accepted: &[Value]) -> Result<Vec<Term>> {
    let policies: BTreeMap<String, Policy> =
        serde_json::from_value(content["policies"].clone()).context("invalid service policies")?;
    policies
        .into_values()
        .map(|policy| {
            let text = policy
                .languages
                .values()
                .find(|t| accepted.iter().any(|a| a.as_str() == Some(&t.url)))
                .or_else(|| policy.languages.get("en"))
                .or_else(|| policy.languages.values().next())
                .context("service policy has no translation")?;
            let url = reqwest::Url::parse(&text.url)?;
            ensure!(
                url.scheme() == "https" && !text.name.trim().is_empty(),
                "invalid service policy link"
            );
            Ok(Term {
                name: text.name.clone(),
                version: policy.version,
                url: text.url.clone(),
            })
        })
        .collect()
}

pub(super) async fn account_terms(client: &Client) -> Result<Map<String, Value>> {
    Ok(client
        .account()
        .fetch_account_data("m.accepted_terms".into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default())
}

pub(super) async fn record(client: &Client, terms: &[Term]) -> Result<()> {
    if terms.is_empty() {
        return Ok(());
    }
    let mut content = account_terms(client).await?;
    let agreed = content
        .entry("accepted")
        .or_insert_with(|| json!([]))
        .as_array_mut()
        .context("invalid accepted policies in account data")?;
    let before = agreed.len();
    for term in terms {
        if !agreed.iter().any(|v| v.as_str() == Some(&term.url)) {
            agreed.push(term.url.clone().into());
        }
    }
    if before != agreed.len() {
        client
            .account()
            .set_account_data_raw(
                "m.accepted_terms".into(),
                Raw::new(&content)?.cast_unchecked(),
            )
            .await?;
    }
    Ok(())
}

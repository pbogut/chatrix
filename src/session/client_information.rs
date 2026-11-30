use anyhow::{Context, Result};
use matrix_sdk::{Client, ruma::serde::Raw};
use serde_json::{Map, Value};

pub(crate) fn event_type(device: &str) -> String {
    format!("io.element.matrix_client_information.{device}")
}

/// Reconcile this session's own record. A native client has no application URL.
pub(crate) async fn update(client: &Client) -> Result<()> {
    let account = client.account();
    let enabled = account
        .account_data_raw(crate::preferences::EVENT.into())
        .await?
        .and_then(|raw| {
            raw.get_field::<bool>("deviceClientInformationOptIn")
                .ok()
                .flatten()
        })
        .unwrap_or(false);
    let kind = event_type(client.device_id().context("signed out")?.as_str());
    let current: Map<String, Value> = account
        .account_data_raw(kind.as_str().into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default();
    let version = env!("CARGO_PKG_VERSION");
    let matches = if enabled {
        current.get("name").and_then(Value::as_str) == Some("Chatrix")
            && current.get("version").and_then(Value::as_str) == Some(version)
            && !current.contains_key("url")
    } else {
        ["name", "version", "url"]
            .iter()
            .all(|key| !current.contains_key(*key))
    };
    if matches {
        return Ok(());
    }
    let mut next: Map<String, Value> = account
        .fetch_account_data(kind.as_str().into())
        .await?
        .map(|raw| raw.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default();
    next.remove("url");
    if enabled {
        next.insert("name".into(), "Chatrix".into());
        next.insert("version".into(), version.into());
    } else {
        next.remove("name");
        next.remove("version");
    }
    account
        .set_account_data_raw(kind.as_str().into(), Raw::new(&next)?.cast_unchecked())
        .await?;
    Ok(())
}

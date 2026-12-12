use crate::preferences::{AccountPreferences, save_settings, server_settings};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{OwnedServerName, ServerName, api::client::directory::get_public_rooms_filtered},
};
use serde_json::{Value, json};
use std::collections::BTreeSet;

use super::State;

impl State {
    pub(crate) fn directory_servers(&self) -> Value {
        let home = self.user.split_once(':').map_or("", |(_, domain)| domain);
        let configured: BTreeSet<_> = self
            .configured_directories
            .iter()
            .map(String::as_str)
            .filter(|s| *s != home)
            .collect();
        let personal: BTreeSet<_> = self
            .preferences
            .directory_servers
            .as_deref().unwrap_or_default()
            .iter()
            .map(String::as_str)
            .filter(|s| *s != home && !configured.contains(s))
            .collect();
        let saved = self.selection.directory_server.as_str();
        let selected = if configured.contains(saved) || personal.contains(saved) {
            saved
        } else {
            home
        };
        json!({"home":home,"selected":selected,"configured":configured,"personal":personal})
    }
}

fn check_personal(client: &Client, configured: &[String], server: &ServerName) -> Result<()> {
    let home = client.user_id().context("sign in first")?.server_name();
    ensure!(
        server != home && !configured.iter().any(|s| s == server.as_str()),
        "this directory belongs to the homeserver or deployment"
    );
    Ok(())
}

async fn probe_directory(client: &Client, server: &ServerName) -> Result<()> {
    let mut probe = get_public_rooms_filtered::v3::Request::new();
    probe.server = Some(server.to_owned());
    probe.limit = Some(1u32.into());
    let response = client
        .send(probe)
        .with_request_config(client.request_config().disable_retry())
        .await;
    if let Err(error) = response {
        if error.as_client_api_error().is_some_and(|e| e.status_code.as_u16() == 403) {
            anyhow::bail!("Permission denied to view the public room directory on {server}");
        }
        return Err(error).with_context(|| format!("Directory unavailable on {server}"));
    }
    Ok(())
}

pub(super) async fn replace_servers(
    client: &Client,
    configured: &[String],
    value: &str,
) -> Result<AccountPreferences> {
    let key = "room_directory_servers";
    let mut settings = server_settings(client).await?;
    if value.is_empty() {
        settings.remove(key);
    } else {
        let servers: Vec<OwnedServerName> = serde_json::from_str(value)
            .context("enter an array of Matrix server names")?;
        let existing: BTreeSet<_> = settings.get(key).and_then(Value::as_array)
            .into_iter().flatten().filter_map(Value::as_str).collect();
        let mut added = Vec::new();
        let mut seen = BTreeSet::new();
        for server in &servers {
            ensure!(seen.insert(server), "enter distinct server names");
            // An existing directory may be offline or now supplied by the deployment.
            if !existing.contains(server.as_str()) {
                check_personal(client, configured, server)?;
                added.push(server);
            }
        }
        if !added.is_empty() {
            for server in added {
                probe_directory(client, server).await?;
            }
            settings = server_settings(client).await?;
        }
        settings.insert(key.into(), json!(servers));
    }
    save_settings(client, &settings).await?;
    Ok(AccountPreferences::from_content(&settings))
}

pub(super) async fn change_server(
    client: &Client,
    configured: &[String],
    server: &ServerName,
    add: bool,
) -> Result<AccountPreferences> {
    check_personal(client, configured, server)?;
    if add {
        probe_directory(client, server).await?;
    }
    let mut settings = server_settings(client).await?;
    let list = settings
        .entry("room_directory_servers")
        .or_insert_with(|| json!([]))
        .as_array_mut()
        .context("invalid directory server list")?;
    list.retain(|entry| entry.as_str() != Some(server.as_str()));
    if add {
        list.push(json!(server));
    }
    save_settings(client, &settings).await?;
    Ok(AccountPreferences::from_content(&settings))
}

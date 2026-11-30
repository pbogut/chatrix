use crate::preferences::{AccountPreferences, save_settings, server_settings};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{ServerName, api::client::directory::get_public_rooms_filtered},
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

pub(super) async fn change_server(
    client: &Client,
    configured: &[String],
    server: &ServerName,
    add: bool,
) -> Result<AccountPreferences> {
    let home = client.user_id().context("sign in first")?.server_name();
    ensure!(
        server != home && !configured.iter().any(|s| s == server.as_str()),
        "this directory belongs to the homeserver or deployment"
    );
    if add {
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

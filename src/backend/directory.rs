use crate::preferences::{AccountPreferences, save_settings, server_settings};
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{OwnedServerName, ServerName, api::client::directory::get_public_rooms_filtered,
        directory::{RoomNetwork, RoomTypeFilter}},
};
use serde_json::{Value, json};
use std::collections::BTreeSet;

use super::{Backend, State};

pub enum Lookup {
    People(Option<String>),
    RoomAddress(String),
    PublishedAddress { room: String, address: String },
    HasLocalAddress(String),
    KnockSupport,
    Networks,
    Rooms {
        query: String,
        next: String,
        instance: Option<String>,
        server: Option<OwnedServerName>,
        kind: Option<RoomTypeFilter>,
    },
}

impl Backend {
    pub async fn lookup(&self, session: String, request: Lookup) -> Result<Value> {
        let (reply, result) = tokio::sync::oneshot::channel();
        self.tx.send(super::Event::Lookup { session, request, reply })
            .map_err(|_| anyhow::anyhow!("Matrix worker stopped"))?;
        result.await?
    }
}

impl Lookup {
    pub(super) async fn run(self, backend: &Backend, client: &Client, session: &str) -> Result<Value> {
        let active = || backend.media.session_id().as_deref() == Some(session);
        ensure!(active(), "session changed");
        match self {
            Self::People(query) => super::people::lookup(backend, client, session, query).await,
            Self::KnockSupport => {
                if !backend.ask_to_join_enabled || backend.state.read().unwrap().guest {
                    return Ok(json!(false));
                }
                use matrix_sdk::ruma::api::client::discovery::get_capabilities::v3::Request;
                let response = client.send(Request::new())
                    .with_request_config(client.request_config().disable_retry()).await?;
                ensure!(active(), "session changed");
                Ok(json!(super::room_creation::knock_version(&response.capabilities.room_versions).is_some()))
            }
            Self::RoomAddress(localpart) => {
                let server = client.user_id().context("sign in first")?.server_name();
                let alias = super::room_creation::local_address(&localpart, server)?;
                let available = client.is_room_alias_available(&alias).await
                    .context("Could not check the room address. Try again.")?;
                ensure!(active(), "session changed");
                ensure!(available, super::room_creation::ADDRESS_TAKEN);
                Ok(Value::Null)
            }
            Self::PublishedAddress { room, address } => {
                let room = matrix_sdk::ruma::RoomId::parse(room)?;
                let alias = super::aliases::published_address(&address)?;
                super::aliases::check_target(client, &room, &alias).await?;
                ensure!(active(), "session changed");
                Ok(Value::Null)
            }
            Self::HasLocalAddress(room) => {
                use matrix_sdk::ruma::api::client::room::aliases;
                let request = aliases::v3::Request::new(matrix_sdk::ruma::RoomId::parse(room)?);
                let response = client.send(request).with_request_config(client.request_config().disable_retry()).await?;
                ensure!(active(), "session changed");
                Ok(json!(!response.aliases.is_empty()))
            }
            Self::Networks => {
                use matrix_sdk::ruma::api::client::thirdparty::get_protocols;
                let response = client.send(get_protocols::v3::Request::new())
                    .with_request_config(client.request_config().disable_retry()).await?;
                ensure!(active(), "session changed");
                let networks: Vec<_> = response.protocols.into_values()
                    .flat_map(|protocol| protocol.instances)
                    .filter_map(|instance| Some(json!({"id":instance.instance_id?, "name":instance.desc})))
                    .collect();
                Ok(json!(networks))
            }
            Self::Rooms { query, next, instance, server, kind } => {
                let mut request = get_public_rooms_filtered::v3::Request::new();
                let home = client.user_id().context("sign in first")?.server_name();
                request.server = server.filter(|s| s.as_str() != home.as_str());
                if let Some(id) = instance {
                    ensure!(request.server.is_none(), "choose a network on your homeserver");
                    request.room_network = RoomNetwork::ThirdParty(id);
                }
                request.filter.generic_search_term = Some(query.trim().to_owned()).filter(|s| !s.is_empty());
                request.filter.room_types.extend(kind.clone());
                request.since = Some(next).filter(|s| !s.is_empty());
                request.limit = Some(30u32.into());
                let page = client.send(request).with_request_config(client.request_config().disable_retry()).await?;
                ensure!(active(), "session changed");
                // Older servers can ignore room_types. Preserve their pagination token.
                let rooms: Vec<_> = page.chunk.into_iter().filter(|r| {
                    kind.as_ref().is_none_or(|k| k.as_str() == r.room_type.as_ref().map(|t| t.as_str()))
                }).map(|r| json!({
                    "id":r.room_id,"name":r.name,"alias":r.canonical_alias,"topic":r.topic,
                    "members":r.num_joined_members,"avatar":backend.media.avatar(r.avatar_url),
                    "joinRule":r.join_rule.as_str(),"roomType":r.room_type,"worldReadable":r.world_readable,
                })).collect();
                ensure!(active(), "session changed");
                Ok(json!({"rooms":rooms,"next":page.next_batch}))
            }
        }
    }
}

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

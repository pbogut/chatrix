use anyhow::{Context, Result, bail, ensure};
use matrix_sdk::{
    Room, RoomState,
    ruma::{
        OwnedRoomAliasId, RoomAliasId,
        api::{
            client::{room::aliases, state::get_state_event_for_key},
            error::ErrorKind,
        },
        events::{StateEventType, room::canonical_alias::RoomCanonicalAliasEventContent},
    },
};
use serde_json::{Value, json};

async fn published(room: &Room) -> Result<RoomCanonicalAliasEventContent> {
    let request = get_state_event_for_key::v3::Request::new(
        room.room_id().to_owned(),
        StateEventType::RoomCanonicalAlias,
        String::new(),
    );
    match room.client().send(request).await {
        Ok(response) => Ok(response.into_content().deserialize_as_unchecked()?),
        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => {
            Ok(RoomCanonicalAliasEventContent::new())
        }
        Err(e) => Err(e.into()),
    }
}

fn parse_alias(room: &Room, input: &str) -> Result<OwnedRoomAliasId> {
    let localpart = input.trim().trim_start_matches('#');
    ensure!(!localpart.is_empty(), "enter a room address");
    let full = if localpart.contains(':') {
        format!("#{localpart}")
    } else {
        format!("#{localpart}:{}", room.own_user_id().server_name())
    };
    Ok(RoomAliasId::parse(full)?)
}

pub(super) async fn addresses(room: &Room, action: &str, input: &str) -> Result<Value> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to manage its addresses"
    );
    let client = room.client();
    let can_publish = room
        .power_levels_or_default()
        .await
        .user_can_send_state(room.own_user_id(), StateEventType::RoomCanonicalAlias);
    let mut state = published(room).await?;
    if action != "read" {
        let alias = if action == "clear" {
            None
        } else {
            Some(parse_alias(room, input)?)
        };
        let mut update_state = true;
        match (action, alias) {
            ("add" | "delete", Some(alias)) => {
                ensure!(
                    alias.server_name() == room.own_user_id().server_name(),
                    "use a local address"
                );
                if action == "add" {
                    client.create_room_alias(&alias, room.room_id()).await?;
                    update_state = can_publish && state.alias.is_none();
                    if update_state {
                        state.alias = Some(alias);
                    }
                } else {
                    ensure!(
                        client.resolve_room_alias(&alias).await?.room_id == room.room_id(),
                        "this address belongs to another room"
                    );
                    client.remove_room_alias(&alias).await?;
                    state = published(room).await?;
                    let advertised =
                        state.alias.as_ref() == Some(&alias) || state.alt_aliases.contains(&alias);
                    update_state = can_publish && advertised;
                    if state.alias.as_ref() == Some(&alias) {
                        state.alias = None;
                    }
                    state.alt_aliases.retain(|a| a != &alias);
                }
            }
            ("main" | "advertise", Some(alias)) => {
                ensure!(can_publish, "your role cannot change published addresses");
                ensure!(
                    client.resolve_room_alias(&alias).await?.room_id == room.room_id(),
                    "this address belongs to another room"
                );
                if action == "main" {
                    state.alias = Some(alias);
                } else if !state.alt_aliases.contains(&alias) {
                    state.alt_aliases.push(alias);
                }
            }
            ("clear", None) if can_publish => state.alias = None,
            ("unlist", Some(alias)) if can_publish => state.alt_aliases.retain(|a| a != &alias),
            _ => bail!("address action unavailable"),
        }
        if update_state {
            room.privacy_settings().update_canonical_alias(state.alias, state.alt_aliases).await
                .context("could not save the published addresses; refresh to check the local address list")?;
        }
        state = published(room).await?;
    }
    let (local, local_error) = if action == "read" && input == "published" && !can_publish {
        (None, None)
    } else {
        match client.send(aliases::v3::Request::new(room.room_id().to_owned())).await {
            Ok(response) => (Some(response.aliases), None),
            Err(error) => (None, Some(error.to_string())),
        }
    };
    Ok(
        json!({"main":state.alias, "alternatives":state.alt_aliases, "local":local, "localError":local_error, "canPublish":can_publish}),
    )
}

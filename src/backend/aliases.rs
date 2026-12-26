use anyhow::{Context, Result, bail, ensure};
use matrix_sdk::{
    Client, Room, RoomState,
    ruma::{
        OwnedRoomAliasId, RoomAliasId, RoomId,
        api::{
            client::{room::aliases, state::get_state_event_for_key},
            error::ErrorKind,
        },
        events::{
            StateEventType,
            room::{canonical_alias::RoomCanonicalAliasEventContent, member::MembershipState},
        },
        room::JoinRule,
    },
};
use serde_json::{Value, json};

use super::room_creation::{ADDRESS_TAKEN, local_address};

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

pub(super) fn published_address(input: &str) -> Result<OwnedRoomAliasId> {
    let input = input.trim();
    let address = input.strip_prefix('#').unwrap_or(input);
    let invalid = "Enter an address with a room name and server, such as garden:example.org.";
    ensure!(
        !address.starts_with(['#', ':']) && !address.contains(char::is_whitespace),
        invalid
    );
    ensure!(
        address.len() < 255,
        "The full room address must fit in 255 characters."
    );
    RoomAliasId::parse(format!("#{address}")).context(invalid)
}

pub(super) async fn check_target(
    client: &Client,
    room: &RoomId,
    alias: &RoomAliasId,
) -> Result<()> {
    let destination = client
        .resolve_room_alias(alias)
        .await
        .context("Could not check the room address. Try again.")?;
    ensure!(
        destination.room_id == room,
        "This address belongs to another room."
    );
    Ok(())
}

async fn write_access(room: &Room) -> Result<bool> {
    super::membership::check_current(room, room.own_user_id(), &MembershipState::Join).await?;
    if room.is_space() {
        ensure!(
            super::rooms::current_join_rule(room).await? == JoinRule::Public,
            "Only public spaces offer room addresses."
        );
    }
    let (_, levels) = super::roles::read_levels(room).await?;
    Ok(levels.user_can_send_state(room.own_user_id(), StateEventType::RoomCanonicalAlias))
}

async fn save(room: &Room, state: &RoomCanonicalAliasEventContent) -> Result<()> {
    room.privacy_settings()
        .update_canonical_alias(state.alias.clone(), state.alt_aliases.clone())
        .await
        .context("Could not save the published addresses. Refresh addresses and try again.")
}

async fn add_local(room: &Room, input: &str) -> Result<RoomCanonicalAliasEventContent> {
    let client = room.client();
    let alias = local_address(input, room.own_user_id().server_name())?;
    let state = published(room).await?;
    let can_publish = write_access(room).await?;
    // The directory PUT can still lose a race after the form's availability check.
    if let Err(error) = client.create_room_alias(&alias, room.room_id()).await {
        // Synapse returns 409 with M_UNKNOWN for a conflicting directory PUT.
        if error.client_api_error_kind() == Some(&ErrorKind::RoomInUse)
            || error
                .as_client_api_error()
                .is_some_and(|e| e.status_code == 409)
        {
            bail!(ADDRESS_TAKEN);
        }
        return Err(error.into());
    }
    // Restoring a missing mapping for an existing alternative is already a
    // complete repair. Deleting it to undo a failed promotion would also
    // remove that alternative from canonical state on Synapse.
    if !can_publish || state.alias.is_some() || state.alt_aliases.contains(&alias) {
        return Ok(state);
    }

    // The directory and canonical state are two separate writes. Don't replace
    // a main address another editor chose while we created the local mapping.
    let result = async {
        check_target(&client, room.room_id(), &alias).await?;
        ensure!(
            write_access(room).await?,
            "Your role cannot change published addresses."
        );
        let mut state = published(room).await?;
        if state.alias.is_none() && !state.alt_aliases.contains(&alias) {
            state.alias = Some(alias.clone());
            save(room, &state).await?;
        }
        Ok(state)
    }
    .await;
    if result.is_err() {
        // A lost response need not mean the state write failed. Only undo our
        // mapping if it still points here and nobody has published it. Use the
        // local list even when the directory lookup itself is failing.
        let current = published(room).await?;
        let local = client
            .send(aliases::v3::Request::new(room.room_id().to_owned()))
            .await?;
        if local.aliases.contains(&alias)
            && current.alias.as_ref() != Some(&alias)
            && !current.alt_aliases.contains(&alias)
        {
            client.remove_room_alias(&alias).await.context(
                "Could not undo local address creation. Refresh addresses to check the mapping.",
            )?;
        }
    }
    result
}

async fn change(room: &Room, action: &str, input: &str) -> Result<RoomCanonicalAliasEventContent> {
    if action == "add" {
        return add_local(room, input).await;
    }
    let client = room.client();
    let alias = if action == "advertise" {
        published_address(input)?
    } else {
        // Existing rows carry complete Matrix IDs, including legacy names
        // that the new-address field would reject or trim.
        RoomAliasId::parse(input)?
    };
    // Resolution may wait on another server. Read permissions and canonical
    // state after it so an intervening edit isn't lost.
    if matches!(action, "main" | "advertise") {
        check_target(&client, room.room_id(), &alias).await?;
    }
    let can_publish = write_access(room).await?;
    let mut state = published(room).await?;
    if action == "delete" {
        ensure!(
            alias.server_name() == room.own_user_id().server_name(),
            "use a local address"
        );
        check_target(&client, room.room_id(), &alias).await?;
        client.remove_room_alias(&alias).await?;
        // Synapse can update canonical state as part of the deletion.
        state = published(room).await.context(
            "Local address deleted. Refresh addresses to check the published addresses.",
        )?;
    } else {
        ensure!(can_publish, "Your role cannot change published addresses.");
    }
    match action {
        "advertise" => {
            ensure!(
                !state.alt_aliases.contains(&alias),
                "This address is already published."
            );
            state.alt_aliases.push(alias);
        }
        "main" => state.alias = Some(alias),
        "clear" => {
            ensure!(
                state.alias.as_ref() == Some(&alias),
                "The main address changed. Refresh addresses."
            );
            state.alias = None;
        }
        "unlist" => {
            ensure!(
                state.alt_aliases.contains(&alias),
                "The address was unlisted. Refresh addresses."
            );
            state.alt_aliases.retain(|a| a != &alias);
        }
        "delete"
            if can_publish
                && (state.alias.as_ref() == Some(&alias) || state.alt_aliases.contains(&alias)) =>
        {
            if state.alias.as_ref() == Some(&alias) {
                state.alias = None;
            }
            state.alt_aliases.retain(|a| a != &alias);
        }
        "delete" => return Ok(state),
        _ => bail!("address action unavailable"),
    }
    save(room, &state).await?;
    Ok(state)
}

pub(super) async fn addresses(room: &Room, action: &str, input: &str) -> Result<Value> {
    ensure!(
        room.state() == RoomState::Joined,
        "join the room to manage its addresses"
    );
    let client = room.client();
    let state = if action == "read" {
        published(room).await?
    } else {
        change(room, action, input).await?
    };
    let published_only = action == "read"
        && input == "published"
        && !room
            .power_levels_or_default()
            .await
            .user_can_send_state(room.own_user_id(), StateEventType::RoomCanonicalAlias);
    let (local, local_error) = if published_only {
        (None, None)
    } else {
        match client
            .send(aliases::v3::Request::new(room.room_id().to_owned()))
            .await
        {
            Ok(response) => (Some(response.aliases), None),
            Err(error) => (None, Some(error.to_string())),
        }
    };
    Ok(json!({
        "main": state.alias,
        "alternatives": state.alt_aliases,
        "local": local,
        "localError": local_error,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn published_addresses_require_both_parts_and_fit_in_255_bytes() {
        for invalid in [
            "",
            "#",
            "garden",
            ":example.org",
            "#:example.org",
            "##garden:example.org",
            "garden:",
            "a b:example.org",
        ] {
            assert!(published_address(invalid).is_err(), "{invalid:?}");
        }
        let address = format!(
            "{}:example.org:8448",
            "a".repeat(255 - "#:example.org:8448".len())
        );
        assert_eq!(
            published_address(&address).unwrap().as_str(),
            format!("#{address}")
        );
        assert_eq!(
            published_address(&format!("  #{address} "))
                .unwrap()
                .as_str(),
            format!("#{address}")
        );
        assert!(published_address(&format!("x{address}")).is_err());
    }
}

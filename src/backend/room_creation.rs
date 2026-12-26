use anyhow::{Result, ensure};
use matrix_sdk::{Client, ruma::{
    OwnedRoomAliasId, RoomAliasId, RoomVersionId, ServerName,
    api::{SupportedVersions, client::discovery::get_capabilities::v3::RoomVersionsCapability},
}};
use serde::Serialize;
use serde_json::Value;

pub(super) const ADDRESS_TAKEN: &str = "This room address is already in use.";

// Creation depends on the homeserver's default, not the room that opened Settings.
pub(super) fn knock_version(versions: &RoomVersionsCapability) -> Option<RoomVersionId> {
    if versions.default.rules().is_some_and(|rules| rules.authorization.knocking) {
        Some(versions.default.clone())
    } else {
        versions.available.contains_key(&RoomVersionId::V7).then_some(RoomVersionId::V7)
    }
}

pub(super) fn local_address(localpart: &str, server: &ServerName) -> Result<OwnedRoomAliasId> {
    ensure!(!localpart.is_empty(), "Enter a room address.");
    // Element's RoomAliasField accepts the characters encodeURI leaves alone,
    // except for '#', ':' and ','. Never trim or reinterpret a pasted address.
    ensure!(
        localpart.bytes().all(|b| b.is_ascii_alphanumeric() || b";/?@&=+$-_.!~*'()".contains(&b)),
        "Invalid room address. Try letters, numbers, dots, underscores or hyphens."
    );
    let address = format!("#{localpart}:{server}");
    ensure!(address.len() <= 255, "The full room address must fit in 255 characters.");
    Ok(RoomAliasId::parse(address)?)
}

#[derive(Clone, Copy, Serialize)]
pub(crate) struct EncryptionChoice {
    pub enabled: bool,
    pub locked: bool,
}

#[derive(Clone, Copy, Serialize)]
pub(crate) struct RoomCreationPolicy {
    #[serde(skip)]
    pub force_disabled: bool,
    /// Discovery policy for existing rooms, independent of server creation presets.
    #[serde(rename = "expectsPrivateEncryption")]
    pub expects_private_encryption: bool,
    pub private: EncryptionChoice,
    pub public: EncryptionChoice,
    pub direct: EncryptionChoice,
}

impl RoomCreationPolicy {
    fn from_discovery(policy: &Value, versions: Option<&SupportedVersions>) -> Self {
        let disabled = policy["force_disable"] == true;
        let private_default = policy["default"] != false;
        let for_preset = |feature, default| {
            let forced = versions.is_some_and(|v| v.features.iter().any(|f| f.as_str() == feature));
            EncryptionChoice { enabled: forced || (!disabled && default), locked: forced || disabled }
        };
        Self {
            force_disabled: disabled,
            expects_private_encryption: !disabled && private_default,
            private: for_preset("io.element.e2ee_forced.private", private_default),
            public: for_preset("io.element.e2ee_forced.public", false),
            direct: for_preset("io.element.e2ee_forced.trusted_private", private_default),
        }
    }

    pub async fn read(client: &Client) -> Result<Self> {
        let policy = client.cached_room_encryption_policy().await?;
        let versions = client.supported_versions_cached().await?;
        Ok(Self::from_discovery(&policy, versions.as_ref()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn knock_uses_the_server_default_or_an_available_version_seven() {
        use matrix_sdk::ruma::api::client::discovery::get_capabilities::v3::RoomVersionStability;
        let mut versions = RoomVersionsCapability::default();
        assert_eq!(knock_version(&versions), None);
        versions.available.insert(RoomVersionId::V7, RoomVersionStability::Stable);
        assert_eq!(knock_version(&versions), Some(RoomVersionId::V7));
        versions.default = RoomVersionId::V11;
        assert_eq!(knock_version(&versions), Some(RoomVersionId::V11));
    }

    #[test]
    fn public_room_address_includes_the_local_server_and_port() {
        let server = ServerName::parse("example.org:8448").unwrap();
        let local = "A9;/?@&=+$-_.!~*'()";
        assert_eq!(local_address(local, &server).unwrap().as_str(), format!("#{local}:{server}"));
        let longest = "a".repeat(255 - server.as_str().len() - 2);
        assert!(local_address(&longest, &server).is_ok());
        assert!(local_address(&(longest + "x"), &server).is_err());
        for invalid in ["", " a", "a ", "a b", "a:b", "#a", "a,b", "a%b", "a[b]", "café", "a\n"] {
            assert!(local_address(invalid, &server).is_err(), "{invalid:?}");
        }
    }

    #[test]
    fn disabling_the_default_leaves_encryption_editable() {
        let policy = RoomCreationPolicy::from_discovery(&serde_json::json!({"default":false}), None);
        assert!(!policy.private.enabled && !policy.private.locked);
        assert!(!policy.direct.enabled && !policy.direct.locked);
        assert!(!policy.public.enabled && !policy.public.locked);
    }
}

impl Default for RoomCreationPolicy {
    fn default() -> Self {
        Self::from_discovery(&Value::Null, None)
    }
}

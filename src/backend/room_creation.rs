use anyhow::Result;
use matrix_sdk::{Client, ruma::api::SupportedVersions};
use serde::Serialize;
use serde_json::Value;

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

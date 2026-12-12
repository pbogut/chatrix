use anyhow::{Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{api::MatrixVersion, serde::Raw},
};
use serde_json::{Map, Value, json};

pub(super) const STABLE: &str = "m.invite_permission_config";
pub(super) const LEGACY: &str = "org.matrix.msc4155.invite_permission_config";

#[derive(Default)]
struct Support {
    stable: bool,
    legacy: bool,
}

impl Support {
    async fn read(client: &Client) -> Result<Self> {
        let versions = client.supported_versions().await?;
        let has = |flag| versions.features.iter().any(|f| f.as_str() == flag);
        Ok(Self {
            stable: versions.versions.iter().any(|v| *v >= MatrixVersion::V1_18)
                || has("org.matrix.msc4380.stable"),
            legacy: has("org.matrix.msc4155"),
        })
    }
}

#[derive(Default)]
pub(crate) struct Policy {
    stable: Option<bool>,
    stable_configured: bool,
    legacy: Option<bool>,
}

impl Policy {
    pub fn blocked(&self) -> Option<bool> {
        // Synapse consults MSC4155 only when the stable event is absent or empty.
        if self.stable_configured {
            self.stable
        } else {
            self.legacy.or(self.stable)
        }
    }

    pub(super) fn add_settings(&self, settings: &mut Value, guest: bool) {
        let reason = "Invitation controls require a signed-in account and homeserver support.";
        settings["blockInvites"] = json!({
            "type":"boolean", "scopes":["account"], "default":false,
            "account":self.stable, "effective":self.stable.unwrap_or(false),
            "locked":guest || self.stable.is_none(), "lockReason":reason,
        });
        settings["inviteRules"] = json!({
            "type":"inviteRules", "scopes":["account"], "default":{"allBlocked":false},
            "account":self.legacy.map(|v| json!({"allBlocked":v})),
            "effective":{"allBlocked":self.legacy.unwrap_or(false)},
            "locked":guest || self.legacy.is_none(), "lockReason":reason,
        });
    }
}

pub(super) async fn read(client: &Client) -> Result<Policy> {
    let support = Support::read(client).await?;
    let account = client.account();
    let mut policy = Policy::default();
    if support.stable {
        let data: Map<String, Value> = account
            .account_data_raw(STABLE.into())
            .await?
            .map(|raw| raw.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        policy.stable_configured = !data.is_empty();
        policy.stable = Some(data.get("default_action").and_then(Value::as_str) == Some("block"));
    }
    if support.legacy {
        policy.legacy = Some(
            account
                .account_data_raw(LEGACY.into())
                .await?
                .map(|data| data.get_field::<Vec<String>>("blocked_users"))
                .transpose()?
                .flatten()
                .unwrap_or_default()
                .iter()
                .any(|u| u == "*"),
        );
    }
    Ok(policy)
}

pub enum InviteRule {
    Combined,
    Stable,
    Legacy,
}

pub(super) async fn change(client: &Client, block: bool, rule: InviteRule) -> Result<()> {
    let support = Support::read(client).await?;
    // The explorer edits each format separately. The combined moderation
    // switch blocks with the preferred rule and clears both blanket blocks.
    let (stable, legacy) = match rule {
        InviteRule::Stable => (support.stable, false),
        InviteRule::Legacy => (false, support.legacy),
        InviteRule::Combined => (
            support.stable,
            support.legacy && (!block || !support.stable),
        ),
    };
    ensure!(
        stable || legacy,
        "your homeserver does not support this invitation rule"
    );
    for (kind, selected) in [(STABLE, stable), (LEGACY, legacy)] {
        if !selected {
            continue;
        }
        let account = client.account();
        let mut content: Map<String, Value> = account
            .fetch_account_data(kind.into())
            .await?
            .map(|r| r.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        if kind == STABLE {
            if block {
                content.insert("default_action".into(), "block".into());
            } else if content.get("default_action").and_then(Value::as_str) == Some("block") {
                content.remove("default_action");
            } else {
                continue;
            }
        } else {
            let mut users: Vec<String> = content
                .get("blocked_users")
                .cloned()
                .map(serde_json::from_value)
                .transpose()?
                .unwrap_or_default();
            if users.iter().any(|u| u == "*") == block {
                continue;
            }
            if block {
                users.push("*".into());
            } else {
                users.retain(|u| u != "*");
            }
            content.insert("blocked_users".into(), users.into());
        }
        account
            .set_account_data_raw(kind.into(), Raw::new(&content)?.cast_unchecked())
            .await?;
    }
    Ok(())
}

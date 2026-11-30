use anyhow::{Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{api::MatrixVersion, serde::Raw},
};
use serde_json::{Map, Value};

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

pub(super) async fn blocked(client: &Client) -> Result<Option<bool>> {
    let support = Support::read(client).await?;
    if !support.stable && !support.legacy {
        return Ok(None);
    }
    let account = client.account();
    if support.stable
        && let Some(data) = account.account_data_raw(STABLE.into()).await?
        && data.get_field::<String>("default_action")?.as_deref() == Some("block")
    {
        return Ok(Some(true));
    }
    if support.legacy
        && let Some(data) = account.account_data_raw(LEGACY.into()).await?
    {
        return Ok(Some(
            data.get_field::<Vec<String>>("blocked_users")?
                .unwrap_or_default()
                .iter()
                .any(|u| u == "*"),
        ));
    }
    Ok(Some(false))
}

pub(super) async fn change(client: &Client, block: bool) -> Result<()> {
    let support = Support::read(client).await?;
    ensure!(
        support.stable || support.legacy,
        "your homeserver does not support invitation controls"
    );
    // Block using the preferred rule. To allow invitations again, remove the
    // blanket block from both supported formats, retaining individual rules.
    for kind in [STABLE, LEGACY] {
        if (kind == STABLE && !support.stable)
            || (kind == LEGACY && (!support.legacy || (block && support.stable)))
        {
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

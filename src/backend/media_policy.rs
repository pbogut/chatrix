use anyhow::{Result, ensure};
use matrix_sdk::{Client, ruma::serde::Raw};
use serde_json::{Map, Value};

pub(super) const EVENT: &str = "io.element.msc4278.media_preview_config";

pub(super) async fn hide_invite_avatars(client: &Client) -> Result<bool> {
    let value = client
        .account()
        .account_data_raw(EVENT.into())
        .await?
        .and_then(|r| r.get_field::<String>("invite_avatars").ok().flatten());
    Ok(value.as_deref() == Some("off"))
}

pub(super) async fn set_invite_avatars(client: &Client, value: &str) -> Result<()> {
    ensure!(
        matches!(value, "" | "off" | "on"),
        "unknown invitation avatar setting"
    );
    let account = client.account();
    let mut content: Map<String, Value> = account
        .fetch_account_data(EVENT.into())
        .await?
        .map(|r| r.deserialize_as_unchecked())
        .transpose()?
        .unwrap_or_default();
    if value.is_empty() {
        content.remove("invite_avatars");
    } else {
        content.insert("invite_avatars".into(), value.into());
    }
    account
        .set_account_data_raw(EVENT.into(), Raw::new(&content)?.cast_unchecked())
        .await?;
    Ok(())
}

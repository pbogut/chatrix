use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    ruma::{TransactionId, html::Html},
};
use serde_json::json;

pub(super) const STATE_TYPE: &str = "im.vector.modular.widgets";

fn widget_url(input: &str) -> Result<String> {
    let input = input.trim();
    let url = if input.starts_with('<') {
        let html = Html::parse(input);
        let mut nodes = html.children();
        let node = nodes.next().context("enter a widget URL or one iframe")?;
        let iframe = node
            .as_element()
            .filter(|e| e.name.local.as_ref() == "iframe");
        ensure!(nodes.next().is_none(), "enter a single iframe");
        iframe
            .context("enter a widget URL or one iframe")?
            .attrs
            .borrow()
            .iter()
            .find(|a| a.name.local.as_ref() == "src")
            .map(|a| a.value.trim().to_owned())
            .context("the iframe needs a src URL")?
    } else {
        input.to_owned()
    };
    let parsed = reqwest::Url::parse(&url).context("enter an absolute HTTP or HTTPS widget URL")?;
    ensure!(
        matches!(parsed.scheme(), "http" | "https")
            && parsed.host().is_some()
            && parsed.username().is_empty()
            && parsed.password().is_none(),
        "enter an HTTP or HTTPS widget URL without credentials"
    );
    Ok(url)
}

pub(super) async fn add(room: &Room, input: &str) -> Result<()> {
    let url = widget_url(input)?;
    let (_, levels) = super::roles::read_levels(room).await?;
    ensure!(
        levels.user_can_send_state(room.own_user_id(), STATE_TYPE.into()),
        "your role cannot add widgets to this room"
    );
    room.send_state_event_raw(
        STATE_TYPE,
        TransactionId::new().as_str(),
        json!({"type":"m.custom", "url":url, "name":"Custom", "data":{}}),
    )
    .await?;
    Ok(())
}

use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Room,
    ruma::{TransactionId, html::Html},
};
use serde_json::json;

pub(super) const STATE_TYPE: &str = "im.vector.modular.widgets";

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RoomWidgets {
    can_edit: bool,
    items: Vec<Widget>,
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct Widget {
    id: String,
    event_id: String,
    name: String,
    origin: String,
    sender: String,
}

pub(super) async fn list(room: &Room, enabled: bool) -> Result<Option<RoomWidgets>> {
    use matrix_sdk::deserialized_responses::RawAnySyncOrStrippedState;
    if !enabled {
        return Ok(None);
    }
    let mut items = Vec::new();
    for event in room.get_state_events(STATE_TYPE.into()).await? {
        let RawAnySyncOrStrippedState::Sync(raw) = event else {
            continue;
        };
        let Some(content) = raw.get_field::<serde_json::Value>("content")? else {
            continue;
        };
        let Some(url) = content["url"].as_str().filter(|s| !s.is_empty()) else {
            continue;
        };
        let Some(kind) = content["type"].as_str().filter(|s| !s.is_empty()) else {
            continue;
        };
        let (Some(id), Some(event_id), Some(sender)) = (
            raw.get_field("state_key")?,
            raw.get_field("event_id")?,
            raw.get_field("sender")?,
        ) else {
            continue;
        };
        items.push(Widget {
            id,
            event_id,
            sender,
            name: content["name"]
                .as_str()
                .filter(|s| !s.is_empty())
                .unwrap_or(kind)
                .into(),
            origin: reqwest::Url::parse(url)
                .ok()
                .filter(|u| matches!(u.scheme(), "http" | "https"))
                .map(|u| u.origin().ascii_serialization())
                .unwrap_or_else(|| "Unsupported widget address".into()),
        });
    }
    items.sort_by(|a, b| a.name.cmp(&b.name).then(a.id.cmp(&b.id)));
    let can_edit = room
        .power_levels_or_default()
        .await
        .user_can_send_state(room.own_user_id(), STATE_TYPE.into());
    Ok(Some(RoomWidgets { can_edit, items }))
}

pub(super) async fn remove(room: &Room, id: String, event: &str) -> Result<()> {
    use matrix_sdk::ruma::api::client::state::get_state_event_for_key::v3::{
        Request, StateEventFormat,
    };
    let (_, levels) = super::roles::read_levels(room).await?;
    ensure!(
        levels.user_can_send_state(room.own_user_id(), STATE_TYPE.into()),
        "your role cannot remove widgets from this room"
    );
    let mut request = Request::new(room.room_id().to_owned(), STATE_TYPE.into(), id.clone());
    request.format = StateEventFormat::Event;
    let current = room.client().send(request).await?.into_event();
    ensure!(
        current.get_field::<String>("event_id")?.as_deref() == Some(event),
        "the widget changed; review it again"
    );
    room.send_state_event_raw(STATE_TYPE, &id, json!({})).await?;
    Ok(())
}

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

use anyhow::Result;
use matrix_sdk::Client;

pub(super) const EVENT: &str = "im.vector.setting.breadcrumbs";
pub(super) const LEGACY: &str = "im.vector.riot.breadcrumb_rooms";

pub(super) async fn cached(client: &Client) -> Result<Vec<String>> {
    let account = client.account();
    for (event, field) in [(EVENT, "recent_rooms"), (LEGACY, "rooms")] {
        if let Some(raw) = account.account_data_raw(event.into()).await?
            && let Some(entries) = raw.get_field::<Vec<String>>(field)?
        {
            let mut rooms = Vec::new();
            for room in entries {
                if !rooms.contains(&room) {
                    rooms.push(room);
                    if rooms.len() == 20 {
                        break;
                    }
                }
            }
            return Ok(rooms);
        }
    }
    Ok(Vec::new())
}

use matrix_sdk::{
    Client,
    ruma::{events::AnyGlobalAccountDataEvent, serde::Raw},
};
use serde_json::Value;
use std::time::Duration;

const EVENT: &str = "m.secret_storage.default_key";

#[derive(Debug, Default, PartialEq)]
pub(super) enum DefaultKey {
    #[default]
    Unknown,
    Missing,
    Present,
}

impl DefaultKey {
    fn from_content(content: Value) -> Self {
        let Value::Object(data) = content else {
            return Self::Unknown;
        };
        match data.get("key") {
            None | Some(Value::Null) => Self::Missing,
            Some(Value::String(id)) if id.is_empty() => Self::Missing,
            Some(Value::String(_)) => Self::Present,
            _ => Self::Unknown,
        }
    }

    // The SDK drops the {} deletion event from its typed account data store.
    // Read the raw sync and only infer absence from a complete initial sync.
    pub(super) fn from_sync(
        events: &[Raw<AnyGlobalAccountDataEvent>],
        initial: bool,
    ) -> Option<Self> {
        let Some(event) = events
            .iter()
            .rev()
            .find(|e| e.get_field::<String>("type").ok().flatten().as_deref() == Some(EVENT))
        else {
            return initial.then_some(Self::Missing);
        };
        let content = event
            .get_field("content")
            .ok()
            .flatten()
            .unwrap_or_default();
        Some(Self::from_content(content))
    }

    // Incremental sync omits unchanged account data. Check once on resume,
    // retrying offline failures until a response or a newer sync event arrives.
    pub(super) async fn restore(client: &Client) -> Self {
        let storage = client.encryption().secret_storage();
        loop {
            match storage.fetch_default_key_id().await {
                Ok(None) => return Self::Missing,
                Ok(Some(raw)) => {
                    let content = raw.deserialize_as_unchecked().unwrap_or_default();
                    return Self::from_content(content);
                }
                Err(_) => tokio::time::sleep(Duration::from_secs(30)).await,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use DefaultKey::*;
    use serde_json::json;

    fn event(kind: &str, content: Value) -> Raw<AnyGlobalAccountDataEvent> {
        Raw::new(&json!({"type":kind, "content":content}))
            .unwrap()
            .cast_unchecked()
    }

    #[test]
    fn only_a_full_sync_can_establish_absence_without_an_event() {
        let events = [event("m.key_backup", json!({"enabled":true}))];
        assert_eq!(DefaultKey::from_sync(&events, false), None);
        assert_eq!(DefaultKey::from_sync(&events, true), Some(Missing));
    }

    #[test]
    fn deletion_overrides_the_previous_key_and_malformed_data_is_unknown() {
        let key = event(EVENT, json!({"key":"first"}));
        let deleted = event(EVENT, json!({}));
        assert_eq!(DefaultKey::from_sync(&[key, deleted], false), Some(Missing));
        let status = |data| DefaultKey::from_sync(&[event(EVENT, data)], true);
        assert_eq!(status(json!({"key":"second"})), Some(Present));
        assert_eq!(status(json!({"key":""})), Some(Missing));
        assert_eq!(status(json!({"key":42})), Some(Unknown));
        assert_eq!(status(Value::Null), Some(Unknown));
    }
}

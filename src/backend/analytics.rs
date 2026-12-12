use anyhow::{Context, Result, ensure};
use matrix_sdk::{Client, ruma::serde::Raw};
use serde_json::{Map, Value, json};

pub(super) const EVENT: &str = "im.vector.analytics";
const OPT_IN: &str = "pseudonymousAnalyticsOptIn";

#[derive(Default)]
pub(crate) struct Consent {
    pub enabled: Option<bool>,
    id: Option<String>,
}

impl Consent {
    fn tracking_id(&self) -> Option<&str> {
        self.id.as_deref().filter(|_| self.enabled == Some(true))
    }

    fn from_data(data: &Map<String, Value>) -> Self {
        Self {
            enabled: data.get(OPT_IN).and_then(Value::as_bool),
            id: data
                .get("id")
                .and_then(Value::as_str)
                .filter(|id| !id.is_empty())
                .map(str::to_owned),
        }
    }

    pub(super) async fn cached(client: &Client) -> Result<Self> {
        let data = client.account().account_data_raw(EVENT.into()).await?;
        let data = data
            .map(|raw| raw.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        Ok(Self::from_data(&data))
    }

    pub(super) async fn save(client: &Client, enabled: Option<bool>, prompt: bool) -> Result<Self> {
        let account = client.account();
        let mut data: Map<String, Value> = account
            .fetch_account_data(EVENT.into())
            .await?
            .map(|raw| raw.deserialize_as_unchecked())
            .transpose()?
            .unwrap_or_default();
        ensure!(
            !prompt || data.get(OPT_IN).and_then(Value::as_bool).is_none(),
            "another session already answered the analytics prompt"
        );
        if enabled == Some(true)
            && data
                .get("id")
                .and_then(Value::as_str)
                .is_none_or(str::is_empty)
        {
            let mut id = [0; 16];
            getrandom::fill(&mut id).context("creating an analytics ID")?;
            data.insert("id".into(), hex::encode(id).into());
        }
        if let Some(enabled) = enabled {
            data.insert(OPT_IN.into(), enabled.into());
        } else {
            data.remove(OPT_IN);
        }
        account
            .set_account_data_raw(EVENT.into(), Raw::new(&data)?.cast_unchecked())
            .await?;
        Ok(Self::from_data(&data))
    }
}

impl super::State {
    // The migration prompt distinguishes an explicit refusal from no decision.
    pub fn legacy_analytics(&self) -> Option<bool> {
        self.appearance.legacy_analytics.or(self.setting_defaults.legacy_analytics)
    }

    pub(super) fn analytics_settings(&self, settings: &mut Value) {
        let locked = self.guest || self.analytics_host.is_none();
        let reason = "Analytics require a signed-in account and a configured collector.";
        settings["analyticsOptIn"] = json!({
            "type":"boolean", "scopes":["device","config"], "default":false,
            "device":self.appearance.legacy_analytics, "config":self.setting_defaults.legacy_analytics,
            "effective":self.legacy_analytics().unwrap_or(false),
            "locked":locked, "lockReason":reason,
        });
        let consent = self.analytics.as_ref().and_then(|c| c.enabled);
        settings[OPT_IN] = json!({
            "type":"boolean", "scopes":["account"], "default":null,
            "account":consent, "effective":consent,
            "locked":locked || self.analytics.is_none(),
            "lockReason":if locked { reason } else { "Waiting for analytics consent to sync." },
        });
    }
}

impl super::Actor {
    pub(super) fn record_room_view(&self, room: &str) {
        let Some(config) = &self.deployment.posthog else {
            return;
        };
        let (device, id, direct) = {
            let s = self.handle.state.read().unwrap();
            if s.guest || s.connection != "online" {
                return;
            }
            let Some(id) = s.analytics.as_ref().and_then(Consent::tracking_id) else {
                return;
            };
            let Some(room) = s.rooms.iter().find(|r| r.id == room) else {
                return;
            };
            (s.device.clone(), id.to_owned(), room.direct)
        };
        let Some(url) = config.collector() else {
            return;
        };
        let backend = self.handle.clone();
        let key = config.project_api_key.clone();
        tokio::spawn(async move {
            let send = {
                let state = backend.state.read().unwrap();
                state.device == device
                    && state.connection == "online"
                    && state.analytics.as_ref().and_then(Consent::tracking_id) == Some(id.as_str())
            };
            if !send {
                return;
            }
            let Ok(client) = reqwest::Client::builder()
                .redirect(reqwest::redirect::Policy::none())
                .timeout(std::time::Duration::from_secs(5))
                .build()
            else {
                return;
            };
            let _ = client.post(url).json(&json!({
                "api_key":key, "event":"ViewRoom", "properties":{
                    "distinct_id":id, "appVersion":env!("CARGO_PKG_VERSION"), "appPlatform":std::env::consts::OS,
                    "isDM":direct, "isSpace":false, "$ip":null
                }
            })).send().await;
        });
    }
}

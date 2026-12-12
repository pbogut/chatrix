use super::Actor;
use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{
        api::error::ErrorKind,
        profile::{ProfileFieldName, ProfileFieldValue},
    },
};

const LEGACY: &str = "us.cloke.msc4175.tz";

pub(super) fn read(
    profile: &matrix_sdk::ruma::api::client::profile::get_profile::v3::Response,
) -> Option<String> {
    let value = profile.get("m.tz").or_else(|| profile.get(LEGACY))?;
    Some(value.as_str()?.parse::<chrono_tz::Tz>().ok()?.name().into())
}

pub(super) async fn supported(client: &Client) -> Result<bool> {
    let fields = client
        .homeserver_capabilities()
        .extended_profile_fields()
        .await?;
    Ok(fields.can_set_field(&ProfileFieldName::TimeZone))
}

impl Actor {
    pub(super) async fn publish_timezone(&self) -> Result<()> {
        let account = self.account.as_ref().context("sign in first")?;
        let (publish, zone) = {
            let s = self.handle.state.read().unwrap();
            let publish = s.appearance.user_timezone_publish == Some(true);
            if !publish && !s.appearance.removing_timezone() {
                return Ok(());
            }
            (publish, s.appearance.timezone())
        };
        let client = &account.client;
        let api = client.account();
        let profile = api.fetch_user_profile().await?;
        if publish {
            let fields = client
                .homeserver_capabilities()
                .extended_profile_fields()
                .await?;
            ensure!(
                fields.can_set_field(&ProfileFieldName::TimeZone),
                "your homeserver does not allow publishing a timezone"
            );
            let name = match zone {
                Some(zone) => zone.name().to_owned(),
                None => iana_time_zone::get_timezone()
                    .context("could not identify your system timezone")?,
            };
            for key in ["m.tz", LEGACY] {
                if fields.can_set_field(&key.into())
                    && profile.get(key).and_then(|v| v.as_str()) != Some(&name)
                {
                    api.set_profile_field(ProfileFieldValue::new(key, name.clone().into())?)
                        .await?;
                }
            }
        } else {
            for key in ["m.tz", LEGACY] {
                if profile.get(key).is_some() {
                    match api.delete_profile_field(key.into()).await {
                        Err(e) if e.client_api_error_kind() == Some(&ErrorKind::NotFound) => (),
                        result => result?,
                    }
                }
            }
            // A restart retries either deletion if the server failed partway.
            let settings = crate::appearance::Appearance::confirm_timezone_removal(&account.directory)?;
            self.handle.edit(|s| s.appearance = settings);
        }
        Ok(())
    }
}

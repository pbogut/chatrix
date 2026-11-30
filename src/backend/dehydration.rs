use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    ruma::{
        OwnedDeviceId,
        api::{client::dehydrated_device::get_dehydrated_device, error::ErrorKind},
        serde::Raw,
    },
};
use matrix_sdk_crypto::{store::types::DehydratedDeviceKey, vodozemac::base64_decode};
use serde_json::{Value, json};
use zeroize::Zeroizing;

pub(super) const SECRET: &str = "org.matrix.msc3814";

pub(super) enum OfflineDevice {
    Unsupported,
    Absent,
    Present(OwnedDeviceId),
}

impl OfflineDevice {
    pub(super) async fn fetch(client: &Client) -> Result<Self> {
        match client
            .send(get_dehydrated_device::msc3814::Request::new())
            .await
        {
            Ok(r) => Ok(Self::Present(r.device_id)),
            Err(e) => match e.client_api_error_kind() {
                Some(ErrorKind::Unrecognized) => Ok(Self::Unsupported),
                Some(ErrorKind::NotFound) => Ok(Self::Absent),
                _ => Err(e.into()),
            },
        }
    }

    pub(super) fn id(&self) -> Option<&str> {
        if let Self::Present(id) = self {
            Some(id.as_str())
        } else {
            None
        }
    }

    // Drain first: replacing a device after a bad key or an incomplete drain
    // discards the messages that only that device can decrypt.
    pub(super) async fn drain(&self, client: &Client, recovery_key: &str) -> Result<()> {
        if !matches!(self, Self::Present(_)) {
            return Ok(());
        }
        ensure!(
            !recovery_key.is_empty(),
            "enter your current recovery key to collect pending offline room keys"
        );
        let enc = client.encryption();
        let store = enc.secret_storage().open_secret_store(recovery_key).await?;
        let encoded = Zeroizing::new(
            store
                .get_secret(SECRET)
                .await?
                .context("offline device key is missing from recovery")?,
        );
        let raw = Zeroizing::new(base64_decode(&encoded)?);
        let key = DehydratedDeviceKey::from_slice(&raw)?;
        enc.dehydrated_devices().stop();
        enc.dehydrated_devices().rehydrate(&key).await?;
        Ok(())
    }
}

impl super::Actor {
    pub(super) async fn start_offline_device(&self, client: &Client, recovery_key: &str) {
        let result = async {
            let enc = client.encryption();
            let store = enc.secret_storage().open_secret_store(recovery_key).await?;
            enc.dehydrated_devices()
                .start(&store)
                .skip_rehydration()
                .create_new_key()
                .await?;
            let envelope = client
                .account()
                .fetch_account_data(SECRET.into())
                .await?
                .context("missing offline device key")?
                .deserialize_as_unchecked::<Value>()?;
            anyhow::Ok(envelope)
        }
        .await;
        self.handle.edit(|s| match result {
            Ok(envelope) => {
                s.dehydration_envelope = Some(envelope);
                s.dehydration_error.clear();
            }
            Err(e) => {
                s.dehydration_error =
                    format!("Recovery is set up, but the offline device could not start: {e}")
            }
        });
    }
}

pub(super) async fn remove(client: &Client) -> Result<()> {
    if matches!(
        OfflineDevice::fetch(client).await?,
        OfflineDevice::Unsupported
    ) {
        return Ok(());
    }
    client.encryption().dehydrated_devices().delete().await?;
    client
        .account()
        .set_account_data_raw(
            SECRET.into(),
            Raw::new(&json!({"encrypted":{}}))?.cast_unchecked(),
        )
        .await?;
    Ok(())
}

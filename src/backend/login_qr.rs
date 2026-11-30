use anyhow::{Context, Result, ensure};
use futures_util::StreamExt;
use matrix_sdk::{
    Client,
    authentication::oauth::qrcode::{CheckCodeSender, ContinuationMessageSender, GeneratedQrProgress, GrantLoginProgress},
    ruma::api::{FeatureFlag, client::discovery::get_authorization_server_metadata::v1::GrantType},
};
use matrix_sdk_crypto::matrix_sdk_qrcode::qrcode::QrCode;
use serde::Serialize;
use std::{future::IntoFuture, sync::Arc, time::Duration};

use super::{Actor, Backend, verification_qr};

#[derive(Serialize)]
#[serde(tag = "phase", rename_all = "camelCase")]
pub enum Progress {
    Starting,
    Show { #[serde(skip)] image: Arc<gpui::Image> },
    EnterCode { #[serde(skip)] sender: CheckCodeSender },
    Authorize { url: String, #[serde(skip)] resume: Option<ContinuationMessageSender> },
    Syncing,
    Complete,
    Failed { message: String },
}

pub(super) async fn available(client: &Client) -> bool {
    client.encryption().cross_signing_status().await.is_some_and(|s| s.is_complete())
        && client.unstable_features().await.is_ok_and(|flags| flags.contains(&FeatureFlag::from("org.matrix.msc4108")))
        && client.oauth().cached_server_metadata().await.is_ok_and(|meta|
            meta.device_authorization_endpoint.is_some() && meta.grant_types_supported.contains(&GrantType::DeviceCode))
}

impl Actor {
    pub(super) async fn cancel_login_qr(&mut self) {
        if let Some(task) = self.login_qr.take() {
            task.abort();
            let _ = task.await;
        }
        self.handle.edit(|s| s.login_qr = None);
    }

    pub(super) fn grant_login_qr(&mut self, client: &Client) -> Result<()> {
        ensure!(self.login_qr.is_none(), "a QR sign-in is already in progress");
        ensure!(self.handle.state.read().unwrap().can_grant_login, "this session cannot link a new device");
        let client = client.clone();
        let backend = self.handle.clone();
        backend.edit(|s| s.login_qr = Some(Progress::Starting));
        self.login_qr = Some(tokio::spawn(async move {
            tokio::time::timeout(Duration::from_secs(600), grant(&client, &backend))
                .await.context("QR sign-in expired")?
        }));
        Ok(())
    }

    pub(super) async fn check_login_code(&self, code: &str) -> Result<()> {
        ensure!(code.len() == 2 && code.bytes().all(|c| c.is_ascii_digit()), "enter the two digits from the new device");
        let sender = match &self.handle.state.read().unwrap().login_qr {
            Some(Progress::EnterCode { sender }) => sender.clone(),
            _ => anyhow::bail!("no QR sign-in is waiting for a check code"),
        };
        sender.send(code.parse()?).await?;
        Ok(())
    }

    pub(super) async fn login_provider_url(&self) -> Result<String> {
        let (url, resume) = match &mut self.handle.state.write().unwrap().login_qr {
            Some(Progress::Authorize { url, resume }) => (url.clone(), resume.take()),
            _ => anyhow::bail!("no QR sign-in is waiting for authorization"),
        };
        if let Some(resume) = resume {
            resume.confirm().await?;
        }
        Ok(url)
    }
}

async fn grant(client: &Client, backend: &Backend) -> Result<()> {
    let oauth = client.oauth();
    let provider = oauth.cached_server_metadata().await?;
    let grant = oauth.grant_login_with_qr_code().generate();
    let mut progress = grant.subscribe_to_progress();
    let mut grant = grant.into_future();
    loop {
        let next = tokio::select! {
            result = &mut grant => return result.map_err(Into::into),
            Some(step) = progress.next() => step,
        };
        let step = match next {
            GrantLoginProgress::Starting | GrantLoginProgress::Done => continue,
            GrantLoginProgress::EstablishingSecureChannel(GeneratedQrProgress::QrReady(data)) => {
                let image = verification_qr::render(&QrCode::new(data.to_bytes())?)?;
                Progress::Show { image }
            }
            GrantLoginProgress::EstablishingSecureChannel(GeneratedQrProgress::QrScanned(sender)) => Progress::EnterCode { sender },
            GrantLoginProgress::WaitingForAuth { verification_uri, continuation_sender } => {
                // This link arrives from the new device. Only offer the signed-in account's provider.
                ensure!(verification_uri.scheme() == "https" && verification_uri.username().is_empty()
                    && verification_uri.password().is_none()
                    && [provider.issuer.origin(), provider.authorization_endpoint.origin()].contains(&verification_uri.origin()),
                    "the QR sign-in link does not belong to your account provider");
                Progress::Authorize { url: verification_uri.to_string(), resume: Some(continuation_sender) }
            }
            GrantLoginProgress::SyncingSecrets => Progress::Syncing,
        };
        backend.edit(|s| s.login_qr = Some(step));
    }
}

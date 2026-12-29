use super::{Actor, Backend, verification_qr};
use crate::session::NewSession;
use anyhow::{Context, Result, ensure};
use futures_util::StreamExt;
use matrix_sdk::{
    Client,
    authentication::oauth::{
        qrcode::{
            CheckCodeSender, ContinuationMessageSender, GeneratedQrProgress, GrantLoginProgress,
            LoginProgress, Msc4108IntentData, QRCodeGrantLoginError, QRCodeLoginError, QrCodeData,
            QrCodeIntentData,
        },
        registration::{ApplicationType, ClientMetadata, Localized, OAuthGrantType},
    },
    ruma::{
        api::{FeatureFlag, client::discovery::get_authorization_server_metadata::v1::GrantType},
        serde::Raw,
    },
};
use matrix_sdk_crypto::matrix_sdk_qrcode::qrcode::QrCode;
use reqwest::Url;
use serde::Serialize;
use std::{future::IntoFuture, sync::Arc, time::Duration};

const LOGIN_TIMEOUT: Duration = Duration::from_secs(600);

#[derive(Serialize)]
#[serde(tag = "phase", rename_all = "camelCase")]
pub enum Progress {
    Starting,
    Review {
        server: String,
        rendezvous: String,
        #[serde(skip)]
        code: QrCodeData,
    },
    CheckCode {
        code: String,
    },
    ProviderCode {
        code: String,
    },
    Show {
        #[serde(skip)]
        image: Arc<gpui::Image>,
        side: f32,
    },
    EnterCode {
        #[serde(skip)]
        sender: CheckCodeSender,
    },
    CodeMismatch,
    Authorize {
        #[serde(skip)]
        url: String,
        #[serde(skip)]
        resume: Option<ContinuationMessageSender>,
    },
    Syncing,
    Complete,
    Failed {
        message: String,
    },
}

#[derive(Clone, Copy, Default, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Availability {
    #[default]
    Unknown,
    Unsupported,
    MissingKeys,
    Ready,
}

pub(super) async fn availability(client: &Client) -> Availability {
    let Ok(flags) = client.unstable_features().await else {
        return Availability::Unknown;
    };
    if !flags.contains(&FeatureFlag::from("org.matrix.msc4108")) {
        return Availability::Unsupported;
    }
    let Ok(meta) = client.oauth().cached_server_metadata().await else {
        return Availability::Unknown;
    };
    if meta.device_authorization_endpoint.is_none()
        || !meta.grant_types_supported.contains(&GrantType::DeviceCode)
    {
        return Availability::Unsupported;
    }
    if client
        .encryption()
        .cross_signing_status()
        .await
        .is_some_and(|s| s.is_complete())
    {
        Availability::Ready
    } else {
        Availability::MissingKeys
    }
}

impl Actor {
    pub(super) async fn review_login_qr(&self, path: std::path::PathBuf) -> Result<()> {
        ensure!(
            self.account.is_none() && self.login_qr.is_none(),
            "finish or cancel the current session first"
        );
        let progress = tokio::task::spawn_blocking(move || {
            let bytes = verification_qr::read_bytes(&path)?;
            let code = QrCodeData::from_bytes(&bytes).context("this is not a Matrix login code")?;
            let QrCodeIntentData::Msc4108 {
                data: Msc4108IntentData::Reciprocate { server_name },
                rendezvous_url,
            } = code.intent_data()
            else {
                anyhow::bail!("choose a login code displayed by a signed-in device");
            };
            if server_name.contains("://") {
                check_url(&Url::parse(server_name)?)?;
            } else {
                matrix_sdk::ruma::ServerName::parse(server_name.as_str())?;
            }
            check_url(rendezvous_url)?;
            anyhow::Ok(Progress::Review {
                server: server_name.clone(),
                rendezvous: rendezvous_url.origin().ascii_serialization(),
                code,
            })
        })
        .await??;
        self.handle.edit(|s| s.login_qr = Some(progress));
        Ok(())
    }

    pub(super) async fn start_login_qr(&mut self) -> Result<()> {
        ensure!(
            self.account.is_none() && self.login_qr.is_none(),
            "finish or cancel the current session first"
        );
        let (server, code) = match &self.handle.state.read().unwrap().login_qr {
            Some(Progress::Review { server, code, .. }) => (server.clone(), code.clone()),
            _ => anyhow::bail!("scan the login code from your other device first"),
        };
        let session = NewSession::prepare(&self.data, &server, "").await?;
        let client = session.client.clone();
        let backend = self.handle.clone();
        self.qr_session = Some(session);
        self.registration = None;
        self.password_reset = None;
        backend.edit(|s| s.login_qr = Some(Progress::Starting));
        self.login_qr = Some(tokio::spawn(async move {
            tokio::time::timeout(LOGIN_TIMEOUT, scan(&client, &backend, &code))
                .await
                .context("QR sign-in expired")?
        }));
        Ok(())
    }

    async fn discard_qr_session(&mut self) {
        if let Some(session) = self.qr_session.take()
            && session.client.access_token().is_some()
        {
            let _ = session.client.oauth().logout().await;
        }
    }

    pub(super) async fn finish_login_qr(&mut self, result: Result<()>) -> Result<()> {
        self.login_qr = None;
        let progress = match result {
            Ok(()) => {
                if let Some(session) = self.qr_session.take() {
                    self.handle.edit(|s| s.login_qr = None);
                    let account = session.save(&self.data)?;
                    self.attach(account).await;
                    return Ok(());
                }
                Progress::Complete
            }
            Err(error) => {
                self.discard_qr_session().await;
                // The SDK consumed the check sender and closed this grant.
                // Only a new grant can accept another code.
                match error.downcast_ref::<QRCodeGrantLoginError>() {
                    Some(QRCodeGrantLoginError::InvalidCheckCode) => Progress::CodeMismatch,
                    _ => Progress::Failed {
                        message: error.to_string(),
                    },
                }
            }
        };
        self.handle.edit(|s| s.login_qr = Some(progress));
        Ok(())
    }

    pub(super) async fn cancel_login_qr(&mut self) {
        if let Some(task) = self.login_qr.take() {
            task.abort();
            let _ = task.await;
        }
        self.discard_qr_session().await;
        self.handle.edit(|s| s.login_qr = None);
    }

    pub(super) async fn grant_login_qr(&mut self, client: &Client) -> Result<()> {
        ensure!(
            self.login_qr.is_none(),
            "a QR sign-in is already in progress"
        );
        let status = availability(client).await;
        self.handle.edit(|s| s.login_qr_availability = status);
        ensure!(
            status == Availability::Ready,
            "this session cannot link a new device"
        );
        let client = client.clone();
        let backend = self.handle.clone();
        backend.edit(|s| s.login_qr = Some(Progress::Starting));
        self.login_qr = Some(tokio::spawn(async move {
            tokio::time::timeout(LOGIN_TIMEOUT, grant(&client, &backend))
                .await
                .context("QR sign-in expired")?
        }));
        Ok(())
    }

    pub(super) async fn check_login_code(&self, code: &str) -> Result<()> {
        ensure!(
            code.len() == 2 && code.bytes().all(|c| c.is_ascii_digit()),
            "enter the two digits from the new device"
        );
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

fn check_url(url: &Url) -> Result<()> {
    let local = matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"));
    ensure!(
        url.has_host()
            && url.username().is_empty()
            && url.password().is_none()
            && (url.scheme() == "https" || (local && url.scheme() == "http")),
        "the login code needs a secure server address"
    );
    Ok(())
}

async fn scan(client: &Client, backend: &Backend, code: &QrCodeData) -> Result<()> {
    let mut metadata = ClientMetadata::new(
        ApplicationType::Native,
        vec![OAuthGrantType::DeviceCode],
        Localized::new("https://github.com/pbogut/chatrix".parse()?, []),
    );
    metadata.client_name = Some(Localized::new("Chatrix".to_owned(), []));
    let registration = Raw::new(&metadata)?.into();
    let login = client
        .oauth()
        .login_with_qr_code(Some(&registration))
        .scan(code);
    let mut progress = login.subscribe_to_progress();
    let mut login = login.into_future();
    loop {
        let next = tokio::select! {
            result = &mut login => return match result {
                Err(QRCodeLoginError::UnexpectedMessage { .. }) => anyhow::bail!("the other device sent an unexpected sign-in message"),
                other => other.map_err(Into::into),
            },
            Some(step) = progress.next() => step,
        };
        let step = match next {
            LoginProgress::Starting | LoginProgress::Done => continue,
            LoginProgress::EstablishingSecureChannel(check) => Progress::CheckCode {
                code: format!("{:02}", check.check_code),
            },
            LoginProgress::WaitingForToken { user_code } => {
                Progress::ProviderCode { code: user_code }
            }
            LoginProgress::SyncingSecrets => Progress::Syncing,
        };
        backend.edit(|s| s.login_qr = Some(step));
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
            result = &mut grant => return match result {
                Err(QRCodeGrantLoginError::UnexpectedMessage { .. }) => anyhow::bail!("the new device sent an unexpected sign-in message"),
                other => other.map_err(Into::into),
            },
            Some(step) = progress.next() => step,
        };
        let step = match next {
            GrantLoginProgress::Starting | GrantLoginProgress::Done => continue,
            GrantLoginProgress::EstablishingSecureChannel(GeneratedQrProgress::QrReady(data)) => {
                let code = QrCode::new(data.to_bytes())?;
                let side = (code.width() + 8) as f32 * 4.;
                Progress::Show {
                    image: verification_qr::render(&code)?,
                    side,
                }
            }
            GrantLoginProgress::EstablishingSecureChannel(GeneratedQrProgress::QrScanned(
                sender,
            )) => Progress::EnterCode { sender },
            GrantLoginProgress::WaitingForAuth {
                verification_uri,
                continuation_sender,
            } => {
                // This link arrives from the new device. Only offer the signed-in account's provider.
                ensure!(
                    verification_uri.scheme() == "https"
                        && verification_uri.username().is_empty()
                        && verification_uri.password().is_none()
                        && [
                            provider.issuer.origin(),
                            provider.authorization_endpoint.origin()
                        ]
                        .contains(&verification_uri.origin()),
                    "the QR sign-in link does not belong to your account provider"
                );
                Progress::Authorize {
                    url: verification_uri.to_string(),
                    resume: Some(continuation_sender),
                }
            }
            GrantLoginProgress::SyncingSecrets => Progress::Syncing,
        };
        backend.edit(|s| s.login_qr = Some(step));
    }
}

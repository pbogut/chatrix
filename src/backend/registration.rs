use std::path::Path;

use anyhow::{Context, Result, bail, ensure};
use matrix_sdk::ruma::{
    UserId,
    api::client::{
        account::register::v3::Request,
        uiaa::{self, AuthData, AuthType},
    },
};
use serde_json::{Value, json};

use crate::session::NewSession;

pub enum Register {
    Start {
        server: String,
        name: String,
        password: String,
    },
    Continue(String),
    Cancel,
}

pub(super) struct Registration {
    pub session: NewSession,
    request: Request,
    challenge: Option<(AuthType, String)>,
}

impl Registration {
    pub async fn new(data: &Path, server: &str, name: &str, password: String) -> Result<Self> {
        ensure!(!password.is_empty(), "enter a password for the new account");
        let name = name.trim();
        let localpart = if name.starts_with('@') {
            UserId::parse(name)?.localpart().to_owned()
        } else {
            name.to_owned()
        };
        let session = NewSession::prepare(data, server, name).await?;
        let mut request = Request::new();
        request.username = Some(localpart);
        request.password = Some(password);
        request.initial_device_display_name = Some("Chatrix".into());
        request.refresh_token = true;
        Ok(Self {
            session,
            request,
            challenge: None,
        })
    }

    pub async fn advance(&mut self, token: String) -> Result<Option<Value>> {
        if let Some((stage, sid)) = &self.challenge {
            self.request.auth = Some(match stage {
                AuthType::RegistrationToken => {
                    ensure!(!token.trim().is_empty(), "enter the registration token");
                    let mut auth = uiaa::RegistrationToken::new(token.trim().into());
                    auth.session = Some(sid.clone());
                    AuthData::RegistrationToken(auth)
                }
                _ => AuthData::FallbackAcknowledgement(uiaa::FallbackAcknowledgement::new(
                    sid.clone(),
                )),
            });
        }
        let client = &self.session.client;
        loop {
            let Err(error) = client.matrix_auth().register(self.request.clone()).await else {
                return Ok(None);
            };
            let Some(info) = error.as_uiaa_response() else {
                return Err(error.into());
            };
            if let Some(error) = &info.auth_error {
                bail!("{}", error.message);
            }
            let sid = info
                .session
                .as_ref()
                .context("missing registration session")?;
            // Prefer flows that complete here, then the shortest browser flow.
            let remaining = info
                .flows
                .iter()
                .map(|f| {
                    f.stages
                        .iter()
                        .filter(|s| !info.completed.contains(s))
                        .collect::<Vec<_>>()
                })
                .filter(|stages| !stages.is_empty())
                .min_by_key(|stages| {
                    (
                        stages
                            .iter()
                            .filter(|s| !matches!(s, AuthType::Dummy | AuthType::RegistrationToken))
                            .count(),
                        stages.len(),
                    )
                })
                .context("the homeserver did not offer a registration flow")?;
            let stage = remaining[0];
            if *stage == AuthType::Dummy {
                ensure!(
                    !matches!(&self.request.auth, Some(AuthData::Dummy(d)) if d.session.as_ref() == Some(sid)),
                    "the homeserver rejected registration"
                );
                let mut auth = uiaa::Dummy::new();
                auth.session = Some(sid.clone());
                self.request.auth = Some(AuthData::Dummy(auth));
                continue;
            }
            self.challenge = Some((stage.clone(), sid.clone()));
            if *stage == AuthType::RegistrationToken {
                return Ok(Some(json!({"token":true})));
            }
            let mut url = client.homeserver().join("/_matrix/client/v3/auth/")?;
            url.path_segments_mut().unwrap().pop_if_empty().extend([
                stage.as_str(),
                "fallback",
                "web",
            ]);
            url.query_pairs_mut().append_pair("session", sid);
            return Ok(Some(json!({"url":url.as_str()})));
        }
    }
}

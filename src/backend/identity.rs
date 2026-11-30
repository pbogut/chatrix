use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client,
    encryption::{CrossSigningResetAuthType, recovery::IdentityResetHandle},
    ruma::api::client::uiaa::{self, AuthData, AuthType},
};
use serde_json::{Value, json};

fn accepts_password(info: &uiaa::UiaaInfo) -> bool {
    info.flows.iter().any(|flow| {
        flow.stages
            .iter()
            .all(|stage| stage == &AuthType::Password || info.completed.contains(stage))
    })
}

pub(super) fn challenge(client: &Client, handle: &IdentityResetHandle) -> Result<Value> {
    match handle.auth_type() {
        CrossSigningResetAuthType::OAuth(info) => Ok(json!({"url":info.approval_url.as_str()})),
        CrossSigningResetAuthType::Uiaa(auth) => {
            let info = auth.auth_info();
            if accepts_password(info) {
                return Ok(json!({"password":true}));
            }
            let stage = info
                .flows
                .iter()
                .flat_map(|f| &f.stages)
                .find(|stage| !info.completed.contains(stage))
                .context("homeserver returned an empty authentication challenge")?;
            let mut url = client.homeserver().join("/_matrix/client/v3/auth/")?;
            url.path_segments_mut().unwrap().pop_if_empty().extend([
                stage.as_str(),
                "fallback",
                "web",
            ]);
            url.query_pairs_mut().append_pair("session", auth.session());
            Ok(json!({"url":url.as_str()}))
        }
    }
}

impl super::Actor {
    pub(super) async fn reset_identity(
        &mut self,
        client: &Client,
        response: Option<String>,
    ) -> Result<Value> {
        if let Some(password) = response {
            let handle = self
                .identity_reset
                .as_ref()
                .context("start the identity reset first")?;
            let auth = match handle.auth_type() {
                CrossSigningResetAuthType::OAuth(info) => info.as_auth_data(),
                CrossSigningResetAuthType::Uiaa(info) if accepts_password(info.auth_info()) => {
                    ensure!(!password.is_empty(), "enter your account password");
                    let user = client.user_id().context("signed out")?;
                    info.as_password_auth_data(
                        uiaa::UserIdentifier::Matrix(uiaa::MatrixUserIdentifier::new(
                            user.to_string(),
                        )),
                        password,
                    )
                }
                CrossSigningResetAuthType::Uiaa(info) => AuthData::FallbackAcknowledgement(
                    uiaa::FallbackAcknowledgement::new(info.session().into()),
                ),
            };
            handle.reset(auth).await?;
            self.identity_reset = None;
        } else if self.identity_reset.is_none() {
            super::dehydration::remove(client).await?;
            self.identity_reset = client.encryption().recovery().reset_identity().await?;
            self.handle.edit(|s| {
                s.dehydration_envelope = None;
                s.dehydration_error.clear();
            });
        }
        self.identity_reset
            .as_ref()
            .map(|h| challenge(client, h))
            .transpose()
            .map(|v| v.unwrap_or(Value::Null))
    }
}

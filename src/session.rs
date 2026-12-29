use std::{
    fs,
    path::{Path, PathBuf},
    sync::Arc,
};

use anyhow::{Context, Result, ensure};
use matrix_sdk::{
    Client, ClientBuilder,
    authentication::{
        AuthSession,
        matrix::MatrixSession,
        oauth::{ClientId, OAuthSession, UserSession},
    },
    ruma::{OwnedDeviceId, UserId, api::client::{
        discovery::get_authorization_server_metadata::v1::AuthorizationServerMetadata, uiaa,
    }},
};
use serde::{Deserialize, Serialize};

use crate::config::write_file;

pub(crate) mod client_information;
mod password;
pub(crate) use password::{PasswordContext, PasswordPolicy};
pub(crate) mod pushers;
mod search;
mod tokens;

#[derive(Serialize, Deserialize)]
struct SavedSession {
    server: String,
    store: String,
    passphrase: String,
    session: MatrixSession,
    #[serde(default)]
    guest: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    oauth_client_id: Option<ClientId>,
}

pub struct Account {
    pub client: Client,
    pub guest: bool,
    pub directory: PathBuf,
    pub trusted_recipients_only: Option<bool>,
    pub persistent_search: bool,
    pub event_indexing: Option<bool>,
    pub search_error: Option<String>,
    failed_index: Option<search::FailedIndex>,
    session_file: Arc<tokens::SessionFile>,
}

pub struct NewSession {
    pub client: Client,
    guest: bool,
    directory: tempfile::TempDir,
    passphrase: String,
}

pub struct BrowserCallback {
    session: NewSession,
    register: bool,
    login: BrowserResponse,
}

enum BrowserResponse {
    Matrix(matrix_sdk::authentication::matrix::LoginBuilder),
    OAuth(matrix_sdk::utils::UrlOrQuery),
}

impl BrowserCallback {
    pub async fn sign_in(self, data: &Path) -> Result<Arc<Account>> {
        match self.login {
            BrowserResponse::Matrix(login) => {
                login
                    .request_refresh_token()
                    .initial_device_display_name("Chatrix")
                    .send()
                    .await?;
            }
            BrowserResponse::OAuth(query) => {
                self.session.client.oauth().finish_login(query).await?
            }
        }
        if self.register {
            self.session.save_registration(data)
        } else {
            self.session.save(data)
        }
    }
}

pub type BrowserLogin = tokio::task::JoinHandle<Result<BrowserCallback>>;

pub enum BrowserFlow {
    Open(String, BrowserLogin),
    PasswordRegistration(String),
}

impl NewSession {
    pub async fn browser_login(
        data: &Path,
        server: &str,
        user: &str,
        register: bool,
    ) -> Result<BrowserFlow> {
        use matrix_sdk::{
            authentication::oauth::registration::{
                ApplicationType, ClientMetadata, Localized, OAuthGrantType,
            },
            ruma::api::client::{
                discovery::get_authorization_server_metadata::v1::Prompt,
                session::get_login_types::v3::LoginType,
            },
            ruma::serde::Raw,
            utils::{UrlOrQuery, local_server::LocalServerBuilder},
        };
        let session = Self::prepare(data, server, user).await?;
        let oauth = session.client.oauth();
        let dynamic_registration = match oauth.cached_server_metadata().await {
            Ok(metadata) => {
                if register {
                    ensure!(
                        metadata.prompt_values_supported.contains(&Prompt::Create),
                        "this provider does not offer account creation"
                    );
                    ensure!(
                        metadata.registration_endpoint.is_some(),
                        "this provider does not offer dynamic client registration"
                    );
                }
                metadata.registration_endpoint.is_some()
            }
            Err(error) if register && error.is_not_supported() => {
                return Ok(BrowserFlow::PasswordRegistration(
                    session.client.homeserver().to_string(),
                ));
            }
            Err(error) if error.is_not_supported() => false,
            Err(error) => return Err(error.into()),
        };
        let (mut redirect, listener) = LocalServerBuilder::new().spawn().await?;
        let callback = async move {
            tokio::time::timeout(std::time::Duration::from_secs(600), listener.into_future())
                .await
                .context("browser sign-in timed out")?
                .context("browser sign-in was cancelled")
        };
        if dynamic_registration {
            let mut metadata = ClientMetadata::new(
                ApplicationType::Native,
                vec![OAuthGrantType::AuthorizationCode {
                    redirect_uris: vec![redirect.clone()],
                }],
                Localized::new("https://github.com/pbogut/chatrix".parse()?, []),
            );
            metadata.client_name = Some(Localized::new("Chatrix".to_owned(), []));
            let mut login = oauth.login(redirect, None, Some(Raw::new(&metadata)?.into()), None);
            if register {
                login = login.prompt(vec![Prompt::Create]);
            } else if let Ok(id) = UserId::parse(user.trim()) {
                login = login.user_id_hint(&id);
            }
            let auth = login.build().await?;
            return Ok(BrowserFlow::Open(
                auth.url.to_string(),
                tokio::spawn(async move {
                    Ok(BrowserCallback {
                        session,
                        register,
                        login: BrowserResponse::OAuth(callback.await?.into()),
                    })
                }),
            ));
        }
        let auth = session.client.matrix_auth();
        let flows = auth.get_login_types().await?.flows;
        ensure!(
            flows.iter().any(|flow| matches!(flow, LoginType::Sso(_))),
            "this homeserver does not offer browser SSO or dynamic OAuth registration"
        );
        let state = matrix_sdk::ruma::TransactionId::new();
        redirect
            .query_pairs_mut()
            .append_pair("state", state.as_str());
        let url = auth.get_sso_login_url(redirect.as_str(), None).await?;
        let finish = async move {
            let query = callback.await?;
            redirect.set_query(Some(&query.0));
            ensure!(
                redirect
                    .query_pairs()
                    .filter(|(k, _)| k == "state")
                    .map(|(_, v)| v)
                    .eq([state.as_str()]),
                "browser sign-in did not match this request"
            );
            let login = session
                .client
                .matrix_auth()
                .login_with_sso_callback(UrlOrQuery::Url(redirect))?;
            Ok(BrowserCallback {
                session,
                register: false,
                login: BrowserResponse::Matrix(login),
            })
        };
        Ok(BrowserFlow::Open(url, tokio::spawn(finish)))
    }

    pub async fn prepare(data: &Path, server: &str, user: &str) -> Result<Self> {
        ensure!(
            !data.join("session.json").exists(),
            "sign out of the current session first"
        );
        fs::create_dir_all(data)?;
        let directory = tempfile::Builder::new()
            .prefix("device-")
            .tempdir_in(data)?;
        let passphrase = matrix_sdk::ruma::TransactionId::new().to_string();
        let server = login_server(server, user)?;
        let client = build(
            Client::builder().server_name_or_homeserver_url(server),
            directory.path(),
            &passphrase,
            true,
        )
        .await?;
        Ok(Self {
            client,
            guest: false,
            directory,
            passphrase,
        })
    }

    pub fn save_registration(self, data: &Path) -> Result<Arc<Account>> {
        crate::updates::mark_registration(self.directory.path())?;
        self.save(data)
    }

    pub async fn guest(data: &Path, server: &str) -> Result<Arc<Account>> {
        use matrix_sdk::ruma::api::client::account::register::{self, RegistrationKind};
        let mut session = Self::prepare(data, server, "").await?;
        let mut request = register::v3::Request::new();
        request.kind = RegistrationKind::Guest;
        request.initial_device_display_name = Some("Chatrix guest".into());
        session.client.matrix_auth().register(request).await?;
        session.guest = true;
        session.save(data)
    }

    pub fn save(self, data: &Path) -> Result<Arc<Account>> {
        let (session, oauth_client_id) =
            match self.client.session().context("no authenticated session")? {
                AuthSession::Matrix(session) => (session, None),
                AuthSession::OAuth(oauth) => (
                    MatrixSession {
                        meta: oauth.user.meta,
                        tokens: oauth.user.tokens,
                    },
                    Some(oauth.client_id),
                ),
                _ => anyhow::bail!("unsupported session type"),
            };
        let saved = SavedSession {
            server: self.client.homeserver().to_string(),
            store: self
                .directory
                .path()
                .file_name()
                .unwrap()
                .to_string_lossy()
                .into_owned(),
            session,
            guest: self.guest,
            oauth_client_id,
            passphrase: self.passphrase,
        };
        let session_file = tokens::SessionFile::watch(&self.client, data)?;
        write_file(&data.join("session.json"), &serde_json::to_vec(&saved)?)?;
        Ok(Arc::new(Account {
            client: self.client,
            guest: self.guest,
            directory: self.directory.keep(),
            trusted_recipients_only: None,
            persistent_search: false,
            event_indexing: None,
            search_error: None,
            failed_index: None,
            session_file,
        }))
    }
}

impl Account {
    pub fn request_cache_reload(&self) -> Result<()> {
        write_file(&self.directory.join("reload-timelines"), b"")
    }
    pub fn change_search_storage(&self, enabled: bool) -> Result<()> {
        ensure!(!self.guest && (!enabled || self.search_error.is_none()), "search storage changed");
        ensure!(!enabled || self.event_indexing != Some(false), "enable local message search first");
        if self.search_error.is_some() {
            let failed = self.failed_index.as_ref().context("Search storage is unavailable.")?;
            failed.check(&self.directory, self.event_indexing)
                .map_err(|_| anyhow::anyhow!("Could not remove the search index. Restart Chatrix to check it again."))?;
        }
        search::configure(&self.directory, enabled).map_err(|_| anyhow::anyhow!("Could not change search storage. Check device storage and restart Chatrix."))
    }

    pub fn can_reset_search_index(&self) -> bool {
        !self.guest && self.failed_index.is_some()
    }

    pub async fn reset_search_index(&self) -> Result<()> {
        ensure!(self.can_reset_search_index(), "No failed search index to reset.");
        let failed = self.failed_index.clone().context("Search index changed")?;
        let store = self.directory.clone();
        let choice = self.event_indexing;
        ensure!(
            matches!(tokio::task::spawn_blocking(move || failed.reset(&store, choice)).await, Ok(Ok(()))),
            "Could not reset the search index. Check device storage and permissions, then restart Chatrix to check the index again."
        );
        Ok(())
    }

    pub fn change_event_indexing(&self, choice: Option<bool>) -> Result<()> {
        search::set_choice(&self.directory, choice)
    }

    // The SDK selects recipients when building the client. Pause queued sends
    // before committing the new policy and resume them on the restored client.
    pub async fn change_trusted_recipients(&self, enabled: Option<bool>) -> Result<()> {
        let marker = self.directory.join("verified-recipients-only");
        let queue = self.client.send_queue();
        let was_enabled = queue.is_enabled();
        queue.set_enabled(false).await;
        let saved = if let Some(enabled) = enabled {
            write_file(&marker, if enabled { b"true" } else { b"false" })
        } else {
            fs::remove_file(marker).map_err(Into::into)
        };
        if saved.is_err() && was_enabled {
            queue.set_enabled(true).await;
        }
        saved
    }

    pub async fn identifiers(
        &self,
        medium: matrix_sdk::ruma::thirdparty::Medium,
    ) -> Result<Vec<String>> {
        let account = self.client.account();
        let addresses: Vec<_> = account
            .get_3pids()
            .await?
            .threepids
            .into_iter()
            .filter(|id| id.medium == medium)
            .map(|id| id.address)
            .collect();
        Ok(addresses)
    }

    pub async fn transfer_room_keys(
        &self,
        path: PathBuf,
        passphrase: String,
        export: bool,
    ) -> Result<String> {
        ensure!(!passphrase.is_empty(), "enter the file passphrase");
        let encryption = self.client.encryption();
        if export {
            let parent = path.parent().context("no destination directory")?;
            let file = tempfile::NamedTempFile::new_in(parent)?;
            encryption
                .export_room_keys(file.path().to_owned(), &passphrase, |_| true)
                .await?;
            file.as_file().sync_all()?;
            file.persist(path)?;
            Ok("Room keys exported".into())
        } else {
            ensure!(fs::metadata(&path)?.is_file(), "select a regular file");
            let result = encryption.import_room_keys(path, &passphrase).await?;
            Ok(format!(
                "Imported {} of {} room keys",
                result.imported_count, result.total_count
            ))
        }
    }
    pub(crate) async fn capabilities(&self) -> Result<matrix_sdk::ruma::api::client::discovery::get_capabilities::v3::Capabilities> {
        use matrix_sdk::ruma::api::client::discovery::get_capabilities::v3::Request;
        Ok(self.client.send(Request::new()).await?.capabilities)
    }

    pub async fn change_password(&self, current: String, new: String, policy: &PasswordPolicy) -> Result<()> {
        use matrix_sdk::ruma::api::client::account::change_password::v3::Request;
        ensure!(!self.guest, "sign in to change your password");
        ensure!(
            !current.is_empty() && !new.is_empty(),
            "enter both passwords"
        );
        let user = self.client.user_id().context("signed out")?;
        policy.validate(PasswordContext::Account(user.to_owned()), &new).await?;
        ensure!(
            self.capabilities().await?.change_password.enabled,
            "this homeserver does not allow password changes"
        );
        let mut auth = uiaa::Password::new(
            uiaa::UserIdentifier::Matrix(uiaa::MatrixUserIdentifier::new(user.to_string())),
            current,
        );
        let mut request = Request::new(new);
        request.logout_devices = false;
        request.auth = Some(uiaa::AuthData::Password(auth.clone()));
        if let Err(error) = self.client.send(request.clone()).await {
            let Some(info) = error.as_uiaa_response() else {
                return Err(error.into());
            };
            ensure!(
                info.auth_error.is_none(),
                "the homeserver rejected the current password"
            );
            ensure!(
                info.session.is_some()
                    && info.flows.iter().any(|f| f
                        .stages
                        .iter()
                        .all(|s| s == &uiaa::AuthType::Password || info.completed.contains(s))),
                "this homeserver requires another authentication method"
            );
            auth.session.clone_from(&info.session);
            request.auth = Some(uiaa::AuthData::Password(auth));
            self.client.send(request).await?;
        }
        Ok(())
    }
    pub(crate) fn can_verify_session(&self, device: &matrix_sdk::encryption::identities::Device) -> bool {
        Some(device.device_id()) != self.client.device_id()
            && !device.is_dehydrated()
            && !device.is_verified_with_cross_signing()
    }

    // On a fresh session we haven't trusted our identity yet. Look for its
    // signature on another device, then ask the user to compare both screens.
    pub(crate) fn can_verify_current(&self, device: &matrix_sdk::encryption::identities::Device) -> bool {
        Some(device.device_id()) != self.client.device_id()
            && !device.is_dehydrated()
            && device.curve25519_key().is_some()
            && device.is_cross_signed_by_owner()
    }

    async fn session_manager(&self) -> Result<Option<AuthorizationServerMetadata>> {
        match self.client.oauth().cached_server_metadata().await {
            Ok(metadata) => Ok(metadata.account_management_uri.is_some().then_some(metadata)),
            Err(error) if error.is_not_supported() => Ok(None),
            Err(error) => Err(error).context("Could not check the account provider. Refresh sessions to try again."),
        }
    }

    pub async fn devices(&self, language: crate::desktop::Language) -> Result<serde_json::Value> {
        use matrix_sdk::ruma::api::client::discovery::get_authorization_server_metadata::v1::AccountManagementActionData;
        let user = self.client.user_id().context("signed out")?;
        // A completed comparison can precede the sync carrying the new
        // signature. Read fresh keys before applying the Sessions filter.
        let encryption = self.client.encryption();
        encryption.request_user_identity(user).await?;
        let keys = encryption.get_user_devices(user).await?;
        let mut devices = self.client.devices().await?.devices;
        let metadata = self.session_manager().await?;
        // A failed push lookup must not prevent verification or sign-out.
        // Don't guess which notification setting a device uses on failure.
        let switches = pushers::Switches::load(&self.client).await;
        fn session_name(d: &matrix_sdk::ruma::api::client::device::Device) -> &str {
            d.display_name.as_deref().filter(|name| !name.is_empty())
                .unwrap_or(d.device_id.as_str())
        }
        let locale = match language {
            crate::desktop::Language::En => icu_locale_core::locale!("en"),
            crate::desktop::Language::Pl => icu_locale_core::locale!("pl"),
        };
        let collator = icu_collator::Collator::try_new(locale.into(), Default::default())?;
        devices.sort_by(|a, b| {
            b.last_seen_ts
                .cmp(&a.last_seen_ts)
                .then_with(|| collator.compare(session_name(a), session_name(b)))
                .then(a.device_id.cmp(&b.device_id))
        });
        let mut rows = Vec::with_capacity(devices.len());
        let single_offline = keys.devices().filter(|d| d.is_dehydrated()).count() == 1;
        for d in devices {
            let key = keys.get(&d.device_id);
            let verified = key.as_ref().is_some_and(|k| k.is_verified_with_cross_signing());
            let offline = key.as_ref().is_some_and(|k| k.is_dehydrated());
            if single_offline && offline && verified {
                continue;
            }
            let event_type = client_information::event_type(d.device_id.as_str());
            let info = self.client.account()
                .account_data_raw(event_type.as_str().into()).await?
                .map(|raw| raw.deserialize_as_unchecked::<serde_json::Value>())
                .transpose()?
                .unwrap_or_default();
            let id = d.device_id.as_str();
            let status = match &switches {
                Err(_) => Err(anyhow::anyhow!("Could not load notification settings. Refresh sessions to try again.")),
                Ok(switches) => switches.status(&self.client, id).await,
            };
            let push_error = status.as_ref().err().map(ToString::to_string);
            let (notifications, target) = status.unwrap_or_default();
            rows.push(serde_json::json!({
            "id":d.device_id, "name":d.display_name, "ip":d.last_seen_ip,
            "appName":info["name"].as_str(), "appVersion":info["version"].as_str(), "appUrl":info["url"].as_str(),
            "manageSession":metadata.as_ref().and_then(|m| m.account_management_url_with_action(
                AccountManagementActionData::DeviceView((&*d.device_id).into()))),
            "lastSeen":d.last_seen_ts, "current":self.client.device_id() == Some(&d.device_id),
            // A session with no published device keys belongs in Unverified,
            // but cannot accept a verification request.
            "verified":verified, "canVerify":key.as_ref().is_some_and(|k| self.can_verify_session(k)),
            "canVerifyCurrent":key.as_ref().is_some_and(|k| self.can_verify_current(k)),
            "notifications":notifications, "notificationTarget":target, "pushError":push_error,
            }));
        }
        Ok(rows.into())
    }

    pub async fn remove_devices(&self, ids: Vec<String>, password: String) -> Result<()> {
        ensure!(!ids.is_empty(), "select a session");
        ensure!(self.session_manager().await?.is_none(), "manage sessions with your account provider");
        let ids: Vec<OwnedDeviceId> = ids.into_iter().map(Into::into).collect();
        ensure!(
            ids.iter()
                .all(|id| Some(id.as_ref()) != self.client.device_id()),
            "use Sign out to end the current session"
        );
        if let Err(error) = self.client.delete_devices(&ids, None).await {
            let Some(info) = error.as_uiaa_response() else {
                return Err(error.into());
            };
            ensure!(
                info.flows.iter().any(|flow| flow
                    .stages
                    .iter()
                    .all(|stage| stage == &uiaa::AuthType::Password
                        || info.completed.contains(stage))),
                "this server requires another authentication method to sign out devices"
            );
            let user = self.client.user_id().context("signed out")?;
            let mut auth = uiaa::Password::new(
                uiaa::UserIdentifier::Matrix(uiaa::MatrixUserIdentifier::new(user.to_string())),
                password,
            );
            auth.session.clone_from(&info.session);
            if let Err(error) = self
                .client
                .delete_devices(&ids, Some(uiaa::AuthData::Password(auth)))
                .await
            {
                if error
                    .as_uiaa_response()
                    .is_some_and(|info| info.auth_error.is_some())
                {
                    anyhow::bail!("the homeserver rejected the current password");
                }
                return Err(error.into());
            }
        }
        Ok(())
    }
    pub async fn restore(data: &Path, advanced_encryption: bool) -> Result<Option<Arc<Self>>> {
        let file = data.join("session.json");
        let bytes = match fs::read(file) {
            Ok(bytes) => bytes,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(err) => return Err(err.into()),
        };
        let saved: SavedSession =
            serde_json::from_slice(&bytes).context("invalid saved Matrix session")?;
        ensure!(
            saved.store.starts_with("device-")
                && saved
                    .store
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-'),
            "invalid session store"
        );
        let directory = data.join(&saved.store);
        ensure!(directory.is_dir(), "the device crypto store is missing");
        let trusted_recipients_only = recipient_choice(&directory)?;
        let mut builder = Client::builder().homeserver_url(&saved.server);
        if advanced_encryption && trusted_recipients_only == Some(true) {
            builder = builder.with_room_key_recipient_strategy(
                matrix_sdk_crypto::CollectStrategy::OnlyTrustedDevices,
            );
        }
        let mut failed_index = None;
        let (event_indexing, persistent_search, search_error) = match search::choice(&directory) {
            Err(_) => {
                builder = builder.search_index_store(matrix_sdk::search_index::SearchIndexStoreKind::Disabled);
                (Some(false), false, Some("Could not read the local search preference.".into()))
            }
            Ok(Some(false)) => {
                builder = builder.search_index_store(matrix_sdk::search_index::SearchIndexStoreKind::Disabled);
                let error = search::disable(&directory).err().map(|_| "Could not remove the saved index.".into());
                (Some(false), false, error)
            }
            Ok(choice) => {
                let store = directory.clone();
                match tokio::task::spawn_blocking(move || search::restore(&store)).await {
                    Ok(Ok(Some(store))) => {
                        builder = builder.search_index_store(store).with_enable_automatic_back_pagination(true);
                        (choice, true, None)
                    }
                    Ok(Ok(None)) => (choice, false, None),
                    _ => {
                        failed_index = search::FailedIndex::capture(&directory).ok();
                        let error = if failed_index.is_some() {
                            "Saved message search is unavailable. New messages are indexed in memory."
                        } else {
                            "Could not access search storage. Check permissions and restart to retry."
                        };
                        (choice, false, Some(error.into()))
                    }
                }
            }
        };
        let client = build(builder, &directory, &saved.passphrase, advanced_encryption).await?;
        let session_file = tokens::SessionFile::watch(&client, data)?;
        let marker = directory.join("reload-timelines");
        let reload = marker.try_exists()?;
        if reload {
            // restore_session loads this token into memory. Removing it first
            // makes the new client request a fresh initial sync.
            client
                .state_store()
                .remove_kv_data(matrix_sdk::store::StateStoreDataKey::SyncToken)
                .await?;
        }
        let session: AuthSession = match saved.oauth_client_id {
            Some(client_id) => OAuthSession {
                client_id,
                user: UserSession {
                    meta: saved.session.meta,
                    tokens: saved.session.tokens,
                },
            }
            .into(),
            None => saved.session.into(),
        };
        match session {
            AuthSession::Matrix(session) if saved.guest => {
                client.matrix_auth().restore_guest_session(session).await?;
            }
            session => client.restore_session(session).await?,
        }
        if reload {
            client
                .event_cache()
                .context("timeline cache unavailable")?
                .clear_all_rooms()
                .await?;
            fs::remove_file(marker)?;
        }
        Ok(Some(Arc::new(Self {
            client,
            guest: saved.guest,
            directory,
            trusted_recipients_only,
            persistent_search,
            event_indexing,
            search_error,
            failed_index,
            session_file,
        })))
    }

    pub async fn login(data: &Path, server: &str, user: &str, password: &str) -> Result<Arc<Self>> {
        ensure!(!user.trim().is_empty(), "enter your Matrix ID");
        let session = NewSession::prepare(data, server, user).await?;
        session
            .client
            .matrix_auth()
            .login_username(user.trim(), password)
            .request_refresh_token()
            .initial_device_display_name("Chatrix")
            .send()
            .await?;
        session.save(data)
    }

    pub async fn logout(&self) -> Result<()> {
        if let Err(error) = self.client.logout().await
            && !matches!(
                error.client_api_error_kind(),
                Some(matrix_sdk::ruma::api::error::ErrorKind::UnknownToken { .. })
            )
            && !(self.guest && matches!(
                error.client_api_error_kind(),
                Some(matrix_sdk::ruma::api::error::ErrorKind::GuestAccessForbidden)
            ))
        {
            return Err(error.into());
        }
        Ok(())
    }

    pub fn forget_session(&self) -> Result<()> {
        self.session_file.forget()
    }

    pub async fn enable_recovery(
        &self,
        password: String,
        key: &matrix_sdk_crypto::secret_storage::SecretStorageKey,
    ) -> Result<String> {
        let enc = self.client.encryption();
        if let Err(e) = enc.bootstrap_cross_signing_if_needed(None).await {
            let Some(info) = e.as_uiaa_response() else {
                return Err(e.into());
            };
            let user = self.client.user_id().context("signed out")?;
            let mut auth = uiaa::Password::new(
                uiaa::UserIdentifier::Matrix(uiaa::MatrixUserIdentifier::new(user.to_string())),
                password,
            );
            auth.session.clone_from(&info.session);
            enc.bootstrap_cross_signing(Some(uiaa::AuthData::Password(auth)))
                .await?;
        }
        Ok(enc
            .recovery()
            .enable()
            .with_key(key)
            .wait_for_backups_to_upload()
            .await?)
    }
}

fn login_server(server: &str, user: &str) -> Result<String> {
    let server = server.trim();
    let user = user.trim();
    if !server.is_empty() {
        return Ok(server.to_owned());
    }
    if user.starts_with('@') {
        return Ok(UserId::parse(user)
            .context("invalid Matrix ID")?
            .server_name()
            .to_string());
    }
    Ok("matrix.org".into())
}

fn recipient_choice(directory: &Path) -> Result<Option<bool>> {
    match fs::read(directory.join("verified-recipients-only")) {
        // Earlier versions used an empty file for verified-only delivery.
        Ok(bytes) if bytes.is_empty() => Ok(Some(true)),
        Ok(bytes) => Ok(Some(serde_json::from_slice(&bytes).context("invalid recipient setting")?)),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}

async fn build(builder: ClientBuilder, store: &Path, passphrase: &str, advanced_encryption: bool) -> Result<Client> {
    Ok(builder
        .handle_refresh_tokens()
        // Keep locally computed counts (including decrypted mentions) on
        // the same timeline as the server's room notification counts.
        .with_threading_support(matrix_sdk::ThreadingSupport::Enabled { with_subscriptions: false })
        .with_encryption_settings(matrix_sdk::encryption::EncryptionSettings {
            ignore_room_recipient_overrides: !advanced_encryption,
            backup_download_strategy: matrix_sdk::encryption::BackupDownloadStrategy::OneShot,
            ..Default::default()
        })
        .sqlite_store(store, Some(passphrase))
        .build()
        .await?)
}

#[cfg(test)]
mod tests {
    use super::login_server;

    #[test]
    fn old_recipient_marker_still_requires_verified_devices() -> anyhow::Result<()> {
        let dir = tempfile::tempdir()?;
        let marker = dir.path().join("verified-recipients-only");
        std::fs::write(&marker, b"")?;
        assert_eq!(super::recipient_choice(dir.path())?, Some(true));
        std::fs::write(marker, b"invalid")?;
        assert!(super::recipient_choice(dir.path()).is_err());
        Ok(())
    }

    #[test]
    fn login_uses_the_matrix_id_domain_unless_overridden() {
        assert_eq!(
            login_server("", " @user:example.org:8448 ").unwrap(),
            "example.org:8448"
        );
        assert_eq!(
            login_server("https://home.example", "@user:example.org").unwrap(),
            "https://home.example"
        );
        assert_eq!(login_server("", "alice").unwrap(), "matrix.org");
        assert!(login_server("", "@invalid").is_err());
    }
}

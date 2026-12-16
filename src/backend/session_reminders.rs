use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use std::time::Duration;

use anyhow::Result;
use futures_util::StreamExt;
use matrix_sdk::Client;

use super::Backend;

const FILE: &str = "unverified-session-snooze.json";
const WEEK: i64 = 7 * 24 * 60 * 60;

#[derive(Clone, PartialEq)]
pub enum SessionReminder {
    New { id: String, name: String },
    Existing(Vec<String>),
}

#[derive(Default)]
pub struct Reminders {
    known_at_start: BTreeSet<String>,
    unsigned: BTreeMap<String, String>,
    trusted: bool,
    pub trust_revision: u64,
    dismissed: BTreeSet<String>,
    snoozed_until: i64,
}

impl Reminders {
    pub fn current(&self) -> Option<SessionReminder> {
        let mut existing = Vec::new();
        for (id, name) in &self.unsigned {
            if self.dismissed.contains(id) {
                continue;
            }
            if !self.known_at_start.contains(id) {
                return Some(SessionReminder::New { id: id.clone(), name: name.clone() });
            }
            existing.push(id.clone());
        }
        (self.trusted && !existing.is_empty() && chrono::Utc::now().timestamp() >= self.snoozed_until)
            .then_some(SessionReminder::Existing(existing))
    }

    pub(super) fn dismiss(&mut self, reminder: SessionReminder, later: bool, directory: &Path) -> Result<()> {
        match reminder {
            SessionReminder::Existing(_) if later => {
                let until = chrono::Utc::now().timestamp() + WEEK;
                crate::config::write_file(&directory.join(FILE), &serde_json::to_vec(&until)?)?;
                self.snoozed_until = until;
            }
            SessionReminder::Existing(ids) => self.dismissed.extend(ids),
            SessionReminder::New { id, .. } => { self.dismissed.insert(id); }
        }
        Ok(())
    }
}

pub(super) async fn watch(client: Client, handle: Backend, directory: &Path) -> Result<()> {
    let user = client.user_id().unwrap();
    let own = client.device_id().unwrap();
    let encryption = client.encryption();
    let mut changes = std::pin::pin!(encryption.devices_stream().await?);
    // On a fresh login the crypto store may still be empty. Take the baseline
    // only after the server has returned the account's existing devices.
    while encryption.request_user_identity(user).await.is_err() {
        tokio::time::sleep(Duration::from_secs(30)).await;
    }
    let devices = encryption.get_user_devices(user).await?;
    let snoozed_until = match std::fs::read(directory.join(FILE)) {
        Ok(bytes) => serde_json::from_slice(&bytes)?,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => 0,
        Err(e) => return Err(e.into()),
    };
    handle.edit(|s| {
        if s.device == own.as_str() {
            s.session_reminders.known_at_start = devices.keys().map(ToString::to_string).collect();
            s.session_reminders.snoozed_until = snoozed_until;
        }
    });
    let mut verified = BTreeSet::new();
    loop {
        let devices = encryption.get_user_devices(user).await?;
        let mut unsigned = BTreeMap::new();
        if encryption.cross_signing_status().await.is_some_and(|s| s.is_complete()) {
            for device in devices.devices() {
                if device.device_id() != own && !device.is_dehydrated() && !device.is_verified_with_cross_signing() {
                    unsigned.insert(device.device_id().to_string(), device.display_name().unwrap_or("").to_owned());
                }
            }
        }
        // A signature may arrive after the comparison screen has closed.
        // Notify Sessions only when trust changes, not on every keys query.
        let next: BTreeSet<_> = devices.devices().filter(|d| d.is_verified_with_cross_signing())
            .map(|d| d.device_id().to_string()).collect();
        handle.edit(|s| {
            if s.device == own.as_str() {
                s.session_reminders.unsigned = unsigned;
                s.session_reminders.trusted = next.contains(own.as_str());
                if next != verified {
                    s.session_reminders.trust_revision += 1;
                }
            }
        });
        verified = next;
        // Key import, device deletion and an expired snooze need not produce
        // a device-update event. Recheck those against the local crypto store.
        let recheck = tokio::time::sleep(Duration::from_secs(30));
        tokio::pin!(recheck);
        loop {
            tokio::select! {
                _ = &mut recheck => break,
                update = changes.next() => match update {
                    Some(u) if u.new.contains_key(user) || u.changed.contains_key(user) => break,
                    Some(_) => continue,
                    None => return Ok(()),
                }
            }
        }
    }
}

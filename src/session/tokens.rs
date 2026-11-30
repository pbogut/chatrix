use std::{
    fs,
    path::Path,
    sync::{Arc, Mutex},
};

use anyhow::{Context, Result, ensure};
use matrix_sdk::Client;

use super::SavedSession;
use crate::config::write_file;

/// Token rotation and sign-out both replace or remove the same session file.
pub(super) struct SessionFile {
    path: std::path::PathBuf,
    active: Mutex<bool>,
}

impl SessionFile {
    pub(super) fn watch(client: &Client, data: &Path) -> Result<Arc<Self>> {
        let file = Arc::new(Self {
            path: data.join("session.json"),
            active: Mutex::new(true),
        });
        let reload = file.clone();
        let save = file.clone();
        client.set_session_callbacks(
            Box::new(move |client| {
                let _guard = reload.active.lock().unwrap();
                Ok(reload.read(&client)?.session.tokens)
            }),
            Box::new(move |client| {
                let active = save.active.lock().unwrap();
                if *active {
                    let mut saved = save.read(&client)?;
                    saved.session.tokens = client.session_tokens().context("no session tokens")?;
                    write_file(&save.path, &serde_json::to_vec(&saved)?)?;
                }
                Ok(())
            }),
        )?;
        Ok(file)
    }

    fn read(&self, client: &Client) -> Result<SavedSession> {
        let saved: SavedSession = serde_json::from_slice(&fs::read(&self.path)?)?;
        ensure!(
            client.session_meta() == Some(&saved.session.meta),
            "saved device changed"
        );
        Ok(saved)
    }

    pub(super) fn forget(&self) -> Result<()> {
        let mut active = self.active.lock().unwrap();
        fs::remove_file(&self.path)?;
        *active = false;
        Ok(())
    }
}

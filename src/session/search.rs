use std::{fs, io::ErrorKind, path::Path};

use anyhow::{Context, Result, ensure};
use matrix_sdk::search_index::SearchIndexStoreKind;

use crate::config::write_file;

const KEY: &str = "search-index.key";
const DIRECTORY: &str = "search-index";

fn remove_index(store: &Path) -> Result<()> {
    match fs::remove_dir_all(store.join(DIRECTORY)) {
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        result => result.context("removing the device search index"),
    }
}

/// Called before constructing the SDK client, while no index files are open.
pub(super) fn restore(store: &Path) -> Result<Option<SearchIndexStoreKind>> {
    match fs::read(store.join(KEY)) {
        Ok(key) => {
            ensure!(key.len() == 32, "invalid device search key");
            Ok(Some(SearchIndexStoreKind::EncryptedDirectory(
                store.join(DIRECTORY),
                hex::encode(key),
            )))
        }
        Err(error) if error.kind() == ErrorKind::NotFound => {
            remove_index(store)?;
            Ok(None)
        }
        Err(error) => Err(error).context("reading the device search key"),
    }
}

pub(super) fn configure(store: &Path, enabled: bool) -> Result<()> {
    let key_path = store.join(KEY);
    if enabled {
        // Never reuse data left behind by an interrupted removal.
        remove_index(store)?;
        let mut key = zeroize::Zeroizing::new([0; 32]);
        getrandom::fill(key.as_mut()).context("generating a device search key")?;
        write_file(&key_path, key.as_ref())
    } else {
        // The old process may still be writing the index. Forget its key now;
        // restore removes the files before the replacement process opens them.
        match fs::remove_file(key_path) {
            Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
            result => result.context("removing the device search key"),
        }
    }
}

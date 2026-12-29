use std::{fs, io::ErrorKind, path::Path};

use anyhow::{Context, Result, ensure};
use matrix_sdk::search_index::{SearchIndex, SearchIndexStoreKind};

use crate::config::write_file;

const KEY: &str = "search-index.key";
const DIRECTORY: &str = "search-index";
const ENABLED: &str = "event-indexing";
const REMOVE: &str = "remove-search-index";

pub(super) fn choice(store: &Path) -> Result<Option<bool>> {
    match fs::read(store.join(ENABLED)) {
        Ok(bytes) => Ok(Some(
            serde_json::from_slice(&bytes).context("invalid indexing choice")?,
        )),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}

pub(super) fn set_choice(store: &Path, choice: Option<bool>) -> Result<()> {
    let path = store.join(ENABLED);
    match choice {
        Some(value) => write_file(&path, &serde_json::to_vec(&value)?),
        None => Ok(fs::remove_file(path)?),
    }
}

/// Run on every disabled startup so an interrupted deletion is retried
/// before any of the SDK's index writers can open the files.
pub(super) fn disable(store: &Path) -> Result<()> {
    remove_file(&store.join(KEY))?;
    remove_index(store)?;
    remove_file(&store.join(REMOVE))
}

fn remove_file(path: &Path) -> Result<()> {
    match fs::remove_file(path) {
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        result => Ok(result?),
    }
}

fn remove_index(store: &Path) -> Result<()> {
    let path = store.join(DIRECTORY);
    match path.symlink_metadata() {
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        Ok(meta) if meta.is_dir() => Ok(fs::remove_dir_all(path)?),
        Ok(_) => remove_file(&path),
        Err(error) => Err(error.into()),
    }
}

/// Called before constructing the SDK client, while no index files are open.
pub(super) fn restore(store: &Path) -> Result<Option<SearchIndexStoreKind>> {
    if store.join(REMOVE).try_exists()? {
        disable(store)?;
        return Ok(None);
    }
    open_index(store)
}

fn open_index(store: &Path) -> Result<Option<SearchIndexStoreKind>> {
    let path = store.join(DIRECTORY);
    let key = store.join(KEY);
    match key.symlink_metadata() {
        Err(error) if error.kind() == ErrorKind::NotFound => {
            // A missing key alone is not consent to erase a saved index.
            ensure!(!path.try_exists()?, "missing device search key");
            return Ok(None);
        }
        meta => {
            let meta = meta?;
            ensure!(
                meta.is_file() && meta.len() == 32,
                "invalid device search key"
            );
        }
    }
    let key = fs::read(key)?;
    ensure!(key.len() == 32, "invalid device search key");
    let key = hex::encode(key);
    match path.symlink_metadata() {
        Err(e) if e.kind() == ErrorKind::NotFound => {}
        meta => {
            ensure!(meta?.is_dir(), "invalid device search directory");
            SearchIndex::check_encrypted_directory(&path, &key)?;
        }
    }
    Ok(Some(SearchIndexStoreKind::EncryptedDirectory(path, key)))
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
        // Writers may still be active. Record explicit removal for next startup.
        write_file(&store.join(REMOVE), b"")?;
        remove_file(&key_path)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use matrix_sdk::ruma::room_id;
    use sha2::{Digest, Sha256};

    #[tokio::test]
    async fn failed_room_open_never_replaces_the_encrypted_index() -> Result<()> {
        let profile = tempfile::tempdir()?;
        let store = profile.path();
        configure(store, true)?;
        let kind = restore(store)?.unwrap();
        let room = room_id!("!garden:example.org");
        let hash = hex::encode(Sha256::digest(room.as_str().as_bytes()));
        let path = store.join(DIRECTORY).join(format!("room-{hash}"));
        fs::create_dir_all(&path)?;
        let meta = path.join("meta.json");
        fs::write(&meta, b"unreadable index metadata")?;
        assert!(restore(store).is_err());
        let index = SearchIndex::new(Default::default(), kind);
        let count = index.indexed_messages(&[room.to_owned()]).await;
        assert!(count.is_err());
        assert!(fs::read(&meta)? == b"unreadable index metadata");
        fs::remove_file(&meta)?;
        assert!(index.indexed_messages(&[room.to_owned()]).await.is_err());
        assert!(!meta.exists());
        Ok(())
    }

    #[test]
    fn only_explicit_removal_cleans_up_an_orphaned_index() -> Result<()> {
        let profile = tempfile::tempdir()?;
        let store = profile.path();
        assert!(restore(store)?.is_none());
        let index = store.join(DIRECTORY);
        fs::write(&index, b"obstructed directory")?;
        assert!(restore(store).is_err());
        fs::write(store.join(KEY), [42; 32])?;
        assert!(restore(store).is_err());
        assert_eq!(fs::read(&index)?, b"obstructed directory");
        configure(store, false)?;
        assert!(restore(store)?.is_none());
        assert!(!index.exists() && !store.join(KEY).exists() && !store.join(REMOVE).exists());
        Ok(())
    }
}

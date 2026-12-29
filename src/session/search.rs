use std::{
    fs,
    io::{ErrorKind, Write},
    path::Path,
    time::SystemTime,
};

use anyhow::{Context, Result, ensure};
use matrix_sdk::search_index::{SearchIndex, SearchIndexStoreKind};
use tempfile::NamedTempFile;

use crate::config::write_file;

const KEY: &str = "search-index.key";
const DIRECTORY: &str = "search-index";
const ENABLED: &str = "event-indexing";
const REMOVE: &str = "remove-search-index";
const REMOVE_INSTRUCTION: &[u8] = b"remove";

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
    let marker = store.join(REMOVE);
    if let Some(entry) = entry(&marker)? {
        ensure!(
            entry.kind.is_file()
                && entry.len == REMOVE_INSTRUCTION.len() as u64
                && fs::read(marker)? == REMOVE_INSTRUCTION
        );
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
        ensure!(open_index(store)?.is_none(), "search storage changed");
        new_key(store)?.persist_noclobber(key_path)?;
        Ok(())
    } else {
        // Writers may still be active. Record explicit removal for next startup.
        let marker = store.join(REMOVE);
        write_file(&marker, REMOVE_INSTRUCTION)?;
        if let Err(error) = remove_file(&key_path) {
            remove_file(&marker)?;
            return Err(error);
        }
        Ok(())
    }
}

#[derive(Clone, PartialEq)]
struct Entry {
    kind: fs::FileType,
    modified: SystemTime,
    len: u64,
    #[cfg(unix)]
    identity: (u64, u64),
}

fn entry(path: &Path) -> Result<Option<Entry>> {
    let meta = match path.symlink_metadata() {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
        result => result?,
    };
    Ok(Some(Entry {
        kind: meta.file_type(),
        modified: meta.modified()?,
        len: meta.len(),
        #[cfg(unix)]
        identity: {
            use std::os::unix::fs::MetadataExt;
            (meta.dev(), meta.ino())
        },
    }))
}

// Keep filesystem details in Rust. Replacing either entry while confirmation
// is open requires a fresh startup check, even if the new pair also fails.
#[derive(Clone, PartialEq)]
pub(super) struct FailedIndex {
    key: Option<Entry>,
    index: Option<Entry>,
}

impl FailedIndex {
    pub(super) fn capture(store: &Path) -> Result<Self> {
        ensure!(store.symlink_metadata()?.is_dir() && !store.join(REMOVE).try_exists()?);
        Ok(Self {
            key: entry(&store.join(KEY))?,
            index: entry(&store.join(DIRECTORY))?,
        })
    }

    pub(super) fn check(&self, store: &Path, expected: Option<bool>) -> Result<()> {
        ensure!(
            expected != Some(false)
                && choice(store)? == expected
                && Self::capture(store)? == *self
                && self.key.as_ref().is_none_or(|key| key.kind.is_file())
                && open_index(store).is_err(),
            "search storage changed"
        );
        Ok(())
    }

    pub(super) fn reset(&self, store: &Path, expected: Option<bool>) -> Result<()> {
        self.check(store, expected)?;
        // Stage and sync the replacement first. Keep the old key if removing
        // the failed index is denied, and never reuse a stale reindex marker.
        let key = new_key(store)?;
        remove_index(store)?;
        key.persist(store.join(KEY))?;
        Ok(())
    }
}

fn new_key(store: &Path) -> Result<NamedTempFile> {
    let mut key = zeroize::Zeroizing::new([0; 32]);
    getrandom::fill(key.as_mut()).context("generating a device search key")?;
    let mut file = NamedTempFile::new_in(store)?;
    file.write_all(key.as_ref())?;
    file.as_file().sync_all()?;
    Ok(file)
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
        assert!(FailedIndex::capture(store).is_err());
        assert!(restore(store)?.is_none());
        assert!(!index.exists() && !store.join(KEY).exists() && !store.join(REMOVE).exists());
        Ok(())
    }

    #[test]
    fn an_obstructed_removal_marker_cannot_authorize_deletion() -> Result<()> {
        let profile = tempfile::tempdir()?;
        let store = profile.path();
        configure(store, true)?;
        let key = fs::read(store.join(KEY))?;
        let index = store.join(DIRECTORY);
        fs::create_dir(&index)?;
        let marker = store.join(REMOVE);
        fs::create_dir(&marker)?;
        assert!(restore(store).is_err());
        fs::remove_dir(&marker)?;
        fs::write(&marker, b"broken")?;
        assert!(restore(store).is_err());
        assert!(index.is_dir() && fs::read(store.join(KEY))? == key);
        Ok(())
    }

    #[test]
    fn reset_rechecks_the_choice_and_only_changes_this_failed_store() -> Result<()> {
        let profile = tempfile::tempdir()?;
        let store = profile.path().join("device-alice");
        let other = profile.path().join("device-bob");
        fs::create_dir_all(store.join(DIRECTORY))?;
        fs::create_dir_all(other.join(DIRECTORY))?;
        let kept = [
            other.join(DIRECTORY).join("meta.json"),
            other.join(KEY),
            store.join("crypto.sqlite3"),
            store.join("draft"),
        ];
        for path in &kept {
            fs::write(path, b"keep")?;
        }
        let bad = store.join(KEY);
        fs::write(&bad, b"broken")?;
        let marker = store.join(DIRECTORY).join("reindexed-v1");
        fs::write(&marker, b"")?;
        let failed = FailedIndex::capture(&store)?;
        set_choice(&store, Some(false))?;
        assert!(failed.reset(&store, Some(false)).is_err());
        assert!(failed.reset(&store, None).is_err());
        set_choice(&store, Some(true))?;
        assert!(failed.reset(&store, None).is_err());
        assert!(configure(&store, true).is_err());
        assert!(marker.exists() && fs::read(&bad)? == b"broken");
        failed.reset(&store, Some(true))?;
        assert_eq!(choice(&store)?, Some(true));
        assert!(!marker.exists() && restore(&store)?.is_some());
        let key = fs::read(&bad)?;
        assert!(failed.reset(&store, Some(true)).is_err());
        assert!(fs::read(&bad)? == key);
        for path in &kept {
            assert_eq!(fs::read(path)?, b"keep");
        }
        Ok(())
    }

    #[test]
    fn obstructed_key_keeps_the_failed_index_for_retry() -> Result<()> {
        let profile = tempfile::tempdir()?;
        let store = profile.path();
        let path = store.join(DIRECTORY);
        fs::write(&path, b"failed")?;
        fs::create_dir(store.join(KEY))?;
        assert!(configure(store, false).is_err());
        assert!(!store.join(REMOVE).exists());
        let failed = FailedIndex::capture(store)?;
        for _ in 0..2 {
            assert!(restore(store).is_err());
            assert!(failed.reset(store, None).is_err());
            assert_eq!(fs::read(&path)?, b"failed");
        }
        fs::remove_dir(store.join(KEY))?;
        let missing = FailedIndex::capture(store)?;
        fs::write(store.join(KEY), [42; 32])?;
        assert!(missing.check(store, None).is_err());
        assert!(missing.reset(store, None).is_err());
        assert!(fs::read(store.join(KEY))? == [42; 32]);
        FailedIndex::capture(store)?.reset(store, None)?;
        assert!(restore(store)?.is_some() && !path.exists());
        assert_eq!(choice(store)?, None);
        Ok(())
    }

    #[cfg(unix)]
    #[test]
    fn denied_directory_cleanup_preserves_the_original_key() -> Result<()> {
        use std::os::unix::fs::PermissionsExt;

        let profile = tempfile::tempdir()?;
        let store = profile.path();
        let index = store.join(DIRECTORY);
        fs::create_dir(&index)?;
        fs::write(index.join("reindexed-v1"), b"")?;
        fs::write(store.join(KEY), b"invalid key")?;
        fs::set_permissions(&index, fs::Permissions::from_mode(0o500))?;
        // Privileged test runners can still write to a read-only directory.
        if fs::write(index.join("probe"), b"").is_err() {
            let failed = FailedIndex::capture(store)?;
            assert!(failed.reset(store, None).is_err());
            assert_eq!(fs::read(store.join(KEY))?, b"invalid key");
            assert!(index.join("reindexed-v1").exists());
        }
        fs::set_permissions(&index, fs::Permissions::from_mode(0o700))?;
        Ok(())
    }
}

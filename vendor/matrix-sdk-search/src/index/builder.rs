use std::{
    fs,
    path::{Path, PathBuf},
    sync::Arc,
};

use ruma::{OwnedRoomId, RoomId};
use sha2::{Digest, Sha256};
use tantivy::{
    directory::{error::OpenDirectoryError, MmapDirectory},
    Index,
};
use zeroize::Zeroizing;

use crate::{
    encrypted::encrypted_dir::EncryptedMmapDirectory,
    error::IndexError,
    index::RoomIndex,
    schema::{MatrixSearchIndexSchema, RoomMessageSchema},
};

/// Builder for [`RoomIndex`].
pub struct RoomIndexBuilder {}

impl RoomIndexBuilder {
    /// Open an existing encrypted room and its segments without creating an
    /// empty replacement if the metadata is missing or unreadable.
    pub fn check_encrypted_room(path: &Path, key: &str) -> Result<(), IndexError> {
        open_encrypted_room(path, key)?
            .reader_builder()
            .reload_policy(tantivy::ReloadPolicy::Manual)
            .try_into()?;
        Ok(())
    }

    /// The name of the index directory for a room. Matrix IDs are opaque and
    /// cannot be used as portable filesystem components.
    pub fn directory_name(room_id: &RoomId) -> String {
        let digest = Sha256::digest(room_id.as_str().as_bytes());
        format!("room-{}", hex::encode(digest))
    }

    /// Recognize only directories in the format produced by `directory_name`.
    pub fn is_directory_name(name: &str) -> bool {
        name.strip_prefix("room-").is_some_and(|hash| {
            hash.len() == 64
                && hash
                    .bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        })
    }

    /// Make an index on disk
    pub fn new_on_disk<R: Into<OwnedRoomId>>(
        path: PathBuf,
        room_id: R,
    ) -> PhysicalRoomIndexBuilder {
        PhysicalRoomIndexBuilder::new(path, room_id.into())
    }

    /// Make an index in memory
    pub fn new_in_memory<R: Into<OwnedRoomId>>(room_id: R) -> MemoryRoomIndexBuilder {
        MemoryRoomIndexBuilder::new(room_id.into())
    }
}

/// Incomplete builder for [`RoomIndex`] on disk.
pub struct PhysicalRoomIndexBuilder {
    path: PathBuf,
    room_id: OwnedRoomId,
}

impl PhysicalRoomIndexBuilder {
    /// Make an new [`PhysicalRoomIndexBuilder`]
    pub(crate) fn new(path: PathBuf, room_id: OwnedRoomId) -> PhysicalRoomIndexBuilder {
        PhysicalRoomIndexBuilder { path, room_id }
    }

    /// Make an unencrypted index
    pub fn unencrypted(&self) -> UnencryptedPhysicalRoomIndexBuilder {
        UnencryptedPhysicalRoomIndexBuilder {
            path: self.path.clone(),
            room_id: self.room_id.clone(),
        }
    }

    /// Make an index encrypted with the given high-entropy key
    pub fn encrypted<K: Into<String>>(&self, key: K) -> EncryptedPhysicalRoomIndexBuilder {
        EncryptedPhysicalRoomIndexBuilder {
            path: self.path.clone(),
            room_id: self.room_id.clone(),
            key: Zeroizing::new(key.into()),
        }
    }
}

/// Complete builder for [`RoomIndex`] on disk.
pub struct UnencryptedPhysicalRoomIndexBuilder {
    path: PathBuf,
    room_id: OwnedRoomId,
}

impl UnencryptedPhysicalRoomIndexBuilder {
    /// Build the [`RoomIndex`]
    pub fn build(&self) -> Result<RoomIndex, IndexError> {
        let path = self
            .path
            .join(RoomIndexBuilder::directory_name(&self.room_id));
        let mmap_dir = match MmapDirectory::open(path) {
            Ok(dir) => Ok(dir),
            Err(err) => match err {
                OpenDirectoryError::DoesNotExist(path) => {
                    fs::create_dir_all(path.clone()).map_err(|err| {
                        OpenDirectoryError::IoError {
                            io_error: Arc::new(err),
                            directory_path: path.to_path_buf(),
                        }
                    })?;
                    MmapDirectory::open(path)
                }
                _ => Err(err),
            },
        }?;
        let schema = RoomMessageSchema::new();
        let index = Index::open_or_create(mmap_dir, schema.as_tantivy_schema())?;
        Ok(RoomIndex::new_with(index, schema, &self.room_id))
    }
}

/// Complete builder for [`RoomIndex`] on disk.
pub struct EncryptedPhysicalRoomIndexBuilder {
    path: PathBuf,
    room_id: OwnedRoomId,
    key: Zeroizing<String>,
}

fn open_encrypted_room(path: &Path, key: &str) -> Result<Index, IndexError> {
    let directory = EncryptedMmapDirectory::open_or_create(path, key)?;
    let index = Index::open(directory)?;
    if index.schema() != RoomMessageSchema::new().as_tantivy_schema() {
        return Err(std::io::Error::other("incompatible search index").into());
    }
    Ok(index)
}

impl EncryptedPhysicalRoomIndexBuilder {
    /// Build the [`RoomIndex`].
    ///
    /// Leave failed indexes in place for the caller to recover explicitly.
    pub fn build(&self) -> Result<RoomIndex, IndexError> {
        let path = self
            .path
            .join(RoomIndexBuilder::directory_name(&self.room_id));

        let schema = RoomMessageSchema::new();
        fs::create_dir_all(&self.path)?;
        let index = match fs::create_dir(&path) {
            Ok(()) => {
                let directory = EncryptedMmapDirectory::open_or_create(path, &self.key)?;
                Index::open_or_create(directory, schema.as_tantivy_schema())?
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                open_encrypted_room(&path, &self.key)?
            }
            Err(error) => return Err(error.into()),
        };
        Ok(RoomIndex::new_with(index, schema, &self.room_id))
    }
}

/// Builder for [`RoomIndex`] in memory
pub struct MemoryRoomIndexBuilder {
    room_id: OwnedRoomId,
}

impl MemoryRoomIndexBuilder {
    /// Make an new [`MemoryIndexBuilder`]
    pub(crate) fn new(room_id: OwnedRoomId) -> MemoryRoomIndexBuilder {
        MemoryRoomIndexBuilder { room_id }
    }

    /// Build the [`RoomIndex`]
    pub fn build(&self) -> RoomIndex {
        let schema = RoomMessageSchema::new();
        let index = Index::create_in_ram(schema.as_tantivy_schema());
        RoomIndex::new_with(index, schema, &self.room_id)
    }
}

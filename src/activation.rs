use anyhow::{Context, Result, bail, ensure};
use std::{
    fs::{File, OpenOptions, TryLockError},
    path::Path,
};

pub struct Instance {
    #[cfg(unix)]
    _socket_dir: tempfile::TempDir,
    _lock: File,
}

/// One Matrix store belongs to one process. Forward a second launch's URL to
/// that window rather than starting another client on the same crypto store.
pub fn acquire(
    data: &Path,
    link: Option<&str>,
    sender: async_channel::Sender<String>,
) -> Result<Option<Instance>> {
    let path = data.join("client.lock");
    let lock = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(&path)?;
    match lock.try_lock() {
        Ok(()) => {}
        Err(TryLockError::WouldBlock) => {
            #[cfg(unix)]
            if let Some(link) = link {
                forward(&path, link)?;
                return Ok(None);
            }
            bail!("another Chatrix instance is using this data directory");
        }
        Err(TryLockError::Error(e)) => return Err(e.into()),
    }
    if let Some(link) = link {
        sender.try_send(link.to_owned())?;
    }
    Ok(Some(Instance {
        #[cfg(unix)]
        _socket_dir: listen(&lock, sender)?,
        _lock: lock,
    }))
}

#[cfg(unix)]
const MAX_URL: usize = 64 * 1024;

#[cfg(unix)]
fn listen(mut lock: &File, sender: async_channel::Sender<String>) -> Result<tempfile::TempDir> {
    use std::{
        io::Write,
        os::unix::{ffi::OsStrExt, fs::PermissionsExt, net::UnixDatagram},
    };

    let dir = tempfile::Builder::new()
        .prefix("chatrix-")
        .permissions(std::fs::Permissions::from_mode(0o700))
        .tempdir()?;
    let path = dir.path().join("activate");
    let socket = UnixDatagram::bind(&path)?;
    lock.set_len(0)?;
    lock.write_all(path.as_os_str().as_bytes())?;
    std::thread::Builder::new()
        .name("matrix-links".into())
        .spawn(move || {
            let mut buf = vec![0; MAX_URL + 1];
            while let Ok(size) = socket.recv(&mut buf) {
                if size <= MAX_URL
                    && let Ok(link) = std::str::from_utf8(&buf[..size])
                    && sender.send_blocking(link.to_owned()).is_err()
                {
                    break;
                }
            }
        })?;
    Ok(dir)
}

#[cfg(unix)]
fn forward(path: &Path, link: &str) -> Result<()> {
    use std::{
        ffi::OsStr,
        os::unix::{ffi::OsStrExt, net::UnixDatagram},
        time::{Duration, Instant},
    };

    ensure!(link.len() <= MAX_URL, "Matrix link is too long");
    let socket = UnixDatagram::unbound()?;
    let deadline = Instant::now() + Duration::from_secs(2);
    loop {
        let endpoint = std::fs::read(path)?;
        match socket.send_to(link.as_bytes(), OsStr::from_bytes(&endpoint)) {
            Ok(_) => return Ok(()),
            Err(e) if Instant::now() >= deadline => {
                return Err(e).context("could not deliver the link to the running Chatrix window");
            }
            // The primary process can own the lock just before publishing the socket.
            Err(_) => std::thread::sleep(Duration::from_millis(25)),
        }
    }
}

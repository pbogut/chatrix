use anyhow::Result;
use flate2::{write::GzEncoder, Compression};
use std::{
    collections::VecDeque,
    io::Write,
    sync::{LazyLock, Mutex},
};
use tracing::{Event, Subscriber};
use tracing_subscriber::{layer::Context, Layer};

// Field values can include Matrix IDs, message text or credentials. Record
// call sites so a report can identify a failing SDK operation without them.
static WARNINGS: LazyLock<Mutex<VecDeque<String>>> = LazyLock::new(Default::default);
pub struct DiagnosticLog;

impl<S: Subscriber> Layer<S> for DiagnosticLog {
    fn on_event(&self, event: &Event<'_>, _: Context<'_, S>) {
        let info = event.metadata();
        let line = format!(
            "{} {} {}:{}",
            chrono::Utc::now().to_rfc3339(),
            info.level(),
            info.module_path().unwrap_or("external"),
            info.line().unwrap_or(0)
        );
        let mut log = WARNINGS.lock().unwrap();
        if log.len() == 256 {
            log.pop_front();
        }
        log.push_back(line);
    }
}

pub fn archive(state: &crate::backend::State) -> Result<Vec<u8>> {
    let mut report = GzEncoder::new(Vec::new(), Compression::fast());
    writeln!(
        report,
        "Chatrix {}\nMatrix crypto {}\nPlatform {} {}",
        env!("CARGO_PKG_VERSION"),
        matrix_sdk::encryption::VERSION,
        std::env::consts::OS,
        std::env::consts::ARCH
    )?;
    writeln!(
        report,
        "Sync: {}\nJoined rooms and spaces: {}\nPersistent search: {}\n",
        state.connection,
        state.rooms.len(),
        state.persistent_search
    )?;
    writeln!(
        report,
        "Recent warnings and errors (UTC, level, module and line):"
    )?;
    for line in WARNINGS.lock().unwrap().iter() {
        writeln!(report, "{line}")?;
    }
    Ok(report.finish()?)
}

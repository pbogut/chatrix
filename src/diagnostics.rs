use anyhow::{Context as _, Result, ensure};
use flate2::{Compression, write::GzEncoder};
use reqwest::multipart::{Form, Part};
use std::{
    collections::VecDeque,
    io::Write,
    sync::{LazyLock, Mutex},
};
use tracing::{Event, Subscriber};
use tracing_subscriber::{Layer, layer::Context};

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

#[derive(Clone)]
pub struct Collector {
    url: String,
    runtime: tokio::runtime::Handle,
}

impl Collector {
    pub fn configured(url: Option<&str>, runtime: &tokio::runtime::Handle) -> Option<Self> {
        let url = url.filter(|url| !url.is_empty() && *url != "local")?;
        Some(Self {
            url: url.into(),
            runtime: runtime.clone(),
        })
    }

    pub async fn send(&self, archive: Vec<u8>, issue: String, context: String) -> Result<Value> {
        let issue = issue.trim();
        let context = context.trim();
        ensure!(
            !issue.is_empty() || !context.is_empty(),
            "Enter an issue URL or describe what happened"
        );
        let text = if issue.is_empty() {
            context.into()
        } else {
            format!("{context}\n\nIssue: {issue}")
        };
        let log = Part::bytes(archive).file_name("chatrix.log.gz").mime_str("application/gzip")?;
        self.submit(Form::new().text("text", text).part("compressed-log", log)).await
    }

    pub async fn feedback(&self, user: String, comment: String, contact: bool) -> Result<Value> {
        ensure!(!comment.trim().is_empty(), "Enter a comment");
        self.submit(Form::new()
            .text("label", "feedback")
            .text("text", comment)
            .text("can_contact", if contact { "yes" } else { "no" })
            .text("platform", std::env::consts::OS)
            .text("user_id", user)).await
    }

    async fn submit(&self, form: Form) -> Result<Value> {
        let url = self.url.clone();
        self.runtime.spawn(async move { upload(&url, form).await }).await?
    }
}

use serde_json::{Value, json};

async fn upload(url: &str, form: Form) -> Result<Value> {
    use reqwest::{Client, Url, redirect::Policy};
    let url = Url::parse(url).context("Invalid diagnostic collector URL")?;
    ensure!(
        matches!(url.scheme(), "http" | "https"),
        "Collector requires an HTTP or HTTPS URL"
    );
    let form = form
        .text("app", "chatrix")
        .text("version", env!("CARGO_PKG_VERSION"));
    // Use a separate client. Only the configured collector should receive this
    // POST, and it must not carry the homeserver's credentials.
    let mut response = Client::builder()
        .redirect(Policy::none())
        .retry(reqwest::retry::never())
        .timeout(std::time::Duration::from_secs(30))
        .build()?
        .post(url)
        .multipart(form)
        .send()
        .await?;
    let status = response.status();
    let mut body = Vec::new();
    while let Some(chunk) = response.chunk().await? {
        ensure!(
            body.len() + chunk.len() <= 64 * 1024,
            "Collector response too large"
        );
        body.extend_from_slice(&chunk);
    }
    let result: Value =
        serde_json::from_slice(&body).context("Collector returned an invalid report response")?;
    if status.is_success() {
        ensure!(
            result["report_url"].as_str().is_some(),
            "Collector did not confirm the report"
        );
        return Ok(json!({"sent":true}));
    }
    let policy = result["policy_url"]
        .as_str()
        .and_then(|u| Url::parse(u).ok())
        .filter(|u| matches!(u.scheme(), "https" | "http"))
        .map(|u| u.to_string());
    Ok(
        json!({"sent":false,"error":format!("Collector returned {status}: {}", result["error"].as_str().unwrap_or("Report rejected")), "policy":policy}),
    )
}

use anyhow::{Context, Result, ensure};
use chrono::{Days, Local, TimeZone, Utc};
use reqwest::Url;
use semver::Version;
use serde::{Deserialize, Serialize};
use std::{fs, path::Path, time::Duration};

#[derive(Clone)]
pub struct ReleaseFeed {
    url: String,
    runtime: tokio::runtime::Handle,
}

#[derive(Deserialize)]
struct LatestRelease {
    tag_name: String,
    html_url: String,
}

#[derive(Clone, Serialize)]
pub struct Update {
    pub version: String,
    pub page: String,
}

const DEFERRAL: &str = "mx_defer_update";
const REGISTERED: &str = "registered_at";

pub fn mark_registration(session: &Path) -> Result<()> {
    crate::config::write_file(
        &session.join(REGISTERED),
        Utc::now().timestamp().to_string().as_bytes(),
    )
}

pub fn initial_delay(session: &Path) -> Duration {
    let registered = fs::read_to_string(session.join(REGISTERED))
        .ok()
        .and_then(|s| s.parse::<i64>().ok());
    let remaining = registered.map_or(0, |time| {
        time.saturating_add(86_400)
            .saturating_sub(Utc::now().timestamp())
    });
    Duration::from_secs(remaining.clamp(0, 86_400) as u64)
}

pub fn defer(data: &Path, version: &str) -> Result<()> {
    let morning = Local::now()
        .date_naive()
        .checked_add_days(Days::new(1))
        .and_then(|day| day.and_hms_opt(8, 0, 0))
        .context("invalid update deferral date")?;
    let until = Local
        .from_local_datetime(&morning)
        .earliest()
        .context("invalid local update deferral time")?;
    crate::config::write_file(
        &data.join(DEFERRAL),
        &serde_json::to_vec(&(version, until.timestamp_millis()))?,
    )
}

pub fn clear_deferral(data: &Path) -> Result<()> {
    match fs::remove_file(data.join(DEFERRAL)) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        result => Ok(result?),
    }
}

pub fn deferred(data: &Path, version: &str) -> bool {
    fs::read(data.join(DEFERRAL))
        .ok()
        .and_then(|b| serde_json::from_slice::<(String, i64)>(&b).ok())
        .is_some_and(|(saved, until)| saved == version && Utc::now().timestamp_millis() <= until)
}

impl ReleaseFeed {
    pub fn configured(url: Option<&str>, runtime: &tokio::runtime::Handle) -> Option<Self> {
        let url = url.map(str::trim).filter(|url| !url.is_empty())?;
        Some(Self {
            url: url.into(),
            runtime: runtime.clone(),
        })
    }

    pub async fn check(&self) -> Result<Option<Update>> {
        let url = self.url.clone();
        self.runtime.spawn(fetch_latest(url)).await?
    }
}

async fn fetch_latest(url: String) -> Result<Option<Update>> {
    let mut response = reqwest::Client::builder()
        .user_agent(concat!("Chatrix/", env!("CARGO_PKG_VERSION")))
        .timeout(std::time::Duration::from_secs(15))
        .build()?
        .get(url)
        .send()
        .await?
        .error_for_status()?;
    let mut body = Vec::new();
    while let Some(chunk) = response.chunk().await? {
        ensure!(
            body.len() + chunk.len() <= 1024 * 1024,
            "Update feed is too large"
        );
        body.extend_from_slice(&chunk);
    }
    let release: LatestRelease =
        serde_json::from_slice(&body).context("Invalid release metadata")?;
    let version = Version::parse(
        release
            .tag_name
            .strip_prefix('v')
            .unwrap_or(&release.tag_name),
    )
    .context("Invalid release version")?;
    if !version
        .cmp_precedence(&Version::parse(env!("CARGO_PKG_VERSION"))?)
        .is_gt()
    {
        return Ok(None);
    }
    let page = Url::parse(&release.html_url).context("Invalid release page URL")?;
    ensure!(
        matches!(page.scheme(), "https" | "http") && page.has_host(),
        "Invalid release page URL"
    );
    Ok(Some(Update {
        version: version.to_string(),
        page: page.into(),
    }))
}

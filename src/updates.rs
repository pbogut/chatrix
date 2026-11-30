use anyhow::{Context, Result, ensure};
use reqwest::Url;
use semver::Version;
use serde::{Deserialize, Serialize};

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

#[derive(Serialize)]
pub struct Update {
    version: String,
    page: String,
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

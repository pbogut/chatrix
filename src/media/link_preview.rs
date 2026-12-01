use super::{Media, Session};
use matrix_sdk::ruma::{MilliSecondsSinceUnixEpoch, OwnedMxcUri, events::room::MediaSource};
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    task::Poll,
    time::{Duration, Instant},
};

#[derive(Clone, Serialize)]
pub struct Card {
    url: String,
    title: String,
    description: String,
    image: Option<String>,
}

#[derive(Deserialize)]
struct Metadata {
    #[serde(rename = "og:title")]
    title: Option<String>,
    #[serde(rename = "og:description")]
    description: Option<String>,
    #[serde(rename = "og:image")]
    image: Option<OwnedMxcUri>,
}

impl Metadata {
    fn card(self, url: String, session: &mut Session) -> Option<Card> {
        let title: String = self.title.unwrap_or_default().chars().take(256).collect();
        let description: String = self
            .description
            .unwrap_or_default()
            .chars()
            .take(1024)
            .collect();
        let image = self
            .image
            .filter(|uri| uri.is_valid())
            .and_then(|uri| session.register(MediaSource::Plain(uri), super::Preview::Still(320)));
        if title.is_empty() && description.is_empty() && image.is_none() {
            return None;
        }
        Some(Card {
            url,
            title,
            description,
            image,
        })
    }
}

pub(super) enum Entry {
    Loading,
    Ready(Option<Card>, Instant),
    Failed(Instant),
}

pub(super) type Cache = HashMap<(String, u64), Entry>;

impl Media {
    pub fn link_preview(&self, url: &str, timestamp: u64, online: bool) -> Poll<Option<Card>> {
        let mut guard = self.session.lock().unwrap();
        let Some(session) = guard.as_mut() else {
            return Poll::Ready(None);
        };
        let key = (url.to_owned(), timestamp / 3_600_000);
        match session.link_previews.get_mut(&key) {
            Some(Entry::Ready(card, used)) => {
                *used = Instant::now();
                return Poll::Ready(card.clone());
            }
            Some(Entry::Loading) => return Poll::Pending,
            Some(Entry::Failed(at)) if at.elapsed() < Duration::from_secs(60) => {
                return Poll::Ready(None);
            }
            _ => {}
        }
        if !online {
            return Poll::Ready(None);
        }
        // A completed request wakes the window. Only start work for links still
        // visible then, rather than queueing URLs from rooms the user has left.
        let Ok(permit) = self.preview_permits.clone().try_acquire_owned() else {
            return Poll::Pending;
        };
        if session.link_previews.len() >= 512 {
            let oldest = session
                .link_previews
                .iter()
                .filter_map(|(k, e)| match e {
                    Entry::Ready(_, at) | Entry::Failed(at) => Some((k, at)),
                    Entry::Loading => None,
                })
                .min_by_key(|(_, at)| *at)
                .map(|(k, _)| k.clone());
            if let Some(key) = oldest {
                session.link_previews.remove(&key);
            }
        }
        session.link_previews.insert(key.clone(), Entry::Loading);
        let id = session.id.clone();
        let client = session.client.clone();
        let media = self.clone();
        self.runtime.spawn(async move {
            let ts = timestamp.try_into().ok().map(MilliSecondsSinceUnixEpoch);
            let result = client.media().get_media_preview(&key.0, ts).await;
            if let Some(s) = media
                .session
                .lock()
                .unwrap()
                .as_mut()
                .filter(|s| s.id == id)
            {
                let entry = match result {
                    Ok(raw) => Entry::Ready(
                        raw.and_then(|r| serde_json::from_str::<Metadata>(r.get()).ok())
                            .and_then(|m| m.card(key.0.clone(), s)),
                        Instant::now(),
                    ),
                    Err(_) => Entry::Failed(Instant::now()),
                };
                s.link_previews.insert(key, entry);
            }
            drop(permit);
            let _ = media.changed.try_send(());
        });
        Poll::Pending
    }
}

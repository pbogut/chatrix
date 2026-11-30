use crate::{
    backend::{Backend, Command},
    bridge::FramePage,
    media::AttachmentTarget,
};
use anyhow::Result;
use gpui::{prelude::*, *};
use gpui_base::Button;

#[cfg(target_os = "linux")]
async fn current_location() -> Result<(f64, f64)> {
    use anyhow::{Context as _, bail};
    use ashpd::desktop::location::{Accuracy, CreateSessionOptions, LocationProxy};
    use futures_util::StreamExt;

    // A private connection lets the portal release this session if the view is closed.
    let connection = ashpd::zbus::Connection::session().await?;
    let portal = LocationProxy::with_connection(connection)
        .await
        .context("Location service unavailable")?;
    let session = portal
        .create_session(CreateSessionOptions::default().set_accuracy(Accuracy::Exact))
        .await?;
    let result = async {
        let path = serde_json::to_value(&session)?;
        let mut updates = portal.receive_location_updated().await?;
        portal
            .start(&session, None, Default::default())
            .await?
            .response()
            .context("Location permission was not granted")?;
        while let Some(update) = updates.next().await {
            if path.as_str() == Some(update.session_handle().as_str()) {
                let coords = (update.latitude(), update.longitude());
                geo_uri::GeoUri::try_from(coords)?;
                return Ok(coords);
            }
        }
        bail!("Location service closed before returning a position")
    }
    .await;
    let _ = session.close().await;
    result
}

#[cfg(not(target_os = "linux"))]
async fn current_location() -> Result<(f64, f64)> {
    anyhow::bail!(
        "Current location is unavailable on this platform. Use Share > Location pin to enter coordinates."
    )
}

pub(super) struct LocationShare {
    target: AttachmentTarget,
    destination: String,
    backend: Backend,
    close: async_channel::Sender<FramePage>,
    coords: Option<(f64, f64)>,
    lookup: Option<Task<()>>,
    posting: bool,
    error: String,
}

impl LocationShare {
    pub fn new(
        target: AttachmentTarget,
        name: String,
        backend: Backend,
        close: async_channel::Sender<FramePage>,
    ) -> Self {
        let destination = if target.thread.is_some() {
            format!("Thread in {name}")
        } else {
            name
        };
        Self {
            target,
            destination,
            backend,
            close,
            coords: None,
            lookup: None,
            posting: false,
            error: String::new(),
        }
    }

    fn locate(&mut self, cx: &mut Context<Self>) {
        if self.lookup.is_some() || self.posting {
            return;
        }
        self.error.clear();
        self.coords = None;
        self.lookup = Some(cx.spawn(async |this, cx| {
            use futures_util::{FutureExt, select_biased};
            let result = select_biased! {
                result = current_location().fuse() => result,
                _ = cx.background_executor().timer(std::time::Duration::from_secs(90)).fuse() =>
                    Err(anyhow::anyhow!("Timed out waiting for a location")),
            };
            let _ = this.update(cx, |this, cx| {
                match result {
                    Ok(coords) => this.coords = Some(coords),
                    Err(e) => this.error = format!("{e:#}"),
                }
                this.lookup = None;
                cx.notify();
            });
        }));
        cx.notify();
    }

    fn post(&mut self, cx: &mut Context<Self>) {
        let Some((latitude, longitude)) = self.coords else {
            return;
        };
        if self.posting {
            return;
        }
        self.posting = true;
        self.error.clear();
        let backend = self.backend.clone();
        let command = Command::ShareLocation {
            target: self.target.clone(),
            latitude,
            longitude,
            description: "My location".into(),
            asset: matrix_sdk::ruma::events::location::AssetType::Self_,
        };
        cx.spawn(async move |this, cx| {
            let result = backend.request(command).await;
            let _ = this.update(cx, |this, cx| {
                match result {
                    Ok(_) => {
                        let _ = this.close.try_send(FramePage::Chat);
                    }
                    Err(e) => {
                        this.posting = false;
                        this.error = format!("{e:#}");
                    }
                }
                cx.notify();
            });
        })
        .detach();
        cx.notify();
    }
}

impl Render for LocationShare {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let button = |label: &'static str| {
            Button::new(label)
                .accessibility_label(label)
                .border_1()
                .rounded_md()
                .py_1()
                .px_2()
                .child(label)
        };
        div().flex().size_full().justify_center().child(div().flex().flex_col().p_5().gap_3().max_w(px(520.))
            .child(div().text_xl().child("Current location")).child(self.destination.clone())
            .child("Get your location from this device. Review the coordinates before posting them to the conversation.")
            .when(self.lookup.is_none() && !self.posting, |el| el.child(button("Locate me")
                .on_click(cx.listener(|this, _, _, cx| this.locate(cx)))))
            .when(self.lookup.is_some(), |el| el.child("Waiting for device location…"))
            .when_some(self.coords, |el, (lat, lon)| el.child(format!("{lat}, {lon}")))
            .when(self.coords.is_some() && !self.posting, |el| el.child(button("Post location")
                .on_click(cx.listener(|this, _, _, cx| this.post(cx)))))
            .when(!self.error.is_empty(), |el| el.child(self.error.clone()))
            .when(self.posting, |el| el.child("Sending…"))
            .when(!self.posting, |el| el.child(button("Cancel").on_click(cx.listener(|this, _, _, _| {
                let _ = this.close.try_send(FramePage::Chat);
            }))))
        )
    }
}

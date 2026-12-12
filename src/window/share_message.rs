use crate::bridge::FramePage;
use gpui::{prelude::*, *};
use gpui_base::Button;
use matrix_sdk_crypto::matrix_sdk_qrcode::qrcode::QrCode;
use std::sync::Arc;

struct Link {
    url: String,
    qr: Option<Arc<Image>>,
}

impl Link {
    fn new(url: String, show_qr: bool) -> Self {
        let qr = if show_qr {
            QrCode::new(url.as_bytes())
                .ok()
                .and_then(|code| crate::backend::qr_image(&code).ok())
        } else {
            None
        };
        Self { url, qr }
    }
}

pub(super) struct ShareMessage {
    event_link: Option<Link>,
    room_link: Link,
    show_qr: bool,
    show_social: bool,
    specific_event: bool,
    from_message: bool,
    space: bool,
    copied: bool,
    focus: FocusHandle,
    first: FocusHandle,
    last: FocusHandle,
    close: async_channel::Sender<FramePage>,
}

impl ShareMessage {
    pub fn new(
        event_link: Option<String>,
        room_link: String,
        from_message: bool,
        space: bool,
        defaults: &crate::config::SettingDefaults,
        close: async_channel::Sender<FramePage>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Self {
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        let show_qr = defaults.share_qr_code.unwrap_or(true);
        Self {
            event_link: event_link.map(|url| Link::new(url, show_qr)),
            room_link: Link::new(room_link, show_qr),
            show_qr,
            show_social: defaults.share_social.unwrap_or(true),
            specific_event: from_message,
            from_message,
            space,
            copied: false,
            focus,
            first: cx.focus_handle(),
            last: cx.focus_handle(),
            close,
        }
    }

    fn link(&self) -> &Link {
        if self.specific_event {
            self.event_link.as_ref().unwrap_or(&self.room_link)
        } else {
            &self.room_link
        }
    }
}

impl Render for ShareMessage {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let button = |id: &'static str, label: &'static str| {
            Button::new(id)
                .accessibility_label(label)
                .cursor_pointer()
                .focus(|style| style.border_color(rgb(0x1aa97b)))
                .border_1()
                .rounded_md()
                .py_1()
                .px_2()
                .child(label)
        };
        let choice = match (self.from_message, self.specific_event) {
            (true, true) => "Link to this message: on",
            (true, false) => "Link to this message: off",
            (false, true) => "Link to most recent message: on",
            (false, false) => "Link to most recent message: off",
        };
        div()
            .id("share-card")
            .max_h_full()
            .overflow_y_scroll()
            .on_mouse_down_out(cx.listener(|this, _, _, cx| {
                cx.stop_propagation();
                let _ = this.close.try_send(FramePage::Chat);
            }))
            .track_focus(&self.focus)
            .capture_key_down(cx.listener(|this, event: &KeyDownEvent, window, cx| {
                if event.keystroke.key == "escape" {
                    let _ = this.close.try_send(FramePage::Chat);
                    cx.stop_propagation();
                } else if event.keystroke.key == "tab" {
                    let backwards = event.keystroke.modifiers.shift;
                    let (edge, wrap) = if backwards {
                        (&this.first, &this.last)
                    } else {
                        (&this.last, &this.first)
                    };
                    if this.focus.is_focused(window) || edge.is_focused(window) {
                        wrap.focus(window, cx);
                    } else if backwards {
                        window.focus_prev(cx);
                    } else {
                        window.focus_next(cx);
                    }
                    cx.stop_propagation();
                }
            }))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .p_5()
                    .gap_3()
                    .child(div().text_xl().child(if self.from_message {
                        "Share message"
                    } else if self.space {
                        "Share space"
                    } else {
                        "Share room"
                    }))
                    .when_some(self.link().qr.clone(), |el, code| {
                        el.child(img(code).size(px(200.)))
                    })
                    .when(self.show_qr && self.link().qr.is_none(), |el| {
                        el.child("QR code unavailable for this link")
                    })
                    .child(self.link().url.clone())
                    .when(self.event_link.is_some(), |el| {
                        el.child(
                            button("link-target", choice)
                                .track_focus(&self.first)
                                .on_click(cx.listener(|this, _, _, cx| {
                                    this.specific_event = !this.specific_event;
                                    this.copied = false;
                                    cx.notify();
                                })),
                        )
                    })
                    .child(
                        button(
                            "copy-link",
                            if self.copied {
                                "Link copied"
                            } else {
                                "Copy link"
                            },
                        )
                        .when(self.event_link.is_none(), |button| {
                            button.track_focus(&self.first)
                        })
                        .on_click(cx.listener(|this, _, _, cx| {
                            cx.write_to_clipboard(ClipboardItem::new_string(
                                this.link().url.clone(),
                            ));
                            this.copied = true;
                            cx.notify();
                        })),
                    )
                    .when(self.show_social, |el| {
                        let services = [
                            (
                                "Facebook",
                                "https://www.facebook.com/sharer/sharer.php",
                                "u",
                            ),
                            ("Twitter", "https://twitter.com/home", "status"),
                            (
                                "LinkedIn",
                                "https://www.linkedin.com/shareArticle?mini=true",
                                "url",
                            ),
                            ("Reddit", "https://www.reddit.com/submit", "url"),
                            ("Email", "mailto:", "body"),
                        ];
                        el.child(div().flex().flex_wrap().gap_2().children(services.map(
                            |(name, base, key)| {
                                button(name, name).on_click(cx.listener(move |this, _, _, cx| {
                                    let mut url =
                                        reqwest::Url::parse(base).expect("fixed sharing URL");
                                    url.query_pairs_mut().append_pair(key, &this.link().url);
                                    cx.open_url(url.as_str());
                                }))
                            },
                        )))
                    })
                    .child(
                        button("close", "Close")
                            .track_focus(&self.last)
                            .on_click(cx.listener(|this, _, _, _| {
                                let _ = this.close.try_send(FramePage::Chat);
                            })),
                    ),
            )
    }
}

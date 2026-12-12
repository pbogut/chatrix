use crate::bridge::{FramePage, ShareTarget};
use gpui::{prelude::*, *};
use gpui_base::{Button, Checkbox, Theme};
use matrix_sdk_crypto::matrix_sdk_qrcode::qrcode::QrCode;
use std::sync::Arc;

struct ServiceName(&'static str);

impl Render for ServiceName {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let colors = Theme::global(cx).tokens.colors;
        gpui_base::Tooltip::new("share-service")
            .px_2()
            .py_1()
            .rounded_md()
            .text_size(px(13.))
            .bg(colors.foreground)
            .text_color(colors.background)
            .child(self.0)
    }
}

fn service_icon(color: u32, path: &str) -> impl IntoElement {
    let mark = format!(
        r#"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill-rule="evenodd" d="{path}"/></svg>"#
    );
    div()
        .size(px(24.))
        .rounded_full()
        .overflow_hidden()
        .bg(rgb(color))
        .child(
            svg()
                .data(mark.as_bytes())
                .text_color(rgb(0xffffff))
                .size_full(),
        )
}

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
    base_link: Link,
    show_qr: bool,
    show_social: bool,
    specific_event: bool,
    from_message: bool,
    title: &'static str,
    copied: Option<Task<()>>,
    focus: FocusHandle,
    first: FocusHandle,
    last: FocusHandle,
    close: async_channel::Sender<FramePage>,
}

impl ShareMessage {
    pub fn new(
        event_link: Option<String>,
        base_link: String,
        target: &ShareTarget,
        defaults: &crate::config::SettingDefaults,
        close: async_channel::Sender<FramePage>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Self {
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        let show_qr = defaults.share_qr_code.unwrap_or(true);
        let from_message = matches!(target, ShareTarget::Message(_));
        Self {
            event_link: event_link.map(|url| Link::new(url, show_qr)),
            base_link: Link::new(base_link, show_qr),
            show_qr,
            show_social: defaults.share_social.unwrap_or(true),
            specific_event: from_message,
            from_message,
            title: match target {
                ShareTarget::Room(_) => "Share Room",
                ShareTarget::Message(_) => "Share Room Message",
                ShareTarget::Space(_) => "Share Space",
                ShareTarget::Profile(_) => "Share User",
            },
            copied: None,
            focus,
            first: cx.focus_handle(),
            last: cx.focus_handle(),
            close,
        }
    }

    fn link(&self) -> &Link {
        if self.specific_event {
            self.event_link.as_ref().unwrap_or(&self.base_link)
        } else {
            &self.base_link
        }
    }

    fn copy(&mut self, _: &ClickEvent, _: &mut Window, cx: &mut Context<Self>) {
        cx.write_to_clipboard(ClipboardItem::new_string(self.link().url.clone()));
        self.copied = Some(cx.spawn(async |this, cx| {
            cx.background_executor()
                .timer(std::time::Duration::from_secs(2))
                .await;
            let _ = this.update(cx, |this, cx| {
                this.copied = None;
                cx.notify();
            });
        }));
        cx.notify();
    }
}

impl Render for ShareMessage {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let colors = Theme::global(cx).tokens.colors;
        let delta = window.text_style().font_size.to_pixels(window.rem_size()) - px(16.);
        let title = self.title;
        let choice = if self.from_message {
            "Link to selected message"
        } else {
            "Link to most recent message"
        };
        let toggle = cx.listener(|this, _: &ClickEvent, _, cx| {
            this.specific_event = !this.specific_event;
            this.copied = None;
            cx.notify();
        });
        let copy = if self.copied.is_some() {
            "Link copied"
        } else {
            "Copy link"
        };
        let button = |id: &'static str, label: &'static str| {
            Button::new(id)
                .accessibility_label(label)
                .cursor_pointer()
                .border_1()
                .border_color(colors.border)
                .rounded_full()
                .hover(|el| el.border_color(colors.foreground))
                .focus(|el| el.border_2().border_color(colors.primary))
        };
        div()
            .id("share-card")
            .role(Role::Dialog)
            .aria_label(title)
            .relative()
            .text_color(colors.foreground)
            .text_size(px(15.) + delta)
            .bg(colors.background)
            .rounded(px(24.))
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
                    .items_center()
                    .py(px(32.))
                    .px(px(if window.viewport_size().width < px(520.) {
                        16.
                    } else {
                        40.
                    }))
                    .gap(px(24.))
                    .child(
                        div()
                            .text_center()
                            .px(px(30.))
                            .text_size(px(24.) + delta)
                            .line_height(px(30.) + delta)
                            .font_weight(FontWeight::SEMIBOLD)
                            .child(title),
                    )
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .items_center()
                            .gap(px(22.))
                            .w_full()
                            .when_some(self.link().qr.clone(), |el, code| {
                                el.child(img(code).size(px(200.)).rounded(px(8.)))
                            })
                            .when(self.show_qr && self.link().qr.is_none(), |el| {
                                el.child("QR code unavailable for this link")
                            })
                            .child(
                                div()
                                    .w_full()
                                    .truncate()
                                    .text_center()
                                    .text_color(colors.muted_foreground)
                                    .text_size(px(13.) + delta)
                                    .line_height(px(19.5) + delta)
                                    .font_weight(FontWeight::SEMIBOLD)
                                    .child(self.link().url.clone()),
                            ),
                    )
                    .when(self.event_link.is_some(), |el| {
                        el.child(
                            Checkbox::new("link-target")
                                .accessibility_label(choice)
                                .checked(self.specific_event)
                                .track_focus(&self.first)
                                .flex()
                                .items_center()
                                .gap(px(12.))
                                .cursor_pointer()
                                .font_weight(FontWeight::MEDIUM)
                                .line_height(px(22.5) + delta)
                                .focus(|el| el.text_color(colors.primary))
                                .child(
                                    div()
                                        .size(px(20.))
                                        .flex_none()
                                        .rounded(px(4.))
                                        .border_1()
                                        .border_color(colors.muted_foreground)
                                        .when(self.specific_event, |el| {
                                            el.bg(colors.ring).border_color(colors.ring)
                                                .flex()
                                                .items_center()
                                                .justify_center()
                                                .text_size(px(14.))
                                                .text_color(colors.background)
                                                .child("✓")
                                        }),
                                )
                                .child(choice)
                                .on_change(move |_, event, window, cx| toggle(event, window, cx)),
                        )
                    })
                    .child(
                        button("copy-link", copy)
                            .w_full()
                            .min_h(px(48.) + delta)
                            .border_color(colors.foreground)
                            .bg(colors.foreground)
                            .text_color(colors.background)
                            .gap(px(8.))
                            .font_weight(FontWeight::SEMIBOLD)
                            .when(self.copied.is_some(), |el| el.child("✓"))
                            .when(self.copied.is_none(), |el| {
                                el.child(
                                    svg()
                                        .path("shipped/icons/permalink.svg")
                                        .inherit_color()
                                        .size(px(20.)),
                                )
                            })
                            .child(copy)
                            .when(self.event_link.is_none(), |button| {
                                button.track_focus(&self.first)
                            })
                            .on_click(cx.listener(Self::copy)),
                    )
                    .when(self.show_social, |el| {
                        let services = [
                            (
                                "Facebook",
                                "https://www.facebook.com/sharer/sharer.php",
                                "u",
                                0x4267b2,
                                "M10 24V14H7v-4h3V8q0-5 5-5h3v4h-2q-2 0-2 2v1h4l-1 4h-3v10Z",
                            ),
                            (
                                "Twitter", "https://twitter.com/home", "status", 0x1da1f2,
                                "M4 17q3 0 5-2-2 0-3-2h1q-2-1-2-3l1 .5Q4 9 5 6q3 3.5 7 3.5Q12 4 17 6.5L19 6l-1 1.5 2-.5-2 2Q17 21 4 17Z",
                            ),
                            (
                                "LinkedIn",
                                "https://www.linkedin.com/shareArticle?mini=true",
                                "url",
                                0x0077b5,
                                "M4 9h3.5v11H4ZM4 5.5a1.8 1.8 0 1 0 3.6 0 1.8 1.8 0 1 0-3.6 0M10 9h3.3v1.5C15 8 20 8 20 13v7h-3.5v-6q0-4-3 0v6H10Z",
                            ),
                            (
                                "Reddit", "https://www.reddit.com/submit", "url", 0xff4500,
                                "M11 9l1-5 5 1a1.6 1.6 0 1 1 0 1l-4-.8-.8 3.8q3 0 5 1a2.1 2.1 0 1 1 2 3q0 5-7.2 5T4.8 13a2.1 2.1 0 1 1 2-3Q9 9 11 9M8 12.5a1.2 1.2 0 1 0 2.4 0 1.2 1.2 0 1 0-2.4 0M13.6 12.5a1.2 1.2 0 1 0 2.4 0 1.2 1.2 0 1 0-2.4 0M9 15q3 3 6 0l-.5-.5q-2.5 2-5 0Z",
                            ),
                            (
                                "Email", "mailto:", "body", 0x21c8ee,
                                "M16 9l-1 5c4 1 4-7-2-7-8 0-9 12 1 10v2C2 22 1 5 13 5c9 0 8 12 1 11l-1-.8C6 19 8 7 14 9.5V9ZM13.5 11c-2-1-4 4-.7 2.5Z",
                            ),
                        ];
                        el.child(div().flex().flex_wrap().justify_center().gap(px(12.)).children(
                            services.map(|(name, base, key, color, path)| {
                                button(name, name)
                                    .size(px(48.))
                                    .tooltip(move |_, cx| cx.new(|_| ServiceName(name)).into())
                                    .child(service_icon(color, path))
                                    .on_click(cx.listener(move |this, _, _, cx| {
                                        let mut url =
                                            reqwest::Url::parse(base).expect("fixed sharing URL");
                                        url.query_pairs_mut().append_pair(key, &this.link().url);
                                        cx.open_url(url.as_str());
                                    }))
                            }),
                        ))
                    })
                    .child(
                        button("close", "Close")
                            .absolute()
                            .right(px(16.))
                            .top(px(16.))
                            .size(px(28.))
                            .bg(colors.accent)
                            .text_color(colors.muted_foreground)
                            .child(
                                svg()
                                    .path("shipped/icons/close.svg")
                                    .inherit_color()
                                    .size(px(20.)),
                            )
                            .track_focus(&self.last)
                            .on_click(cx.listener(|this, _, _, _| {
                                let _ = this.close.try_send(FramePage::Chat);
                            })),
                    ),
            )
    }
}

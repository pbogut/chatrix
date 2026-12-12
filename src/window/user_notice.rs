use crate::{backend::Command, config::UserNotice};
use gpui::{prelude::*, *};
use gpui_base::{Button, Link};
use linkify::{LinkFinder, LinkKind};

pub(super) fn sessions(
    reminder: crate::backend::SessionReminder,
    dark: bool,
    cx: &mut Context<super::ChatWindow>,
) -> Div {
    use crate::backend::SessionReminder;
    let (title, review, dismiss) = match &reminder {
        SessionReminder::New { id, name } => (
            format!("New login. Was this you? {name} · {id}"),
            "No",
            "Yes, it was me",
        ),
        SessionReminder::Existing(_) => {
            ("You have unverified sessions".to_owned(), "Review", "Later")
        }
    };
    let button = |label: &'static str, review: bool| {
        let reminder = reminder.clone();
        Button::new(label)
            .accessibility_label(format!("{label}: {title}"))
            .px_2()
            .py_1()
            .on_click(cx.listener(move |this, _, _, _| {
                this.backend.dispatch(Command::DismissSessionReminder {
                    device: this.device.clone(),
                    reminder: reminder.clone(),
                    later: !review,
                });
                if review {
                    let _ = this.frame_tx.try_send(crate::bridge::FramePage::Sessions);
                }
            }))
            .child(label)
    };
    div()
        .flex()
        .flex_wrap()
        .items_center()
        .gap_3()
        .px_3()
        .py_2()
        .bg(rgb(if dark { 0x24292d } else { 0xf0f3f5 }))
        .child(div().flex_1().child(title.clone()))
        .child(button(review, true))
        .child(button(dismiss, false))
}

pub(super) fn analytics(
    owner: String,
    previously_enabled: bool,
    dark: bool,
    cx: &mut Context<super::ChatWindow>,
) -> Div {
    let answer = |label: &'static str, enabled| {
        Button::new(label)
            .accessibility_label(label)
            .px_2()
            .py_1()
            .on_click(cx.listener(move |this, _, _, _| {
                this.backend.dispatch(Command::SetAnalyticsConsent {
                    device: this.device.clone(),
                    enabled: Some(enabled),
                    prompt: true,
                });
            }))
            .child(label)
    };
    let prompt = if previously_enabled {
        format!("Continue sharing usage analytics with {owner}?")
    } else {
        format!("Send usage analytics to {owner}?")
    };
    div()
        .flex()
        .flex_wrap()
        .items_center()
        .gap_3()
        .px_3()
        .py_2()
        .bg(rgb(if dark { 0x24292d } else { 0xf0f3f5 }))
        .child(div().flex_1().child(prompt))
        .child(answer(
            if previously_enabled {
                "Continue analytics"
            } else {
                "Enable analytics"
            },
            true,
        ))
        .when(!previously_enabled, |el| {
            el.child(answer("Decline analytics", false))
        })
        .child(
            Button::new("analytics-info")
                .accessibility_label("Learn more about analytics")
                .px_2()
                .py_1()
                .on_click(cx.listener(|this, _, _, _| {
                    let _ = this.frame_tx.try_send(crate::bridge::FramePage::Analytics);
                }))
                .child("Learn more"),
        )
}

pub(super) fn notifications(
    title: &'static str,
    dark: bool,
    cx: &mut Context<super::ChatWindow>,
) -> Div {
    let button = |label: &'static str, enable| {
        Button::new(label)
            .accessibility_label(format!("{label} desktop notification prompt"))
            .px_2()
            .py_1()
            .on_click(cx.listener(move |this, _, _, _| {
                this.backend.dispatch(Command::AnswerNotificationPrompt {
                    device: this.device.clone(),
                    enable,
                });
            }))
            .child(label)
    };
    div()
        .flex()
        .flex_wrap()
        .items_center()
        .gap_3()
        .px_3()
        .py_2()
        .bg(rgb(if dark { 0x24292d } else { 0xf0f3f5 }))
        .child(
            div()
                .flex_1()
                .child(div().font_weight(FontWeight::SEMIBOLD).child(title))
                .child(div().child("Enable desktop notifications")),
        )
        .child(button("Enable", true))
        .child(button("Dismiss", false))
}

pub(super) fn update_banner(
    update: crate::updates::Update,
    dark: bool,
    cx: &mut Context<super::ChatWindow>,
) -> Div {
    let version = update.version;
    div()
        .flex()
        .flex_wrap()
        .items_center()
        .gap_3()
        .px_3()
        .py_2()
        .bg(rgb(if dark { 0x24292d } else { 0xf0f3f5 }))
        .child(
            div()
                .flex_1()
                .child(format!("Chatrix {version} is available")),
        )
        .child(
            Link::new("update-release")
                .href(update.page)
                .accessibility_label("View available release")
                .underline()
                .open_with(|url, _, _, cx| cx.open_url(url))
                .child("View release"),
        )
        .child(
            Button::new("dismiss-update")
                .accessibility_label("Dismiss update until tomorrow")
                .px_2()
                .py_1()
                .on_click(cx.listener(move |this, _, _, _| {
                    this.backend
                        .dispatch(Command::DismissUpdate(version.clone()));
                }))
                .child("Dismiss"),
        )
}

pub(super) fn banner(notice: UserNotice, dark: bool, cx: &mut Context<super::ChatWindow>) -> Div {
    let accent = rgb(if dark { 0x7adfd1 } else { 0x006d60 });
    let finder = LinkFinder::new();
    let lines = notice.description.lines().enumerate().map(|(index, line)| {
        div()
            .id(("notice-line", index))
            .flex()
            .flex_wrap()
            .children(finder.spans(line).enumerate().map(|(index, span)| {
                let text = span.as_str();
                let href = match span.kind() {
                    Some(LinkKind::Email) => format!("mailto:{text}"),
                    Some(LinkKind::Url)
                        if reqwest::Url::parse(text)
                            .is_ok_and(|url| matches!(url.scheme(), "http" | "https")) =>
                    {
                        text.to_owned()
                    }
                    _ => return div().child(text.to_owned()).into_any_element(),
                };
                Link::new(("notice-link", index))
                    .href(href)
                    .accessibility_label(text.to_owned())
                    .text_color(accent)
                    .underline()
                    .cursor_pointer()
                    .focus(|link| link.border_1().border_color(accent))
                    .open_with(|url, _, _, cx| cx.open_url(url))
                    .child(text.to_owned())
                    .into_any_element()
            }))
    });
    div()
        .flex()
        .items_center()
        .gap_3()
        .px_3()
        .py_2()
        .bg(rgb(if dark { 0x24292d } else { 0xf0f3f5 }))
        .child(
            div()
                .flex_1()
                .min_w_0()
                .flex()
                .flex_col()
                .child(div().font_weight(FontWeight::SEMIBOLD).child(notice.title))
                .children(lines),
        )
        .child(
            Button::new("acknowledge-notice")
                .accessibility_label("Acknowledge notice")
                .px_2()
                .py_1()
                .on_click(
                    cx.listener(|this, _, _, _| this.backend.dispatch(Command::AcknowledgeNotice)),
                )
                .child("OK"),
        )
}

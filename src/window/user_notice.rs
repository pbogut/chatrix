use crate::{backend::Command, config::UserNotice};
use gpui::{prelude::*, *};
use gpui_base::{Button, Link};
use linkify::{LinkFinder, LinkKind};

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

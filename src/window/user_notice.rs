use crate::{backend::Command, config::UserNotice};
use gpui::{prelude::*, *};
use gpui_base::Button;
use linkify::{LinkFinder, LinkKind};

pub(super) fn banner(notice: UserNotice, dark: bool, cx: &mut Context<super::ChatWindow>) -> Div {
    let accent = rgb(if dark { 0x7adfd1 } else { 0x006d60 });
    let mut links = Vec::new();
    let mut ranges = Vec::new();
    for link in LinkFinder::new().links(&notice.description) {
        let url = match link.kind() {
            LinkKind::Email => format!("mailto:{}", link.as_str()),
            LinkKind::Url
                if reqwest::Url::parse(link.as_str())
                    .is_ok_and(|url| matches!(url.scheme(), "http" | "https")) =>
            {
                link.as_str().to_owned()
            }
            _ => continue,
        };
        ranges.push(link.start()..link.end());
        links.push(url);
    }
    let text =
        StyledText::new(notice.description).with_highlights(ranges.iter().cloned().map(|range| {
            (
                range,
                HighlightStyle {
                    color: Some(accent.into()),
                    underline: Some(UnderlineStyle::default()),
                    ..Default::default()
                },
            )
        }));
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
                .child(InteractiveText::new("notice-description", text).on_click(
                    ranges,
                    move |index, _, cx| {
                        cx.open_url(&links[index]);
                    },
                )),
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

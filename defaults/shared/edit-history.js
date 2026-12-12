import { div } from "gpui-kit";
import { Button, Scrollbar, ScrollHandle, TextView, h_flex, v_flex } from "gpui-base";
import { formatTimestamp, messageEdits } from "chatrix";
import { dateDivider } from "./timestamp.js";

// Compare whole words, keeping whitespace and emoji sequences together.
// Escape both versions before adding markup. Formatted messages already
// have a sanitized tree, including code blocks, quotes and masked spoilers.
function changedText(before, after) {
  if (before.formattedBody || after.formattedBody || before.body === after.body) return null;
  const words = text => text.match(/\s+|\S+/g) || [];
  const left = words(before.body), right = words(after.body);
  let start = 0, end = 0;
  while (start < left.length && left[start] === right[start]) start++;
  while (end < Math.min(left.length, right.length) - start &&
    left[left.length - 1 - end] === right[right.length - 1 - end]) end++;
  const html = tokens => tokens.join("").replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/\n/g, "<br>");
  const deleted = html(left.slice(start, left.length - end));
  const added = html(right.slice(start, right.length - end));
  return html(left.slice(0, start)) +
    (deleted ? `<mark color="#ff4c551a"><font color="#ff4c55"><del>${deleted}</del></font></mark>` : "") +
    (added ? `<mark color="#1aa97b1a"><font color="#1aa97b"><u>${added}</u></font></mark>` : "") +
    html(right.slice(right.length - end));
}

export function editedMarker(row, {colors, fontDelta}, t) {
  const time = row.editedAt != null && formatTimestamp(row.editedAt);
  const label = time ? t("Edited at {date}. Click to view edits.", {date:`${time.date} ${time.clock}`})
    : t("Click to view edits");
  const key = "edits:" + row.id;
  const marker = row.message && row.eventId
    ? Button.new(key).item_action(key).accessibility_label(label).tooltip(label)
      .cursor_pointer().hover(el => el.underline()).focus(el => el.bg(colors.selected))
    : div();
  // The message line already supplies 4 px of Element's 9 px text gap.
  return marker.flex_none().ml(3).px(2).text_color(colors.muted).text_size(12 + fontDelta)
    .line_height(`${Math.round(22 * (15 + fontDelta) / 15)}px`).child(t("(edited)"));
}

export class EditHistory {
  constructor(cx) {
    this.closeFocus = cx.focus_handle();
    this.scroll = ScrollHandle.new();
    cx.bind_keys([{keystroke:"escape", action:"close-message-edits", context:"MessageEdits"}]);
  }
  open(room, row, cx) {
    if (!row?.edited || !row.message || !row.eventId) return;
    this.page = {room, id:row.id, event:row.eventId, versions:[], next:null};
    this.closeFocus.focus();
    this.load(cx);
  }
  load(cx) {
    const page = this.page;
    if (!page || page.loading) return;
    page.loading = true;
    page.error = "";
    cx.notify();
    cx.spawn(async cx => {
      try {
        const {versions, next} = await messageEdits(page.room, page.id, page.next);
        const start = page.versions.length;
        const seen = new Set(page.versions.map(v => v.eventId));
        for (const version of versions) {
          if (seen.has(version.eventId)) continue;
          seen.add(version.eventId);
          const newer = page.versions[page.versions.length - 1];
          if (newer) newer.diff = changedText(version, newer);
          page.versions.push(version);
        }
        page.next = next;
        if (this.page === page && page.versions.length > start) {
          this.scroll.scroll_to_item(start && !next ? page.versions.length - 1 : start);
        }
      } catch (error) {
        page.error = String(error);
      }
      page.loading = false;
      if (this.page === page) cx.notify();
    });
  }
  render(row, {colors, fontDelta}, t, restore) {
    const page = this.page;
    if (!row?.edited || row.hiddenByPolicy || row.eventId !== page.event) {
      this.page = null;
      return null;
    }
    const close = cx => { this.page = null; restore(); cx.notify(); };
    const button = (id, label, action) => Button.new(id).accessibility_label(label).cursor_pointer()
      .p(5).rounded(4).bg(colors.field).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => action(cx));
    let day;
    return v_flex().flex_none().border_t(1).border_color(colors.border).p(8).gap(4)
      .key_context("MessageEdits").on_action("close-message-edits", (_, cx) => close(cx))
      .child(h_flex().items_center()
        .child(div().flex_1().font_semibold().child(t("Message edits")))
        .when(!page.loading && !!(page.error || page.next), el => {
          const label = t(page.error ? "Retry" : "Earlier edits");
          return el.child(button("earlier-edits", label, cx => {
            this.closeFocus.focus();
            this.load(cx);
          }).mr(8).child(label));
        })
        .child(button("close-edits", t("Close message edits"), close).track_focus(this.closeFocus).child(t("Close"))))
      .child(div().relative().child(v_flex().id("edit-versions-" + row.id).max_h(245).overflow_y_scroll().track_scroll(this.scroll)
        .children(page.versions.map(version => {
          const time = formatTimestamp(version.timestamp);
          const newDay = time && day !== time.date;
          day = time?.date;
          return v_flex().flex_none()
            .when(newDay, el => el.child(dateDivider("version-day-" + version.eventId, time.dayLabel, colors, fontDelta)))
            .child(h_flex().items_start().gap(8).py(2).rounded(4).hover(el => el.bg(colors.field))
              .child(div().flex_none().w(48).text_center().text_color(colors.muted)
                .text_size(11 + fontDelta).line_height(`${22 + fontDelta}px`).child(time?.clock || ""))
              .child(div().flex_1().min_w(0).text_size(15 + fontDelta)
                .child(version.diff || version.formattedBody
                  ? TextView.html("version-" + version.eventId, version.diff || version.formattedBody).scrollable(false)
                    .text_size(15 + fontDelta).text_color(colors.text)
                  : div().line_height(`${22 + fontDelta}px`).child(version.body)))
              .when(version.original, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(t("Original")))));
        }))
        .when(page.loading, el => el.child(t("Loading edits…")))
        .when(!!page.error, el => el.child(div().text_color(colors.critical).child(page.error))))
        .child(Scrollbar.vertical("edit-versions-" + row.id).absolute().inset_0()));
  }
}

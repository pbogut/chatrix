import { div, list, svg } from "gpui-kit";
import { Button, Popup, h_flex, v_flex } from "gpui-base";
import { contactLabel, formatTimestamp, openProfile } from "chatrix";
import { avatar } from "./avatar.js";

function reader(id, member) {
  const person = member(id);
  return {id, name:contactLabel(id) || person?.name || id, avatar:person?.avatar};
}

// Resolve this once per list render, only when a visible message needs a check.
// Notices and queued sends don't displace the last successful message. A reply
// from someone else does, even if reader pictures are hidden.
export function messageReceipts(count, item, member, {colors, showReadReceipts}, t, menu) {
  let latest;
  const lastSent = () => {
    for (let i = count - 1; i >= 0; i--) {
      const row = item(i);
      if (row?.eventId && !row.status && (row.message || row.poll)) return row.id;
    }
    return null;
  };
  return (row, disabled = false) => {
    if (row.hiddenByPolicy) return null;
    if (showReadReceipts && row.readReceipts.length) return receiptButton(row, member, colors, t).disabled(disabled)
      .when(menu.triggerRow === row.id, el => el.track_focus(menu.trigger));
    if (!row.own || !(row.message || row.poll)) return null;
    if (!row.status) {
      if (latest === undefined) latest = lastSent();
      if (row.id !== latest) return null;
    }
    const failed = row.status.startsWith("Failed:");
    const icon = failed ? "alert" : row.status ? "sending" : "sent";
    const label = t(failed ? "Failed to send" : row.status ? "Sending your message…" : "Your message was sent");
    return div().id(icon + "-" + row.id).role("status").accessibility_label(label).tooltip(label)
      .w(24).h(24).p(4).text_color(failed ? colors.critical : colors.secondaryIcon)
      .child(svg("shipped/icons/" + icon + ".svg").w(16).h(16));
  };
}

function receiptButton(row, member, colors, t) {
  const receipts = row.readReceipts;
  const people = receipts.slice(0, receipts.length > 4 ? 3 : 4).map(r => reader(r.userId, member));
  const more = receipts.length - people.length;
  const names = people.map(p => p.name).join(", ");
  const label = t("Read by {names}", {names}) + (more ? ` +${more}` : "");
  const key = "readers:" + row.id;
  return Button.new(key).item_action(key, true).accessibility_label(label).tooltip(label)
    .cursor_pointer().rounded(6).p(4).gap(4).items_center().hover(el => el.bg(colors.selected))
    .focus(el => el.bg(colors.selected))
    .when(more > 0, el => el.child(div().text_size(11).text_color(colors.muted).child("+" + more)))
    .child(div().relative().h(16).w(16 + 10 * (people.length - 1))
      .children(people.map((p, i) => div().absolute().right(10 * i).p(1).rounded(8).bg(colors.background)
        .child(avatar(p.avatar, p.name, p.id, 14))).reverse()));
}

export class ReaderMenu {
  constructor(cx) {
    this.trigger = cx.focus_handle();
    this.focus = cx.focus_handle();
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"dismiss-readers", context:"ChatrixReaders"})));
  }
  open(id, bounds, cx) {
    if (id === this.row) return this.close(cx, true);
    this.row = this.triggerRow = id;
    this.bounds = bounds;
    this.selected = null;
    this.focus.focus();
    cx.notify();
  }
  close(cx, restore = false) {
    this.row = null;
    if (restore) this.trigger.focus();
    cx?.notify();
  }
  render(row, member, {colors, fontDelta}, t) {
    const receipts = row.readReceipts;
    const {x, y, width, height} = this.bounds;
    const below = y + height < window.viewport_size().height / 2;
    const line = Math.round((12 + fontDelta) * 1.25);
    const rowHeight = Math.max(44, 16 + 2 * line);
    const space = below ? window.viewport_size().height - y - height : y;
    const padding = 32 + Math.max(line, 15); // Title, header spacing and bottom inset.
    const listHeight = Math.max(rowHeight, Math.min(receipts.length * rowHeight, Math.min(300, space - 18) - padding));
    const cursor = Math.max(0, receipts.findIndex(r => r.userId === this.selected));
    this.selected = receipts[cursor].userId;
    const title = t(receipts.length === 1 ? "Seen by 1 person" : "Seen by {count} people", {count:receipts.length});
    const today = formatTimestamp(Date.now())?.date;
    const menu = v_flex().id("readers").w(222).rounded(8).shadow_lg().bg(colors.background)
      .border(1).border_color(colors.border).text_color(colors.text).text_size(12 + fontDelta).pb(8)
      .key_context("ChatrixReaders").on_action("dismiss-readers", (_, cx) => this.close(cx, true))
      .on_mouse_down_out((_, cx) => {
        // A click on a timeline row underneath would also open its sender's profile.
        cx.stop_propagation();
        this.close(cx, true);
      })
      .on_key_down(({key}, cx) => {
        if (!["home", "end", "up", "down"].includes(key)) return;
        const n = receipts.length;
        const i = key === "home" ? 0 : key === "end" ? n - 1 : (cursor + (key === "up" ? -1 : 1) + n) % n;
        this.selected = receipts[i].userId;
        this.focus.focus();
        cx.notify();
        cx.stop_propagation();
      })
      .child(h_flex().pl(16).pr(10).pt(16).pb(8).items_center()
        .child(div().flex_1().min_w(0).truncate().line_height(`${line}px`).font_semibold().child(title))
        .child(Button.new("close-receipts").accessibility_label(t("Close read receipts")).cursor_pointer()
          .rounded(6).hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
          .on_click((_, cx) => this.close(cx, true)).child(svg("shipped/icons/close.svg").w(15).h(15))))
      .child(div().px(12).h(listHeight).child(list("receipt-list-" + row.id, receipts.length, i => receipts[i].userId, i => {
        const {userId, timestamp} = receipts[i];
        const p = reader(userId, member);
        const when = timestamp == null ? null : formatTimestamp(timestamp);
        const time = when ? `${when.dayLabel} ${when.clock}` : "";
        return Button.new("reader-" + p.id).item_action(p.id).w_full().h(rowHeight)
          .tab_stop(i === cursor).when(i === cursor, el => el.track_focus(this.focus))
          .accessibility_label(t("View profile: {name}", {name:p.name}) + (time ? ", " + time : ""))
          .tooltip(p.id).cursor_pointer().justify_start().items_center().pl(12).pr(4).gap(8).rounded(8)
          .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.field))
          .child(avatar(p.avatar, p.name, p.id, 24))
          .child(v_flex().flex_1().min_w(0).gap(4).line_height(`${line}px`)
            .child(div().truncate().child(p.name))
            .when(!!time, el => el.child(div().truncate().text_color(colors.muted).child(when.date === today ? when.clock : time))));
      }, {scrollTo:cursor}).size_full().on_item_click((id, cx) => {
        this.close(cx, true);
        cx.spawn(async () => { await openProfile(id); });
      })));
    return Popup.new("receipt-popup", div()).absolute().anchor(below ? "top_right" : "bottom_right")
      .anchor_position(x + width, below ? y + height + 8 : y - 8).content(menu);
  }
}

import { div, list, svg } from "gpui-kit";
import { Button, h_flex, v_flex } from "gpui-base";
import { contactLabel, formatTimestamp, openProfile } from "chatrix";
import { avatar } from "./avatar.js";

function reader(id, member) {
  const person = member(id);
  return {id, name:contactLabel(id) || person?.name || id, avatar:person?.avatar};
}

// Resolve this once per list render, only when a visible message needs a check.
// Notices and queued sends don't displace the last successful message. A reply
// from someone else does, even if reader pictures are hidden.
export function messageReceipts(count, item, member, {colors, showReadReceipts}, t) {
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
    if (showReadReceipts && row.readReceipts.length) return receiptButton(row, member, colors, t).disabled(disabled);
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
  return Button.new(key).item_action(key).accessibility_label(label).tooltip(label)
    .cursor_pointer().rounded(6).p(4).gap(4).items_center().hover(el => el.bg(colors.selected))
    .focus(el => el.bg(colors.selected))
    .when(more > 0, el => el.child(div().text_size(11).text_color(colors.muted).child("+" + more)))
    .child(div().relative().h(16).w(16 + 10 * (people.length - 1))
      .children(people.map((p, i) => div().absolute().right(10 * i).p(1).rounded(8).bg(colors.background)
        .child(avatar(p.avatar, p.name, p.id, 14))).reverse()));
}

export function receiptPanel(row, member, colors, fontDelta, t, close, closeFocus) {
  const receipts = row.readReceipts;
  const height = Math.min(240, receipts.length * Math.max(40, 50 + 3 * fontDelta));
  return v_flex().border_t(1).border_color(colors.border).p(8).gap(4)
    .child(h_flex().items_center()
      .child(div().flex_1().font_semibold().child(t("Read receipts: {count}", {count:row.readReceipts.length})))
      .child(Button.new("close-receipts").accessibility_label(t("Close read receipts")).cursor_pointer()
        .when(!!closeFocus, button => button.track_focus(closeFocus))
        .p(5).rounded(4).bg(colors.field).focus(el => el.bg(colors.selected))
        .on_click((_, cx) => close(cx)).child(t("Close"))))
    .child(list("receipt-list-" + row.id, receipts.length, i => receipts[i].userId, i => {
        const {userId, timestamp} = receipts[i];
        const p = reader(userId, member);
        const when = timestamp == null ? null : formatTimestamp(timestamp);
        const time = when ? `${when.dayLabel} ${when.clock}` : "";
        return Button.new("reader-" + p.id).item_action(p.id).w_full()
          .accessibility_label(t("View profile: {name}", {name:p.name}) + (time ? ", " + time : ""))
          .tooltip(p.id).cursor_pointer().justify_start().items_center().p(4).gap(8).rounded(6).flex_none()
          .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
          .child(avatar(p.avatar, p.name, p.id, 24))
          .child(v_flex().min_w(0).child(div().truncate().text_size(14 + fontDelta).child(p.name))
            .when(!!time, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted).child(time))));
      }).h(height).on_item_click((id, cx) => {
        close(cx);
        cx.spawn(async () => { await openProfile(id); });
      }));
}

import { div, svg } from "gpui-kit";
import { Button, Toggle, h_flex } from "gpui-base";
import { markUnread, roomNotificationMode, setFavourite, setLowPriority, setRoomNotificationMode } from "chatrix";

export function roomControl(title, label, icon, choose, checked, focus, colors, compact = false, key = icon || title) {
  const size = compact ? 16 : 24;
  const control = checked === undefined ? Button.new(key).when(!!choose, el => el.on_click((_, cx) => choose(cx)))
    : Toggle.new(key).pressed(checked).on_change((_, cx) => choose(cx));
  return control.accessibility_label(label).track_focus(focus)
    .min_h(compact ? 38.5 : 40).pl(compact ? 12 : 8).pr(compact ? 16 : 8).gap(compact ? 14 : 12)
    .items_center().rounded(compact ? 0 : 6).cursor_pointer()
    .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
    .when(icon === "leave", el => el.text_color(colors.critical))
    .child(icon ? svg(`shipped/icons/${icon}.svg`).w(size).h(size) : div().w(size))
    .child(div().flex_1().min_w(0).child(title))
    .when(compact && !!checked, el => el.text_color(colors.brand).child(svg("shipped/icons/check.svg").w(16).h(16)))
    .when(!compact && checked !== undefined, el => el.child(h_flex().w(36).h(20).rounded(10).border(1).p(1)
      .border_color(checked ? colors.brand : colors.listMuted)
      .when(checked, el => el.bg(colors.brand).justify_end())
      .child(div().w(16).h(16).rounded(8).bg(checked ? colors.panel : colors.listMuted))));
}

export function roomFlags({id, name, favourite, lowPriority}, unread, add, run, t) {
  add(unread ? "Mark as read" : "Mark as unread",
    t(unread ? "Mark {name} as read" : "Mark {name} as unread", {name}), unread ? "mark-read" : "invitation",
    run(() => markUnread(id, !unread)));
  add(favourite ? "Favourited" : "Favourite", t(favourite ? "Unfavourite {name}" : "Favourite {name}", {name}),
    "favourite", run(() => setFavourite(id, !favourite), true), favourite);
  add("Low priority", t(lowPriority ? "Restore priority for {name}" : "Set low priority for {name}", {name}),
    "low-priority", run(() => setLowPriority(id, !lowPriority), true), lowPriority);
}

export function notificationChoices(id, focus, colors, t, run, compact = false) {
  const modes = {default:compact ? "Match default setting" : "Match default settings", all:"All messages", mentions:"Mentions and keywords", mute:"Mute room"};
  const current = roomNotificationMode(id);
  return Object.entries(modes).map(([mode, label], i) => Toggle.new("mode-" + mode)
    .accessibility_label(t(label)).pressed(mode === current).track_focus(focus[i])
    .min_h(compact ? 38.5 : 40).px(compact ? 12 : 8).gap(8).items_center().rounded(compact ? 0 : 6).cursor_pointer()
    .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
    .on_change((_, cx) => run(cx, () => setRoomNotificationMode(id, mode)))
    .child(div().flex_1().min_w(0).child(t(label)))
    .when(mode === current, el => compact
      ? el.text_color(colors.brand).child(svg("shipped/icons/check.svg").w(16).h(16))
      : el.child(div().w(24).text_size(20).child("✓"))));
}

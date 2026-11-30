import { View, div, svg } from "gpui-kit";
import { Button, v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, presentation, roomPanel, hasRoomPanel, showRoomPanel, closeRoomPanel, openRoomSettings, roomSearchOpen, showRoomSearch, threadActivity } from "chatrix";

export default class Header extends View {
  render() {
    const room = rooms().find(r => r.id === selectedRoom());
    const { colors, fontDelta } = presentation();
    const toggle = page => roomPanel() === page ? closeRoomPanel() : showRoomPanel(page);
    const activity = threadActivity().find(a => a.room === room?.id);
    const threadLabel = activity ? "Threads: " + ({highlight:"unread mention", notification:"unread notification", activity:"unread replies"}[activity.level]) : "Threads";
    const button = (id, label) => Button.new(id).cursor_pointer().rounded(6)
      .accessibility_label(label).focus(el => el.bg(colors.selected));
    const tab = (page, name) => button(page, name).px(6).py(4)
      .bg(roomPanel() === page ? colors.selected : colors.panel).hover(el => el.bg(colors.field))
      .text_size(13 + fontDelta).on_click(() => toggle(page)).child(name);
    const title = v_flex().min_w(0).child(div().truncate().font_semibold().child(room?.name ?? "Choose a room"))
      .when(!!room?.topic, el => el.child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted).child(room.topic)));
    return h_flex().size_full().items_center().gap(12).px(16).bg(colors.background).text_color(colors.text)
      .border_b(1).border_color(colors.border).text_size(16 + fontDelta)
      .when(!!room, el => el.child(button("room-avatar", "Open room settings").tab_stop(false).flex_none()
        .on_click(() => openRoomSettings(room.id)).child(avatar(room.avatar, room.name, room.dmPartner || room.id, 40))))
      .child(room && hasRoomPanel() ? button("room-name", "Room info: " + room.name).min_w(0).flex_1().justify_start()
        .hover(el => el.bg(colors.field)).on_click(() => toggle("info")).child(title.w_full()) : title.flex_1())
      .when(!!room, el => el.child(button("search", "Search this room").px(6).py(4)
        .bg(roomSearchOpen() ? colors.selected : colors.panel).hover(d => d.bg(colors.field))
        .text_size(13 + fontDelta).on_click(() => showRoomSearch(!roomSearchOpen())).child("Search")))
      .when(!!room && hasRoomPanel(), el => el
        .child(button("threads", threadLabel).tooltip(threadLabel).relative().w(36).h(36).items_center().justify_center()
          .bg(roomPanel() === "threads" ? colors.selected : colors.panel).hover(d => d.bg(colors.field))
          .text_color(colors.muted).on_click(() => toggle("threads")).child(svg("shipped/icons/threads.svg").w(20).h(20))
          .when(!!activity, d => d.child(div().absolute().right(3).top(3).w(8).h(8).rounded(4)
            .bg(activity.level === "highlight" ? colors.critical : activity.level === "notification" ? colors.brand : colors.muted))))
        .child(tab("info", "Room info")).child(tab("people", "People")));
  }
}

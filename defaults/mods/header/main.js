import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, presentation, roomPanel, hasRoomPanel, showRoomPanel, closeRoomPanel, roomSearchOpen, showRoomSearch } from "chatrix";

export default class Header extends View {
  render() {
    const room = rooms().find(r => r.id === selectedRoom());
    const { colors, fontDelta } = presentation();
    const tab = (page, name) => div().id(page).cursor_pointer().rounded(6).px(6).py(4)
      .bg(roomPanel() === page ? colors.selected : colors.panel).hover(el => el.bg(colors.field))
      .text_size(13 + fontDelta).on_click(() => roomPanel() === page ? closeRoomPanel() : showRoomPanel(page)).child(name);
    return h_flex().size_full().items_center().gap(12).px(16).bg(colors.background).text_color(colors.text)
      .border_b(1).border_color(colors.border).text_size(16 + fontDelta)
      .when(!!room, el => el.child(avatar(room.avatar, room.name, room.dmPartner || room.id, 36)))
      .child(v_flex().min_w(0).flex_1().child(div().truncate().font_semibold().child(room?.name ?? "Choose a room"))
         .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted).child(room?.topic ?? "")))
      .when(!!room, el => el.child(div().id("search").cursor_pointer().rounded(6).px(6).py(4)
        .bg(roomSearchOpen() ? colors.selected : colors.panel).hover(d => d.bg(colors.field))
        .text_size(13 + fontDelta).accessibility_label("Search this room").on_click(() => showRoomSearch(!roomSearchOpen())).child("Search")))
      .when(!!room && hasRoomPanel(), el => el.child(tab("info", "Room info")).child(tab("people", "People")));
  }
}

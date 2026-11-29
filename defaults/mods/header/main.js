import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, presentation } from "chatrix";

export default class Header extends View {
  render() {
    const room = rooms().find(r => r.id === selectedRoom());
    const { colors, fontDelta } = presentation();
    return h_flex().size_full().items_center().gap(12).px(16).bg(colors.background).text_color(colors.text)
      .border_b(1).border_color(colors.border).text_size(16 + fontDelta)
      .when(!!room, el => el.child(avatar(room.avatar, room.name, room.id, 36)))
      .child(v_flex().child(div().font_semibold().child(room?.name ?? "Choose a room"))
         .child(div().text_size(12 + fontDelta).text_color(colors.muted).child(room?.topic ?? "")));
  }
}

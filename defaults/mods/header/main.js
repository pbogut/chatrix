import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom } from "chatrix";

export default class Header extends View {
  render() {
    const room = rooms().find(r => r.id === selectedRoom());
    return h_flex().size_full().items_center().gap(12).px(16).bg("#243141").text_color("#eff5fc")
      .when(!!room, el => el.child(avatar(room.avatar, room.name, room.id, 36)))
      .child(v_flex().child(div().font_semibold().child(room?.name ?? "Choose a room"))
        .child(div().text_size(12).text_color("#adbdcd").child(room?.topic ?? "")));
  }
}

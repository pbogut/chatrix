import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { rooms, selectedRoom } from "chatrix";

export default class Header extends View {
  render() {
    const room = rooms().find(r => r.id === selectedRoom());
    return v_flex().size_full().justify_center().px(20).bg("#243141").text_color("#eff5fc")
      .child(div().font_semibold().child(room ? "#  " + room.name : "Choose a room"))
      .child(div().text_size(11).text_color("#9eafc0").child(room?.id ?? ""));
  }
}

import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, selectedSpace, selectRoom } from "chatrix";

export default class Rooms extends View {
  render() {
    const joined = rooms();
    const space = joined.find(r => r.id === selectedSpace());
    const visible = joined.filter(r => !r.space && (!space || space.children.includes(r.id)));
    return v_flex().id("room-list").size_full().bg("#1b2431").text_color("#e6eef6").p(12)
      .child(div().py(12).font_semibold().child(space?.name ?? "All rooms"))
      .child(v_flex().id("room-scroll").min_h(0).overflow_y_scrollbar().gap(3)
         .children(visible.map(r => h_flex().id(r.id).items_center().gap(8).cursor_pointer().p(6).rounded(6)
          .bg(r.id === selectedRoom() ? "#354962" : "#1b2431")
           .on_click(() => selectRoom(r.id)).child(avatar(r.avatar, r.name, r.id, 32)).child(r.name))))
      .when(!visible.length, e => e.child(div().text_color("#9daebf").child("No joined rooms")));
  }
}

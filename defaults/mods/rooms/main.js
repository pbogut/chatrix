import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, selectedSpace, selectRoom, presentation } from "chatrix";

export default class Rooms extends View {
  render() {
    const joined = rooms();
    const { colors, compact, fontDelta } = presentation();
    const space = joined.find(r => r.id === selectedSpace());
    const visible = joined.filter(r => !r.space && (!space || space.children.includes(r.id)));
    return v_flex().id("room-list").size_full().bg(colors.panel).text_color(colors.text)
      .border_r(1).border_color(colors.border).text_size(16 + fontDelta).p(12)
      .child(div().py(12).font_semibold().child(space?.name ?? "All rooms"))
      .child(v_flex().id("room-scroll").min_h(0).overflow_y_scrollbar().gap(3)
         .children(visible.map(r => h_flex().id(r.id).items_center().gap(8).cursor_pointer().p(compact ? 3 : 6).rounded(6)
           .bg(r.id === selectedRoom() ? colors.selected : colors.panel).hover(el => el.bg(colors.selected))
           .on_click(() => selectRoom(r.id)).child(avatar(r.avatar, r.name, r.id, 32)).child(r.name))))
       .when(!visible.length, e => e.child(div().text_color(colors.muted).child("No joined rooms")));
  }
}

import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { members } from "chatrix";

export default class Members extends View {
  render() {
    const people = members();
    return v_flex().size_full().bg("#1b2431").text_color("#dfeaf4").p(12)
      .child(div().font_semibold().py(12).child(`Members · ${people.length}`))
      .child(v_flex().id("member-scroll").min_h(0).overflow_y_scrollbar()
         .children(people.map(p => h_flex().id(p.id).items_center().gap(8).py(4)
           .child(avatar(p.avatar, p.name, p.id, 28)).child(p.name))));
  }
}

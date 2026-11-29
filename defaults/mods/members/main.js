import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { members } from "chatrix";

export default class Members extends View {
  render() {
    const people = members();
    return v_flex().size_full().bg("#1b2431").text_color("#dfeaf4").p(12)
      .child(div().font_semibold().py(12).child(`Members · ${people.length}`))
      .child(v_flex().id("member-scroll").min_h(0).overflow_y_scrollbar()
        .children(people.map(p => div().id(p.id).py(4).child(p.name))));
  }
}

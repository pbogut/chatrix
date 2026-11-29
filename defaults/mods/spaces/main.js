import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedSpace, selectSpace, openSettings } from "chatrix";

export default class Spaces extends View {
  render() {
    const spaces = [{ id: "", name: "All" }, ...rooms().filter(r => r.space)];
    return v_flex().size_full().bg("#111925").p(8).gap(8).text_color("#ecf4fa")
      .child(v_flex().id("space-scroll").flex_1().min_h(0).overflow_y_scrollbar().gap(8)
        .children(spaces.map(s => div().id("space-" + s.id).p(6).rounded(8).cursor_pointer()
          .bg(s.id === selectedSpace() ? "#286557" : "#263445")
           .on_click(() => selectSpace(s.id)).when(!!s.id, el => el.child(avatar(s.avatar, s.name, s.id, 30))).child(s.name))))
      .child(div().id("settings").cursor_pointer().text_size(12).on_click(openSettings).child("Settings"));
  }
}

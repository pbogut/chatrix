import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedSpace, selectSpace, openSettings, presentation } from "chatrix";

export default class Spaces extends View {
  render() {
    const spaces = [{ id: "", name: "All" }, ...rooms().filter(r => r.space)];
    const { colors, fontDelta } = presentation();
    return v_flex().size_full().bg(colors.panel).border_r(1).border_color(colors.border)
      .p(8).gap(8).text_color(colors.text).text_size(16 + fontDelta)
      .child(v_flex().id("space-scroll").flex_1().min_h(0).overflow_y_scrollbar().gap(8)
        .children(spaces.map(s => div().id("space-" + s.id).p(6).rounded(8).cursor_pointer()
           .bg(s.id === selectedSpace() ? colors.selected : colors.panel).hover(el => el.bg(colors.field))
           .on_click(() => selectSpace(s.id)).when(!!s.id, el => el.child(avatar(s.avatar, s.name, s.id, 30))).child(s.name))))
      .child(div().id("settings").cursor_pointer().text_size(12).on_click(() => openSettings()).child("Settings"));
  }
}

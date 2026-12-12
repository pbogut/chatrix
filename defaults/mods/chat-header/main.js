import { View, div, svg } from "gpui-kit";
import { Button, h_flex } from "gpui-base";
import { closeRoomPanel, hasRoomPanel, presentation } from "chatrix";
import { translator } from "./language.js";

export default class ChatHeader extends View {
  render() {
    const {colors, fontDelta, language} = presentation();
    const t = translator(language);
    return h_flex().size_full().px(16).items_center().bg(colors.background)
      .border_l(1).border_b(1).border_color(colors.panelDivider).text_color(colors.muted)
      .child(div().min_w(0).flex_1().truncate().font_medium().text_size(15 + fontDelta).child(t("Chat")))
      .when(hasRoomPanel(), el => el.child(Button.new("close-chat").accessibility_label(t("Close")).tooltip(t("Close"))
        .w(28).h(28).flex_none().rounded(14).items_center().justify_center().cursor_pointer()
        .bg(colors.eventCard).hover(b => b.bg(colors.field)).focus(b => b.border(1).border_color(colors.accent))
        .on_click(() => closeRoomPanel()).child(svg("shipped/icons/close.svg").w(20).h(20))));
  }
}

import { div, svg } from "gpui-kit";
import { Button, h_flex } from "gpui-base";

export function panelButton(icon, label, colors, action, id = "panel-" + icon) {
  return Button.new(id).accessibility_label(label).tooltip(label)
    .w(28).h(28).flex_none().rounded(14).items_center().justify_center().text_color(colors.muted).cursor_pointer()
    .hover(el => el.bg(colors.field)).focus(el => el.border(1).border_color(colors.accent))
    .on_click((event, cx) => action(cx, event)).child(svg(`shipped/icons/${icon}.svg`).w(20).h(20));
}

export function panelHeader({colors, fontDelta}, title, {backLabel, back, closeLabel, close, options}) {
  return h_flex().flex_none().px(16).h(64).gap(12).items_center().border_b(1).border_color(colors.panelDivider)
    .when(!!back, el => el.child(panelButton("chevron-left", backLabel, colors, back).bg(colors.eventCard)))
    .child(div().flex_1().min_w(0).truncate().font_medium().text_color(colors.muted).text_size(15 + fontDelta)
      .child(title))
    .when(!!options, el => el.child(options))
    .child(panelButton("close", closeLabel, colors, close).bg(colors.eventCard));
}

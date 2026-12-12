import { svg } from "gpui-kit";
import { Button, v_flex } from "gpui-base";

export function actionMenu(actions, focus, close, {colors, fontDelta}, t) {
  const plain = actions.every(([, icon]) => !icon);
  return v_flex().min_w(191).rounded(12).shadow_lg().bg(colors.panel).text_color(colors.text)
    .border(1).border_color(colors.border)
    .when(plain, el => el.min_w(200).py(15))
    .on_key_down((event, cx) => {
      if (event.key === "escape" || event.key === "tab") {
        close(cx);
        cx.stop_propagation();
        return;
      }
      if (!["home", "end", "up", "down"].includes(event.key)) return;
      const current = focus.findIndex(item => item.is_focused());
      const index = event.key === "home" ? 0 : event.key === "end" ? actions.length - 1 :
        (Math.max(current, 0) + (event.key === "up" ? -1 : 1) + actions.length) % actions.length;
      focus[index].focus();
      cx.stop_propagation();
    })
    .children(actions.map(([label, icon, action], i) => Button.new(icon || label).accessibility_label(t(label))
      .track_focus(focus[i]).cursor_pointer().justify_start().gap(14).px(12).min_h(38.5).text_size(15 + fontDelta)
      .when(plain, el => el.px(15).min_h(44))
      .when(i === 0, el => el.rounded_t(11)).when(i === actions.length - 1, el => el.rounded_b(11))
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .when(icon === "delete", el => el.border_t(1).border_color(colors.border).text_color(colors.critical))
      .on_click((_, cx) => { close(cx); action(cx); })
      .when(!!icon, el => el.child(svg(`shipped/icons/${icon}.svg`).w(16).h(16))).child(t(label))));
}

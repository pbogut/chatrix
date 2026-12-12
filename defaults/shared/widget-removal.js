import { div } from "gpui-kit";
import { Button, v_flex } from "gpui-base";

export function widgetRemoval(widget, {colors, fontDelta}, t, cancelFocus, busy, cancel, remove) {
  const control = (id, label, action) => Button.new(id).accessibility_label(t(label)).justify_start().p(6)
    .focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field)).cursor_pointer()
    .on_click((_, cx) => action(cx));
  return v_flex().flex_none().gap(8).p(12).bg(colors.eventCard).text_color(colors.text).text_size(16 + fontDelta)
    .key_context("WidgetRemoval").on_action("cancel-widget-removal", (_, cx) => cancel(cx))
    .child(div().line_clamp(3).text_ellipsis().child(t("Remove {name} for everyone in this room?", widget)))
    .child(div().truncate().text_color(colors.muted).child(widget.origin))
    .child(control("cancel", "Cancel removal", cancel).track_focus(cancelFocus).child(t("Cancel")))
    .child(control("confirm", "Delete widget", remove).disabled(busy).text_color(colors.critical).child(t("Delete widget")));
}

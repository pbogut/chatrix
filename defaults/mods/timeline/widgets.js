import { div } from "gpui-kit";
import { Button, Popover, h_flex, v_flex } from "gpui-base";
import { hasRoomPanel, movePinnedRoomWidget, setRoomWidgetPinned, showRoomPanel } from "chatrix";

export class PinnedWidgets {
  render(room, widgets, colors, fontDelta) {
    const button = (id, label) => Button.new(id).accessibility_label(label).p(4).min_w(0)
      .cursor_pointer().focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field));
    const menuAction = (label, action) => button(label, label).disabled(!!this.busy)
      .justify_start().child(label).on_click((_, cx) => {
        this.busy = true; this.error = ""; cx.notify();
        cx.spawn(async cx => {
          try { await action(); this.open = null; }
          catch (e) { this.error = String(e); }
          finally { this.busy = false; cx.notify(); }
        });
      });
    return h_flex().gap(4).px(12).py(4).children(widgets.pinned.map((id, index) => {
      const {name, origin} = widgets.items.find(item => item.id === id);
      const title = v_flex().min_w(0).child(div().truncate().font_semibold().child(name))
        .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted).child(origin));
      const toggle = (open, cx) => { this.open = open ? id : null; this.error = ""; cx.notify(); };
      return h_flex().flex_1().min_w(0).items_center()
        .child(hasRoomPanel() ? button("widget-" + id, "Pinned widget: " + name).flex_1().tooltip("View in Extensions")
          .on_click(() => showRoomPanel("extensions")).child(title) : title.flex_1())
        .child(Popover.new("widget-menu-" + id).open(this.open === id).on_open_change(toggle)
          .trigger(button("widget-options-" + id, "Widget options: " + name).tooltip("Widget options")
            .on_click((event, cx) => { if (event.source !== "mouse") toggle(this.open !== id, cx); }).child("⋯"))
          .content(v_flex().w(180).p(6).gap(4).rounded(6).bg(colors.panel).text_color(colors.text)
            .when(index > 0, el => el.child(menuAction("Move left", () => movePinnedRoomWidget(room, id, "left"))))
            .when(index + 1 < widgets.pinned.length, el => el.child(menuAction("Move right", () => movePinnedRoomWidget(room, id, "right"))))
            .child(menuAction("Unpin", () => setRoomWidgetPinned(room, id, false)))
            .when(!!this.error, el => el.child(this.error))));
    }));
  }
}

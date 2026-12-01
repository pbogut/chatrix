import { div } from "gpui-kit";
import { Button, Popover, h_flex, v_flex } from "gpui-base";
import { hasRoomPanel, movePinnedRoomWidget, resizePinnedWidgetPair, setRoomWidgetPinned, showRoomPanel } from "chatrix";

export class PinnedWidgets {
  constructor(cx) {
    this.handles = [cx.focus_handle(), cx.focus_handle()];
    cx.bind_keys(["left", "right"].map(key => ({
      keystroke:key, action:"resize-widget-" + key, context:"WidgetDivider",
    })));
  }
  divider(room, widgets, index, colors) {
    const left = widgets.pinned[index], right = widgets.pinned[index + 1];
    const width = widgets.pinnedWidths[index], pair = width + widgets.pinnedWidths[index + 1];
    const clamp = value => Math.max(10, Math.min(pair - 10, value));
    const save = (next, cx) => {
      this.drag = null;
      if (this.busy || next === width) { cx.notify(); return; }
      this.busy = true; this.resizeError = ""; cx.notify();
      cx.spawn(async cx => {
        try { await resizePinnedWidgetPair(room, left, right, next / pair); }
        catch (e) { this.resizeError = String(e); }
        finally { this.busy = false; cx.notify(); }
      });
    };
    const fromPointer = (drag, x) => clamp(drag.initial + 100 * (x - drag.x) / drag.available);
    return div().id("divider-" + left).role("splitter").accessibility_label("Resize pinned widgets " + (index + 1))
      .track_focus(this.handles[index]).tab_stop(true).key_context("WidgetDivider")
      .on_action("resize-widget-left", (_, cx) => save(clamp(width - 5), cx))
      .on_action("resize-widget-right", (_, cx) => save(clamp(width + 5), cx))
      .flex_none().w(6).h(32).cursor_col_resize().bg(colors.field)
      .focus(el => el.bg(colors.accent)).hover(el => el.bg(colors.border))
      .tooltip("Drag or use the arrow keys to resize these widgets")
      .on_mouse_down("left", (event, cx) => {
        if (this.busy || !this.available) return;
        this.handles[index].focus();
        this.drag = {left, right, x:event.position.x, initial:width, width, available:this.available};
        cx.stop_propagation();
      })
      .on_window_mouse_move((event, cx) => {
        const drag = this.drag;
        if (drag?.left !== left || drag.right !== right) return;
        if (event.pressed_button !== "left") this.drag = null;
        else drag.width = fromPointer(drag, event.position.x);
        cx.notify();
      })
      .on_window_mouse_up("left", (event, cx) => {
        if (this.drag?.left === left && this.drag.right === right) save(fromPointer(this.drag, event.position.x), cx);
      });
  }
  render(room, widgets, colors, fontDelta) {
    if (this.room !== room) {
      this.open = null; this.drag = null; this.resizeError = ""; this.room = room;
    }
    const widths = widgets.pinnedWidths.slice();
    if (this.drag) {
      const i = widgets.pinned.indexOf(this.drag.left);
      if (i < 0 || widgets.pinned[i + 1] !== this.drag.right) this.drag = null;
      else {
        widths[i + 1] += widths[i] - this.drag.width;
        widths[i] = this.drag.width;
      }
    }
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
    const strip = h_flex().id("pinned-widget-strip").px(12).py(4).items_center()
      .on_size_change(({width}) => { this.available = Math.max(1, width - 24 - 6 * (widths.length - 1)); });
    widgets.pinned.forEach((id, index) => {
      const {name, origin} = widgets.items.find(item => item.id === id);
      const title = v_flex().min_w(0).child(div().truncate().font_semibold().child(name))
        .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted).child(origin));
      const toggle = (open, cx) => { this.open = open ? id : null; this.error = ""; cx.notify(); };
      if (index > 0) strip.child(this.divider(room, widgets, index - 1, colors));
      strip.child(h_flex().flex_basis(0).flex_grow(widths[index]).min_w(0).items_center()
        .child(hasRoomPanel() ? button("widget-" + id, "Pinned widget: " + name).flex_1().tooltip("View in Extensions")
          .on_click(() => showRoomPanel("extensions")).child(title) : title.flex_1())
        .child(Popover.new("widget-menu-" + id).open(this.open === id).on_open_change(toggle)
          .trigger(button("widget-options-" + id, "Widget options: " + name).tooltip("Widget options")
            .on_click((event, cx) => { if (event.source !== "mouse") toggle(this.open !== id, cx); }).child("⋯"))
          .content(v_flex().w(180).p(6).gap(4).rounded(6).bg(colors.panel).text_color(colors.text)
            .when(index > 0, el => el.child(menuAction("Move left", () => movePinnedRoomWidget(room, id, "left"))))
            .when(index + 1 < widgets.pinned.length, el => el.child(menuAction("Move right", () => movePinnedRoomWidget(room, id, "right"))))
            .child(menuAction("Unpin", () => setRoomWidgetPinned(room, id, false)))
            .when(!!this.error, el => el.child(this.error)))));
    });
    return v_flex().child(strip).when(!!this.resizeError, el => el.child(this.resizeError));
  }
}

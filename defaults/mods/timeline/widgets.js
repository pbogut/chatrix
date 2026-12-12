import { div } from "gpui-kit";
import { Button, Popover, h_flex, v_flex } from "gpui-base";
import { closeRoomPanel, hasRoomPanel, hasWidgetPanel, loadRoomWidget, maximiseRoomWidget, movePinnedRoomWidget, openIntegrationManager, resizePinnedWidgetPair, revokeRoomWidgetLoad, selectedRoom, setPinnedWidgetHeight, setRoomWidgetPinned, showRoomPanel } from "chatrix";
import { takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";

export class PinnedWidgets {
  constructor(cx) {
    this.handles = [cx.focus_handle(), cx.focus_handle(), cx.focus_handle()];
    for (const [context, keys] of [["WidgetWidth", ["left", "right"]], ["WidgetHeight", ["up", "down"]]]) {
      cx.bind_keys(keys.map(key => ({keystroke:key, action:"resize-widget-" + key, context})));
    }
  }
  splitter(element, colors, {key, label, focus, vertical, value, step, scale, clamp, persist}) {
    const axis = vertical ? "y" : "x";
    const save = (next, cx) => {
      this.drag = null;
      if (this.busy || next === value) { cx.notify(); return; }
      this.busy = true; this.resizeError = ""; cx.notify();
      cx.spawn(async cx => {
        try { await persist(next); }
        catch (e) { this.resizeError = String(e); }
        finally { this.busy = false; cx.notify(); }
      });
    };
    const fromPointer = event => clamp(this.drag.initial + (event.position[axis] - this.drag.start) * this.drag.scale);
    return element.id(key).role("splitter").accessibility_label(label)
      .track_focus(focus).tab_stop(true).key_context(vertical ? "WidgetHeight" : "WidgetWidth")
      .on_action(vertical ? "resize-widget-up" : "resize-widget-left", (_, cx) => save(clamp(value - step), cx))
      .on_action(vertical ? "resize-widget-down" : "resize-widget-right", (_, cx) => save(clamp(value + step), cx))
      .flex_none().bg(colors.field)
      .focus(el => el.bg(colors.accent)).hover(el => el.bg(colors.border))
      .tooltip(vertical ? "Drag or use Up and Down to resize the widgets" : "Drag or use Left and Right to resize these widgets")
      .on_mouse_down("left", (event, cx) => {
        if (this.busy) return;
        focus.focus();
        this.drag = {key, start:event.position[axis], initial:value, value, scale:scale()};
        cx.stop_propagation();
      })
      .on_window_mouse_move((event, cx) => {
        if (this.drag?.key !== key) return;
        if (event.pressed_button !== "left") this.drag = null;
        else this.drag.value = fromPointer(event);
        cx.notify();
      })
      .on_window_mouse_up("left", (event, cx) => {
        if (this.drag?.key === key) save(fromPointer(event), cx);
      });
  }
  render(room, widgets, colors, fontDelta) {
    if (this.room !== room) {
      this.open = null; this.drag = null; this.resizeError = ""; this.room = room;
    }
    const ids = widgets.pinned, widths = widgets.pinnedWidths.slice();
    const heightKey = "height-" + JSON.stringify(ids);
    const widthKeys = ids.slice(1).map((right, i) => "width-" + JSON.stringify([ids[i], right]));
    if (this.drag && this.drag.key !== heightKey) {
      const i = widthKeys.indexOf(this.drag.key);
      if (i < 0) this.drag = null;
      else { widths[i + 1] += widths[i] - this.drag.value; widths[i] = this.drag.value; }
    }
    const maximum = Math.max(0, Math.min(window.viewport_size().height * .75, (this.availableHeight ?? Infinity) - 50));
    const minimum = Math.min(100, maximum);
    const clampHeight = value => Math.max(minimum, Math.min(maximum, value));
    const height = widgets.pinnedHeight === null ? clampHeight(widgets.defaultHeightPx) :
      minimum + widgets.pinnedHeight / 100 * (maximum - minimum);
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
    const strip = h_flex().id("pinned-widget-strip").px(12).py(4).items_start()
      .h(this.drag?.key === heightKey ? this.drag.value : height)
      .on_size_change(({width}) => { this.available = Math.max(1, width - 24 - 6 * (widths.length - 1)); });
    widgets.pinned.forEach((id, index) => {
      const {name, origin, eventId, canLoad, canRevokeLoad, canEditInManager} = widgets.items.find(item => item.id === id);
      const title = v_flex().min_w(0).child(div().truncate().font_semibold().child(name))
        .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted).child(origin));
      const toggle = (open, cx) => { this.open = open ? id : null; this.error = ""; cx.notify(); };
      if (index > 0) {
        const i = index - 1, value = widgets.pinnedWidths[i], pair = value + widgets.pinnedWidths[index];
        strip.child(this.splitter(div().w(6).h_full().cursor_col_resize(), colors, {
          key:widthKeys[i], label:"Resize pinned widgets " + index, focus:this.handles[i], value, step:5,
          scale:() => 100 / this.available, clamp:n => Math.max(10, Math.min(pair - 10, n)),
          persist:n => resizePinnedWidgetPair(room, ids[i], id, n / pair),
        }));
      }
      strip.child(h_flex().flex_basis(0).flex_grow(widths[index]).min_w(0).items_center()
        .child(hasRoomPanel() ? button("widget-" + id, "Pinned widget: " + name).flex_1().tooltip("View in Extensions")
          .on_click(() => showRoomPanel("extensions")).child(title) : title.flex_1())
        .child(Popover.new("widget-menu-" + id).open(this.open === id).on_open_change(toggle)
          .trigger(button("widget-options-" + id, "Widget options: " + name).tooltip("Widget options")
            .on_click((event, cx) => { if (event.source !== "mouse") toggle(this.open !== id, cx); }).child("⋯"))
           .content(v_flex().w(180).p(6).gap(4).rounded(6).bg(colors.panel).text_color(colors.text)
              .when(canLoad, el => el.child(menuAction("Load widget", () => loadRoomWidget(room, eventId))))
              .when(widgetScreenshotEvent() === eventId, el => el.child(menuAction("Take screenshot", () => takeWidgetScreenshot(room, eventId))))
              .when(canEditInManager, el => el.child(menuAction("Edit", () => openIntegrationManager(room, eventId))))
            .when(index > 0, el => el.child(menuAction("Move left", () => movePinnedRoomWidget(room, id, "left"))))
            .when(index + 1 < widgets.pinned.length, el => el.child(menuAction("Move right", () => movePinnedRoomWidget(room, id, "right"))))
            .when(hasWidgetPanel(), el => el.child(menuAction("Maximise", async () => {
              await maximiseRoomWidget(room, id);
              if (selectedRoom() === room) closeRoomPanel();
            })))
             .child(menuAction("Unpin", () => setRoomWidgetPinned(room, id, false)))
             .when(canRevokeLoad, el => el.child(menuAction("Revoke permissions", () => revokeRoomWidgetLoad(room, id, eventId))))
            .when(!!this.error, el => el.child(this.error)))));
    });
    return v_flex().flex_none().child(strip)
      .child(this.splitter(div().w_full().h(6).cursor_row_resize(), colors, {
        key:heightKey, label:"Resize pinned widget height", focus:this.handles[2], vertical:true, value:height,
        step:16, scale:() => 1, clamp:clampHeight,
        persist:n => setPinnedWidgetHeight(room, ids[0], 100 * (n - minimum) / (maximum - minimum)),
      }))
      .when(!!this.resizeError, el => el.child(this.resizeError));
  }
}

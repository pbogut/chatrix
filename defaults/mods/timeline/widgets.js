import { div, svg } from "gpui-kit";
import { Button, Popover, h_flex, v_flex } from "gpui-base";
import { actionMenu } from "./action-menu.js";
import { widgetRemoval } from "./widget-removal.js";
import { closeRoomPanel, hasRoomPanel, hasWidgetPanel, loadRoomWidget, maximiseRoomWidget, movePinnedRoomWidget, openIntegrationManager, resizePinnedWidgetPair, revokeRoomWidgetLoad, selectedRoom, setPinnedWidgetHeight, setRoomWidgetPinned, showRoomPanel } from "chatrix";
import { removeRoomWidget, takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";
import { popoutRoomWidget, widgetPopoutEvent } from "chatrix";

export class PinnedWidgets {
  constructor(cx) {
    this.handles = [cx.focus_handle(), cx.focus_handle(), cx.focus_handle()];
    this.items = Array.from({length:9}, () => cx.focus_handle());
    this.cancel = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"cancel-widget-removal", context:"WidgetRemoval"}]);
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"dismiss-pinned-widget-menu", context:"PinnedWidgetMenu"})));
    for (const [context, keys] of [["WidgetWidth", ["left", "right"]], ["WidgetHeight", ["up", "down"]]]) {
      cx.bind_keys(keys.map(key => ({keystroke:key, action:"resize-widget-" + key, context})));
    }
  }
  splitter(element, colors, t, {key, label, focus, vertical, value, step, scale, clamp, persist}) {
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
      .tooltip(t(vertical ? "Drag or use Up and Down to resize the widgets" : "Drag or use Left and Right to resize these widgets"))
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
  render(room, widgets, prefs, t) {
    const {colors, fontDelta} = prefs;
    if (this.room !== room) {
      this.open = null; this.drag = null; this.error = this.resizeError = ""; this.room = room;
    }
    const ids = widgets.pinned, widths = widgets.pinnedWidths.slice();
    const popout = widgetPopoutEvent();
    if (this.open && !widgets.items.some(w => w.eventId === this.open && ids.includes(w.id))) this.open = null;
    if (this.removal && (!widgets.canEdit || this.open !== this.removal)) this.open = this.removal = null;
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
    const run = (cx, action) => {
      if (this.busy) return;
      this.busy = true; this.error = ""; cx.notify();
      cx.spawn(async cx => {
        try { await action(); }
        catch (e) { if (this.room === room) this.error = String(e); }
        finally { this.busy = false; cx.notify(); }
      });
    };
    const menuAction = (label, action) => [label, null, cx => run(cx, action)];
    const strip = h_flex().id("pinned-widget-strip").px(12).py(4).items_start()
      .h(this.drag?.key === heightKey ? this.drag.value : height)
      .on_size_change(({width}) => { this.available = Math.max(1, width - 24 - 6 * (widths.length - 1)); });
    widgets.pinned.forEach((id, index) => {
      const widget = widgets.items.find(item => item.id === id);
      const {name, origin, eventId, canLoad, canRevokeLoad, canEditInManager} = widget;
      const title = v_flex().min_w(0).child(div().truncate().font_semibold().child(name))
        .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted).child(origin));
      const open = this.open === eventId;
      const toggle = (show, cx) => {
        if (show) { this.open = eventId; this.removal = null; this.error = ""; }
        else if (this.open === eventId) this.open = this.removal = null;
        cx.notify();
      };
      if (index > 0) {
        const i = index - 1, value = widgets.pinnedWidths[i], pair = value + widgets.pinnedWidths[index];
        strip.child(this.splitter(div().w(6).h_full().cursor_col_resize(), colors, t, {
          key:widthKeys[i], label:t("Resize pinned widgets {index}", {index}), focus:this.handles[i], value, step:5,
          scale:() => 100 / this.available, clamp:n => Math.max(10, Math.min(pair - 10, n)),
          persist:n => resizePinnedWidgetPair(room, ids[i], id, n / pair),
        }));
      }
      const actions = [];
      if (canLoad) actions.push(menuAction("Load widget", () => loadRoomWidget(room, eventId)));
      if (widgetScreenshotEvent() === eventId) actions.push(menuAction("Take screenshot", () => takeWidgetScreenshot(room, eventId)));
      if (canEditInManager) actions.push(menuAction("Edit", () => openIntegrationManager(room, eventId)));
      if (index > 0) actions.push(menuAction("Move left", () => movePinnedRoomWidget(room, id, "left")));
      if (index + 1 < ids.length) actions.push(menuAction("Move right", () => movePinnedRoomWidget(room, id, "right")));
      if (hasWidgetPanel()) actions.push(menuAction("Maximise", async () => {
        await maximiseRoomWidget(room, id);
        if (selectedRoom() === room) closeRoomPanel();
      }));
      actions.push(menuAction("Unpin", () => setRoomWidgetPinned(room, id, false)));
      if (canRevokeLoad) actions.push(menuAction("Revoke permissions", () => revokeRoomWidgetLoad(room, id, eventId)));
      if (widgets.canEdit) actions.push(["Remove for everyone", null, cx => {
        this.open = this.removal = eventId;
        this.cancel.focus();
        cx.notify();
      }]);
      const close = cx => toggle(false, cx);
      const review = this.removal === eventId;
      const menu = review ? widgetRemoval(widget, prefs, t, this.cancel, !!this.busy, close, cx => {
        close(cx);
        run(cx, () => removeRoomWidget(room, id, eventId));
      }).w(280).rounded(12).shadow_lg() : actionMenu(actions, this.items, close, prefs, t)
        .key_context("PinnedWidgetMenu").on_action("dismiss-pinned-widget-menu", (_, cx) => close(cx));
      strip.child(h_flex().flex_basis(0).flex_grow(widths[index]).min_w(0).items_center()
        .child(hasRoomPanel() ? button("widget-" + id, t("Pinned widget: {name}", {name})).flex_1().tooltip(t("View in Extensions"))
          .on_click(() => showRoomPanel("extensions")).child(title) : title.flex_1())
        .when(popout === eventId, el => el.child(button("popout-" + id, t("Popout widget"))
          .tooltip(t("Popout widget")).flex_none().text_color(colors.secondaryIcon).disabled(!!this.busy)
          .on_click((_, cx) => run(cx, () => popoutRoomWidget(room, eventId)))
          .child(svg("shipped/icons/popout.svg").w(12).h(12))))
        .child(Popover.new("widget-menu-" + eventId).open(open).on_open_change(toggle)
          .track_focus(review ? this.cancel : this.items[0]).anchor("top_right")
          .trigger(button("widget-options-" + id, t("Widget options: {name}", {name}))
            .when(!open, el => el.tooltip(t("Options"))).rounded(12).text_color(colors.secondaryIcon)
            .on_click((event, cx) => { if (event.source !== "mouse") toggle(!open, cx); })
            .child(svg("shipped/icons/more.svg").w(16).h(16)))
          .content(menu)));
    });
    return v_flex().flex_none().child(strip)
      .child(this.splitter(div().w_full().h(6).cursor_row_resize(), colors, t, {
        key:heightKey, label:t("Resize pinned widget height"), focus:this.handles[2], vertical:true, value:height,
        step:16, scale:() => 1, clamp:clampHeight,
        persist:n => setPinnedWidgetHeight(room, ids[0], 100 * (n - minimum) / (maximum - minimum)),
      }))
      .when(!!this.error, el => el.child(div().text_color(colors.critical).child(this.error)))
      .when(!!this.resizeError, el => el.child(this.resizeError));
  }
}

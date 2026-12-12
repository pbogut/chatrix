import { div, svg } from "gpui-kit";
import { Button, Popover, h_flex, v_flex } from "gpui-base";
import { actionMenu } from "./action-menu.js";
import { widgetAvatar } from "./avatar.js";
import { widgetRemoval } from "./widget-removal.js";
import { closeRoomPanel, hasRoomPanel, hasWidgetPanel, loadRoomWidget, maximiseRoomWidget, movePinnedRoomWidget, openIntegrationManager, resizePinnedWidgetPair, revokeRoomWidgetLoad, selectedRoom, setPinnedWidgetHeight, setRoomWidgetPinned, showRoomPanel } from "chatrix";
import { removeRoomWidget, takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";
import { popoutRoomWidget, widgetPopoutEvent } from "chatrix";

export class PinnedWidgets {
  constructor(cx) {
    this.handles = [cx.focus_handle(), cx.focus_handle(), cx.focus_handle()];
    this.items = Array.from({length:10}, () => cx.focus_handle());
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
    const button = (id, label) => Button.new(id).accessibility_label(label).min_w(0)
      .cursor_pointer().focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.selected));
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
    const available = Math.max(1, (this.stripWidth ?? 0) - 12 - 6 * (widths.length - 1));
    const strip = h_flex().id("pinned-widget-strip").pl(8).pr(4).pt(8).items_start()
      .h(this.drag?.key === heightKey ? this.drag.value : height)
      .on_size_change(({width}, cx) => {
        if (this.stripWidth !== width) { this.stripWidth = width; cx.notify(); }
      });
    widgets.pinned.forEach((id, index) => {
      const widget = widgets.items.find(item => item.id === id);
      const {name, origin, eventId, canLoad, canRevokeLoad, canEditInManager} = widget;
      const width = available * widths[index] / 100;
      const compact = width < (popout === eventId ? 240 : 208);
      const title = h_flex().min_w(0).overflow_hidden().items_center()
        .when(!compact, el => el.pl(9).gap(12).child(widgetAvatar(widget, 20)))
        .child(div().min_w(0).truncate().text_size(12 + fontDelta).font_bold().child(name));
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
          scale:() => 100 / available, clamp:n => Math.max(10, Math.min(pair - 10, n)),
          persist:n => resizePinnedWidgetPair(room, ids[i], id, n / pair),
        }));
      }
      const actions = [];
      if (canLoad) actions.push(menuAction("Load widget", () => loadRoomWidget(room, eventId)));
      if (widgetScreenshotEvent() === eventId) actions.push(menuAction("Take screenshot", () => takeWidgetScreenshot(room, eventId)));
      if (canEditInManager) actions.push(menuAction("Edit", () => openIntegrationManager(room, eventId)));
      if (index > 0) actions.push(menuAction("Move left", () => movePinnedRoomWidget(room, id, "left")));
      if (index + 1 < ids.length) actions.push(menuAction("Move right", () => movePinnedRoomWidget(room, id, "right")));
      const maximise = async () => {
        await maximiseRoomWidget(room, id);
        if (selectedRoom() === room) closeRoomPanel();
      };
      const minimise = () => setRoomWidgetPinned(room, id, false);
      const launch = () => popoutRoomWidget(room, eventId);
      if (compact && popout === eventId) actions.push(menuAction("Popout widget", launch));
      if (compact && hasWidgetPanel()) actions.push(menuAction("Maximise", maximise));
      actions.push(menuAction("Unpin", minimise));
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
      const icon = (key, label, asset, size = 12) => button(key + "-" + id, label)
        .flex_none().w(24).h(24).rounded(12).text_color(colors.widgetIcon)
        .child(svg(`shipped/icons/${asset}.svg`).w(size).h(size));
      const control = (label, asset, action, size) => icon(asset, t(label), asset, size)
        .tooltip(t(label)).disabled(!!this.busy).on_click((_, cx) => run(cx, action));
      const bar = h_flex().h(33).pb(3).flex_none().items_center().gap(compact ? 0 : 8)
        .when(width >= 64, el => el.pr(4))
        .child(hasRoomPanel() ? button("widget-" + id, t("Pinned widget: {name}", {name})).flex_1().tooltip(t("View in Extensions"))
          .justify_start().overflow_hidden().on_click(() => showRoomPanel("extensions")).child(title) : title.flex_1())
        .when(!compact && hasWidgetPanel(), el => el.child(control("Maximise", "maximise", maximise)))
        .when(!compact, el => el.child(control("Minimise", "minus", minimise, 16)))
        .when(!compact && popout === eventId, el => el.child(control("Popout widget", "popout", launch)))
        .child(Popover.new("widget-menu-" + eventId).open(open).on_open_change(toggle)
          .track_focus(review ? this.cancel : this.items[0]).anchor("top_right")
          .trigger(icon("widget-options", t("Widget options: {name}", {name}), "more")
            .when(!open, el => el.tooltip(t("Options")))
            .on_click((event, cx) => { if (event.source !== "mouse") toggle(!open, cx); }))
          .content(menu));
      const card = v_flex().size_full().rounded(8).bg(colors.widgetBar).text_color(colors.text)
        .when(width >= 64, el => el.p(8))
        .child(bar)
        .child(v_flex().flex_1().min_h(0).overflow_hidden().justify_center().rounded(8).bg(colors.panel)
          .child(div().px(4).truncate().text_center().text_size(12 + fontDelta).text_color(colors.muted).child(origin))
          .when(canLoad && width >= 120, el => el.child(button("load-" + id, t("Load pinned widget: {name}", {name}))
            .p(4).disabled(!!this.busy).on_click((_, cx) => run(cx, () => loadRoomWidget(room, eventId)))
            .child(t("Load widget")))));
      strip.child(v_flex().flex_basis(0).flex_grow(widths[index]).min_w(0).h_full().child(card));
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

import { div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { WidgetTiles } from "./widget-tiles.js";
import { resizePinnedWidgetPair, setPinnedWidgetHeight } from "chatrix";

export class PinnedWidgets {
  constructor(cx) {
    this.tiles = new WidgetTiles(cx);
    this.handles = [cx.focus_handle(), cx.focus_handle(), cx.focus_handle()];
    for (const [context, keys] of [["WidgetWidth", ["left", "right"]], ["WidgetHeight", ["up", "down"]]]) {
      cx.bind_keys(keys.map(key => ({keystroke:key, action:"resize-widget-" + key, context})));
    }
  }
  splitter(element, colors, t, {key, label, focus, vertical, value, step, scale, clamp, persist}) {
    const axis = vertical ? "y" : "x";
    const save = (next, cx) => {
      this.drag = null;
      if (this.tiles.busy || next === value) { cx.notify(); return; }
      this.tiles.busy = true; this.resizeError = ""; cx.notify();
      cx.spawn(async cx => {
        try { await persist(next); }
        catch (e) { this.resizeError = String(e); }
        finally { this.tiles.busy = false; cx.notify(); }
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
        if (this.tiles.busy) return;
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
    const {colors} = prefs;
    if (this.room !== room) {
      this.drag = null; this.resizeError = ""; this.room = room;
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
    const available = Math.max(1, (this.stripWidth ?? 0) - 12 - 6 * (widths.length - 1));
    const strip = h_flex().id("pinned-widget-strip").pl(8).pr(4).pt(8).items_start()
      .h(this.drag?.key === heightKey ? this.drag.value : height)
      .on_size_change(({width}, cx) => {
        if (this.stripWidth !== width) { this.stripWidth = width; cx.notify(); }
      });
    const cards = this.tiles.render(room, widgets, prefs, t, ids, widths.map(w => available * w / 100));
    cards.forEach((card, index) => {
      if (index > 0) {
        const i = index - 1, value = widgets.pinnedWidths[i], pair = value + widgets.pinnedWidths[index];
        strip.child(this.splitter(div().w(6).h_full().cursor_col_resize(), colors, t, {
          key:widthKeys[i], label:t("Resize pinned widgets {index}", {index}), focus:this.handles[i], value, step:5,
          scale:() => 100 / available, clamp:n => Math.max(10, Math.min(pair - 10, n)),
          persist:n => resizePinnedWidgetPair(room, ids[i], ids[index], n / pair),
        }));
      }
      strip.child(v_flex().flex_basis(0).flex_grow(widths[index]).min_w(0).h_full().child(card));
    });
    return v_flex().flex_none().child(strip)
      .child(this.splitter(div().w_full().h(6).cursor_row_resize(), colors, t, {
        key:heightKey, label:t("Resize pinned widget height"), focus:this.handles[2], vertical:true, value:height,
        step:16, scale:() => 1, clamp:clampHeight,
        persist:n => setPinnedWidgetHeight(room, ids[0], 100 * (n - minimum) / (maximum - minimum)),
      }))
      .when(!!this.tiles.error, el => el.child(div().text_color(colors.critical).child(this.tiles.error)))
      .when(!!this.resizeError, el => el.child(this.resizeError));
  }
}

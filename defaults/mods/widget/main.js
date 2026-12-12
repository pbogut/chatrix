import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { translator } from "./language.js";
import { WidgetTiles } from "./widget-tiles.js";
import { presentation, roomListPage, roomWidgets, selectedRoom } from "chatrix";

export default class MaximisedWidget extends View {
  init(_, cx) {
    this.tiles = new WidgetTiles(cx);
  }
  render() {
    const widgets = roomWidgets();
    if (roomListPage().linkedRoom || !widgets?.maximised) {
      this.tiles.open = null;
      return div();
    }
    const prefs = presentation(), t = translator(prefs.language);
    const [tile] = this.tiles.render(selectedRoom(), widgets, prefs, t, [widgets.maximised], [this.width ?? 0]);
    return v_flex().id("maximised-widget").size_full().py(8).pl(8).pr(4)
      .bg(prefs.colors.panel).text_size(16 + prefs.fontDelta)
      .on_size_change(({width}, cx) => {
        const inner = width - 12;
        if (this.width !== inner) { this.width = inner; cx.notify(); }
      })
      .child(div().flex_1().min_h(0).child(tile))
      .when(!!this.tiles.error, el => el.child(div().text_color(prefs.colors.critical).child(this.tiles.error)));
  }
}

import { View, div } from "gpui-kit";
import { v_flex, ScrollHandle } from "gpui-base";
import { selectedRoom, timelineLength, timelineItem, loadEarlier } from "chatrix";

export default class Timeline extends View {
  init() { this.scroll = ScrollHandle.new(); }
  render() {
    const room = selectedRoom(), count = timelineLength();
    const rows = Array.from({length: count}, (_, i) => timelineItem(i));
    const atEnd = this.scroll.offset().y + this.scroll.viewport_size().height >= this.scroll.content_size().height - 2;
    if (room !== this.room) this.anchor = null;
    if (this.anchor && rows[0]?.id !== this.anchor) {
      const index = rows.findIndex(r => r.id === this.anchor);
      if (index >= 0) this.scroll.scroll_to_item(index);
      this.anchor = null;
    } else if (count && !this.anchor && (room !== this.room || (count !== this.count && atEnd))) {
      this.scroll.scroll_to_item(count - 1);
    }
    this.room = room;
    this.count = count;
    return v_flex().size_full().bg("#202c39").text_color("#ecf4fa")
      .when(!!room, el => el.child(div().id("older").cursor_pointer().px(16).py(5).text_size(12)
        .on_click(() => { this.anchor = rows[0]?.id; loadEarlier(room); }).child("Load earlier messages")))
      .child(v_flex().id("messages-" + room).flex_1().min_h(0).overflow_y_scroll()
        .track_scroll(this.scroll).px(16).children(rows.map(r =>
          v_flex().id(r.id).flex_none().py(5)
            .child(div().text_size(12).text_color("#92d6c5").child([r.sender, r.status].filter(Boolean).join(" · ")))
            .child(div().text_size(15).child(r.body)))));
  }
}

import { View, div, list } from "gpui-kit";
import { v_flex, Scrollbar } from "gpui-base";
import { selectedRoom, timelineLength, timelineItem, timelineIndex, loadEarlier } from "chatrix";

export default class Timeline extends View {
  render() {
    const room = selectedRoom(), count = timelineLength(), first = timelineItem(0)?.id;
    if (room !== this.room) this.firstIndex = 0;
    else if (first !== this.first && this.anchor) {
      const index = timelineIndex(this.anchor);
      if (index !== null) this.firstIndex -= index - this.anchorIndex;
    }
    this.room = room;
    this.first = first;
    this.anchorIndex = Math.floor(count / 2);
    this.anchor = timelineItem(this.anchorIndex)?.id;
    const id = "messages-" + room;
    const row = index => {
      const r = timelineItem(index);
      if (!r) return div();
      return v_flex().id(r.id).px(16).py(5)
        .child(div().text_size(12).text_color("#92d6c5").child([r.sender, r.status].filter(Boolean).join(" · ")))
        .child(div().text_size(15).child(r.body));
    };
    return v_flex().size_full().bg("#202c39").text_color("#ecf4fa")
      .when(!!room, el => el.child(div().id("older").cursor_pointer().px(16).py(5).text_size(12)
        .on_click(() => loadEarlier(room)).child("Load earlier messages")))
      .child(div().flex_1().min_h(0).relative()
        .child(list(id, count, i => timelineItem(i)?.id ?? String(i), row,
          {followTail: true, firstIndex: this.firstIndex ?? 0}).size_full())
        .child(Scrollbar.vertical(id).absolute().inset_0()));
  }
}

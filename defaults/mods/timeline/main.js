import { View, div, list, image } from "gpui-kit";
import { v_flex, h_flex, Scrollbar } from "gpui-base";
import { selectedRoom, timelineLength, timelineItem, timelineIndex, loadEarlier, thumbnail, contactLabel, openProfile, presentation } from "chatrix";
import { avatar } from "./avatar.js";

export default class Timeline extends View {
  render() {
    const room = selectedRoom(), count = timelineLength(), first = timelineItem(0)?.id;
    const { colors, compact, fontDelta } = presentation();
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
      if (!r.sender) return div().id(r.id).px(16).py(5).text_size(12 + fontDelta).text_color(colors.muted).child(r.body);
      const name = contactLabel(r.sender) || r.name || r.sender;
      const preview = r.image && thumbnail(r.image);
      return h_flex().id(r.id).items_start().gap(compact ? 6 : 10).px(16).py(compact ? 1 : 5)
        .child(avatar(r.avatar, name, r.sender, compact ? 22 : 30))
        .child(v_flex().min_w(0).flex_1()
          .child(div().cursor_pointer().text_size(13 + fontDelta).text_color(colors.accent)
            .child([name, r.status].filter(Boolean).join(" · ")))
          .when(!!preview, el => el.child(image(preview).w(180).h(140)))
           .child(div().text_size(15 + fontDelta).child(r.body)));
    };
    return v_flex().size_full().bg(colors.background).text_color(colors.text)
      .when(!!room, el => el.child(div().id("older").cursor_pointer().px(16).py(5).text_size(12)
        .on_click(() => loadEarlier(room)).child("Load earlier messages")))
      .child(div().flex_1().min_h(0).relative()
        .child(list(id, count, i => timelineItem(i)?.id ?? String(i), row,
           {followTail: true, firstIndex: this.firstIndex ?? 0}).size_full()
           .on_item_click((id, cx) => {
             const i = timelineIndex(id), sender = i === null ? null : timelineItem(i)?.sender;
             if (sender) cx.spawn(async () => { await openProfile(sender); });
           }))
        .child(Scrollbar.vertical(id).absolute().inset_0()));
  }
}

import { div, list } from "gpui-kit";
import { v_flex, h_flex, Button, SelectableText } from "gpui-base";
import { previewLinkedRoomMessages, roomListPage, formatTimestamp } from "chatrix";

export class RoomPreview {
  constructor(room) {
    this.room = room; this.messages = []; this.busy = false; this.loaded = false;
  }
  load(cx, older = false) {
    if (this.busy) return;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        const page = await previewLinkedRoomMessages(this.room, older ? this.next : "");
        if (roomListPage().linkedRoom?.room !== this.room) return;
        const existing = new Set(older ? this.messages.map(message => message.eventId) : []);
        const added = page.messages.filter(message => !existing.has(message.eventId));
        this.messages = older ? [...added, ...this.messages] : added;
        this.next = page.next; this.loaded = true;
        this.scrollTo = older ? 0 : this.messages.length;
      } catch (e) { this.error = String(e.message || e); }
      finally { this.busy = false; cx.notify(); }
    });
  }
  render(colors, fontDelta) {
    const button = (id, label, action) => Button.new(id).accessibility_label(label)
      .px(8).py(5).rounded(6).cursor_pointer().disabled(this.busy)
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => action(cx)).child(label);
    return v_flex().size_full().bg(colors.background).text_color(colors.text).text_size(16 + fontDelta)
      .child(h_flex().p(12).gap(8).items_center()
        .child(div().flex_1().font_semibold().child("Text history preview"))
        .child(button("refresh-preview-history", "Refresh preview history", cx => this.load(cx))))
      .when(!!this.error, el => el.child(div().px(12).child("History unavailable: " + this.error)))
      .when(this.busy, el => el.child(div().px(12).child("Loading history…")))
      .when(this.loaded && !this.messages.length, el => el.child(div().p(12).child("No messages in this page.")))
      .when(!!this.next, el => el.child(button("older-preview-history", "Load earlier preview messages", cx => this.load(cx, true))))
      .child(div().flex_1().min_h(0).child(list("preview-history-" + this.room, this.messages.length,
        i => this.messages[i].eventId, i => {
          const message = this.messages[i];
          return v_flex().w_full().px(16).py(8).gap(4)
            .child(h_flex().gap(8)
              .child(div().flex_1().truncate().font_semibold().child(message.sender))
              .child(div().text_size(12 + fontDelta).text_color(colors.muted)
                .child(formatTimestamp(message.timestamp)?.clock || "")))
            .child(SelectableText.new("preview-" + message.eventId, message.body, i).min_w(0));
        }, {followTail:true, scrollTo:this.scrollTo}).size_full()));
  }
}

import { View, div } from "gpui-kit";
import { h_flex, v_flex, InputState, Input } from "gpui-base";
import { selectedRoom, sendText } from "chatrix";

export default class Composer extends View {
  init() {
    this.drafts = new Map();
    this.room = selectedRoom();
    this.input = InputState.new({placeholder: "Write a message…"});
    this.input.on("submit", (_event, cx) => this.send(cx));
  }
  send(cx) {
    const room = selectedRoom(), body = this.input.value();
    if (!room || room !== this.room || !body.trim() || this.busy) return;
    this.busy = true;
    this.error = "";
    cx.spawn(async cx => {
      try {
        await sendText(room, body);
        if (this.room === room && this.input.value() === body) this.input.set_value("");
        if (this.drafts.get(room) === body) this.drafts.delete(room);
      } catch (error) { this.error = String(error); }
      this.busy = false;
      cx.notify();
    });
  }
  render() {
    const room = selectedRoom();
    if (this.room !== room) {
      const draft = this.input.value();
      if (draft) this.drafts.set(this.room, draft);
      else this.drafts.delete(this.room);
      this.room = room;
      this.input.set_value(this.drafts.get(room) ?? "");
      this.error = "";
    }
    return v_flex().size_full().bg("#202c39").text_color("#ecf4fa").p(10)
      .child(h_flex().items_center().gap(10)
        .child(Input.new(this.input).flex_1().h(40).px(10).rounded(6).bg("#314050"))
        .child(div().id("send").p(8).rounded(6).bg("#286557").cursor_pointer()
          .on_click((_event, cx) => this.send(cx)).child(this.busy ? "Sending…" : "Send")))
      .child(div().text_size(11).child(this.error ?? ""));
  }
}

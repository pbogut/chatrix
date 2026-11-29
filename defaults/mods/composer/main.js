import { View, div } from "gpui-kit";
import { h_flex, v_flex, InputState, Input } from "gpui-base";
import { selectedRoom, sendText } from "chatrix";

export default class Composer extends View {
  init() {
    this.input = InputState.new({placeholder: "Write a message…"});
    this.input.on("submit", (_event, cx) => this.send(cx));
  }
  send(cx) {
    const room = selectedRoom(), body = this.input.value();
    if (!room || !body.trim() || this.busy) return;
    this.busy = true;
    this.error = "";
    cx.spawn(async cx => {
      try {
        await sendText(room, body);
        if (this.input.value() === body && selectedRoom() === room) this.input.set_value("");
      } catch (error) { this.error = String(error); }
      this.busy = false;
      cx.notify();
    });
  }
  render() {
    return v_flex().size_full().bg("#202c39").text_color("#ecf4fa").p(10)
      .child(h_flex().items_center().gap(10)
        .child(Input.new(this.input).flex_1().h(40).px(10).rounded(6).bg("#314050"))
        .child(div().id("send").p(8).rounded(6).bg("#286557").cursor_pointer()
          .on_click((_event, cx) => this.send(cx)).child(this.busy ? "Sending…" : "Send")))
      .child(div().text_size(11).child(this.error ?? ""));
  }
}

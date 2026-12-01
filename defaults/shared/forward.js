import { div, list } from "gpui-kit";
import { h_flex, v_flex, Input, InputState } from "gpui-base";
import { rooms, forwardMessage } from "chatrix";

export class ForwardPicker {
  constructor(room, row) {
    this.room = room;
    this.row = row;
    this.search = InputState.new({placeholder:"Find a destination room…"});
    this.search.on("change", (_, cx) => cx.notify());
    this.queued = new Set();
  }
  send(destination, cx) {
    if (this.busy || this.queued.has(destination)) return;
    this.busy = true; this.error = "";
    cx.spawn(async cx => {
      try {
        await forwardMessage(this.room, this.row, destination);
        this.queued.add(destination);
      } catch (error) { this.error = String(error); }
      this.busy = false; cx.notify();
    });
  }
  render(colors) {
    const query = this.search.value().trim().toLowerCase();
    const destinations = rooms().filter(room => !room.space && (room.name.toLowerCase().includes(query) || room.id.includes(query)));
    return v_flex().gap(4).child(Input.new(this.search).h(34).px(6).bg(colors.field))
      .child(list("forward-destinations", destinations.length, i => destinations[i].id, i => {
        const to = destinations[i];
        return h_flex().id(to.id).items_center().gap(6).cursor_pointer()
          .child(v_flex().flex_1().min_w(0).child(div().truncate().child(to.name))
            .child(div().truncate().text_size(11).text_color(colors.muted).child(to.id)))
          .child(div().p(6).child(this.queued.has(to.id) ? "Queued" : "Send here"));
      }).h(120).on_item_click((id, cx) => this.send(id, cx)))
      .when(!destinations.length, el => el.child("No matching rooms"))
      .when(!!this.error, el => el.child(this.error));
  }
}

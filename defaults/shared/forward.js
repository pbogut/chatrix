import { div, list } from "gpui-kit";
import { h_flex, v_flex, Button, Input, InputState } from "gpui-base";
import { rooms, forwardMessage, presentation, selectRoom } from "chatrix";
import { roomAvatar } from "./avatar.js";
import { translator } from "./language.js";

export class ForwardPicker {
  constructor(room, row) {
    this.room = room;
    this.row = row;
    this.t = translator(presentation().language);
    this.search = InputState.new({placeholder:this.t("Search for rooms or people")});
    this.search.on("change", (_, cx) => cx.notify());
    this.search.focus();
    this.sending = new Set();
    this.queued = new Set();
  }
  send(destination, cx) {
    if (this.sending.has(destination) || this.queued.has(destination)
        || !rooms().some(r => r.id === destination && !r.space && r.canSendMessages)) return;
    this.sending.add(destination); this.error = "";
    cx.notify();
    cx.spawn(async cx => {
      try {
        await forwardMessage(this.room, this.row, destination);
        this.queued.add(destination);
      } catch (error) { this.error = String(error); }
      this.sending.delete(destination); cx.notify();
    });
  }
  render(colors, close) {
    const t = this.t;
    const query = this.search.value().trim().toLowerCase();
    const destinations = rooms().filter(r => !r.space && [r.name, r.canonicalAlias, r.id]
      .some(value => value?.toLowerCase().includes(query))).sort((a, b) => b.timestamp - a.timestamp);
    return v_flex().gap(4).child(Input.new(this.search).h(34).px(6).bg(colors.field))
      .child(list("forward-destinations", destinations.length, i => destinations[i].id, i => {
        const to = destinations[i];
        const status = this.queued.has(to.id) ? "Queued" : this.sending.has(to.id) ? "Sending…" : null;
        const denied = !status && !to.canSendMessages;
        const label = denied ? t("You don't have permission to do this") : t(status || "Send");
        return h_flex().id(to.id).items_center().gap(6).h(48)
          .child(Button.new("open-" + to.id).item_action("open:" + to.id).cursor_pointer()
            .accessibility_label(t("Open room: {name}", {name:to.name})).tooltip(t("Open room"))
            .flex_1().min_w(0).justify_start().items_center().gap(8).p(4).rounded(6)
            .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
            .child(roomAvatar(to, 32, colors, t))
            .child(v_flex().flex_1().min_w(0).child(div().truncate().child(to.name))
              .child(div().truncate().text_size(11).text_color(colors.muted).child(to.canonicalAlias || to.id))))
          .child(Button.new("send-" + to.id).item_action("send:" + to.id).disabled(denied || !!status)
            .accessibility_label(t("{action}: {name}", {action:label, name:to.name})).tooltip(label)
            .flex_none().px(10).py(5).border(1).rounded(8).text_color(denied ? colors.muted : colors.accent)
            .border_color(denied ? colors.border : colors.accent)
            .when(!denied && !status, b => b.cursor_pointer().hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected)))
            .child(t(status || "Send")));
      }).h(144).on_item_click((key, cx) => {
        if (key.startsWith("send:")) this.send(key.slice(5), cx);
        else if (key.startsWith("open:")) {
          close(cx);
          selectRoom(key.slice(5));
        }
      }))
      .when(!destinations.length, el => el.child(t("No matching rooms")))
      .when(!!this.error, el => el.child(div().role("status").accessibility_label(this.error).text_color(colors.critical).child(this.error)));
  }
}

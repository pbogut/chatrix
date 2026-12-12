import { div, list } from "gpui-kit";
import { h_flex, v_flex, Button, Input, InputState } from "gpui-base";
import { rooms, forwardMessage, presentation, selectRoom } from "chatrix";
import { roomAvatar } from "./avatar.js";
import { translator } from "./language.js";

export class ForwardPicker {
  static bindKeys(cx) {
    cx.bind_keys(["up", "down", "escape"].map(key => ({
      keystroke:key, action:"forward-" + key, context:"ChatrixForward",
    })));
  }
  constructor(room, row) {
    this.room = room;
    this.row = row;
    this.t = translator(presentation().language);
    this.search = InputState.new({placeholder:this.t("Search for rooms or people")});
    this.search.on("change", (_, cx) => {
      this.active = null;
      cx.notify();
    });
    this.search.on("submit", (_, cx) => {
      if (this.active) this.send(this.active, cx);
    });
    this.search.focus();
    this.sending = new Set();
    this.queued = new Set();
    this.errors = new Map();
  }
  send(destination, cx) {
    if (this.sending.has(destination) || this.queued.has(destination)
        || !rooms().some(r => r.id === destination && !r.space && r.canSendMessages)) return;
    this.sending.add(destination); this.errors.delete(destination);
    cx.notify();
    cx.spawn(async cx => {
      try {
        await forwardMessage(this.room, this.row, destination);
        this.queued.add(destination);
      } catch (error) { this.errors.set(destination, String(error)); }
      this.sending.delete(destination); cx.notify();
    });
  }
  render(colors, close) {
    const t = this.t;
    const query = this.search.value().trim().toLowerCase();
    const chats = rooms().filter(r => !r.space && !r.access.tombstone?.replaced);
    const names = new Map();
    for (const chat of chats) names.set(chat.name, (names.get(chat.name) || 0) + 1);
    const destinations = chats.filter(r => [r.name, r.canonicalAlias, r.id, r.dmPartner]
      .some(value => value?.toLowerCase().includes(query))).sort((a, b) => b.timestamp - a.timestamp);
    // Keep the keyboard target on the same room when a new message changes recency.
    const index = Math.max(0, destinations.findIndex(r => r.id === this.active));
    this.active = destinations[index]?.id;
    const move = (offset, cx) => {
      if (!destinations.length) return;
      const next = (index + offset + destinations.length) % destinations.length;
      this.active = destinations[next].id;
      this.search.focus();
      cx.notify();
    };
    const placeholder = t("Search for rooms or people");
    return v_flex().gap(4).key_context("ChatrixForward")
      .on_action("forward-up", (_, cx) => move(-1, cx))
      .on_action("forward-down", (_, cx) => move(1, cx))
      .on_action("forward-escape", (_, cx) => close(cx))
      .child(Input.new(this.search).accessibility_label(placeholder).h(34).px(6).bg(colors.field))
      .when(!!destinations.length, box => box
      .child(list("forward-destinations", destinations.length, i => destinations[i].id, i => {
        const to = destinations[i];
        const duplicate = names.get(to.name) > 1;
        const detail = to.canonicalAlias || (!duplicate && to.dmPartner) || to.id;
        const name = duplicate ? `${to.name} (${detail})` : to.name;
        const error = this.errors.get(to.id);
        const status = this.queued.has(to.id) ? "Queued" : this.sending.has(to.id) ? "Sending…" : null;
        const denied = !status && !to.canSendMessages;
        const action = t(status || (error && !denied ? "Retry" : "Send"));
        const label = denied ? t("You don't have permission to do this") : action;
        return h_flex().id(to.id).items_center().gap(6).h(48).rounded(6)
          .when(i === index, el => el.bg(colors.selected))
          .child(Button.new("open-" + to.id).item_action("open:" + to.id).tab_stop(i === index).cursor_pointer()
            .accessibility_label(t("Open room: {name}", {name})).tooltip(duplicate ? name : t("Open room"))
            .flex_1().min_w(0).justify_start().items_center().gap(8).p(4).rounded(6)
            .hover(el => el.bg(colors.field)).focus(el => el.border(1).border_color(colors.accent))
            .child(roomAvatar(to, 32, colors, t))
            .child(v_flex().flex_1().min_w(0).child(div().truncate().child(to.name))
              .child(error ? div().role("status").accessibility_label(error).tooltip(error)
                .truncate().text_size(11).text_color(colors.critical).child(error)
                : div().truncate().text_size(11).text_color(colors.muted).child(detail))))
          .child(Button.new("send-" + to.id).item_action("send:" + to.id).disabled(denied || !!status)
            .tab_stop(i === index)
            .accessibility_label(t("{action}: {name}", {action:label, name})).tooltip(label)
            .flex_none().px(10).py(5).border(1).rounded(8).text_color(denied ? colors.muted : colors.accent)
            .border_color(denied ? colors.border : colors.accent)
            .when(!denied && !status, b => b.cursor_pointer().hover(el => el.bg(colors.field)).focus(el => el.border(2)))
            .child(action));
      }, {scrollTo:index, viewportFraction:0.5}).h(48 * Math.min(destinations.length, 3)).on_item_click((key, cx) => {
        if (key.startsWith("send:")) this.send(key.slice(5), cx);
        else if (key.startsWith("open:")) {
          close(cx);
          selectRoom(key.slice(5));
        }
      })))
      .when(!destinations.length, el => el.child(t("No matching rooms")));
  }
}

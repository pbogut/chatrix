import { div } from "gpui-kit";
import { Button, Input, InputState, v_flex } from "gpui-base";
import { searchPeople, startDM } from "chatrix";

export class DirectChatForm {
  constructor(t) {
    this.t = t;
    this.input = InputState.new({placeholder:t("Name or Matrix ID")});
    this.results = [];
    this.input.on("change", (_, cx) => { this.results = []; this.error = ""; cx.notify(); });
    this.input.on("submit", (_, cx) => this.submit(cx));
  }
  open() {
    this.input.set_value("");
    this.results = []; this.error = "";
    this.input.focus();
  }
  submit(cx, person) {
    const query = this.input.value().trim();
    if (this.busy || (!query && !person)) return;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        if (person || query.startsWith("@") && query.includes(":")) {
          await startDM(person || query);
        } else {
          const results = await searchPeople(query);
          if (this.input.value().trim() === query) {
            this.results = results;
            if (!results.length) this.error = this.t("No matching people");
          }
        }
      } catch (e) { if (this.input.value().trim() === query) this.error = String(e); }
      this.busy = false; cx.notify();
    });
  }
  render(colors, back, close) {
    const t = this.t;
    const action = (id, label, click) => Button.new(id).cursor_pointer().accessibility_label(label)
      .disabled(!!this.busy).rounded(8).p(6).focus(el => el.border(2).border_color(colors.accent))
      .on_click((_, cx) => click(cx));
    return v_flex().w_full().gap(8)
      .child(div().font_semibold().child(t("Send a direct message")))
      .child(Input.new(this.input).h(40).px(8).rounded(6).bg(colors.field))
      .child(action("submit", t("Find or message"), cx => this.submit(cx))
        .bg(colors.button).text_color(colors.buttonText).child(t("Find or message")))
      .child(action("back", t(back), close).child(t(back)))
      .when(!!this.error, el => el.child(this.error))
      .children(this.results.map(p => action(p.id, t("Message {id}", {id:p.id}), cx => this.submit(cx, p.id))
        .bg(colors.field).child((p.name ? p.name + " · " : "") + p.id)));
  }
}

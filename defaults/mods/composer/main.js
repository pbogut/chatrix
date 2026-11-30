import { View, div, image } from "gpui-kit";
import { h_flex, v_flex, InputState, Input } from "gpui-base";
import { selectedRoom, composerDraft, composerDraftError, setComposerDraft, sendText, attachment, chooseAttachment, sendAttachment, discardAttachment, thumbnail, presentation, setTyping, typingUsers, members, contactLabel } from "chatrix";

export default class Composer extends View {
  init() {
    this.input = InputState.new({placeholder: "Write a message…"});
    this.input.on("change", () => {
      if (this.room && this.room === selectedRoom() && composerDraft() !== null) {
        const text = this.input.value();
        if (text !== composerDraft()) setTyping(this.room, !!text);
        this.lastDraft = text;
        setComposerDraft(this.room, this.lastDraft);
      }
    });
    this.input.on("submit", (_event, cx) => this.send(cx));
  }
  send(cx) {
    const room = selectedRoom(), body = this.input.value();
    const file = attachment(room);
    if (!room || room !== this.room || (!body.trim() && !file) || this.busy) return;
    this.busy = true;
    this.error = "";
    cx.spawn(async cx => {
      try {
        if (file) await sendAttachment(room, file.id, body);
        else await sendText(room, body, presentation().markdown);
        if (this.room === room && this.input.value() === body) this.input.set_value("");
      } catch (error) { this.error = String(error); }
      this.busy = false;
      cx.notify();
    });
  }
  choose(cx) {
    if (this.busy || !this.room) return;
    const room = this.room;
    this.busy = true;
    this.error = "";
    cx.spawn(async cx => {
      try { await chooseAttachment(room); } catch (e) { this.error = String(e); }
      this.busy = false;
      cx.notify();
    });
  }
  render() {
    const room = selectedRoom();
    const draft = composerDraft();
    if (this.room !== room || this.lastDraft !== draft) {
      this.room = room;
      this.lastDraft = draft;
      this.input.set_value(draft ?? "");
      this.error = "";
    }
    const file = attachment(room), preview = file && thumbnail(file.id);
    const {colors, fontDelta} = presentation();
    const typing = typingUsers();
    const people = typing.length ? members() : [];
    const names = typing.map(id => contactLabel(id) ?? people.find(member => member.id === id)?.name ?? id);
    return v_flex().size_full().bg(colors.background).text_color(colors.text).p(8).text_size(16 + fontDelta)
      .when(!!file, el => el.child(h_flex().items_center().gap(8)
        .when(!!preview, row => row.child(image(preview).w(26).h(26)))
        .child(div().text_size(12).child(file.name))
        .child(div().id("discard").cursor_pointer().text_size(12).child("Remove")
          .on_click(() => { if (!this.busy) discardAttachment(room, file.id); }))))
      .child(h_flex().items_center().gap(10)
        .child(div().id("attach").cursor_pointer().p(6).on_click((_, cx) => this.choose(cx)).child("Attach"))
          .child(Input.new(this.input).disabled(draft === null).flex_1().h(40).px(10).rounded(6).bg(colors.field))
         .child(div().id("send").p(8).rounded(6).bg(colors.button).text_color(colors.buttonText).cursor_pointer()
          .on_click((_event, cx) => this.send(cx)).child(this.busy ? "Sending…" : "Send")))
       .when(names.length > 0, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted)
         .child(names.length === 1 ? `${names[0]} is typing…` : `${names.join(", ")} are typing…`)))
       .when(!!this.error || !!composerDraftError(), el => el.child(div().text_size(11).child(this.error || composerDraftError())));
  }
}

import { View, div, image } from "gpui-kit";
import { MentionCompletion } from "./mentions.js";
import { EmojiPicker } from "./emoji.js";
import { replaceEmoticon } from "./emoticons.js";
import { ShareMenu } from "./share.js";
import { Button, h_flex, v_flex, InputState, Input, TextareaState, Textarea, Popover } from "gpui-base";
import { selectedRoom, composerDraft, composerDraftError, setComposerDraft, rememberComposerSelection, takeComposerCaret, sendText, attachment, chooseAttachment, sendAttachment, discardAttachment, thumbnail, presentation, setTyping, typingUsers, members, contactLabel, createPoll } from "chatrix";

export default class Composer extends View {
  init(_, cx) {
    this.shareMenu = new ShareMenu();
    cx.bind_keys([{keystroke:"secondary-shift-u", action:"attach-file", context:"ChatrixRoomComposer"}]);
    this.input = TextareaState.new({placeholder: "Write a message…"});
    this.emoji = new EmojiPicker(this.input, cx);
    this.mentions = new MentionCompletion(this.input, cx);
    this.input.set_submit_on_enter(true);
    this.input.on("blur", () => {
      if (!this.room) return;
      const {start, end} = this.input.selected_range();
      rememberComposerSelection(this.room, this.input.value(), start, end);
    });
    this.input.on("change", () => {
      if (this.room && this.room === selectedRoom() && composerDraft() !== null) {
        const text = this.input.value();
        if (text !== composerDraft()) setTyping(this.room, !!text);
        this.lastDraft = text;
        setComposerDraft(this.room, this.lastDraft);
      }
    });
    this.input.on("submit", (event, cx) => {
      if (event.shift) return;
      if (this.mentions.complete()) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.input.replace("\n");
      else this.send(cx);
    });
  }
  send(cx) {
    const room = selectedRoom();
    if (!room || room !== this.room || this.busy) return;
    if (presentation().autoReplaceEmoji && replaceEmoticon(this.input, true)) {
      setComposerDraft(room, this.input.value());
    }
    const body = this.input.value();
    const file = attachment(room);
    if (!body.trim() && !file) return;
    this.busy = true;
    this.error = "";
    cx.spawn(async cx => {
      try {
        if (file) await sendAttachment(room, file.id, body, true);
        else await sendText(room, body, presentation().markdown, null, true, true);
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
  pollEditor(room, colors) {
    const poll = this.poll, input = placeholder => InputState.new({placeholder});
    const button = (id, label, action) => div().id(id).p(5).cursor_pointer().rounded(5)
      .bg(colors.button).text_color(colors.buttonText).on_click((_, cx) => action(cx)).child(label);
    const field = state => Input.new(state).h(34).px(6).rounded(4).bg(colors.field);
    const form = v_flex().w(320).max_w_full().p(10).gap(6).bg(colors.panel).text_color(colors.text);
    if (poll) {
      form.child(div().font_semibold().child("Create poll"))
        .child(field(poll.question).w_full())
        .child(v_flex().id("poll-options").max_h(220).overflow_y_scrollbar().gap(4)
          .children(poll.answers.map((answer, i) => h_flex().items_center().gap(4)
            .child(field(answer).flex_1()).when(poll.answers.length > 2, el =>
              el.child(button("remove-" + i, "Remove", cx => { poll.answers.splice(i, 1); cx.notify(); }))))))
        .when(poll.answers.length < 20, el => el.child(button("add-answer", "Add option", cx => {
          poll.answers.push(input("Option")); cx.notify();
        })))
        .child(button("disclosure", poll.hidden ? "Poll type: hidden" : "Poll type: open", cx => {
          poll.hidden = !poll.hidden; cx.notify();
        }))
        .child(poll.hidden ? "Results appear when the poll ends." : "Voters see the results after voting.")
        .when(!!poll.error, el => el.child(poll.error))
        .child(h_flex().gap(6)
          .child(button("discard-poll", "Cancel", cx => { this.poll = null; cx.notify(); }))
          .child(button("post-poll", poll.sending ? "Posting…" : "Post poll", cx => {
            if (poll.sending) return;
            poll.sending = true; poll.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                await createPoll(room, poll.question.value(), poll.answers.map(a => a.value()), poll.hidden);
                if (this.poll === poll) this.poll = null;
              } catch (e) { poll.error = String(e); }
              poll.sending = false; cx.notify();
            });
          })));
    }
    return Popover.new("compose-poll").anchor("bottom_left").open(!!poll)
      .on_open_change((open, cx) => {
        this.poll = open ? {question: input("Question"), answers: [input("First option"), input("Second option")], hidden: false} : null;
        cx.notify();
      })
      .trigger(div().id("poll").cursor_pointer().p(5).accessibility_label("Create poll").child("Poll"))
      .content(form);
  }
  render(cx) {
    const room = selectedRoom();
    const draft = composerDraft();
    if (room !== this.room) this.poll = null;
    if (this.room !== room || this.lastDraft !== draft) {
      this.room = room;
      this.lastDraft = draft;
      this.mentions.restore(draft ?? "", cx, room ? takeComposerCaret(room) : null);
      this.error = "";
    }
    const file = attachment(room), preview = file && thumbnail(file.id);
    const {colors, fontDelta} = presentation();
    const typing = typingUsers();
    const people = typing.length ? members() : [];
    const names = typing.map(id => contactLabel(id) ?? people.find(member => member.id === id)?.name ?? id);
    return v_flex().size_full().bg(colors.background).text_color(colors.text).p(8).text_size(16 + fontDelta)
      .key_context("ChatrixRoomComposer").on_action("attach-file", (_, cx) => this.choose(cx))
      .when(!!file, el => el.child(h_flex().items_center().gap(8)
        .when(!!preview, row => row.child(image(preview).w(26).h(26)))
        .child(div().text_size(12).child(file.name))
        .child(Button.new("discard").accessibility_label("Remove attachment").cursor_pointer().text_size(12).child("Remove")
          .on_click(() => { if (!this.busy) discardAttachment(room, file.id); }))))
       .child(h_flex().items_center().gap(4).text_size(13 + fontDelta)
           .child(Button.new("attach").accessibility_label("Attach a file").disabled(!!this.busy || draft === null)
             .cursor_pointer().px(4).py(6).on_click((_, cx) => this.choose(cx)).child("Attach"))
         .when(!!room && draft !== null && !file, el => el.child(this.shareMenu.render(room, null, colors)))
         .when(!!room && draft !== null, el => el.child(this.pollEditor(room, colors)))
           .when(!!room && draft !== null, el => el.child(this.emoji.render(room, null, colors)))
           .child(this.mentions.editor(Textarea.new(this.input).disabled(draft === null).h(40).px(8).text_size(16 + fontDelta).rounded(6).bg(colors.field), colors, draft !== null))
           .child(Button.new("send").accessibility_label("Send message").disabled(!!this.busy || draft === null || (!draft.trim() && !file))
             .px(6).py(8).rounded(6).bg(colors.button).text_color(colors.buttonText).cursor_pointer()
          .on_click((_event, cx) => this.send(cx)).child(this.busy ? "Sending…" : "Send")))
       .when(names.length > 0, el => el.child(div().text_size(12 + fontDelta).text_color(colors.muted)
         .child(names.length === 1 ? `${names[0]} is typing…` : `${names.join(", ")} are typing…`)))
       .when(!!this.error || !!composerDraftError(), el => el.child(div().text_size(11).child(this.error || composerDraftError())));
  }
}

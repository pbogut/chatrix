import { View, div, image, svg } from "gpui-kit";
import { translator } from "./language.js";
import { accountMenuActions, openStickerPicker, isGuest, openSettings, roomListPage, selectedRoomEncrypted } from "chatrix";
import { MentionCompletion } from "./mentions.js";
import { EmojiPicker } from "./emoji.js";
import { replaceEmoticon } from "./emoticons.js";
import { ShareMenu, attachButton } from "./share.js";
import { PollEditor } from "./poll.js";
import { ComposerLinkPreview } from "./link-previews.js";
import { Formatting } from "./formatting.js";
import { Button, h_flex, v_flex, TextareaState, Textarea } from "gpui-base";
import { selectedRoom, composerDraft, composerDraftError, setComposerDraft, rememberComposerSelection, takeComposerCaret, sendText, attachment, chooseAttachment, sendAttachment, discardAttachment, thumbnail, presentation, setTyping, typingUsers, members, contactLabel } from "chatrix";

export default class Composer extends View {
  init(_, cx) {
    this.shareMenu = new ShareMenu();
    this.pollEditor = new PollEditor();
    this.linkPreview = new ComposerLinkPreview();
    cx.bind_keys([{keystroke:"secondary-shift-u", action:"attach-file", context:"ChatrixRoomComposer"}]);
    cx.bind_keys([{keystroke:"secondary-;", action:"open-stickers", context:"ChatrixRoomComposer"}]);
    this.input = TextareaState.new();
    this.input.set_auto_grow(1, 8);
    this.formatting = new Formatting(this.input, cx);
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
  render(cx) {
    const room = selectedRoom();
    const {colors, fontDelta, showPollsButton, showStickersButton, language} = presentation();
    const t = translator(language);
    if (roomListPage().linkedRoom) return div().w_full().p(12).bg(colors.background)
      .text_color(colors.text).text_size(14 + fontDelta).child("Join this room from the preview to send messages.");
    if (room && isGuest()) {
      const { registration } = accountMenuActions();
      const action = (id, label, page) => Button.new(id).accessibility_label(label).cursor_pointer()
        .px(8).py(6).rounded(6).bg(colors.button).text_color(colors.buttonText)
        .on_click(() => openSettings(page)).child(label);
      return v_flex().id("room-composer").w_full().h_auto().p(8).gap(6)
        .bg(colors.background).text_color(colors.text).text_size(16 + fontDelta)
        .child(registration ? "Sign in or create an account to join the conversation." : "Sign in to join the conversation.")
        .child(h_flex().flex_wrap().gap(6)
          .child(action("guest-sign-in", "Sign in to send messages", "signIn"))
          .when(registration, el => el.child(action("guest-register", "Create account to chat", "register"))));
    }
    const draft = composerDraft();
    const unencrypted = selectedRoomEncrypted() === false;
    const warning = t("Messages in this room are not end-to-end encrypted");
    this.input.set_placeholder(t(unencrypted ? "Send an unencrypted message…" : "Send a message…"));
    if (this.room !== room || this.lastDraft !== draft) {
      this.room = room;
      this.lastDraft = draft;
      this.mentions.restore(draft ?? "", cx, room ? takeComposerCaret(room) : null);
      this.error = "";
    }
    const file = attachment(room), preview = file && thumbnail(file.id);
    const typing = typingUsers();
    const people = typing.length ? members() : [];
    const names = typing.map(id => contactLabel(id) ?? people.find(member => member.id === id)?.name ?? id);
    const typingLabel = names.length === 1 ? `${names[0]} is typing…` : `${names.join(", ")} are typing…`;
    return v_flex().id("room-composer").w_full().h_auto().min_h(0)
      .bg(colors.background).text_color(colors.text).px(8).py(4).text_size(16 + fontDelta)
      .key_context("ChatrixRoomComposer").on_action("attach-file", (_, cx) => this.choose(cx))
      .when(!!room && draft !== null && showStickersButton, el => el.on_action("open-stickers", () => openStickerPicker(room)))
      .when(!!room && draft !== null, el => el.on_action("focus-chat", () => this.input.focus()))
      .when(!!room && draft !== null && presentation().markdown, el => this.formatting.bind(el))
      .when(!!file, el => el.child(h_flex().items_center().gap(8)
        .when(!!preview, row => row.child(image(preview).w(26).h(26)))
        .child(div().text_size(12).child(file.name))
        .child(Button.new("discard").accessibility_label(t("Remove attachment")).cursor_pointer().text_size(12).child(t("Remove"))
          .on_click(() => { if (!this.busy) discardAttachment(room, file.id); }))))
       .when(!!room && !file, el => el.child(this.linkPreview.render(cx, room, null, draft, colors)))
        .child(h_flex().flex_wrap().items_center().gap(4).text_size(13 + fontDelta)
          .child(h_flex().items_center().gap(4).max_w_full().flex_wrap()
            .child(attachButton("attach", t("Attach a file"), colors, !!this.busy || draft === null, cx => this.choose(cx)))
            .when(!!room && draft !== null && presentation().markdown, el => el.child(this.formatting.render(colors)))
         .when(!!room && draft !== null && !file, el => el.child(this.shareMenu.render(room, null, colors)))
         .when(!!room && draft !== null && showPollsButton, el => el.child(this.pollEditor.render(room, null, colors)))
           .when(!!room && draft !== null, el => el.child(this.emoji.render(room, null, colors)))
           .when(!!room && draft !== null && showStickersButton, el => el.child(Button.new("stickers")
              .accessibility_label(t("Stickers")).tooltip(t("Stickers")).p(4).cursor_pointer().on_click(() => openStickerPicker(room))
              .child(svg("shipped/icons/sticker.svg").w(18).h(18)))))
           .child(h_flex().items_center().gap(4).flex_grow(1).flex_basis(200 + 6 * fontDelta).min_w(0)
              .when(unencrypted, el => el.child(div().id("unencrypted-room").role("status").accessibility_label(warning)
                .tooltip(warning).flex_none().text_color(colors.accent).child(svg("shipped/icons/unencrypted.svg").w(16).h(16))))
              .child(this.formatting.editor(this.mentions.editor(Textarea.new(this.input).disabled(draft === null).min_h(40 + Math.max(0, fontDelta) * 2).max_h(220).px(8).text_size(16 + fontDelta).rounded(6).bg(colors.field), colors, draft !== null, null, cx), colors))
           .child(Button.new("send").accessibility_label(t("Send message")).disabled(!!this.busy || draft === null || (!draft.trim() && !file))
             .px(6).py(8).rounded(6).bg(colors.button).text_color(colors.buttonText).cursor_pointer()
           .on_click((_event, cx) => this.send(cx)).child(t(this.busy ? "Sending…" : "Send")))))
       .when(names.length > 0, el => el.child(div().role("status").accessibility_label(typingLabel)
         .text_size(12 + fontDelta).text_color(colors.muted).child(typingLabel)))
       .when(!!this.error || !!composerDraftError(), el => el.child(div().text_size(11).child(this.error || composerDraftError())));
  }
}

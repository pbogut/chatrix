import { View, div, image } from "gpui-kit";
import { translator } from "./language.js";
import { accountMenuActions, openStickerPicker, isGuest, openSettings, roomListPage, roomPanel, selectedRoomEncrypted, selectedRoomCanSendMessages } from "chatrix";
import { MentionCompletion, roomTokens } from "./mentions.js";
import { EmojiPicker } from "./emoji.js";
import { replaceEmoticon } from "./emoticons.js";
import { ComposerMenu, composerControls, postingNotice, submitComposer } from "./share.js";
import { ComposerLinkPreview } from "./link-previews.js";
import { Formatting } from "./formatting.js";
import { Button, h_flex, v_flex, TextareaState } from "gpui-base";
import { selectedRoom, composerDraft, composerDraftError, setComposerDraft, rememberComposerSelection, takeComposerCaret, attachment, chooseAttachment, discardAttachment, thumbnail, presentation, setTyping } from "chatrix";

export default class Composer extends View {
  init(_, cx) {
    this.composerMenu = new ComposerMenu(cx);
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
        this.error = "";
        if (text !== composerDraft()) setTyping(this.room, !!text);
        this.lastDraft = text;
        setComposerDraft(this.room, this.lastDraft, null, roomTokens(this.input));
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
      setComposerDraft(room, this.input.value(), null, roomTokens(this.input));
    }
    const body = this.input.value();
    const file = attachment(room);
    if (!body.trim() && !file) return;
    this.busy = true;
    this.error = "";
    const pending = submitComposer(this.input, room, body, file);
    this.lastDraft = this.input.value();
    cx.spawn(async cx => {
      try { await pending; } catch (error) {
        if (room === this.room && room === selectedRoom()) {
          this.error = String(error);
        }
      }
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
    const prefs = presentation();
    const readOnly = room && selectedRoomCanSendMessages() === false;
    const preview = roomListPage().linkedRoom;
    if (this.room !== room || readOnly || preview) this.composerMenu.form = null;
    const {colors, fontDelta, showStickersButton, language, markdown} = prefs;
    const chatCard = roomPanel() === "timeline";
    const t = translator(language);
    if (preview) return div().w_full().p(12).bg(colors.background)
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
    if (readOnly) {
      return postingNotice(this, prefs, t).id("room-composer").bg(colors.background)
        .when(chatCard, el => el.border_l(1).border_color(colors.panelDivider));
    }
    const draft = composerDraft();
    const unencrypted = selectedRoomEncrypted() === false;
    this.input.set_placeholder(t(unencrypted ? "Send an unencrypted message…" : "Send a message…"));
    if (this.room !== room || this.lastDraft !== draft) {
      if (this.room !== room) this.error = "";
      this.room = room;
      this.lastDraft = draft;
      this.mentions.restore(draft ?? "", cx, room ? takeComposerCaret(room) : null);
    }
    const file = attachment(room), imagePreview = file && thumbnail(file.id);
    const ready = !!room && draft !== null;
    return v_flex().id("room-composer").w_full().h_auto().min_h(chatCard ? 56 : 84).justify_center()
      .on_size_change(({width}, cx) => this.composerMenu.measure(width, 500, cx))
      .bg(colors.background).text_color(colors.text).pl(18).pr(16).py(4).text_size(16 + fontDelta)
      .when(chatCard, el => el.border_l(1).border_color(colors.panelDivider).px(8))
      .key_context("ChatrixRoomComposer").on_action("attach-file", (_, cx) => this.choose(cx))
      .when(ready && showStickersButton, el => el.on_action("open-stickers", () => openStickerPicker(room)))
      .when(ready, el => el.on_action("focus-chat", () => this.input.focus()))
      .when(ready && markdown, el => this.formatting.bind(el))
      .when(!!file, el => el.child(h_flex().items_center().gap(8)
        .when(!!imagePreview, row => row.child(image(imagePreview).w(26).h(26)))
        .child(div().text_size(12).child(file.name))
        .child(Button.new("discard").accessibility_label(t("Remove attachment")).cursor_pointer().text_size(12).child(t("Remove"))
          .on_click(() => { if (!this.busy) discardAttachment(room, file.id); }))))
       .when(!!room && !file, el => el.child(this.linkPreview.render(cx, room, null, draft, colors)))
        .child(composerControls(cx, this, prefs, t, {
          room, input:this.input, draft, file, unencrypted, chatCard, sendLabel:t(this.busy ? "Sending…" : "Send"),
          send:cx => this.send(cx), choose:cx => this.choose(cx),
        }))
       .when(!!this.error || !!composerDraftError(), el => el.child(div().text_size(11).child(this.error || composerDraftError())));
  }
}

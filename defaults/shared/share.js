import { div, svg } from "gpui-kit";
import { actionMenu } from "./action-menu.js";
import { PollEditor } from "./poll.js";
import { Button, Input, InputState, Link, Popover, Textarea, TextView, h_flex, v_flex } from "gpui-base";
import { openStickerPicker, openVoiceRecorder, openLocationShare, openReplacementRoom, presentation,
  selectedRoom, selectedRoomTombstone, sendAttachment, sendText, shareLocationPin } from "chatrix";

// Start the request in the submit handler. Rust takes the matching draft
// before the next keystroke and restores it if the queue rejects the send.
export async function submitComposer(completion, room, body, file, thread = null) {
  const mentions = completion.submissionTokens(thread);
  const pending = file ? sendAttachment(room, file.id, body, mentions, ...(thread ? [thread] : []))
    : sendText(room, body, presentation().markdown, thread, true, mentions);
  if (file || !body.trimStart().startsWith("/")) completion.restore("", []);
  return pending;
}

export function encryptionWarning(id, colors, t) {
  const warning = t("Messages in this room are not end-to-end encrypted");
  return div().id(id).role("status").accessibility_label(warning).tooltip(warning)
    .flex_none().text_color(colors.accent).child(svg("shipped/icons/unencrypted.svg").w(16).h(16));
}

export function composerIcon(id, icon, label, colors) {
  return Button.new(id).accessibility_label(label).tooltip(label)
    .w(26).h(26).flex_none().items_center().justify_center().rounded(13).cursor_pointer()
    .text_color(colors.secondaryIcon).hover(el => el.bg(colors.field).text_color(colors.text))
    .focus(el => el.bg(colors.selected).text_color(colors.text))
    .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20));
}

export function attachButton(id, label, colors, disabled, choose) {
  return composerIcon(id, "attachment", label, colors).disabled(disabled).on_click((_, cx) => choose(cx));
}

export function postingNotice(owner, {colors, compact, fontDelta}, t) {
  const tombstone = selectedRoomTombstone();
  if (tombstone) {
    const room = selectedRoom(), next = tombstone.replacementRoom;
    const notice = t("This room has been replaced and is no longer active.");
    const label = t("The conversation continues here.");
    if (owner.upgrade?.room !== room || owner.upgrade.next !== next) owner.upgrade = {room, next};
    const upgrade = owner.upgrade;
    return h_flex().role("status").accessibility_label(notice).w_full().flex_none()
      .min_h(60).items_center().justify_center().gap(20).px(8).py(4).text_size(15 + fontDelta).text_color(colors.text)
      .child(div().w(31).h(31).flex_none().rounded(16).bg("#a2a2a2").p(4).text_color("#ffffff")
        .child(svg("shipped/icons/replacement.svg").size_full()))
      .child(v_flex().min_w(0).items_start().child(div().font_bold().child(notice))
        .when(!!next, el => el.child(Button.new("open-replacement").accessibility_label(label).cursor_pointer()
          .disabled(!!upgrade.busy).text_color(colors.accent).max_w_full().focus(b => b.bg(colors.selected))
          .child(div().min_w(0).underline().child(label)).on_click((_, cx) => {
            upgrade.busy = true; upgrade.error = ""; cx.notify();
            cx.spawn(async cx => {
              try { await openReplacementRoom(room, next); }
              catch (error) { upgrade.error = String(error); }
              upgrade.busy = false; cx.notify();
            });
          })))
        .when(!!upgrade.error, el => el.child(div().role("status").accessibility_label(upgrade.error)
          .text_color(colors.critical).child(upgrade.error))));
  }
  const notice = t("You do not have permission to post to this room");
  return h_flex().role("status").accessibility_label(notice).w_full().flex_none()
    .min_h(compact ? 50 : 60).items_center().justify_center().px(8)
    .child(div().min_w(0).max_w_full().text_center()
      .child(TextView.html("posting-notice", `<i>${notice}</i>`).scrollable(false)
        .text_size(15 + fontDelta).text_color(colors.muted)));
}

export function composerControls(cx, {formatting, mentions, emoji, composerMenu, busy}, prefs, t,
  {room, thread = null, input, draft, file, unencrypted, send, sendLabel, choose, chatCard = false}) {
  if (mentions.recovery) return mentions.recoveryControls(room, thread);
  const {colors, fontDelta, markdown} = prefs;
  const ready = !!room && draft !== null;
  const attach = thread ? "Attach a file to thread" : "Attach a file";
  const editor = Textarea.new(input).disabled(!ready).min_h(40 + Math.max(0, fontDelta) * 2)
    .max_h(220).px(chatCard ? 0 : 4).py(8).text_size(15 + fontDelta).bg(thread ? colors.panel : colors.background);
  const sendButton = Button.new(thread ? "send-reply" : "send").accessibility_label(t(thread ? "Send" : "Send message"))
    .disabled(!!busy || !ready || (!draft.trim() && !file)).cursor_pointer().on_click((_, cx) => send(cx));
  return h_flex().when(!chatCard, row => row.flex_wrap()).items_center().justify_end().gap(6).text_size(13 + fontDelta)
    .child(h_flex().items_center().gap(4).min_w(0)
      .when(chatCard, row => row.flex_1()).when(!chatCard, row => row.flex_grow(1).flex_basis(175 + 6 * fontDelta))
      .when(!chatCard && !thread || unencrypted, row => row.child(div().w(16).flex_none()
        .when(unencrypted, el => el.child(encryptionWarning(thread ? "unencrypted-thread" : "unencrypted-room", colors, t)))))
      .child(formatting.editor(mentions.editor(editor, colors, ready, thread, cx), colors))
      .when(!chatCard, row => row.child(sendButton.px(6).py(8).rounded(6).bg(colors.button).text_color(colors.buttonText).child(sendLabel))))
    .child(h_flex().items_center().justify_end().gap(6).max_w_full().flex_wrap().text_color(colors.muted)
      .when(ready && markdown && !chatCard, el => el.child(formatting.render(colors)))
      .when(ready, el => el.child(emoji.render(room, thread, colors)))
      .when(!composerMenu.narrow, el => el.child(attachButton(thread ? "attach-thread-file" : "attach",
        t(attach), colors, !!busy || !ready, choose)))
      .when(ready, el => el.child(composerMenu.render(room, thread, prefs, t, {
        attach, choose, file, busy, formatting:chatCard && markdown ? formatting : null,
      })))
      .when(chatCard, row => row.child(sendButton.w(32).h(32).flex_none().items_center().justify_center()
        .rounded(16).tooltip(sendLabel).bg(colors.readMarker).text_color(colors.background)
        .focus(b => b.border(2).border_color(colors.text))
        .child(svg("shipped/icons/send.svg").w(16).h(16)))));
}

export function mapUrl([lat, lon]) {
  return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=16/${lat}/${lon}`;
}

export function mapLink(row, colors) {
  const [lat, lon] = row.location;
  return Link.new("map-" + row.id).text_color(colors.accent)
    .href(mapUrl(row.location))
    .accessibility_label(`Open ${lat}, ${lon} in OpenStreetMap`).child(`Open map · ${lat}, ${lon}`);
}

export class ComposerMenu {
  constructor(cx) {
    this.narrow = true;
    this.focus = Array.from({length:7}, () => cx.focus_handle());
    this.trigger = cx.focus_handle();
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"dismiss-composer-menu", context:"ChatrixComposerMenu"})));
  }
  measure(width, breakpoint, cx) {
    if (width > 0 && this.narrow !== (width <= breakpoint)) {
      this.narrow = width <= breakpoint;
      cx.notify();
    }
  }
  render(room, thread, prefs, t, {attach, choose, file, busy, formatting}) {
    const {colors, locationSharing, showStickersButton, showPollsButton} = prefs;
    if ((this.form?.pin && (file || !locationSharing)) || (this.form?.poll && !showPollsButton)
      || (this.form?.formats && !formatting)) this.form = null;
    const form = this.form;
    const toggle = (open, cx) => { this.form = open ? {} : null; cx.notify(); };
    const title = t(thread ? "More thread reply options" : "More message options");
    const popup = Popover.new("share-menu").anchor("bottom_right").open(!!form)
      .on_open_change(toggle).track_focus(this.focus[0])
      .trigger(composerIcon("share", "more", title, colors).track_focus(this.trigger)
        .when(!!form, el => el.bg(colors.field))
        .on_click((event, cx) => { if (event.source !== "mouse") toggle(!form, cx); }));
    if (form?.pin) return popup.content(this.pinForm(room, thread, form, colors));
    if (form?.poll) return popup.content(form.poll.render(room, thread, colors, cx => {
      if (this.form === form) toggle(false, cx);
    }));
    const actions = [];
    if (this.narrow && !busy) actions.push([attach, "attachment", choose]);
    if (showStickersButton) actions.push([thread ? "Thread stickers" : "Stickers", "sticker", () => {
      if (thread) openStickerPicker(room, thread); else openStickerPicker(room);
    }]);
    if (!file) actions.push(["Voice message", "microphone", () => {
      if (thread) openVoiceRecorder(room, thread); else openVoiceRecorder(room);
    }]);
    if (showPollsButton) actions.push([thread ? "Create thread poll" : "Create poll", "poll", cx => {
      this.form = {poll:new PollEditor()};
      this.form.poll.question.focus();
      cx.notify();
    }]);
    if (!file && locationSharing) {
      actions.push(["Location pin", "location", cx => {
        this.form = {pin:true, coords:InputState.new({placeholder:"Latitude, longitude"}),
          label:InputState.new({placeholder:"Optional description"})};
        this.form.coords.focus();
        cx.notify();
      }], ["Current location", "locate", () => {
        if (thread) openLocationShare(room, thread); else openLocationShare(room);
      }]);
    }
    if (formatting) actions.push(["Text formatting", "format-bold", cx => {
      this.form = {formats:true}; this.focus[0].focus(); cx.notify();
    }]);
    if (!actions.length) { this.form = null; return div(); }
    return popup.content(actionMenu(form?.formats ? formatting.menuActions() : actions, this.focus, cx => toggle(false, cx), prefs, t)
      .key_context("ChatrixComposerMenu").on_action("dismiss-composer-menu", (_, cx) => {
        toggle(false, cx);
        this.trigger.focus();
      }));
  }
  pinForm(room, thread, form, colors) {
    const button = (label, action) => Button.new(label).justify_start().cursor_pointer().px(6).py(4).rounded(5).bg(colors.button)
      .text_color(colors.buttonText).accessibility_label(label).child(label).on_click((_, cx) => action(cx));
    const field = state => Input.new(state).w_full().h(34).px(6).bg(colors.field);
    return v_flex().w(260).max_w_full().gap(6).p(8).bg(colors.panel).text_color(colors.text)
        .child(div().font_semibold().child("Share location pin"))
        .child(field(form.coords)).child(field(form.label))
        .when(!!form.error, el => el.child(form.error))
        .child(h_flex().gap(6).child(button("Cancel", cx => { this.form = null; cx.notify(); }))
          .child(button("Post pin", cx => {
            if (form.sending) return;
            const parts = form.coords.value().split(",").map(s => s.trim());
            if (parts.length !== 2 || parts.some(s => !s || !Number.isFinite(Number(s)))) {
              form.error = "Enter latitude and longitude, separated by a comma."; cx.notify(); return;
            }
            form.sending = true; form.error = ""; cx.notify();
            cx.spawn(async cx => {
              try {
                const args = [room, Number(parts[0]), Number(parts[1]), form.label.value()];
                if (thread) args.push(thread);
                await shareLocationPin(...args);
                if (this.form === form) this.form = null;
              } catch (e) { form.error = String(e.message || e); }
              form.sending = false; cx.notify();
            });
          })));
  }
}

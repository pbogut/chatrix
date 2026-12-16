import { View, div, svg } from "gpui-kit";
import { v_flex, Button, InputState, Input } from "gpui-base";
import { profile, openProfile, openProfileAvatar, openProfileShare, jumpToReadReceipt, contactLabel, setContactLabel, rooms, selectedRoom, selectRoom, formatTimestamp,
  startDM, setIgnored, invitePerson, verifyContact, openSettings, presentation, moderationActions, moderatePerson, isGuest } from "chatrix";
import { avatar } from "./avatar.js";
import { translator } from "./language.js";
import { roomPanel, closeRoomPanel, mentionProfile, roomListPage, selectedRoomCanSendMessages } from "chatrix";

export default class Profile extends View {
  init(_, cx) {
    this.card = cx.focus_handle();
    this.pictureFocus = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"close-profile", context:"ChatrixProfile"}]);
    this.label = InputState.new({placeholder: "Private contact name"});
    this.label.on("submit", (_, cx) => this.save(cx));
    this.reason = InputState.new({placeholder: "Optional reason"});
  }
  run(cx, operation) {
    if (this.busy) return;
    this.busy = true;
    this.note = "";
    cx.spawn(async cx => {
      try { await operation(); } catch (e) { this.note = String(e); }
      this.busy = false;
      cx.notify();
    });
  }
  save(cx) {
    const id = this.id, label = this.label.value();
    this.run(cx, async () => {
      await setContactLabel(id, label);
      this.note = label.trim() ? "Contact saved" : "Contact removed";
    });
  }
  accountAction(cx, operation) {
    if (isGuest()) { openSettings("register"); return; }
    this.run(cx, operation);
  }
  async showConversation(user, room, operation) {
    const narrow = window.viewport_size().width <= 768;
    await operation();
    if (selectedRoom() !== room || profile()?.id !== user) return;
    // Floating details and a maximised widget's Chat occupy the same space as the profile.
    const panel = roomPanel();
    if (narrow && panel && panel !== "timeline") closeRoomPanel();
    if (narrow || panel === "timeline") await openProfile("");
  }
  render(cx) {
    const p = profile();
    if (!p) return div();
    const {colors, fontDelta, language} = presentation();
    const t = translator(language);
    const copied = this.copied?.id === p.id;
    const copyLabel = t(copied ? "Matrix ID copied" : "Copy Matrix ID");
    const pictureLabel = t("View profile picture: {name}", {name:p.name});
    const picture = avatar(p.avatar, p.name, p.id, 64);
    const now = Date.now();
    const localClock = p.timezone ? formatTimestamp(now, p.timezone)?.clock : null;
    if (localClock && !this.minuteTimer) {
      this.minuteTimer = cx.timer.after(60000 - now % 60000, cx => { this.minuteTimer = null; cx.notify(); });
    }
    const label = contactLabel(p.id) ?? "";
    if (p.id !== this.id || this.saved !== label) {
      this.id = p.id; this.saved = label; this.label.set_value(label);
    }
    const button = (id, title, action) => Button.new(id).rounded(6).px(10).py(6).justify_start()
      .accessibility_label(title).focus(el => el.bg(colors.selected))
      .bg(colors.field).hover(el => el.bg(colors.selected)).cursor_pointer().on_click((_, cx) => action(cx)).child(title);
    const room = selectedRoom(), joined = p.roomMembership === "join", invited = p.roomMembership === "invite";
    const allRooms = rooms(), current = allRooms.find(r => r.id === room);
    const shared = allRooms.filter(r => r.id === room ? joined : p.shared.includes(r.id));
    const context = `${room}/${p.id}/${p.roomMembership}`;
    if (this.context !== context) {
      this.context = context; this.moderation = null; this.confirm = null; this.reason.set_value("");
    }
    return v_flex().id("profile-card").size_full().p(16).gap(8).overflow_y_scrollbar()
      .track_focus(this.card).key_context("ChatrixProfile")
      .on_size_change(() => {
        if (this.opened) return;
        this.opened = true;
        this.card.focus();
      })
      .on_action("close-profile", (_, cx) => this.run(cx, () => openProfile("")))
      .bg(colors.panel).text_color(colors.text).text_size(16 + fontDelta)
      .child(button("close", "Close profile", cx => this.run(cx, () => openProfile(""))))
      .child(p.avatar ? Button.new("profile-picture").track_focus(this.pictureFocus).accessibility_label(pictureLabel).tooltip(pictureLabel)
        .w(64).h(64).flex_none().rounded(32).cursor_pointer().focus(el => el.border(2).border_color(colors.accent))
        .on_click(() => openProfileAvatar(p.id)).child(picture) : picture)
      .child(div().text_size(18).font_semibold().child(label || p.name))
      .when(!!label, el => el.child(div().child(p.name)))
      .child(Button.new("copy-matrix-id").accessibility_label(copyLabel).tooltip(copyLabel)
        .cursor_pointer().self_start().max_w_full().items_center().gap(6).rounded(4)
        .text_size(13 + fontDelta).text_color(colors.muted).font_semibold()
        .hover(el => el.text_color(colors.text)).focus(el => el.bg(colors.selected))
        .on_click((_, cx) => {
          cx.write_to_clipboard(p.id);
          const copy = this.copied = {id:p.id};
          cx.timer.after(2000, cx => { if (this.copied === copy) { this.copied = null; cx.notify(); } });
          cx.notify();
        })
        .child(div().min_w(0).truncate().child(p.id))
        .child(svg(`shipped/icons/${copied ? "sent" : "copy"}.svg`).w(20).h(20).flex_none()))
      .when(!!localClock, el => el.child(div().text_color(colors.muted).child(`Local time: ${localClock} · ${p.timezone}`)))
      .child(div().child("Private contact name"))
      .child(Input.new(this.label).w_full().h(36).p(6).bg(colors.field))
      .child(button("save", "Save contact", cx => this.save(cx)))
      .when(!!label, el => el.child(button("remove", "Remove contact", cx => {
        this.label.set_value(""); this.save(cx);
      })))
      .when(!p.own, el => el
        .child(button("dm", "Message", cx => this.accountAction(cx, () => startDM(p.id))))
        .child(button("verify", "Verify identity", cx => this.accountAction(cx, () => verifyContact(p.id))))
        .when(invited, row => row.child(div().role("status").accessibility_label("Invitation pending").child("Invitation pending")))
        .when(current?.canInvite && !joined && !invited && !isGuest(), row => row.child(
          button("invite", "Invite to this room", cx => this.accountAction(cx, () => invitePerson(p.id, room)))))
        .child(button("ignore", p.ignored ? "Unignore user" : "Ignore user",
          cx => this.accountAction(cx, () => setIgnored(p.id, !p.ignored)))))
      .when(p.own, el => el.child(button("account", "Account settings", () => openSettings())))
      .when(!p.own && !!room, el => el.child(button("receipt", t("Jump to read receipt"),
        cx => this.run(cx, () => this.showConversation(p.id, room, () => jumpToReadReceipt(p.id, room)))).disabled(!p.hasReadReceipt)))
      .child(button("share", t("Share profile"), cx => this.run(cx, () => openProfileShare(p.id))))
      .when(!p.own && !!room && !current?.space && !roomListPage().linkedRoom, el => el.child(button("mention", t("Mention"),
        cx => this.run(cx, () => this.showConversation(p.id, room, () => mentionProfile(p.id, room))))
        .disabled(!selectedRoomCanSendMessages())))
      .when(!p.own && !!room, el => el.child(button("moderate", "Room moderation", cx => this.accountAction(cx, async () => {
        this.confirm = null;
        const allowed = await moderationActions(p.id, room);
        if (this.context === context) this.moderation = allowed;
      }))))
      .when(this.moderation?.length === 0, el => el.child(div().text_size(13).child("No moderation actions available")))
      .when(!!this.moderation?.length, el => el.child(div().text_size(13).child("In " + (current?.name ?? room)))
        .children(this.moderation.map(action => button(action, {kick:"Kick", withdraw:"Withdraw invitation", ban:"Ban", unban:"Unban"}[action], cx => {
          this.confirm = action; this.reason.set_value(""); cx.notify();
        }))))
      .when(!!this.confirm, el => el.child(div().child(this.confirm === "withdraw"
        ? `Withdraw the invitation for ${p.id}?` : `Confirm ${this.confirm} for ${p.id}?`))
        .child(Input.new(this.reason).w_full().h(36).p(6).bg(colors.field))
        .child(button("apply", "Apply action", cx => this.run(cx, () => moderatePerson(p.id, room, this.confirm, this.reason.value()))))
        .child(button("cancel", "Cancel", cx => { this.confirm = null; this.reason.set_value(""); cx.notify(); })))
      .child(div().font_semibold().child("Shared rooms"))
      .children(shared.map(r => button(r.id, r.name, cx => this.run(cx, async () => {
        selectRoom(r.id); await openProfile("");
      }))))
      .child(div().text_size(12).child(this.note || ""));
  }
}

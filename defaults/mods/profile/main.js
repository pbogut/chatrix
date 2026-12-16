import { View, div, svg } from "gpui-kit";
import { h_flex, v_flex, Button, InputState, Input } from "gpui-base";
import { profile, openProfile, openProfileAvatar, openProfileShare, jumpToReadReceipt, contactLabel, setContactLabel, rooms, selectedRoom, selectRoom, formatTimestamp,
  startDM, setIgnored, invitePerson, verifyContact, openSettings, presentation, moderationActions, moderatePerson, isGuest } from "chatrix";
import { avatar, presenceLabel } from "./avatar.js";
import { panelHeader } from "./panel-header.js";
import { translator } from "./language.js";
import { roomPanel, closeRoomPanel, hasRoomPanel, threadConversation, connection, mentionProfile, roomListPage, selectedRoomCanSendMessages } from "chatrix";

export default class Profile extends View {
  init(_, cx) {
    this.card = cx.focus_handle();
    this.pictureFocus = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"close-profile", context:"ChatrixProfile"}]);
    this.label = InputState.new({});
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
      this.note = translator(presentation().language)(label.trim() ? "Contact saved" : "Contact removed");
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
    const picture = avatar(p.avatar, p.name, p.id, 120);
    const presence = p.presence && connection() === "online" && presenceLabel(p.presence, t);
    const now = Date.now();
    const localClock = p.timezone ? formatTimestamp(now, p.timezone)?.clock : null;
    if (localClock && !this.minuteTimer) {
      this.minuteTimer = cx.timer.after(60000 - now % 60000, cx => { this.minuteTimer = null; cx.notify(); });
    }
    const label = contactLabel(p.id) ?? "";
    if (p.id !== this.id || this.saved !== label) {
      this.id = p.id; this.saved = label; this.label.set_value(label);
    }
    const button = (id, title, action) => Button.new(id).flex_none().rounded(6).px(10).py(6).justify_start()
      .accessibility_label(title).focus(el => el.bg(colors.selected))
      .bg(colors.field).hover(el => el.bg(colors.selected)).cursor_pointer().on_click((_, cx) => action(cx)).child(title);
    const room = selectedRoom(), joined = p.roomMembership === "join", invited = p.roomMembership === "invite";
    const panel = room && hasRoomPanel() && !roomListPage().linkedRoom && roomPanel();
    const back = panel && panel !== "timeline";
    const dismiss = cx => this.run(cx, () => openProfile(""));
    const header = panelHeader({colors, fontDelta}, t("Profile"), {
      backLabel:t(panel === "people" ? "Back to People" : panel === "threads" && threadConversation() ? "Back to thread" : "Back"),
      back:back && dismiss, closeLabel:t("Close profile"), close:cx => {
        if (this.busy) return;
        if (back) closeRoomPanel();
        dismiss(cx);
      },
    });
    const action = (id, icon, title, run, name = title) => Button.new(id).accessibility_label(name)
      .min_h(40).flex_none().items_center().justify_start().rounded(6).px(16).gap(12)
      .text_size(15 + fontDelta).font_medium().cursor_pointer()
      .focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field))
      .on_click((_, cx) => run(cx))
      .child(svg(`shipped/icons/${icon}.svg`).w(24).h(24).flex_none())
      .child(div().min_w(0).flex_1().child(title));
    const allRooms = rooms(), current = allRooms.find(r => r.id === room);
    const shared = allRooms.filter(r => r.id === room ? joined : p.shared.includes(r.id));
    const context = `${room}/${p.id}/${p.roomMembership}`;
    if (this.context !== context) {
      this.context = context; this.moderation = null; this.confirm = null; this.reason.set_value("");
    }
    const root = v_flex().size_full().border_l(1).border_color(colors.panelDivider)
      .track_focus(this.card).key_context("ChatrixProfile")
      .on_size_change(() => {
        if (this.opened) return;
        this.opened = true;
        this.card.focus();
      })
      .on_action("close-profile", (_, cx) => dismiss(cx))
      .bg(colors.panel).text_color(colors.text).text_size(15 + fontDelta).child(header);
    const body = v_flex().id("profile-" + p.id).flex_1().min_h(0).mr(10).px(16).pt(48).pb(24).overflow_y_scrollbar();
    const identity = v_flex().flex_none().items_center().mb(32)
      .child(p.avatar ? Button.new("profile-picture").track_focus(this.pictureFocus).accessibility_label(pictureLabel).tooltip(pictureLabel)
        .w(120).h(120).flex_none().rounded(60).cursor_pointer().focus(el => el.border(2).border_color(colors.accent))
        .on_click(() => openProfileAvatar(p.id)).child(picture) : picture)
      .child(div().mt(14).min_h(30).max_w_full().text_center().text_size(20 + fontDelta)
        .line_height(`${25 + fontDelta}px`).line_clamp(2).text_ellipsis().font_semibold().tooltip(label || p.name).child(label || p.name))
      .when(!!label, el => el.child(div().max_w_full().truncate().tooltip(p.name).child(p.name)))
      .when(!!presence, el => el.child(div().role("status").accessibility_label(presence).mt(4).line_height(`${20 + fontDelta}px`)
        .text_size(13 + fontDelta).text_color(p.presence === "online" ? colors.onlineIcon : colors.text).child(presence)))
      .when(!!localClock, el => el.child(div().mt(4).text_size(13 + fontDelta).text_color(colors.muted)
        .child(t("Local time: {clock}", {clock:localClock}) + " · " + p.timezone)))
      .child(h_flex().mt(4).items_center().max_w_full().gap(4).text_color(colors.muted)
        .child(div().min_w(0).truncate().text_size(13 + fontDelta).font_semibold().tooltip(p.id).child(p.id))
        .child(Button.new("copy-matrix-id").accessibility_label(copyLabel).tooltip(copyLabel)
          .cursor_pointer().w(28).h(28).flex_none().items_center().justify_center().rounded(14)
          .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
          .on_click((_, cx) => {
            cx.write_to_clipboard(p.id);
            const copy = this.copied = {id:p.id};
            cx.timer.after(2000, cx => { if (this.copied === copy) { this.copied = null; cx.notify(); } });
            cx.notify();
          })
          .child(svg(`shipped/icons/${copied ? "check" : "copy"}.svg`).w(20).h(20))))
      .when(!p.own, el => el.child(button("verify", t("Verify identity"), cx => this.accountAction(cx, () => verifyContact(p.id)))
        .mt(16).min_h(36).rounded(18).px(16)));
    body.child(identity);
    if (joined || invited) {
      const role = t(invited ? "Invitation pending" : {owner:"Owner", admin:"Admin", moderator:"Moderator"}[p.role] || "Member");
      body.child(div().flex().flex_none().min_h(67).border_t(1).border_color(colors.panelDivider).items_center().justify_center()
        .role("status").accessibility_label(role).child(role));
    }
    const actions = v_flex().flex_none().pt(8).pb(16)
      .when(!p.own, el => el.child(action("dm", "send-message", t("Send message"), cx => this.accountAction(cx, () => startDM(p.id)),
        t("Send message to {name}", {name:label || p.name}))))
      .when(!p.own && current?.canInvite && !joined && !invited && !isGuest(), row => row.child(
        action("invite", "invite-person", t("Invite to this room"), cx => this.accountAction(cx, () => invitePerson(p.id, room)))))
      .when(p.own, el => el.child(action("account", "settings", t("Account settings"), () => openSettings())))
      .when(!p.own && !!room, el => el.child(action("receipt", "check", t("Jump to read receipt"),
        cx => this.run(cx, () => this.showConversation(p.id, room, () => jumpToReadReceipt(p.id, room)))).disabled(!p.hasReadReceipt)))
      .child(action("share", "share", t("Share profile"), cx => this.run(cx, () => openProfileShare(p.id))))
      .when(!p.own && !!room && !current?.space && !roomListPage().linkedRoom, el => el.child(action("mention", "mention", t("Mention"),
        cx => this.run(cx, () => this.showConversation(p.id, room, () => mentionProfile(p.id, room))))
        .disabled(!selectedRoomCanSendMessages())));
    body.child(actions);
    const more = v_flex().flex_none().border_t(1).border_color(colors.panelDivider).pt(8).gap(8)
      .when(!p.own, el => el.child(action("ignore", "hide", t(p.ignored ? "Unignore user" : "Ignore user"),
        cx => this.accountAction(cx, () => setIgnored(p.id, !p.ignored)))))
      .when(!p.own && !!room, el => el.child(action("moderate", "people", t("Room moderation"), cx => this.accountAction(cx, async () => {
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
      .child(div().mt(8).font_semibold().child(t("Private contact name")))
      .child(Input.new(this.label).w_full().h(36).p(6).bg(colors.field))
      .child(button("save", t("Save contact"), cx => this.save(cx)))
      .when(!!label, el => el.child(button("remove", t("Remove contact"), cx => {
        this.label.set_value(""); this.save(cx);
      })))
      .when(!!this.note, el => el.child(div().role("status").accessibility_label(this.note).text_size(13).child(this.note)))
      .child(div().mt(8).font_semibold().child(t("Shared rooms")))
      .children(shared.map(r => button(r.id, r.name, cx => this.run(cx, async () => {
        selectRoom(r.id); await openProfile("");
      }))));
    return root.child(body.child(more));
  }
}

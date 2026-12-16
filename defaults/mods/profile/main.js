import { View, div, svg } from "gpui-kit";
import { h_flex, v_flex, Button, Checkbox, InputState, Input, Popover, ScrollHandle } from "gpui-base";
import { actionMenu } from "./action-menu.js";
import { profile, openProfile, openProfileAvatar, openProfileShare, jumpToReadReceipt, contactLabel, setContactLabel, rooms, selectedRoom, selectRoom, formatTimestamp,
  startDM, setIgnored, invitePerson, verifyContact, openSettings, presentation, moderatePerson,
  reviewRecentMessages, removeRecentMessages, isGuest } from "chatrix";
import { avatar, presenceLabel } from "./avatar.js";
import { panelHeader } from "./panel-header.js";
import { translator } from "./language.js";
import { roomPanel, closeRoomPanel, hasRoomPanel, threadConversation, connection, mentionProfile, roomListPage, selectedRoomCanSendMessages, setProfilePowerLevel } from "chatrix";

const moderation = {
  kick:["Remove from room", "leave", "Remove {user} from {room}?"],
  withdraw:["Withdraw invitation", "leave", "Withdraw the invitation for {user}?"],
  ban:["Ban from room", "chat-problem", "Ban {user} from {room}?"],
  unban:["Unban from room", "chat-problem", "Unban {user} from {room}?"],
};

export default class Profile extends View {
  init(_, cx) {
    this.card = cx.focus_handle();
    this.pictureFocus = cx.focus_handle();
    this.copyFocus = cx.focus_handle();
    this.scroll = ScrollHandle.new();
    this.removalFocus = cx.focus_handle();
    this.ignoreCancel = cx.focus_handle();
    this.actionFocus = Object.fromEntries(["dm", "invite", "account", "receipt", "share", "mention", "mute", "removeMessages", "ignore", "moderate", ...Object.keys(moderation)]
      .map(id => [id, cx.focus_handle()]));
    this.sharedFocus = cx.focus_handle();
    this.levelItems = Array.from({length:5}, () => cx.focus_handle());
    this.levelTrigger = cx.focus_handle();
    this.levelInput = InputState.new({});
    this.levelInput.on("submit", (_, cx) => this.levelEdit?.submit?.(cx));
    cx.bind_keys([{keystroke:"escape", action:"close-profile", context:"ChatrixProfile"}]);
    cx.bind_keys(["tab", "shift-tab"].map(key => ({keystroke:key, action:"profile-" + key, context:"ChatrixProfile"})));
    this.label = InputState.new({});
    this.label.on("focus", (_, cx) => { this.scroll.scroll_to_item(this.contactIndex); cx.notify(); });
    this.label.on("submit", (_, cx) => this.save(cx));
    this.reason = InputState.new({});
    this.reason.on("focus", (_, cx) => { this.scroll.scroll_to_item(this.contactIndex - 1); cx.notify(); });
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
  closeRemoval(cx) {
    if (this.busy) return;
    this.removal = null;
    this.actionFocus.removeMessages.focus();
    this.scroll.scroll_to_item(this.contactIndex - 2);
    cx.notify();
  }
  removalForm(user, room, colors, t, button) {
    const r = this.removal;
    const form = v_flex().id("review-" + r.review).flex_none().gap(8).py(12)
      .on_size_change(() => {
        if (this.removal !== r || r.opened) return;
        r.opened = true;
        this.removalFocus.focus();
        this.scroll.scroll_to_item(this.contactIndex - 1);
      });
    const empty = !r.messages && !r.system;
    if (empty || r.result) {
      const notice = r.result || t("No recent messages by {user} found", {user});
      return form.child(div().role("status").accessibility_label(notice).child(notice))
        .when(empty, el => el.child(t("Scroll up in the timeline to load earlier messages.")))
        .child(button("close-removal", t("Close"), cx => this.closeRemoval(cx)).track_focus(this.removalFocus));
    }
    const count = r.messages + (r.preserve ? 0 : r.system);
    const label = t("Preserve system messages");
    const submit = cx => this.run(cx, async () => {
      try {
        const n = await removeRecentMessages(user, room.id, r.review, r.preserve);
        r.result = t("Messages removed: {count}", {count:n});
      } catch (e) { r.result = String(e); }
      r.opened = false;
    });
    return form
      .child(div().font_semibold().child(t("Remove recent messages by {user}", {user})))
      .child(t("This permanently removes these messages for everyone in {room}. New messages are excluded.", {room:room.name}))
      .child(Checkbox.new("preserve-system").track_focus(this.removalFocus).checked(r.preserve)
        .disabled(!!this.busy).accessibility_label(label).cursor_pointer().flex().gap(8).items_center().rounded(4)
        .focus(el => el.bg(colors.selected))
        .on_change((value, cx) => { r.preserve = value; cx.notify(); })
        .child(div().w(18).h(18).flex_none().rounded(4).border(1).border_color(colors.muted)
          .when(r.preserve, el => el.child(svg("shipped/icons/check.svg").size_full())))
        .child(div().min_w(0).flex_1().child(label)))
      .child(div().text_size(13).text_color(colors.muted).child(t("Uncheck to include room changes such as joins and profile updates.")))
      .child(button("apply-removal", this.busy ? t("Removing…") : t(count === 1 ? "Remove 1 message" : "Remove {count} messages", {count}), submit)
        .disabled(!count || !!this.busy).text_color(colors.critical))
      .child(button("cancel-removal", t("Cancel"), cx => this.closeRemoval(cx)).disabled(!!this.busy));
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
  powerField(p, room, {colors, fontDelta}, t, button) {
    const power = p.power;
    const key = JSON.stringify([room, p.id, power]);
    if (this.powerKey !== key) {
      this.powerKey = key;
      this.levelMenu = false;
      this.levelEdit = null;
    }
    const field = v_flex().flex_none().min_h(67).border_t(1).border_color(colors.panelDivider).pt(21).gap(8);
    const roles = new Map([[0, "Restricted"], [power?.defaultLevel, "Default"], [50, "Moderator"], [100, "Admin"]]);
    const title = level => level === null ? t("Owner") : roles.has(level) ? t(roles.get(level)) : t("Custom ({level})", {level});
    if (!power?.editable) {
      const text = power ? title(power.level) : t("Invitation pending");
      field.child(div().text_center().role("status").accessibility_label(text).child(text));
      return {field};
    }
    const {level, maximum} = power;
    const toggle = (open, cx) => { this.levelMenu = open; cx.notify(); };
    const cancel = cx => { this.levelEdit = null; this.levelTrigger.focus(); cx.notify(); };
    const apply = (value, cx) => this.run(cx, async () => {
      try {
        await setProfilePowerLevel(p.id, room, power, value);
        if (key === this.powerKey) cancel(cx);
      } catch (e) {
        if (key === this.powerKey) this.levelEdit = {error:String(e)};
      }
    });
    const choose = (value, cx) => {
      if (value === level) return cancel(cx);
      if (p.own || value === maximum) {
        this.levelEdit = {value};
        cx.notify();
      } else apply(value, cx);
    };
    const custom = cx => {
      const input = this.levelInput;
      input.set_value("");
      const submit = cx => {
        if (key !== this.powerKey || this.busy) return;
        const text = input.value().trim(), value = Number(text);
        if (!/^-?\d+$/.test(text) || !Number.isSafeInteger(value) || (maximum !== null && value > maximum)) {
          this.levelEdit.error = t("Enter a whole power level within your permissions.");
          cx.notify();
        } else choose(value, cx);
      };
      this.levelEdit = {submit};
      cx.notify();
    };
    const choices = [...roles.keys()].filter(n => maximum === null || n <= maximum)
      .sort((a,b) => a-b).map(n => [title(n), null, cx => choose(n, cx)]);
    choices.push([t("Custom level"), null, custom]);
    const trigger = Button.new("power-level").track_focus(this.levelTrigger)
      .accessibility_label(`${t("Power level")}: ${title(level)}`).disabled(!!this.busy)
      .relative().w_full().min_h(40).px(9).rounded(8).border(1).border_color(colors.buttonBorder)
      .items_center().justify_between().cursor_pointer().focus(el => el.border_color(colors.accent))
      .hover(el => el.border_color(colors.muted))
      .on_click((event, cx) => { if (event.source !== "mouse") toggle(!this.levelMenu, cx); })
      .child(title(level)).child(svg("shipped/icons/chevron-down.svg").w(16).h(16));
    field.relative().child(Popover.new("profile-power").open(!!this.levelMenu).on_open_change(toggle)
      .track_focus(this.levelItems[0]).trigger(trigger)
      .content(actionMenu(choices, this.levelItems, cx => toggle(false, cx), {colors, fontDelta}, t)))
      .child(div().absolute().top(17 - fontDelta / 2).left(8).px(2).bg(colors.panel).text_color(colors.muted)
        .text_size(10 + fontDelta).child(t("Power level")));
    const edit = this.levelEdit;
    if (edit?.submit) field.child(div().id("custom-level").flex_none().h(36)
      .on_size_change(() => {
        if (this.levelEdit === edit && !edit.opened) { edit.opened = true; this.levelInput.focus(); }
      })
      .child(Input.new(this.levelInput).size_full().p(6).bg(colors.field)))
      .child(button("apply-level", t("Use custom level"), edit.submit));
    if (edit?.value !== undefined) field
      .child(div().child(t("Change {user} to {role}? You may not be able to undo this.", {user:p.id, role:title(edit.value)})))
      .child(button("confirm-level", t("Confirm change"), cx => apply(edit.value, cx)));
    if (edit?.error) field.child(div().role("status").accessibility_label(edit.error).text_color(colors.critical).child(edit.error));
    if (edit) field.child(button("cancel-level", t("Cancel"), cancel).disabled(!!this.busy));
    return {field, choose};
  }
  verification(p, {colors, fontDelta}, t, button) {
    const row = h_flex().mt(16).min_h(36).items_center().justify_center();
    if (p.verification === "verified") {
      return row.child(h_flex().role("status").accessibility_label(t("Verified")).min_h(20).min_w(68)
        .items_center().justify_center().rounded(6).gap(4).px(6).text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`).font_medium()
        .bg(colors.successBadge).text_color(colors.successText)
        .child(svg("shipped/icons/verified.svg").w(16).h(16)).child(t("Verified")));
    }
    if (isGuest() || p.verification === "available") {
      return row.child(button("verify", t("Verify User"), cx => this.accountAction(cx, () => verifyContact(p.id)))
        .min_h(36).rounded(18).px(16));
    }
    const status = t(p.verification === "checking" ? "Checking identity…" : "User verification unavailable");
    return row.child(div().role("status").accessibility_label(status).text_size(13 + fontDelta)
      .text_color(colors.muted).child(p.verification === "checking" ? status : `(${status})`));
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
    const allRooms = rooms(), current = allRooms.find(r => r.id === room);
    const shared = allRooms.filter(r => r.id === room ? joined : p.shared.includes(r.id));
    const canInvite = p.canInvite && !joined && !invited;
    const canRemove = current?.canRedactOthers && !current.space && !isGuest() && !roomListPage().linkedRoom;
    if (!canRemove) this.removal = null;
    const {level, maximum, messageLevel} = p.power || {};
    const muted = level < messageLevel;
    const nextLevel = muted ? messageLevel : messageLevel - 1;
    const canMute = !p.own && p.power?.editable && messageLevel !== null && Number.isSafeInteger(nextLevel)
      && (maximum === null || (level < maximum && nextLevel <= maximum));
    const disabled = id => id === "receipt" && !p.hasReadReceipt || id === "mention" && !selectedRoomCanSendMessages()
      || id === "mute" && (!canMute || this.busy || this.levelEdit) || id === "invite" && !canInvite
      || id === "removeMessages" && !canRemove;
    if (disabled(this.actionCursor) || moderation[this.actionCursor] && !p.moderation.includes(this.actionCursor)) {
      this.actionCursor = null;
    }
    // The identity and optional power field precede the two action groups.
    const stops = [];
    let group = joined || invited ? 2 : 1;
    const action = (id, icon, title, run, name = title) => {
      const item = Button.new(id).accessibility_label(name)
        .min_h(40).flex_none().items_center().justify_start().rounded(6).px(16).gap(12)
        .text_size(15 + fontDelta).font_medium().cursor_pointer()
        .focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.field))
        .on_click((_, cx) => run(cx))
        .child(svg(`shipped/icons/${icon}.svg`).w(24).h(24).flex_none())
        .child(div().min_w(0).flex_1().child(title));
      if (disabled(id)) return item.disabled(true);
      const focus = this.actionFocus[id];
      stops.push({id, focus, group});
      return item.track_focus(focus).tab_stop(this.actionCursor ? id === this.actionCursor : stops.length === 1);
    };
    const context = `${room}/${p.id}/${p.roomMembership}`;
    if (this.confirm === "ignore" && p.ignored) this.confirm = null;
    const invalidReview = this.confirm && this.confirm !== "ignore" && !p.moderation.includes(this.confirm);
    if (this.context !== context || invalidReview) {
      this.context = context; this.confirm = null; this.removal = null; this.reason.set_value("");
      this.actionCursor = this.sharedCursor = null;
      this.scroll.scroll_to_item(0);
    }
    const cancelReview = cx => {
      if (this.busy) return;
      this.actionFocus[this.confirm]?.focus();
      this.confirm = null;
      this.reason.set_value("");
      cx.notify();
    };
    const sharedIndex = Math.max(0, shared.findIndex(r => r.id === this.sharedCursor));
    const tab = (backwards, cx) => {
      if (this.levelMenu) {
        this.levelMenu = false;
        this.levelTrigger.focus();
      } else {
        if (backwards) window.focus_prev();
        else window.focus_next();
        const stop = stops.find(s => s.focus.is_focused());
        if (stop) this.scroll.scroll_to_item(stop.group);
        else if (this.sharedFocus.is_focused()) this.scroll.scroll_to_item(this.contactIndex + 1 + sharedIndex);
        else if (this.levelTrigger.is_focused()) this.scroll.scroll_to_item(1);
        else if (this.pictureFocus.is_focused() || this.copyFocus.is_focused()) this.scroll.scroll_to_item(0);
      }
      cx.notify();
    };
    const move = (event, cx) => {
      if (!["home", "end", "up", "down"].includes(event.keystroke)) return;
      const inRooms = this.sharedFocus.is_focused();
      const i = inRooms ? sharedIndex : stops.findIndex(s => s.focus.is_focused());
      const n = inRooms ? shared.length : stops.length;
      if (i < 0 || !n) return;
      const next = event.key === "home" ? 0 : event.key === "end" ? n - 1
        : (i + (event.key === "up" ? -1 : 1) + n) % n;
      if (inRooms) {
        this.sharedCursor = shared[next].id;
        this.scroll.scroll_to_item(this.contactIndex + 1 + next);
      } else {
        this.actionCursor = stops[next].id;
        stops[next].focus.focus();
        this.scroll.scroll_to_item(stops[next].group);
      }
      cx.stop_propagation(); cx.notify();
    };
    const root = v_flex().size_full().border_l(1).border_color(colors.panelDivider)
      .track_focus(this.card).key_context("ChatrixProfile")
      .on_action("profile-tab", (_, cx) => tab(false, cx))
      .on_action("profile-shift-tab", (_, cx) => tab(true, cx))
      .on_size_change(() => {
        if (this.opened) return;
        this.opened = true;
        this.card.focus();
      })
      .on_action("close-profile", (_, cx) => {
        if (this.levelMenu || this.levelEdit) {
          this.levelMenu = false; this.levelEdit = null; this.levelTrigger.focus(); cx.notify();
        } else if (this.removal) this.closeRemoval(cx);
        else if (this.confirm) cancelReview(cx);
        else dismiss(cx);
      })
      .bg(colors.panel).text_color(colors.text).text_size(15 + fontDelta).child(header);
    const body = v_flex().id("profile-" + p.id).flex_1().min_h(0).mr(10).px(16).pt(48).pb(24).overflow_y_scrollbar()
      .track_scroll(this.scroll).on_key_down(move);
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
        .child(Button.new("copy-matrix-id").track_focus(this.copyFocus).accessibility_label(copyLabel).tooltip(copyLabel)
          .cursor_pointer().w(28).h(28).flex_none().items_center().justify_center().rounded(14)
          .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
          .on_click((_, cx) => {
            cx.write_to_clipboard(p.id);
            const copy = this.copied = {id:p.id};
            cx.timer.after(2000, cx => { if (this.copied === copy) { this.copied = null; cx.notify(); } });
            cx.notify();
          })
          .child(svg(`shipped/icons/${copied ? "check" : "copy"}.svg`).w(20).h(20))))
      .when(!p.own || p.verification === "verified", el => el.child(this.verification(p, {colors, fontDelta}, t, button)));
    body.child(identity);
    const power = (joined || invited) && this.powerField(p, room, {colors, fontDelta}, t, button);
    if (power) body.child(power.field);
    else { this.powerKey = null; this.levelEdit = null; this.levelMenu = false; }
    const actions = v_flex().flex_none().pt(8).pb(16)
      .when(!p.own, el => el.child(action("dm", "send-message", t("Send message"), cx => this.accountAction(cx, () => startDM(p.id)),
        t("Send message to {name}", {name:label || p.name}))))
      .when(canInvite, row => row.child(
        action("invite", "invite-person", t("Invite to this room"), cx => this.accountAction(cx, () => invitePerson(p.id, room)))))
      .when(p.own, el => el.child(action("account", "settings", t("Account settings"), () => openSettings())))
      .when(!p.own && !!room, el => el.child(action("receipt", "check", t("Jump to read receipt"),
        cx => this.run(cx, () => this.showConversation(p.id, room, () => jumpToReadReceipt(p.id, room))))))
      .child(action("share", "share", t("Share profile"), cx => this.run(cx, () => openProfileShare(p.id))))
      .when(!p.own && !!room && !current?.space && !roomListPage().linkedRoom, el => el.child(action("mention", "mention", t("Mention"),
        cx => this.run(cx, () => this.showConversation(p.id, room, () => mentionProfile(p.id, room))))));
    body.child(actions);
    group++;
    const more = v_flex().flex_none().border_t(1).border_color(colors.panelDivider).pt(8).pb(16);
    if (canMute) {
      more.child(action("mute", "hide", t(muted ? "Unmute" : "Mute"), cx => power.choose(nextLevel, cx))
        .text_color(colors.criticalText));
    }
    if (canRemove) {
      more.child(action("removeMessages", "close", t("Remove messages"), cx => this.run(cx, async () => {
        this.confirm = null;
        const review = await reviewRecentMessages(p.id, room);
        if (this.context === context) this.removal = {...review, preserve:true};
      })).text_color(colors.criticalText));
    }
    for (const kind of p.moderation) {
      const [label, icon] = moderation[kind];
      more.child(action(kind, icon, t(label), cx => {
        if (this.busy) return;
        this.removal = null;
        this.confirm = kind;
        this.reason.set_placeholder(t("Optional reason"));
        this.reason.set_value("");
        cx.notify();
      }).text_color(colors.criticalText));
    }
    if (!p.own) {
      more.child(v_flex().flex_none()
        .when(canMute || canRemove || p.moderation.length, el => el.mt(16).border_t(1).border_color(colors.panelDivider).pt(8))
        .child(action("ignore", "ban", t(p.ignored ? "Unignore" : "Ignore"),
          cx => {
            if (isGuest()) return openSettings("register");
            if (p.ignored) return this.run(cx, () => setIgnored(p.id, false));
            if (this.busy) return;
            this.removal = null;
            this.confirm = "ignore";
            cx.notify();
          }, t(p.ignored ? "Unignore user" : "Ignore user"))
          .text_color(colors.criticalText))
        .when(!!room && isGuest(), el => el.child(action("moderate", "people", t("Room moderation"), () => openSettings("register")))));
    }
    if (this.confirm === "ignore") {
      more.child(v_flex().id("ignore-review").flex_none().mt(8).gap(8)
        .on_size_change(() => {
          if (this.confirm !== "ignore") return;
          this.ignoreCancel.focus();
          this.scroll.scroll_to_item(this.contactIndex - 1);
        })
        .child(div().font_semibold().child(t("Ignore {user}?", {user:p.id})))
        .child(t("Messages and invitations from this person will be hidden on all your devices."))
        .child(button("confirm-ignore", t("Ignore"), cx => {
          if (this.context !== context || this.confirm !== "ignore") return;
          this.run(cx, async () => {
            await setIgnored(p.id, true);
            if (this.context === context) this.actionFocus.ignore.focus();
          });
        }).disabled(!!this.busy).text_color(colors.criticalText))
        .child(button("cancel-ignore", t("Cancel"), cancelReview).track_focus(this.ignoreCancel).disabled(!!this.busy)));
    } else if (this.confirm) {
      const kind = this.confirm;
      more.child(v_flex().flex_none().mt(8).pb(12).gap(8)
        .child(div().child(t(moderation[kind][2], {user:p.id, room:current?.name || room})))
        .child(div().id("reason-" + kind).h(36).flex_none()
          .on_size_change(() => { if (this.confirm === kind) this.reason.focus(); })
          .child(Input.new(this.reason).size_full().p(6).bg(colors.field)))
        .child(button("apply", t("Apply action"), cx => {
          if (this.context !== context || this.confirm !== kind) return;
          this.run(cx, () => moderatePerson(p.id, room, kind, this.reason.value()));
        }).disabled(!!this.busy))
        .child(button("cancel", t("Cancel"), cancelReview).disabled(!!this.busy)));
    }
    body.child(more);
    if (this.removal) {
      body.child(this.removalForm(p.id, current, colors, t, button));
      group++;
    }
    this.contactIndex = group + 1;
    body.child(v_flex().flex_none().mt(8).gap(8)
      .child(div().mt(8).font_semibold().child(t("Private contact name")))
      .child(Input.new(this.label).w_full().h(36).p(6).bg(colors.field))
      .child(button("save", t("Save contact"), cx => this.save(cx)))
      .when(!!label, el => el.child(button("remove", t("Remove contact"), cx => {
        this.label.set_value(""); this.save(cx);
      })))
      .when(!!this.note, el => el.child(div().role("status").accessibility_label(this.note).text_size(13).child(this.note)))
      .child(div().mt(8).font_semibold().child(t("Shared rooms"))));
    return root.child(body.children(shared.map((r, i) => button(r.id, r.name, cx => this.run(cx, async () => {
        selectRoom(r.id); await openProfile("");
      })).mt(8).tab_stop(i === sharedIndex)
        .when(i === sharedIndex, el => el.track_focus(this.sharedFocus)))));
  }
}

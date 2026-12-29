import { View, div, list, svg } from "gpui-kit";
import { v_flex, h_flex, Button, Toggle, Input, InputState, Popup, Popover, Scrollbar, ScrollHandle } from "gpui-base";
import { avatar, roomAvatar } from "./avatar.js";
import { translator } from "./language.js";
import { InviteForm } from "./invite.js";
import { DirectChatForm } from "./direct-chat.js";
import { descendantsOf, matchesChat, roomGroupName, visibleDirectoryRooms } from "./spaces.js";
import { notificationChoices, roomControl, roomFlags } from "./room-actions.js";
import { openMatrixLink, joinLinkedRoom, previewLinkedRoom, roomLink, showRoomSwitcher, roomNotificationMode, setRoomListMessagePreviews, setRoomListSort } from "chatrix";
import { roomListSections, createRoomListSection, renameRoomListSection, removeRoomListSection, reorderRoomListSection, moveRoomToSection, refreshInvitationTags, setSpacePeople, directoryNetworks } from "chatrix";
import { directoryServers, editDirectoryServer, selectDirectoryServer } from "chatrix";
import { accountMenuOpen, dismissSectionsAnnouncement, failedSendRooms, roomCreationPolicy, isGuest, openSettings, openRoomShare } from "chatrix";
import { rooms, selectedRoom, selectedSpace, selectRoom, selectSpace, presentation, connection, sidebar, spaceRailExpanded, otherRooms,
  createRoom, searchRooms, joinRoom, knockRoom, leaveRoom, forgetRoom, setSpaceChild, removeSpaceChild, invitePerson, roomListPage, showRoomListPage, createSpace, openRoomSettings } from "chatrix";

function linkCreated(parent, child) {
  const link = parent.childLinks[child];
  return setSpaceChild(parent.id, child, !!link?.suggested, link?.order ?? "", link?.eventId ?? "");
}

function roomRank(room, sort, showActivity, failures) {
  if (sort === "Unread") {
    if (room.membership === "invited") return 0;
    if (failures.has(room.id)) return 2;
    if (!room.muted && room.mentions > 0) return 1;
    if (room.markedUnread || (!room.muted && room.notificationCount > 0)) return 2;
    if (!room.muted && showActivity && room.unread > 0) return 3;
    if (room.lowPriority) return 5;
    return room.muted ? 6 : 4;
  }
  if (room.lowPriority) return room.muted ? 2 : 1;
  return room.muted ? 3 : 0;
}

export default class Rooms extends View {
  init(_, cx) {
    this.searchFocus = cx.focus_handle();
    this.roomFocus = cx.focus_handle();
    this.dragFocus = cx.focus_handle();
    this.rowItems = Array.from({length:12}, () => cx.focus_handle());
    this.moveItems = [];
    this.moveScroll = ScrollHandle.new();
    this.composeItems = Array.from({length:3}, () => cx.focus_handle());
    this.spaceItems = Array.from({length:4}, () => cx.focus_handle());
    this.announcementFocus = cx.focus_handle();
    cx.bind_keys(["up", "down", "left", "right", "home", "end"].map(key => ({
      keystroke:key, action:"list-" + key, context:"ChatrixRoomRows",
    })));
    cx.bind_keys(["up", "down", "space", "escape"].map(key => ({
      keystroke:key, action:"drag-" + key, context:"ChatrixRoomDrag",
    })));
    this.query = InputState.new({placeholder: "Name, room ID or alias"});
    this.query.on("submit", (_, cx) => this.search(cx, false));
    this.query.on("change", (_, cx) => { this.page = null; cx.notify(); });
    this.serverAddress = InputState.new({placeholder:"Directory server (example.org)"});
    this.filter = "";
    this.collapsed = new Set();
    this.visibleEnds = new Map();
    this.sectionName = InputState.new({placeholder:"Section name"});
    this.sectionName.on("change", (_, cx) => cx.notify());
    this.sectionName.on("submit", (_, cx) => this.saveSection(cx));
    const t = translator(presentation().language);
    this.directChat = new DirectChatForm(t);
    this.find = InputState.new({placeholder:t("Search rooms")});
    this.find.on("change", (_, cx) => cx.notify());
    this.childSearch = InputState.new({placeholder: "Find a room or subspace"});
    this.childSearch.on("change", (_, cx) => cx.notify());
    this.order = InputState.new({placeholder: "Sort order (optional)"});
    this.invitee = InputState.new({placeholder: "Matrix ID to invite"});
    this.routeInvite = new InviteForm("");
    this.spaceName = InputState.new({placeholder: "Space name"});
    this.childRoomName = InputState.new({placeholder: "Room name"});
    this.childRoomName.on("change", (_, cx) => cx.notify());
    this.alias = InputState.new({placeholder: "Address localpart"});
    this.topic = InputState.new({placeholder: "Description (optional)"});
  }
  run(cx, work) {
    if (this.busy) return;
    this.busy = true; this.notice = ""; cx.notify();
    cx.spawn(async cx => {
      try { await work(cx); } catch (e) { this.notice = String(e); }
      this.busy = false; cx.notify();
    });
  }
  roomMenu(id, notifications, cx, anchor) {
    this.contextRoom = id;
    this.notificationRoom = notifications ? id : null;
    this.rowAnchor = {...anchor, list:this.listContext, spaceRevision:sidebar().spaceSelectionRevision, move:null};
    this.rowItems[0].focus();
    this.notice = "";
    if (!notifications && otherRooms().some(r => r.id === id && r.membership === "invited")) {
      const current = this.rowAnchor;
      cx.spawn(async task => {
        try { await refreshInvitationTags(id); }
        catch (error) {
          if (this.contextRoom === id && this.rowAnchor === current) {
            this.notice = String(error); task.notify();
          }
        }
      });
    }
    cx.notify();
  }
  closeRowMenu(cx, anchor, restore) {
    if (!this.contextRoom || this.rowAnchor !== anchor) return;
    if (restore) {
      this.focusedRow = this.contextRoom;
      this.roomFocus.focus();
    }
    this.rowAnchor = this.contextRoom = null;
    cx.notify();
  }
  rowChoices(count, {colors, fontDelta}) {
    const anchor = this.rowAnchor;
    return v_flex().text_size(15 + fontDelta).text_color(colors.listText)
      .on_key_down((event, cx) => {
        if (event.key === "escape" || event.key === "tab") {
          this.closeRowMenu(cx, anchor, true);
          cx.stop_propagation();
        } else if (this.menuKey(event, cx, this.rowItems, count) !== undefined && anchor.move) {
          anchor.move = null;
          cx.notify();
        }
      });
  }
  rowPopup(choices, colors) {
    const anchor = this.rowAnchor;
    return Popup.new("room-options-popup", div()).absolute()
      .anchor_position(anchor.x, anchor.context ? anchor.y : anchor.y + anchor.height + 8)
      .content(choices.px(7).py(17).rounded(12).border(1).border_color(colors.border)
        .bg(colors.panel).shadow_lg().on_mouse_down_out((_, cx) => {
          if (!anchor.move?.hovered) this.closeRowMenu(cx, anchor, false);
        })
        .when(!!this.notice, el => el.child(div().max_w(240).text_color(colors.critical).child(this.notice))));
  }
  moveMenu(trigger, focus, room, currentSection, prefs, t, run) {
    const {colors, fontDelta} = prefs, anchor = this.rowAnchor;
    const open = (cx, keyboard) => {
      if (!anchor.move) {
        const sections = roomListSections().filter(section => section.spaceId !== null);
        while (this.moveItems.length <= sections.length) this.moveItems.push(cx.focus_handle());
        anchor.move = {sections};
        this.moveScroll.scroll_to_item(0);
      }
      (keyboard ? this.moveItems[0] : focus).focus();
      cx.notify();
    };
    const button = div().id("move-trigger").px(8)
      .on_hover((over, cx) => { if (over && !anchor.move) open(cx, false); })
      .on_key_down((event, cx) => {
        if (event.keystroke === "right") { open(cx, true); cx.stop_propagation(); }
        else if (anchor.move && ["left", "escape"].includes(event.keystroke)) {
          anchor.move = null; cx.notify(); cx.stop_propagation();
        }
      })
      .child(trigger.w_full().on_click((_, cx) => open(cx, true))
        .when(!!anchor.move, el => el.bg(colors.selected)));
    const {width, height} = window.viewport_size();
    const popup = Popup.new("move-section-popup", button).mx(-8)
      .anchor(anchor.x + 204 + 200 + 8 <= width ? "left_center" : "right_center");
    const move = anchor.move;
    if (!move) return popup;
    const {sections} = move;
    const item = (control, i, name) => control.track_focus(this.moveItems[i])
      .min_h(40).flex_none().px(8).gap(8).rounded(6).cursor_pointer()
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .child(div().min_w(0).flex_1().truncate().child(name));
    const choices = v_flex().id("move-room-scroll").w(200).max_h(height - 16).overflow_y_scrollbar()
      .track_scroll(this.moveScroll).px(7).py(17).rounded(12).border(1).border_color(colors.border)
      .bg(colors.panel).text_size(15 + fontDelta).text_color(colors.listText).shadow_lg()
      .on_hover(over => { move.hovered = over; })
      .on_key_down((event, cx) => {
        if (event.key === "escape" || event.keystroke === "left") {
          anchor.move = null; focus.focus(); cx.notify(); cx.stop_propagation();
        } else {
          const next = this.menuKey(event, cx, this.moveItems, sections.length + 1);
          if (next !== undefined) this.moveScroll.scroll_to_item(next);
        }
      })
      .children(sections.map(({tag, name}, i) => {
        const selected = currentSection?.tag === tag;
        const choose = run(() => moveRoomToSection(room.id, selected ? "chats" : tag), true);
        return item(Toggle.new(tag).pressed(selected).disabled(!!this.busy)
          .accessibility_label((selected ? "Remove from " : "Move to ") + name)
          .on_change((_, cx) => choose(cx)), i, name)
          .when(selected, el => el.child(div().text_size(20).text_color(colors.listMuted).child("✓")));
      }))
      .child(item(Button.new("new-section").accessibility_label("New section for " + room.name)
        .on_click((_, cx) => { this.newSection(room); cx.notify(); }), sections.length, t("New section"))
        .when(sections.length > 0, el => el.border_t(1).border_color(colors.border)));
    return popup.content(choices);
  }
  moreOptions(room, prefs, t, unread, currentSection, group) {
    const {colors, showSections, developerMode} = prefs;
    const {id, name, direct, canInvite} = room;
    const invited = room.membership === "invited", guest = isGuest();
    const anchor = this.rowAnchor, items = [];
    let count = 0;
    const separator = () => items.push(div().mx(8).h(1).bg(colors.border));
    const add = (title, label, icon, choose, checked) => {
      const focus = this.rowItems[count++];
      const control = roomControl(t(title), label, icon, choose, checked, focus, colors)
        .when(icon === "move", el => el.child(svg("shipped/icons/chevron-right.svg").w(20).h(20)));
      if (icon === "move") items.push(this.moveMenu(control, focus, room, currentSection, prefs, t, run));
      else if (anchor.move) items.push(div().id("entry-" + title).on_hover((over, cx) => {
        if (over) { anchor.move = null; focus.focus(); cx.notify(); }
      }).child(control.w_full()));
      else items.push(control);
    };
    const run = (command, moved = false) => cx => this.run(cx, async task => {
      await command(task);
      if (moved) this.confirmSection(task, "Chat moved", group);
      if (this.contextRoom === id) this.closeRowMenu(task, anchor, false);
    });
    if (!guest) {
      roomFlags(room, unread, add, run, t);
      if (!direct || showSections) separator();
    }
    if (!guest && !direct && canInvite) add("Invite", "Invite to " + name, "invite-person", cx => {
      this.invite = new InviteForm(id); this.inviteOrigin = selectedRoom(); this.inviteSpace = group;
      this.closeRowMenu(cx, anchor, false);
    });
    if (!direct) add("Copy room link", "Copy link to " + name, "permalink",
      run(async cx => cx.write_to_clipboard(await roomLink(id))));
    if (!guest && showSections) add("Move to", "Move " + name + " to section", "move");
    if (!guest && currentSection) add("Remove from section", "Remove " + name + " from " + currentSection.name, "minus",
      run(() => moveRoomToSection(id, "chats"), true));
    if (anchor.context) {
      if (!guest) add("Notifications", "Notifications for " + name, "notifications", cx => this.roomMenu(id, true, cx, anchor));
      if (!invited) add("Room settings", "Settings for " + name, "settings", run(() => openRoomSettings(id)));
      if (!invited && developerMode) add("Developer tools", "Developer tools for " + name, "format-code", run(() => openRoomSettings(id, "developer")));
    }
    if (count) separator();
    add("Leave room", "Leave " + name, "leave", cx => {
      this.closeRowMenu(cx, anchor, false);
      if (invited) {
        this.membershipReview = room;
        showRoomListPage({invitation:id});
      } else openRoomSettings(id, "leave");
    });
    if (anchor.context) add("Close", "Close menu for " + name, null, cx => this.closeRowMenu(cx, anchor, false));
    return this.rowPopup(this.rowChoices(count, prefs).min_w(204).children(items), colors);
  }
  notifications(room, prefs, t) {
    const {colors} = prefs;
    const anchor = this.rowAnchor;
    const choices = this.rowChoices(anchor.context ? 5 : 4, prefs)
      .children(notificationChoices(room.id, this.rowItems, colors, t, (cx, apply) => this.run(cx, async task => {
        await apply();
        if (this.contextRoom === room.id) this.closeRowMenu(task, anchor, this.rowItems.some(handle => handle.is_focused()));
      })));
    if (anchor.context) choices.child(Button.new("back").accessibility_label("Back to room menu")
      .track_focus(this.rowItems[4]).min_h(40).px(8).rounded(6).cursor_pointer()
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => this.roomMenu(room.id, false, cx, anchor)).child(t("Back")));
    return this.rowPopup(choices.min_w(229), colors);
  }
  newSection(room) {
    this.sectionName.set_value("");
    this.sectionForm = {space:selectedSpace(), room};
    this.sectionName.focus();
  }
  confirmSection(cx, message, space) {
    if (!this.showSections || selectedSpace() !== space) return;
    this.confirmationTimer?.cancel();
    this.confirmation = {message, space};
    this.confirmationTimer = cx.timer.after(15000, cx => {
      this.confirmation = null;
      cx.notify();
    });
  }
  dragKeys(el, drag, destinations, drop) {
    const step = (delta, cx) => {
      const current = destinations.findIndex(s => s.id === drag.target);
      const next = destinations[current + delta];
      if (!next) return;
      drag.target = next.id;
      cx.notify();
    };
    const finish = (commit, cx) => {
      this.keyboardDrag = null;
      const target = destinations.find(s => s.id === drag.target);
      this.focusedRow = commit && !drag.heading && this.collapsed.has(target.key) ? drag.target : drag.source;
      this.roomFocus.focus();
      if (commit && drag.target !== drag.source) drop(drag.source, drag.target, cx);
      cx.notify();
    };
    return el.key_context("ChatrixRoomDrag").track_focus(this.dragFocus).tab_stop(false)
      .on_action("drag-up", (_, cx) => step(-1, cx))
      .on_action("drag-down", (_, cx) => step(1, cx))
      .on_action("drag-space", (_, cx) => finish(true, cx))
      .on_action("drag-escape", (_, cx) => finish(false, cx));
  }
  listToast({colors, fontDelta}, t, unread) {
    const message = this.confirmation?.message;
    const label = t(message || "Unread messages");
    const dismiss = t("Dismiss room list notification");
    const pill = message ? h_flex().id("section-confirmation").pl(16).pr(8)
      .on_click((_, cx) => cx.stop_propagation())
      .child(div().min_w(0).role("status").accessibility_label(label).child(label))
      .child(Button.new("dismiss-section-confirmation").accessibility_label(dismiss).tooltip(t("Close"))
        .w(24).h(24).flex_none().items_center().justify_center().rounded(12).cursor_pointer().text_size(20)
        .focus(b => b.border(2).border_color(colors.accent)).hover(b => b.opacity(0.7))
        .on_click((_, cx) => {
          cx.stop_propagation();
          this.confirmationTimer.cancel();
          this.confirmation = null;
          cx.notify();
        }).child("×"))
      : Button.new("unread-below").accessibility_label(label).cursor_pointer().pl(16).pr(24)
        .focus(b => b.border(2).border_color(colors.accent)).hover(b => b.opacity(0.9))
        .on_click((_, cx) => {
          cx.stop_propagation();
          this.revealRoom = null;
          this.scrollTarget = {id:unread.id, center:true};
          cx.notify();
        })
        .child(svg("shipped/icons/arrow-down.svg").w(20).h(20).flex_none())
        .child(div().min_w(0).text_center().child(label));
    return h_flex().absolute().bottom(16).left(12).right(12).justify_center()
      .child(pill.min_h(36).max_w_full().gap(8).rounded(18).items_center().bg(colors.activityDot)
        .text_color(colors.panel).text_size(13 + fontDelta).font_medium()
        .on_mouse_down("right", (_, cx) => cx.stop_propagation()));
  }
  saveSection(cx) {
    const form = this.sectionForm, name = this.sectionName.value();
    if (!form || (!form.remove && !name.trim())) return;
    this.run(cx, async task => {
      if (form.remove) await removeRoomListSection(form.tag);
      else if (form.tag) await renameRoomListSection(form.tag, name);
      else if (form.room) {
        // Keep the new tag if the move fails so retrying won't create a second section.
        form.created ??= await createRoomListSection(name, form.space);
        await moveRoomToSection(form.room.id, form.created);
        if (this.contextRoom === form.room.id) this.contextRoom = null;
        this.confirmSection(task, "Chat moved", form.space);
      } else {
        const tag = await createRoomListSection(name, form.space);
        if (this.sectionForm === form) this.scrollTarget = {id:"section:" + tag};
        this.confirmSection(task, "Section created", form.space);
      }
      if (this.sectionForm === form) this.sectionForm = null;
    });
  }
  primaryFilters({colors, fontDelta, font, language, showSections}, t) {
    const names = ["Unreads", "People", "Rooms", ...(!showSections ? ["Favourites"] : []),
      "Mentions", "Invites", ...(!showSections ? ["Low priority"] : [])];
    // Measure the translated controls once per font. Hidden filters stay out of
    // the tab order, but their widths still count when the divider moves.
    const style = `${language}:${font}:${fontDelta}`;
    if (this.filterStyle !== style) {
      this.filterStyle = style;
      this.filterWidths = new Map();
    }
    const widths = this.filterWidths;
    const count = available => {
      let used = 0;
      for (const [i, name] of names.entries()) {
        used += widths.get(name) + (i ? 8 : 0);
        if (used > available) return Math.max(1, i);
      }
      return names.length;
    };
    const available = this.filterWidth ?? Infinity;
    const overflow = names.every(name => widths.has(name)) && count(available) < names.length;
    const expanded = overflow && this.filtersExpanded;
    if (overflow && !expanded) {
      const room = available - 28 - 12;
      const active = names.indexOf(this.filter);
      if (active >= count(room)) names.unshift(...names.splice(active, 1));
      names.length = count(room);
    }
    const label = t(expanded ? "Collapse filter list" : "Expand filter list");
    const height = Math.max(30, 18 + 1.5 * fontDelta);
    return h_flex().id("primary-filters").mr(4).pb(20).gap(12).flex_none()
      .on_size_change(({width}, cx) => {
        if (width > 0 && width !== this.filterWidth) { this.filterWidth = width; cx.notify(); }
      })
      .child(h_flex().flex_1().min_w(0).flex_wrap().gap(8).children(names.map(name => {
        const selected = this.filter === name;
        return div().id(`measure-${style}-${name}`).flex_none().max_w_full()
          .on_size_change(({width}, cx) => {
            if (width > 0 && widths.get(name) !== width) { widths.set(name, width); cx.notify(); }
          })
          .child(Toggle.new(name).pressed(selected).accessibility_label(t("Filter by") + " " + t(name))
            .h(height).px(8).rounded(height / 2).border(1).border_color(selected ? colors.activityDot : colors.border)
            .bg(selected ? colors.activityDot : colors.panel).text_color(selected ? colors.panel : colors.listText)
            .text_size(13 + fontDelta).items_center().cursor_pointer()
            .when(!selected, el => el.hover(b => b.bg(colors.field)))
            .focus(el => el.border_color(selected ? colors.accent : colors.listText))
            .on_change((pressed, cx) => { this.filter = pressed ? name : ""; cx.notify(); })
            .child(div().truncate().child(t(name))));
      })))
      .when(overflow, el => el.child(Button.new("toggle-filters").accessibility_label(label).tooltip(label)
        .w(28).h(28).flex_none().items_center().justify_center().rounded(14).cursor_pointer()
        .bg(colors.field).text_color(colors.listMuted).hover(b => b.bg(colors.selected))
        .focus(b => b.border(1).border_color(colors.accent))
        .on_click((_, cx) => { this.filtersExpanded = !expanded; cx.notify(); })
        .child(svg(`shipped/icons/chevron-${expanded ? "up" : "down"}.svg`).w(18).h(18))));
  }
  headerButton(id, label, icon, colors, action) {
    return Button.new(id).accessibility_label(label).tooltip(label)
      .w(28).h(28).rounded(14).cursor_pointer().items_center().justify_center().text_color(colors.listMuted)
      .hover(el => el.bg(colors.field)).focus(el => el.border(1).border_color(colors.accent))
      .on_click(action).child(svg(`shipped/icons/${icon}.svg`).w(20).h(20));
  }
  sectionsAnnouncement({colors, fontDelta}, t) {
    const {width, height} = window.viewport_size();
    // Reserve the default rail and list gutters. The popup also clamps to the
    // window edges if a personal layout places the room list elsewhere.
    const listEnd = (spaceRailExpanded() ? 182 : 68) + (this.filterWidth ?? 343) + 29;
    const beside = width - listEnd >= 368 + 8;
    const title = t("Introducing Sections");
    const description = t("Group your chats into sections to keep conversations organised and easy to navigate.");
    const trigger = this.headerButton("compose", t("New conversation"), "add", colors, () => this.announcementFocus.focus());
    const card = h_flex().w(Math.min(368, width - 24)).px(24).py(20).gap(24).items_center()
      .rounded(12).bg(colors.text).text_color(colors.background).shadow_lg()
      .child(v_flex().id("sections-intro").role("status").accessibility_label(`${title}. ${description}`)
        .flex_1().min_w(0).max_h(Math.max(100, height - 80)).overflow_y_scrollbar()
        .child(div().text_size(18 + fontDelta).line_height(`${24 + fontDelta}px`).font_semibold().child(title))
        .child(div().text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`).child(description))
        .when(!!this.announcementError, el => el.child(this.announcementError)))
      .child(Button.new("dismiss-sections").accessibility_label(t("Dismiss sections announcement"))
        .track_focus(this.announcementFocus).flex_none().min_w(62).min_h(36).px(12).items_center().justify_center()
        .rounded(20).bg(colors.background).text_color(colors.text).text_size(15 + fontDelta).font_semibold()
        .border(2).border_color(colors.text).focus(el => el.border_color(colors.accent))
        .hover(el => el.bg(colors.field)).cursor_pointer().disabled(!!this.dismissing)
        .on_click((_, cx) => {
          if (this.dismissing) return;
          this.dismissing = true; this.announcementError = ""; cx.notify();
          cx.spawn(async cx => {
            try { await dismissSectionsAnnouncement(); }
            catch (error) { this.announcementError = String(error); }
            this.dismissing = false; cx.notify();
          });
        }).child(t("Ok")));
    return Popup.new("sections-announcement", trigger).anchor(beside ? "left_center" : "top_right")
      .content(beside ? h_flex().pl(4).items_center().text_color(colors.text)
        .child(svg("shipped/icons/announcement-pointer.svg").w(12).h(20)).child(card) : div().pt(4).child(card));
  }
  menuKey(event, cx, handles, count) {
    if (!["up", "down", "home", "end"].includes(event.key)) return;
    if (event.modifiers.alt || event.modifiers.control || event.modifiers.platform) return;
    const current = handles.findIndex(handle => handle.is_focused());
    const next = event.key === "home" ? 0 : event.key === "end" ? count - 1
      : (current + (event.key === "up" ? count - 1 : 1)) % count;
    handles[next].focus(); cx.stop_propagation();
    return next;
  }
  menuItems(items, handles, colors, t, choose) {
    return v_flex().w(230).p(8).rounded(8).bg(colors.field).text_color(colors.listText)
      .on_key_down((event, cx) => this.menuKey(event, cx, handles, items.length))
      .children(items.map(([label, icon, action, accessible], i) => Button.new(icon).accessibility_label(accessible || t(label))
        .track_focus(handles[i]).p(8).gap(8).items_center().justify_start().rounded(6).cursor_pointer()
        .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
        .on_click((_, cx) => choose(action, cx)).child(svg(`shipped/icons/${icon}.svg`).w(20).h(20)).child(t(label))));
  }
  spaceTitle(space, {colors, fontDelta}, t) {
    const items = [["Space home", "home", () => showRoomListPage({spaceContents:space.id})]];
    const publicSpace = space.access.join === "public";
    if (publicSpace || space.canInvite) items.push(["Invite", "invite-person", cx => {
      if (!publicSpace) return showRoomListPage({inviteTo:space.id});
      cx.spawn(async cx => {
        try { await openRoomShare(space.id); }
        catch (error) {
          if (selectedSpace() === space.id) {
            this.spaceError = String(error); this.spaceMenu = space.id; cx.notify();
          }
        }
      });
    }, t("Invite to {space}", {space:space.name})]);
    items.push(["Preferences", "preferences", () => showRoomListPage({spacePreferences:space.id}), t("Space preferences")]);
    if (space.canOpenSpaceSettings) items.push(["Space settings", "settings", () => openRoomSettings(space.id)]);
    const open = this.spaceMenu === space.id;
    const toggle = (show, cx) => { this.spaceMenu = show ? space.id : null; this.spaceError = ""; cx.notify(); };
    return h_flex().flex_1().min_w(0).items_center().gap(4)
      .child(div().min_w(0).truncate().font_semibold().text_size(20 + fontDelta).child(space.name))
      .child(Popover.new("space-menu-" + space.id).open(open).track_focus(this.spaceItems[0])
        .on_open_change(toggle)
        .trigger(this.headerButton("space-title", t("Open space menu"), "chevron-down", colors, (event, cx) => {
          if (event.source !== "mouse") toggle(!open, cx);
        }).w(24).h(24).flex_none())
        .content(this.menuItems(items, this.spaceItems, colors, t, (action, cx) => {
          this.notice = ""; toggle(false, cx); action(cx);
        }).when(!!this.spaceError, el => el.child(this.spaceError))));
  }
  conversationActions(space) {
    const open = page => isGuest() ? openSettings("register") : showRoomListPage(page);
    const items = [["Start chat", "chat", () => open("startChat")]];
    if (!space || space.canManageChildren) items.push(["New room", "room",
      () => open(space ? {createRoomIn:space.id} : "createRoom")]);
    return items;
  }
  loadingList(colors, t) {
    // Element repeats a pair of rows with alternating word lengths every 96 px.
    const shape = (w, h) => div().w(w).h(h).rounded(h / 2).flex_none().bg(colors.eventCard);
    return v_flex().id("loading-rooms").role("status").accessibility_label(t("Loading rooms…"))
      .flex_1().min_h(0).mx(-12).mb(-12).overflow_hidden()
      .on_size_change(({height}, cx) => {
        const rows = Math.ceil(height / 48);
        if (rows !== this.loadingRows) { this.loadingRows = rows; cx.notify(); }
      })
      .children(Array.from({length:this.loadingRows || 1}, (_, i) =>
        h_flex().h(48).flex_none().pl(12).items_center().gap(13)
          .child(shape(32, 32))
          .child(h_flex().gap(7).mt(4).flex_none().child(shape(i % 2 ? 56 : 105, 7)).child(shape(87, 7)))));
  }
  emptyList(space, text, {colors, fontDelta}, t) {
    const actions = this.conversationActions(space);
    const filter = this.filter;
    let title = "No chats yet", detail = "Get started by messaging someone or by creating a room";
    let clear;
    if (text) {
      title = "No matching rooms";
      detail = "";
    } else if (filter === "People" || filter === "Rooms") {
      title = filter === "People" ? "You don’t have direct chats with anyone yet" : "You’re not in any room yet";
      detail = "You can deselect filters in order to see your other chats";
    } else if (filter === "Unreads" || filter === "Invites" || filter === "Mentions") {
      title = filter === "Unreads" ? "Congrats! You don’t have any unread messages"
        : filter === "Invites" ? "You don't have any unread invites" : "You don't have any unread mentions";
      detail = "";
      clear = t(filter === "Unreads" ? "Show all chats" : "See all activity");
    } else if (!filter && actions.length === 1) detail = "Get started by messaging someone";
    const button = (label, icon, action) => Button.new("empty-" + label).accessibility_label(label)
      .w_full().min_h(icon ? 40 : 48).px(8).rounded(20).items_center().justify_center().gap(6).cursor_pointer()
      .text_size(15 + fontDelta).font_semibold().hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .when(!!icon, el => el.border(1).border_color(colors.border)
        .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20).flex_none()))
      .on_click((_, cx) => action(cx)).child(div().min_w(0).text_center().when(!icon, el => el.underline()).child(label));
    return v_flex().id("empty-rooms").flex_1().min_h(0).mx(-12).items_center().overflow_y_scrollbar()
      .child(v_flex().w("66%").pt("33%").flex_none().gap(8)
        .child(div().role("status").accessibility_label(t(title)).text_center().font_semibold().text_size(17 + fontDelta)
          .line_height(`${Math.round(26 * (17 + fontDelta) / 17)}px`).child(t(title)))
        .when(!!detail, el => el.child(div().text_center().text_color(colors.listMuted).text_size(13 + fontDelta).child(t(detail))))
        .when(!!clear, el => el.child(button(clear, null, cx => { this.filter = ""; cx.notify(); })))
        .when(!text && !filter, el => el.child(v_flex().mt(16).gap(16)
          .children(actions.map(([label, icon, open]) => button(t(label), icon, open))))));
  }
  composeMenu(space, prefs, t, announce) {
    const {colors, showSections} = prefs;
    const items = this.conversationActions(space);
    if (showSections && !isGuest()) items.push(["New section", "section", () => this.newSection(null)]);
    if (items.length === 1) return this.headerButton("start", t("Start chat"), "chat", colors, items[0][2]);
    if (announce) return this.sectionsAnnouncement(prefs, t);
    return Popover.new("compose-menu").open(!!this.composeOpen).track_focus(this.composeItems[0])
      .on_open_change((open, cx) => { this.composeOpen = open; cx.notify(); })
      .trigger(this.headerButton("compose", t("New conversation"), "add", colors, (event, cx) => {
        if (event.source !== "mouse") { this.composeOpen = !this.composeOpen; cx.notify(); }
      }))
      .content(this.menuItems(items, this.composeItems, colors, t, (action, cx) => {
        this.composeOpen = false; this.notice = ""; cx.notify();
        action();
      }).w(210));
  }
  sectionToggle(sections, colors, t) {
    const collapsed = sections.every(section => this.collapsed.has(section.key));
    const label = t(collapsed ? "Expand all sections" : "Collapse all sections");
    return this.headerButton("toggle-sections", label, collapsed ? "expand-all" : "collapse-all", colors, (_, cx) => {
      for (const section of sections) {
        if (collapsed) this.collapsed.delete(section.key);
        else this.collapsed.add(section.key);
      }
      cx.notify();
    });
  }
  roomOptions({colors, messagePreviews:previews, roomListSort:sort, showSections, deviceCustomSections}, sections, t, directory) {
    const previewLabel = "Show message previews: " + (previews ? "on" : "off");
    const invites = otherRooms().filter(r => r.membership === "invited").length;
    const option = (id, title, active, action, suffix = "") => Button.new(id).accessibility_label(title)
      .justify_start().rounded(4).p(4).hover(el => el.bg(colors.selected)).cursor_pointer()
      .disabled(!!this.busy).on_click((_, cx) => this.run(cx, async () => {
        await action();
        this.optionsOpen = false;
      })).child((active ? "✓ " : "") + title + suffix);
    return Popover.new("room-options").open(!!this.optionsOpen)
      .on_open_change((open, cx) => { this.optionsOpen = open; cx.notify(); })
      .trigger(this.headerButton("options", t("Room Options"), "more", colors, (event, cx) => {
        if (event.source !== "mouse") { this.optionsOpen = !this.optionsOpen; cx.notify(); }
      }))
      .content(v_flex().w(260).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.listText)
        .child(div().font_semibold().child("Sort"))
        .children([["Recency", "Latest activity"], ["Unread", "Unread first"], ["Alphabetic", "A-Z"]].map(
          ([order, title]) => option(order, title, sort === order, () => setRoomListSort(order))))
        .child(div().font_semibold().child("Appearance"))
        .child(option("toggle-previews", previewLabel, previews, () => setRoomListMessagePreviews(!previews)))
        .child(option("filter-rooms", t("Filter rooms"), this.filterOpen, () => {
          this.filterOpen = true;
          this.find.focus();
        }))
        .child(option("directory", t("Manage rooms and invitations"), false, directory, invites ? ` (${invites})` : ""))
        .when(showSections && deviceCustomSections, el => el.child(div().child("Section edits stay on this device. Room moves sync.")))
        .when(sections.filter(section => section.custom || section.tag === "chats").length > 1, el => el.child(option("reorder-sections", "Reorder sections", false, () => {
          this.reordering = {space:selectedSpace()};
        })))
        .when(!!this.notice, el => el.child(this.notice)));
  }
  search(cx, more) {
    const query = this.query.value().trim();
    if (!more && /^(matrix:|https:\/\/matrix\.to\/)/i.test(query)) {
      return this.openLink(cx);
    }
    this.run(cx, () => this.loadDirectory(more));
  }
  async loadDirectory(more) {
    const query = this.query.value().trim(), previous = more ? this.page : null;
    const {selected, home} = directoryServers();
    const instance = selected === home ? this.network?.id ?? "" : "";
    if (!more) this.page = null;
    const page = await searchRooms(query, previous?.next ?? "", instance, selected);
    if (query !== this.query.value().trim() || selected !== directoryServers().selected) return;
    if (previous) page.rooms = previous.rooms.concat(page.rooms);
    this.page = {...page, server:selected};
  }
  chooseDirectory(cx, server, network, add = false) {
    this.run(cx, async () => {
      if (add) await editDirectoryServer(server, true);
      await selectDirectoryServer(server);
      this.page = null; this.network = network; this.networkOptions = null;
      this.serverAddress.set_value("");
      await this.loadDirectory(false);
    });
  }
  openLink(cx) {
    const link = this.query.value().trim();
    this.run(cx, async () => {
      await openMatrixLink(link);
      if (this.query.value().trim() === link) this.query.set_value("");
    });
  }
  join(cx, id, via = "") {
    this.run(cx, async () => { await joinRoom(id, via); showRoomListPage("rooms"); });
  }
  loadLinkedPreview(cx, room) {
    this.previewBusy = true; this.previewError = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        const preview = await previewLinkedRoom(room);
        if (this.previewTarget === room) this.linkedPreview = preview;
      } catch (e) {
        if (this.previewTarget === room) this.previewError = String(e.message || e);
      }
      if (this.previewTarget === room) { this.previewBusy = false; cx.notify(); }
    });
  }
  directoryPicker(servers, button, colors) {
    const active = servers.selected === servers.home ? this.network?.name || "Matrix" : servers.selected;
    const select = (server, network = null) => cx => this.chooseDirectory(cx, server, network);
    const remove = server => cx => this.run(cx, async () => {
      await editDirectoryServer(server, false);
      if (server === servers.selected) {
        this.network = null;
        await this.loadDirectory(false);
      }
    });
    const toggle = cx => {
      if (this.networkOptions) {
        this.networkOptions = null;
        cx.notify();
      } else {
        this.run(cx, async () => {
          // The server picker still works if the homeserver doesn't offer protocol discovery.
          this.networkOptions = [];
          this.networkOptions = await directoryNetworks();
        });
      }
    };
    const picker = v_flex().gap(4).child(button("network", "Network: " + active, toggle));
    if (!this.networkOptions) return picker;
    picker.child(div().child(servers.home))
      .child(button("home-directory", "Search Matrix", select(servers.home)))
      .children(this.networkOptions.map(network =>
        button("bridge-" + network.id, "Search " + network.name, select(servers.home, network))));
    for (const server of [...servers.configured, ...servers.personal]) {
      const line = h_flex().gap(4).child(button("server-" + server, "Search " + server, select(server)));
      if (!isGuest() && servers.personal.includes(server)) line.child(button("remove-" + server, "Remove " + server, remove(server)));
      picker.child(line);
    }
    if (isGuest()) return picker;
    return picker.child(Input.new(this.serverAddress).w_full().h(36).p(5).bg(colors.field))
      .child(button("add-server", "Add directory server", cx => this.chooseDirectory(cx, this.serverAddress.value().trim(), null, true)));
  }
  directory(root, colors, invitation) {
    const button = (id, title, act) => Button.new(id).accessibility_label(title).justify_start().p(5).rounded(5).bg(colors.field)
      .hover(el => el.bg(colors.selected)).cursor_pointer().on_click((_, cx) => act(cx)).child(title);
    const value = () => this.query.value().trim();
    const other = otherRooms();
    const status = text => div().role("status").accessibility_label(text).child(text);
    const current = rooms().find(r => r.id === selectedRoom());
    const review = this.membershipReview;
    const matches = r => r && r.id === review?.id && r.membership === review.membership
      && r.leaveVersion === review.leaveVersion;
    if (review && ((invitation && invitation !== review.id) || (!matches(current) && !other.some(matches)))) {
      this.membershipReview = null;
    }
    const confirm = (room, label) => {
      const confirming = matches(room);
      return button("remove-" + room.id, confirming ? "Confirm " + label.toLowerCase() : label, cx => {
        if (this.busy) return;
        if (!confirming) { this.membershipReview = room; this.notice = ""; cx.notify(); return; }
        if (this.membershipReview !== review) return;
        this.membershipReview = null;
        this.run(cx, () => review.membership === "left" ? forgetRoom(review.id)
          : leaveRoom(review.id, review.leaveVersion));
      }).disabled(room.membership !== "left" && !room.leaveVersion);
    };
    const entry = r => v_flex().id(r.id).gap(2).child(h_flex().items_center().gap(6)
      .child(avatar(r.avatar, r.name, r.id, 32, r.space)).child(div().child(r.name)))
      .when(r.membership === "invited", d => d.child(button("accept-" + r.id, "Accept", cx => this.join(cx, r.id))))
      .child(confirm(r, r.membership === "left" ? "Forget" : r.membership === "invited" ? "Decline" : "Withdraw request"));
    if (invitation) {
      const room = other.find(r => r.id === invitation && r.membership === "invited");
      return root.gap(8).child(button("back", "Back to rooms", () => showRoomListPage("rooms")))
        .child(div().font_semibold().child("Room invitation"))
        .child(room ? entry(room) : "This invitation is no longer pending.")
        .when(!!this.notice, el => el.child(status(this.notice)));
    }
    const { showNsfwPublicRooms, allowPublicRooms } = presentation();
    if (!allowPublicRooms) this.public = false;
    const policy = roomCreationPolicy()[this.public ? "public" : "private"];
    const encrypted = policy.locked ? policy.enabled : this.encrypted ?? policy.enabled;
    const servers = directoryServers();
    if (this.page && this.page.server !== servers.selected) this.page = null;
    const results = visibleDirectoryRooms(this.page?.rooms ?? [], showNsfwPublicRooms);
    return root.child(v_flex().id("directory-scroll").size_full().overflow_y_scrollbar().gap(6)
      .child(button("back", "Back to rooms", () => showRoomListPage("rooms")))
      .child(Input.new(this.query).w_full().h(36).p(5).bg(colors.field))
      .child(button("search", "Search public rooms", cx => this.search(cx, false)))
      .child(this.directoryPicker(servers, button, colors))
      .child(button("matrix-link", "Open Matrix link", cx => this.openLink(cx)))
      .when(!!this.notice || this.busy, el => el.child(status(this.notice || "Working…").text_size(12)))
      .child(button("join", "Join by ID or alias", cx => this.join(cx, value())))
      .child(button("knock", "Request to join", cx => isGuest() ? openSettings("register") : this.run(cx, async () => {
        await knockRoom(value(), ""); this.notice = "Join requested";
      })))
      .when(!!this.page, el => el.child(div().font_semibold().child(results.length ? "Public rooms" : "No matching rooms"))
        .children(results.map(r => button("found-" + r.id, r.name || r.alias || r.id, cx => {
          if (r.joinRule === "knock" || r.joinRule === "knock_restricted") {
            if (isGuest()) { openSettings("register"); return; }
            this.run(cx, async () => { await knockRoom(r.id, "", servers.selected); this.notice = "Join requested"; });
          } else if (isGuest()) {
            this.run(cx, () => openMatrixLink("https://matrix.to/#/" + encodeURIComponent(r.id)
              + "?via=" + encodeURIComponent(servers.selected)));
          } else this.join(cx, r.id, servers.selected);
        })))
        .when(!!this.page.next, d => d.child(button("more", "More results", cx => this.search(cx, true)))))
      .child(div().font_semibold().child("Create room"))
      .child(allowPublicRooms ? button("visibility", this.public ? "Public and listed" : "Private", cx => {
        this.public = !this.public; this.encrypted = null; cx.notify();
      }) : div().child("Private"))
      .child(policy.locked ? div().child(encrypted ? "Encryption required by server" : "Encryption disabled by server")
        : button("encryption", encrypted ? "Encryption: on" : "Encryption: off", cx => { this.encrypted = !encrypted; cx.notify(); }))
      .child(button("create", "Create with this name", cx => isGuest() ? openSettings("register") : this.run(cx, async () => {
        await createRoom(value(), !!this.public, encrypted); showRoomListPage("rooms");
      })))
      .when(other.length > 0, el => el.child(div().font_semibold().child("Invitations and past rooms"))
        .children(other.map(entry)))
      .when(!!current, el => el.child(div().font_semibold().child("Current room"))
        .child(div().child(current.name)).child(confirm(current, "Leave room"))));
  }
  spaceContents(root, space, joined, colors) {
    const button = (id, title, act) => Button.new(id).accessibility_label(title).justify_start()
      .px(6).py(4).rounded(5).bg(colors.field).cursor_pointer().focus(el => el.border(2).border_color(colors.accent))
      .on_click((_, cx) => { if (!this.busy) act(cx); }).child(title);
    const names = new Map(joined.map(r => [r.id, r.name]));
    const edit = (id, cx) => {
      const link = space.childLinks[id];
      this.childEvent = link?.eventId || "";
      this.child = id; this.suggested = !!link?.suggested; this.order.set_value(link?.order || "");
      this.confirm = null; this.notice = ""; cx.notify();
    };
    const link = space.childLinks[this.child];
    if (this.child && (!space.canManageChildren || (link?.eventId || "") !== this.childEvent ||
        (!link && !names.has(this.child)))) {
      this.child = null;
      this.confirm = null;
      if (!this.busy && !this.notice) this.notice = "Space contents or permissions changed. Select the room again.";
    }
    const query = this.childSearch.value().toLowerCase().trim();
    const available = joined.filter(r => r.id !== space.id && !space.childLinks[r.id] &&
      (!query || r.name.toLowerCase().includes(query) || r.id.includes(query)));
    const title = id => names.get(id) || id;
    const save = (cx, remove) => {
      const child = this.child;
      const expected = this.childEvent;
      this.run(cx, async () => {
        try {
          if (remove) await removeSpaceChild(space.id, child, expected);
          else await setSpaceChild(space.id, child, this.suggested, this.order.value(), expected);
          this.child = null;
        } finally {
          this.confirm = null;
        }
      });
    };
    return root.child(v_flex().id("space-contents").size_full().overflow_y_scrollbar().gap(6)
      .child(button("back", "Back to rooms", () => showRoomListPage("rooms")))
      .child(div().font_semibold().child(space.name + " contents"))
      .when(!this.child && space.canOpenSpaceSettings, el => el.child(button("space-settings", "Space settings", () => openRoomSettings(space.id))))
      .when(!!this.child && space.canManageChildren, el => el.child(div().child(title(this.child)))
        .child(button("suggested", this.suggested ? "Suggested: on" : "Suggested: off", cx => { this.suggested = !this.suggested; cx.notify(); }))
        .child(Input.new(this.order).h(34).px(6).bg(colors.field))
        .child(button("save-child", link ? "Save changes" : "Add to space", cx => save(cx, false)))
        .when(!!link, d => d.child(button("unlink", this.confirm ? "Confirm removal" : "Remove from space", cx => {
          if (this.confirm) save(cx, true); else { this.confirm = true; cx.notify(); }
        })))
        .child(button("cancel", "Cancel", cx => { this.child = null; this.notice = ""; cx.notify(); })))
      .when(!this.child || !space.canManageChildren, el => el.child(div().child("Rooms and subspaces"))
        .when(!space.children.length, d => d.child("No rooms in this space"))
        .children(space.children.map(id => {
          const text = title(id) + (space.childLinks[id].suggested ? " · Suggested" : "");
          return button(id, text, cx => space.canManageChildren ? edit(id, cx)
            : this.run(cx, () => openMatrixLink("https://matrix.to/#/" + id)));
        }))
        .when(space.canManageChildren, d => d.child(div().child("Add a room or subspace"))
          .child(Input.new(this.childSearch).h(34).px(6).bg(colors.field))
          .children(available.map(r => button(r.id, title(r.id), cx => edit(r.id, cx))))))
      .when(!this.child && space.canInvite, el => el.child(Input.new(this.invitee).h(34).px(6).bg(colors.field))
        .child(button("invite-space", "Invite to space", cx => this.run(cx, async () => {
          await invitePerson(this.invitee.value().trim(), space.id);
          this.invitee.set_value(""); this.notice = "Invitation sent";
        }))))
      .when(!!this.notice || this.busy, el => el.child(div().role("status")
        .accessibility_label(this.notice || "Saving…").child(this.notice || "Saving…"))));
  }
  render(cx) {
    const joined = rooms();
    const prefs = presentation();
    const { colors, fontDelta, messagePreviews, showRoomActivity, roomListSort, showSections, language, shortcutModifier } = prefs;
    const t = translator(language);
    if (showSections !== this.showSections) {
      this.filter = "";
      this.collapsed.clear();
      this.showSections = showSections;
    }
    const group = selectedSpace(), space = joined.find(r => r.id === group);
    if (!showSections || this.confirmation?.space !== group) this.confirmation = null;
    const { roomsReady, allRoomsInHome, home, orphans, videoRooms, videoRoomsAvailable, sectionsAnnouncementSeen, chatDialogOpen, spaceSelectionRevision } = sidebar();
    const status = connection();
    const spaces = new Map(joined.filter(r => r.space).map(s => [s.id, s]));
    const parents = new Set([...spaces.values()].flatMap(s => s.children));
    const descendants = descendantsOf(space, spaces);
    const partners = new Set();
    if (space?.spacePeople.enabled) {
      for (const id of [space.id, ...descendants]) {
        for (const user of spaces.get(id)?.spacePeople.dmPartners || []) partners.add(user);
      }
    }
    const inSpace = r => {
      if (group === "home-space") return allRoomsInHome || r.membership === "invited" || r.direct || !parents.has(r.id);
      if (group === "orphans-space") return !r.direct && !parents.has(r.id);
      if (group === "video-rooms-space") return r.callRoom;
      return !space || descendants.has(r.id) || partners.has(r.dmPartner);
    };
    const text = this.find.value().trim().toLowerCase();
    const unread = r => r.membership === "invited" || r.markedUnread || r.unread > 0 || r.notificationCount > 0 || r.mentions > 0;
    const failures = new Set(failedSendRooms());
    const showUnread = r => failures.has(r.id) || (!r.muted &&
      (r.markedUnread || r.notificationCount > 0 || r.mentions > 0 || (showRoomActivity && r.unread > 0)));
    const matches = r => {
      switch (this.filter) {
        case "Unreads": return r.markedUnread || hasBadge(r);
        case "People": return r.direct;
        case "Rooms": return !r.direct;
        case "Mentions": return !r.muted && !failures.has(r.id) && r.mentions > 0;
        case "Favourites": return r.favourite;
        case "Low priority": return r.lowPriority;
        default: return true;
      }
    };
    const inviteMatches = r => !text || r.name.toLowerCase().includes(text) || r.id.toLowerCase().includes(text);
    const invitations = otherRooms().filter(r => r.membership === "invited" && inSpace(r));
    const invitedIds = new Set(invitations.map(r => r.id));
    const hasBadge = r => failures.has(r.id) || invitedIds.has(r.id) ||
      (!r.muted && (r.mentions > 0 || r.notificationCount > 0));
    const viewingInvites = this.filter === "Invites";
    const sorted = viewingInvites ? invitations.filter(inviteMatches) :
      joined.filter(r => inSpace(r) && matches(r) && matchesChat(r, text));
    if (!viewingInvites) sorted.push(...invitations.filter(r => inviteMatches(r) &&
      (!this.filter || this.filter === "Unreads" || matches(r))));
    sorted.sort((a, b) => {
      if (roomListSort !== "Alphabetic") {
        const rank = roomRank(a, roomListSort, showRoomActivity, failures) - roomRank(b, roomListSort, showRoomActivity, failures);
        const recency = (b.timestamp || 0) - (a.timestamp || 0);
        if (rank || recency) return rank || recency;
      }
      return a.name.toLowerCase().localeCompare(b.name.toLowerCase()) || a.id.localeCompare(b.id);
    });
    // Keep the open room in its slot within the section, even when reading
    // or sending a message changes its sort key. Other rooms stay sorted.
    const selected = selectedRoom();
    const previous = this.activePosition;
    this.activePosition = null;
    const keepActivePosition = (items, tag) => {
      const index = items.findIndex(room => room.id === selected);
      if (index < 0) return;
      if (previous?.room === selected && previous.group === group && previous.tag === tag &&
          previous.index < items.length && previous.index !== index) {
        items.splice(previous.index, 0, ...items.splice(index, 1));
        this.activePosition = previous;
      } else {
        this.activePosition = {room:selected, group, tag, index};
      }
    };
    const sections = [];
    const roomSections = new Map();
    let visible = sorted;
    if (showSections) {
      const definitions = roomListSections();
      const buckets = new Map(definitions.map(section => [section.tag, []]));
      for (const room of sorted) {
        const custom = room.sectionTags?.find(tag => buckets.has(tag));
        const tag = room.favourite ? "m.favourite" : room.lowPriority ? "m.lowpriority" : custom || "chats";
        buckets.get(tag).push(room);
      }
      const knownSpace = id => spaces.has(id) || (id === "home-space" && home) || (id === "orphans-space" && orphans)
        || (id === "video-rooms-space" && videoRooms && videoRoomsAvailable);
      for (const {tag, name, spaceId} of definitions) {
        const items = buckets.get(tag);
        keepActivePosition(items, tag);
        const origin = knownSpace(spaceId) ? spaceId : "home-space";
        if (!items.length && (!spaceId || this.filter || text || origin !== (group || "home-space"))) continue;
        const failed = items.some(r => failures.has(r.id));
        const joined = items.filter(r => !invitedIds.has(r.id) && !r.muted && !failures.has(r.id));
        const invited = items.some(r => invitedIds.has(r.id));
        sections.push({id:"section:" + tag, key:group + "/" + tag, tag, title:name, custom:spaceId !== null,
          unread:failed || invited || joined.some(showUnread), hasBadge:items.some(hasBadge),
          failed, invited, mentioned:joined.some(r => r.mentions > 0),
          count:joined.reduce((sum, r) => sum + Math.max(r.notificationCount, r.mentions, Number(r.markedUnread)), 0)});
      }
      if (sections.length === 1 && sections[0].tag === "chats") {
        sections.length = 0;
        visible = buckets.get("chats");
      }
      if (sections.length) {
        visible = [];
        for (const header of sections) {
          visible.push(header);
          if (this.collapsed.has(header.key)) continue;
          for (const room of buckets.get(header.tag)) {
            visible.push(room);
            roomSections.set(room.id, header.tag);
          }
        }
      }
    } else keepActivePosition(sorted, "chats");
    const root = v_flex().id("room-list").relative().size_full().bg(colors.panel).text_color(colors.listText)
      .border_r(1).border_color(colors.border).text_size(16 + fontDelta).p(12);
    const chip = (label, selected, act, control) => (control ? Button.new(label).accessibility_label(control) : div().id(label)).px(7).py(3).rounded(10)
      .text_size(12 + fontDelta).border(1).border_color(colors.border).bg(selected ? colors.selected : colors.panel)
       .cursor_pointer().hover(el => el.bg(colors.field)).on_click((_, cx) => act(cx)).child(label);
    const page = roomListPage();
    const reviewing = !!page.invitation || page === "directory";
    if (this.reviewing && !reviewing) this.membershipReview = null;
    this.reviewing = reviewing;
    const id = "room-scroll-" + group + "-" + this.filter;
    if (page !== "rooms" || this.keyboardDrag?.list !== id || !this.dragFocus.is_focused()) this.keyboardDrag = null;
    if (page !== "rooms" || this.pointerDrag?.list !== id) this.pointerDrag = null;
    // A hidden popup misses outside clicks on the rail. A number shortcut
    // from the menu itself can reselect the space without moving focus.
    const anchor = this.rowAnchor;
    let dismiss = false;
    if (anchor && anchor.spaceRevision !== spaceSelectionRevision) {
      anchor.spaceRevision = spaceSelectionRevision;
      dismiss = window.viewport_size().width <= 768 && !accountMenuOpen() && !chatDialogOpen && !this.sectionForm
        && !this.rowItems.some(item => item.is_focused()) && !this.moveItems.some(item => item.is_focused());
    }
    if (anchor && (dismiss || page !== "rooms" || id !== anchor.list || !visible.some(r => r.id === this.contextRoom))) {
      this.rowAnchor = null;
      this.contextRoom = null;
    }
    if (page !== "rooms" || this.spaceMenu !== group) this.spaceMenu = null;
    if (page !== "rooms") this.composeOpen = false;
    const publicName = page.createPublicRoom?.name;
    const standalone = page === "createRoom" || publicName !== undefined;
    if (!standalone && !page.createRoomIn) this.creatingRoomIn = null;
    if (!page.inviteTo) this.inviteOpen = null;
    if (page !== "createSpace" && !page.createSpaceIn) this.spaceFormOpen = null;
    if (page === "startChat") {
      if (!this.directChatOpen) this.directChat.open();
      this.directChatOpen = true;
      return root.overflow_y_scrollbar().child(this.directChat.render(colors, "Back to rooms", () => showRoomListPage("rooms")));
    }
    this.directChatOpen = false;
    if (!page.linkedRoom) this.previewTarget = null;
    if (page.inviteTo) {
      const target = joined.find(room => room.id === page.inviteTo);
      if (!target) return root.child("Room or space unavailable")
        .child(chip("Back", false, () => showRoomListPage("rooms"), "Back to rooms"));
      if (this.routeInvite.roomId !== target.id) {
        this.routeInvite.roomId = target.id;
        this.routeInvite.query.set_value(""); this.routeInvite.results = []; this.routeInvite.notice = "";
      }
      if (this.inviteOpen !== target.id) {
        this.inviteOpen = target.id;
        this.routeInvite.query.focus();
      }
      return root.child(this.routeInvite.render(target, colors, () => showRoomListPage("rooms")));
    }
    if (page.spacePreferences) {
      const target = spaces.get(page.spacePreferences);
      const back = chip("Back", false, () => showRoomListPage("rooms"), "Back to space rooms");
      if (!target) return root.gap(8).child("Space unavailable").child(back);
      const {enabled, inherited} = target.spacePeople;
      return root.gap(8).child(div().font_semibold().child(target.name + " preferences"))
        .child(div().child("Appearance"))
        .child(chip("People: " + (enabled ? "on" : "off"), enabled,
          cx => this.run(cx, () => setSpacePeople(target.id, !enabled)), "Show space members' DMs: " + (enabled ? "on" : "off")))
        .child(div().child("Include direct messages with people in this space and its subspaces."))
        .when(!inherited, el => el.child(chip("Use default", false, cx => this.run(cx, () => setSpacePeople(target.id)), "Use default space People setting")))
        .child(back)
        .when(!!this.notice, el => el.child(this.notice));
    }
    if (this.reordering) {
      const movable = sections.filter(section => section.custom || section.tag === "chats");
      if (showSections && this.reordering.space === group && page === "rooms" && movable.length > 1) {
        const move = (section, neighbour, direction) => Button.new(direction + section.tag)
          .accessibility_label("Move " + section.title + " " + direction).disabled(!!this.busy)
          .p(4).cursor_pointer().on_click((_, cx) => this.run(cx, () => reorderRoomListSection(section.tag, neighbour.tag)))
          .child(direction === "up" ? "↑" : "↓");
        return root.child(v_flex().id("reorder-sections-scroll").size_full().overflow_y_scrollbar().gap(4)
          .child(div().font_semibold().child("Reorder sections"))
          .children(movable.map((section, i) => h_flex().id(section.tag).items_center().gap(4)
            .child(div().flex_1().truncate().child(section.title))
            .when(i > 0, el => el.child(move(section, movable[i - 1], "up")))
            .when(i + 1 < movable.length, el => el.child(move(section, movable[i + 1], "down")))))
          .child(chip("Done", false, cx => { this.reordering = null; cx.notify(); }, "Done reordering sections"))
          .when(!!this.notice, el => el.child(this.notice)));
      }
      this.reordering = null;
    }
    if (this.sectionForm) {
      const {space, tag, remove, room, created} = this.sectionForm;
      const section = tag && sections.find(s => s.tag === tag);
      if (showSections && space === group && page === "rooms" && (!tag || section)) {
        const submit = created ? "Retry move" : remove ? "Confirm removal" : tag ? "Save section name" : "Create section";
        const title = remove ? "Remove " + section.title + "?" : tag ? "Edit section" : "Create a section";
        return root.gap(8).child(div().font_semibold().child(title))
          .when(!!room, el => el.child("Move " + room.name + " into this section."))
          .when(!remove, el => el.child(Input.new(this.sectionName).disabled(!!created || !!this.busy).h(36).p(5).bg(colors.field)))
          .when(!!created, el => el.child("Section created. The room still needs to be moved."))
          .when(remove && joined.some(room => room.sectionTags.includes(tag)),
            el => el.child("Rooms in this section will stay in your room list."))
          .child(Button.new("save-section").accessibility_label(submit).disabled(!!this.busy || (!remove && !this.sectionName.value().trim()))
            .p(5).cursor_pointer().on_click((_, cx) => this.saveSection(cx)).child(submit))
          .when(!!tag && !remove, el => el.child(Button.new("remove-section").accessibility_label("Remove section").disabled(!!this.busy)
            .p(5).cursor_pointer().on_click((_, cx) => { this.sectionForm.remove = true; cx.notify(); }).child("Remove section")))
          .child(Button.new("cancel-section").accessibility_label("Cancel section").disabled(!!this.busy)
            .p(5).cursor_pointer().on_click((_, cx) => {
              this.sectionForm = null;
              if (room && this.rowAnchor?.move) this.moveItems[this.rowAnchor.move.sections.length].focus();
              cx.notify();
            }).child("Cancel"))
          .when(!!this.notice, el => el.child(this.notice));
      }
      this.sectionForm = null;
    }
    if (this.invite) {
      const room = joined.find(r => r.id === this.invite.roomId);
      if (page === "rooms" && room && this.inviteSpace === group && this.inviteOrigin === selectedRoom()) {
        return root.child(this.invite.render(room, colors, cx => { this.invite = null; cx.notify(); }));
      }
      this.invite = null;
    }
    if (page === "directory") return this.directory(root, colors);
    const navigate = (direction, unreadOnly) => {
      const current = page.invitation || selectedRoom();
      const choices = visible.filter(r => !r.key && (!unreadOnly || r.id === current || invitedIds.has(r.id) || showUnread(r)));
      const index = choices.findIndex(r => r.id === current);
      if (index === -1 || choices.length < 2) return;
      const next = choices[(index + choices.length + direction) % choices.length];
      this.revealRoom = next.id;
      this.contextRoom = null;
      if (invitedIds.has(next.id)) {
        this.membershipReview = null;
        showRoomListPage({invitation: next.id});
      } else {
        if (page.invitation) showRoomListPage("rooms");
        selectRoom(next.id);
      }
    };
    const navigation = el => el.on_action("previous-room", () => navigate(-1, false))
      .on_action("next-room", () => navigate(1, false))
      .on_action("previous-unread-room", () => navigate(-1, true))
      .on_action("next-unread-room", () => navigate(1, true));
    if (page.invitation) return this.directory(navigation(root), colors, page.invitation);
    if (page.linkedRoom) {
      const room = page.linkedRoom.room;
      if (this.previewTarget !== room) {
        this.previewTarget = room; this.linkedPreview = null; this.previewError = ""; this.previewBusy = true;
        cx.timer.after(0, cx => { if (this.previewTarget === room) this.loadLinkedPreview(cx, room); });
      }
      const preview = this.linkedPreview;
      return root.overflow_y_scrollbar().gap(8).child(div().font_semibold().child("Join linked room?"))
        .when(!!preview, el => el.child(h_flex().items_center().gap(6)
          .child(avatar(preview.avatar, preview.name || room, room, 32))
          .child(div().font_semibold().child(preview.name || preview.alias || room)))
          .when(!!preview.topic, box => box.child(div().child(preview.topic)))
          .child(div().child(`${preview.members} members`))
          .child(div().child(preview.worldReadable === true ? "History is visible without joining."
            : preview.worldReadable === false ? "History is not public." : "History visibility is unknown.")))
        .when(!!this.previewBusy, el => el.child(div().child("Loading room preview…")))
        .when(!!this.previewError, el => el.child(div().child(this.previewError))
          .child(chip("Retry preview", false, cx => this.loadLinkedPreview(cx, room), "Retry room preview")))
        .child(div().child(room)).child(div().child("You are not a member of this room."))
        .child(chip("Continue and join", false, cx => isGuest() ? openSettings("register") : this.run(cx, () => joinLinkedRoom(room)), "Continue and join"))
        .child(chip("Cancel", false, () => showRoomListPage("rooms"), "Cancel"))
        .when(!!this.notice || this.busy, el => el.child(this.notice || "Joining…"));
    }
    if (page.spaceContents) {
      if (this.contentsTarget !== page.spaceContents) {
        this.child = null; this.notice = ""; this.childSearch.set_value(""); this.invitee.set_value("");
      }
      this.contentsTarget = page.spaceContents;
      const target = spaces.get(page.spaceContents);
      if (target) return this.spaceContents(root, target, joined, colors);
      this.child = null;
      return root.child("Space unavailable").child(chip("Back", false, () => showRoomListPage("rooms"), "Back to rooms"));
    }
    this.contentsTarget = null;
    if (standalone || page.createRoomIn) {
      const parent = spaces.get(page.createRoomIn), {allowPublicRooms} = presentation();
      const allowed = standalone || !!parent?.canManageChildren;
      const destination = page.createPublicRoom?.request ?? page.createRoomIn ?? "";
      if (this.creatingRoomIn !== destination) {
        this.creatingRoomIn = destination; this.createdSpaceRoom = null; this.notice = "";
        this.childRoomName.set_value(publicName ?? "");
        this.childRoomPublic = publicName !== undefined || parent?.access.join === "public";
        this.childRoomEncrypted = null;
        if (allowed) this.childRoomName.focus();
      }
      if (!allowPublicRooms) this.childRoomPublic = false;
      const policy = roomCreationPolicy()[this.childRoomPublic ? "public" : "private"];
      const encrypted = policy.locked ? policy.enabled : this.childRoomEncrypted ?? policy.enabled;
      const button = (id, label, action) => Button.new(id).accessibility_label(label).justify_start().p(6)
        .rounded(6).cursor_pointer().disabled(!!this.busy).bg(colors.field).focus(el => el.bg(colors.selected))
        .on_click((_, cx) => action(cx)).child(label);
      return root.child(v_flex().gap(8)
        .child(div().font_semibold().child(standalone ? t("New room") : parent ? "Create room in " + parent.name : "Space unavailable"))
        .when(!allowed, el => el.child("Your role cannot add rooms to this space."))
        .when(allowed && !this.createdSpaceRoom, el => el
          .child(Input.new(this.childRoomName).h(36).p(5).bg(colors.field).disabled(!!this.busy))
          .child(allowPublicRooms ? button("child-visibility", this.childRoomPublic ? "Public and listed" : "Private", cx => {
            this.childRoomPublic = !this.childRoomPublic; this.childRoomEncrypted = null; cx.notify();
          }) : div().child("Private"))
          .child(policy.locked ? div().child(encrypted ? "Encryption required by server" : "Encryption disabled by server")
            : button("child-encryption", encrypted ? "Encryption: on" : "Encryption: off",
              cx => { this.childRoomEncrypted = !encrypted; cx.notify(); })))
        .when(!!this.createdSpaceRoom, el => el.child("Room created: " + this.createdSpaceRoom)
          .child("Retry adds this room to the space without creating another room."))
        .when(allowed, el => el.child(button("create-space-room",
          this.createdSpaceRoom ? "Add created room to space" : "Create room", cx => this.run(cx, async () => {
            if (standalone) return createRoom(this.childRoomName.value(), this.childRoomPublic, encrypted);
            if (!this.createdSpaceRoom) this.createdSpaceRoom = await createRoom(this.childRoomName.value(), this.childRoomPublic, encrypted);
            await linkCreated(parent, this.createdSpaceRoom);
            selectSpace(parent.id); showRoomListPage("rooms");
          })).disabled(!!this.busy || (!this.createdSpaceRoom && !this.childRoomName.value().trim()))))
        .child(button("cancel-space-room", this.createdSpaceRoom ? "Keep room and close" : "Cancel room creation",
          () => showRoomListPage("rooms")))
        .when(!!this.notice || this.busy, el => el.child(this.notice || "Creating…")));
    }
    const target = joined.find(r => r.id === this.contextRoom) || invitations.find(r => r.id === this.contextRoom);
    if (page === "createSpace" || page.createSpaceIn) {
      const {allowPublicSpaces} = presentation();
      const parent = spaces.get(page.createSpaceIn), target = page.createSpaceIn || "";
      if (!this.creating || this.creating.parent !== target) {
        this.creating = {parent:target, created:null, membersCanJoin:true};
        this.spacePublic = parent?.access.join === "public"; this.notice = "";
        this.spaceName.set_value(""); this.alias.set_value(""); this.topic.set_value("");
      }
      const form = this.creating;
      if (!allowPublicSpaces) this.spacePublic = false;
      if (target && !parent?.canManageChildren) return root.child("Your role cannot add spaces to this space.")
        .child(chip("Back", false, () => showRoomListPage("rooms"), "Back to rooms"));
      if (!form.created && this.spaceFormOpen !== form) {
        this.spaceFormOpen = form;
        this.spaceName.focus();
      }
      const field = input => Input.new(input).disabled(!!this.busy).h(36).p(5).bg(colors.field);
      return root.child(v_flex().gap(8).child(div().font_semibold().child(parent ? "Create space in " + parent.name : "Create space"))
        .when(!form.created, el => el.child(field(this.spaceName)).child(field(this.topic))
          .child(allowPublicSpaces ? chip(this.spacePublic ? "Public: anyone can join" : "Private", false, cx => {
          if (!this.busy) { this.spacePublic = !this.spacePublic; cx.notify(); }
          }, "Space visibility: " + (this.spacePublic ? "public" : "private")) : div().child("Private"))
          .when(!this.spacePublic, el => el.child(parent
            ? chip(form.membersCanJoin ? "Members of " + parent.name : "Invite only", false, cx => {
              if (!this.busy) { form.membersCanJoin = !form.membersCanJoin; cx.notify(); }
            }, "Subspace access: " + (form.membersCanJoin ? "space members" : "invite only"))
            : div().child("Invite only")))
          .when(this.spacePublic, el => el.child(field(this.alias))))
        .when(!!form.created, el => el.child("Space created: " + form.created)
          .child("Retry adds this space without creating another space."))
        .child(chip("Save space", false, cx => this.run(cx, async () => {
          if (!form.created) form.created = await createSpace(this.spaceName.value(), this.spacePublic,
            this.alias.value(), this.topic.value(), form.parent, form.membersCanJoin);
          if (form.parent) await linkCreated(parent, form.created);
          if (this.creating === form) showRoomListPage("rooms");
        }), form.created ? "Add created space" : "Save space"))
        .child(chip(form.created ? "Keep space and close" : "Cancel", false,
          () => { if (!this.busy) showRoomListPage("rooms"); }, "Cancel space creation"))
        .when(!!this.notice || this.busy, el => el.child(this.notice || "Creating…")));
    }
    this.creating = false;
    const customSections = showSections && target ? roomListSections().filter(section => section.spaceId !== null) : [];
    const currentSection = target && customSections.find(section => target.sectionTags.includes(section.tag));
    const changedList = this.listContext !== id;
    this.listContext = id;
    const guest = isGuest();
    const movable = sections.filter(section => section.custom || section.tag === "chats");
    const canDrag = r => !guest && sections.length > 1 && (!r.key || (movable.length > 1 && movable.includes(r)));
    const source = this.keyboardDrag && visible.find(r => r.id === this.keyboardDrag.source);
    const destinations = source?.key ? movable : sections;
    const destination = this.keyboardDrag && destinations.find(s => s.id === this.keyboardDrag.target);
    if (!source || !canDrag(source) || !destination) this.keyboardDrag = null;
    const drag = this.keyboardDrag;
    const pointer = this.pointerDrag && visible.find(r => r.id === this.pointerDrag.source);
    if (!pointer || !canDrag(pointer)) this.pointerDrag = null;
    const fold = !!(drag?.heading || this.pointerDrag && pointer.key);
    if (fold) visible = sections;
    const title = r => r.key ? (r.custom ? r.title : t(r.title)) : r.name;
    const selectedIndex = visible.findIndex(r => r.id === selected && !r.key);
    const landmarkIndex = selectedIndex >= 0 ? selectedIndex : visible.findIndex(r => !r.key);
    const cursor = visible.findIndex(r => r.id === this.focusedRow);
    const focusIndex = cursor >= 0 ? cursor : Math.max(0, landmarkIndex);
    const end = this.visibleEnds.get(id);
    const below = end === undefined ? -1 : visible.findIndex((r, i) => i > end &&
      (r.key ? this.collapsed.has(r.key) && r.hasBadge : hasBadge(r)));
    const revealIndex = drag ? visible.indexOf(destination)
      : this.scrollTarget ? visible.findIndex(r => r.id === this.scrollTarget.id)
      : changedList && visible.length ? Math.max(0, selectedIndex)
      : this.roomFocus.is_focused() ? focusIndex : this.revealRoom === selected ? selectedIndex : -1;
    // The list positions the top of the row. Leave half a row above centre.
    const nameHeight = 1.5 * (15 + fontDelta);
    const previewHeight = 1.5 * (13 + fontDelta);
    const roomHeight = room => Math.max(44,
      nameHeight + (messagePreviews && (room?.preview || room?.previewReaction) ? previewHeight : 0));
    const rowHeight = visible[revealIndex]?.key ? 44 : roomHeight(visible[revealIndex]) + 8;
    const viewportFraction = this.scrollTarget?.center && this.listHeight
      ? Math.max(0, (1 - rowHeight / this.listHeight) / 2) : 0;
    this.scrollTarget = null;
    const moveFocus = (index, cx) => {
      if (!visible[index]) return;
      this.focusedRow = visible[index].id;
      this.roomFocus.focus();
      cx.notify();
    };
    const rowKeys = el => drag ? this.dragKeys(el, drag, destinations, reorder.onDrop) : el.key_context("ChatrixRoomRows")
      .on_action("list-up", (_, cx) => moveFocus(focusIndex - 1, cx))
      .on_action("list-down", (_, cx) => moveFocus(focusIndex + 1, cx))
      .on_action("list-home", (_, cx) => moveFocus(0, cx))
      .on_action("list-end", (_, cx) => moveFocus(visible.length - 1, cx))
      .on_action("list-left", (_, cx) => {
        const row = visible[focusIndex];
        if (row?.key) { this.collapsed.add(row.key); cx.notify(); }
        else if (visible[focusIndex - 1]?.key) moveFocus(focusIndex - 1, cx);
      })
      .on_action("list-right", (_, cx) => {
        const header = visible[focusIndex];
        if (!header?.key) return;
        if (this.collapsed.delete(header.key)) cx.notify();
        else if (visible[focusIndex + 1] && !visible[focusIndex + 1].key) moveFocus(focusIndex + 1, cx);
      });
    const rowFocus = (button, i) => button.tab_stop(i === focusIndex)
      .when(!drag && canDrag(visible[i]), el => el.item_key_action("space", "drag:" + visible[i].id))
      .when(i === focusIndex, el => el.track_focus(this.roomFocus))
      .when(!!visible[i].key, el => el.focus(b => b.border(2).border_color(colors.accent)));
    const reorder = !guest && sections.length > 1 ? {
      labels: Object.fromEntries(visible.filter(canDrag).map(r => [r.id, title(r)])),
      targets: (pointer?.key ? movable : sections)
        .filter(section => pointer?.id !== section.id && roomSections.get(pointer?.id) !== section.tag)
        .map(section => section.id),
      onDragChange: (source, cx) => {
        this.pointerDrag = source ? {list:id, source} : null;
        cx.notify();
      },
      onDrop: (source, target, cx) => {
        const destination = sections.find(section => section.id === target);
        if (!destination) return;
        const heading = movable.find(section => section.id === source);
        if (heading) {
          if (movable.includes(destination)) this.run(cx, () => reorderRoomListSection(heading.tag, destination.tag));
          return;
        }
        const current = roomSections.get(source);
        if (!current || current === destination.tag) return;
        this.run(cx, async task => {
          await moveRoomToSection(source, destination.tag);
          this.confirmSection(task, "Chat moved", group);
        });
      },
    } : undefined;
    const badges = ({key, failed, invited, mentioned, count, markedUnread, activity, muted}) => h_flex().items_center().gap(4).text_color(colors.brand)
      .when(failed, el => el.child(svg("shipped/icons/alert.svg").w(20).h(20).text_color(colors.critical)))
      .when(invited, el => el.child(svg("shipped/icons/invitation.svg").w(20).h(20)))
      // Mentions and online presence both use Compound's --cpd-color-icon-accent-primary.
      .when(mentioned, el => el.child(svg("shipped/icons/mention.svg").w(20).h(20).flex_none().text_color(colors.onlineIcon)))
      .when(count > 0 || markedUnread, el => el.child(h_flex().min_w(20).min_h(20).px(key ? 4 : 6).justify_center().items_center()
        .rounded(12).bg(colors.brand).text_color(colors.background).font_semibold().text_size((key ? 12 : 11) + fontDelta)
        .when(count > 0, counter => counter.child(count > 99 ? "99+" : String(count)))))
      .when(activity && !markedUnread && !count, el => el.child(div().w(8).h(8).rounded(4).bg(colors.listMuted)))
      .when(muted, el => el.child(svg("shipped/icons/muted.svg").w(20).h(20).text_color(colors.listMuted)));
    const rowMenu = room => {
      const option = (action, label, icon) => Button.new(action + room.id).item_action(action + room.id, true)
        .accessibility_label(t(label) + ": " + room.name).tooltip(t(label))
        .w(24).h(24).rounded(12).items_center().justify_center().cursor_pointer()
        .hover(b => b.bg(colors.selected)).focus(b => b.border(2).border_color(colors.accent))
        .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20));
      const invited = invitedIds.has(room.id);
      const muted = invited ? roomNotificationMode(room.id) === "mute" : room.muted;
      return h_flex().flex_none().gap(4).text_color(colors.listText)
        .child(option("more:", "More Options", "more"))
        .when(!guest, el => el.child(option("notify:", "Notification options", muted ? "muted" : "notifications")));
    };
    const row = i => {
      const r = visible[i];
      if (r.key) {
        const collapsed = fold || this.collapsed.has(r.key);
        const title = r.custom ? r.title : t(r.title);
        let label = t(collapsed ? "Expand {section}" : "Collapse {section}", {section:title});
        if (collapsed && r.unread) {
          if (r.failed) label += t(", failed sends");
          if (r.invited) label += ", invitation";
          if (r.mentioned) label += ", mentions";
          label += r.count ? `, ${r.count} unread` : ", unread";
        }
        const header = rowFocus(Button.new(r.id), i).item_action(r.id).flex_1().min_w(0).items_center()
          .min_h(36).pl(4).pr(8).gap(2).rounded(8).cursor_pointer().accessibility_label(label).text_size(13 + fontDelta)
          .text_color(r.unread ? colors.listText : colors.listMuted).hover(el => el.bg(colors.field).text_color(colors.listText))
          .when(drag && r === destination, el => el.bg(colors.selected).border(2).border_color(colors.accent))
          .child(svg(`shipped/icons/chevron-${collapsed ? "right" : "down"}.svg`).w(24).h(24).flex_none().text_color(colors.listMuted))
          .child(div().min_w(0).flex_1().truncate().when(r.unread, el => el.font_semibold()).child(title))
          .when(collapsed, el => el.child(badges(r)));
        return h_flex().w_full().px(12).pt(i ? 4 : 0).pb(i < visible.length - 1 ? 4 : 0).items_center()
          .child(header).when(r.custom, el => el.child(Button.new("edit-" + r.tag)
          .item_action("edit:" + r.tag).accessibility_label("Edit section " + r.title).tooltip("Edit section")
          .w(24).h(24).items_center().justify_center().rounded(12).cursor_pointer()
          .hover(d => d.bg(colors.field)).focus(d => d.bg(colors.selected))
          .child(svg("shipped/icons/more.svg").w(20).h(20))));
      }
      const invited = invitedIds.has(r.id), failed = failures.has(r.id);
      const menu = (!invited || !guest) && (this.hoveredRoom === r.id || this.focusedItem === r.id || target?.id === r.id);
      const active = r.id === selected, bold = invited || showUnread(r);
      const reaction = r.previewReaction;
      const preview = !messagePreviews ? "" : reaction
        ? t(reaction.sender ? "{sender} reacted {key} to {message}" : "You reacted {key} to {message}", reaction)
        : !r.preview || !r.previewSender ? r.preview
        : r.previewEmote ? `* ${r.previewSender} ${r.preview}` : `${r.previewSender}: ${r.preview}`;
      const background = active ? colors.selected : menu ? colors.field : colors.panel;
      const count = r.muted ? 0 : Math.max(r.mentions || 0, r.notificationCount || 0);
      let label = failed ? r.name + t(", failed sends") : invited ? "Invitation to " + r.name
        : r.mentions && count > r.mentions ? `${r.name}, ${count} unread notifications, including ${r.mentions} ${r.mentions === 1 ? "mention" : "mentions"}`
        : !r.muted && r.mentions ? `${r.name}, ${r.mentions} mentions`
        : count ? `${r.name}, ${count} unread notifications` : r.name;
      if (r.muted) label += t(", muted");
      const content = h_flex().mx(12).px(8).min_h(roomHeight(r))
        .items_center().gap(8).rounded(8).text_size(15 + fontDelta)
        .bg(background).text_color(active || bold || menu ? colors.listText : colors.listMuted)
        .hover(el => el.bg(active ? colors.selected : colors.field).text_color(colors.listText))
        .child(roomAvatar(r, 32, colors, t, background))
        .child(v_flex().ml(4).flex_1().min_w(0)
          .child(div().id("name-" + r.id).truncate().tooltip(r.name)
            .line_height(`${nameHeight}px`).when(bold, el => el.font_semibold()).child(r.name))
          .when(!!preview, el => el.child(div().id("preview-" + r.id).truncate().tooltip(preview).text_size(13 + fontDelta)
            .line_height(`${previewHeight}px`).text_color(active || menu ? colors.listText : colors.listMuted).child(preview))))
        .child(menu ? rowMenu(r) : badges(failed || r.muted ? {failed, muted:r.muted} :
          {invited, mentioned:r.mentions > 0, count, markedUnread:r.markedUnread, activity:!invited && bold}));
      return rowFocus(Button.new(r.id), i).item_action(r.id).relative().w_full()
        .when(!invited || !guest, el => el.item_key_action("shift-f10", "context:" + r.id, true)
          .item_key_action("menu", "context:" + r.id, true))
        .pt(i ? 4 : 0).pb(i < visible.length - 1 ? 4 : 0)
        .cursor_pointer().accessibility_label(label).child(content.flex_1().min_w(0))
        // A border on the button changes row height and moves the action targets.
        .when(this.focusedItem === r.id, el => el.child(
          div().absolute().inset_0().border(2).border_color(colors.accent)))
        .when(active, el => el.child(div().absolute().left(0).top(i ? 9 : 5)
          .bottom(i < visible.length - 1 ? 9 : 5).w(4).rounded(2).bg(colors.brand)));
    };
    const directory = () => { this.membershipReview = null; showRoomListPage("directory"); };
    const searchHeight = Math.max(36, 24 + 2 * fontDelta);
    this.find.set_placeholder(t("Search rooms"));
    return navigation(root).on_action("focus-room-search", () => this.searchFocus.focus())
      .when(landmarkIndex >= 0, el => el.on_action("focus-room-row", (_, cx) => moveFocus(landmarkIndex, cx)))
      .child(h_flex().key_context("ChatrixRoomListSearch").items_center().gap(8).mx(-12).px(12).mt(-12)
        .min_h(Math.max(64, searchHeight + 12)).flex_none().border_b(1).border_color(colors.border)
        .child(Button.new("jump").track_focus(this.searchFocus).flex_1().min_w(0).items_center()
          .h(searchHeight).px(16).gap(8).rounded(searchHeight / 2).border(1).border_color(colors.border)
          .text_color(colors.listMuted).text_size(15 + fontDelta).cursor_pointer()
          .accessibility_label(t("Jump to room")).tooltip(t("Jump to room"))
          .hover(el => el.bg(colors.field)).focus(el => el.border_color(colors.accent))
          .on_click(() => showRoomSwitcher(true))
          .child(svg("shipped/icons/search.svg").w(18).h(18).flex_none())
          .child(div().flex_1().min_w(0).truncate().child(t("Search")))
          .child(div().flex_none().text_size(14).child(shortcutModifier === "Cmd" ? "⌘ K" : "Ctrl K")))
        .when(group === "home-space", el => el.child(Button.new("explore-rooms").w(36).h(36).rounded(18).flex_none().cursor_pointer()
          .accessibility_label(t("Explore public rooms")).tooltip(t("Explore public rooms"))
          .items_center().justify_center().border(1).border_color(colors.border)
          .hover(el => el.bg(colors.field)).focus(el => el.border_color(colors.accent))
          .on_click(directory).child(svg("shipped/icons/explore.svg").w(20).h(20)))))
      .child(h_flex().items_center().gap(8).mr(4).min_h(60).pt(8).flex_none()
      .child(space ? this.spaceTitle(space, prefs, t)
        : div().flex_1().min_w(0).truncate().font_semibold().text_size(20 + fontDelta).child(t(roomGroupName(group, allRoomsInHome) || "All rooms")))
      .child(this.roomOptions(prefs, sections, t, directory))
      .when(sections.length > 0, el => el.child(this.sectionToggle(sections, colors, t)))
      .child(this.composeMenu(space, prefs, t, !isGuest() && !sectionsAnnouncementSeen && status === "online"
        && !chatDialogOpen && !target && !this.optionsOpen && !this.spaceMenu && !this.composeOpen)))
      .when(this.filterOpen, el => el.child(h_flex().items_center().gap(4)
        .child(Input.new(this.find).flex_1().min_w(0).h(searchHeight).px(8).rounded(6).bg(colors.field))
        .child(Button.new("close-filter").accessibility_label(t("Close room filter")).tooltip(t("Close room filter"))
          .w(28).h(28).rounded(14).items_center().justify_center().cursor_pointer().focus(el => el.bg(colors.selected))
          .on_click((_, cx) => {
            this.find.set_value(""); this.filterOpen = false;
            this.searchFocus.focus(); cx.notify();
          }).child("×"))))
      .child(this.primaryFilters(prefs, t))
      .when(status === "offline", el => el.child(div().role("status").accessibility_label(t("Offline"))
        .text_color(colors.listMuted).pb(8).child(t("Offline"))))
      .when(!!target && this.notificationRoom === target.id, el => el.child(this.notifications(target, prefs, t)))
      .when(!!target && this.notificationRoom !== target.id, el =>
        el.child(this.moreOptions(target, prefs, t, unread(target), currentSection, group)))
      .when(!roomsReady && (status === "syncing" || status === "online"), el => el.child(this.loadingList(colors, t)))
      .when(roomsReady && !visible.length, el => el.child(this.emptyList(space, text, prefs, t)))
      .when(visible.length > 0, el => el.child(rowKeys(div()).relative().flex_1().min_h(0).mx(-12).mb(-12)
        .on_size_change(({height}) => { this.listHeight = height; })
        .when(!!this.rowAnchor, el => el.on_scroll_wheel((_, cx) => this.closeRowMenu(cx, this.rowAnchor, false)))
        .child(list(id, visible.length, i => visible[i].id, row,
          {scrollTo: revealIndex < 0 ? null : revealIndex, viewportFraction, reorder:drag ? undefined : reorder}).size_full()
          .on_visible_range(({last}, cx) => {
            if (this.visibleEnds.get(id) === last) return;
            this.visibleEnds.set(id, last);
            cx.notify();
          })
          .on_item_hover((id, hovered, cx) => {
            if (!hovered && this.hoveredRoom !== id) return;
            this.hoveredRoom = hovered ? id : null;
            cx.notify();
          })
          .on_focused_item((id, cx) => { this.focusedItem = id; cx.notify(); })
          .on_item_click((id, cx, bounds) => {
            if (id.startsWith("drag:")) {
              const source = id.slice(5);
              const target = roomSections.has(source) ? "section:" + roomSections.get(source) : source;
              this.keyboardDrag = {list:this.listContext, source, target, heading:source === target, origin:target};
              this.dragFocus.focus();
              cx.notify();
              return;
            }
            if (id.startsWith("context:")) return this.roomMenu(id.slice(8), false, cx,
              {x:bounds.x + 12, y:bounds.y + bounds.height, context:true});
            if (id.startsWith("more:")) return this.roomMenu(id.slice(5), false, cx, bounds);
            if (id.startsWith("notify:")) return this.roomMenu(id.slice(7), true, cx, bounds);
            if (id.startsWith("edit:")) {
              const section = sections.find(s => s.tag === id.slice(5));
              if (!section?.custom) return;
              this.sectionForm = {space:group, tag:section.tag};
              this.sectionName.set_value(section.title);
              this.notice = "";
              this.sectionName.focus();
              cx.notify();
              return;
            }
             this.focusedRow = id;
             const section = sections.find(s => s.id === id);
            if (section) {
              if (this.collapsed.has(section.key)) this.collapsed.delete(section.key);
              else this.collapsed.add(section.key);
              cx.notify();
              return;
            }
            this.contextRoom = null;
            if (invitedIds.has(id)) { this.membershipReview = null; showRoomListPage({invitation:id}); }
            else selectRoom(id);
            cx.notify();
          })
          .on_item_secondary_click((id, event, cx) => {
            if (id.startsWith("section:")) return;
            if (!invitedIds.has(id) || !guest) this.roomMenu(id, false, cx, {...event.position, context:true});
          }))
        .child(Scrollbar.vertical(id).absolute().inset_0())))
      .when(!!drag, el => {
        const label = drag.target === drag.origin ? "Moving {name}. Use Up or Down."
          : !drag.heading ? "Move {name} to {section}"
          : movable.indexOf(source) < movable.indexOf(destination) ? "Move {name} after {section}" : "Move {name} before {section}";
        const message = t(label, {name:title(source), section:title(destination)});
        return el.child(div().role("status").accessibility_label(message).bg(colors.selected).rounded(8).p(8)
          .text_size(13 + fontDelta).truncate().child(message));
      })
      .when(!drag && (!!this.confirmation || below >= 0), el => el.child(this.listToast(prefs, t, visible[below])));
  }
}

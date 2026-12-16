import { div, svg } from "gpui-kit";
import { Button, Popup, h_flex, v_flex } from "gpui-base";
import { isGuest, openRoomSettings, openRoomShare, roomLink, selectRoom, selectSpace, showRoomListPage, showRoomSwitcher } from "chatrix";
import { notificationChoices, roomControl, roomFlags } from "./room-actions.js";

export function roomButtons(room, colors, t, open) {
  const button = (prefix, icon, label) => Button.new(prefix + room.id).item_action(prefix + room.id, true)
    .item_secondary_action(prefix + room.id, true)
    .accessibility_label(t(label) + ": " + room.name).when(!open, el => el.tooltip(t(label)))
    .w(20).h(20).items_center().justify_center().rounded(6).cursor_pointer()
    .hover(el => el.bg(colors.field).text_color(colors.text)).focus(el => el.border(2).border_color(colors.accent))
    .child(svg(`shipped/icons/${icon}.svg`).w(16).h(16));
  return h_flex().flex_none().text_color(colors.muted)
    .child(button("more:", "more", room.space ? "Space options" : "More Options"))
    .when(!room.space && !isGuest(), el => el.child(button("notify:", room.muted ? "muted" : "notifications", "Notification options")));
}

function openPage(page) {
  showRoomListPage(page);
  showRoomSwitcher(false);
}

function spaceOptions(space, add, shareSpace, developerMode, t) {
  const {id, name, canInvite, canOpenSpaceSettings, canManageChildren} = space;
  const contents = () => { selectSpace(id); showRoomListPage({spaceContents:id}); };
  add("Space home", t("Space home"), "home", contents);
  const share = space.access.join === "public";
  if (share || canInvite && !isGuest()) {
    add("Invite", t("Invite to {space}", {space:name}), "invite-person", share ? shareSpace : () => openPage({inviteTo:id}));
  }
  const explore = canManageChildren ? "Manage & explore rooms" : "Explore rooms";
  add(explore, t(explore), "search", contents);
  add("Preferences", t("Space preferences"), "preferences", () => openPage({spacePreferences:id}));
  if (developerMode) add("See room timeline (devtools)", t("View timeline for {name}", {name}), "format-code", () => selectRoom(id));
  add(canOpenSpaceSettings ? "Settings" : "Leave space", canOpenSpaceSettings ? t("Space settings") : t("Leave {name}", {name}),
    canOpenSpaceSettings ? "settings" : "leave", () => {
      openRoomSettings(id, canOpenSpaceSettings ? "general" : "leave"); showRoomSwitcher(false);
    });
  if (canManageChildren && !isGuest()) {
    add("Room", t("Create room in {name}", {name}), "room", () => openPage({createRoomIn:id}));
    add("Space", t("Create space in {name}", {name}), "space", () => openPage({createSpaceIn:id}));
  }
}

// Keep the popup outside the lazy row. A tag change can reorder the results
// while the request is in flight.
export class ResultMenu {
  constructor(input, cx) {
    this.input = input;
    this.modes = Array.from({length:4}, () => cx.focus_handle());
    this.handles = Object.fromEntries(["mark", "favourite", "low-priority", "invite-person", "permalink",
      "settings", "format-code", "leave", "home", "search", "preferences", "room", "space"].map(key => [key, cx.focus_handle()]));
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"dismiss-result-menu", context:"ChatrixResultMenu"})));
  }
  open(room, notifications, bounds, cx) {
    this.target = {id:room.id, notifications, bounds};
    const first = room.space ? "home" : !isGuest() ? "mark" : room.direct ? "settings" : "permalink";
    (notifications ? this.modes[0] : this.handles[first]).focus(); cx.notify();
  }
  close(cx) {
    if (cx && this.target?.sharing) return;
    this.target = null; this.input.focus(); cx?.notify();
  }
  render(room, {colors, fontDelta, developerMode}, t, failed) {
    const target = this.target, {id, notifications, bounds} = target;
    const run = (work, toggle = false, sharing = false) => cx => {
      if (target.busy || target !== this.target) return;
      const keep = toggle && target.keepOpen;
      target.busy = true; target.error = null; target.sharing = sharing;
      if (sharing) cx.notify();
      cx.spawn(async task => {
        try {
          await work(task);
          target.busy = target.sharing = false;
          if (this.target !== target) return;
          if (sharing) showRoomSwitcher(false);
          else if (!keep) this.close(task);
          else task.notify();
        } catch (error) {
          target.busy = target.sharing = false; target.error = String(error); task.notify();
        }
      });
    };
    const items = [], focus = notifications ? this.modes : [];
    if (notifications) {
      items.push(...notificationChoices(id, focus, colors, t, (cx, apply) => run(apply)(cx), true));
    } else {
      const add = (title, label, icon, choose, checked) => {
        const handle = this.handles[icon === "mark-read" || icon === "invitation" ? "mark" : icon];
        focus.push(handle);
        const create = icon === "room" || icon === "space";
        if (icon === "room") items.push(div().px(12).py(10).text_size(10 + fontDelta)
          .line_height(`${12 + fontDelta}px`).font_semibold().text_color(colors.muted).child(t("Add")));
        const activate = cx => { if (!target.busy && this.target === target) choose(cx); };
        items.push(roomControl(t(title === "Low priority" ? "Low Priority" : title), label, create ? "add" : icon, activate, checked, handle, colors, true, icon)
          .when(icon === "space", el => el.child(div().px(10).py(4).text_size(12 + fontDelta)
            .line_height("15px").font_semibold().rounded(8).bg(colors.infoIcon).text_color(colors.buttonText).child("BETA")))
          .when(icon === "leave", el => el.border_t(1).border_color(colors.border)));
      };
      if (room.space) {
        items.push(div().px(16).py(12).max_w(260).truncate().font_semibold().line_height(`${18 + fontDelta}px`)
          .border_b(1).border_color(colors.border).child(room.name));
        spaceOptions(room, add, run(() => openRoomShare(id), false, true), developerMode, t);
      } else {
        const {name, direct, canInvite, markedUnread, unread, notificationCount, mentions} = room;
        if (!isGuest()) {
          roomFlags(room, failed || !room.muted && (markedUnread || unread > 0 || notificationCount > 0 || mentions > 0), add, run, t);
          if (!direct && canInvite) add("Invite", t("Invite to {space}", {space:name}), "invite-person", () => openPage({inviteTo:id}));
        }
        if (!direct) add("Copy room link", t("Copy link to {name}", {name}), "permalink",
          run(async cx => cx.write_to_clipboard(await roomLink(id))));
        const settings = tab => () => { openRoomSettings(id, tab); showRoomSwitcher(false); };
        add("Settings", t("Settings for {name}", {name}), "settings", settings("general"));
        if (developerMode) add("Developer tools", t("Developer tools for {name}", {name}), "format-code", settings("developer"));
        add("Leave", t("Leave {name}", {name}), "leave", settings("leave"));
      }
      if (Object.values(this.handles).some(handle => handle.is_focused() && !focus.includes(handle))) {
        this.close();
        return div();
      }
    }
    const menu = v_flex().min_w(notifications ? 205 : 151).rounded(12).overflow_hidden().shadow_lg()
      .border(1).border_color(colors.border).bg(colors.panel).text_color(colors.listText).text_size(15 + fontDelta)
      .key_context("ChatrixResultMenu").on_action("dismiss-result-menu", (_, cx) => this.close(cx))
      .on_mouse_down_out((_, cx) => { cx.stop_propagation(); this.close(cx); })
      .on_mouse_down("left", () => { target.keepOpen = true; })
      .on_key_down(({key}, cx) => {
        target.keepOpen = key === "space";
        if (!["home", "end", "up", "down"].includes(key)) return;
        const i = focus.findIndex(handle => handle.is_focused()), n = focus.length;
        const next = key === "home" ? 0 : key === "end" ? n - 1 : (i + (key === "up" ? -1 : 1) + n) % n;
        focus[next].focus(); cx.stop_propagation();
      }).children(items)
      .when(!!target.sharing, el => el.child(div().px(12).py(8).child(t("Working…"))))
      .when(!!target.error, el => el.child(div().max_w(240).text_color(colors.critical).child(target.error)));
    return Popup.new("result-menu", div()).absolute()
      .anchor_position(bounds.x - (notifications ? 5 : 4), bounds.y + bounds.height + (notifications ? 14 : 8)).content(menu);
  }
}

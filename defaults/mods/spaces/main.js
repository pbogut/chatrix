import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, Button, Popover } from "gpui-base";
import { avatar } from "./avatar.js";
import { compactCount, translator } from "./language.js";
import { descendantsOf } from "./spaces.js";
import { focusComposer, openRoomSettings, openRoomShare, roomPanel, roomSearchOpen, selectedRoom, setDeviceTheme, isGuest } from "chatrix";
import { rooms, otherRooms, failedSendRooms, selectedSpace, spaceOrder, spaceTreeOverrides, setSpaceBranchExpanded, selectSpace, selectRoom, openSettings, openHome, presentation, sidebar, setAllRoomsInHome, myProfile, openProfile,
  accountMenuOpen, accountMenuActions, showAccountMenu, spaceRailExpanded, expandSpaceRail, showRoomListPage, threadActivity, hasRoomPanel, showRoomPanel } from "chatrix";

export default class Spaces extends View {
  init(_, cx) {
    this.spaceFocus = new Map();
    this.homeItem = cx.focus_handle();
    this.allRoomsItem = cx.focus_handle();
    this.spaceItems = Array.from({length:8}, () => cx.focus_handle());
    this.accountItems = Array.from({length:7}, () => cx.focus_handle());
    this.treeLimit = 128;
  }
  quickSettings({colors, theme, customThemes, developerMode, fontDelta, language}, expanded) {
    const t = translator(language);
    const room = selectedRoom();
    const themes = [["system", t("Match system theme")], ["light", t("Light")], ["dark", t("Dark")],
      ...customThemes.map(name => ["custom-" + name, name])];
    const selected = theme === "light-high-contrast" ? "light" : theme;
    const title = t("Theme") + ": " + themes.find(([id]) => id === selected)[1];
    const button = (id, label) => Button.new(id).accessibility_label(label).justify_start().p(6)
      .rounded(6).cursor_pointer().hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected));
    return Popover.new("quick-settings").anchor("bottom_left").open(!!this.quickOpen)
      .on_open_change((open, cx) => {
        this.quickOpen = open; this.themeList = false; this.themeError = ""; cx.notify();
      })
      .trigger(Button.new("settings").accessibility_label(t("Quick settings")).tooltip(t("Quick settings"))
        .h(32).rounded(8).items_center().text_color(colors.listMuted).cursor_pointer()
        .when(!expanded, el => el.w(32).justify_center())
        .when(expanded, el => el.px(8).gap(14).text_size(16 + fontDelta))
        .hover(el => el.bg(colors.selected).text_color(colors.text))
        .focus(el => el.border(2).border_color(colors.accent))
        .on_click((event, cx) => {
          if (event.source !== "mouse") {
            this.quickOpen = !this.quickOpen; this.themeList = false; this.themeError = ""; cx.notify();
          }
        }).child(svg("shipped/icons/settings.svg").w(24).h(24).flex_none())
        .when(expanded, el => el.child(t("Settings"))))
      .content(v_flex().w(230).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
        .child(div().font_semibold().child(t("Quick settings")))
         .child(button("quick-all-settings", t("All settings")).on_click((_, cx) => {
           this.quickOpen = false; cx.notify(); openSettings();
         }).child(t("All settings")))
        .when(developerMode && !!room, el => el.child(button("quick-developer-tools", "Developer tools")
          .on_click((_, cx) => {
            this.quickOpen = false; cx.notify(); openRoomSettings(room, "developer");
          }).child("Developer tools")))
        .child(button("quick-theme", title).on_click((_, cx) => { this.themeList = !this.themeList; cx.notify(); }).child(title))
        .when(this.themeList, el => el.child(v_flex().id("theme-options").max_h(280).overflow_y_scrollbar()
          .children(themes.map(([id, name]) => button(id, name).disabled(!!this.savingTheme).on_click((_, cx) => {
            if (this.savingTheme) return;
            this.savingTheme = true; cx.notify();
            cx.spawn(async cx => {
              try { await setDeviceTheme(id); this.quickOpen = false; }
              catch (error) { this.themeError = String(error); }
              this.savingTheme = false; cx.notify();
            });
          }).child((id === selected ? "✓ " : "") + name)))))
        .when(!!this.themeError, el => el.child(this.themeError)));
  }
  homeContext(trigger, prefs, colors, t) {
    const showAll = prefs.accountAllRoomsInHome;
    const label = "Show all rooms in Home" + (prefs.allRoomsInHomeDeviceOverride ? " for this account" : "") + (showAll ? ": on" : ": off");
    return Popover.new("home-options").mouse_button("right").open(!!this.homeOptions)
      .track_focus(this.homeItem)
      .on_open_change((open, cx) => { this.homeOptions = open; this.homeError = ""; cx.notify(); })
      .trigger(trigger)
      .content(v_flex().w(prefs.allRoomsInHomeDeviceOverride ? 340 : 230).p(8).rounded(8).bg(colors.field).text_color(colors.text)
        .when(!prefs.allRoomsInHome, el => el.on_key_down((event, cx) => {
          if (event.modifiers.alt || event.modifiers.control || event.modifiers.platform) return;
          if (event.key === "home") this.homeItem.focus();
          else if (event.key === "end") this.allRoomsItem.focus();
          else if (event.key === "up" || event.key === "down") {
            (this.homeItem.is_focused() ? this.allRoomsItem : this.homeItem).focus();
          } else return;
          cx.stop_propagation();
        }))
        .child(Button.new("home-show-all").accessibility_label(label).track_focus(this.homeItem)
          .p(6).cursor_pointer().disabled(!!this.savingHome)
          .focus(el => el.bg(colors.selected)).on_click((_, cx) => {
            if (this.savingHome) return;
            this.savingHome = true; cx.notify();
            cx.spawn(async cx => {
              try { await setAllRoomsInHome(!showAll); this.homeOptions = false; }
              catch (error) { this.homeError = String(error); }
              this.savingHome = false; cx.notify();
            });
          }).child(label))
        .when(!prefs.allRoomsInHome, el => el.child(Button.new("all-rooms").track_focus(this.allRoomsItem)
          .accessibility_label(t("All rooms")).justify_start().p(6).cursor_pointer()
          .hover(b => b.bg(colors.selected)).focus(b => b.bg(colors.selected))
          .on_click((_, cx) => { this.homeOptions = false; cx.notify(); selectSpace(""); })
          .child(t("All rooms"))))
        .when(prefs.allRoomsInHomeDeviceOverride, el => el.child(div().p(6).text_color(colors.muted)
          .child("This device: " + (prefs.allRoomsInHome ? "on" : "off") + ". Change it in Sidebar settings.")))
        .when(!!this.homeError, el => el.child(this.homeError)));
  }
  spaceContext(trigger, space, key, colors, developerMode) {
    const publicSpace = space.access.join === "public", canInvite = publicSpace || space.canInvite;
    const item = (id, title, index, action, label = title) => Button.new(id).accessibility_label(label)
      .track_focus(this.spaceItems[index]).p(6).justify_start().cursor_pointer()
      .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => { this.spaceOptions = null; cx.notify(); action(cx); }).child(title);
    const contents = () => { selectSpace(space.id); showRoomListPage({spaceContents:space.id}); };
    const invite = cx => {
      if (!publicSpace) { showRoomListPage({inviteTo:space.id}); return; }
      this.spaceMenuError = null;
      cx.spawn(async cx => {
        try { await openRoomShare(space.id); }
        catch (error) {
          this.spaceMenuError = {key, message:String(error)}; this.spaceOptions = key; cx.notify();
        }
      });
    };
    return Popover.new("space-options-" + key).mouse_button("right").open(this.spaceOptions === key)
      .track_focus(this.spaceItems[0])
      .on_open_change((open, cx) => {
        this.spaceOptions = open ? key : null;
        if (!open) this.spaceMenuError = null;
        cx.notify();
      })
      .trigger(trigger)
      .content(v_flex().w(230).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
        .on_key_down((event, cx) => {
          if (!["up", "down", "home", "end"].includes(event.key)) return;
          if (event.modifiers.alt || event.modifiers.control || event.modifiers.platform) return;
          const items = [0, 1, 2, 3, 7, 4, 5, 6].filter(index =>
            (index !== 1 || canInvite) && (index !== 7 || developerMode)
            && (![5, 6].includes(index) || space.canManageChildren)).map(index => this.spaceItems[index]);
          const current = items.findIndex(handle => handle.is_focused());
          const next = event.key === "home" ? 0 : event.key === "end" ? items.length - 1
            : (current + (event.key === "up" ? items.length - 1 : 1)) % items.length;
          items[next].focus(); cx.stop_propagation();
        })
        .child(div().font_semibold().truncate().child(space.name))
        .child(item("space-home", "Home", 0, contents, "Space home"))
        .when(canInvite, el => el.child(item("space-invite", "Invite", 1, invite, "Invite to " + space.name)))
        .child(item("space-contents", space.canManageChildren ? "Manage and explore rooms" : "Explore rooms", 2, contents))
        .child(item("space-preferences", "Preferences", 3, () => showRoomListPage({spacePreferences:space.id}), "Space preferences"))
        .when(developerMode, el => el.child(item("space-timeline", "See room timeline (devtools)", 7,
          () => selectRoom(space.id), "View timeline for " + space.name)))
        .child(item("space-settings", space.canOpenSpaceSettings ? "Settings" : "Leave space", 4,
          () => openRoomSettings(space.id, space.canOpenSpaceSettings ? "general" : "leave"),
          space.canOpenSpaceSettings ? "Space settings" : "Leave " + space.name)
          .when(!space.canOpenSpaceSettings, el => el.text_color(colors.critical)))
        .when(space.canManageChildren, el => el.child(div().text_size(12).text_color(colors.muted).child("Add"))
          .child(item("space-create-room", "Room", 5, () => showRoomListPage({createRoomIn:space.id}), "Create room in " + space.name))
          .child(item("space-create-space", "Space", 6, () => showRoomListPage({createSpaceIn:space.id}), "Create space in " + space.name)))
        .when(this.spaceMenuError?.key === key, el => el.child(this.spaceMenuError.message)));
  }
  threadMenu({colors, fontDelta, threadNotificationsOnly}, roomMap, expanded) {
    const unread = threadActivity().filter(a => {
      const room = roomMap.get(a.room);
      return room && !room.muted && (!threadNotificationsOnly || a.level !== "activity");
    });
    const descriptions = {highlight:"unread mention", notification:"unread messages", activity:"unread activity"};
    const level = ["highlight", "notification", "activity"].find(level => unread.some(a => a.level === level));
    const indicator = {highlight:colors.critical, notification:colors.brand, activity:colors.muted};
    const label = "Thread activity centre" + (level ? ": " + descriptions[level] : "");
    const rows = unread.map(a => {
      const room = roomMap.get(a.room);
      return Button.new("threads-" + room.id).accessibility_label("Threads in " + room.name + ": " + descriptions[a.level])
        .w_full().h(48).items_center().gap(6).px(6).cursor_pointer()
        .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected)).on_click((_, cx) => {
          this.threads = false; cx.notify(); selectRoom(room.id); showRoomPanel("threads");
        }).child(avatar(room.avatar, room.name, room.id, 32)).child(div().flex_1().truncate().child(room.name))
        .child(div().w(8).h(8).rounded(4).flex_none().bg(indicator[a.level]));
    });
    return Popover.new("thread-activity").anchor("bottom_left").open(!!this.threads)
      .on_open_change((open, cx) => { this.threads = open; cx.notify(); })
      .trigger(Button.new("threads").accessibility_label(label).tooltip("Threads")
        .h(32).rounded(8).items_center().text_color(colors.listMuted).cursor_pointer()
        .when(!expanded, el => el.w(32).justify_center())
        .when(expanded, el => el.px(8).gap(14).text_size(16 + fontDelta))
        .hover(el => el.bg(colors.selected).text_color(colors.text))
        .focus(el => el.border(2).border_color(colors.accent))
        .on_click((event, cx) => {
          if (event.source !== "mouse") { this.threads = !this.threads; cx.notify(); }
        })
        .child(div().relative().w(24).h(24).flex_none()
          .child(svg("shipped/icons/threads.svg").w(24).h(24))
          .when(!!level, el => el.child(div().absolute().right(-2).top(-2).w(8).h(8).rounded(4).bg(indicator[level]))))
        .when(expanded, el => el.child("Threads")))
      .content(v_flex().w(250).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
        .child(div().font_semibold().child("Thread activity"))
        .when(!unread.length, el => el.child(threadNotificationsOnly ? "No thread notifications" : "No unread threads"))
        .child(v_flex().id("thread-rooms").max_h(300).overflow_y_scrollbar().children(rows)));
  }
  spaceTree(spaces, roomMap, expanded) {
    const overrides = new Set(spaceTreeOverrides().map(path => JSON.stringify(path)));
    const pending = spaces.map(s => ({space:s, path:[s.id]})).reverse();
    const rows = [];
    while (pending.length && rows.length < this.treeLimit) {
      const {space, path} = pending.pop();
      const key = JSON.stringify(path);
      const children = (space.children || []).filter(id => roomMap.get(id)?.space && !path.includes(id));
      const open = expanded && ((path.length > 1) !== overrides.has(key));
      rows.push({space, path, key, open, children});
      if (open) {
        for (let i = children.length - 1; i >= 0; i--) {
          const id = children[i];
          pending.push({space:roomMap.get(id), path:[...path, id]});
        }
      }
    }
    return {rows, hasMore:pending.length > 0};
  }
  toggleBranch(path, open, cx) {
    this.treeError = "";
    cx.spawn(async cx => {
      try { await setSpaceBranchExpanded(path, open); }
      catch (error) { this.treeError = String(error); }
      cx.notify();
    });
  }
  spaceNotifications(space, roomMap, candidates, prefs, appearance) {
    const parents = new Set([...roomMap.values()].filter(r => r.space).flatMap(r => r.children));
    const descendants = descendantsOf(space.space ? space : null, roomMap);
    const partners = new Set(space.spacePeople?.enabled
      ? [space.id, ...descendants].flatMap(id => roomMap.get(id)?.spacePeople?.dmPartners || []) : []);
    const includes = room => {
      if (space.id === "home-space") return prefs.allRoomsInHome || room.membership === "invited" || room.direct || !parents.has(room.id);
      if (space.id && prefs.home && room.direct) return false;
      if (space.id === "orphans-space") return !room.direct && !parents.has(room.id);
      if (space.id === "video-rooms-space") return room.callRoom;
      return !space.id || descendants.has(room.id) || room.direct && partners.has(room.dmPartner);
    };
    let count = 0, level = 0, target = null;
    for (const room of candidates) {
      if (room.space || !includes(room)) continue;
      const invited = room.membership === "invited";
      if (!invited && !room.failed && room.muted) continue;
      const total = room.failed || invited ? 1 : room.notificationCount || room.mentions;
      const priority = room.failed ? 4 : invited || room.mentions > 0 ? 3 : total || room.markedUnread ? 2
        : room.unread > 0 && !room.lowPriority && appearance.showRoomActivity ? 1 : 0;
      count += total || 0;
      if (priority > level) { level = priority; target = room; }
    }
    return {count, level, target};
  }
  notificationBadge(space, {count, level, target}, {colors, language}, icon, expanded, avatarRight) {
    const label = space.name + ": " + (level === 4 ? "failed sends" : count ? `${count} notifications`
      : level === 2 ? "marked unread" : "unread activity")
      + (level === 3 ? ", mentions or invitations" : "") + (level === 4 ? ". Open failed room" : ". Open first unread room");
    const dot = level === 1;
    const symbol = level === 4 ? "!" : count ? compactCount(count, language) : "";
    const width = dot ? 14 : symbol.length < 3 ? 20 : Math.max(30, 6 * symbol.length + 6);
    return Button.new("notifications-" + space.id).accessibility_label(label).tooltip(label)
      .flex_none().items_center().justify_center()
      .w(width).h(dot ? 14 : 20).rounded(10).border(dot ? 3 : 2).border_color(colors.rail)
      .bg(dot ? colors.activityDot : level >= 3 ? colors.highlightBadge : colors.notificationBadge)
      .text_color("#ffffff").text_size(10).line_height("14px").font_semibold().cursor_pointer()
      .when(icon && !expanded, el => el.absolute().top(dot ? 5 : 0).right(dot ? 13 : 9))
      .when(icon && expanded, el => el.absolute().top(dot ? 3 : 0).left(avatarRight + (dot ? 4 : 8) - width))
      .focus(el => el.border_color(colors.accent))
      .on_click((_, cx) => {
        cx.stop_propagation();
        selectSpace(space.id);
        if (target.membership === "invited") showRoomListPage({invitation:target.id});
        else selectRoom(target.id);
      }).when(!!symbol, el => el.child(symbol));
  }
  render(cx) {
    const prefs = sidebar();
    const roomMap = new Map(rooms().filter(r => r.space || !r.access.tombstone?.replaced).map(r => [r.id, r]));
    const names = {"home-space": prefs.allRoomsInHome ? "All chats" : "Home", "orphans-space": "Other", "video-rooms-space": "Video", "": "All"};
    const spaces = spaceOrder().map(id => roomMap.get(id) || {id, name:names[id]});
    const active = selectedSpace() || (prefs.home ? "home-space" : "");
    const appearance = presentation();
    const t = translator(appearance.language);
    const { colors, fontDelta } = appearance;
    const me = myProfile();
    const accountActions = accountMenuActions();
    const guest = isGuest();
    const expanded = spaceRailExpanded(), toggleLabel = expanded ? "Collapse spaces" : "Expand spaces";
    const {rows, hasMore} = this.spaceTree(spaces, roomMap, expanded);
    const missingFocus = rows.filter(({key}) => !this.spaceFocus.has(key));
    if (missingFocus.length && !this.focusTask) {
      this.focusTask = cx.timer.after(0, cx => {
        for (const {key} of missingFocus) this.spaceFocus.set(key, cx.focus_handle());
        this.focusTask = null; cx.notify();
      });
    }
    const failed = new Set(failedSendRooms());
    const candidates = [...roomMap.values()].map(room => ({...room, failed:failed.has(room.id)}))
      .concat(otherRooms().filter(r => r.membership === "invited"));
    const notifications = new Map();
    for (const {space} of rows) {
      if (!notifications.has(space.id)) {
        notifications.set(space.id, this.spaceNotifications(space, roomMap, candidates, prefs, appearance));
      }
    }
    // When the selected space is hidden inside a collapsed branch, F6 lands
    // on a visible ancestor. Only one path to a shared subspace is the F6 stop.
    let activeRow = rows.find(row => row.space.id === active);
    if (!activeRow && roomMap.has(active)) {
      const ancestors = new Set([active]);
      for (const id of ancestors) {
        activeRow = rows.find(row => row.children.includes(id));
        if (activeRow) break;
        for (const space of roomMap.values()) {
          if (space.space && space.children.includes(id)) ancestors.add(space.id);
        }
      }
    }
    const item = (id, title, index, action) => Button.new(id).accessibility_label(title)
      .track_focus(this.accountItems[index]).justify_start().cursor_pointer().rounded(6).p(6)
      .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => { showAccountMenu(false); action(cx); }).child(title);
    return v_flex().id("space-rail").size_full().bg(colors.rail).border_r(1).border_color(colors.border)
      .on_hover((hovered, cx) => { this.railHovered = hovered; cx.notify(); })
      .when(!!activeRow, el => el.on_action("focus-active-space", () => {
        this.spaceFocus.get(activeRow.key)?.focus();
      }))
       .pl(9).pr(8).pt(12).pb(12).text_color(colors.text).text_size(16 + fontDelta)
         .child(h_flex().relative().flex_none().items_center().h(36).mb(16)
          .when(!expanded, el => el.pl(9)).when(expanded, el => el.pr(16))
          .child(Popover.new("user-menu").open(accountMenuOpen())
            .track_focus(this.accountItems[me && !guest ? 0 : 1])
           .on_open_change(open => showAccountMenu(open))
           .trigger(Button.new("account").items_center().justify_start().gap(8).rounded(8).cursor_pointer().tooltip("Account menu").accessibility_label("Account menu")
             .hover(el => el.bg(colors.selected)).focus(el => el.border(2).border_color(colors.accent))
             .on_click(event => { if (event.source !== "mouse") showAccountMenu(!accountMenuOpen()); })
            .child(avatar(me?.avatar, me?.name || "Account", me?.id || "Account", 36))
            .when(expanded, el => el.max_w(148).child(div().min_w(0).truncate().child(me?.name || "Account"))))
          .content(v_flex().w(220).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
            .on_key_down((event, cx) => {
              if (!["up", "down", "home", "end"].includes(event.key)) return;
              if (event.modifiers.alt || event.modifiers.control || event.modifiers.platform) return;
              const items = this.accountItems.filter((_, index) =>
                 (index !== 0 || !!me && !guest) && (index !== 4 || accountActions.manageAccount && !guest)
                 && (index !== 2 || !guest || accountActions.registration)
                 && (index !== 5 || accountActions.feedback));
              const current = items.findIndex(handle => handle.is_focused());
              const next = event.key === "home" ? 0 : event.key === "end" ? items.length - 1
                : (current + (event.key === "up" ? items.length - 1 : 1)) % items.length;
              items[next].focus(); cx.stop_propagation();
            })
           .child(div().font_semibold().child(me?.name || "Account"))
            .when(!!me && !guest, el => el.child(div().text_size(12).child(me.id))
              .child(item("profile", "My profile", 0, cx => cx.spawn(async () => { await openProfile(me.id); }))))
             .child(item("home-page", "Welcome home", 1, () => openHome()))
               .when(!guest || accountActions.registration, el => el.child(item("link-device", guest ? "Create account" : "Link new device", 2, () => openSettings(guest ? "register" : "linkDevice"))))
              .child(item("security", guest ? "Sign in" : "Security & Privacy", 3, () => openSettings(guest ? "signIn" : "security")))
              .when(accountActions.manageAccount && !guest, el => el.child(item("manage-account", "Manage account", 4, () => openSettings("manageAccount"))))
             .when(accountActions.feedback, el => el.child(item("feedback", "Feedback", 5, () => openSettings("feedback"))))
              .child(item("all-settings", "All settings", 6, () => openSettings()))))
          .child(Button.new("expand-spaces").accessibility_label(toggleLabel).tooltip(toggleLabel)
            .absolute().top(7).right(-8).w(18).h(18).items_center().justify_center().rounded(9)
            .cursor_pointer().bg(colors.listMuted).text_color(colors.rail)
            .opacity(expanded || this.railHovered ? 1 : 0)
            .hover(el => el.opacity(1).bg(colors.text)).focus(el => el.opacity(1).bg(colors.accent))
            .on_click(() => expandSpaceRail(!expanded))
            .child(svg(`shipped/icons/chevron-${expanded ? "left" : "right"}.svg`).w(18).h(18))))
      .child(v_flex().id("space-scroll").flex_1().min_h(0).overflow_y_scrollbar().pb(16)
           .when(!expanded, el => el.mx(-8).px(8))
           .children(rows.map(({space:s, path, key, open, children}) => {
              const home = s.id === "home-space";
              const groupIcon = {"home-space":"home", "orphans-space":"room", "video-rooms-space":"video"}[s.id];
              const icon = groupIcon || s.space, size = path.length > 1 ? 24 : 32;
             const entry = Button.new("space-" + key).accessibility_label(s.name)
              .when(this.spaceFocus.has(key), el => el.track_focus(this.spaceFocus.get(key)))
             .when(expanded, el => el.gap(8)).when(!expanded, el => el.flex_col().items_start())
             .flex_1().min_w(0).justify_start().px(2).py(6).rounded(8).cursor_pointer().text_size((expanded ? 16 : 12) + fontDelta)
             .when(!icon, el => el.min_h(40).justify_center().items_center())
             .bg(s.id === active ? colors.selected : colors.rail).hover(el => el.bg(colors.field))
              .focus(el => el.border(2).border_color(colors.accent))
               .when(icon && !expanded, el => el.flex_none().w(44).h(48).p(0).items_center().justify_center()
                .bg(colors.rail).tooltip(s.name))
               .on_click(() => {
                  this.spaceFocus.get(key)?.focus();
                 selectSpace(s.id);
                 // Opening the narrow list keeps the current chat, even if
                 // its row is outside the chosen space.
                 const room = selectedRoom(), panel = roomPanel();
                 if (window.viewport_size().width <= 768 && room && !roomSearchOpen()
                     && (!panel || panel === "timeline")) focusComposer(room);
               })
                .when(icon, el => el.child(div().w(expanded ? size : 40).h(expanded ? size : 40).flex_none()
                 .rounded(12).p(expanded ? 0 : 4)
                 .when(!expanded && s.id === active, box => box.border(3).border_color(colors.text).p(1))
                 .child(groupIcon ? div().w(32).h(32).rounded(8).p(7).bg(colors.railTile).text_color(colors.listMuted)
                    .child(svg("shipped/icons/" + groupIcon + ".svg").w(18).h(18)) : avatar(s.avatar, s.name, s.id, size, true))))
               .when(!icon || expanded, el => el.child(div().truncate().child(s.name)));
              const indent = expanded ? Math.min(path.length - 1, 4) * 8 : 0;
              const row = h_flex().id("branch-" + key).relative().flex_none().items_center().pl(indent)
               .when(!this.homeOptions && !this.spaceOptions, el => el.key_context("ChatrixSpaceRow"))
               .when(icon && !expanded, el => el.mx(-8).justify_center())
              .on_key_down((e, cx) => {
                if (e.modifiers.alt || e.modifiers.platform || e.modifiers.control || e.modifiers.shift) return;
                let focus;
                if (e.key === "right" && children.length) {
                  if (open) focus = [...path, children[0]];
                  else this.toggleBranch(path, true, cx);
                } else if (e.key === "left") {
                  if (open && children.length) this.toggleBranch(path, false, cx);
                  else if (path.length > 1) focus = path.slice(0, -1);
                } else return;
                if (focus) {
                  const key = JSON.stringify(focus);
                   this.spaceFocus.get(key)?.focus();
                }
                cx.stop_propagation();
              });
            let toggle;
            if (children.length) {
              const label = (open ? "Collapse " : "Expand ") + path.map(id => roomMap.get(id).name).join(" / ");
              toggle = Button.new("toggle-" + key).w(14).flex_none().cursor_pointer().accessibility_label(label).tooltip(label)
                .when(!expanded, el => el.absolute().left(8).top(14).h(20).justify_start())
                .focus(el => el.bg(colors.selected)).on_click((_, cx) => this.toggleBranch(path, !open, cx)).child(open ? "⌄" : "›");
              if (expanded) row.child(toggle);
            }
              return row.child(home ? this.homeContext(entry, prefs, colors, t)
                : s.space ? this.spaceContext(entry, s, key, colors, appearance.developerMode) : entry)
               .when(!expanded && !!toggle, el => el.child(toggle))
               .when(notifications.get(s.id).level > 0, el => el.child(this.notificationBadge(
                 s, notifications.get(s.id), appearance, icon, expanded, indent + (children.length ? 14 : 0) + 2 + size)));
          }))
          .when(hasMore, el => el.child(Button.new("more-spaces").child("More spaces").on_click((_, cx) => {
            this.treeLimit += 128; cx.notify();
          })))
           .when(!!this.treeError, el => el.child(this.treeError))
            .child(h_flex().w_full().flex_none().py(4).when(!expanded, el => el.justify_center())
             .child(Button.new("add-space").accessibility_label("Create space").tooltip("Create a space")
               .h(40).flex_none().rounded(8).items_center().text_color(colors.text).cursor_pointer()
               .when(!expanded, el => el.w(40).justify_center())
               .when(expanded, el => el.w_full().px(11).gap(15).text_size(16 + fontDelta))
               .hover(el => el.bg(colors.selected)).focus(el => el.border(2).border_color(colors.accent))
                .on_click(() => guest ? openSettings("register") : showRoomListPage("createSpace"))
               .child(svg("shipped/icons/add.svg").w(18).h(18).flex_none())
               .when(expanded, el => el.child("Create a space")))))
       .when(hasRoomPanel(), el => el.child(h_flex().w_full().when(!expanded, el => el.justify_center())
         .child(this.threadMenu(appearance, roomMap, expanded))))
       .child(h_flex().w_full().mt(12).when(!expanded, el => el.justify_center())
        .child(this.quickSettings(appearance, expanded)));
  }
}

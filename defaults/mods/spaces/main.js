import { View, div } from "gpui-kit";
import { v_flex, h_flex, Popover } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedSpace, spaceOrder, selectSpace, selectRoom, openSettings, openHome, presentation, sidebar, myProfile, openProfile,
  showRoomListPage, threadActivity, hasRoomPanel, showRoomPanel } from "chatrix";

export default class Spaces extends View {
  threadMenu(colors, roomMap, notificationsOnly) {
    const unread = threadActivity().filter(a => (!notificationsOnly || a.level !== "activity") && roomMap.has(a.room));
    const rows = unread.map(a => {
      const room = roomMap.get(a.room);
      return h_flex().id("threads-" + room.id).items_center().gap(6).p(6).cursor_pointer()
        .hover(el => el.bg(colors.selected)).on_click((_, cx) => {
          this.threads = false; cx.notify(); selectRoom(room.id); showRoomPanel("threads");
        }).child(avatar(room.avatar, room.name, room.id, 28)).child(div().flex_1().child(room.name))
        .child({highlight: "Mention", notification: "Unread", activity: "Activity"}[a.level]);
    });
    return Popover.new("thread-activity").open(!!this.threads)
      .on_open_change((open, cx) => { this.threads = open; cx.notify(); })
      .trigger(div().id("threads").cursor_pointer().text_size(12).accessibility_label("Thread activity centre")
        .text_color(unread.length ? colors.accent : colors.text).child("Threads"))
      .content(v_flex().w(250).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
        .child(div().font_semibold().child("Thread activity"))
        .when(!unread.length, el => el.child(notificationsOnly ? "No thread notifications" : "No unread threads"))
        .child(v_flex().id("thread-rooms").max_h(300).overflow_y_scrollbar().children(rows)));
  }
  render() {
    const prefs = sidebar();
    const roomMap = new Map(rooms().map(r => [r.id, r]));
    const names = {"home-space": prefs.allRoomsInHome ? "All chats" : "Home", "orphans-space": "Other", "video-rooms-space": "Video", "": "All"};
    const spaces = spaceOrder().map(id => roomMap.get(id) || {id, name:names[id]});
    const { colors, fontDelta, threadNotificationsOnly } = presentation();
    const me = myProfile();
    const item = (id, title, action) => div().id(id).cursor_pointer().rounded(6).p(6)
      .hover(el => el.bg(colors.selected)).on_click((_, cx) => { this.menu = false; cx.notify(); action(cx); }).child(title);
    return v_flex().size_full().bg(colors.rail).border_r(1).border_color(colors.border)
       .p(8).gap(8).text_color(colors.text).text_size(16 + fontDelta)
       .child(Popover.new("user-menu").open(!!this.menu)
         .on_open_change((open, cx) => { this.menu = open; cx.notify(); })
         .trigger(div().id("account").cursor_pointer().tooltip("Account menu").accessibility_label("Account menu")
           .child(avatar(me?.avatar, me?.name || "Account", me?.id || "Account", 36)))
         .content(v_flex().w(220).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
           .child(div().font_semibold().child(me?.name || "Account"))
           .when(!!me, el => el.child(div().text_size(12).child(me.id))
             .child(item("profile", "My profile", cx => cx.spawn(async () => { await openProfile(me.id); }))))
            .child(item("home-page", "Welcome home", () => openHome()))
            .child(item("all-settings", "All settings", () => openSettings()))))
      .child(v_flex().id("space-scroll").flex_1().min_h(0).overflow_y_scrollbar().gap(8)
         .children(spaces.map(s => div().id("space-" + s.id).px(2).py(6).rounded(8).cursor_pointer().text_size(12 + fontDelta)
            .bg(s.id === selectedSpace() ? colors.selected : colors.rail).hover(el => el.bg(colors.field))
             .on_click(() => selectSpace(s.id)).when(s.space, el => el.child(avatar(s.avatar, s.name, s.id, 30, true))).child(s.name))))
      .child(div().id("add-space").cursor_pointer().text_size(12).accessibility_label("Create space")
        .on_click(() => showRoomListPage("createSpace")).child("Add"))
       .when(hasRoomPanel(), el => el.child(this.threadMenu(colors, roomMap, threadNotificationsOnly)))
      .child(div().id("settings").cursor_pointer().text_size(12).on_click(() => openSettings()).child("Settings"));
  }
}

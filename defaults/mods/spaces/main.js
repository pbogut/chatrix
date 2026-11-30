import { View, div } from "gpui-kit";
import { v_flex, Popover } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedSpace, selectSpace, openSettings, presentation, sidebar, myProfile, openProfile, showRoomListPage } from "chatrix";

export default class Spaces extends View {
  render() {
    const prefs = sidebar();
    const spaces = [];
    if (prefs.home) spaces.push({id: "home-space", name: prefs.allRoomsInHome ? "All chats" : "Home"});
    if (prefs.orphans) spaces.push({id: "orphans-space", name: "Other"});
    if (prefs.videoRoomsAvailable && prefs.videoRooms) spaces.push({id: "video-rooms-space", name: "Video"});
    if (!prefs.home || !prefs.allRoomsInHome || selectedSpace() === "") spaces.push({id: "", name: "All"});
    spaces.push(...rooms().filter(r => r.space));
    const { colors, fontDelta } = presentation();
    const me = myProfile();
    const item = (id, title, action) => div().id(id).cursor_pointer().rounded(6).p(6)
      .hover(el => el.bg(colors.selected)).on_click((_, cx) => { this.menu = false; cx.notify(); action(cx); }).child(title);
    return v_flex().size_full().bg(colors.panel).border_r(1).border_color(colors.border)
       .p(8).gap(8).text_color(colors.text).text_size(16 + fontDelta)
       .child(Popover.new("user-menu").open(!!this.menu)
         .on_open_change((open, cx) => { this.menu = open; cx.notify(); })
         .trigger(div().id("account").cursor_pointer().tooltip("Account menu").accessibility_label("Account menu")
           .child(avatar(me?.avatar, me?.name || "Account", me?.id || "Account", 36)))
         .content(v_flex().w(220).p(8).gap(4).rounded(8).bg(colors.field).text_color(colors.text)
           .child(div().font_semibold().child(me?.name || "Account"))
           .when(!!me, el => el.child(div().text_size(12).child(me.id))
             .child(item("profile", "My profile", cx => cx.spawn(async () => { await openProfile(me.id); }))))
           .child(item("all-settings", "All settings", () => openSettings()))))
      .child(v_flex().id("space-scroll").flex_1().min_h(0).overflow_y_scrollbar().gap(8)
         .children(spaces.map(s => div().id("space-" + s.id).px(2).py(6).rounded(8).cursor_pointer().text_size(12 + fontDelta)
           .bg(s.id === selectedSpace() ? colors.selected : colors.panel).hover(el => el.bg(colors.field))
             .on_click(() => selectSpace(s.id)).when(s.space, el => el.child(avatar(s.avatar, s.name, s.id, 30, true))).child(s.name))))
      .child(div().id("add-space").cursor_pointer().text_size(12).accessibility_label("Create space")
        .on_click(() => showRoomListPage("createSpace")).child("Add"))
      .child(div().id("settings").cursor_pointer().text_size(12).on_click(() => openSettings()).child("Settings"));
  }
}

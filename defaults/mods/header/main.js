import { View, div, svg } from "gpui-kit";
import { Button, v_flex, h_flex } from "gpui-base";
import { avatar, roomAvatar } from "./avatar.js";
import { compactCount, translator } from "./language.js";
import { hasWidgetPanel, roomListPage, roomWidgets, selectedDmTrust } from "chatrix";
import { rooms, members, selectedRoom, presentation, roomPanel, hasRoomPanel, showRoomPanel, closeRoomPanel, openRoomSettings, roomSearchOpen, showRoomSearch, threadActivity } from "chatrix";

export default class Header extends View {
  render() {
    const room = rooms().find(r => r.id === selectedRoom());
    const { colors, fontDelta, language, showRoomActivity } = presentation();
    const t = translator(language);
    const linked = roomListPage().linkedRoom;
    if (linked) return v_flex().size_full().justify_center().px(16).bg(colors.background).text_color(colors.text)
      .border_b(1).border_color(colors.border).child(div().font_semibold().child(t("Room preview")))
      .child(div().truncate().text_size(12 + fontDelta).child(linked.room));
    const showMembers = room && !room.direct && hasRoomPanel();
    const faces = showMembers && !this.tight ? members(3) : [];
    const coveringSearch = roomSearchOpen() && window.viewport_size().width <= 768;
    const panel = coveringSearch ? null : roomPanel();
    const toggle = page => {
      if (coveringSearch) showRoomSearch(false);
      if (panel === page) closeRoomPanel();
      else if (roomPanel() !== page) showRoomPanel(page);
    };
    const activity = room && !room.muted && threadActivity().find(a => a.room === room.id);
    const threadLabel = activity ? t("Threads") + ": " + ({highlight:"unread mention", notification:"unread notification", activity:"unread replies"}[activity.level]) : t("Threads");
    const button = (id, label) => Button.new(id).cursor_pointer().rounded(6)
      .accessibility_label(label).focus(el => el.bg(colors.selected));
    const iconButton = (id, label, icon, active, action) => button(id, label)
      .tooltip(label).relative().w(32).h(32).rounded(16).flex_none().items_center().justify_center()
      .hover(el => el.bg(colors.selected))
      .text_color(active ? colors.brand : colors.listMuted).on_click(action)
      .child(svg("shipped/icons/" + icon + ".svg").w(24).h(24));
    const indicator = (icon, label, color = colors.infoIcon) => div().id("room-" + icon).role("image")
      .accessibility_label(t(label)).tooltip(t(label)).w(16).h(16).flex_none().text_color(color)
      .child(svg("shipped/icons/" + icon + ".svg").w(16).h(16));
    const trust = room?.direct ? selectedDmTrust() : null;
    const history = room?.access.encrypted ? room.access.history : null;
    const name = (room?.name ?? t("Choose a room")).replace(/[\t\r\n ]+/g, " ");
    const title = h_flex().items_center().gap(6).min_w(0).flex_1()
      .child(div().min_w(0).truncate().font_semibold().text_size(17 + fontDelta).line_height(1.5).child(name))
      .when(!room?.direct && room?.access.join === "public", el => el.child(indicator("public", "Public room")))
      .when(trust === "verified", el => el.child(indicator("verified", "Verified", colors.verifiedIcon)))
      .when(trust === "untrusted", el => el.child(indicator("alert", "Untrusted", colors.untrustedIcon)))
      .when(history === "shared", el => el.child(indicator("history", "New members see history")))
      .when(history === "world_readable", el => el.child(indicator("profile", "Anyone can see history")));
    return h_flex().id("room-header").size_full().items_center().gap(this.tight ? 4 : 12)
      .pl(this.tight ? 8 : 18).pr(this.tight ? 8 : 12).pt(1).bg(colors.background).text_color(colors.text)
      .on_size_change(({width}, cx) => {
        const tight = width < 360;
        if (tight !== this.tight) { this.tight = tight; cx.notify(); }
      })
      .border_b(1).border_color(colors.selected).text_size(16 + fontDelta)
      .when(!!room, el => el.child(button("room-avatar", t("Open room settings")).tab_stop(false).flex_none()
        .on_click(() => openRoomSettings(room.id)).child(roomAvatar(room, 40, colors, t))))
      .child(room && hasRoomPanel() ? button("room-name", t("Room info") + ": " + room.name)
        // Include the header's top padding in the button without moving the text.
        .min_w(0).flex_1().self_stretch().mt(-1).pt(1).justify_start()
        .when(this.tight, el => el.tooltip(room.name))
        .hover(el => el.bg(colors.field)).on_click(() => toggle("info")).child(title)
        // Together with the 12 px gap, leave 64 px before actions. Give space back beside an open panel.
        .child(div().w(52).max_w("25%").flex_none()) : title)
      .when(!!room, el => el.child(iconButton("search", t("Search this room"), "search", roomSearchOpen(),
        () => showRoomSearch(!roomSearchOpen()))))
      .when(!!room && hasRoomPanel(), el => el
        .when(!roomSearchOpen() && hasWidgetPanel() && !!roomWidgets()?.maximised, header => header
          .child(iconButton("widget-chat", t("Chat"), "chat", panel === "timeline", () => toggle("timeline"))
            .when(room.markedUnread || (!room.muted && !!(room.notificationCount || room.mentions || (showRoomActivity && room.unread))), b =>
              b.child(div().absolute().right(3).top(3).w(8).h(8).rounded(4).bg(colors.brand)))))
        .child(iconButton("threads", threadLabel, "threads", panel === "threads", () => toggle("threads"))
          .when(!!activity, d => d.child(div().absolute().right(3).top(3).w(8).h(8).rounded(4)
            .bg(activity.level === "highlight" ? colors.critical : activity.level === "notification" ? colors.brand : colors.muted))))
        .child(iconButton("info", t("Room info"), "room-info", panel === "info", () => toggle("info")))
        .when(showMembers, header => header.child(button("people", language === "pl" ? `${t("Members")}: ${room.activeMemberCount}` : `${room.activeMemberCount} ${room.activeMemberCount === 1 ? "member" : "members"}`)
          .tooltip(t("View room members")).flex_none().min_h(32).rounded(16).px(6).gap(8).items_center().justify_center()
          .text_color(colors.listMuted).font_medium().hover(b => b.bg(colors.selected).text_color(colors.text))
          .when(panel === "people", b => b.bg(colors.activeMembers).text_color(colors.brand).font_semibold())
          .on_click(() => toggle("people"))
          .when(faces.length > 0, pill => pill.child(div().relative().flex_none().w(20 + 12 * (faces.length - 1)).h(20)
            .children(faces.map((member, i) => div().absolute().left(i * 12 - 2).top(-2).p(2).rounded(12).bg(colors.background)
              .child(avatar(member.avatar, member.name, member.id, 20))))))
          .child(div().text_size(13 + fontDelta).child(compactCount(room.activeMemberCount, language))))));
  }
}

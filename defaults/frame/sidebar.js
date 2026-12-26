import { div, svg } from "gpui-kit";
import { Button, Checkbox, h_flex, v_flex } from "gpui-base";

export function sidebarSettings(s, t, navigation, busy, save) {
  const {colors:c, fontDelta:d} = s.presentation;
  const groupsKey = "Spaces.enabledMetaSpaces", roomsKey = "Spaces.allRoomsInHome";
  const groups = s.scopedSettings[groupsKey], rooms = s.scopedSettings[roomsKey];
  const account = groups.accountEffective, home = !!account["home-space"];
  const heading = title => div().role("heading").aria_level(2).accessibility_label(t(title))
    .text_size(20 + d).line_height(`${25 + d}px`).font_bold().child(t(title));
  const description = text => div().role("paragraph").accessibility_label(text).child(text)
    .text_color(c.muted).text_size(13 + d).line_height(`${20 + d}px`);
  const reset = (title, action, key) => Button.new("reset-" + action + key).accessibility_label(t(title))
    .disabled(busy).cursor_pointer().rounded(4).justify_start().font_medium().underline()
    .text_size(15 + d).hover(el => el.bg(c.field)).focus(el => el.bg(c.selected))
    .on_click((_, cx) => save(cx, action, key, "")).child(t(title));
  const choice = (key, title, help, checked, {disabled, icon, device} = {}) => {
    const locked = busy || !!disabled;
    const color = locked ? c.awayIcon : checked ? c.brand : c.secondaryIcon;
    const control = Checkbox.new((device ? "device-" : "account-") + key)
      .accessibility_label(t(title), help).checked(!!checked).disabled(locked)
      .on_change((value, cx) => save(cx, device ? "appearance" : "accountPreference", key, value))
      .flex().items_center().gap(12).rounded(4)
      .when(!locked, el => el.cursor_pointer().hover(el => el.bg(c.field)).focus(el => el.bg(c.selected)))
      .child(div().w(20).h(20).flex_none().rounded(4).border(1).border_color(color)
        .when(!!checked, box => box.bg(color).text_color(c.background).child(svg("shipped/icons/check.svg").w(18).h(18))))
      .child(h_flex().flex_1().min_w(0).items_center().gap(8).font_medium().text_size(15 + d)
        .line_height(`${22 + d}px`).text_color(locked ? c.secondaryIcon : c.text)
        .when(!!icon, el => el.child(svg(`shipped/icons/${icon}.svg`).w(15 + d).h(15 + d).flex_none()))
        .child(t(title)));
    return v_flex().gap(4).flex_none().child(control)
      .child(description(help).ml(32).when(locked, el => el.text_color(c.secondaryIcon)));
  };

  // Keep the scrollbar gutter on the controls. The introduction uses the full text column.
  const page = v_flex().id("sidebar-page").h_full().overflow_y_scrollbar()
    .child(h_flex().mr(14).mt(14).mb(5).flex_none().items_center().justify_between().flex_wrap().gap(8)
      .child(heading("Spaces to show")).child(navigation))
    .child(description(t("Spaces are ways to group rooms and people. Alongside the spaces you're in, you can use some pre-built ones too."))
      .max_w(648).text_size(15 + d).line_height(`${23 + d}px`).mb(23))
    .child(v_flex().mr(14).flex_none().gap(16)
      .child(choice("home-space", "Home", t("Home is useful for getting an overview of everything."),
        home, {disabled:home, icon:"home"}))
      .child(choice(roomsKey, "Show all rooms", t("Show all your rooms in Home, even if they're in a space."),
        rooms.accountEffective, {disabled:!home}).ml(24))
      .child(choice("orphans-space", "Rooms outside of a space",
        t("Group all your rooms that aren't part of a space in one place."), account["orphans-space"]))
      .when(s.sidebar.videoRoomsAvailable, el => el.child(choice("video-rooms-space", "Video rooms and conferences",
        t("Group all private video rooms and conferences.") +
          (s.sidebar.guestCalls ? " " + t("In conferences you can invite people outside of matrix.") : ""),
        account["video-rooms-space"], {icon:"video"})))
      .when(home && rooms.account != null, el => el.child(reset("Restore default rooms in Home", "accountPreference", roomsKey))));

  const deviceHome = !!groups.effective["home-space"];
  if (deviceHome || rooms.device != null || groups.device != null) {
    page.child(v_flex().mr(14).flex_none().mt(24).pt(16).border_t(1).border_color(c.border).gap(8)
      .child(heading("This device"))
      .child(description(t(groups.device == null ? "The choices above apply to your account."
        : "The choices above apply to your account. This device uses a separate group list.")))
      .when(groups.device != null, el => el.child(reset("Use account sidebar groups", "appearance", groupsKey)))
      .when(deviceHome || rooms.device != null, el => el.child(choice(roomsKey, "Show all rooms in Home on this device",
        t(rooms.device == null ? "Using your account setting." : "This device overrides your account setting."),
        rooms.effective, {device:true, disabled:!deviceHome})))
      .when(rooms.device != null, el => el.child(reset("Use account rooms in Home", "appearance", roomsKey))));
  }
  return page;
}

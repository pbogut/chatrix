import { div, image, svg } from "gpui-kit";
import { Button } from "gpui-base";
import { thumbnail, avatarFallback, connection } from "chatrix";

export function avatar(ref, name, id, size, square = false) {
  const asset = ref && thumbnail(ref, size);
  const radius = size * (square ? 0.25 : 0.5);
  const box = div().flex().flex_none().w(size).h(size).items_center().justify_center()
    .rounded(radius).overflow_hidden();
  if (asset) return box.child(image(asset).size_full().rounded(radius));
  const fallback = avatarFallback(id, name || id);
  return box.bg(fallback.background).text_color(fallback.foreground).font_bold()
    .text_size(Math.min(60, Math.round(size * 0.5625))).child(fallback.initial);
}

export function widgetAvatar({avatar, type}, size = 24) {
  const asset = avatar && thumbnail(avatar, 20);
  const box = div().flex_none().w(size).h(size).rounded(size / 2).overflow_hidden();
  if (asset) return box.child(image(asset).size_full().rounded(size / 2));
  const [icon, color] = type.includes("jitsi") ? ["video", "#5abff2"]
    : /meeting|calendar/.test(type) ? ["calendar", "#ff5b55"]
    : /pad|doc|calc/.test(type) ? ["files", "#fcc639"]
    : type.includes("clock") ? ["clock", "#17191c"] : ["public", "#5198ff"];
  return box.bg(color).text_color("#ffffff").when(icon !== "public", el => el.p(3))
    .child(svg(`shipped/icons/${icon}.svg`).size_full());
}

export function roomAvatar(room, size, colors, t, rowBackground) {
  const picture = avatar(room.avatar, room.name, room.dmPartner || room.id, size, room.space);
  if (rowBackground) {
    const decoration = room.lowPriority ? ["low-priority", "This is a low priority room", colors.secondaryIcon]
      : room.callRoom ? ["video", "This room is a video room", colors.secondaryIcon]
      : room.access?.join === "public" ? ["public", "This room is public", colors.infoIcon] : null;
    if (decoration) {
      const [icon, label, color] = decoration;
      return div().relative().flex_none().w(size).h(size).child(picture)
        .child(div().absolute().right(-10).bottom(0).rounded(10).p(2).bg(rowBackground)
          .child(div().id("decoration-" + room.id).role("image").accessibility_label(t(label)).tooltip(t(label))
            .w(16).h(16).text_color(color).child(svg("shipped/icons/" + icon + ".svg").w(16).h(16))));
    }
  }
  return withPresence(picture, room.id, room.dmPresence, size, colors, t, rowBackground);
}

export function memberAvatar(member, name, colors, t) {
  const picture = avatar(member.avatar, name, member.id, 32);
  return withPresence(picture, member.id, member.presence, 32, colors, t, null, name);
}

export function presenceLabel(state, t) {
  return t({online:"Online", unavailable:"Away", offline:"Offline", busy:"Busy"}[state]);
}

function withPresence(picture, id, state, size, colors, t, rowBackground, name) {
  if (!state || connection() !== "online") return picture;
  const label = presenceLabel(state, t);
  const color = state === "online" ? colors.onlineIcon : state === "unavailable" ? colors.awayIcon : colors.secondaryIcon;
  const background = name ? colors.panel : rowBackground || colors.background;
  const icon = div().id("presence-" + id).role("image").accessibility_label(name ? `${name}: ${label}` : label).tooltip(label)
    .w(8).h(8).rounded(4)
    .when(state === "offline", el => el.border(1).border_color(color))
    .when(state !== "offline", el => el.bg(color))
    .when(state === "busy", el => el.flex().items_center().justify_center()
      .child(div().w(4).h(2).bg(background)));
  // The list cuts a 12 px circle out of the picture. The header keeps the dot inside it.
  return div().relative().flex_none().w(size).h(size).child(picture)
    .child(rowBackground ? div().absolute().right(-6).bottom(0).rounded(6).p(2).bg(rowBackground).child(icon)
      : div().absolute().right(name ? -2 : 0).bottom(2).rounded(4).bg(background).child(icon));
}

// A row can have another primary action, such as playing a recording or voting.
export function senderAvatar(row, name, size, colors, t) {
  const label = t("View sender profile: {name}", {name});
  return Button.new("sender-" + row.id).item_action("sender:" + row.sender)
    .accessibility_label(label).tooltip(label).cursor_pointer().flex_none().w(size).h(size).rounded(size / 2)
    .focus(el => el.border(2).border_color(colors.accent))
    .child(avatar(row.avatar, name, row.sender, size));
}

export function senderName(row, name, fontDelta) {
  const label = name.includes(row.sender) ? name : `${name} (${row.sender})`;
  return Button.new("name-" + row.id).item_action("sender:" + row.sender).tab_stop(false)
    .accessibility_label(label).tooltip(label).cursor_pointer().min_w(0).max_w_full().justify_start()
    .text_color(avatarFallback(row.sender, name).foreground).text_size(15 + fontDelta).font_semibold()
    .hover(el => el.underline()).child(div().truncate().child(name));
}

export function addPhotoButton(id, label, face, colors) {
  return Button.new(id).accessibility_label(label).tooltip(label).cursor_pointer().relative().w(52).h(52).rounded(26)
    .focus(el => el.border(2).border_color(colors.accent)).child(face)
    .child(div().absolute().bottom(-6).right(-6).rounded(13).p(5).bg(colors.background).text_color(colors.muted)
      .child(svg("shipped/icons/camera.svg").w(16).h(16)));
}

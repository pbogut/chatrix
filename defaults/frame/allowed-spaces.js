import { div, image, svg } from "gpui-kit";
import { Checkbox, Input, InputState, ScrollHandle, h_flex, v_flex } from "gpui-base";
import { accessSpaces, thumbnail } from "account";

function spaceName(room, size, c) {
  const photo = room.avatar && thumbnail(room.avatar);
  return h_flex().min_w(0).max_w_full().items_center().gap(8)
    .child(photo ? image(photo).w(size).h(size).flex_none().rounded(6)
      : h_flex().w(size).h(size).flex_none().rounded(6).bg(c.field).items_center().justify_center()
        .child(Array.from(room.name)[0] || "#"))
    .child(div().min_w(0).truncate().tooltip(room.name).child(room.name));
}

export function authorisedSpaces(id, allowed, c, statusLabel) {
  const known = new Map(accessSpaces(id, false).filter(r => r.space).map(r => [r.id, r]));
  const shown = allowed.map(id => known.get(id)).filter(Boolean).slice(0, 4);
  const more = allowed.length - shown.length;
  return v_flex().gap(6)
    .child(statusLabel("Authorised spaces").font_semibold())
    .child(h_flex().items_center().gap(16).flex_wrap()
      .children(shown.map(room => spaceName(room, 32, c).role("status").accessibility_label(room.name)))
      .when(more > 0, el => el.child(statusLabel(shown.length ? `& ${more} more`
        : more === 1 ? "Currently, one space has been authorised" : `Currently, ${more} spaces have been authorised`))));
}

export class ManageSpaces {
  constructor(id, active, allowed, space) {
    const rooms = accessSpaces(id, true);
    const known = new Map(rooms.map(r => [r.id, r]));
    const joined = rooms.filter(r => r.space && r.children && r.id !== id);
    this.selected = new Set(allowed);
    if (!this.selected.size && joined.some(r => r.id === active)) this.selected.add(active);

    // Follow every parent, including collapsed branches and cycles, once per opening.
    const parents = new Map();
    for (const room of joined) {
      for (const child of room.children) {
        if (!parents.has(child)) parents.set(child, []);
        parents.get(child).push(room.id);
      }
    }
    const ancestors = new Set([id]);
    for (const child of ancestors) {
      for (const parent of parents.get(child) || []) ancestors.add(parent);
    }
    const choices = new Set(joined.map(r => r.id));
    const other = [...this.selected].filter(id => !choices.has(id)).map(id => known.get(id) || {id, name:id});
    this.groups = [
      [space ? "Spaces you know that contain this space" : "Your spaces that contain this room",
        joined.filter(r => ancestors.has(r.id))],
      ["Other spaces you are not member of", other, "These are likely ones other room admins are a part of."],
      ["Your spaces that do not contain this room", joined.filter(r => !ancestors.has(r.id))],
    ];
    this.scroll = ScrollHandle.new();
    this.query = InputState.new({placeholder:"Search spaces"});
    this.query.on("change", (_, cx) => { this.scroll.scroll_to_y(0); cx.notify(); });
    this.query.focus();
  }

  render(name, p, button, statusLabel, {busy, error, cancel, confirm}) {
    const c = p.colors, query = this.query.value().trim().toLowerCase();
    const results = v_flex().id("space-results").flex_1().min_h(0).gap(4).pr(14)
      .overflow_y_scrollbar().track_scroll(this.scroll);
    let found = false;
    for (const [title, rooms, hint] of this.groups) {
      const matches = rooms.filter(r => r.name.toLowerCase().includes(query));
      if (!matches.length) continue;
      found = true;
      results.child(div().pt(12).text_size(12 + p.fontDelta).text_color(c.muted)
        .font_semibold().role("heading").accessibility_label(title).child(title));
      if (hint) results.child(statusLabel(hint).bg(c.field).p(8).rounded(8));
      for (const room of matches) {
        const checked = this.selected.has(room.id);
        const members = `${room.members} member${room.members === 1 ? "" : "s"}`;
        const counts = members + (room.rooms ? ` · ${room.rooms} room${room.rooms === 1 ? "" : "s"}` : "");
        results.child(Checkbox.new("allow-" + room.id).checked(checked).accessibility_label(room.name)
          .disabled(busy || !confirm).cursor_pointer().flex().items_center().gap(10).p(6).rounded(6)
          .hover(el => el.bg(c.field)).focus(el => el.bg(c.selected))
          .on_change((value, cx) => {
            if (value) this.selected.add(room.id); else this.selected.delete(room.id);
            cx.notify();
          })
          .child(div().w(18).h(18).flex_none().rounded(4).border(1).border_color(c.muted)
            .when(checked, el => el.child(svg("shipped/icons/check.svg").size_full())))
          .child(v_flex().min_w(0).gap(2).text_size(15 + p.fontDelta)
            .child(spaceName(room, 20, c))
            .when(room.members != null, el => el.child(statusLabel(counts).text_size(12 + p.fontDelta)))));
      }
    }
    if (!found) results.child(statusLabel("No results"));
    return h_flex().size_full().justify_center().bg(c.background)
      .child(v_flex().w(520).max_w_full().h_full().p(20).gap(12).text_color(c.text).text_size(16 + p.fontDelta)
        .key_context("ChatrixManageSpaces").on_action("cancel-spaces", (_, cx) => cancel(cx))
        .child(div().font_semibold().text_size(23 + p.fontDelta).child("Manage spaces"))
        .child(statusLabel(`Spaces where members can join ${name} without an invitation.`))
        .child(h_flex().gap(6)
          .child(Input.new(this.query).accessibility_label("Search spaces").flex_1().min_w(0).h(36)
            .p(7).rounded(5).bg(c.field).text_color(c.text))
          .when(!!this.query.value(), el => el.child(button("clear-spaces", "Clear search", cx => {
            this.query.set_value(""); this.query.focus(); cx.notify();
          }))))
        .child(results)
        .when(!this.selected.size, el => el.child(statusLabel("You're removing all authorised spaces. Access will default to invite only")
          .bg(c.field).p(8).rounded(8)))
        .when(!confirm, el => el.child(statusLabel("Your role cannot change who can join.")))
        .when(!!error, el => el.child(statusLabel(error)))
        .child(h_flex().gap(8).justify_end()
          .child(button("cancel-spaces", "Cancel", cancel).disabled(busy))
          .when(!!confirm, el => el.child(button("confirm-spaces", "Confirm", confirm).disabled(busy)))));
  }
}

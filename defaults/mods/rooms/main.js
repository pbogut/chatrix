import { View, div } from "gpui-kit";
import { v_flex, h_flex, Input, InputState } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, selectedSpace, selectRoom, presentation, otherRooms,
  createRoom, searchRooms, joinRoom, knockRoom, leaveRoom, forgetRoom } from "chatrix";

export default class Rooms extends View {
  init() {
    this.query = InputState.new({placeholder: "Name, room ID or alias"});
    this.query.on("submit", (_, cx) => this.search(cx, false));
    this.query.on("change", (_, cx) => { this.page = null; cx.notify(); });
    this.encrypted = true;
  }
  run(cx, work) {
    if (this.busy) return;
    this.busy = true; this.notice = ""; cx.notify();
    cx.spawn(async cx => {
      try { await work(); } catch (e) { this.notice = String(e); }
      this.busy = false; cx.notify();
    });
  }
  search(cx, more) {
    const query = this.query.value().trim(), previous = more ? this.page : null;
    this.run(cx, async () => {
      const page = await searchRooms(query, previous?.next ?? "");
      if (query !== this.query.value().trim()) return;
      if (previous) page.rooms = previous.rooms.concat(page.rooms);
      this.page = page;
    });
  }
  join(cx, id) {
    this.run(cx, async () => { await joinRoom(id); this.manage = false; });
  }
  directory(root, colors) {
    const button = (id, title, act) => div().id(id).p(5).rounded(5).bg(colors.field)
      .hover(el => el.bg(colors.selected)).cursor_pointer().on_click((_, cx) => act(cx)).child(title);
    const value = () => this.query.value().trim();
    const other = otherRooms();
    const confirm = (id, label, action) => button("remove-" + id,
      this.confirm === id ? "Confirm " + label.toLowerCase() : label, cx => {
        if (this.confirm !== id) { this.confirm = id; cx.notify(); return; }
        this.run(cx, async () => { await action(id); this.confirm = null; });
      });
    return root.child(v_flex().id("directory-scroll").size_full().overflow_y_scrollbar().gap(6)
      .child(button("back", "Back to rooms", cx => { this.manage = false; cx.notify(); }))
      .child(Input.new(this.query).w_full().h(36).p(5).bg(colors.field))
      .child(button("search", "Search public rooms", cx => this.search(cx, false)))
      .child(button("join", "Join by ID or alias", cx => this.join(cx, value())))
      .child(button("knock", "Request to join", cx => this.run(cx, async () => {
        await knockRoom(value(), ""); this.notice = "Join requested";
      })))
      .when(!!this.page, el => el.child(div().font_semibold().child(this.page.rooms.length ? "Public rooms" : "No matching rooms"))
        .children(this.page.rooms.map(r => button("found-" + r.id, r.name || r.alias || r.id, cx => {
          if (r.joinRule === "knock" || r.joinRule === "knock_restricted") {
            this.run(cx, async () => { await knockRoom(r.id, ""); this.notice = "Join requested"; });
          } else this.join(cx, r.id);
        })))
        .when(!!this.page.next, d => d.child(button("more", "More results", cx => this.search(cx, true)))))
      .child(div().font_semibold().child("Create room"))
      .child(button("visibility", this.public ? "Public and listed" : "Private", cx => { this.public = !this.public; cx.notify(); }))
      .child(button("encryption", this.encrypted ? "Encryption: on" : "Encryption: off", cx => { this.encrypted = !this.encrypted; cx.notify(); }))
      .child(button("create", "Create with this name", cx => this.run(cx, async () => {
        await createRoom(value(), !!this.public, this.encrypted); this.manage = false;
      })))
      .when(other.length > 0, el => el.child(div().font_semibold().child("Invitations and past rooms"))
        .children(other.map(r => v_flex().id(r.id).gap(2).child(div().child(r.name))
          .when(r.membership === "invited", d => d.child(button("accept-" + r.id, "Accept", cx => this.join(cx, r.id))))
          .child(r.membership === "left" ? confirm(r.id, "Forget", forgetRoom)
            : confirm(r.id, r.membership === "invited" ? "Decline" : "Withdraw request", leaveRoom)))))
      .when(!!selectedRoom(), el => el.child(div().font_semibold().child("Current room"))
        .child(div().child(rooms().find(r => r.id === selectedRoom())?.name ?? selectedRoom()))
        .child(confirm(selectedRoom(), "Leave room", leaveRoom)))
      .child(div().text_size(12).child(this.busy ? "Working…" : this.notice ?? "")));
  }
  render() {
    const joined = rooms();
    const { colors, compact, fontDelta } = presentation();
    const space = joined.find(r => r.id === selectedSpace());
    const visible = joined.filter(r => !r.space && (!space || space.children.includes(r.id)));
    const root = v_flex().id("room-list").size_full().bg(colors.panel).text_color(colors.text)
      .border_r(1).border_color(colors.border).text_size(16 + fontDelta).p(12);
    if (this.manage) return this.directory(root, colors);
    const invites = otherRooms().filter(r => r.membership === "invited").length;
    return root.child(h_flex().items_center().gap(4).py(12)
      .child(div().flex_1().font_semibold().child(space?.name ?? "All rooms"))
      .child(div().id("directory").cursor_pointer().text_size(13).text_color(colors.accent)
        .on_click((_, cx) => { this.manage = true; this.confirm = null; cx.notify(); })
        .child(invites ? `Manage (${invites})` : "Manage")))
      .child(v_flex().id("room-scroll").min_h(0).overflow_y_scrollbar().gap(3)
         .children(visible.map(r => h_flex().id(r.id).items_center().gap(8).cursor_pointer().p(compact ? 3 : 6).rounded(6)
           .bg(r.id === selectedRoom() ? colors.selected : colors.panel).hover(el => el.bg(colors.selected))
           .on_click(() => selectRoom(r.id)).child(avatar(r.avatar, r.name, r.id, 32)).child(r.name))))
       .when(!visible.length, e => e.child(div().text_color(colors.muted).child("No joined rooms")));
  }
}

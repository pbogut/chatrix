import { View, div, list } from "gpui-kit";
import { v_flex, h_flex, Input, InputState, Scrollbar } from "gpui-base";
import { avatar } from "./avatar.js";
import { rooms, selectedRoom, selectedSpace, selectRoom, presentation, connection, sidebar, otherRooms,
  createRoom, searchRooms, joinRoom, knockRoom, leaveRoom, forgetRoom, setFavourite, setLowPriority, markUnread } from "chatrix";

export default class Rooms extends View {
  init() {
    this.query = InputState.new({placeholder: "Name, room ID or alias"});
    this.query.on("submit", (_, cx) => this.search(cx, false));
    this.query.on("change", (_, cx) => { this.page = null; cx.notify(); });
    this.encrypted = true;
    this.filter = "";
    this.find = InputState.new({placeholder: "Search rooms"});
    this.find.on("change", (_, cx) => cx.notify());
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
    const { colors, compact, fontDelta, messagePreviews } = presentation();
    const group = selectedSpace(), space = joined.find(r => r.id === group);
    const { allRoomsInHome } = sidebar();
    const parents = new Set(joined.filter(r => r.space).flatMap(s => s.children));
    const inSpace = r => {
      if (group === "home-space") return allRoomsInHome || r.direct || !parents.has(r.id);
      if (group === "orphans-space") return !r.direct && !parents.has(r.id);
      if (group === "video-rooms-space") return r.callRoom;
      return !space || space.children.includes(r.id);
    };
    const text = this.find.value().trim().toLowerCase();
    const unread = r => r.markedUnread || r.unread > 0;
    const matches = r => {
      switch (this.filter) {
        case "Unreads": return unread(r);
        case "People": return r.direct;
        case "Rooms": return !r.direct;
        case "Mentions": return r.mentions > 0;
        case "Favourites": return r.favourite;
        default: return true;
      }
    };
    const visible = joined.filter(r => !r.space && inSpace(r)
      && matches(r) && (!text || r.name.toLowerCase().includes(text) || r.id.toLowerCase().includes(text)))
      .sort((a, b) => Number(b.favourite) - Number(a.favourite) || Number(a.lowPriority) - Number(b.lowPriority)
        || b.timestamp - a.timestamp || a.name.localeCompare(b.name));
    const root = v_flex().id("room-list").size_full().bg(colors.panel).text_color(colors.text)
      .border_r(1).border_color(colors.border).text_size(16 + fontDelta).p(12);
    if (this.manage) return this.directory(root, colors);
    const invites = otherRooms().filter(r => r.membership === "invited").length;
    const target = joined.find(r => r.id === this.contextRoom);
    const chip = (label, selected, act) => div().id(label).px(7).py(3).rounded(10)
      .text_size(12 + fontDelta).border(1).border_color(colors.border).bg(selected ? colors.selected : colors.panel)
      .cursor_pointer().hover(el => el.bg(colors.field)).on_click((_, cx) => act(cx)).child(label);
    const action = (title, command) => chip(title, false, cx => this.run(cx, async () => {
      await command(); this.contextRoom = null;
    }));
    const id = "room-scroll-" + selectedSpace() + "-" + this.filter;
    const selected = selectedRoom();
    const row = i => {
      const r = visible[i];
      const badge = r.mentions ? `@${r.mentions}` : r.unread ? String(r.unread) : r.markedUnread ? "●" : "";
      return h_flex().id(r.id).items_center().gap(8).cursor_pointer().p(compact ? 3 : 6).rounded(6)
        .bg(r.id === selected ? colors.selected : colors.panel).hover(el => el.bg(colors.selected))
        .child(avatar(r.avatar, r.name, r.dmPartner || r.id, 32))
        .child(v_flex().flex_1().min_w(0)
          .child(div().truncate().when(unread(r), el => el.font_semibold()).child(r.name))
          .when(messagePreviews && !!r.preview, el => el.child(div().truncate().text_size(12 + fontDelta)
            .text_color(colors.muted).child(r.preview))))
        .when(!!badge, el => el.child(div().text_size(12 + fontDelta).text_color(colors.accent).child(badge)));
    };
    return root.child(h_flex().items_center().gap(4).py(12)
      .child(div().flex_1().font_semibold().child(space?.name ?? (group === "home-space" ? (allRoomsInHome ? "All chats" : "Home")
        : group === "orphans-space" ? "Rooms outside of a space" : group === "video-rooms-space" ? "Video rooms and conferences" : "All rooms")))
      .child(div().id("directory").cursor_pointer().text_size(13).text_color(colors.accent)
        .on_click((_, cx) => { this.manage = true; this.confirm = null; cx.notify(); })
        .child(invites ? `Manage (${invites})` : "Manage")))
      .child(Input.new(this.find).w_full().h(32).px(8).rounded(6).bg(colors.field))
      .when(connection() === "syncing", el => el.child(div().text_color(colors.muted).child("Loading rooms…")))
      .when(connection() === "offline", el => el.child(div().text_color(colors.muted).child("Offline")))
      .child(h_flex().flex_wrap().gap(3).py(6).children(["Unreads","People","Rooms","Mentions","Favourites"].map(
        name => chip(name, this.filter === name, cx => { this.filter = this.filter === name ? "" : name; cx.notify(); }))))
      .when(!!target, el => el.child(v_flex().p(5).gap(3)
        .child(div().font_semibold().child(target.name))
        .child(action(target.favourite ? "Unfavourite" : "Favourite", () => setFavourite(target.id, !target.favourite)))
        .child(action(target.lowPriority ? "Restore priority" : "Low priority", () => setLowPriority(target.id, !target.lowPriority)))
        .child(action(unread(target) ? "Mark as read" : "Mark unread", () => markUnread(target.id, !unread(target))))
        .child(chip("Close", false, cx => { this.contextRoom = null; this.notice = ""; cx.notify(); }))))
      .when(!!this.notice && !!target, el => el.child(div().text_size(12).child(this.notice)))
      .when(!visible.length, el => el.child(div().text_color(colors.muted).child(text || this.filter ? "No matching rooms" : "No joined rooms")))
      .child(div().relative().flex_1().min_h(0)
        .child(list(id, visible.length, i => visible[i].id, row).size_full()
          .on_item_click((id, cx) => { this.contextRoom = null; selectRoom(id); cx.notify(); })
          .on_item_secondary_click((id, _, cx) => { this.contextRoom = id; this.notice = ""; cx.notify(); }))
        .child(Scrollbar.vertical(id).absolute().inset_0()));
  }
}

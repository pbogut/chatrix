import { div, list, svg } from "gpui-kit";
import { Button, h_flex, v_flex } from "gpui-base";
import { directoryNetworks, directoryServers, selectDirectoryServer, searchRooms, rooms, otherRooms,
  isGuest, joinRoom, knockRoom, openMatrixLink, openSettings, selectRoomSearchResult, selectSpace, showRoomSwitcher, presentation } from "chatrix";
import { avatar } from "./avatar.js";
import { visibleDirectoryRooms } from "./spaces.js";

export class PublicDirectory {
  constructor(filter, input) {
    this.filter = filter;
    this.kind = filter === "Public spaces" ? "space" : "room";
    this.input = input;
    this.reset();
  }
  reset() {
    this.page = this.sources = null;
    this.index = 0;
    this.error = "";
  }
  back() {
    if (!this.sources) return false;
    this.sources = null; this.index = 0; this.error = "";
    return true;
  }
  sourcesMenu(cx) {
    if (this.busy) return;
    if (this.back()) { this.input.focus(); cx.notify(); return; }
    const sources = this.sources = [];
    this.index = 0; this.error = ""; this.input.focus(); cx.notify();
    cx.spawn(async cx => {
      try { sources.push(...await directoryNetworks()); }
      catch (error) { if (this.sources === sources) this.error = String(error); }
      if (this.sources === sources) cx.notify();
    });
  }
  search(cx, more = false) {
    if (this.busy) return;
    const {home, selected} = directoryServers(), query = this.input.value().trim();
    const previous = more ? this.page : null;
    if (this.page?.pending && this.page.server === selected) return;
    if (more && (!previous?.next || previous.server !== selected)) return;
    // Keep More selected until the response arrives. Repeated Enter must
    // never activate the last room on the previous page.
    const page = this.page = {server:selected, pending:true, rooms:previous?.rooms ?? [], next:previous?.next};
    this.sources = null; this.error = ""; this.input.focus(); cx.notify();
    if (!more) this.index = 0;
    const network = home === selected ? this.network?.id ?? "" : "";
    cx.spawn(async cx => {
      try {
        const result = await searchRooms(query, previous?.next ?? "", network, selected, this.kind);
        if (this.page !== page || directoryServers().selected !== selected) return;
        const unique = new Map(page.rooms.map(r => [r.id, r]));
        for (const room of result.rooms) unique.set(room.id, room);
        page.rooms = [...unique.values()];
        page.next = result.next;
      } catch (error) {
        if (this.page !== page || directoryServers().selected !== selected) return;
        this.error = String(error); this.page = previous;
      }
      page.pending = false; cx.notify();
    });
  }
  entries() {
    const {home, selected, configured, personal} = directoryServers();
    // Another device can remove the directory while this picker is open.
    if (this.server !== selected) {
      if (this.server) this.reset();
      this.server = selected;
    }
    if (this.sources) {
      return [{id:home, server:home, name:`Matrix (${home})`},
        ...[...configured, ...personal].map(server => ({id:server, name:server, server})),
        ...this.sources.map(network => ({id:"network:" + network.id, name:network.name, server:home, network}))];
    }
    if (this.page?.server !== selected) return [];
    const joined = new Set(rooms().map(room => room.id));
    const requested = new Set(otherRooms().filter(r => r.membership === "knocked").map(r => r.id));
    const entries = visibleDirectoryRooms(this.page.rooms, presentation().showNsfwPublicRooms).map(room => {
      const knock = ["knock", "knock_restricted"].includes(room.joinRule);
      const action = joined.has(room.id) ? "View" : requested.has(room.id) ? "Join requested"
        : knock ? "Ask to join" : isGuest() || room.worldReadable ? "View" : "Join";
      return {id:room.id, name:room.name || room.alias || room.id, room, action};
    });
    if (this.page.next) entries.push({id:"more", more:true});
    this.index = Math.min(this.index, Math.max(0, entries.length - 1));
    return entries;
  }
  move(offset, cx) {
    const count = this.entries().length;
    if (count) this.index = (this.index + offset + count) % count;
    cx.notify();
  }
  submit(cx, id) {
    if (this.busy) return;
    const entries = this.entries();
    const row = id ? entries.find(r => r.id === id) : entries[this.index];
    if (!row) {
      if (!id && !entries.length && !this.page?.pending) this.search(cx);
      return;
    }
    if (row.more) return this.search(cx, true);
    if (row.action === "Join requested") return;
    if (row.action === "Ask to join" && isGuest()) {
      this.input.focus();
      return openSettings("register");
    }
    const server = this.page?.server;
    this.busy = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try {
        if (row.server) {
          await selectDirectoryServer(row.server);
          this.network = row.network;
          this.reset();
        } else if (row.action === "Ask to join") {
          await knockRoom(row.id, "", server);
        } else {
          if (row.action === "Join") await joinRoom(row.id, server);
          if (rooms().some(room => room.id === row.id)) {
            if (row.room.roomType !== "m.space") {
              this.busy = false;
              return selectRoomSearchResult(row.id);
            }
            selectSpace(row.id);
          } else {
            await openMatrixLink("https://matrix.to/#/" + encodeURIComponent(row.id) + "?via=" + encodeURIComponent(server));
          }
          showRoomSwitcher(false);
          return;
        }
      } catch (error) { this.error = String(error); }
      this.busy = false; this.input.focus(); cx.notify();
    });
  }
  render({colors, fontDelta, lowBandwidth}, t) {
    const {home, selected} = directoryServers();
    const source = selected === home && this.network ? this.network.name : selected;
    const rows = this.entries(), current = this.page?.server === selected;
    const search = t(this.kind === "space" ? "Search public spaces" : "Search public rooms");
    const status = this.error || (this.busy ? t("Working…") : this.sources || !current ? ""
      : this.page.pending ? t("Searching…")
      : rows.length ? t("Results: {count}", {count:rows.length - Number(!!this.page.next)})
      : t(this.kind === "space" ? "No matching spaces" : "No matching rooms"));
    const button = (id, label) => Button.new(id).accessibility_label(label).cursor_pointer().disabled(!!this.busy)
      .h(34).px(8).rounded(8).gap(4).items_center().hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected));
    return v_flex().flex_1().min_h(0).p(16).gap(8)
      .child(h_flex().items_center().gap(4)
        .child(button("source", t("Directory: {name}", {name:source})).flex_1().min_w(0).bg(colors.field)
          .on_click((_, cx) => this.sourcesMenu(cx)).child(div().truncate().child(source))
          .child(svg("shipped/icons/chevron-down.svg").w(16).h(16)))
        .child(button("search", search).bg(colors.button).text_color(colors.buttonText)
          .on_click((_, cx) => this.search(cx)).child(t("Search"))))
      .when(!!status, el => el.child(div().role("status").accessibility_label(status).text_size(12 + fontDelta)
        .text_color(this.error ? colors.critical : colors.muted).child(status)))
      .when(!!rows.length, el => el.child(list("public-directory", rows.length, i => rows[i].id, i => {
        const {id, name, room, action} = rows[i];
        const label = room ? `${t(action)}: ${name}` : name ?? t("More results");
        const row = Button.new(id).item_action(id).accessibility_label(label).cursor_pointer()
          .justify_start().items_center().w_full().gap(8).px(4).rounded(8)
          .bg(i === this.index ? colors.eventCard : colors.background).hover(el => el.bg(colors.selected));
        if (!room) return row.h(36 + fontDelta).disabled(!!rows[i].more && this.page.pending)
          .child(div().truncate().child(label));
        return row.h(60 + fontDelta * 2)
          .child(avatar(lowBandwidth ? null : room.avatar, name, id, 32, room.roomType === "m.space"))
          .child(v_flex().flex_1().min_w(0).child(div().truncate().child(name))
            .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted)
              .child((room.members === 1 ? t("1 member") : t("{count} Members", {count:room.members}))
                + " · " + (room.alias || room.topic || id))))
          .child(div().flex_none().px(8).py(4).rounded(16).border(1).border_color(colors.buttonBorder).child(t(action)));
      }, {scrollTo:this.index}).flex_1().min_h(0).w_full().on_item_click((id, cx) => this.submit(cx, id))));
  }
}

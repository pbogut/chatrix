import { div, list, svg } from "gpui-kit";
import { Button, h_flex, v_flex } from "gpui-base";
import { directoryNetworks, directoryServers, selectDirectoryServer, searchRooms, rooms, otherRooms,
  isGuest, joinRoom, knockRoom, openMatrixLink, openSettings, plainMatrixLinks, selectRoomSearchResult, showRoomListPage, showRoomSwitcher, presentation } from "chatrix";
import { avatar } from "./avatar.js";
import { visibleDirectoryRooms } from "./spaces.js";

export const icons = {"Public spaces":"space", "Public rooms":"room", People:"profile", Messages:"chat", "Join {alias}":"room", "Start a group chat":"group"};

export function keycap(key, {colors, fontDelta}) {
  return h_flex().flex_none().w(18 + fontDelta).h(19 + fontDelta).items_center().justify_center()
    .text_size(12 + fontDelta).line_height(`${15 + fontDelta}px`).rounded(6).bg(colors.selected).text_color(colors.muted).child(key);
}

export function advertisesAlias(room, query) {
  return room.canonicalAlias === query || room.altAliases.includes(query);
}

export function joinableAlias(query) {
  if (!query.startsWith("#")) return false;
  const link = plainMatrixLinks(query)[0];
  return link?.start === 0 && link.end === query.length && !rooms().some(room => advertisesAlias(room, query));
}

export function otherFilters(current) {
  const filters = ["Public spaces", "Public rooms"];
  if (!isGuest()) filters.push("People");
  return filters.filter(filter => filter !== current);
}

export function searchHeading(query, {colors, fontDelta}, t) {
  const label = query ? t('Use "{query}" to search', {query}) : t("Search for");
  return div().truncate().text_size(12 + fontDelta).line_height(`${15 + fontDelta}px`)
    .font_semibold().text_color(colors.muted).mb(8).child(label);
}

export function filterButton(action, selected, prefs, t, alias) {
  const {colors, fontDelta} = prefs;
  const label = t(action, {alias});
  return Button.new(action).accessibility_label(label)
    .w_full().flex_none().h(36 + fontDelta).px(4).gap(8).justify_start().items_center().rounded(8).cursor_pointer()
    .when(selected, row => row.bg(colors.eventCard))
    .hover(row => row.bg(colors.field)).focus(row => row.bg(colors.selected))
    .child(svg(`shipped/icons/${icons[action] || "search"}.svg`)
      .w(24).h(24).flex_none().text_color(colors.muted)).child(div().flex_1().min_w(0).truncate().child(label))
    .when(selected, row => row.child(keycap("↵", prefs)));
}

export class PublicDirectory {
  constructor(filter, input, switchFilter) {
    this.filter = filter;
    this.switchFilter = switchFilter;
    this.kind = filter === "Public spaces" ? "space" : "room";
    this.input = input;
    this.reset();
  }
  reset() {
    this.page = this.sources = null;
    this.cursor = null;
    this.error = "";
  }
  back() {
    if (!this.sources) return false;
    this.sources = null; this.cursor = null; this.error = "";
    return true;
  }
  sourcesMenu(cx) {
    if (this.busy) return;
    if (this.back()) { this.input.focus(); cx.notify(); return; }
    const sources = this.sources = [];
    this.cursor = null; this.error = ""; this.input.focus(); cx.notify();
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
    this.cursor = more ? "more" : null;
    const network = home === selected ? this.network?.id ?? "" : "";
    cx.spawn(async cx => {
      try {
        const result = await searchRooms(query, previous?.next ?? "", network, selected, this.kind);
        if (this.page !== page || directoryServers().selected !== selected) return;
        const unique = new Map(page.rooms.map(r => [r.id, r]));
        for (const room of result.rooms) unique.set(room.id, room);
        page.rooms = [...unique.values()];
        page.next = result.next;
        if (previous && this.cursor === "more") {
          const added = page.rooms.slice(previous.rooms.length);
          const first = visibleDirectoryRooms(added, presentation().showNsfwPublicRooms)[0];
          this.cursor = first?.id ?? (page.next ? "more" : null);
        }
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
    return entries;
  }
  options() {
    const entries = this.entries(), query = this.input.value().trim();
    // Element omits other searches when browsing an unfiltered directory.
    const filters = query && !this.sources ? otherFilters(this.filter) : [];
    const rows = entries.slice();
    if (!this.sources && joinableAlias(query)) rows.push({id:"alias", alias:query});
    if (filters.length) rows.push({id:"create", create:true});
    rows.push(...filters.map(filter => ({id:filter, filter})));
    // Enter submits a fresh query even when the only visible options
    // are other filters. Arrow keys can explicitly select those options.
    // Keep an explicit selection by ID when a network response inserts
    // results ahead of a filter or a synced preference hides a room.
    const index = this.cursor === null ? (entries.length ? 0 : -1) : rows.findIndex(row => row.id === this.cursor);
    return {rows, index, entries:entries.length, query};
  }
  move(offset, cx) {
    const {rows, index} = this.options();
    if (!rows.length) return;
    const next = index < 0 ? (offset < 0 ? rows.length - 1 : 0) : (index + offset + rows.length) % rows.length;
    this.cursor = rows[next].id;
    cx.notify();
  }
  submit(cx, id) {
    if (this.busy) return;
    const {rows, index, entries, query} = this.options();
    const row = id ? rows.find(r => r.id === id) : rows[index];
    if (!row) {
      if (!id && !entries && !this.page?.pending) this.search(cx);
      return;
    }
    if (row.filter) return this.switchFilter(row.filter, cx);
    if (row.create) {
      if (isGuest()) return openSettings("register");
      const lower = query.toLowerCase(), first = String.fromCodePoint(lower.codePointAt(0));
      showRoomListPage({createPublicRoom:{name:first.toUpperCase() + lower.slice(first.length)}});
      return showRoomSwitcher(false);
    }
    if (row.more) return this.search(cx, true);
    if (row.action === "Join requested") return;
    if (row.action === "Ask to join" && isGuest()) {
      this.input.focus();
      return openSettings("register");
    }
    if (row.alias) return this.switchFilter("Join {alias}", cx);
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
            this.busy = false;
            return selectRoomSearchResult(row.id);
          }
          await openMatrixLink("https://matrix.to/#/" + encodeURIComponent(row.id) + "?via=" + encodeURIComponent(server));
          showRoomSwitcher(false);
          return;
        }
      } catch (error) { this.error = String(error); }
      this.busy = false; this.input.focus(); cx.notify();
    });
  }
  render(prefs, t, blurred) {
    const {colors, fontDelta, lowBandwidth} = prefs;
    const {home, selected} = directoryServers();
    const source = selected === home && this.network ? this.network.name : selected;
    const {rows, index, entries, query} = this.options(), current = this.page?.server === selected;
    const search = t(this.kind === "space" ? "Search public spaces" : "Search public rooms");
    const status = this.error || (this.busy ? t("Working…") : this.sources || !current ? ""
      : this.page.pending ? t("Searching…")
      : entries ? t("Results: {count}", {count:entries - Number(!!this.page.next)})
      : t(this.kind === "space" ? "No matching spaces" : "No matching rooms"));
    const button = (id, label) => Button.new(id).accessibility_label(label).cursor_pointer().disabled(!!this.busy)
      .h(24 + fontDelta).px(8).rounded(8).gap(4).items_center().hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected));
    const summary = status || t("Suggestions");
    return v_flex().flex_1().min_h(0).p(16).gap(8)
      .child(h_flex().flex_none().items_center().gap(4).text_size(12 + fontDelta).text_color(colors.muted)
        .child(div().role("status").accessibility_label(summary).font_semibold().child(this.error ? t("Search") : summary))
        .child(button("source", t("Directory: {name}", {name:source})).flex_1().min_w(0).justify_end()
          .tooltip(source)
          .on_click((_, cx) => this.sourcesMenu(cx)).child(div().truncate().child(source))
          .child(svg("shipped/icons/chevron-down.svg").flex_none().w(14).h(14)))
        .child(button("search", search).flex_none().bg(colors.button).text_color(colors.buttonText)
          .on_click((_, cx) => this.search(cx)).child(t("Search"))))
      .when(!!this.error, el => el.child(div().text_size(12 + fontDelta).text_color(colors.critical).child(this.error)))
      // Reapply scrollTo when More becomes the first appended room at
      // the same numeric position, after GPUI discards the old heights.
      .when(!!rows.length, el => el.child(list("public-directory-" + (this.page?.rooms.length ?? 0), rows.length, i => "row/" + rows[i].id, i => {
        const {id, name, room, action, filter, create, alias} = rows[i];
        const selected = i === index && !this.busy && !blurred;
        if (alias) return filterButton("Join {alias}", selected, prefs, t, alias).item_action(id);
        if (create) {
          const label = t("Create new room");
          return v_flex().pt(24)
            .child(div().text_size(12 + fontDelta).line_height(`${15 + fontDelta}px`).font_semibold()
              .text_color(colors.muted).child(t("Some results may be hidden")))
            .child(div().mt(8).text_color(colors.listMuted)
              .child(t("If you can't find the room you're looking for, ask for an invite or create a new room.")))
            .child(h_flex().mt(12).ml(4).child(Button.new(id).item_action(id).accessibility_label(label)
              .h(30 + fontDelta).px(8).gap(4).items_center().rounded(16).border(1).border_color(colors.buttonBorder)
              .cursor_pointer().font_semibold().when(selected, el => el.bg(colors.selected))
              .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
              .child(svg("shipped/icons/room.svg").w(16).h(16)).child(label)));
        }
        if (filter) {
          const option = filterButton(filter, selected, prefs, t).item_action(id);
          return rows[i-1].create ? v_flex().pt(28).child(searchHeading(query, prefs, t)).child(option) : option;
        }
        const label = room ? `${t(action)}: ${name}` : name ?? t("More results");
        const row = Button.new(id).item_action(id).accessibility_label(label).cursor_pointer()
          .justify_start().items_center().w_full().gap(8).px(4).rounded(8)
          .bg(selected ? colors.eventCard : colors.background).hover(el => el.bg(colors.selected));
        if (!room) return row.h(36 + fontDelta).disabled(!!rows[i].more && this.page.pending)
          .child(div().flex_1().min_w(0).truncate().child(label))
          .when(selected && !this.page?.pending, el => el.child(keycap("↵", prefs)));
        const primary = action === "Join" || action === "Ask to join";
        const address = room.alias || id;
        return row.h(56 + fontDelta * 2).pr(8).pt(6).items_start()
          .child(avatar(lowBandwidth ? null : room.avatar, name, id, 24, room.roomType === "m.space"))
          .child(v_flex().flex_1().min_w(0)
            .child(h_flex().h(24 + fontDelta).items_center().gap(8)
              .child(div().min_w(0).when(address !== name, el => el.max_w("60%")).truncate().child(name))
              .when(address !== name, line => line.child(div().flex_1().min_w(0).truncate()
                .text_size(12 + fontDelta).text_color(colors.muted).child(address))))
            .child(div().truncate().text_size(12 + fontDelta).text_color(colors.muted)
              .child((room.members === 1 ? t("1 Member") : t("{count} Members", {count:room.members}))
                + (room.topic ? " · " + room.topic : ""))))
          .when(selected && action !== "Join requested", el => el.child(keycap("↵", prefs).mt(9).mr(4)))
          .child(h_flex().flex_none().mt(2).min_w(72).h(33 + fontDelta).px(12).rounded(18).font_semibold()
            .items_center().justify_center()
            .when(primary, el => el.bg(colors.text).text_color(colors.background))
            .when(!primary, el => el.border(1).border_color(colors.buttonBorder)).child(t(action)));
      }, {scrollTo:Math.max(index, 0)}).flex_1().min_h(0).w_full()
        .on_item_click((id, cx) => id.startsWith("row/") ? this.input.focus() : this.submit(cx, id))));
  }
}

import { View, div, list, svg } from "gpui-kit";
import { Button, Input, InputState, h_flex, v_flex } from "gpui-base";
import { rooms, selectedRoom, selectRoom, recentRoomSearches, recentlyViewedRooms, selectRoomSearchResult, clearRecentRoomSearches, showRoomSwitcher, presentation } from "chatrix";
import { avatar } from "./avatar.js";
import { matchesChat } from "./spaces.js";
import { roomListPage, showRoomSearch } from "chatrix";
import { translator } from "./language.js";

export default class Switcher extends View {
  init(_, cx) {
    this.input = InputState.new({});
    this.index = 0;
    this.input.on("change", (_, cx) => { this.index = 0; cx.notify(); });
    this.input.on("submit", () => {
      const {rows, recentCount} = this.results();
      if (rows[this.index]) this.choose(rows[this.index].id, this.index < recentCount);
      else if (this.index === rows.length && this.canSearchMessages()) this.searchMessages();
    });
    cx.bind_keys(["up", "down", "escape"].map(key => ({
      keystroke:key, action:"switcher-" + key, context:"RoomSwitcher",
    })));
  }
  results() {
    const query = this.input.value().trim().toLowerCase(), current = selectedRoom();
    const available = rooms().filter(r => matchesChat(r, query))
      .sort((a, b) => Number(a.id === current) - Number(b.id === current) || b.timestamp - a.timestamp);
    if (query) return {rows:available, recentCount:0, viewed:[]};
    const recent = recentRoomSearches();
    const matches = recent.map(id => available.find(r => r.id === id)).filter(Boolean);
    const viewed = recentlyViewedRooms().filter(id => id !== current).map(id => available.find(r => r.id === id)).filter(Boolean);
    return {rows:matches.concat(available.filter(r => !recent.includes(r.id))), recentCount:matches.length, viewed};
  }
  choose(id, recent) {
    if (recent || this.input.value().trim()) selectRoomSearchResult(id);
    else selectRoom(id);
  }
  canSearchMessages() {
    return !!selectedRoom() && !roomListPage().linkedRoom;
  }
  searchMessages() {
    showRoomSearch(true, this.input.value().trim());
  }
  render() {
    const {colors, fontDelta, language} = presentation(), {rows, recentCount, viewed} = this.results();
    const t = translator(language), messages = this.canSearchMessages();
    const count = rows.length + Number(messages);
    this.index = Math.max(0, Math.min(this.index, count - 1));
    this.input.set_placeholder(t("Room, person, alias or Matrix ID"));
    if (!this.opened) { this.opened = true; this.input.focus(); }
    const move = (offset, cx) => {
      if (count) this.index = (this.index + offset + count) % count;
      cx.notify();
    };
    return v_flex().w_full().key_context("RoomSwitcher").gap(8).p(12).rounded(10)
      .bg(colors.panel).border(1).border_color(colors.border).text_color(colors.text).text_size(16 + fontDelta)
      .on_action("switcher-up", (_, cx) => move(-1, cx)).on_action("switcher-down", (_, cx) => move(1, cx))
      .on_action("switcher-escape", () => showRoomSwitcher(false))
      .child(h_flex().items_center().child(div().flex_1().font_semibold().child(t("Jump to room")))
        .child(Button.new("close").accessibility_label(t("Close room switcher")).child(t("Close")).on_click(() => showRoomSwitcher(false))))
      .child(Input.new(this.input).accessibility_label(t("Find a room")).w_full().h(36).px(6).rounded(5).bg(colors.field))
      .when(viewed.length > 0, el => el.child(div().font_semibold().child(t("Recently viewed")))
        .child(h_flex().id("recently-viewed").w_full().h(64 + fontDelta).gap(16).overflow_x_scrollbar()
          .children(viewed.map(r => Button.new("viewed-" + r.id).w(58).min_w(58).rounded(6).p(4)
            .accessibility_label(t("Recently viewed: {name}", {name:r.name})).tooltip(r.name).cursor_pointer()
            .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
            .on_click(() => selectRoom(r.id)).child(v_flex().w_full().items_center().gap(4)
              .child(avatar(r.avatar, r.name, r.dmPartner || r.id, 32))
              .child(div().max_w_full().truncate().text_size(12 + fontDelta).child(r.name)))))))
      .when(!!recentCount, el => el.child(h_flex().items_center()
        .child(div().flex_1().font_semibold().child(t("Recent searches")))
        .child(Button.new("clear-recent").accessibility_label(t("Clear recent searches")).disabled(!!this.clearing)
          .on_click((_, cx) => {
            this.clearing = true; this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try { await clearRecentRoomSearches(); this.index = 0; this.input.focus(); }
              catch (error) { this.error = String(error); }
              this.clearing = false; cx.notify();
            });
          }).child(t("Clear")))))
      .when(!!this.error, el => el.child(this.error))
      .when(!rows.length, el => el.child(t("No matching rooms")))
      .when(!!rows.length, el => el.child(list("switch-results", rows.length, i => rows[i].id, i => {
        const r = rows[i];
        const row = Button.new(r.id).item_action(r.id).w_full().justify_start().items_center().gap(8).p(5).rounded(5).cursor_pointer()
          .bg(i === this.index ? colors.selected : colors.panel)
          .accessibility_label(t(i < recentCount ? "Open recent result {name}" : "Open {name}", {name:r.name}))
          .child(avatar(r.avatar, r.name, r.dmPartner || r.id, 28)).child(div().truncate().child(r.name))
          .when(!!r.dmPartner && r.activeMemberCount <= 2 && !!this.input.value().trim(), el =>
            el.child(div().flex_1().min_w(0).truncate().text_size(12 + fontDelta).text_color(colors.muted).child(r.dmPartner)));
        return recentCount && i === recentCount ? v_flex().child(div().font_semibold().child(t("Rooms"))).child(row) : row;
      }, {scrollTo:this.index < rows.length ? this.index : null}).w_full().h(Math.min(rows.length * 46, 260))
        .on_item_click(id => this.choose(id, rows.slice(0, recentCount).some(room => room.id === id)))))
      .when(messages, el => el.child(Button.new("messages").accessibility_label(t("Messages"))
        .w_full().h(40).px(8).gap(12).justify_start().items_center().rounded(6).cursor_pointer()
        .when(this.index === rows.length, row => row.bg(colors.selected))
        .hover(row => row.bg(colors.field)).focus(row => row.bg(colors.selected))
        .on_click(() => this.searchMessages())
        .child(svg("shipped/icons/chat.svg").w(20).h(20).text_color(colors.muted)).child(t("Messages"))));
  }
}

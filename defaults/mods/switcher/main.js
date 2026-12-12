import { View, div, list } from "gpui-kit";
import { Button, Input, InputState, h_flex, v_flex } from "gpui-base";
import { rooms, selectedRoom, selectRoom, recentRoomSearches, recentlyViewedRooms, selectRoomSearchResult, clearRecentRoomSearches, showRoomSwitcher, presentation } from "chatrix";
import { avatar } from "./avatar.js";

export default class Switcher extends View {
  init(_, cx) {
    this.input = InputState.new({placeholder:"Room name, alias or Matrix ID"});
    this.index = 0;
    this.input.on("change", (_, cx) => { this.index = 0; cx.notify(); });
    this.input.on("submit", () => {
      const {rows, recentCount} = this.results();
      if (rows[this.index]) this.choose(rows[this.index].id, this.index < recentCount);
    });
    cx.bind_keys(["up", "down", "escape"].map(key => ({
      keystroke:key, action:"switcher-" + key, context:"RoomSwitcher",
    })));
  }
  results() {
    const query = this.input.value().trim().toLowerCase(), current = selectedRoom();
    const available = rooms().filter(r => !r.space && !r.access.tombstone?.replaced && [r.name, r.id, r.canonicalAlias, r.dmPartner]
      .some(value => value && value.toLowerCase().includes(query)))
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
  render() {
    const {colors, fontDelta} = presentation(), {rows, recentCount, viewed} = this.results();
    this.index = Math.max(0, Math.min(this.index, rows.length - 1));
    if (!this.opened) { this.opened = true; this.input.focus(); }
    const move = (offset, cx) => {
      if (rows.length) this.index = (this.index + offset + rows.length) % rows.length;
      cx.notify();
    };
    return v_flex().key_context("RoomSwitcher").gap(8).p(12).rounded(10)
      .bg(colors.panel).border(1).border_color(colors.border).text_color(colors.text).text_size(16 + fontDelta)
      .on_action("switcher-up", (_, cx) => move(-1, cx)).on_action("switcher-down", (_, cx) => move(1, cx))
      .on_action("switcher-escape", () => showRoomSwitcher(false))
      .child(h_flex().items_center().child(div().flex_1().font_semibold().child("Jump to room"))
        .child(Button.new("close").accessibility_label("Close room switcher").child("Close").on_click(() => showRoomSwitcher(false))))
      .child(Input.new(this.input).accessibility_label("Find a room").h(36).px(6).rounded(5).bg(colors.field))
      .when(viewed.length > 0, el => el.child(div().font_semibold().child("Recently viewed"))
        .child(h_flex().id("recently-viewed").w_full().h(64 + fontDelta).gap(16).overflow_x_scrollbar()
          .children(viewed.map(r => Button.new("viewed-" + r.id).w(58).min_w(58).rounded(6).p(4)
            .accessibility_label("Recently viewed: " + r.name).tooltip(r.name).cursor_pointer()
            .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
            .on_click(() => selectRoom(r.id)).child(v_flex().w_full().items_center().gap(4)
              .child(avatar(r.avatar, r.name, r.dmPartner || r.id, 32))
              .child(div().max_w_full().truncate().text_size(12 + fontDelta).child(r.name)))))))
      .when(!!recentCount, el => el.child(h_flex().items_center()
        .child(div().flex_1().font_semibold().child("Recent searches"))
        .child(Button.new("clear-recent").accessibility_label("Clear recent searches").disabled(!!this.clearing)
          .on_click((_, cx) => {
            this.clearing = true; this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try { await clearRecentRoomSearches(); this.index = 0; this.input.focus(); }
              catch (error) { this.error = String(error); }
              this.clearing = false; cx.notify();
            });
          }).child("Clear"))))
      .when(!!this.error, el => el.child(this.error))
      .when(!rows.length, el => el.child("No matching rooms"))
      .when(!!rows.length, el => el.child(list("switch-results", rows.length, i => rows[i].id, i => {
        const r = rows[i];
        const row = Button.new(r.id).item_action(r.id).w_full().justify_start().items_center().gap(8).p(5).rounded(5).cursor_pointer()
          .bg(i === this.index ? colors.selected : colors.panel)
          .accessibility_label((i < recentCount ? "Open recent result " : "Open ") + r.name)
          .child(avatar(r.avatar, r.name, r.dmPartner || r.id, 28)).child(div().truncate().child(r.name));
        return recentCount && i === recentCount ? v_flex().child(div().font_semibold().child("Rooms")).child(row) : row;
      }, {scrollTo:this.index}).h(Math.min(rows.length * 46, 260))
        .on_item_click(id => this.choose(id, rows.slice(0, recentCount).some(room => room.id === id)))));
  }
}

import { View, div, list, svg } from "gpui-kit";
import { Button, Input, InputState, Textarea, TextareaState, h_flex, v_flex } from "gpui-base";
import { rooms, selectedRoom, selectRoom, recentRoomSearches, recentlyViewedRooms, selectRoomSearchResult, clearRecentRoomSearches, showRoomSwitcher, presentation } from "chatrix";
import { avatar } from "./avatar.js";
import { matchesChat } from "./spaces.js";
import { roomListPage, showRoomSearch, contacts, isGuest, members, myProfile, cachedPeople, searchPeople, startDM, roomCreationPolicy } from "chatrix";
import { translator } from "./language.js";

export default class Switcher extends View {
  init(_, cx) {
    this.input = InputState.new({});
    this.message = TextareaState.new();
    this.message.set_auto_grow(1, 4);
    this.message.set_submit_on_enter(true);
    this.message.on("change", (_, cx) => cx.notify());
    this.message.on("submit", (event, cx) => {
      if (event.shift) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.message.replace("\n");
      else this.send(cx);
    });
    this.input.on("change", (_, cx) => { this.reset(); cx.notify(); });
    this.input.on("submit", (_, cx) => {
      const {rows, recentCount, actions} = this.results();
      const index = this.selection(rows, actions);
      if (rows[index]) this.choose(rows[index], index < recentCount, cx);
      else this.action(actions[index - rows.length], cx);
    });
    cx.bind_keys(["up", "down", "escape"].map(key => ({
      keystroke:key, action:"switcher-" + key, context:"RoomSwitcher",
    })));
  }
  reset() {
    this.index = this.lookup = null;
    this.error = "";
  }
  selection(rows, actions) {
    // Keep Enter on Messages when no room matches, even with other filters available.
    const initial = !rows.length && actions.includes("Messages") ? actions.indexOf("Messages") : 0;
    return Math.max(0, Math.min(this.index ?? initial, rows.length + actions.length - 1));
  }
  results() {
    const query = this.input.value().trim().toLowerCase(), current = selectedRoom();
    const joined = rooms();
    if (this.people) {
      const labels = contacts(), taken = new Set([myProfile()?.id]), rows = [];
      const directory = new Map(this.lookup?.results?.map(p => [p.id, p]));
      for (const r of joined) {
        if (!r.dmPartner || r.activeMemberCount > 2 || !matchesChat(r, "")) continue;
        taken.add(r.dmPartner);
        if (directory.has(r.dmPartner) || matchesChat(r, query)) rows.push(r);
      }
      const add = p => {
        if (taken.has(p.id)) return;
        const name = labels[p.id] || p.name;
        if (query && !directory.has(p.id) && ![p.id, p.name, name].some(s => s.toLowerCase().includes(query))) return;
        taken.add(p.id);
        rows.push({id:p.id, name, avatar:p.avatar, person:true});
      };
      for (const p of members()) add(p);
      for (const p of this.people.cached ?? []) add(p);
      for (const p of directory.values()) add(p);
      for (const [id, name] of Object.entries(labels)) add({id, name});
      return {rows, recentCount:0, viewed:[], actions:query ? ["Search user directory"] : []};
    }
    const actions = isGuest() ? [] : ["People"];
    if (this.canSearchMessages()) actions.push("Messages");
    const available = joined.filter(r => matchesChat(r, query))
      .sort((a, b) => Number(a.id === current) - Number(b.id === current) || b.timestamp - a.timestamp);
    if (query) return {rows:available, recentCount:0, viewed:[], actions};
    const recent = recentRoomSearches();
    const matches = recent.map(id => available.find(r => r.id === id)).filter(Boolean);
    const viewed = recentlyViewedRooms().filter(id => id !== current).map(id => available.find(r => r.id === id)).filter(Boolean);
    return {rows:matches.concat(available.filter(r => !recent.includes(r.id))), recentCount:matches.length, viewed, actions};
  }
  choose(row, recent, cx) {
    if (row.person) {
      this.person = row;
      this.message.set_value("");
      this.message.focus(); cx.notify();
    } else if (recent || this.input.value().trim()) selectRoomSearchResult(row.id);
    else selectRoom(row.id);
  }
  canSearchMessages() {
    return !!selectedRoom() && !roomListPage().linkedRoom;
  }
  action(action, cx) {
    const query = this.input.value().trim();
    if (action === "Messages") return showRoomSearch(true, query);
    if (action === "People") {
      const people = this.people = {};
      this.reset(); this.input.focus(); cx.notify();
      cx.spawn(async cx => {
        try { people.cached = await cachedPeople(); }
        catch (error) { if (this.people === people) this.error = String(error); }
        if (this.people === people) cx.notify();
      });
    } else if (action === "Search user directory" && query && !this.lookup?.busy) {
      const lookup = this.lookup = {busy:true};
      this.error = ""; this.input.focus(); cx.notify();
      cx.spawn(async cx => {
        try { lookup.results = await searchPeople(query); }
        catch (error) { if (this.lookup === lookup) this.error = String(error); }
        if (this.lookup === lookup) { lookup.busy = false; this.index = null; cx.notify(); }
      });
    }
  }
  back(cx) {
    if (this.sending) return;
    if (this.person) { this.person = null; this.error = ""; }
    else if (this.people) { this.people = false; this.reset(); }
    else return showRoomSwitcher(false);
    this.input.focus(); cx.notify();
  }
  send(cx) {
    const body = this.message.value();
    if (!this.person || this.sending || !body.trim()) return;
    this.sending = true; this.error = ""; cx.notify();
    const request = startDM(this.person.id, body);
    cx.spawn(async cx => {
      try { await request; }
      catch (error) { this.sending = false; this.error = String(error); cx.notify(); }
    });
  }
  render() {
    const {colors, fontDelta, language, lowBandwidth} = presentation(), t = translator(language);
    const root = v_flex().w_full().key_context("RoomSwitcher").gap(8).p(12).rounded(10)
      .bg(colors.panel).border(1).border_color(colors.border).text_color(colors.text).text_size(16 + fontDelta)
      .on_action("switcher-escape", (_, cx) => this.back(cx));
    const back = label => Button.new("back").accessibility_label(t(label)).cursor_pointer().disabled(!!this.sending)
      .on_click((_, cx) => this.back(cx)).child(t(label));
    if (this.person) {
      const p = this.person, encrypted = roomCreationPolicy().direct.enabled;
      const placeholder = t(encrypted ? "Send a message…" : "Send an unencrypted message…");
      this.message.set_placeholder(placeholder);
      return root.child(back("Back to People"))
        .child(h_flex().items_center().gap(8).child(avatar(lowBandwidth ? null : p.avatar, p.name, p.id, 32))
          .child(v_flex().min_w(0).child(div().truncate().font_semibold().child(p.name)).child(div().child(p.id))))
        .child(div().text_size(14 + fontDelta).text_color(colors.muted).child(t("Sending your first message invites this person.")))
        .child(Textarea.new(this.message).accessibility_label(placeholder).w_full().min_h(40).px(6).bg(colors.field).disabled(!!this.sending))
        .when(!!this.error, el => el.child(this.error))
        .child(Button.new("send").accessibility_label(t("Send message to {name}", {name:p.id}))
          .disabled(!!this.sending || !this.message.value().trim()).bg(colors.button).text_color(colors.buttonText)
          .p(8).rounded(6).cursor_pointer().on_click((_, cx) => this.send(cx)).child(t("Send")));
    }
    const {rows, recentCount, viewed, actions} = this.results();
    const count = rows.length + actions.length, index = this.selection(rows, actions);
    this.input.set_placeholder(t(this.people ? "Name or Matrix ID" : "Room, person, alias or Matrix ID"));
    if (!this.opened) { this.opened = true; this.input.focus(); }
    const move = (offset, cx) => {
      if (count) this.index = (index + offset + count) % count;
      cx.notify();
    };
    return root
      .on_action("switcher-up", (_, cx) => move(-1, cx)).on_action("switcher-down", (_, cx) => move(1, cx))
      .child(h_flex().items_center().gap(8).when(this.people, el => el.child(back("Back to rooms")))
        .child(div().flex_1().font_semibold().child(t(this.people ? "People" : "Jump to room")))
        .child(Button.new("close").accessibility_label(t("Close room switcher")).child(t("Close")).on_click(() => showRoomSwitcher(false))))
      .child(Input.new(this.input).accessibility_label(t(this.people ? "Name or Matrix ID" : "Find a room")).w_full().h(36).px(6).rounded(5).bg(colors.field))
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
      .when(this.lookup?.busy || !rows.length, el => el.child(div().role("status")
        .child(t(this.lookup?.busy ? "Searching…" : this.people ? "No matching people" : "No matching rooms"))))
      .when(!!rows.length, el => el.child(list("switch-results", rows.length, i => rows[i].id, i => {
        const r = rows[i];
        const row = Button.new(r.id).item_action(r.id).w_full().justify_start().items_center().gap(8).p(5).rounded(5).cursor_pointer()
          .bg(i === index ? colors.selected : colors.panel).hover(el => el.bg(colors.field))
          .accessibility_label(r.person ? t("Message {id}", {id:r.id}) : t(i < recentCount ? "Open recent result {name}" : "Open {name}", {name:r.name}))
          .child(avatar(lowBandwidth ? null : r.avatar, r.name, r.dmPartner || r.id, 28)).child(div().truncate().child(r.name))
          .when(r.person || !!r.dmPartner && r.activeMemberCount <= 2 && (this.people || !!this.input.value().trim()), el =>
            el.child(div().flex_1().min_w(0).truncate().text_size(12 + fontDelta).text_color(colors.muted).child(r.dmPartner || r.id)));
        return recentCount && i === recentCount ? v_flex().child(div().font_semibold().child(t("Rooms"))).child(row) : row;
      }, {scrollTo:index < rows.length ? index : null}).w_full().h(Math.min(rows.length * 46, 260))
        .on_item_click((id, cx) => {
          const i = rows.findIndex(row => row.id === id);
          if (i >= 0) this.choose(rows[i], i < recentCount, cx);
        })))
      .children(actions.map((action, i) => Button.new(action).accessibility_label(t(action))
        .w_full().h(40).px(8).gap(12).justify_start().items_center().rounded(6).cursor_pointer()
        .when(index === rows.length + i, row => row.bg(colors.selected))
        .hover(row => row.bg(colors.field)).focus(row => row.bg(colors.selected))
        .on_click((_, cx) => this.action(action, cx))
        .child(svg("shipped/icons/" + (action === "People" ? "profile" : action === "Messages" ? "chat" : "search") + ".svg")
          .w(20).h(20).text_color(colors.muted)).child(t(action))));
  }
}

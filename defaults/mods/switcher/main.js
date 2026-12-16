import { View, div, list, svg } from "gpui-kit";
import { Button, Input, InputState, ScrollHandle, Textarea, TextareaState, h_flex, v_flex } from "gpui-base";
import { rooms, selectedRoom, selectRoom, recentRoomSearches, recentlyViewedRooms, selectRoomSearchResult, clearRecentRoomSearches, showRoomSwitcher, presentation } from "chatrix";
import { avatar, roomAvatar } from "./avatar.js";
import { matchesChat, matchesRoomAddress, roomGroupName } from "./spaces.js";
import { joinRoom, openSettings, selectSpace, spaceOrder, sidebar } from "chatrix";
import { roomListPage, showRoomSearch, contacts, isGuest, members, myProfile, cachedPeople, searchPeople, startDM, startGroupChat, roomCreationPolicy, failedSendRooms } from "chatrix";
import { translator } from "./language.js";
import { ResultMenu, roomButtons } from "./options.js";
import { PublicDirectory, advertisesAlias, filterButton, icons, joinableAlias, keycap, otherFilters, searchHeading } from "./directory.js";

function oneToOne(room) {
  return !!room.dmPartner && room.activeMemberCount <= 2 && matchesChat(room, "");
}

function roomBadge(room, failed, {colors, showRoomActivity}, t) {
  const count = Math.max(room.mentions, room.notificationCount);
  const dot = !failed && !count && !room.markedUnread;
  if (!failed && (room.muted || dot && (!room.unread || !showRoomActivity))) return null;
  const label = failed ? room.name + t(", failed sends")
    : room.mentions ? t("Unread mention") : t("Unread notification");
  return h_flex().flex_none().items_center().justify_center().role("image")
    .accessibility_label(count && !failed ? `${label}: ${count}` : label)
    .min_w(dot ? 8 : 16).h(dot ? 8 : 16).rounded(8).px(dot ? 0 : 4)
    .bg(dot ? colors.activityDot : failed || room.mentions ? colors.highlightBadge : colors.notificationBadge)
    .text_color("#ffffff").text_size(10).line_height("14px").font_semibold()
    .child(failed ? "!" : count > 99 ? "99+" : count ? String(count) : "");
}

export default class Switcher extends View {
  init(_, cx) {
    this.input = InputState.new({});
    this.menu = new ResultMenu(this.input, cx);
    this.input.on("focus", (_, cx) => { this.blurred = false; cx.notify(); });
    this.input.on("blur", (_, cx) => { this.blurred = true; cx.notify(); });
    this.visits = ScrollHandle.new();
    this.message = TextareaState.new();
    this.message.set_auto_grow(1, 4);
    this.message.set_submit_on_enter(true);
    this.message.on("change", (_, cx) => cx.notify());
    this.message.on("submit", (event, cx) => {
      if (event.shift) return;
      if (!event.secondary && presentation().ctrlEnterToSend) this.message.replace("\n");
      else this.send(cx);
    });
    this.input.on("change", (_, cx) => { this.directory?.reset(); this.reset(); cx.notify(); });
    this.input.on("submit", (_, cx) => {
      if (this.joining) return;
      if (this.directory) return this.directory.submit(cx);
      const {rows, recentCount, actions, viewed} = this.results();
      const index = this.selection(rows, actions, viewed);
      if (index === -1) return selectRoom(this.activeVisit(viewed).id);
      if (rows[index]) this.choose(rows[index], index < recentCount, cx);
      else this.action(actions[index - rows.length], cx);
    });
    cx.bind_keys(["up", "down", "escape"].map(key => ({
      keystroke:key, action:"switcher-" + key, context:"RoomSwitcher",
    })));
    cx.bind_keys(["left", "right"].map(key => ({
      keystroke:key, action:"visit-" + key, context:"ChatrixVisits > Input",
    })));
    cx.bind_keys([{keystroke:"backspace", action:"clear-filter", context:"ChatrixEmptyFilter > Input"}]);
  }
  reset() {
    this.hovered = this.menu.target = null;
    this.index = this.lookup = this.visit = null;
    this.visits.scroll_to_item(0);
    this.error = "";
  }
  activeVisit(viewed) {
    return viewed.find(room => room.id === this.visit) ?? viewed[0];
  }
  selection(rows, actions, viewed) {
    // The entire horizontal strip occupies one stop above the vertical list.
    if (viewed.length && (this.index == null || this.index === -1)) return -1;
    const text = this.input.value().trim();
    if (this.index === null && text.startsWith("#")) {
      const exact = rows.findIndex(room => room.altAliases && advertisesAlias(room, text));
      if (exact >= 0) return exact;
    }
    // Unknown full aliases offer Join first. Other unmatched text searches messages.
    const initial = text && !rows.length && actions.includes("Messages") && !actions.includes("Join {alias}") ? actions.indexOf("Messages") : 0;
    if (typeof this.index === "string") {
      if (actions.includes(this.index)) return rows.length + actions.indexOf(this.index);
      const row = rows.findIndex(row => row.id === this.index);
      if (row >= 0) return row;
    }
    return Math.max(0, Math.min(typeof this.index === "number" ? this.index : initial, rows.length + actions.length - 1));
  }
  results() {
    const text = this.input.value().trim(), query = text.toLowerCase(), current = selectedRoom();
    const joined = rooms();
    if (this.people) {
      const labels = contacts(), self = myProfile()?.id, taken = new Set([self]), rows = [];
      const directory = new Map(this.lookup?.results?.map(p => [p.id, p]));
      for (const r of joined) {
        if (!oneToOne(r)) continue;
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
      if (this.group) {
        const choices = new Map();
        for (const r of rows) {
          const id = r.dmPartner || r.id;
          if (id === self || this.group.targets.has(id) || choices.has(id)) continue;
          choices.set(id, {id, name:labels[id] || r.dmPartnerName || r.name, avatar:r.avatar, person:true,
            room:r.dmPartner ? r.id : null});
        }
        return {rows:[...choices.values()], recentCount:0, viewed:[], actions:query ? ["Search user directory"] : []};
      }
      const actions = [...otherFilters("People"), "Start a group chat"];
      if (query) actions.unshift("Search user directory");
      if (joinableAlias(text)) actions.unshift("Join {alias}");
      return {rows, recentCount:0, viewed:[], actions};
    }
    const actions = otherFilters();
    if (joinableAlias(text)) actions.unshift("Join {alias}");
    if (this.canSearchMessages()) actions.push("Messages");
    const available = joined.filter(r => matchesChat(r, query))
      .sort((a, b) => Number(a.id === current) - Number(b.id === current) || b.timestamp - a.timestamp);
    const spaces = joined.filter(r => r.space && !r.access.tombstone?.replaced);
    if (query) {
      const t = translator(presentation().language), {allRoomsInHome} = sidebar();
      const groups = spaceOrder().filter(id => !id.startsWith("!")).map(id => ({
        id:id || "all-rooms", group:id, space:true, name:t(roomGroupName(id, allRoomsInHome) || "All rooms"),
        icon:{"home-space":"home", "orphans-space":"room", "video-rooms-space":"video", "":"room"}[id],
      }));
      const rows = available.concat(spaces.filter(r => matchesRoomAddress(r, query)),
        groups.filter(r => r.name.toLowerCase().includes(query)));
      return {rows, recentCount:0, viewed:[], actions};
    }
    const recent = isGuest() ? [] : recentRoomSearches();
    const matches = recent.map(id => available.find(r => r.id === id) || spaces.find(r => r.id === id)).filter(Boolean);
    const viewed = recentlyViewedRooms().filter(id => id !== current).map(id => available.find(r => r.id === id)).filter(Boolean);
    return {rows:matches, recentCount:matches.length, viewed, actions};
  }
  choose(row, recent, cx) {
    if (this.group) {
      this.group.targets.set(row.id, row);
      this.input.set_value("");
      this.reset(); this.input.focus(); cx.notify();
    } else if (row.person) this.compose([row], cx);
    else if (row.group !== undefined) selectSpace(row.group);
    else if (recent || this.input.value().trim()) selectRoomSearchResult(row.id);
    else selectRoom(row.id);
  }
  compose(recipients, cx) {
    if (!recipients.length) return;
    if (recipients.length === 1) {
      const {room, id} = recipients[0];
      if (room) {
        if (rooms().some(r => r.id === room && r.dmPartner === id && oneToOne(r))) return selectRoom(room);
        this.error = translator(presentation().language)("This chat has changed. Choose the recipient again.");
        this.group.targets.delete(id); this.input.focus(); cx.notify();
        return;
      }
    }
    this.recipients = recipients;
    this.message.set_value("");
    this.message.focus(); cx.notify();
  }
  canSearchMessages() {
    return !!selectedRoom() && !roomListPage().linkedRoom;
  }
  action(action, cx) {
    const query = this.input.value().trim();
    if (action === "Start a group chat") {
      this.group = {query:this.input.value(), targets:new Map()};
      this.index = null;
      this.input.focus(); cx.notify();
      return;
    }
    if (action === "Join {alias}") {
      if (this.joining || !joinableAlias(query)) return;
      if (isGuest()) {
        this.input.focus();
        return openSettings("register");
      }
      this.joining = true; this.error = ""; cx.notify();
      cx.spawn(async cx => {
        try { selectRoomSearchResult(await joinRoom(query)); }
        catch (error) {
          this.joining = false;
          if (this.directory) this.directory.error = String(error);
          else this.error = String(error);
          this.input.focus(); cx.notify();
        }
      });
      return;
    }
    if (action === "Messages") return showRoomSearch(true, query);
    if (action === "Public rooms" || action === "Public spaces") {
      this.people = null;
      this.directory = new PublicDirectory(action, this.input, (next, cx) => this.action(next, cx));
      this.reset(); this.input.focus(); cx.notify();
    } else if (action === "People") {
      this.directory = null;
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
        if (this.lookup === lookup) {
          lookup.busy = false;
          if (this.index === "Search user directory") this.index = null;
          cx.notify();
        }
      });
    }
  }
  back(cx) {
    if (this.sending || this.joining || this.directory?.busy) return;
    if (this.directory) {
      if (!this.directory.back()) this.directory = null;
    } else if (this.recipients) { this.recipients = null; this.error = ""; }
    else if (this.group) {
      this.input.set_value(this.group.query);
      this.group = null; this.reset();
    }
    else if (this.people) { this.people = false; this.reset(); }
    else return showRoomSwitcher(false);
    this.input.focus(); cx.notify();
  }
  send(cx) {
    const body = this.message.value();
    if (!this.recipients || this.sending || !body.trim()) return;
    this.sending = true; this.error = ""; cx.notify();
    const ids = this.recipients.map(p => p.id);
    const request = ids.length === 1 ? startDM(ids[0], body) : startGroupChat(ids, body);
    cx.spawn(async cx => {
      try { await request; }
      catch (error) { this.sending = false; this.error = String(error); cx.notify(); }
    });
  }
  render() {
    const prefs = presentation(), {colors, fontDelta, language, lowBandwidth} = prefs, t = translator(language);
    const {height, width} = window.viewport_size();
    const overlay = v_flex().relative().size_full().items_center().justify_center().px(16)
      .on_action("focus-overlay", () => (this.recipients ? this.message : this.input).focus());
    const root = v_flex().w(Math.max(360, width * 0.6)).max_w_full().key_context("RoomSwitcher").rounded(8).overflow_hidden()
      .bg(colors.background).text_color(colors.text).text_size(15 + fontDelta)
      .on_mouse_down_out(() => { if (!this.menu.target && !this.sending && !this.joining && !this.directory?.busy) showRoomSwitcher(false); })
      .on_action("switcher-escape", (_, cx) => this.back(cx));
    const back = label => Button.new("back").accessibility_label(t(label)).cursor_pointer().disabled(!!this.sending)
      .on_click((_, cx) => this.back(cx)).child(t(label));
    if (this.recipients) {
      const multiple = this.recipients.length > 1;
      const encrypted = roomCreationPolicy()[multiple ? "private" : "direct"].enabled;
      const placeholder = t(encrypted ? "Send a message…" : "Send an unencrypted message…");
      this.message.set_placeholder(placeholder);
      return overlay.child(root.gap(12).p(16).child(back(this.group ? "Back to recipients" : "Back to People"))
        .child(v_flex().id("recipients").max_h(height * 0.3).overflow_y_scrollbar().gap(8)
          .children(this.recipients.map(p => h_flex().flex_none().items_center().gap(8)
            .child(avatar(lowBandwidth ? null : p.avatar, p.name, p.id, 32))
            .child(v_flex().min_w(0).child(div().truncate().font_semibold().child(p.name)).child(div().truncate().tooltip(p.id).child(p.id))))))
        .child(div().text_size(14 + fontDelta).text_color(colors.muted)
          .child(t(multiple ? "Sending your first message invites these people to a private room." : "Sending your first message invites this person.")))
        .child(Textarea.new(this.message).accessibility_label(placeholder).w_full().min_h(40).px(6).bg(colors.field).disabled(!!this.sending))
        .when(!!this.error, el => el.child(this.error))
        .child(Button.new("send").accessibility_label(multiple ? t("Send group message") : t("Send message to {name}", {name:this.recipients[0].id}))
          .disabled(!!this.sending || !this.message.value().trim()).bg(colors.button).text_color(colors.buttonText)
          .p(8).rounded(6).cursor_pointer().on_click((_, cx) => this.send(cx)).child(t("Send"))));
    }
    const filter = this.directory?.filter ?? (this.people ? "People" : null);
    this.input.set_placeholder(t(this.directory ? "Search" : this.people ? "Name or Matrix ID" : "Room, person, alias or Matrix ID"));
    if (!this.opened) { this.opened = true; this.input.focus(); }
    const move = (offset, cx) => {
      if (this.directory) return this.directory.move(offset, cx);
      if (count) {
        const first = viewed.length ? -1 : 0;
        const next = index + offset < first ? count - 1 : index + offset >= count ? first : index + offset;
        if (next === -1) { this.visit = null; this.visits.scroll_to_item(0); }
        this.index = actions[next - rows.length] ?? next;
      }
      cx.notify();
    };
    const heading = label => div().text_size(12 + fontDelta).line_height(`${15 + fontDelta}px`)
      .font_semibold().text_color(colors.muted).child(t(label));
    const busy = !!(this.joining || this.directory?.busy);
    const header = h_flex().items_center().flex_none().px(16).py(12).gap(8).border_b(1).border_color(colors.rowDivider)
      .when(!this.input.value(), el => el.key_context(filter ? "ChatrixEmptyFilter" : "ChatrixVisits"))
      .when(!!filter, el => el.child(Button.new("remove-filter").accessibility_label(t(this.group ? "Back to People" : "Back to rooms"))
        .h(30).px(8).items_center().gap(8).rounded(8).cursor_pointer().bg(colors.selected)
        .disabled(busy).on_click((_, cx) => this.back(cx))
        .child(svg(`shipped/icons/${icons[filter]}.svg`).w(18).h(18).text_color(colors.muted)).child(t(filter))
        .child(svg("shipped/icons/close.svg").w(14).h(14).text_color(colors.muted))))
      .child(Input.new(this.input).disabled(busy)
        .accessibility_label(t(this.directory ? "Search" : this.people ? "Name or Matrix ID" : "Find a room")).flex_1().min_w(0).h(32))
      .child(Button.new("close").accessibility_label(t("Close room switcher")).tooltip(t("Close"))
        .w(28).h(28).items_center().justify_center().rounded(14).cursor_pointer()
        .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
        .disabled(busy).on_click(() => showRoomSwitcher(false))
        .child(svg("shipped/icons/close.svg").w(18).h(18).text_color(colors.muted)));
    const dialogHeight = Math.min(height - 16, Math.max(360, height * 0.6));
    const promptTop = (height - dialogHeight) / 2 - 60;
    if (promptTop >= 8 && !busy) {
      const keys = !filter && !this.input.value() ? ["↓", "↑", "←", "→"] : ["↓", "↑"];
      const label = t("Use {keys} to scroll", {keys:keys.join(" ")});
      const [before, after] = label.split(keys.join(" "));
      overlay.child(h_flex().absolute().top(promptTop).left(0).right(0).justify_center()
        .child(h_flex().role("status").accessibility_label(label).p(8).rounded(8).gap(8).items_center()
          .bg(colors.background).text_color(colors.muted).text_size(12 + fontDelta).line_height(`${15 + fontDelta}px`)
          .child(before.trim()).children(keys.map(key => keycap(key, prefs))).child(after.trim())));
    }
    root.h(dialogHeight).child(header);
    if (this.joining) return overlay.child(root.child(div().p(16).role("status").accessibility_label(t("Working…")).child(t("Working…"))));
    root.on_action("switcher-up", (_, cx) => move(-1, cx)).on_action("switcher-down", (_, cx) => move(1, cx))
      .on_action("clear-filter", (_, cx) => {
        if (busy || this.input.value()) return;
        if (this.group) {
          const targets = this.group.targets;
          targets.delete([...targets.keys()].at(-1));
          this.index = null; cx.notify();
          return;
        }
        this.directory = this.people = null;
        this.reset(); this.input.focus(); cx.notify();
      });
    if (this.directory) return overlay.child(root.child(this.directory.render(prefs, t, this.blurred)));
    const {rows, recentCount, viewed, actions} = this.results();
    const target = rows.find(row => row.id === this.menu.target?.id && !row.person && !row.icon);
    if (!target && this.menu.target) this.menu.close();
    const failures = new Set(failedSendRooms());
    const me = this.people && !this.group && myProfile()?.id;
    const copyLabel = t(this.copied ? "Link copied" : "Copy invite link");
    const count = rows.length + actions.length, index = this.selection(rows, actions, viewed);
    const active = index === -1 ? this.activeVisit(viewed) : null;
    const horizontal = (offset, cx) => {
      if (!active) return;
      const next = viewed.indexOf(active) + offset;
      if (!viewed[next]) return;
      this.visit = viewed[next].id;
      this.visits.scroll_to_item(next);
      cx.notify();
    };
    root.on_action("visit-left", (_, cx) => horizontal(-1, cx)).on_action("visit-right", (_, cx) => horizontal(1, cx));
    const suggestions = rows.findIndex(row => row.person);
    const spaces = rows.findIndex(row => row.space);
    const section = this.people ? (suggestions === 0 ? "Suggestions" : "Recent Conversations")
      : spaces === 0 ? "Spaces you're in" : "Rooms";
    const split = this.people ? suggestions : recentCount || spaces;
    const nextSection = this.people ? "Suggestions" : recentCount ? "Rooms" : "Spaces you're in";
    const text = this.input.value().trim();
    const status = this.lookup?.busy ? t("Searching…") : rows.length || !text && (!this.people || this.group) ? ""
      : t(this.people ? "No matching people" : "No matching rooms");
    // A short, unfiltered search has no scrollbar. Visits and People
    // include additional controls and keep the trailing gutter.
    const headings = (rows.length ? 23 + fontDelta : 0) + (split > 0 ? 47 + fontDelta : 0) + 47 + fontDelta;
    const fits = text && !filter && !status && !this.error && count * (36 + fontDelta) + headings <= dialogHeight - 89;
    const body = v_flex().flex_1().min_h(0).p(16).pr(fits ? 16 : 26)
      .when(!!this.group, el => {
        const targets = this.group.targets;
        return el.child(h_flex().flex_none().items_center().mb(8).child(div().flex_1().font_semibold().child(t("Start a group chat")))
          .child(Button.new("start-chat").accessibility_label(t("Start chat")).disabled(!targets.size)
            .px(12).h(32).rounded(16).items_center().cursor_pointer().bg(colors.button).text_color(colors.buttonText)
            .focus(el => el.border(2).border_color(colors.accent))
            .on_click((_, cx) => this.compose([...targets.values()], cx)).child(t("Start chat"))))
          .when(!!targets.size, el => el.child(v_flex().id("targets").max_h(108).overflow_y_scrollbar().mb(8)
            .children([...targets.keys()].map(id => Button.new("remove-" + id).accessibility_label(t("Remove {id}", {id}))
              .flex_none().h(32 + fontDelta).items_center().gap(8).cursor_pointer().rounded(6).px(4)
              .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
              .on_click((_, cx) => { targets.delete(id); this.index = null; this.input.focus(); cx.notify(); })
              .child(div().flex_1().min_w(0).truncate().child(id)).child(svg("shipped/icons/close.svg").w(16).h(16))))));
      })
      .when(viewed.length > 0, el => el.child(heading("Recently viewed").mb(8))
        .child(h_flex().id("recently-viewed").flex_none().w_full().h(58 + fontDelta).gap(16).overflow_x_scrollbar().track_scroll(this.visits)
          .children(viewed.map(r => Button.new("viewed-" + r.id).w(58).min_w(58).rounded(6).p(4)
            .accessibility_label(t("Recently viewed: {name}", {name:r.name})).tooltip(r.name).cursor_pointer()
            .when(r === active && !this.blurred, el => el.bg(colors.selected))
            .hover(el => el.bg(colors.selected)).focus(el => el.bg(colors.selected))
            .on_click(() => selectRoom(r.id)).child(v_flex().w_full().items_center().gap(4)
              .child(avatar(lowBandwidth ? null : r.avatar, r.name, r.dmPartner || r.id, 32))
              .child(div().max_w_full().truncate().text_size(12 + fontDelta).child(r.name))))))
        .child(div().flex_none().h(24)))
      .when(!!recentCount, el => el.child(h_flex().items_center().mb(8)
        .child(heading("Recent searches").flex_1())
        .child(Button.new("clear-recent").accessibility_label(t("Clear recent searches")).disabled(!!this.clearing)
          .on_click((_, cx) => {
            this.clearing = true; this.error = ""; this.input.focus(); cx.notify();
            cx.spawn(async cx => {
              try {
                await clearRecentRoomSearches();
                if (!this.directory && !this.people && !this.input.value()) this.index = null;
              } catch (error) {
                if (!this.directory && !this.people && !this.input.value()) this.error = String(error);
              }
              this.clearing = false; cx.notify();
            });
          }).child(t("Clear")))))
      .when(!recentCount && !!rows.length, el => el.child(heading(section).mb(8)))
      .when(!!this.error, el => el.child(this.error))
      .when(!!status, el => el.child(div().role("status").accessibility_label(status).child(status)))
      // Only a button's item_action should activate it, never the heading or padding.
      .child(list("switch-results", count, i => "row/" + (rows[i]?.id ?? actions[i - rows.length]), i => {
        if (i >= rows.length) {
          const action = actions[i - rows.length];
          const pending = action === "Search user directory" && !!this.lookup?.busy;
          const button = filterButton(action, index === i && !this.blurred && !pending, prefs, t, text)
            .item_action(action).disabled(pending);
          if (action === "Start a group chat") return v_flex().child(heading("Other options").mt(24).mb(8)).child(button);
          if (i !== rows.length) return button;
          return v_flex()
            .when(!!me, el => el.child(heading("Some results may be hidden for privacy").mt(24).mb(8))
              .child(div().text_color(colors.listMuted).child(t("If you can't see who you're looking for, send them your invite link.")))
              .child(h_flex().mt(16).ml(4).child(Button.new("copy-invite").item_action("copy-invite").accessibility_label(copyLabel)
                .h(30).items_center().gap(4).px(8).rounded(15).border(1).border_color(colors.buttonBorder)
                .cursor_pointer().font_semibold().hover(el => el.bg(colors.field)).focus(el => el.border_color(colors.accent))
                .child(svg(`shipped/icons/${this.copied ? "check" : "permalink"}.svg`).w(16).h(16)).child(copyLabel))))
            .child(searchHeading(text, prefs, t).mt(24)).child(button);
        }
        const r = rows[i];
        const showId = r.person || oneToOne(r);
        const options = !r.person && !r.icon && (i === index || this.hovered === r.id || target === r);
        const badge = !r.person && !r.icon && roomBadge(r, failures.has(r.id), prefs, t);
        const title = i < recentCount ? "Open recent result {name}" : r.space ? "Open space {name}" : "Open {name}";
        const row = Button.new(r.id).item_action(r.id).w_full().justify_start().items_center().gap(8).px(4).h(36 + fontDelta).rounded(8).cursor_pointer()
          .bg(i === index && !this.blurred || target === r ? colors.eventCard : colors.background)
          .when(target !== r, el => el.hover(b => b.bg(colors.selected)))
          .accessibility_label(r.person ? t(this.group ? "Add {id}" : "Message {id}", {id:r.id}) : t(title, {name:r.name}))
          .child(r.icon ? svg(`shipped/icons/${r.icon}.svg`).w(24).h(24).text_color(colors.muted)
            : roomAvatar(lowBandwidth ? {...r, avatar:null} : r, 24, colors, t))
          .child(div().min_w(0).truncate().child(r.name)).when(!!badge, el => el.child(badge))
          .when(!!showId, el =>
            el.child(div().flex_1().min_w(0).truncate().text_size(12 + fontDelta).text_color(colors.muted).child(r.dmPartner || r.id)))
          .when(!showId, el => el.child(div().flex_1()))
          .child(h_flex().flex_none().gap(4).items_center()
            .when(i === index && !this.blurred, el => el.child(keycap("↵", prefs)))
            .when(options, el => el.child(roomButtons(r, colors, t, target === r))));
        return i > 0 && i === split
          ? v_flex().child(heading(nextSection).mt(24).mb(8)).child(row) : row;
      // Selecting a popup trigger pins the row by ID. Leave the scroll
      // position alone until keyboard navigation selects another row.
      }, {scrollTo:active || rows[index]?.id === this.index ? null : index}).w_full().min_h(0).flex_1()
        .on_item_hover((key, over, cx) => {
          const id = key.slice(4);
          if (!over && id !== this.hovered) return;
          this.hovered = over ? id : null; cx.notify();
        })
        .on_item_click((id, cx, bounds) => {
          if (id.startsWith("more:") || id.startsWith("notify:")) {
            const room = rows.find(r => r.id === id.slice(id.indexOf(":") + 1));
            if (!room || room.person || room.icon || room.space && id.startsWith("notify:")) return;
            this.index = room.id;
            return this.menu.open(room, id.startsWith("notify:"), bounds, cx);
          }
          if (id.startsWith("row/")) return this.input.focus();
          if (actions.includes(id)) return this.action(id, cx);
          if (id === "copy-invite" && me) {
            cx.write_to_clipboard("https://matrix.to/#/" + me);
            const copy = this.copied = {};
            this.input.focus(); cx.notify();
            cx.timer.after(2000, cx => { if (this.copied === copy) { this.copied = null; cx.notify(); } });
            return;
          }
          const i = rows.findIndex(row => row.id === id);
          if (i >= 0) this.choose(rows[i], i < recentCount, cx);
        }));
    return overlay.child(root.child(body)).when(!!target, el => el.child(this.menu.render(target, prefs, t, failures.has(target.id))));
  }
}

import { View, div, list, svg } from "gpui-kit";
import { h_flex, v_flex, Button, Input, InputState, TextView } from "gpui-base";
import { rooms, forwardMessage, presentation, selectRoom, forwardTarget, closeForward, mediaPreviewVisible,
  avatarFallback, messageSpoilers, myProfile } from "chatrix";
import { avatar, roomAvatar } from "./avatar.js";
import { timelinePicture } from "./picture.js";
import { formattedMessage } from "./spoilers.js";
import { matchesChat } from "./spaces.js";
import { translator } from "./language.js";

const limit = 20;

function roomDetail(room, parents, t) {
  if (room.dmPartner && room.activeMemberCount <= 2) return room.dmPartner;
  if (!parents) return room.canonicalAlias;
  if (parents.length === 1) return parents[0];
  if (parents.length === 2) return t("{names} and {last}", {names:parents[0], last:parents[1]});
  return t("{space} and {count} other spaces", {space:parents[0], count:parents.length - 1});
}

export default class Forward extends View {
  init(_, cx) {
    cx.bind_keys(["up", "down", "escape", "tab", "shift-tab"].map(key => ({
      keystroke:key, action:"forward-" + key, context:"ChatrixForward",
    })));
    this.closeFocus = cx.focus_handle();
    this.roomFocus = cx.focus_handle();
    this.sendFocus = cx.focus_handle();
    this.t = translator(presentation().language);
    this.search = InputState.new({placeholder:this.t("Search for rooms or people")});
    this.search.on("change", (_, cx) => cx.notify());
    this.search.on("submit", (_, cx) => {
      if (this.active === "more") this.expand(cx);
      else if (this.active) this.send(this.active, cx);
    });
    this.sending = new Set();
    this.queued = new Set();
    this.errors = new Map();
  }
  expand(cx) {
    if (!this.firstHidden || this.query !== this.search.value().trim().toLowerCase()) return;
    this.expanded = true;
    this.active = this.firstHidden;
    this.search.focus();
    cx.notify();
  }
  send(destination, cx) {
    const target = forwardTarget();
    if (!target || target.row.id !== this.row || target.room !== this.room) return;
    const query = this.search.value().trim().toLowerCase();
    if (this.sending.has(destination) || this.queued.has(destination)
        || query !== this.query || !rooms().some(r => r.id === destination && r.canSendMessages && matchesChat(r, query))) return;
    this.sending.add(destination); this.errors.delete(destination);
    this.search.focus();
    cx.notify();
    cx.spawn(async cx => {
      try {
        await forwardMessage(this.room, this.row, destination);
        this.queued.add(destination);
      } catch (error) { this.errors.set(destination, String(error)); }
      this.sending.delete(destination); cx.notify();
    });
  }
  preview(row, prefs) {
    const {colors, fontDelta, layout} = prefs;
    const me = myProfile();
    const photo = prefs.lowBandwidth ? null : me.avatar;
    const name = div().truncate().font_semibold().text_color(avatarFallback(me.id, me.name).foreground).child(me.name);
    const formatted = row.formattedBody && messageSpoilers(row.formattedBody, []);
    const maxHeight = window.viewport_size().height * 0.24;
    const picture = row.image && mediaPreviewVisible(this.room, row.sender, row.eventId)
      && timelinePicture(this.room, row, false, prefs, {
        previewOnly:true, maxWidth:324, maxHeight:Math.max(1, maxHeight - 48),
        label:formatted ? row.attachment.name : row.body,
      });
    const caption = !picture || !row.sticker && (formatted || row.body !== row.attachment?.name);
    const body = v_flex().min_w(0)
      .when(!!picture, box => box.child(picture))
      .when(!!caption, box => box.child(formatted ? formattedMessage("forward-body", formatted.html, 15 + fontDelta, prefs)
        : div().line_height(`${(layout === "group" ? 22 : 20) + fontDelta}px`).child(row.body)));
    const preview = div().id("preview").flex_none().max_h(maxHeight).overflow_y_scroll();
    if (layout === "bubble") {
      return preview.child(h_flex().relative().justify_end().pt(20).pl(49).pr(58)
        .child(body.max_w_full().pl(11).pr(60).py(10).rounded_l(12).rounded_tr(12).bg(colors.ownReaction))
        .child(div().absolute().top(1).right(32).p(4).rounded(19).bg(colors.background)
          .child(avatar(photo, me.name, me.id, 30))));
    }
    if (layout === "irc") {
      // Reserve the timestamp column without linking back to the original.
      const gutter = Math.ceil((12 + fontDelta) * (prefs.twelveHour ? 5 : 3.8)) + 5;
      const width = Math.min(520, window.viewport_size().width - 72);
      const nameWidth = Math.min(prefs.ircDisplayNameWidth, Math.max(20, width - gutter - 160));
      return preview.child(h_flex().items_start().min_h(22.5 + fontDelta).pl(gutter).pr(39)
        .child(div().pt(2).mr(5).child(avatar(photo, me.name, me.id, 14)))
        .child(name.w(nameWidth).flex_none().pr(4))
        .child(body.flex_1()));
    }
    return preview.child(h_flex().items_start().pl(8).pt(14).pb(4).gap(26)
      .child(avatar(photo, me.name, me.id, 30))
      .child(v_flex().flex_1().min_w(0).pt(4).child(name.min_h(26)).child(body)));
  }
  render() {
    const target = forwardTarget();
    if (!target) return div();
    const prefs = presentation(), {colors, fontDelta} = prefs;
    if (!this.row) {
      this.room = target.room;
      this.row = target.row.id;
      this.search.focus();
    }
    const t = this.t;
    const query = this.search.value().trim().toLowerCase();
    const all = rooms(), chats = all.filter(r => matchesChat(r, ""));
    const names = new Map(), parents = new Map();
    for (const space of all) if (space.space) {
      for (const id of space.children) {
        if (!parents.has(id)) parents.set(id, []);
        parents.get(id).push(space.name);
      }
    }
    for (const chat of chats) names.set(chat.name, (names.get(chat.name) || 0) + 1);
    const matches = chats.filter(r => matchesChat(r, query)).sort((a, b) => b.timestamp - a.timestamp);
    // The input can notify after the new results have painted. Reset only
    // when the displayed query changes, never on a late change notification.
    if (this.query !== query) {
      this.query = query;
      this.active = null;
    }
    this.active ??= matches[0]?.id;
    const remaining = matches.length - limit;
    // Keep the keyboard target visible if newer activity pushes it past the cutoff.
    if (!this.expanded && remaining > 1 && matches.findIndex(r => r.id === this.active) >= limit) this.expanded = true;
    const truncated = !this.expanded && remaining > 1;
    this.firstHidden = truncated ? matches[limit].id : null;
    const destinations = truncated ? [...matches.slice(0, limit), {id:"more"}] : matches;
    const index = destinations.findIndex(r => r.id === this.active);
    const move = (offset, cx) => {
      if (!destinations.length) return;
      const next = (index < 0 ? (offset < 0 ? destinations.length - 1 : 0)
        : (index + offset + destinations.length) % destinations.length);
      this.active = destinations[next].id;
      this.search.focus();
      cx.notify();
    };
    const placeholder = t("Search for rooms or people");
    const cycle = direction => {
      const stops = [this.closeFocus, this.search];
      if (index >= 0) {
        stops.push(this.roomFocus);
        if (destinations[index].canSendMessages && !this.queued.has(this.active) &&
            !this.sending.has(this.active)) stops.push(this.sendFocus);
      }
      const focused = stops.findIndex(f => f !== this.search && f.is_focused());
      stops[((focused < 0 ? 1 : focused) + direction + stops.length) % stops.length].focus();
    };
    const {height, width} = window.viewport_size();
    const close = t("Close Forward");
    const card = v_flex().relative().h(Math.min(height - 40, height * 0.8 + 64)).rounded(24)
      .px(width < 600 ? 16 : 40).pt(32).pb(32).bg(colors.background).text_color(colors.text)
      .text_size(15 + fontDelta).key_context("ChatrixForward")
      .on_action("forward-up", (_, cx) => move(-1, cx))
      .on_action("forward-down", (_, cx) => move(1, cx))
      .on_action("forward-escape", () => closeForward())
      .on_action("forward-tab", () => cycle(1)).on_action("forward-shift-tab", () => cycle(-1))
      .child(div().font_semibold().text_size(24 + fontDelta).line_height(`${30 + fontDelta}px`)
        .pr(36).mb(8).child(t("Forward message")))
      .child(Button.new("close-forward").absolute().right(16).top(16).w(28).h(28).rounded(14)
        .track_focus(this.closeFocus).accessibility_label(close).tooltip(close).cursor_pointer()
        .items_center().justify_center().text_color(colors.muted).bg(colors.eventCard)
        .hover(el => el.bg(colors.selected)).focus(el => el.border(2).border_color(colors.text))
        .on_click(() => closeForward()).child(svg("shipped/icons/close.svg").w(20).h(20)))
      .child(div().text_size(12 + fontDelta).line_height(`${15 + fontDelta}px`)
        .font_semibold().text_color(colors.muted).mb(6).child(t("Message preview")))
      .child(this.preview(target.row, prefs))
      .child(div().h(1).my(12).bg(colors.border))
      .child(h_flex().items_center().gap(4).rounded(4).pl(11).pr(4).border(1).border_color(colors.eventCard).mb(15)
        .child(svg("shipped/icons/search.svg").w(20).h(20).text_color(colors.muted))
        .child(Input.new(this.search).accessibility_label(placeholder).flex_1().min_w(0).min_h(34))
        .child(Button.new("clear-forward-search").tab_stop(false).accessibility_label(t("Clear search"))
          .tooltip(t("Clear search")).w(26).h(26).rounded(13).items_center().justify_center()
          .cursor_pointer().text_color(colors.muted).hover(el => el.bg(colors.selected))
          .on_click((_, cx) => { this.search.set_value(""); this.search.focus(); cx.notify(); })
          .child(svg("shipped/icons/close.svg").w(16).h(16))))
      .when(!!destinations.length, box => box
      .child(list("forward-destinations", destinations.length, i => destinations[i].id, i => {
        const to = destinations[i];
        if (to.id === "more") {
          const label = t("and {count} others...", {count:remaining});
          return Button.new("more").item_action("more").tab_stop(i === index).cursor_pointer()
            .accessibility_label(label).h(44).mr(18).pl(3).gap(12).items_center().justify_start().rounded(8)
            .when(i === index, el => el.bg(colors.field).track_focus(this.roomFocus))
            .focus(el => el.border(1).border_color(colors.accent))
            .child(svg("shipped/icons/more.svg").w(36).h(36).text_color(colors.text))
            .child(div().flex_1().min_w(0).child(TextView.html("more-label", `<i>${label}</i>`).scrollable(false)
              .text_color(colors.text).text_size(15 + fontDelta)))
            .when(i === index || this.moreHovered, el => el.child(
              svg("shipped/icons/chevron-right.svg").w(24).h(24).text_color(colors.text)));
        }
        const duplicate = names.get(to.name) > 1;
        const detail = duplicate ? to.canonicalAlias || to.id : roomDetail(to, parents.get(to.id), t);
        const name = duplicate ? `${to.name} (${detail})` : to.name;
        const error = this.errors.get(to.id);
        const status = this.queued.has(to.id) ? "Queued" : this.sending.has(to.id) ? "Sending…" : null;
        const denied = !status && !to.canSendMessages;
        const action = t(status || (error && !denied ? "Retry" : "Send"));
        const label = denied ? t("You don't have permission to do this") : action;
        return h_flex().id(to.id).items_center().gap(12).min_h(44).px(6).rounded(8).mr(8)
          .when(i === index, el => el.bg(colors.field)).hover(el => el.bg(colors.field))
          .child(Button.new("open-" + to.id).item_action("open:" + to.id).tab_stop(i === index).cursor_pointer()
            .when(i === index, el => el.track_focus(this.roomFocus))
            .accessibility_label(t("Open room: {name}", {name})).tooltip(duplicate ? name : t("Open room"))
            .flex_1().min_w(0).justify_start().items_center().gap(12).rounded(6)
            .focus(el => el.border(1).border_color(colors.accent))
            .child(roomAvatar(to, 32, colors, t))
            .child(h_flex().flex_1().min_w(0).items_center().gap(8).child(div().truncate().child(to.name))
              .child(error ? div().role("status").accessibility_label(error).tooltip(error)
                .truncate().text_size(11).text_color(colors.critical).child(error)
                : div().flex_1().min_w(0).truncate().text_size(12 + fontDelta).text_color(colors.muted)
                  .child(detail || ""))))
          .child(Button.new("send-" + to.id).item_action("send:" + to.id).disabled(denied || !!status)
            .tab_stop(i === index)
            .when(i === index, el => el.track_focus(this.sendFocus))
            .accessibility_label(t("{action}: {name}", {action:label, name})).tooltip(label)
            .flex_none().min_w(74).min_h(32).px(10).items_center().justify_center().font_semibold()
            .border(1).rounded(99).text_color(denied ? colors.muted : status ? colors.accent : colors.text)
            .border_color(error && !denied ? colors.critical : colors.border)
            .when(!denied && !status, b => b.cursor_pointer().hover(el => el.bg(colors.selected))
              .focus(el => el.border(2).border_color(colors.accent)))
            .child(action));
      }, {scrollTo:Math.max(index, 0), viewportFraction:0.5}).flex_1().min_h(0)
      .on_item_hover((id, hovered, cx) => {
        if (id === "more") { this.moreHovered = hovered; cx.notify(); }
      })
      .on_item_click((key, cx) => {
        if (key === "more") this.expand(cx);
        else if (key.startsWith("send:")) this.send(key.slice(5), cx);
        else if (key.startsWith("open:")) {
          closeForward();
          selectRoom(key.slice(5));
        }
      })))
      .when(!destinations.length, el => el.child(div().mt(24).child(t("No matching rooms"))));
    return v_flex().size_full().items_center().justify_center().px(8)
      .on_action("focus-overlay", () => this.search.focus())
      .child(div().w(624).max_w_full().rounded(36).border(1).border_color(colors.border).p(11)
        .bg("#80808033").on_mouse_down_out(() => closeForward()).child(card));
  }
}

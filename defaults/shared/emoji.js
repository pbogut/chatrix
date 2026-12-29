import { div, list, svg } from "gpui-kit";
import { Button, Input, InputState, Popup, VirtualListScrollHandle, h_flex, v_flex } from "gpui-base";
import { emojiCatalog, frequentEmoji, recordEmojiUse, isGuest, openSettings, toggleReaction, contactLabel } from "chatrix";
import { emojiForEmoticon } from "./emoticons.js";
import { composerIcon } from "./share.js";

const quick = [
  ["👍", "thumbs up"], ["👎", "thumbs down"], ["😄", "smile"], ["🎉", "party popper"],
  ["😕", "confused face"], ["❤️", "red heart"], ["🚀", "rocket"], ["👀", "eyes"],
].map(([emoji, name]) => ({emoji, name}));

let catalog;
const recentName = "Frequently used";
const tabIcons = ["🕒", "😀", "🐕", "🍎", "⚽", "🚗", "💡", "⁉️", "🏁"];
const steps = {left:-1, right:1, up:-8, down:8};

function reactionTooltip(shortcode, senders, member, t) {
  const names = senders.slice(0, 6).map(id => contactLabel(id) || member(id)?.name || id);
  const more = senders.length - names.length;
  const people = more ? t(more === 1 ? "{names} and 1 other" : "{names} and {count} others", {names:names.join(", "), count:more})
    : names.length === 1 ? names[0] : t("{names} and {last}", {names:names.slice(0, -1).join(", "), last:names.at(-1)});
  return shortcode ? t("{people} reacted with {key}", {people, key:`:${shortcode}:`}) : people;
}

export function reactionButtons(row, room, {colors, fontDelta}, t, member, expanded, active) {
  const guest = isGuest();
  const groups = row.reactionGroups.slice().sort((a, b) => b.senders.length - a.senders.length);
  // Element shows all nine rather than replacing just one button with Show all.
  const limited = groups.length > 9 && !expanded.has(row.id);
  const add = "add-reaction:" + row.id;
  // Only the trailing icon inherits the strip's color. Reserve its space so hovering never wraps a line.
  return h_flex().id("reactions").flex_wrap().items_center().gap(4).py(4)
    .text_color("#00000000").hover(el => el.text_color(colors.muted))
    .children((limited ? groups.slice(0, 8) : groups).map(({key, shortcode, senders}) => {
      const count = senders.length;
      const own = row.ownReactions.includes(key);
      const allowed = guest || (own ? room?.canRedactOwn : room?.canReact);
      const action = "reaction:" + JSON.stringify([row.id, key]);
      const label = t(own ? "Remove {key} reaction, {count}" : "React with {key}, {count}", {key, count});
      const tooltip = reactionTooltip(shortcode, senders, member, t);
      return Button.new(action).item_action(action).accessibility_label(label)
        .disabled(!allowed).when(allowed, el => el.cursor_pointer())
        .rounded(10).border(1).text_color(colors.text)
        .bg(own ? colors.ownReaction : colors.reaction).border_color(own ? colors.readMarker : colors.selected)
        .hover(el => el.border_color(colors.muted)).focus(el => el.border_color(colors.accent))
        .text_size(15 + fontDelta).line_height(`${20 + fontDelta}px`)
        // Retire stale hover text when the senders change, keeping keyboard focus on the button.
        .child(h_flex().id("senders-" + tooltip).tooltip(tooltip).px(6).py(1).gap(4).items_center()
          .child(div().max_w(100).truncate().child(key))
          .child(div().flex_none().child(String(count))));
    }))
    .when(limited, el => el.child(Button.new("show-reactions").item_action("show-reactions:" + row.id)
      .accessibility_label(t("Show all reactions")).cursor_pointer().text_color(colors.muted)
      .text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`)
      .hover(b => b.text_color(colors.text)).focus(b => b.text_color(colors.text)).child(t("Show all"))))
    .when(!guest && room?.canReact, el => el.child(Button.new("add-reaction").item_action(add, true)
      .item_secondary_action(add, true).accessibility_label(t("Add reaction")).tooltip(t("Add reaction"))
      .cursor_pointer().flex_none().mx(4).w(24).h(24).items_center().justify_center().rounded(4)
      .when(active, b => b.text_color(colors.text))
      .hover(b => b.text_color(colors.text)).focus(b => b.text_color(colors.text))
      .child(svg("shipped/icons/reaction-add.svg").w(16).h(16))));
}

export function activateReaction(room, action) {
  if (isGuest()) { openSettings("register"); return; }
  const [row, key] = JSON.parse(action.slice("reaction:".length));
  return toggleReaction(room, row, key);
}

export class ReactionPicker {
  constructor(cx) {
    cx.bind_keys([{keystroke:"escape", action:"close-reaction-picker", context:"ChatrixReactionPicker"}]);
  }
  open(target, bounds, cx, send, restore) {
    this.target = target;
    this.restore = restore;
    this.bounds = bounds;
    this.send = send;
    this.choices ??= new EmojiChoices((emoji, cx) => {
      if (!this.target) return;
      this.send(this.target, emoji, cx);
      this.close(cx);
    }, cx);
    this.choices.start(cx);
    cx.notify();
  }
  close(cx) {
    this.target = this.send = this.restore = null;
    cx?.notify();
  }
  render(row, room, colors) {
    if (!room?.canReact || !row?.eventId || row.hiddenByPolicy || !row.message && !row.reactionGroups.length) {
      this.close();
      return null;
    }
    const {x, y, width} = this.bounds;
    return Popup.new("add-reaction-popup", div()).absolute().anchor("bottom_right").anchor_position(x + width, y - 4)
      .content(v_flex().id("reaction-choices").w(284).p(8).rounded(6).shadow_lg()
        .bg(colors.panel).text_color(colors.text).key_context("ChatrixReactionPicker")
        .on_action("close-reaction-picker", (_, cx) => {
          this.restore?.(this.target);
          this.close(cx);
        })
        .on_mouse_down_out((_, cx) => this.close(cx))
        .child(this.choices.render(colors, row.ownReactions, room.canRedactOwn)));
  }
}

export class EmojiChoices {
  constructor(choose, cx) {
    this.choose = choose;
    this.gridScroll = VirtualListScrollHandle.new();
    cx.bind_keys(Object.keys(steps).map(key => ({
      keystroke:key, action:"emoji-result-" + key, context:"ChatrixEmojiSearch > Input",
    })));
    this.search = InputState.new({placeholder:"Search emoji"});
    this.search.on("change", (_, cx) => {
      this.category = null;
      this.highlight = this.search.value().trim() ? 0 : -1;
      this.gridScroll.scroll_to_item(0);
      cx.notify();
    });
    this.search.on("submit", (_, cx) => {
      if (this.highlighted) this.choose(this.highlighted, cx);
    });
  }
  start(cx) {
    catalog ??= emojiCatalog();
    this.tabFocus ??= tabIcons.map(() => cx.focus_handle());
    this.category = null;
    this.highlight = -1;
    this.gridScroll.scroll_to_item(0);
    this.search.set_value("");
    this.search.focus();
  }
  render(colors, own, mayRemove = true) {
    const query = this.search.value().trim();
    const glyph = emojiForEmoticon(query) || query.split("\u200d")[0];
    const term = query.toLowerCase().replace(/^:(.+):$/, "$1");
    const matches = choice => choice.emoji.split("\u200d").includes(glyph) || choice.name.toLowerCase().includes(term)
      || (choice.shortcodes ?? [choice.shortcode]).some(code => code?.includes(term));
    if (this.query !== query) {
      this.query = query;
      this.groups = query ? catalog.map(group => ({name:group.name, choices:group.choices.filter(matches)})) : catalog;
    }
    const recent = frequentEmoji();
    const groups = [{name:recentName, choices:query ? recent.filter(matches) : recent}, ...this.groups];
    const enabled = groups.filter(group => group.choices.length);
    const active = enabled.find(group => group.name === this.category) ?? enabled[0];
    const highlighted = active?.choices[this.highlight]?.emoji;
    this.highlighted = !mayRemove && own?.includes(highlighted) ? null : highlighted;
    const cell = (choice, inGrid, recent = false) => {
      const selected = own?.includes(choice.emoji);
      const verb = own ? (selected ? "Remove " : "React with ") : "Insert ";
      const label = verb + (recent ? "frequently used " : "") + choice.name;
      const code = choice.shortcodes?.[0] ?? choice.shortcode;
      const button = Button.new(label).accessibility_label(label).tooltip(code ? `${choice.name} :${code}:` : choice.name)
        .w(32).h(32).rounded(5).cursor_pointer().hover(el => el.bg(colors.selected))
        .when(!!selected || (inGrid && choice.emoji === highlighted), el => el.bg(colors.selected))
        .disabled(!!selected && !mayRemove).child(choice.emoji);
      return inGrid ? button.item_action(choice.emoji) : button.on_click((_, cx) => this.choose(choice.emoji, cx));
    };
    const select = (group, cx) => {
      this.category = group.name;
      this.highlight = -1;
      this.gridScroll.scroll_to_item(0);
      this.tabFocus[groups.indexOf(group)].focus();
      cx.notify();
    };
    const tabs = h_flex().gap(1).on_key_down((event, cx) => {
      const current = enabled.indexOf(active), n = enabled.length;
      if (!n) return;
      const next = {home:0, end:n - 1, left:(current + n - 1) % n, right:(current + 1) % n}[event.key];
      if (next != null) { select(enabled[next], cx); cx.stop_propagation(); }
    });
    for (const [i, group] of groups.entries()) {
      tabs.child(Button.new("category-" + i).accessibility_label("Emoji category: " + group.name)
        .tooltip(group.name).w(28).h(28).rounded(4).track_focus(this.tabFocus[i])
        .tab_stop(group === active).disabled(!group.choices.length)
        .when(group === active, el => el.bg(colors.selected))
        .on_click((_, cx) => select(group, cx)).child(tabIcons[i]));
    }
    const field = div().key_context("ChatrixEmojiSearch").child(Input.new(this.search).w_full().h(32).px(6).bg(colors.field));
    for (const [key, step] of Object.entries(steps)) field.on_action("emoji-result-" + key, (_, cx) => {
      if (!active) return;
      let group = active;
      let next = this.highlight < 0 ? 0 : this.highlight + step;
      if (next < 0 || next >= group.choices.length) {
        const index = enabled.indexOf(group);
        group = enabled[(index + Math.sign(step) + enabled.length) % enabled.length];
        next = step < 0 ? group.choices.length - 1 : 0;
      }
      this.category = group.name;
      this.highlight = next;
      this.gridScroll.scroll_to_item(Math.floor(next / 8), "center");
      cx.notify();
    });
    const root = v_flex().w(268).max_w_full().gap(5).child(tabs).child(field)
      .child(div().text_size(13).child(active?.name ?? "No matching emoji"));
    if (active) {
      const n = Math.ceil(active.choices.length / 8);
      root.child(list("emoji-grid-" + active.name + query, n, i => "row-" + i, i =>
        h_flex().h(32).children(active.choices.slice(i * 8, i * 8 + 8)
          .map(c => cell(c, true, active.name === recentName && !query)))).h(32 * Math.min(n, 5))
        .track_scroll(this.gridScroll)
        .on_item_click((key, cx) => { if (!key.startsWith("row-")) this.choose(key, cx); }));
    }
    return root.when(!query, el => el.child(div().text_size(13).child("Quick reactions"))
      .child(h_flex().children(quick.map(c => cell(c, false)))));
  }
}

export class EmojiPicker {
  constructor(input, cx) {
    this.input = input;
    cx.bind_keys([{keystroke:"escape", action:"close-emoji-picker", context:"ChatrixEmojiPicker"}]);
    this.choices = new EmojiChoices((emoji, cx) => {
      this.open = false;
      input.replace(emoji);
      input.focus();
      recordEmojiUse(emoji);
      cx.notify();
    }, cx);
  }
  render(room, thread, colors) {
    if (this.room !== room || this.thread !== thread) {
      this.open = false; this.room = room; this.thread = thread;
    }
    const toggle = (open, cx) => {
      this.open = open;
      if (open) this.choices.start(cx);
      else this.input.focus();
      cx.notify();
    };
    const title = thread ? "Choose thread emoji" : "Choose room emoji";
    const trigger = composerIcon("choose-emoji", "reaction", title, colors)
      .when(this.open, el => el.bg(colors.selected)).on_click((_, cx) => toggle(!this.open, cx));
    const picker = Popup.new("emoji-picker", trigger).anchor("bottom_left");
    if (!this.open) return picker;
    return picker.content(v_flex().id("emoji-options").w(284).max_w_full().p(8).gap(5).rounded(6).bg(colors.panel).text_color(colors.text)
        .key_context("ChatrixEmojiPicker").on_action("close-emoji-picker", (_, cx) => toggle(false, cx))
        .on_mouse_down_out((_, cx) => { this.open = false; cx.notify(); })
        .child(this.choices.render(colors)));
  }
}

import { div, list } from "gpui-kit";
import { Button, Input, InputState, Popup, h_flex, v_flex } from "gpui-base";
import { emojiCatalog, frequentEmoji, recordEmojiUse } from "chatrix";
import { emojiForEmoticon } from "./emoticons.js";

const quick = [
  ["👍", "thumbs up"], ["👎", "thumbs down"], ["😄", "smile"], ["🎉", "party popper"],
  ["😕", "confused face"], ["❤️", "red heart"], ["🚀", "rocket"], ["👀", "eyes"],
].map(([emoji, name]) => ({emoji, name}));

let catalog;
const recentName = "Frequently used";
const tabIcons = ["🕒", "😀", "🐕", "🍎", "⚽", "🚗", "💡", "⁉️", "🏁"];

export class EmojiChoices {
  constructor(choose) {
    this.choose = choose;
    this.search = InputState.new({placeholder:"Search emoji"});
    this.search.on("change", (_, cx) => { this.category = null; cx.notify(); });
    this.search.on("submit", (_, cx) => {
      if (this.search.value().trim() && this.first) this.choose(this.first.emoji, cx);
    });
  }
  start(cx) {
    catalog ??= emojiCatalog();
    this.tabFocus ??= tabIcons.map(() => cx.focus_handle());
    this.category = null;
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
    this.first = active?.choices[0];
    const cell = (choice, inGrid, recent = false) => {
      const selected = own?.includes(choice.emoji);
      const verb = own ? (selected ? "Remove " : "React with ") : "Insert ";
      const label = verb + (recent ? "frequently used " : "") + choice.name;
      const code = choice.shortcodes?.[0] ?? choice.shortcode;
      const button = Button.new(label).accessibility_label(label).tooltip(code ? `${choice.name} :${code}:` : choice.name)
        .w(32).h(32).rounded(5).cursor_pointer().hover(el => el.bg(colors.selected))
        .when(!!selected, el => el.bg(colors.selected)).disabled(!!selected && !mayRemove).child(choice.emoji);
      return inGrid ? button.item_action(choice.emoji) : button.on_click((_, cx) => this.choose(choice.emoji, cx));
    };
    const select = (group, cx) => {
      this.category = group.name;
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
    const root = v_flex().w(268).max_w_full().gap(5).child(tabs)
      .child(Input.new(this.search).w_full().h(32).px(6).bg(colors.field))
      .child(div().text_size(13).child(active?.name ?? "No matching emoji"));
    if (active) {
      const n = Math.ceil(active.choices.length / 8);
      root.child(list("emoji-grid-" + active.name + query, n, i => "row-" + i, i =>
        h_flex().h(32).children(active.choices.slice(i * 8, i * 8 + 8)
          .map(c => cell(c, true, active.name === recentName && !query)))).h(32 * Math.min(n, 5))
        .on_item_click((key, cx) => { if (!key.startsWith("row-")) this.choose(key, cx); }));
    }
    return root.when(!query, el => el.child(div().text_size(13).child("Quick reactions"))
      .child(h_flex().children(quick.map(c => cell(c, false)))));
  }
}

export class EmojiPicker {
  constructor(input) {
    this.input = input;
    this.choices = new EmojiChoices((emoji, cx) => {
      this.open = false;
      input.replace(emoji);
      input.focus();
      recordEmojiUse(emoji);
      cx.notify();
    });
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
    const picker = Popup.new("emoji-picker", Button.new("choose-emoji").accessibility_label(title).tooltip(title).cursor_pointer().p(4)
      .on_click((_, cx) => toggle(!this.open, cx)).child("☺")).anchor("bottom_left");
    if (!this.open) return picker;
    return picker.content(v_flex().id("emoji-options").w(284).max_w_full().p(8).gap(5).rounded(6).bg(colors.panel).text_color(colors.text)
        .on_key_down((event, cx) => {
          if (event.key === "escape") { toggle(false, cx); cx.stop_propagation(); }
        })
        .on_mouse_down_out((_, cx) => { this.open = false; cx.notify(); })
        .child(this.choices.render(colors)));
  }
}

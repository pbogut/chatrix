import { div } from "gpui-kit";
import { Button, Input, InputState, Popup, h_flex, v_flex } from "gpui-base";
import { emojiSuggestions, frequentEmoji, recordEmojiUse } from "chatrix";

const quick = [
  ["👍", "thumbs up"], ["👎", "thumbs down"], ["😄", "smile"], ["🎉", "party popper"],
  ["😕", "confused face"], ["❤️", "red heart"], ["🚀", "rocket"], ["👀", "eyes"],
].map(([emoji, name]) => ({emoji, name}));

export class EmojiChoices {
  constructor(choose) {
    this.choose = choose;
    this.search = InputState.new({placeholder:"Search emoji"});
    this.search.on("change", (_, cx) => cx.notify());
    this.search.on("submit", (_, cx) => {
      const [choice] = emojiSuggestions(this.search.value());
      if (choice) this.choose(choice.emoji, cx);
    });
  }
  start() {
    this.search.set_value("");
    this.search.focus();
  }
  render(colors, own, mayRemove = true) {
    const results = this.search.value().trim() ? emojiSuggestions(this.search.value()) : null;
    const frequent = results ? [] : frequentEmoji();
    const section = (name, choices, recent = false) => v_flex().gap(4)
      .child(div().text_size(13).child(name))
      .child(h_flex().flex_wrap().children(choices.map(choice => {
        const selected = own?.includes(choice.emoji);
        const verb = own ? (selected ? "Remove " : "React with ") : "Insert ";
        const label = verb + (recent ? "frequently used " : "") + choice.name;
        return Button.new(label).accessibility_label(label).tooltip(choice.name)
          .w(32).h(32).rounded(5).cursor_pointer().hover(el => el.bg(colors.selected))
          .when(!!selected, el => el.bg(colors.selected)).disabled(!!selected && !mayRemove)
          .on_click((_, cx) => this.choose(choice.emoji, cx)).child(choice.emoji);
      })));
    return v_flex().gap(5).child(Input.new(this.search).w_full().h(32).px(6).bg(colors.field))
      .when(frequent.length > 0, el => el.child(section("Frequently used", frequent, true)))
      .child(results ? section(results.length ? "Search results" : "No matching emoji", results)
        : section("Quick reactions", quick));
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
      if (open) this.choices.start();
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

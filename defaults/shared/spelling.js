import { div } from "gpui-kit";
import { Button, Popup, v_flex } from "gpui-base";
import { checkSpelling, spellingSuggestions, addSpellingWord, presentation, selectedRoom } from "chatrix";

export class Spellcheck {
  constructor(input, cx) {
    this.input = input;
    this.words = [];
    cx.bind_keys([{keystroke:"shift-f10", action:"spelling-menu", context:"ChatrixSpelling > Input"}]);
  }
  open(cx) {
    if (!this.enabled) return;
    const text = this.input.value(), {start, end} = this.input.selected_range();
    const word = text === this.text && this.words.find(w => w.start <= start && w.end >= end);
    this.menu = {...word, text, selection:{start, end}, room:selectedRoom(), scope:this.scope,
      suggestions:word ? spellingSuggestions(word.word) : []};
    cx.notify();
  }
  editor(editor, colors, cx, enabled, thread) {
    const text = this.input.value(), p = presentation();
    this.enabled = enabled;
    this.scope = JSON.stringify([selectedRoom(), thread]);
    const key = JSON.stringify([this.scope, text, enabled, p.spellcheck, p.spellcheckLanguages, p.spellingDictionary]);
    if (this.key !== key) {
      this.key = key;
      this.menu = null;
      this.words = [];
      this.delay?.cancel();
      this.delay = cx.timer.after(p.spellcheck && enabled ? 200 : 0, cx => {
        this.delay = null;
        if (this.input.value() !== text) return;
        this.text = text;
        this.error = null;
        try {
          const tokens = this.input.tokens();
          this.words = enabled ? checkSpelling(text).filter(w =>
            !tokens.some(t => w.start < t.range.end && w.end > t.range.start)) : [];
        } catch (e) { this.error = String(e.message || e); }
        // Two keys per range. Keep the full suggestion list locally.
        const ranges = this.words.slice(0, 512).map(({start, end}) => ({start, end}));
        this.input.set_underlines(text, ranges, "#ef4444");
        cx.notify();
      });
    }
    const wrapper = div().id("spelling-editor").key_context("ChatrixSpelling")
      .on_action("spelling-menu", (_, cx) => this.open(cx))
      .on_mouse_up("right", (_, cx) => this.open(cx))
      .on_key_down((e, cx) => {
        if (e.key === "escape" && this.menu) {
          this.menu = null; this.input.focus(); cx.stop_propagation(); cx.notify();
        }
      });
    const menu = this.menu;
    return wrapper.child(Popup.new("spelling-suggestions", editor).anchor("bottom_left").w_full()
      .when(!!menu, popup => popup.content(v_flex().p(6).gap(3).rounded(6).border_1().border_color(colors.border).bg(colors.field).text_color(colors.text)
        .on_mouse_down_out((_, cx) => { this.menu = null; cx.notify(); })
        .when(!!menu.word, el => el.child(div().child("Spelling: " + menu.word)))
        .when(!!menu.word && !menu.suggestions.length, el => el.child(div().child("No suggestions")))
        .children(menu.suggestions.map(word => Button.new("spelling-" + word).child(word)
          .accessibility_label("Replace " + menu.word + " with " + word).p(4).cursor_pointer()
          .hover(el => el.bg(colors.field)).on_click((_, cx) => {
            if (selectedRoom() === menu.room && this.scope === menu.scope && this.input.value() === menu.text) {
              this.input.set_selected_range({start:menu.start, end:menu.end});
              this.input.replace(word);
            }
            this.menu = null; this.input.focus(); cx.notify();
          })))
        .when(!!menu.word, el => el.child(Button.new("learn-spelling").child("Add to dictionary").accessibility_label("Add " + menu.word + " to dictionary")
          .on_click((_, cx) => {
            this.menu = null; this.input.focus();
            cx.spawn(async cx => {
              try { await addSpellingWord(menu.word); }
              catch (e) { this.error = String(e.message || e); }
              cx.notify();
            });
            cx.notify();
          })))
        .children([["undo", "Undo"], ["redo", "Redo"], ["cut", "Cut"], ["copy", "Copy"],
          ["paste", "Paste"], ["paste_and_match_style", "Paste and Match Style"], ["select_all", "Select all"]]
          .map(([action, label]) => this.input.edit_button("editor-" + action, action).child(label).accessibility_label(label)
            .px(8).py(4).justify_start().rounded(3).hover(el => el.bg(colors.selected))
            .when((action === "cut" || action === "copy") && menu.selection.start === menu.selection.end,
              el => el.text_color(colors.muted))
            .disabled((action === "cut" || action === "copy") && menu.selection.start === menu.selection.end
              || action === "select_all" && !menu.text)
            .on_click((_, cx) => {
              this.menu = null; cx.notify();
            })))
        .child(Button.new("dismiss-editor-menu").child("Dismiss editor menu").accessibility_label("Dismiss editor menu").on_click((_, cx) => {
          this.menu = null; this.input.focus(); cx.notify();
        })))))
      .when(!!this.error, el => el.child(div().text_size(12).child("Spell check: " + this.error)));
  }
}

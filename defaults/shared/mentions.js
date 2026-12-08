import { div } from "gpui-kit";
import { Button, h_flex, v_flex, Popup } from "gpui-base";
import { contactLabel, members, mentionMarkup, mentionSpans, emojiSuggestions, presentation, selectedRoom, recallComposerDraft } from "chatrix";
import { avatar } from "./avatar.js";
import { formatDraft } from "./format.js";
import { replaceEmoticon } from "./emoticons.js";
import { bindEditKeys, editKey } from "./edit-navigation.js";
import { Spellcheck } from "./spelling.js";

const markdownKeys = {
  b:"bold", i:"italics", e:"code", "shift-l":"link", ">":"quote", "shift->":"quote",
};
const delimiters = {'"':'"', "_":"_", "`":"`", "'":"'", "*":"*", "~":"~", "$":"$", "(":")", "[":"]", "{":"}", "<":">"};

export class MentionCompletion {
  constructor(input, cx) {
    this.input = input;
    this.spelling = new Spellcheck(input, cx);
    this.highlight = 0;
    bindEditKeys(cx, "ChatrixComposer", false);
    cx.bind_keys([
      {keystroke:"ctrl-alt-up", action:"history-older", context:"ChatrixComposer > Input"},
      {keystroke:"ctrl-alt-down", action:"history-newer", context:"ChatrixComposer > Input"},
    ]);
    cx.bind_keys(Object.entries(markdownKeys).map(([key, style]) => ({
      keystroke:"secondary-" + key, action:"format-" + style, context:"ChatrixMarkdown",
    })));
    cx.bind_keys(["escape", "up", "down", "tab"].map(key => ({
      keystroke:key, action:"mention-" + key, context:"ChatrixMention > Input",
    })));
    input.on("change", (_, cx) => {
      if (input.value() !== this.restoredText) {
        this.restoredText = null;
        if (presentation().autoReplaceEmoji) replaceEmoticon(input, false);
      }
      this.dismissed = null; this.highlight = 0;
      this.delay?.cancel();
      this.delay = null;
      const delay = presentation().autocompleteDelay;
      if (!this.showing && delay && this.query()) {
        this.delay = cx.timer.after(delay, cx => { this.delay = null; cx.notify(); });
      }
      cx.notify();
    });
  }
  restore(text, cx, caret = null) {
    this.restoredText = text;
    const tokens = mentionSpans(text).map(({start, end, user}) => ({
      range: {start, end}, token: {id:user, text:text.slice(start, end), label:user},
    }));
    this.input.set_value(text);
    // Restore inline tokens and put the caret after the saved draft once the
    // native input has received its new text.
    if (text) cx.timer.after(0, () => {
      if (this.input.value() !== text) return;
      if (tokens.length) this.input.set_value({text, tokens});
      const offset = caret ?? text.length;
      this.input.set_selected_range({start:offset, end:offset});
      if (caret !== null) this.input.focus();
    });
    this.dismissed = text;
  }
  query() {
    const text = this.input.value(), {start, end} = this.input.selected_range();
    if (this.dismissed === text || start !== end) return null;
    if (end < text.length && !/\s/.test(text[end])) return null;
    const before = text.slice(0, end);
    const member = /(?:^|\s)(@[^\s@()[\]<>]*)$/.exec(before);
    const match = member || /(?:^|\s)(:[+\w-]{2,}:?)$/.exec(before);
    if (!match || (!member && !presentation().suggestEmoji)) return null;
    return {emoji:!member, term:match[1].slice(1).toLowerCase(), start:end - match[1].length, end};
  }
  choices(query) {
    if (!query) return [];
    if (query.emoji) return emojiSuggestions(query.term);
    return members().filter(m => [m.name, m.id.slice(1), contactLabel(m.id)]
      .some(value => value && value.toLowerCase().includes(query.term))).slice(0, 8);
  }
  choose(choice) {
    const query = this.query();
    if (!query || !choice || query.emoji !== !!choice.emoji) return false;
    const range = {start:query.start, end:query.end};
    if (choice.emoji) {
      this.input.set_selected_range(range);
      this.input.replace(choice.emoji);
    } else {
      this.input.replace_range_with_token(range, {id:choice.id, text:mentionMarkup(choice.id), label:choice.id});
      if (range.start === 0 && presentation().insertTrailingColon) this.input.replace(":");
    }
    if (this.input.selected_range().end === this.input.value().length) this.input.replace(" ");
    this.input.focus();
    return true;
  }
  complete() {
    return !this.delay && this.choose(this.choices(this.query())[this.highlight]);
  }
  editor(editor, colors, enabled = true, thread = null, cx) {
    const choices = enabled ? this.choices(this.query()) : [];
    this.showing = choices.length > 0 && !this.delay;
    const showAvatar = presentation().showMentionAvatars;
    const pill = (user, name, picture) => h_flex().items_center().gap(3).rounded(6).px(3).bg(colors.selected)
      .when(showAvatar, el => el.child(avatar(picture, name, user, 16))).child(div().text_size(13).child(name));
    editor.token(({token}) => {
      const member = members().find(m => m.id === token.id);
      return pill(token.id, contactLabel(token.id) || member?.name || token.id, member?.avatar);
    });
    const wrapper = div().id("mention-input").flex_1().min_w(0);
    if (choices.length) {
      const move = (by, cx) => {
        this.delay?.cancel(); this.delay = null;
        this.highlight = (this.highlight + choices.length + by) % choices.length;
        cx.notify();
      };
      wrapper.key_context("ChatrixMention")
        .on_action("mention-escape", (_, cx) => { this.dismissed = this.input.value(); cx.notify(); })
        .on_action("mention-up", (_, cx) => move(-1, cx))
        .on_action("mention-down", (_, cx) => move(1, cx))
        .on_action("mention-tab", (_, cx) => { this.choose(choices[this.highlight]); cx.notify(); });
    }
    wrapper.child(Popup.new("mention-completion", this.spelling.editor(editor.w_full(), colors, cx, enabled, thread)).anchor("bottom_left").w_full()
      .when(this.showing, el => el.content(v_flex().p(6).w(250).rounded(6).bg(colors.panel).text_color(colors.text)
        .children(choices.map((m, i) => {
          const name = m.emoji ? m.name : contactLabel(m.id) || m.name || m.id;
          const row = Button.new(m.emoji || m.id).w_full().justify_start().items_center().gap(6).p(4).rounded(5).cursor_pointer()
            .bg(i === this.highlight ? colors.selected : colors.panel).hover(row => row.bg(colors.field))
            .on_click((_, cx) => { this.choose(m); cx.notify(); });
          if (m.emoji) return row.accessibility_label("Insert " + name).child(m.emoji)
            .child(div().truncate().child(m.shortcode ? ":" + m.shortcode + ":" : name));
          return row.accessibility_label("Mention " + name + " " + m.id)
            .child(avatar(m.avatar, name, m.id, 24)).child(v_flex().min_w(0).child(div().truncate().child(name))
              .child(div().truncate().text_size(12).text_color(colors.muted).child(m.id)));
         })))));
    if (!enabled) return wrapper;
    const markdown = presentation().markdown;
    const editorKeys = div().flex_1().min_w(0).key_context(markdown ? "ChatrixComposer ChatrixMarkdown" : "ChatrixComposer")
      .on_action("edit-previous", (_, cx) => {
        if (choices.length) { cx.propagate(); return; }
        editKey(this.input, selectedRoom(), thread, null, "previous", cx);
      });
    if (presentation().surroundWith) {
      editorKeys.on_key_down((event, cx) => {
        const prefix = event.key_char;
        if (!Object.hasOwn(delimiters, prefix)) return;
        const {start, end} = this.input.selected_range();
        if (start === end) return;
        formatDraft(this.input, prefix, delimiters[prefix]);
        cx.stop_propagation();
      });
    }
    for (const direction of ["older", "newer"]) {
      editorKeys.on_action("history-" + direction, (_, cx) => {
        const text = thread ? recallComposerDraft(selectedRoom(), direction, thread)
          : recallComposerDraft(selectedRoom(), direction);
        if (text !== null) this.restore(text, cx);
      });
    }
    if (markdown) {
      for (const style of new Set(Object.values(markdownKeys))) {
        editorKeys.on_action("format-" + style, () => formatDraft(this.input, style));
      }
    }
    return editorKeys.child(wrapper);
  }
}

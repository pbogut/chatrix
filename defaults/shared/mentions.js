import { div } from "gpui-kit";
import { h_flex, v_flex, Popup } from "gpui-base";
import { contactLabel, members, mentionMarkup, mentionSpans } from "chatrix";
import { avatar } from "./avatar.js";

export class MentionCompletion {
  constructor(input, cx) {
    this.input = input;
    this.highlight = 0;
    cx.bind_keys(["escape", "up", "down", "tab"].map(key => ({
      keystroke:key, action:"mention-" + key, context:"ChatrixMention > Input",
    })));
    input.on("change", (_, cx) => { this.dismissed = null; this.highlight = 0; cx.notify(); });
  }
  restore(text, cx) {
    const tokens = mentionSpans(text).map(({start, end, user}) => ({
      range: {start, end}, token: {id:user, text:text.slice(start, end), label:user},
    }));
    this.input.set_value(text);
    // The host accepts text during render, but installing tokens needs an event or task.
    if (tokens.length) cx.timer.after(0, () => {
      if (this.input.value() === text) this.input.set_value({text, tokens});
    });
    this.dismissed = text;
  }
  query() {
    const text = this.input.value(), {start, end} = this.input.selected_range();
    if (this.dismissed === text || start !== end) return null;
    const match = /(?:^|\s)@([^\s@()[\]<>]*)$/.exec(text.slice(0, end));
    if (!match || (end < text.length && !/\s/.test(text[end]))) return null;
    return {term:match[1].toLowerCase(), start:end - match[1].length - 1, end};
  }
  choices(query) {
    if (!query) return [];
    return members().filter(m => [m.name, m.id.slice(1), contactLabel(m.id)]
      .some(value => value && value.toLowerCase().includes(query.term))).slice(0, 8);
  }
  choose(user) {
    const query = this.query();
    if (!query || !user) return false;
    this.input.replace_range_with_token({start:query.start, end:query.end},
      {id:user.id, text:mentionMarkup(user.id), label:user.id});
    if (this.input.selected_range().end === this.input.value().length) this.input.replace(" ");
    this.input.focus();
    return true;
  }
  complete() {
    return this.choose(this.choices(this.query())[this.highlight]);
  }
  editor(editor, colors, enabled = true) {
    const choices = enabled ? this.choices(this.query()) : [];
    const pill = (user, name, picture) => h_flex().items_center().gap(3).rounded(6).px(3).bg(colors.selected)
      .child(avatar(picture, name, user, 16)).child(div().text_size(13).child(name));
    editor.token(({token}) => {
      const member = members().find(m => m.id === token.id);
      return pill(token.id, contactLabel(token.id) || member?.name || token.id, member?.avatar);
    });
    const wrapper = div().id("mention-input").flex_1().min_w(0);
    if (choices.length) {
      const move = (by, cx) => {
        this.highlight = (this.highlight + choices.length + by) % choices.length;
        cx.notify();
      };
      wrapper.key_context("ChatrixMention")
        .on_action("mention-escape", (_, cx) => { this.dismissed = this.input.value(); cx.notify(); })
        .on_action("mention-up", (_, cx) => move(-1, cx))
        .on_action("mention-down", (_, cx) => move(1, cx))
        .on_action("mention-tab", (_, cx) => { this.choose(choices[this.highlight]); cx.notify(); });
    }
    return wrapper.child(Popup.new("mention-completion", editor.w_full()).anchor("bottom_left").w_full()
      .when(choices.length > 0, el => el.content(v_flex().p(6).w(250).rounded(6).bg(colors.panel).text_color(colors.text)
        .children(choices.map((m, i) => {
          const name = contactLabel(m.id) || m.name || m.id;
          return h_flex().id(m.id).items_center().gap(6).p(4).rounded(5).cursor_pointer()
            .bg(i === this.highlight ? colors.selected : colors.panel).hover(row => row.bg(colors.field))
            .accessibility_label("Mention " + name + " " + m.id).on_click((_, cx) => { this.choose(m); cx.notify(); })
            .child(avatar(m.avatar, name, m.id, 24)).child(v_flex().min_w(0).child(div().truncate().child(name))
              .child(div().truncate().text_size(12).text_color(colors.muted).child(m.id)));
        })))));
  }
}

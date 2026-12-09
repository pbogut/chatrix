import { Button, Popup, v_flex } from "gpui-base";
import { presentation } from "chatrix";
import { formatDraft } from "./format.js";

const formats = [
  {name:"Bold", key:"b", marker:"**"}, {name:"Italic", key:"i", marker:"*"},
  {name:"Strike-through", marker:"<del>", suffix:"</del>"}, {name:"Code", key:"e"},
  {name:"Quote", key:">", aliases:["shift->"]},
  {name:"Insert link", key:"shift-l"},
];

export class Formatting {
  constructor(input, cx, label = "Text formatting") {
    this.input = input;
    this.label = label;
    this.focus = formats.map(() => cx.focus_handle());
    cx.bind_keys(formats.filter(format => format.key).flatMap(({key, aliases = [], name}) => [key, ...aliases].map(key => ({
      keystroke:"secondary-" + key, action:"format-" + name,
      context:"ChatrixComposer > Input",
    }))));
  }
  apply(format, cx) {
    if (!presentation().markdown) return;
    const text = this.input.value();
    let {start, end} = this.input.selected_range();
    if (start === end) {
      const tokens = this.input.tokens();
      const before = tokens.filter(token => token.range.end <= start).at(-1)?.range.end ?? 0;
      const after = tokens.find(token => token.range.start >= end)?.range.start ?? text.length;
      while (start > before && !/\s/.test(text[start - 1])) start--;
      while (end < after && !/\s/.test(text[end])) end++;
    }
    while (start < end && /\s/.test(text[start])) start++;
    while (end > start && /\s/.test(text[end - 1])) end--;
    if (format.marker && /\n[^\S\n]*\n/.test(text.slice(start, end))) {
      formatDraft(this.input, format.marker, format.suffix || format.marker);
      this.close(cx);
      return;
    }
    if (end > start && format.name === "Insert link") {
      this.link(text, start, end);
    } else if (end > start && format.name === "Quote") {
      this.input.set_selected_range({start, end});
      const before = start && text[start - 1] !== "\n" ? "\n" : "";
      const after = end < text.length && text[end] !== "\n" ? "\n\n" : "\n";
      this.input.prefix_selected_lines("> ", before, after);
    } else if (end > start) {
      const selected = text.slice(start, end);
      let marker = format.marker, suffix = format.suffix || marker;
      if (format.name === "Code") {
        if (selected.includes("\n")) {
          marker = "```\n"; suffix = "\n```";
        } else {
          const longest = Math.max(0, ...[...selected.matchAll(/`+/g)].map(match => match[0].length));
          const leading = selected.match(/^`+/)?.[0].length || 0;
          const trailing = selected.match(/`+$/)?.[0].length || 0;
          const before = text.slice(0, start).match(/`+$/)?.[0].length || 0;
          const after = text.slice(end).match(/^`+/)?.[0].length || 0;
          const length = leading && leading === trailing && leading === longest ? leading
            : before > longest && before === after ? before : longest + 1;
          marker = suffix = "`".repeat(length);
        }
      }
      const matches = (left, right) => {
        if (format.name !== "Bold" && format.name !== "Italic") return left.endsWith(marker) && right.startsWith(suffix);
        const before = left.match(/\*+$/)?.[0].length || 0, after = right.match(/^\*+/)?.[0].length || 0;
        return marker === "**" ? before >= 2 && after >= 2 : before % 2 === 1 && after % 2 === 1;
      };
      const stars = format.name === "Bold" || format.name === "Italic";
      if (selected.length > marker.length + suffix.length
          && (stars ? matches(selected.match(/^\*+/)?.[0] || "", selected.match(/\*+$/)?.[0] || "")
            : selected.startsWith(marker) && selected.endsWith(suffix))) {
        start += marker.length; end -= suffix.length;
      }
      const remove = matches(text.slice(0, start), text.slice(end));
      if (format.name === "Code" && marker.includes("\n") && !remove) {
        if (start && text[start - 1] !== "\n") marker = "\n" + marker;
        if (end < text.length && text[end] !== "\n") suffix += "\n";
      }
      this.input.surround_selection(marker, suffix, remove, {start, end});
    }
    this.close(cx);
  }
  close(cx) {
    this.focusTask?.cancel();
    this.open = false; cx.notify();
    this.input.focus();
  }
  link(text, start, end) {
    // Mentions already carry their Matrix link as an atomic token.
    if (this.input.tokens().some(span => span.range.start < end && span.range.end > start)) return;
    const selected = text.slice(start, end), link = selected.match(/^\[([\s\S]*)\]\(([^)]*)\)$/);
    let suffix = "]()";
    if (link) {
      start++; end = start + link[1].length;
      suffix = "](" + link[2] + ")";
    } else if (text[start - 1] === "[") {
      suffix = text.slice(end).match(/^\]\([^)]*\)/)?.[0] || suffix;
    }
    const remove = text[start - 1] === "[" && text.slice(end).startsWith(suffix);
    this.input.set_selected_range({start, end});
    this.input.surround_selection("[", suffix, remove);
    if (!remove) {
      const caret = this.input.selected_range().end + 2;
      this.input.set_selected_range({start:caret, end:caret});
    }
  }
  bind(element) {
    for (const format of formats) element = element.on_action("format-" + format.name, (_, cx) => this.apply(format, cx));
    return element;
  }
  render(colors) {
    const trigger = Button.new("formatting-trigger").accessibility_label(this.label).tooltip(this.label)
      .w(26).h(26).p(4).cursor_pointer().font_semibold()
      .on_click((_, cx) => {
        if (this.open) { this.close(cx); return; }
        this.open = true; cx.notify();
        this.focusTask = cx.timer.after(0, () => {
          if (this.open) this.focus[0].focus();
        });
      }).child("Aa");
    return Popup.new("formatting", trigger).anchor("bottom_left")
      .when(!!this.open, popup => popup.content(v_flex().p(6).gap(4).rounded(6).bg(colors.field).text_color(colors.text)
        .on_mouse_down_out((_, cx) => { this.focusTask?.cancel(); this.open = false; cx.notify(); })
        .on_key_down((event, cx) => {
          if (event.key === "escape") {
            this.close(cx); cx.stop_propagation(); return;
          }
          if (!["up", "down", "home", "end"].includes(event.key)) return;
          const current = this.focus.findIndex(handle => handle.is_focused());
          const count = this.focus.length;
          this.focus[event.key === "home" ? 0 : event.key === "end" ? count - 1
            : (current + (event.key === "up" ? count - 1 : 1)) % count].focus();
          cx.stop_propagation();
        })
        .children(formats.map((format, i) => Button.new("format-" + format.name).accessibility_label(format.name)
          .track_focus(this.focus[i]).justify_start().p(6).cursor_pointer().hover(el => el.bg(colors.selected))
          .focus(el => el.bg(colors.selected)).on_click((_, cx) => this.apply(format, cx)).child(format.name)))));
  }
}

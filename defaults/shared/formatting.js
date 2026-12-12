import { div, svg } from "gpui-kit";
import { Button, Popup, h_flex, v_flex } from "gpui-base";
import { presentation } from "chatrix";
import { formatDraft } from "./format.js";

const formats = [
  {name:"Bold", key:"b", marker:"**", icon:"bold"}, {name:"Italic", key:"i", marker:"*", icon:"italic"},
  {name:"Strike-through", marker:"<del>", suffix:"</del>", icon:"strike"}, {name:"Code", key:"e", icon:"code"},
  {name:"Quote", key:">", aliases:["shift->"], icon:"quote"},
  {name:"Insert link", key:"shift-l", icon:"link"},
];

export class Formatting {
  constructor(input, cx, label = "Text formatting") {
    this.input = input;
    this.label = label;
    this.focus = formats.map(() => cx.focus_handle());
    this.selectionFocus = formats.map(() => cx.focus_handle());
    input.on("focus", (_, cx) => { this.focused = true; this.updateSelection(cx); });
    input.on("blur", (_, cx) => {
      this.focused = false;
      this.blurTask?.cancel();
      this.blurTask = cx.timer.after(0, cx => {
        if (!this.focused && !this.selectionFocus.some(handle => handle.is_focused())) {
          this.selectionOpen = false; cx.notify();
        }
      });
    });
    input.on("selection", (_, cx) => this.updateSelection(cx));
    input.on("change", (_, cx) => { this.selectionOpen = false; cx.notify(); });
    cx.bind_keys([{keystroke:"escape", action:"dismiss-selection-formatting", context:"ChatrixSelectionFormatting > Input"}]);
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
    this.dismissSelection();
    this.open = false; cx.notify();
    this.input.focus();
  }
  selectionKey() {
    const {start, end} = this.input.selected_range();
    return JSON.stringify([this.input.value(), start, end]);
  }
  dismissSelection() {
    this.selectionOpen = false;
    this.dismissed = this.selectionKey();
  }
  updateSelection(cx) {
    const {start, end} = this.input.selected_range(), text = this.input.value();
    if (start === end) this.dismissed = null;
    const focused = this.focused || this.selectionFocus.some(handle => handle.is_focused());
    this.selectionOpen = !!(focused && !this.open && presentation().markdown
      && text.slice(start, end).trim() && this.selectionKey() !== this.dismissed);
    cx.notify();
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
  menuActions() {
    return formats.map(format => [format.name, "format-" + format.icon, cx => this.apply(format, cx)]);
  }
  editor(editor, colors) {
    const anchor = this.input.selection_anchor();
    const shown = this.selectionOpen && presentation().markdown && !this.open && anchor;
    // The conditional key handler must not change the native editor's ID path.
    return div().id("selection-formatting-editor").w_full()
      .when(!!shown, popup => popup.key_context("ChatrixSelectionFormatting")
        .on_action("dismiss-selection-formatting", (_, cx) => this.close(cx)))
      .child(Popup.new("selection-formatting", editor).w_full().anchor("bottom_left")
      .when(!!shown, popup => popup.anchor_position(anchor.x, anchor.y - 2)
        .content(h_flex().h(34).border_1().border_color(colors.border).rounded(8)
          .bg(colors.background).text_color(colors.muted).role("toolbar").accessibility_label("Selection formatting")
          .on_mouse_down_out((_, cx) => { this.dismissSelection(); cx.notify(); })
          .on_key_down((event, cx) => {
            const current = this.selectionFocus.findIndex(handle => handle.is_focused());
            if (current < 0) return;
            if (event.key === "escape") { this.close(cx); cx.stop_propagation(); return; }
            if (!["left", "right", "home", "end"].includes(event.key)) return;
            this.selectionFocus[event.key === "home" ? 0 : event.key === "end" ? formats.length - 1
              : (current + (event.key === "left" ? formats.length - 1 : 1)) % formats.length].focus();
            cx.stop_propagation();
          })
          .children(formats.map((format, i) => Button.new("selection-" + format.name)
            .accessibility_label("Selection " + format.name).tooltip(format.name).track_focus(this.selectionFocus[i])
            .w(28).h(28).m(2).p(4).rounded(6).justify_center().cursor_pointer()
            .hover(el => el.bg(colors.selected).text_color(colors.text))
            .focus(el => el.bg(colors.selected).text_color(colors.text))
            .on_click((_, cx) => this.apply(format, cx))
            .child(svg("shipped/icons/format-" + format.icon + ".svg").w(20).h(20)))))));
  }
  render(colors) {
    const trigger = Button.new("formatting-trigger").accessibility_label(this.label).tooltip(this.label)
      .w(26).h(26).p(4).cursor_pointer().font_semibold()
      .on_click((_, cx) => {
        if (this.open) { this.close(cx); return; }
        this.dismissSelection();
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

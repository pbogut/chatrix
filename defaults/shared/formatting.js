import { Button, Popup, v_flex } from "gpui-base";
import { presentation } from "chatrix";

const formats = [{name:"Bold", key:"b", marker:"**"}, {name:"Italic", key:"i", marker:"*"}];

export class Formatting {
  constructor(input, cx, context, label = "Text formatting") {
    this.input = input;
    this.label = label;
    this.focus = formats.map(() => cx.focus_handle());
    cx.bind_keys(formats.map(({key, name}) => ({
      keystroke:"secondary-" + key, action:"format-" + name,
      context:context + " && Input && !ChatrixThreadEdit",
    })));
  }
  apply(format, cx) {
    if (!presentation().markdown) return;
    const text = this.input.value(), marker = format.marker;
    let {start, end} = this.input.selected_range();
    if (start === end) {
      while (start > 0 && !/\s/.test(text[start - 1])) start--;
      while (end < text.length && !/\s/.test(text[end])) end++;
    }
    while (start < end && /\s/.test(text[start])) start++;
    while (end > start && /\s/.test(text[end - 1])) end--;
    if (end > start) {
      const selected = text.slice(start, end);
      const matches = (left, right) => {
        const before = left.match(/\*+$/)?.[0].length || 0, after = right.match(/^\*+/)?.[0].length || 0;
        return marker === "**" ? before >= 2 && after >= 2 : before % 2 === 1 && after % 2 === 1;
      };
      if (selected.length > marker.length * 2
          && matches(selected.match(/^\*+/)?.[0] || "", selected.match(/\*+$/)?.[0] || "")) {
        start += marker.length; end -= marker.length;
      }
      this.input.set_selected_range({start, end});
      this.input.surround_selection(marker, marker, matches(text.slice(0, start), text.slice(end)));
    }
    this.open = false;
    this.input.focus();
    cx.notify();
  }
  bind(element) {
    for (const format of formats) element = element.on_action("format-" + format.name, (_, cx) => this.apply(format, cx));
    return element;
  }
  render(colors) {
    const trigger = Button.new("formatting-trigger").accessibility_label(this.label).tooltip(this.label)
      .w(26).h(26).p(4).cursor_pointer().font_semibold()
      .on_click((_, cx) => {
        this.open = !this.open; cx.notify();
        if (this.open) cx.timer.after(0, () => this.focus[0].focus());
        else this.input.focus();
      }).child("Aa");
    return Popup.new("formatting", trigger).anchor("bottom_left")
      .when(!!this.open, popup => popup.content(v_flex().p(6).gap(4).rounded(6).bg(colors.field).text_color(colors.text)
        .on_mouse_down_out((_, cx) => { this.open = false; cx.notify(); })
        .on_key_down((event, cx) => {
          if (event.key === "escape") {
            this.open = false; this.input.focus(); cx.notify(); cx.stop_propagation(); return;
          }
          if (!["up", "down", "home", "end"].includes(event.key)) return;
          const current = this.focus.findIndex(handle => handle.is_focused());
          this.focus[event.key === "home" ? 0 : event.key === "end" ? 1 : (current + 1) % 2].focus();
          cx.stop_propagation();
        })
        .children(formats.map((format, i) => Button.new("format-" + format.name).accessibility_label(format.name)
          .track_focus(this.focus[i]).justify_start().p(6).cursor_pointer().hover(el => el.bg(colors.selected))
          .focus(el => el.bg(colors.selected)).on_click((_, cx) => this.apply(format, cx)).child(format.name)))));
  }
}

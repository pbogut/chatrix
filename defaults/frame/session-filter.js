import { div, svg } from "gpui-kit";
import { Button, Popup, ScrollHandle, Toggle, h_flex, v_flex } from "gpui-base";
import { sessionFilterLabel } from "./language.js";

const filters = [
  ["All"],
  ["Verified", "Ready for secure messaging"],
  ["Unverified", "Not ready for secure messaging"],
  ["Inactive", "Inactive for 90 days or longer"],
];

export class SessionFilter {
  constructor(cx) {
    this.trigger = cx.focus_handle();
    this.items = filters.map(() => cx.focus_handle());
    this.scroll = ScrollHandle.new();
  }
  render(current, choose, language, {colors:c, fontDelta}, t, disabled) {
    const show = t("Show: {filter}", {filter:sessionFilterLabel(current, language)});
    const focus = (i, cx) => {
      this.items[i].focus();
      this.scroll.scroll_to_item(i);
      cx.notify();
    };
    const open = cx => {
      if (disabled) return;
      this.open = true;
      focus(filters.findIndex(([name]) => name === current), cx);
    };
    const close = cx => {
      this.open = false;
      this.trigger.focus();
      cx.notify();
    };
    const trigger = Button.new("show-sessions").track_focus(this.trigger).accessibility_label(show)
      .disabled(disabled).min_h(26 + fontDelta).pl(9).pr(4).gap(8).items_center().text_color(c.muted).text_size(13 + fontDelta).rounded(4)
      .cursor_pointer().hover(el => el.bg(c.selected)).focus(el => el.bg(c.selected))
      .on_click((_, cx) => open(cx)).on_key_down(({key}, cx) => {
        if (key === "down" || key === "up") { open(cx); cx.stop_propagation(); }
      })
      .child(show).child(svg("shipped/icons/chevron-down.svg").w(18).h(18));
    const popup = Popup.new("session-filter", trigger).anchor("top_right").pr(11).mr(-11);
    if (!this.open) return popup;
    const viewport = window.viewport_size();
    const menu = v_flex().id("session-choices").mt(3)
      .w(Math.min(viewport.width - 16, 258 + Math.max(0, fontDelta) * 12))
      .max_h(Math.min(viewport.height - 20, 226 + Math.max(0, fontDelta) * 6))
      .overflow_y_scroll().track_scroll(this.scroll)
      .px(20).py(12).rounded(8).border(1).border_color(c.border).shadow_lg()
      .bg(c.field).text_color(c.text).text_size(12 + fontDelta)
      .key_context("ChatrixSessionMenu").on_action("dismiss-session-menu", (_, cx) => close(cx))
      .on_mouse_down_out((_, cx) => { cx.stop_propagation(); close(cx); })
      .on_key_down(({key}, cx) => {
        if (!["home", "end", "up", "down"].includes(key)) return;
        const i = this.items.findIndex(item => item.is_focused()), n = this.items.length;
        const next = key === "home" ? 0 : key === "end" ? n - 1 : (i + (key === "up" ? -1 : 1) + n) % n;
        focus(next, cx);
        cx.stop_propagation();
      });
    filters.forEach(([name, description], i) => {
      const label = sessionFilterLabel(name, language);
      const option = Toggle.new("filter-" + name).track_focus(this.items[i]).pressed(current === name)
        .accessibility_label(label).w_full().py(8).items_start().justify_start().cursor_pointer().rounded(4)
        .line_height(`${15 + fontDelta}px`)
        .focus(el => el.bg(c.selected))
        .on_change((_, cx) => { close(cx); if (current !== name) choose(name, cx); })
        .child(h_flex().flex_none().w(20).when(current === name, el => el.child(svg("shipped/icons/check.svg").w(14).h(14))))
        .child(v_flex().flex_1().min_w(0).child(div().font_semibold().child(label))
          .when(!!description, el => el.child(div().text_color(c.muted).child(t(description)))));
      // The window can clamp the popup under a stationary pointer. Only a
      // mouse move should take focus from the selected or keyboard option.
      menu.child(div().id("choice-" + name).flex_none().when(!description, el => el.mb(4))
        .on_mouse_move(() => {
          if (this.open && !this.items[i].is_focused()) this.items[i].focus();
        }).child(option));
    });
    return popup.content(menu);
  }
}

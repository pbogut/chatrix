import { div, svg } from "gpui-kit";
import { Button, Popup, ScrollHandle, h_flex, v_flex } from "gpui-base";

export class SessionMenu {
  constructor(cx, count) {
    this.trigger = cx.focus_handle();
    this.items = Array.from({length:count}, () => cx.focus_handle());
    this.scroll = ScrollHandle.new();
  }
  focus(i, cx) {
    this.items[i].focus();
    this.scroll.scroll_to_item(i);
    cx.notify();
  }
  close(cx) {
    this.open = false;
    this.trigger.focus();
    cx.notify();
  }
  button(id, label, initial, disabled) {
    const show = cx => {
      if (disabled) return;
      this.open = true;
      this.focus(initial, cx);
    };
    return Button.new(id).track_focus(this.trigger).accessibility_label(label).disabled(disabled)
      .cursor_pointer().on_click((_, cx) => show(cx)).on_key_down(({key}, cx) => {
        if (key === "down" || key === "up") { show(cx); cx.stop_propagation(); }
      });
  }
  list(id, count) {
    return v_flex().id(id).overflow_y_scroll().track_scroll(this.scroll)
      .key_context("ChatrixSessionMenu").on_action("dismiss-session-menu", (_, cx) => this.close(cx))
      .on_mouse_down_out((_, cx) => { cx.stop_propagation(); this.close(cx); })
      .on_key_down(({key}, cx) => {
        if (!["home", "end", "up", "down"].includes(key)) return;
        const i = this.items.findIndex(item => item.is_focused());
        const next = key === "home" ? 0 : key === "end" ? count - 1 : (i + (key === "up" ? -1 : 1) + count) % count;
        this.focus(next, cx);
        cx.stop_propagation();
      });
  }
  choice(id, i, option) {
    // Clamping the popup under a stationary pointer must not steal keyboard focus.
    return div().id(id).flex_none().on_mouse_move(() => {
      if (this.open && !this.items[i].is_focused()) this.items[i].focus();
    }).child(option.track_focus(this.items[i]));
  }
}

export class SessionOptions extends SessionMenu {
  constructor(cx, id) {
    super(cx, 2);
    this.id = id;
  }
  heading(title, actions, disabled, {colors:c, fontDelta}, t) {
    const id = this.id;
    const row = h_flex().gap(8).items_start()
      .child(div().flex_1().min_w(0).role("heading").aria_level(2).accessibility_label(title)
        .min_h(31 + fontDelta).text_size(20 + fontDelta).line_height(`${25 + fontDelta}px`).font_semibold().child(title));
    if (disabled || !actions.length) this.open = false;
    if (!actions.length) return row;
    const label = t("Options: {section}", {section:title});
    const trigger = this.button(id, label, 0, disabled).tooltip(label)
      .flex_none().w(24).h(24).rounded(4).text_color(c.muted)
      .hover(el => el.bg(c.field)).focus(el => el.bg(c.selected))
      .child(svg("shipped/icons/more.svg").w(24).h(24));
    const popup = Popup.new(id + "-popup", trigger).anchor("top_right");
    if (this.open) {
      const viewport = window.viewport_size();
      const menu = this.list(id + "-list", actions.length).mt(7).min_w(148)
        .max_w(viewport.width - 16).max_h(viewport.height - 20)
        .rounded(8).shadow_lg().border(1).border_color(c.border).bg(c.panel)
        .text_color(c.criticalText).text_size(15 + fontDelta).line_height(`${23 + fontDelta}px`);
      actions.forEach(([text, action], i) => {
        const option = Button.new(id + "-action-" + i).accessibility_label(text).w_full().justify_start()
          .min_h(39 + fontDelta).pl(12).pr(17).py(8).cursor_pointer().focus(el => el.bg(c.selected))
          .when(!i, el => el.rounded_t(7)).when(i === actions.length - 1, el => el.rounded_b(7))
          .on_click((_, cx) => { this.close(cx); action(cx); }).child(text);
        menu.child(this.choice(id + "-choice-" + i, i, option));
      });
      popup.content(menu);
    }
    return row.child(popup);
  }
}

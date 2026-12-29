import { div, svg } from "gpui-kit";
import { h_flex, v_flex, Popup, ScrollHandle } from "gpui-base";
import { closeSettings } from "account";

export class SettingsTabs {
  constructor(cx, tabs) {
    this.items = tabs.map(tab => ({...tab, handle:cx.focus_handle()}));
    this.visible = this.items;
    this.scroll = ScrollHandle.new();
  }
  focus(index, cx) {
    this.visible[index].handle.focus();
    this.scroll.scroll_to_item(index);
    cx.notify();
  }
  render(active, panel, state, t, busy, locked, cx, {heading, compactAt = 1024, visibleArgs = [state]} = {}) {
    const {presentation:p, missingRecoveryKey} = state;
    const {colors:c, fontDelta} = p;
    const viewport = window.viewport_size().width;
    const narrow = viewport <= 1024, compact = viewport <= compactAt;
    const width = compact ? 40 : 220;
    // Keep focus on the same tab when rows change, or on the active tab if it disappears.
    const focused = this.items.find(item => item.handle.is_focused());
    const previous = this.visible;
    this.visible = this.items.filter(item => !item.visible || item.visible(...visibleArgs));
    if (focused && previous.indexOf(focused) !== this.visible.indexOf(focused)) {
      cx.timer.after(0, cx => {
        if (!focused.handle.is_focused()) return;
        const index = this.visible.indexOf(focused);
        this.focus(index < 0 ? this.visible.findIndex(item => item.name === active) : index, cx);
      });
    }
    const count = this.visible.length;
    const tabs = v_flex().id("settings-tabs").role("tab_list").accessibility_label(heading ?? t("Settings"))
      .w(width).h_full().flex_none().overflow_y_scroll().track_scroll(this.scroll)
      .key_context("ChatrixShortcuts").on_action("shortcuts-escape", () => { if (!locked) closeSettings(); })
      .on_action("shortcuts-home", (_, cx) => this.focus(0, cx))
      .on_action("shortcuts-end", (_, cx) => this.focus(count - 1, cx));
    for (const [i, {name, icon, open, request, handle}] of this.visible.entries()) {
      const label = t(name), selected = active === name;
      const disabled = !!(locked || (request && busy && !selected));
      // Room panels already name the selected tab. A persistent hint over
      // the panel would cover its controls at icon widths.
      const hint = compact && name === focused?.name && !(heading && selected);
      const background = selected ? c.field : c.background;
      // GPUI activates focused click targets on Enter and Space. Keep arrow
      // movement separate so browsing tabs never changes the open panel.
      const tab = h_flex().id("settings-" + icon).role("tab").aria_selected(selected)
        .accessibility_label(label).track_focus(handle).tab_stop(name === (focused?.name ?? active))
        .on_action("shortcuts-up", (_, cx) => this.focus((i + count - 1) % count, cx))
        .on_action("shortcuts-down", (_, cx) => this.focus((i + 1) % count, cx))
        .disabled(disabled).on_click((_, cx) => { if (!disabled && !selected) open(cx, p); })
        .w(width).h(40).flex_none().items_center().rounded(20)
        .text_size(15 + fontDelta).font_medium().text_color(selected ? c.text : c.muted)
        .bg(background).border(2).border_color(background).focus(el => el.border_color(c.text))
        .when(disabled, el => el.opacity(0.5))
        .when(!disabled, el => el.cursor_pointer().hover(el => el.text_color(c.text)))
        .when(!hint, el => el.tooltip(label))
        .when(compact, el => el.justify_center())
        .when(!compact, el => el.px(10).gap(12))
        .child(svg(`shipped/icons/${icon}.svg`).w(20).h(20).flex_none())
        .when(!compact, el => el.child(div().min_w(0).truncate().child(label)));
      let item = tab;
      if (name === "Encryption" && missingRecoveryKey) {
        // Paint above the rounded focus border, which crosses the compact dot.
        const inset = compact ? 4 : 16;
        if (!compact) tab.pr(30);
        item = div().relative().flex_none().child(tab)
          .child(div().absolute().right(inset).top(inset).w(8).h(8).rounded(4).bg(c.untrustedIcon));
      }
      tabs.child(hint ? Popup.new("settings-hint", item).anchor("left_center").flex_none()
        .content(div().pl(6).child(div().rounded(4).px(12).py(7).bg(c.text).text_color(c.background)
          .text_size(12 + fontDelta).child(label))) : item);
    }
    return h_flex().size_full().justify_center().bg(c.background).text_color(c.text).text_size(16 + fontDelta)
      .child(v_flex().size_full().max_w(1060).px(narrow ? 44 : 32).pt(narrow ? 69 : 74).pb(32).gap(36)
        .child(h_flex().pl(8).gap(6).text_size(24 + fontDelta).line_height("30px")
          .child(div().font_semibold().when(!!heading, el => el.min_w(0).truncate()).child(heading ?? t("Settings") + ":"))
          .when(!heading, el => el.child(t(active === "Keyboard" ? "Keyboard shortcuts" : active))))
        .child(h_flex().flex_1().min_h(0).gap(compact ? 32 : 60).child(tabs)
          .child(panel.role("tab_panel").accessibility_label(t(active)).flex_1().min_w(0).max_w(652))));
  }
}

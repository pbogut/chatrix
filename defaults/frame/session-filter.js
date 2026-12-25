import { div, svg } from "gpui-kit";
import { Popup, Toggle, h_flex, v_flex } from "gpui-base";
import { sessionFilterLabel } from "./language.js";
import { SessionMenu } from "./session-menu.js";

const filters = [
  ["All"],
  ["Verified", "Ready for secure messaging"],
  ["Unverified", "Not ready for secure messaging"],
  ["Inactive", "Inactive for 90 days or longer"],
];

export class SessionFilter extends SessionMenu {
  constructor(cx) {
    super(cx, filters.length);
  }
  render(current, choose, language, {colors:c, fontDelta}, t, disabled) {
    const show = t("Show: {filter}", {filter:sessionFilterLabel(current, language)});
    const trigger = this.button("show-sessions", show, filters.findIndex(([name]) => name === current), disabled)
      .min_h(26 + fontDelta).pl(9).pr(4).gap(8).items_center().text_color(c.muted).text_size(13 + fontDelta).rounded(4)
      .hover(el => el.bg(c.selected)).focus(el => el.bg(c.selected))
      .child(show).child(svg("shipped/icons/chevron-down.svg").w(18).h(18));
    const popup = Popup.new("session-filter", trigger).anchor("top_right").pr(11).mr(-11);
    if (!this.open) return popup;
    const viewport = window.viewport_size();
    const menu = this.list("session-choices", filters.length).mt(3)
      .w(Math.min(viewport.width - 16, 258 + Math.max(0, fontDelta) * 12))
      .max_h(Math.min(viewport.height - 20, 226 + Math.max(0, fontDelta) * 6))
      .px(20).py(12).rounded(8).border(1).border_color(c.border).shadow_lg()
      .bg(c.field).text_color(c.text).text_size(12 + fontDelta);
    filters.forEach(([name, description], i) => {
      const label = sessionFilterLabel(name, language);
      const option = Toggle.new("filter-" + name).pressed(current === name)
        .accessibility_label(label).w_full().py(8).items_start().justify_start().cursor_pointer().rounded(4)
        .line_height(`${15 + fontDelta}px`)
        .focus(el => el.bg(c.selected))
        .on_change((_, cx) => { this.close(cx); if (current !== name) choose(name, cx); })
        .child(h_flex().flex_none().w(20).when(current === name, el => el.child(svg("shipped/icons/check.svg").w(14).h(14))))
        .child(v_flex().flex_1().min_w(0).child(div().font_semibold().child(label))
          .when(!!description, el => el.child(div().text_color(c.muted).child(t(description)))));
      menu.child(this.choice("choice-" + name, i, option).when(!description, el => el.mb(4)));
    });
    return popup.content(menu);
  }
}

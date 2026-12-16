import { div, svg } from "gpui-kit";
import { Button, Checkbox, h_flex, v_flex } from "gpui-base";

export function sessionTile(d, {target, title, summary, expanded, selected, toggle, select}, p, t) {
  const {colors:c, fontDelta} = p;
  const icon = (name, size) => svg(`shipped/icons/${name}.svg`).w(size).h(size);
  const control = (el, label) => el.accessibility_label(label)
    .flex_none().w(32).h(32).rounded(4).items_center().justify_center().cursor_pointer()
    .hover(el => el.bg(c.selected)).focus(el => el.border(2).border_color(c.accent));
  const trust = t(d.verified ? "Verified" : "Unverified");
  const description = `${t(d.current ? "Current session" : "Session")}: ${title} · ${d.id}`;
  const details = t(expanded ? "Hide details for {target}" : "Device details for {target}", {target});
  const selection = t(selected ? "Deselect session {target}" : "Select session {target}", {target});
  return h_flex().id("session-tile-" + d.id).items_center()
    .when(!d.current && !d.manageSession, el => el.child(
      div().id("select-tooltip-" + d.id).tooltip(selection).mr(4).flex_none().child(control(Checkbox.new("select-" + d.id), selection)
        .checked(selected).on_change(select).flex().justify_start()
        .child(div().w(20).h(20).rounded(4).border(1).border_color(selected ? c.text : c.muted)
          .when(selected, box => box.bg(c.text).text_color(c.background).child(icon("check", 18)))))))
    .child(h_flex().id("session-" + d.id).flex_1().min_w(0).items_center().gap(8).mr(8)
      .cursor_pointer().rounded(4).hover(el => el.bg(c.field)).on_click((_, cx) => toggle(cx))
      .child(div().relative().flex_none().w(48).h(48)
        .child(div().rounded(20).w(40).h(40).p(8).bg(selected ? c.text : c.field)
          .text_color(selected ? c.background : c.muted).child(icon("devices", 24)))
        .child(div().absolute().bottom(0).right(0).w(24).h(24).rounded(12).p(4)
          .border(1).border_color(c.border).bg(c.background).text_color(d.verified ? c.verifiedIcon : c.untrustedIcon)
          .role("image").accessibility_label(trust).tooltip(trust).child(icon(d.verified ? "verified" : "alert", 14))))
      .child(v_flex().flex_1().min_w(0).gap(4)
        .child(div().font_semibold().text_size(20 + fontDelta).line_height(`${25 + fontDelta}px`)
          .truncate().tooltip(title).role("status").accessibility_label(description).child(title))
        .child(div().text_size(13 + fontDelta).line_height(`${19.5 + fontDelta}px`).text_color(c.muted)
          .role("status").accessibility_label(summary).child(summary))))
    .child(control(Button.new("details-" + d.id), details).tooltip(details).on_click((_, cx) => toggle(cx))
      .text_color(c.muted).when(expanded, el => el.bg(c.field))
      .child(icon(expanded ? "chevron-down" : "chevron-right", 20)));
}

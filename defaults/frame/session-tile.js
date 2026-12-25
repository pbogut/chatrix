import { div, svg } from "gpui-kit";
import { Button, Checkbox, h_flex, v_flex } from "gpui-base";
import { sessionSelection } from "./language.js";

const icon = (name, size) => svg(`shipped/icons/${name}.svg`).w(size).h(size);

function control(el, label, c) {
  return el.accessibility_label(label)
    .flex_none().w(32).h(32).rounded(4).items_center().justify_center().cursor_pointer()
    .hover(el => el.bg(c.selected)).focus(el => el.border(2).border_color(c.accent));
}

function selectionBox(id, label, checked, select, c) {
  return div().id("tooltip-" + id).tooltip(label).flex_none()
    .child(control(Checkbox.new(id), label, c).checked(checked).on_change(select).flex().justify_start()
      .child(div().w(20).h(20).rounded(4).border(1).border_color(checked ? c.text : c.muted)
        .when(checked, box => box.bg(c.text).text_color(c.background).child(icon("check", 18)))));
}

export function sessionHeader({count, all, select, filters, cancel, remove, language}, {colors:c, fontDelta}, t) {
  const selection = sessionSelection(count, language);
  const title = count ? selection.title : t("Sessions");
  const action = (id, label, text, run) => Button.new(id).accessibility_label(label)
    .cursor_pointer().min_h(32).items_center().font_semibold().underline().text_color(c.text)
    .focus(el => el.bg(c.selected)).hover(el => el.bg(c.selected)).on_click((_, cx) => run(cx)).child(text);
  return h_flex().id("session-list-header").gap(16).items_center().flex_wrap().min_h(48).px(16).py(8)
    .role("toolbar").accessibility_label(t("Other sessions"))
    .rounded(8).bg(c.field).text_color(c.muted).text_size(15 + fontDelta).mb(20)
    .when(!!select, el => el.child(selectionBox("all-sessions", t(all ? "Deselect all" : "Select all shown"), all, select, c)))
    .child(div().flex_1().min_w(96).role("status").accessibility_label(title).child(title))
    .when(!count, el => el.child(filters))
    .when(!!count, el => el
      .child(action("clear-selection", t("Cancel selection"), t("Cancel"), cancel))
      .child(action("review-sessions", selection.remove, selection.remove, remove)
        .text_color(c.criticalText)));
}

export function sessionTile(d, {target, title, summary, expanded, selected, toggle, select}, p, t) {
  const {colors:c, fontDelta} = p;
  const trust = t(d.verified ? "Verified" : "Unverified");
  const description = `${t(d.current ? "Current session" : "Session")}: ${title} · ${d.id}`;
  const details = t(expanded ? "Hide details for {target}" : "Device details for {target}", {target});
  const selection = t(selected ? "Deselect session {target}" : "Select session {target}", {target});
  return h_flex().id("session-tile-" + d.id).items_center()
    .when(d.current, el => el.role("status").accessibility_label(t("Current session") + " · " + trust))
    .when(!d.current && !d.manageSession, el => el.child(selectionBox("select-" + d.id, selection, selected, select, c).mr(4)))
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
    .child(control(Button.new("details-" + d.id), details, c).tooltip(details).on_click((_, cx) => toggle(cx))
      .text_color(c.muted).when(expanded, el => el.bg(c.field))
      .child(icon(expanded ? "chevron-down" : "chevron-right", 20)));
}

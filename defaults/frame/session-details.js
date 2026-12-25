import { div, svg } from "gpui-kit";
import { Toggle, h_flex, v_flex } from "gpui-base";

function metadata(d, activity, {colors:c, fontDelta}, t) {
  const section = v_flex().gap(24).child(div().child(t("Session details")));
  const group = (heading, rows) => {
    const fields = rows.filter(([, value]) => value);
    if (!fields.length) return;
    const table = v_flex().text_size(13 + fontDelta).line_height(`${19.5 + fontDelta}px`).text_color(c.muted);
    if (heading) table.child(div().px(1).py(1).role("heading").accessibility_label(t(heading))
      .child(t(heading).toUpperCase()));
    for (const [label, value] of fields) {
      table.child(h_flex().items_start().pt(8).pb(1).role("status").accessibility_label(`${t(label)}: ${value}`)
        .child(div().px(1).w(162).max_w("46%").flex_none().child(t(label)))
        .child(div().px(1).min_w(0).flex_1().text_color(c.text).child(value)));
    }
    section.child(table);
  };
  group(null, [["Session ID", d.id], ["Last activity", activity?.detail]]);
  group("Application", [["Name", d.appName], ["Version", d.appVersion], ["URL", d.appUrl]]);
  group("Device", [["IP address", d.ip]]);
  return section;
}

function notifications(d, {actionLabel, busy, changeNotifications}, {colors:c, fontDelta}, t) {
  const disabled = !d.notificationTarget || busy;
  const title = actionLabel(d.notifications ? "Session notifications: on" : "Session notifications: off");
  return h_flex().items_start().gap(8)
    .child(v_flex().flex_1().min_w(0).gap(4).child(t("Push notifications"))
      .child(div().text_size(12 + fontDelta).line_height(`${14 + fontDelta}px`).text_color(c.muted)
        .child(t("Receive push notifications on this session."))))
    .child(Toggle.new("notify-" + d.id).accessibility_label(title).pressed(d.notifications)
      .disabled(disabled).on_change(changeNotifications).flex_none().w(50).h(26).rounded(13).border(1).p(2)
      .items_center().justify_start().border_color(d.notifications ? c.brand : c.muted).bg(d.notifications ? c.brand : c.background)
      .when(d.notifications, el => el.justify_end())
      .when(disabled, el => el.opacity(0.5)).when(!disabled, el => el.cursor_pointer())
      .focus(el => el.border_color(c.text))
      .child(div().w(20).h(20).rounded(10).bg(d.notifications ? c.background : c.muted)));
}

export function sessionTrust(d, {target, explanation, learn, verify}, {colors:c, fontDelta}, t) {
  const heading = t(d.verified ? "Verified session" : "Unverified session");
  return h_flex().items_start().p(16).gap(16).rounded(8).border(1).border_color(c.panelDivider)
    .role("group").accessibility_label(`${heading}: ${target}`)
    .text_size(15 + fontDelta).line_height(`${22 + fontDelta}px`)
    .child(div().flex_none().w(40).h(40).rounded(8).p(12)
      .bg(d.verified ? c.activeMembers : c.criticalBadge).text_color(d.verified ? c.verifiedIcon : c.untrustedIcon)
      .child(svg(`shipped/icons/${d.verified ? "verified" : "alert"}.svg`).size_full()))
    .child(v_flex().flex_1().min_w(0).gap(4)
      .child(div().child(heading))
      .child(h_flex().items_center().flex_wrap().text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`)
        .child(div().role("status").accessibility_label(explanation).text_color(c.muted).mr(4).child(explanation))
        .child(learn))
      .when(!!verify, el => el.child(h_flex().mt(12).child(verify))));
}

export function sessionDetails(d, controls, p, t) {
  const {colors:c, fontDelta} = p;
  const {activity, heading, trust, footer} = controls;
  const card = v_flex().mt(12).ml(d.current ? 56 : 88).p(24).rounded(8).border(1).border_color(c.panelDivider)
    .text_size(15 + fontDelta).line_height(`${22 + fontDelta}px`)
    .child(v_flex().gap(24).child(heading).child(trust));
  const section = body => card.child(div().mt(20).pt(20).border_t(1).border_color(c.panelDivider).child(body));
  if (!d.manageSession) section(metadata(d, activity, p, t));
  if (d.notifications != null) section(notifications(d, controls, p, t));
  if (d.pushError) section(div().role("status").accessibility_label(d.pushError).text_color(c.criticalText).child(d.pushError));
  section(footer);
  return card;
}

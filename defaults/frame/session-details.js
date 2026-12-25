import { div, svg } from "gpui-kit";
import { Button, Toggle, h_flex, v_flex } from "gpui-base";

export function linkNewDevice({availability, busy, manual, show}, {colors:c, fontDelta}, t) {
  const reason = {
    unsupported:"Not supported by your account provider",
    missingKeys:"Set up or restore encryption on this device to show a QR code.",
    unknown:"Could not check QR sign-in support. Refresh sessions to try again.",
  }[availability];
  const enabled = availability === "ready" && !busy;
  const heading = t("Link new device"), action = t("Show QR code");
  const text = label => div().role("status").accessibility_label(t(label)).text_color(c.muted).child(t(label));
  return v_flex().flex_none().mb(40).text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`)
    .child(div().role("heading").aria_level(2).accessibility_label(heading).font_semibold()
      .text_size(20 + fontDelta).line_height(`${25 + fontDelta}px`).child(heading))
    .child(text("Use a QR code to sign in to another device and set up secure messaging.")
      .mt(24).text_size(15 + fontDelta).line_height(`${23 + fontDelta}px`))
    .child(h_flex().mt(16).child(Button.new("new-qr-session").accessibility_label(action)
      .min_h(39 + fontDelta).rounded(20).px(18).gap(12).items_center().text_size(15 + fontDelta).font_semibold()
      .text_color(c.background).disabled(!enabled)
      .when(!enabled, el => el.relative().child(div().absolute().inset_0().rounded(20).bg(c.text).opacity(0.4)))
      .when(enabled, el => el.bg(c.text).cursor_pointer().hover(el => el.bg(c.muted))
        .focus(el => el.border(2).border_color(c.accent)).on_click((_, cx) => show(cx)))
      .child(svg("shipped/icons/qr-code.svg").w(20).h(20).flex_none()).child(action)))
    .when(!!reason, el => el.child(text(reason).mt(8)))
    .when(manual && !!reason, el => el.child(text("Sign in on the new device, then verify it from Sessions.").mt(8)));
}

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

function sessionSecurityCard(kind, {heading, target, explanation, learn, action}, {colors:c, fontDelta}) {
  const [icon, background, color] = kind === "Inactive" ? ["inactive", c.field, c.muted]
    : kind === "Verified" ? ["verified", c.activeMembers, c.verifiedIcon]
    : ["alert", c.criticalBadge, c.untrustedIcon];
  const description = h_flex().items_center().flex_wrap().text_size(13 + fontDelta).line_height(`${20 + fontDelta}px`);
  if (target) {
    description.child(div().role("status").accessibility_label(explanation).text_color(c.muted).mr(4).child(explanation));
  } else {
    // Let the help button follow the last word of a multi-line recommendation.
    description.role("status").accessibility_label(explanation).gap_x((13 + fontDelta) / 4)
      .children(explanation.split(" ").map(word => div().max_w_full().text_color(c.muted).child(word)));
  }
  return h_flex().items_start().p(16).gap(16).rounded(8).border(1).border_color(c.panelDivider)
    .role("group").accessibility_label(target ? `${heading}: ${target}` : heading)
    .text_size(15 + fontDelta).line_height(`${22 + fontDelta}px`)
    .child(div().flex_none().w(40).h(40).rounded(8).p(12)
      .bg(background).text_color(color)
      .child(svg(`shipped/icons/${icon}.svg`).size_full()))
    .child(v_flex().flex_1().min_w(0).gap(4)
      .child(div().child(heading))
      .child(description.child(learn))
      .when(!!action, el => el.child(h_flex().mt(12).child(action))));
}

export function sessionTrust(d, {target, explanation, learn, verify}, p, t) {
  const heading = t(d.verified ? "Verified session" : "Unverified session");
  return sessionSecurityCard(d.verified ? "Verified" : "Unverified", {
    heading, target, explanation, learn, action:verify,
  }, p);
}

export function sessionLink(id, label, title, run, c) {
  return Button.new(id).accessibility_label(label).justify_start().max_w_full().cursor_pointer()
    .font_semibold().underline().focus(el => el.bg(c.selected)).hover(el => el.bg(c.selected))
    .on_click((_, cx) => run(cx)).child(title);
}

export function sessionAdvice(kind, {explanation, learn, count, review, disabled}, p, t) {
  const category = kind.toLowerCase() + " sessions";
  const more = t("Learn more");
  const help = count
    ? sessionLink("learn-" + kind, t("About " + category), more, learn, p.colors)
    : sessionLink("filter-help", more, more, learn, p.colors);
  const action = count && sessionLink("review-" + kind, t(`View all ${category} ({count})`, {count}),
    `${t("View all")} (${count})`, review, p.colors).min_h(23 + p.fontDelta).disabled(disabled);
  return sessionSecurityCard(kind, {
    heading:t(kind + " sessions"), explanation:t(explanation), learn:help, action,
  }, p);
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

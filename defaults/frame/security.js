import { div, svg } from "gpui-kit";
import { Button, Checkbox, h_flex, v_flex } from "gpui-base";

export function securitySettings(s, t, {
  page, scroll, busy, locked, backFocus, encryptionFocus, back, close, save,
  encryption, manage, storage, resetIndex, discovery, analytics, safety,
}) {
  const {colors:c, fontDelta:d} = s.presentation;
  const heading = (title, level = 2) => div().role("heading").aria_level(level).accessibility_label(title)
    .text_size((level === 2 ? 24 : 20) + d).line_height(`${(level === 2 ? 30 : 25) + d}px`)
    .font_bold().child(title);
  // GPUI rounds line heights to whole pixels. Keep the extra pixel between
  // paragraphs that use Element's 22.5 px body type.
  const paragraph = text => div().role("paragraph").accessibility_label(text).text_color(c.muted).mb(1).child(text);
  const status = text => div().role("status").accessibility_label(text).child(text);
  const navigation = (id, icon, title, action) => Button.new(id).accessibility_label(title).tooltip(title)
    .disabled(locked).w(28).h(28).rounded(14).items_center().justify_center().text_color(c.muted).bg(c.field)
    .when(!locked, el => el.cursor_pointer().hover(el => el.text_color(c.text))
      .focus(el => el.border(2).border_color(c.text)))
    .on_click((_, cx) => action(cx)).child(svg(`shipped/icons/${icon}.svg`).w(18).h(18));
  const link = (id, title, action, name = title) => Button.new(id).accessibility_label(name).disabled(busy)
    .min_h(24).font_medium().text_color(c.accent).rounded(4)
    .when(!busy, el => el.cursor_pointer().hover(el => el.underline()).focus(el => el.bg(c.selected).underline()))
    .on_click((_, cx) => action(cx)).child(title);
  const outlined = (id, title, action, danger = false) => link(id, title, action)
    .min_h(39 + d).px(18).rounded(20).font_bold().border(1)
    .border_color(danger ? c.criticalText : c.secondaryIcon).text_color(danger ? c.criticalText : c.text);
  const actions = () => h_flex().flex_wrap().items_center().gap(16);
  // One switch target includes the track and its wrapping label.
  const settingSwitch = (id, title, checked, change) => Checkbox.new(id).role("switch")
    .accessibility_label(title).checked(!!checked).disabled(busy).on_change(change)
    .flex().flex_none().items_start().gap(12).rounded(4)
    .when(busy, el => el.opacity(0.5))
    .when(!busy, el => el.cursor_pointer().hover(el => el.bg(c.field)).focus(el => el.bg(c.selected)))
    .child(h_flex().flex_none().w(36).h(20).mt(1).rounded(10).border(1).p(1)
      .border_color(checked ? c.brand : c.secondaryIcon).bg(checked ? c.brand : c.background)
      .when(!!checked, el => el.justify_end())
      .child(div().w(16).h(16).rounded(8).bg(checked ? c.background : c.muted)))
    .child(div().flex_1().min_w(0).font_medium().child(title));

  const body = v_flex().id("security-page").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(scroll)
    .text_size(15 + d).line_height(`${22 + d}px`).pb(32);
  let count = 0;
  function add(row, gap = 0) {
    const index = count++;
    body.child(row.max_w(638).flex_none().mt(index ? gap : 0).on_key_up(({key}, cx) => {
      if (key === "tab") { scroll.scroll_to_item(index); cx.notify(); }
    }));
  }
  if (s.roomCreation?.expectsPrivateEncryption === false) {
    add(status("Your server admin has disabled end-to-end encryption by default in private rooms & Direct Messages.")
      .text_color(c.criticalText));
  }
  if (s.widgetsAvailable) {
    const host = s.managerHost ? ` (${s.managerHost})` : "";
    add(h_flex().items_center().flex_wrap().gap_x(4).child(heading("Manage integrations"))
      .when(!!host, el => el.child(heading(host.trim(), 3).max_w_full())), 32);
    add(paragraph(`Use an integration manager${host} to manage bots, widgets, and sticker packs.`), 16);
    if (!host) add(paragraph("No integration manager configured"), 12);
    else if (s.managerApiHost !== s.managerHost) add(paragraph("Manager API: " + s.managerApiHost), 12);
    add(paragraph("Integration managers receive configuration data, and can modify widgets, send room invites, and set power levels on your behalf."), 12);
    add(settingSwitch("provisioning", "Enable the integration manager", s.integrationProvisioning,
      (value, cx) => save(cx, "integrationProvisioning", String(value))), 12);
  }

  add(actions().child(heading("Encryption"))
    .child(link("open-encryption", t("Open Encryption"), encryption).track_focus(encryptionFocus)), 32);
  if (page.loading) add(status(t("Working…")), 16);
  if (page.error) add(status(page.error).text_color(c.criticalText), 16);
  if (page.offlineDevice) {
    add(heading("Secure backup", 3), 16);
    add(status("Offline device enabled: " + page.offlineDevice), 24);
    add(paragraph("The offline device feature allows you to receive encrypted messages even when you are not logged in to any devices."), 16);
  }
  add(heading("Message search", 3), page.offlineDevice ? 32 : 16);
  const indexing = s.scopedSettings.enableEventIndexing.effective;
  const intro = "Securely cache encrypted messages locally for them to appear in search results";
  const stats = page.index?.stats;
  let summary = intro + ".";
  if (stats?.bytes != null) {
    const size = stats.bytes >= 1048576 ? `${Math.round(stats.bytes / 1048576)} MB` : `${Math.ceil(stats.bytes / 1024)} KB`;
    summary = `${intro}, using ${size} to store ${stats.messages} ${stats.messages === 1 ? "message" : "messages"}.`;
  } else if (indexing && !s.persistentSearch && !s.searchStorageError) {
    summary += " This session currently searches messages in memory.";
  }
  if (s.searchResetId) {
    add(status(s.searchStorageError).text_color(c.criticalText), 24);
    add(actions().child(link("index-advanced", page.indexAdvanced ? "Hide advanced" : "Advanced", cx => {
      page.indexAdvanced = !page.indexAdvanced;
      cx.notify();
    }, page.indexAdvanced ? "Hide advanced message search" : "Advanced message search")), 8);
    if (page.indexAdvanced) {
      add(paragraph("Chatrix could not open this session’s encrypted search index. Check available storage and permissions. Restart to try again, or reset the index to rebuild it."), 8);
      add(actions().child(outlined("index-reset", "Reset search index", resetIndex, true))
        .child(link("search-storage", "Remove encrypted index", storage)), 12);
    }
  } else {
    add(paragraph(summary), 24);
  }
  if (page.index?.error) add(status(page.index.error).text_color(c.criticalText), 16);
  if (s.searchStorageError && !s.searchResetId) add(status(s.searchStorageError).text_color(c.criticalText), 16);
  const storageTitle = !indexing ? "Enable local message search"
    : s.persistentSearch ? "Remove encrypted index" : "Enable encrypted index";
  if (!indexing || !s.searchStorageError) add(actions().child(Button.new(s.persistentSearch ? "manage-index" : "search-storage")
    .accessibility_label(s.persistentSearch ? "Manage message search" : storageTitle)
    .disabled(busy).min_h(39 + d).rounded(20).px(18).font_bold().bg(c.text).text_color(c.background)
    .when(!busy, el => el.cursor_pointer().hover(el => el.bg(c.muted)).focus(el => el.border(2).border_color(c.accent)))
    .on_click((_, cx) => (s.persistentSearch ? manage : storage)(cx))
    .child(s.persistentSearch ? "Manage" : storageTitle))
    .when(s.persistentSearch, el => el.child(link("search-storage", storageTitle, storage))), 16);

  if (s.thirdPartyId || s.analyticsAvailable) add(heading("Privacy"), 48);
  if (s.thirdPartyId) {
    add(heading("How to find you", 3), 16);
    add(heading("Identity server").aria_level(4), 24);
    add(paragraph(s.identityServer
      ? `You are currently using ${s.identityServer} to discover and be discoverable by existing contacts you know.`
      : "You are not currently using an identity server. To discover and be discoverable by existing contacts you know, add one in Discovery."), 16);
    add(actions().child(outlined("discovery", "Discovery", discovery)), 24);
  }
  if (s.analyticsAvailable) {
    add(heading("Analytics", 3), s.thirdPartyId ? 48 : 16);
    add(paragraph(`Share room visit counts with ${s.analyticsOwner} to help identify issues. No message content.`), 8);
    add(actions().child(link("analytics-details", "Learn more", analytics, "Learn more about analytics")
      .min_h(22).text_color(c.text).font_bold().underline()), 24);
    add(settingSwitch("analytics-consent", "Send analytics data", s.analyticsConsent,
      (value, cx) => save(cx, "analyticsConsent", value, s.device)), 16);
    add(heading("Sessions", 3), 32);
    add(settingSwitch("record-client-info", "Record the client name, version, and URL to recognise sessions more easily in session manager",
      s.recordClientInfo, (value, cx) => save(cx, "accountPreference", "deviceClientInformationOptIn", String(value))), 24);
    if (s.recordClientInfo != null) add(actions().child(link("reset-client-info", "Use default session recording",
      cx => save(cx, "accountPreference", "deviceClientInformationOptIn", ""))), 16);
  }
  if (s.advancedSettings) {
    add(heading("Advanced"), 48);
    add(heading("Ignored users", 3), 16);
    if (!s.ignoredUsers.length) add(paragraph("You have no ignored users."), 24);
    s.ignoredUsers.forEach((id, i) => add(actions()
      .child(link("unignore-" + id, "Unignore", cx => save(cx, "unignore", id), "Unignore " + id))
      .child(div().min_w(0).text_color(c.muted).child(id)), i ? 4 : 24));
    if (s.roomInvites.length) {
      add(heading("Bulk options", 3), 32);
      add(actions()
        .child(outlined("accept-invites", `Accept all ${s.roomInvites.length} invites`, cx => save(cx, "acceptInvites", ...s.roomInvites)))
        .child(outlined("reject-invites", `Reject all ${s.roomInvites.length} invites`, cx => save(cx, "rejectInvites", ...s.roomInvites), true)), 24);
    }
  }
  add(actions().child(link("media-safety", "Moderation and safety", safety)), 32);
  return v_flex().relative().h_full()
    .child(h_flex().absolute().top(-66).right(0).gap(8)
      .child(navigation("back-settings", "chevron-left", t("Back to settings"), back).track_focus(backFocus))
      .child(navigation("back-chat", "close", t("Back to chat"), close)))
    .child(body);
}

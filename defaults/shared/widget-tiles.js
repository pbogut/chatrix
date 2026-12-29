import { div, svg } from "gpui-kit";
import { Button, Popover, h_flex, v_flex } from "gpui-base";
import { actionMenu } from "./action-menu.js";
import { widgetAvatar } from "./avatar.js";
import { widgetRemoval } from "./widget-removal.js";
import { hasRoomPanel, hasWidgetPanel, loadRoomWidget, maximiseRoomWidget, movePinnedRoomWidget, openIntegrationManager, revokeRoomWidgetLoad, roomPanel, setRoomWidgetPinned, showRoomPanel } from "chatrix";
import { removeRoomWidget, takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";
import { popoutRoomWidget, RoomWidget, widgetPopoutEvent } from "chatrix";

export class WidgetTiles {
  constructor(cx) {
    this.items = Array.from({length:11}, () => cx.focus_handle());
    this.cancel = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"cancel-widget-removal", context:"WidgetRemoval"}]);
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"dismiss-widget-tile-menu", context:"WidgetTileMenu"})));
  }
  render(room, widgets, prefs, t, ids, widths) {
    const {colors, fontDelta} = prefs;
    if (this.room !== room) {
      this.open = null; this.error = ""; this.room = room;
    }
    const popout = widgetPopoutEvent();
    if (this.open && !widgets.items.some(w => w.eventId === this.open && ids.includes(w.id))) this.open = null;
    if (this.removal && (!widgets.canEdit || this.open !== this.removal)) this.open = this.removal = null;
    const button = (id, label) => Button.new(id).accessibility_label(label).min_w(0)
      .cursor_pointer().focus(el => el.bg(colors.selected)).hover(el => el.bg(colors.selected));
    const run = (cx, action) => {
      if (this.busy) return;
      this.busy = true; this.error = ""; cx.notify();
      cx.spawn(async cx => {
        try { await action(); }
        catch (e) { if (this.room === room) this.error = String(e); }
        finally { this.busy = false; cx.notify(); }
      });
    };
    const menuAction = (label, action) => [label, null, cx => run(cx, action)];
    return ids.map((id, index) => {
      const widget = widgets.items.find(item => item.id === id);
      const {name, origin, eventId, canLoad, canRevokeLoad, canEditInManager} = widget;
      const maximised = id === widgets.maximised;
      const width = widths[index];
      const compact = width < (popout === eventId ? 240 : 208);
      const title = h_flex().min_w(0).overflow_hidden().items_center()
        .when(!compact, el => el.pl(9).gap(12).child(widgetAvatar(widget, 20)))
        .child(div().min_w(0).truncate().text_size(12 + fontDelta).font_bold().child(name));
      const open = this.open === eventId;
      const toggle = (show, cx) => {
        if (show) { this.open = eventId; this.removal = null; this.error = ""; }
        else if (this.open === eventId) this.open = this.removal = null;
        cx.notify();
      };
      const actions = [];
      const load = () => loadRoomWidget(room, eventId, true);
      if (canLoad) actions.push(menuAction("Load widget", load));
      if (widgetScreenshotEvent() === eventId) actions.push(menuAction("Take screenshot", () => takeWidgetScreenshot(room, eventId)));
      if (canEditInManager) actions.push(menuAction("Edit", () => openIntegrationManager(room, eventId)));
      if (index > 0) actions.push(menuAction("Move left", () => movePinnedRoomWidget(room, id, "left")));
      if (index + 1 < ids.length) actions.push(menuAction("Move right", () => movePinnedRoomWidget(room, id, "right")));
      if (canLoad) actions.push(menuAction("Load in separate window", () => loadRoomWidget(room, eventId)));
      const toggleSize = () => maximised ? setRoomWidgetPinned(room, id, true) : maximiseRoomWidget(room, id);
      const sizeLabel = maximised ? "Unmaximise" : "Maximise";
      const minimise = () => setRoomWidgetPinned(room, id, false);
      const launch = () => popoutRoomWidget(room, eventId);
      if (compact && popout === eventId) actions.push(menuAction("Popout widget", launch));
      if (compact && hasWidgetPanel()) actions.push(menuAction(sizeLabel, toggleSize));
      actions.push(menuAction(maximised ? "Minimise" : "Unpin", minimise));
      if (canRevokeLoad) actions.push(menuAction("Revoke permissions", () => revokeRoomWidgetLoad(room, id, eventId)));
      if (widgets.canEdit) actions.push(["Remove for everyone", null, cx => {
        this.open = this.removal = eventId;
        this.cancel.focus();
        cx.notify();
      }]);
      const close = cx => toggle(false, cx);
      const review = this.removal === eventId;
      const menu = review ? widgetRemoval(widget, prefs, t, this.cancel, !!this.busy, close, cx => {
        close(cx);
        run(cx, () => removeRoomWidget(room, id, eventId));
      }).w(280).rounded(12).shadow_lg() : actionMenu(actions, this.items, close, prefs, t)
        .key_context("WidgetTileMenu").on_action("dismiss-widget-tile-menu", (_, cx) => close(cx));
      const icon = (key, label, asset, size = 12) => button(key + "-" + id, label)
        .flex_none().w(24).h(24).rounded(12).text_color(colors.widgetIcon)
        .child(svg(`shipped/icons/${asset}.svg`).w(size).h(size));
      const control = (label, asset, action, size) => icon(asset, t(label), asset, size)
        .tooltip(t(label)).disabled(!!this.busy).on_click((_, cx) => run(cx, action));
      const bar = h_flex().h(33).pb(3).flex_none().items_center().gap(compact ? 0 : 8)
        .when(width >= 64, el => el.pr(4))
        .child(!maximised && hasRoomPanel() ? button("widget-" + id, t("Pinned widget: {name}", {name})).flex_1().tooltip(t("View in Extensions"))
          .justify_start().overflow_hidden().on_click(() => showRoomPanel("extensions")).child(title) : title.flex_1())
        .when(!compact && hasWidgetPanel(), el => el.child(control(sizeLabel, maximised ? "unmaximise" : "maximise", toggleSize)))
        .when(!compact, el => el.child(control("Minimise", "minus", minimise, 16)))
        .when(!compact && popout === eventId, el => el.child(control("Popout widget", "popout", launch)))
        .child(Popover.new("widget-menu-" + eventId).open(open).on_open_change(toggle)
          .track_focus(review ? this.cancel : this.items[0]).anchor("top_right")
          .trigger(icon("widget-options", t("Widget options: {name}", {name}), "more")
            .when(!open, el => el.tooltip(canLoad ? `${t("Options")} · ${origin}` : t("Options")))
            .on_click((event, cx) => { if (event.source !== "mouse") toggle(!open, cx); }))
          .content(menu));
      const placeholder = v_flex().size_full().justify_center()
        .child(div().px(4).truncate().text_center().text_size(12 + fontDelta).text_color(colors.muted).child(origin))
        .when(canLoad && width >= 120, el => el.child(button("load-" + id, maximised ? t("Load widget") : t("Load pinned widget: {name}", {name}))
          .p(4).disabled(!!this.busy).on_click((_, cx) => run(cx, load))
          .child(t("Load widget"))))
        .when(maximised && hasRoomPanel() && roomPanel() !== "timeline", el => el.child(button("chat", t("Show chat")).p(6)
          .on_click(() => showRoomPanel("timeline")).child(t("Show chat"))));
      return v_flex().size_full().rounded(8).bg(colors.widgetBar).text_color(colors.text)
        .when(width >= 64, el => el.p(8))
        .child(bar)
        .child(div().flex_1().min_h(0).overflow_hidden().rounded(8).bg(colors.panel)
          .child(RoomWidget.new("live-" + eventId, {roomId:room, eventId}).child(placeholder)));
    });
  }
}

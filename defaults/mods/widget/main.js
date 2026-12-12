import { View, div, svg } from "gpui-kit";
import { Button, v_flex, h_flex } from "gpui-base";
import { widgetAvatar } from "./avatar.js";
import { translator } from "./language.js";
import { widgetRemoval } from "./widget-removal.js";
import { closeRoomPanel, loadRoomWidget, openIntegrationManager, presentation, revokeRoomWidgetLoad, roomListPage, roomPanel, roomWidgets, selectedRoom, setRoomWidgetPinned } from "chatrix";
import { removeRoomWidget, takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";
import { popoutRoomWidget, widgetPopoutEvent } from "chatrix";

export default class MaximisedWidget extends View {
  init(_, cx) {
    this.cancel = cx.focus_handle();
    this.trigger = cx.focus_handle();
    cx.bind_keys([{keystroke:"escape", action:"cancel-widget-removal", context:"WidgetRemoval"}]);
  }
  render() {
    if (roomListPage().linkedRoom) return div();
    const room = selectedRoom(), widgets = roomWidgets();
    const widget = widgets?.items.find(w => w.id === widgets.maximised);
    if (!widget || this.event !== widget.eventId || !widgets.canEdit) this.removal = false;
    if (!widget) return div();
    if (this.event !== widget.eventId) { this.event = widget.eventId; this.error = ""; }
    const prefs = presentation(), {colors} = prefs;
    const t = translator(prefs.language);
    const button = label => Button.new(label).p(6).accessibility_label(t(label)).cursor_pointer()
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .disabled(!!this.busy).child(t(label));
    const run = (cx, action) => {
      if (this.busy) return;
      this.busy = true; this.error = ""; cx.notify();
      cx.spawn(async cx => {
        try { await action(); }
        catch (e) { if (this.event === widget.eventId) this.error = String(e); }
        finally { this.busy = false; cx.notify(); }
      });
    };
    const control = (label, action) => button(label).on_click((_, cx) => {
      this.removal = false;
      run(cx, action);
    });
    const cancel = cx => { this.removal = false; this.trigger.focus(); cx.notify(); };
    return v_flex().id("maximised-widget-" + widget.eventId).size_full().overflow_y_scrollbar()
      .p(12).gap(8).bg(colors.panel).text_color(colors.text).text_size(16 + prefs.fontDelta)
      .child(h_flex().items_center().gap(12).child(widgetAvatar(widget))
        .child(div().flex_1().min_w(0).font_semibold().line_clamp(2).text_ellipsis().child(widget.name))
        .when(widgetPopoutEvent() === widget.eventId, el => el.child(Button.new("popout")
          .accessibility_label(t("Popout widget")).tooltip(t("Popout widget")).p(6).cursor_pointer()
          .text_color(colors.secondaryIcon).hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
          .disabled(!!this.busy).on_click((_, cx) => run(cx, () => popoutRoomWidget(room, widget.eventId)))
          .child(svg("shipped/icons/popout.svg").w(12).h(12)))))
      .child(div().child(widget.origin))
      .child(h_flex().flex_wrap().gap(4)
        .child(control("Unmaximise", () => setRoomWidgetPinned(room, widget.id, true)))
        .child(control("Minimise", () => setRoomWidgetPinned(room, widget.id, false)))
        .when(widget.canRevokeLoad, el => el.child(control("Revoke permissions", () => revokeRoomWidgetLoad(room, widget.id, widget.eventId))))
        .when(widget.canEditInManager, el => el.child(control("Edit", () => openIntegrationManager(room, widget.eventId))))
        .when(!!roomPanel(), el => el.child(control("Show chat", () => closeRoomPanel()))))
      .when(widget.canLoad, el => el.child(control("Load widget", () => loadRoomWidget(room, widget.eventId))))
      .when(widgetScreenshotEvent() === widget.eventId, el => el.child(control("Take screenshot", () => takeWidgetScreenshot(room, widget.eventId))))
      .when(widgets.canEdit, el => el.child(button("Remove for everyone").track_focus(this.trigger)
        .on_click((_, cx) => { this.removal = true; this.cancel.focus(); cx.notify(); })))
      .when(this.removal, el => el.child(widgetRemoval(widget, prefs, t, this.cancel, !!this.busy, cancel,
        cx => run(cx, () => removeRoomWidget(room, widget.id, widget.eventId)))))
      .when(!!this.error, el => el.child(this.error));
  }
}

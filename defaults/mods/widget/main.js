import { View, div } from "gpui-kit";
import { Button, v_flex, h_flex } from "gpui-base";
import { closeRoomPanel, loadRoomWidget, openIntegrationManager, presentation, revokeRoomWidgetLoad, roomListPage, roomPanel, roomWidgets, selectedRoom, setRoomWidgetPinned } from "chatrix";
import { takeWidgetScreenshot, widgetScreenshotEvent } from "chatrix";

export default class MaximisedWidget extends View {
  render() {
    if (roomListPage().linkedRoom) return div();
    const room = selectedRoom(), widgets = roomWidgets();
    const widget = widgets?.items.find(w => w.id === widgets.maximised);
    if (!widget) return div();
    const {colors} = presentation();
    const control = (label, action) => Button.new(label).p(6).accessibility_label(label)
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .disabled(!!this.busy).child(label).on_click((_, cx) => {
        this.busy = true; this.error = ""; cx.notify();
        cx.spawn(async cx => {
          try { await action(); }
          catch (e) { this.error = String(e); }
          finally { this.busy = false; cx.notify(); }
        });
      });
    return v_flex().size_full().p(12).gap(8).bg(colors.panel).text_color(colors.text)
      .child(div().font_semibold().child(widget.name)).child(div().child(widget.origin))
      .child(h_flex().flex_wrap().gap(4)
        .child(control("Unmaximise", () => setRoomWidgetPinned(room, widget.id, true)))
         .child(control("Minimise", () => setRoomWidgetPinned(room, widget.id, false)))
          .when(widget.canRevokeLoad, el => el.child(control("Revoke permissions", () => revokeRoomWidgetLoad(room, widget.id, widget.eventId))))
          .when(widget.canEditInManager, el => el.child(control("Edit", () => openIntegrationManager(room, widget.eventId))))
        .when(!!roomPanel(), el => el.child(control("Show chat", () => closeRoomPanel()))))
       .when(widget.canLoad, el => el.child(control("Load widget", () => loadRoomWidget(room, widget.eventId))))
       .when(widgetScreenshotEvent() === widget.eventId, el => el.child(control("Take screenshot", () => takeWidgetScreenshot(room, widget.eventId))))
      .when(!!this.error, el => el.child(this.error));
  }
}

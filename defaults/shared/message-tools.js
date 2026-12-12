import { svg } from "gpui-kit";
import { Button, h_flex } from "gpui-base";
import { cancelMessage, downloadAttachment, mediaPreviewVisible, retryMessage, setMediaPreview } from "chatrix";

const icons = {
  React:"reaction-add", Reply:"reply", "Reply in thread":"threads", Edit:"edit",
  Pin:"pin", Unpin:"unpin", Options:"more", Retry:"retry", Delete:"delete",
  Hide:"hide", Download:"download",
};

export function immediateAction(row, roomId, name) {
  if (name === "Delete") return () => cancelMessage(roomId, row.id);
  if (name === "Retry") return () => retryMessage(roomId, row.id);
  if (name === "Hide") return () => setMediaPreview(roomId, row.id, false);
  if (name === "Download") return () => downloadAttachment(roomId, row.eventId);
}

export function messageActions(row, room, inThread) {
  if (!room || !row?.message || row.hiddenByPolicy) return [];
  if (!row.eventId) {
    if (!row.status) return [];
    return row.status.startsWith("Failed:") ? ["Retry", "Delete"] : ["Delete"];
  }
  const actions = [];
  if (!row.sticker && (row.image || row.attachment?.video) && mediaPreviewVisible(room.id, row.sender, row.eventId)) {
    actions.push("Hide");
  }
  if (row.attachment || row.sticker && row.largeImage) actions.push("Download");
  if (room.canReact) actions.push("React");
  if (room.canSendMessages) {
    actions.push("Reply");
    if (!inThread) actions.push("Reply in thread");
    if (row.editable) actions.push("Edit");
  }
  if (room.canPin) actions.push(room.pinnedEvents.includes(row.eventId) ? "Unpin" : "Pin");
  actions.push("Options");
  return actions;
}

export function messageTools(row, room, inThread, colors, t) {
  const actions = messageActions(row, room, inThread);
  return h_flex().id("message-tools").item_hover_action("tools:" + row.id)
    .role("toolbar").accessibility_label(t("Message Actions"))
    .absolute().right(8).top(-36).h(36).p(3).gap(8).rounded(8).border(1)
    .border_color(colors.border).bg(colors.panel).shadow_lg().text_color(colors.muted)
    .children(actions.map(name => {
      const label = t(name);
      const key = name === "React" ? "add-reaction:" + row.id :
        "message-tool:" + JSON.stringify([row.id, name]);
      return Button.new(name).item_action(key, name === "React")
        .when(name === "React", el => el.item_secondary_action(key, true))
        .accessibility_label(label).tooltip(label).cursor_pointer().flex_none()
        .w(28).h(28).rounded(4).items_center().justify_center()
        .hover(el => el.bg(colors.selected).text_color(colors.text))
        .focus(el => el.bg(colors.selected).border(1).border_color(colors.accent))
        .child(svg(`shipped/icons/${icons[name]}.svg`).w(20).h(20));
    }));
}

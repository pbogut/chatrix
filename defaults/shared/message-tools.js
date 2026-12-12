import { svg } from "gpui-kit";
import { Button, h_flex } from "gpui-base";
import { cancelMessage, downloadAttachment, mediaPreviewVisible, retryMessage, setMediaPreview } from "chatrix";
import { reactionButtons } from "./emoji.js";

const icons = {
  React:"reaction-add", Reply:"reply", "Reply in thread":"threads", Edit:"edit",
  Pin:"pin", Unpin:"unpin", Options:"more", Retry:"retry", Delete:"delete",
  Hide:"hide", Download:"download",
};

export function messageFooter(row, room, prefs, t, member, expanded, active) {
  if (!row.eventId || row.hiddenByPolicy) return null;
  const reactions = row.reactionGroups.length && reactionButtons(row, room, prefs, t, member, expanded, active);
  if (!room?.pinnedEvents.includes(row.eventId)) return reactions || null;

  const {colors, fontDelta, layout} = prefs;
  const label = t("Pinned message");
  const badge = h_flex().id("pinned").role("status").accessibility_label(label).tab_index(0)
    .items_center().gap(4).pl(4).pr(12).py(4).rounded(99).border(1).border_color(colors.border)
    .focus(el => el.border_color(colors.accent)).bg(colors.eventCard).text_color(colors.muted)
    .font_medium().text_size(11 + fontDelta).line_height(`${16 + fontDelta}px`)
    .child(svg("shipped/icons/pin-solid.svg").w(16).h(16)).child(label);
  const last = layout === "bubble" && row.own;
  return h_flex().items_center().flex_wrap().gap(8).py(layout === "irc" ? 6 : 4)
    .when(!last, el => el.child(badge))
    .when(!!reactions, el => el.child(reactions.py(0)))
    .when(last, el => el.child(badge));
}

export function immediateAction(row, roomId, name) {
  if (name === "Delete") return () => cancelMessage(roomId, row.id);
  if (name === "Retry") return () => retryMessage(roomId, row.id);
  if (name === "Hide") return () => setMediaPreview(roomId, row.id, false);
  if (name === "Download") return () => downloadAttachment(roomId, row.eventId);
}

export function messageActions(row, room, inThread) {
  if (!room || !(row?.message || row?.poll) || row.hiddenByPolicy) return [];
  if (!row.eventId) {
    if (!row.status) return [];
    return row.status.startsWith("Failed:") ? ["Retry", "Delete"] : ["Delete"];
  }
  const actions = [];
  if (!row.sticker && (row.image || row.attachment?.video) && mediaPreviewVisible(room.id, row.sender, row.eventId)) {
    actions.push("Hide");
  }
  if (row.attachment || row.sticker && row.largeImage) actions.push("Download");
  if (row.message && room.canReact) actions.push("React");
  if (row.message && room.canSendMessages) {
    actions.push("Reply");
    if (!inThread) actions.push("Reply in thread");
    if (row.editable) actions.push("Edit");
  }
  if (room.canPin) actions.push(room.pinnedEvents.includes(row.eventId) ? "Unpin" : "Pin");
  actions.push("Options");
  return actions;
}

export class MessageToolFocus {
  constructor(cx) {
    this.handles = new Map(Object.keys(icons).map(name => [name, cx.focus_handle()]));
  }
  current() {
    for (const [name, handle] of this.handles) if (handle.is_focused()) return name;
  }
  target(hovered, focused) {
    // Keep an active keyboard action on its original event when the pointer moves.
    if (focused && this.current()) return focused;
    return hovered?.replace(/^tools:/, "") || focused;
  }
  move(key, cx) {
    if (!key.startsWith("tool-focus:")) return false;
    this.handles.get(key.slice("tool-focus:".length)).focus();
    cx.notify();
    return true;
  }
}

export function messageTools(row, room, inThread, colors, t, focus) {
  const actions = messageActions(row, room, inThread);
  const active = focus.current();
  const stop = actions.includes(active) ? active : actions[0];
  const bar = h_flex().id("message-tools")
    .role("toolbar").accessibility_label(t("Message Actions"))
    .flex_none().h(36).p(3).gap(8).rounded(8).border(1)
    .border_color(colors.border).bg(colors.panel).shadow_lg().text_color(colors.muted)
    .children(actions.map((name, i) => {
      const label = t(name);
      const key = name === "React" ? "add-reaction:" + row.id :
        "message-tool:" + JSON.stringify([row.id, name]);
      return Button.new(name).item_action(key, name === "React")
        .track_focus(focus.handles.get(name)).tab_stop(name === stop)
        .item_key_action("left", "tool-focus:" + actions.at(i - 1))
        .item_key_action("right", "tool-focus:" + actions[(i + 1) % actions.length])
        .item_key_action("home", "tool-focus:" + actions[0])
        .item_key_action("end", "tool-focus:" + actions.at(-1))
        .when(name === "React", el => el.item_secondary_action(key, true))
        .accessibility_label(label).tooltip(label).cursor_pointer().flex_none()
        .w(28).h(28).rounded(4).items_center().justify_center()
        .hover(el => el.bg(colors.selected).text_color(colors.text))
        .focus(el => el.bg(colors.selected).border(1).border_color(colors.accent))
        .child(svg(`shipped/icons/${icons[name]}.svg`).w(20).h(20));
    }));
  // Keep the original message active on the diagonal path to the first icon.
  return h_flex().id("message-tools-area").item_hover_action("tools:" + row.id, true)
    .absolute().right(0).top(-48).pl(58).pr(8).pt(12).pb(8).child(bar);
}

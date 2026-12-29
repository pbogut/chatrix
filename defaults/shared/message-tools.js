import { div, svg } from "gpui-kit";
import { Button, Popup, ScrollHandle, h_flex, v_flex } from "gpui-base";
import { cancelMessage, downloadAttachment, mediaPreviewVisible, retryMessage, setMediaPreview,
  hasWidgetPanel, roomWidgets, linkPreviews, setLinkPreviewsHidden, openForward,
  openMessageShare, openMessageSource, openTimelineEvent, retryReactions } from "chatrix";
import { reactionButtons } from "./emoji.js";
import { mapUrl } from "./share.js";

const icons = {
  React:"reaction-add", Reply:"reply", "Reply in thread":"threads-outline", Edit:"edit",
  Pin:"pin", Unpin:"unpin", Options:"more", Retry:"retry", Delete:"delete",
  Hide:"hide", Download:"download",
};

export function verificationCard(row, name, {colors, fontDelta}, t) {
  const title = row.own ? t("You sent a verification request") : t("{name} wants to verify", {name});
  const user = row.own ? row.verificationRecipient : row.sender;
  return h_flex().role("status").accessibility_label(`${title}: ${user}`).min_w(0).items_center().gap(12)
    .p(12).rounded(12).bg(colors.eventCard)
    .child(svg("shipped/icons/lock.svg").w(24).h(24).flex_none())
    .child(v_flex().min_w(0).gap(2)
      .child(div().text_size(15 + fontDelta).font_semibold().child(title))
      .child(div().text_size(13 + fontDelta).text_color(colors.muted).child(user)));
}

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

const buttonSize = 28;

// GPUI measures inside the focus border. Anchor popups to the full button in either state.
function toolbarBounds({x, y, width, height}) {
  return {x:x + (width - buttonSize) / 2, y:y + (height - buttonSize) / 2,
    width:buttonSize, height:buttonSize};
}

export class MessageToolFocus {
  constructor(cx, context) {
    this.context = context;
    cx.bind_keys(["escape", "tab", "shift-tab"].map(keystroke =>
      ({keystroke, action:"close-message-options", context})));
    this.handles = new Map(Object.keys(icons).map(name => [name, cx.focus_handle()]));
    this.items = Array.from({length:12}, () => cx.focus_handle());
    this.scroll = ScrollHandle.new();
  }
  openOptions(bounds, cx) {
    this.items[0].focus();
    this.scroll.scroll_to_item(0);
    cx.notify();
    return toolbarBounds(bounds);
  }
  options(anchor, row, room, thread, prefs, t, {close, run, prompt}) {
    const {colors, fontDelta} = prefs;
    const {id, eventId} = row;
    const mayRemove = row.own ? room.canRedactOwn : room.canRedactOthers;
    const actions = [];
    if (thread === eventId && (!hasWidgetPanel() || !roomWidgets()?.maximised))
      actions.push(["View in room", "visible", cx => run(cx, () => openTimelineEvent(room.id, eventId))]);
    if (row.location) actions.push(["Open in OpenStreetMap", "explore", cx => cx.open_url(mapUrl(row.location))]);
    if (row.poll && !row.poll.ended && mayRemove) actions.push(["End poll", "poll-ended", cx => prompt("End poll", cx)]);
    if (row.message && !row.verificationRecipient) actions.push(["Forward", "forward", () => openForward(room.id, id)]);
    actions.push(["Share", "share", cx => run(cx, () => openMessageShare(room.id, id))]);
    if (!row.own) actions.push(["Report", "alert", cx => prompt("Report", cx)]);
    if (row.externalUrl) actions.push(["Source URL", "permalink", cx => cx.open_url(row.externalUrl)]);
    if (row.relatedEvent && prefs.developerMode)
      actions.push(["View related event", "threads", cx => run(cx, () => openTimelineEvent(room.id, row.relatedEvent))]);
    if (row.hasPreviewLinks && linkPreviews(room.id, eventId, false, thread)?.hidden)
      actions.push(["Unhide preview", "visible", cx => run(cx, () => setLinkPreviewsHidden(room.id, eventId, false, thread))]);
    actions.push(["View source", "format-code", cx => run(cx, () => openMessageSource(room.id, id))]);
    if (row.failedReactionCount)
      actions.push([t("Resend {count} reaction(s)", {count:row.failedReactionCount}), "retry", cx => run(cx, () => retryReactions(room.id, id))]);
    if (mayRemove) actions.push(["Remove", "delete", cx => prompt("Remove", cx)]);

    const {x, y, width, height} = anchor;
    const below = y + height < window.viewport_size().height / 2;
    const menu = v_flex().id("options-list").min_w(148).max_h(window.viewport_size().height - 20)
      .overflow_y_scroll().track_scroll(this.scroll)
      .rounded(12).shadow_lg().bg(colors.panel).text_color(colors.text).border(1).border_color(colors.border)
      .on_mouse_down_out((_, cx) => { cx.stop_propagation(); close(cx); })
      .key_context(this.context).on_action("close-message-options", (_, cx) => {
        close(cx, true);
        this.handles.get("Options").focus();
      })
      .on_key_down(({key}, cx) => {
        if (!["up", "down", "home", "end"].includes(key)) return;
        const n = actions.length, current = this.items.findIndex(item => item.is_focused());
        const index = key === "home" ? 0 : key === "end" ? n - 1 : (current + (key === "up" ? -1 : 1) + n) % n;
        this.items[index].focus();
        this.scroll.scroll_to_item(index);
        cx.notify();
        cx.stop_propagation();
      })
      .children(actions.map(([label, icon, action], i) => Button.new(label).accessibility_label(t(label))
        .track_focus(this.items[i]).flex_none().cursor_pointer().justify_start().pl(12).pr(16).gap(14)
        .min_h(38.5 + fontDelta * 1.5).text_size(15 + fontDelta)
        .when(!i, b => b.rounded_t(11)).when(i === actions.length - 1, b => b.rounded_b(11))
        .when(icon === "delete", b => b.border_t(1).border_color(colors.border).text_color(colors.critical))
        .hover(b => b.bg(colors.field)).focus(b => b.bg(colors.selected))
        .on_click((_, cx) => { close(cx); action(cx); })
        .child(svg(`shipped/icons/${icon}.svg`).w(16).h(16)).child(t(label))));
    return Popup.new("message-options", div()).absolute().anchor(below ? "top_right" : "bottom_right")
      .anchor_position(x + width - 16, below ? y + height : y).content(menu);
  }
  current() {
    for (const [name, handle] of this.handles) if (handle.is_focused()) return name;
  }
  continuation(el, row, hasClock, t) {
    // No sender button on this line. A visible server timestamp already gives Tab an entry.
    if (row.eventId ? hasClock : !row.status) return el;
    return el.role("group").accessibility_label(t("Message Actions")).tab_index(0);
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
  openReaction(key, bounds, cx, picker, send, restoreRow) {
    const toolbar = key.startsWith("tool-react:");
    const id = key.slice(key.indexOf(":") + 1);
    picker.open(id, toolbar ? toolbarBounds(bounds) : bounds, cx, send, toolbar ? target => {
      restoreRow(target);
      this.handles.get("React").focus();
    } : null);
  }
}

export function messageTools(row, room, inThread, {colors, theme, dark}, t, focus) {
  const actions = messageActions(row, room, inThread);
  if (!actions.length) return null;
  const active = focus.current();
  const stop = actions.includes(active) ? active : actions[0];
  const standard = ["system", "dark", "light"].includes(theme);
  const ring = standard ? dark ? "#ffffff" : "#e59700" : colors.accent;
  const border = standard ? dark ? "#323539" : "#cdd3da" : colors.border;
  const bar = h_flex().id("message-tools")
    .role("toolbar").accessibility_label(t("Message Actions"))
    .flex_none().h(36).p(3).gap(8).rounded(8).border(1)
    .border_color(border).bg(colors.background).text_color(colors.muted)
    .children(actions.map((name, i) => {
      const label = t(name);
      const key = name === "React" ? "tool-react:" + row.id :
        "message-tool:" + JSON.stringify([row.id, name]);
      return Button.new(name).item_action(key, name === "React" || name === "Options")
        .track_focus(focus.handles.get(name)).tab_stop(name === stop)
        .item_key_action("left", "tool-focus:" + actions.at(i - 1))
        .item_key_action("right", "tool-focus:" + actions[(i + 1) % actions.length])
        .item_key_action("home", "tool-focus:" + actions[0])
        .item_key_action("end", "tool-focus:" + actions.at(-1))
        .when(name === "React", el => el.item_secondary_action(key, true))
        .accessibility_label(label).tooltip(label).cursor_pointer().flex_none()
        .w(buttonSize).h(buttonSize).rounded(6).items_center().justify_center()
        .hover(el => el.bg(colors.eventCard))
        .focus(el => el.border(2).border_color(ring))
        .child(svg(`shipped/icons/${icons[name]}.svg`).w(20).h(20));
    }));
  // Keep the original message active on the diagonal path to the first icon.
  return h_flex().id("message-tools-area").item_hover_action("tools:" + row.id, true)
    .absolute().right(0).top(-48).pl(58).pr(inThread ? 0 : 8).pt(12).pb(8).child(bar);
}

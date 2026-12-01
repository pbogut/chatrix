import { div, image } from "gpui-kit";
import { Button, Link, h_flex, v_flex } from "gpui-base";
import { composerLinkPreview, linkPreviews, mediaPreviewVisible, setLinkPreviewsHidden, thumbnail } from "chatrix";

export class ComposerLinkPreview {
  render(cx, room, thread, draft, colors) {
    if (room !== this.room || thread !== this.thread || draft !== this.draft) {
      this.room = room;
      this.thread = thread;
      this.draft = draft;
      this.delay?.cancel();
      this.delay = draft?.includes("://") ? cx.timer.after(500, cx => {
        this.delay = null;
        cx.notify();
      }) : null;
    }
    if (this.delay || !draft?.includes("://")) return div();
    const card = thread ? composerLinkPreview(room, thread) : composerLinkPreview(room);
    if (!card) return div();
    const asset = card.image && thumbnail(card.image);
    return h_flex().min_w(0).items_center().gap(4).border_l(2).border_color(colors.accent).px(4)
      .when(!!asset, el => el.child(image(asset).w(18).h(18)))
      .child(div().truncate().text_size(13).font_semibold().child(card.title || card.url))
      .when(!!card.description, el => el.child(div().truncate().text_size(12).text_color(colors.muted).child(card.description)));
  }
}

export class LinkPreviews {
  constructor() {
    this.expanded = new Set();
  }
  render(room, row, thread, colors) {
    const expanded = this.expanded.has(row.eventId);
    const result = thread ? linkPreviews(room, row.eventId, expanded, thread) : linkPreviews(room, row.eventId, expanded);
    const group = v_flex().min_w(0).gap(3);
    if (!result || result.hidden) return group;
    for (const card of result.cards) {
      const asset = card.image && mediaPreviewVisible(room, row.sender, row.eventId) && thumbnail(card.image);
      group.child(v_flex().border_l(2).border_color(colors.accent).px(6).min_w(0)
        .child(Link.new(card.url).href(card.url).text_color(colors.accent).underline()
          .accessibility_label("Open " + card.url).child(card.title || card.url))
        .when(!!card.description, el => el.child(div().child(card.description)))
        .when(!!asset, el => el.child(image(asset).w(120).max_w_full().h(80))));
    }
    if (result.total > 2) {
      const label = expanded ? "Show fewer link previews" : `Show ${result.total - 2} more link previews`;
      const action = "preview-limit:" + row.eventId;
      group.child(Button.new(action).item_action(action).accessibility_label(label).text_color(colors.accent).child(label));
    }
    if (result.cards.length) {
      const action = "hide-links:" + row.eventId;
      group.child(Button.new(action).item_action(action).accessibility_label("Hide link previews for this message")
        .text_color(colors.muted).child("Hide preview"));
    }
    if (this.error?.event === row.eventId) group.child(div().child(this.error.text));
    return group;
  }
  toggle(action, cx, room, thread) {
    if (action.startsWith("hide-links:")) {
      const event = action.slice("hide-links:".length);
      this.error = null;
      cx.spawn(async cx => {
        try {
          if (thread) await setLinkPreviewsHidden(room, event, true, thread);
          else await setLinkPreviewsHidden(room, event, true);
        } catch (e) { this.error = {event, text:String(e.message || e)}; }
        cx.notify();
      });
      return true;
    }
    if (!action.startsWith("preview-limit:")) return false;
    const event = action.slice("preview-limit:".length);
    if (this.expanded.has(event)) this.expanded.delete(event);
    else this.expanded.add(event);
    cx.notify();
    return true;
  }
}

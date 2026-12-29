import { div } from "gpui-kit";
import { Button, h_flex } from "gpui-base";
import { formatTimestamp, messageEditsTarget } from "chatrix";

// A thread summary interrupts grouping only in the room timeline.
export function continuesMessage(row, previous, inThread = false) {
  return row.message && previous?.message && !row.hiddenByPolicy && !previous.hiddenByPolicy
    && (inThread || !row.threadSummary && !previous.threadSummary)
    && row.sender === previous.sender && row.name === previous.name && row.avatar === previous.avatar
    && row.timestamp != null && previous.timestamp != null
    && row.timestamp >= previous.timestamp && row.timestamp - previous.timestamp <= 300000;
}

export function dateDivider(id, text, colors, fontDelta, roomPrefs) {
  const line = () => div().h(1).flex_1().bg(colors.selected);
  const row = h_flex().id(id).items_center().py(4).gap(25);
  const label = div().text_size(15 + fontDelta);
  if (roomPrefs) {
    const scale = (16 + fontDelta) / 16;
    // Approximate Element's tighter heading tracking with Noto Sans in GPUI.
    label.text_size((roomPrefs.font === "Noto Sans" ? 14.4 : 15) * scale)
      .line_height(`${18.75 * scale}px`).when(roomPrefs.compact, el => el.pt(6))
      .when(!roomPrefs.theme.startsWith("custom-"), el => el.text_color(colors.activityDot));
    row.role("splitter").accessibility_label(text);
  }
  return row.child(line()).child(label.child(text)).child(line());
}

export function eventClock(row, size, colors, t) {
  const time = row.timestamp != null && formatTimestamp(row.timestamp);
  if (!time) return null;
  const label = `${time.date} ${time.clock}`;
  const clock = row.eventId
    ? Button.new("time-" + row.id).item_action("time:" + row.id).cursor_pointer()
      .accessibility_label(t("Go to message: {time}", {time:label})).tooltip(label)
      .hover(el => el.underline()).focus(el => el.bg(colors.selected))
    : div();
  return clock.flex_none().text_color(colors.muted).text_size(size).child(time.clock);
}

export function editedMarker(row, {colors, fontDelta}, t) {
  const time = row.editedAt != null && formatTimestamp(row.editedAt);
  const label = time ? t("Edited at {date}. Click to view edits.", {date:`${time.date} ${time.clock}`})
    : t("Click to view edits");
  const key = "edits:" + row.id;
  const marker = row.message && row.eventId
    ? Button.new(key).item_action(key).accessibility_label(label)
      .cursor_pointer().hover(el => el.underline()).focus(el => el.bg(colors.selected))
    : div();
  // The message line already supplies 4 px of Element's 9 px text gap.
  return marker.flex_none().ml(3).px(2).text_color(colors.muted).text_size(12 + fontDelta)
    .line_height(`${Math.round(22 * (15 + fontDelta) / 15)}px`)
    .child(row.message && row.eventId && !messageEditsTarget()
      ? div().id(label).tooltip(label).child(t("(edited)")) : t("(edited)"));
}

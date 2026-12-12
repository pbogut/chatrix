import { div } from "gpui-kit";
import { Button, h_flex } from "gpui-base";
import { formatTimestamp } from "chatrix";

export function dateDivider(id, text, colors, fontDelta) {
  const line = () => div().h(1).flex_1().bg(colors.selected);
  return h_flex().id(id).items_center().py(4).gap(25)
    .child(line()).child(div().text_size(15 + fontDelta).child(text)).child(line());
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

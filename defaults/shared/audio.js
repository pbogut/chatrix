import { div } from "gpui-kit";
import { v_flex } from "gpui-base";

export function audioControl(row, playback, colors) {
  const current = playback?.event === row.eventId ? playback : null;
  const label = {loading:"Cancel loading audio", playing:"Pause audio", paused:"Resume audio",
    failed:"Retry audio"}[current?.status] || "Play audio";
  return v_flex().cursor_pointer().gap(2).accessibility_label(label + ": " + row.attachment.name)
    .child(div().text_color(colors.accent).child(label))
    .when(!!current?.error, el => el.child(div().text_color(colors.muted).child(current.error)));
}

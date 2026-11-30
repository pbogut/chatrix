import { div } from "gpui-kit";
import { v_flex } from "gpui-base";

export function audioControl(row, playback, colors) {
  const current = playback?.event === row.eventId ? playback : null;
  const action = {loading:"Cancel loading", playing:"Pause", paused:"Resume", failed:"Retry"}[current?.status] || "Play";
  const label = action + (row.attachment.voice ? " voice message" : " audio");
  return v_flex().cursor_pointer().gap(2).accessibility_label(label + ": " + row.attachment.name)
    .child(div().text_color(colors.accent).child(label))
    .when(!!current?.error, el => el.child(div().text_color(colors.muted).child(current.error)));
}

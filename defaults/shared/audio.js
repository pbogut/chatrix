import { div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { playVideo } from "chatrix";

export function audioControl(row, playback, colors) {
  const current = playback?.event === row.eventId ? playback : null;
  const action = {loading:"Cancel loading", playing:"Pause", paused:"Resume", failed:"Retry"}[current?.status] || "Play";
  const label = action + (row.attachment.voice ? " voice message" : " audio");
  return v_flex().cursor_pointer().gap(2).accessibility_label(label + ": " + row.attachment.name)
    .child(div().text_color(colors.accent).child(label))
    .when(!!current?.error, el => el.child(div().text_color(colors.muted).child(current.error)));
}

export class VideoPlayer {
  render(row, colors) {
    return v_flex().cursor_pointer().accessibility_label("Play video: " + row.attachment.name)
      .child(div().text_color(colors.accent).child("Play video"))
      .when(this.failed === row.eventId, el => el.child(div().text_color(colors.muted).child(this.error)));
  }
  open(cx, room, event) {
    this.failed = null;
    cx.notify();
    cx.spawn(async cx => {
      try { await playVideo(room, event); }
      catch (error) { this.failed = event; this.error = String(error); cx.notify(); }
    });
  }
}

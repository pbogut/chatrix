import { div } from "gpui-kit";
import { Button, v_flex } from "gpui-base";
import { audioPlayback, playVideo } from "chatrix";

export function audioControl(row, room, colors) {
  const current = audioPlayback(room, row.eventId);
  const action = {loading:"Cancel loading", playing:"Pause", paused:"Resume", failed:"Retry"}[current?.status] || "Play";
  const label = action + (row.attachment.voice ? " voice message" : " audio");
  const control = row.attachment.voice ? v_flex() : Button.new("audio-" + row.id).item_action(row.id)
    .flex_col().items_start().focus(el => el.bg(colors.selected));
  return control.cursor_pointer().gap(2).accessibility_label(label + ": " + row.attachment.name)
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

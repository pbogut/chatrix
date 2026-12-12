import { div } from "gpui-kit";
import { Button, h_flex, v_flex } from "gpui-base";
import { AudioSeekBar, audioPlayback, playVideo, seekAudio } from "chatrix";

export function audioTime(ms = 0) {
  const seconds = Math.floor(ms / 1000);
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

export function voiceWaveform(audio, position, duration, colors) {
  const samples = audio.waveform?.length ? audio.waveform : Array(39).fill(0);
  const progress = duration > 0 ? (position || 0) / duration : 0;
  return h_flex().role("image").accessibility_label("Voice waveform: " + audio.name)
    .w(154).max_w_full().h(30).gap(2).items_center()
    .children(samples.map((amplitude, index) => div().flex_none().w(2)
      .h(Math.max(2, Math.round(amplitude * 30))).rounded(1)
      .bg(progress > index / samples.length ? colors.accent : colors.muted)));
}

export function audioControl(row, room, colors, actionKey = row.id) {
  const current = audioPlayback(room, row.eventId);
  const action = current?.decoding ? "Decoding" : {loading:"Cancel loading", playing:"Pause", paused:"Resume", failed:"Retry"}[current?.status] || "Play";
  const label = action + (row.attachment.voice ? " voice message" : " audio");
  const duration = current?.durationMs ?? row.attachment.durationMs;
  const time = audioTime(current?.positionMs) + (duration == null ? "" : " / " + audioTime(duration));
  const control = Button.new("audio-" + row.id).item_action(actionKey)
    .when(!row.attachment.voice, button => button
      .item_key_action("left", "audio-back:" + row.eventId).item_key_action("right", "audio-forward:" + row.eventId))
    .disabled(!!current?.decoding).flex_col().items_start().focus(el => el.bg(colors.selected));
  const player = control.cursor_pointer().gap(2).accessibility_label(label + ": " + row.attachment.name)
    .child(div().text_color(colors.accent).child(label))
    .when(row.attachment.voice, el => el.child(voiceWaveform(row.attachment, current?.positionMs, duration, colors)))
    .child(div().role("timer").accessibility_label(time).text_color(colors.muted).child(time))
    .when(!!current?.error, el => el.child(div().text_color(colors.muted).child(current.error)));
  if (row.attachment.voice) return player;
  return v_flex().items_start().child(player).child(AudioSeekBar.new("seek-" + row.id, {
    roomId:room, eventId:row.eventId, label:"Seek " + row.attachment.name,
    percent:duration > 0 && current?.status !== "loading" ? Math.round((current?.positionMs || 0) * 100 / duration) : null,
    accent:colors.accent, track:colors.muted
  }));
}

export function seekWithArrow(room, key) {
  const forward = key.startsWith("audio-forward:");
  if (!forward && !key.startsWith("audio-back:")) return false;
  const event = key.slice(key.indexOf(":") + 1);
  const playback = audioPlayback(room, event);
  if (playback?.status !== "loading") seekAudio(room, event, (playback?.positionMs || 0) + (forward ? 5000 : -5000));
  return true;
}

export class VideoPlayer {
  render(row, colors, label = "Play video") {
    return v_flex().cursor_pointer().accessibility_label(label + ": " + row.attachment.name)
      .child(div().text_color(colors.accent).child(label))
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

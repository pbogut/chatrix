import { div, list, image } from "gpui-kit";
import { v_flex, h_flex, Button, SelectableText, TextView } from "gpui-base";
import { pictureAsset } from "./picture.js";
import { previewLinkedRoomMessages, previewLinkedRoomEvent, previewLinkedRoomSpoilers, linkedRoomPreviewUpdate, roomListPage, showRoomListPage, formatTimestamp, openMatrixLink, thumbnail, mediaPreviewVisible, openPreviewImage, downloadPreviewImage, downloadPreviewFile, downloadPreviewAudio, downloadPreviewVideo, togglePreviewAudio, previewAudioPlayback, seekPreviewAudio, AudioSeekBar, playPreviewVideo, VideoPreview } from "chatrix";

const previewDownloads = {
  "download-preview-image": downloadPreviewImage,
  "download-preview-file": downloadPreviewFile,
  "download-preview-audio": downloadPreviewAudio,
  "download-preview-video": downloadPreviewVideo,
};

function audioTime(ms) {
  const seconds = Math.floor((ms || 0) / 1000);
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

export class RoomPreview {
  constructor(room, event) {
    this.room = room; this.event = event; this.messages = []; this.busy = false; this.loaded = false;
    this.spoilers = new Map();
  }
  toggleSpoiler(message, row, key, cx) {
    if (row.busy) return;
    const hide = row.keys.includes(key);
    const keys = hide ? row.keys.filter(k => k !== key && !k.startsWith(key + ".")) : [...row.keys, key];
    if (hide) row.result = message;
    if (!keys.length) { row.keys = []; cx.notify(); return; }
    row.busy = true; cx.notify();
    cx.spawn(async cx => {
      try {
        const result = await previewLinkedRoomSpoilers(this.room, message.eventId, message.version, keys);
        const link = roomListPage().linkedRoom;
        if (link?.room === this.room && link.event === this.event
            && this.spoilers.get(message.eventId) === row
            && this.messages.find(m => m.eventId === message.eventId)?.version === result.version) {
          row.result = result; row.keys = keys;
        }
      } catch (error) { row.result = message; row.keys = []; this.error = String(error); }
      finally { row.busy = false; cx.notify(); }
    });
  }
  load(cx, mode = "latest") {
    if (this.busy) return;
    const older = mode === "older";
    this.revision = linkedRoomPreviewUpdate()?.revision;
    this.busy = true; this.error = ""; this.scrollTo = undefined; cx.notify();
    cx.spawn(async cx => {
      try {
        const page = mode === "linked"
          ? await previewLinkedRoomEvent(this.room, this.event)
          : await previewLinkedRoomMessages(this.room, older ? this.next : "");
        const link = roomListPage().linkedRoom;
        if (link?.room !== this.room || link.event !== this.event) return;
        const existing = new Set(older ? this.messages.map(message => message.eventId) : []);
        const added = page.messages.filter(message => !existing.has(message.eventId));
        this.messages = older ? [...added, ...this.messages] : added;
        this.next = page.next; this.loaded = true;
        this.mode = mode; this.liveError = "";
        if (mode === "latest") this.newMessages = false;
        this.focus = page.focus || (older ? this.focus : null);
        this.scrollTo = page.focus ? this.messages.findIndex(message => message.eventId === page.focus)
          : older ? 0 : this.messages.length;
      } catch (e) { this.error = String(e.message || e); }
      finally { this.busy = false; cx.notify(); }
    });
  }
  update() {
    const update = linkedRoomPreviewUpdate();
    if (!this.loaded || this.busy || !update || update.revision === this.revision) return;
    this.revision = update.revision; this.liveError = update.error || "";
    if (!update.page) return;
    const page = update.page;
    if (this.mode === "latest" && this.atEnd !== false) {
      this.messages = page.messages; this.next = page.next;
      this.scrollTo = this.messages.length; this.newMessages = false;
    } else {
      const current = new Set(this.messages.map(message => message.eventId));
      const latest = new Map([...(update.history || []), ...page.messages].map(message => [message.eventId, message]));
      this.messages = this.messages.map(message => latest.get(message.eventId) || message);
      this.newMessages = page.messages.some(message => !current.has(message.eventId));
    }
  }
  render({colors, fontDelta, autoplayGifs}) {
    this.update();
    const button = (id, label, text, action, loading = true) => Button.new(id).accessibility_label(label)
      .px(8).py(5).rounded(6).cursor_pointer().disabled(loading && this.busy)
      .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected))
      .on_click((_, cx) => action(cx)).child(text);
    return v_flex().size_full().min_w(0).bg(colors.background).text_color(colors.text).text_size(16 + fontDelta)
      .child(v_flex().p(12).gap(8)
        .child(div().font_semibold().child("Text history preview"))
        .child(h_flex().flex_wrap().gap(8)
          .child(button("refresh-preview-history", "Refresh preview history", this.event ? "Latest messages" : "Refresh", cx => this.load(cx)))
          .child(button("new-preview-messages", this.newMessages ? "Show new preview messages" : "No new preview messages",
            "New messages", cx => this.load(cx)).disabled(this.busy || !this.newMessages))
          .when(!!this.event, el => el.child(button("linked-preview-message", "Show linked message", "Linked message", cx => this.load(cx, "linked"))))
          .child(button("close-preview-history", "Close room preview", "Close preview", () => showRoomListPage("rooms"), false))))
      .when(!!this.error, el => el.child(div().px(12).child("History unavailable: " + this.error)))
      .when(!!this.liveError, el => el.child(div().px(12).child("Live preview unavailable: " + this.liveError)))
      .when(this.busy, el => el.child(div().px(12).child("Loading history…")))
      .when(this.loaded && !this.messages.length, el => el.child(div().p(12).child("No messages in this page.")))
      .when(!!this.next, el => el.child(button("older-preview-history", "Load earlier preview messages", "Load earlier messages", cx => this.load(cx, "older"))))
      .child(div().flex_1().min_h(0).child(list("preview-history-" + this.room + "-" + (this.event || "latest"), this.messages.length,
        i => this.messages[i].eventId, i => {
          const message = this.messages[i];
          let spoiler = this.spoilers.get(message.eventId);
          if (!spoiler || spoiler.version !== message.version) {
            spoiler = {version:message.version, keys:[], result:message, busy:false};
            this.spoilers.set(message.eventId, spoiler);
          }
          const shown = spoiler.result;
          const playback = message.audio && previewAudioPlayback(this.room, message.eventId);
          const audioAction = playback?.decoding ? "Decoding" : {loading:"Cancel loading", playing:"Pause", paused:"Resume", failed:"Retry"}[playback?.status] || "Play";
          const audioDuration = playback?.durationMs ?? message.audio?.durationMs;
          const audioClock = audioTime(playback?.positionMs) + (audioDuration == null ? "" : " / " + audioTime(audioDuration));
          const voiceWaveform = message.audio?.waveform?.length ? message.audio.waveform : Array(39).fill(0);
          const voiceProgress = audioDuration > 0 ? (playback?.positionMs || 0) / audioDuration : 0;
          const visibleImage = message.image && mediaPreviewVisible(this.room, message.sender, message.eventId);
          const picture = visibleImage && pictureAsset({
            image:message.image.id, animatedImage:message.image.animatedId,
          }, false, autoplayGifs);
          const [width, height] = message.image?.dimensions || [320, 180];
          const scale = width > 0 && height > 0 ? Math.min(1, 320 / width, 180 / height) : 1;
          const sizedImage = asset => image(asset).w(Math.max(1, Math.round(width * scale)))
            .h(Math.max(1, Math.round(height * scale))).max_w_full();
          const videoThumbnail = message.video?.thumbnail;
          const visibleVideo = message.video && mediaPreviewVisible(this.room, message.sender, message.eventId);
          const videoAsset = visibleVideo && videoThumbnail && thumbnail(videoThumbnail.id);
          const [videoWidth, videoHeight] = videoThumbnail?.dimensions || message.video?.dimensions || [320, 180];
          const videoScale = videoWidth > 0 && videoHeight > 0 ? Math.min(1, 320 / videoWidth, 180 / videoHeight) : 1;
          return v_flex().w_full().px(16).py(8).gap(4)
            .when(message.eventId === this.focus, el => el.bg(colors.messageHighlight)
              .child(div().text_size(12 + fontDelta).child("Linked message")))
            .child(h_flex().gap(8)
              .child(div().flex_1().truncate().font_semibold().child(message.sender))
              .child(div().text_size(12 + fontDelta).text_color(colors.muted)
                .child(formatTimestamp(message.timestamp)?.clock || "")))
            .when(!!message.image, el => el.child(picture
              ? Button.new("open-preview-image:" + message.eventId).item_action("open-preview-image:" + message.eventId)
                .max_w_full().cursor_pointer().accessibility_label("Open preview image: " + message.body)
                .child(sizedImage(picture.asset))
                .when(!!picture.animation, button => button.interaction_content(sizedImage(picture.animation)))
              : div().text_color(colors.muted).child(visibleImage ? "Loading image preview…" : "Media preview hidden")))
            .when(!!visibleImage, el => el.child(Button.new("download-preview-image:" + message.eventId)
              .item_action("download-preview-image:" + message.eventId).accessibility_label("Download preview image: " + message.body)
              .cursor_pointer().disabled(!!this.downloading).px(8).py(5).child("Download image")))
            .when(!!message.file, el => el
              .child(div().font_semibold().child(message.file.name))
              .child(div().text_size(12 + fontDelta).text_color(colors.muted).child([
                message.file.mimeType, message.file.size == null ? null : `${message.file.size} bytes`,
              ].filter(Boolean).join(" · ")))
              .child(Button.new("download-preview-file:" + message.eventId).item_action("download-preview-file:" + message.eventId)
                .accessibility_label("Download preview file: " + message.file.name).cursor_pointer()
                .disabled(!!this.downloading).px(8).py(5).child("Download file")))
            .when(!!message.audio, el => el
              .child(Button.new("preview-audio:" + message.eventId).item_action("preview-audio:" + message.eventId)
                .when(!message.audio.voice, button => button
                  .item_key_action("left", "preview-audio-back:" + message.eventId)
                  .item_key_action("right", "preview-audio-forward:" + message.eventId))
                .accessibility_label(audioAction + (message.audio.voice ? " preview voice message: " : " preview audio: ") + message.audio.name)
                .cursor_pointer().disabled(!!playback?.decoding || this.audioBusy === message.eventId)
                .px(8).py(5).child(audioAction + (message.audio.voice ? " voice message" : " audio")))
              .when(message.audio.voice, box => box.child(h_flex().role("image")
                .accessibility_label("Voice waveform: " + message.audio.name).w(154).max_w_full().h(30).gap(2).items_center()
                .children(voiceWaveform.map((amplitude, index) => div().flex_none().w(2)
                  .h(Math.max(2, Math.round(amplitude * 30))).rounded(1)
                  .bg(voiceProgress > index / voiceWaveform.length ? colors.accent : colors.muted)))))
              .child(div().role("timer").accessibility_label(audioClock).text_color(colors.muted).child(audioClock))
              .when(!message.audio.voice, box => box.child(AudioSeekBar.new("preview-seek-" + message.eventId, {
                roomId:this.room, eventId:message.eventId, preview:true, durationMs:audioDuration,
                label:"Seek preview audio: " + message.audio.name,
                percent:audioDuration > 0 && playback?.status !== "loading" ? Math.round((playback?.positionMs || 0) * 100 / audioDuration) : null,
                accent:colors.accent, track:colors.muted,
              })))
              .child(Button.new("download-preview-audio:" + message.eventId).item_action("download-preview-audio:" + message.eventId)
                .accessibility_label("Download preview audio: " + message.audio.name).cursor_pointer()
                .disabled(!!this.downloading).px(8).py(5).child("Download audio"))
              .when(!!playback?.error, box => box.child(div().text_color(colors.muted).child(playback.error))))
            .when(!!message.video, el => el
              .child(visibleVideo
                ? VideoPreview.new("preview-video-frames:" + message.eventId, {roomId:this.room, eventId:message.eventId, preview:true})
                  .when(!!videoAsset, player => player.child(Button.new("preview-video-thumbnail:" + message.eventId).item_action("preview-video:" + message.eventId)
                  .accessibility_label("Play preview video thumbnail: " + message.video.name).cursor_pointer()
                  .disabled(this.videoBusy === message.eventId).max_w_full()
                  .child(image(videoAsset).w(Math.max(1, Math.round(videoWidth * videoScale)))
                    .h(Math.max(1, Math.round(videoHeight * videoScale))).max_w_full())))
                  .when(!!videoThumbnail && !videoAsset, player => player.child(div().text_color(colors.muted).child("Loading video thumbnail…")))
                : div().text_color(colors.muted).child("Media preview hidden"))
              .child(div().text_color(colors.muted).child([
                "Video", message.video.dimensions?.join(" × "),
                message.video.durationMs == null ? null : audioTime(message.video.durationMs),
              ].filter(Boolean).join(" · ")))
              .child(Button.new("preview-video:" + message.eventId).item_action("preview-video:" + message.eventId)
                .accessibility_label("Play preview video: " + message.video.name).cursor_pointer()
                .disabled(this.videoBusy === message.eventId).px(8).py(5).child("Play video"))
              .child(Button.new("download-preview-video:" + message.eventId).item_action("download-preview-video:" + message.eventId)
                .accessibility_label("Download preview video: " + message.video.name).cursor_pointer()
                .disabled(!!this.downloading).px(8).py(5).child("Download video")))
            .when(!message.file || message.body !== message.file.name || !!shown.formattedBody, el => el.child(shown.formattedBody
              ? TextView.html("preview-" + message.eventId, shown.formattedBody).scrollable(false)
                .item_link("https://matrix.to/#/").item_link("matrix:")
                .text_size(16 + fontDelta).text_color(colors.text)
              : SelectableText.new("preview-" + message.eventId, message.body, i).min_w(0)))
            .children(shown.spoilers.map(({key, reason, visible}, index) => {
              const label = (visible ? "Hide preview spoiler" : "Reveal preview spoiler")
                + (shown.spoilers.length > 1 ? ` ${index + 1}` : "") + (reason ? ": " + reason : "");
              const action = "preview-spoiler:" + JSON.stringify([message.eventId, key]);
              return Button.new(action).item_action(action).accessibility_label(label)
                .px(8).py(5).rounded(6).cursor_pointer().disabled(spoiler.busy)
                .hover(el => el.bg(colors.field)).focus(el => el.bg(colors.selected)).child(label);
            }));
        }, {followTail:true, scrollTo:this.scrollTo}).size_full().on_last_visible_item((id, cx) => {
          const atEnd = id === this.messages.at(-1)?.eventId;
          if (atEnd !== this.atEnd) { this.atEnd = atEnd; cx.notify(); }
        }).on_item_click((id, cx) => {
          if (id.startsWith("preview-video:")) {
            if (this.videoBusy) return;
            this.videoBusy = id.slice("preview-video:".length); this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try { await playPreviewVideo(this.room, this.videoBusy); }
              catch (error) { this.error = String(error); }
              finally { this.videoBusy = null; cx.notify(); }
            });
            return;
          }
          if (id.startsWith("preview-audio:") || id.startsWith("preview-audio-back:") || id.startsWith("preview-audio-forward:")) {
            if (this.audioBusy) return;
            this.audioBusy = id.slice(id.indexOf(":") + 1); this.error = ""; cx.notify();
            const seek = !id.startsWith("preview-audio:");
            const position = (previewAudioPlayback(this.room, this.audioBusy)?.positionMs || 0)
              + (id.startsWith("preview-audio-forward:") ? 5000 : -5000);
            cx.spawn(async cx => {
              try {
                if (seek) await seekPreviewAudio(this.room, this.audioBusy, Math.max(0, position));
                else await togglePreviewAudio(this.room, this.audioBusy);
              }
              catch (error) { this.error = String(error); }
              finally { this.audioBusy = null; cx.notify(); }
            });
            return;
          }
          const download = previewDownloads[id.slice(0, id.indexOf(":"))];
          if (download) {
            if (this.downloading) return;
            this.downloading = id.slice(id.indexOf(":") + 1); this.error = ""; cx.notify();
            cx.spawn(async cx => {
              try { await download(this.room, this.downloading); }
              catch (error) { this.error = String(error); }
              finally { this.downloading = null; cx.notify(); }
            });
            return;
          }
          if (id.startsWith("open-preview-image:")) {
            cx.spawn(async cx => {
              try { await openPreviewImage(this.room, id.slice("open-preview-image:".length)); }
              catch (error) { this.error = String(error); }
              cx.notify();
            });
            return;
          }
          if (id.startsWith("preview-spoiler:")) {
            const [event, key] = JSON.parse(id.slice("preview-spoiler:".length));
            const message = this.messages.find(m => m.eventId === event), row = this.spoilers.get(event);
            if (message && row && row.version === message.version
                && row.result.spoilers.some(control => control.key === key)) this.toggleSpoiler(message, row, key, cx);
            return;
          }
          if (id.startsWith("https://matrix.to/#/") || id.startsWith("matrix:")) {
            cx.spawn(async cx => {
              try { await openMatrixLink(id); } catch (error) { this.error = String(error); }
              cx.notify();
            });
          }
        })));
  }
}

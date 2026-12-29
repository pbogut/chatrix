import { div, image, svg } from "gpui-kit";
import { Button, h_flex, v_flex } from "gpui-base";
import { imageViewer, saveViewerImage, viewImageInRoom, viewImageSender, imageMessageActions, thumbnail, closeSettings } from "account";

export class ImageViewer {
  constructor(cx) {
    this.background = cx.focus_handle();
    this.focus = cx.focus_handle();
    this.close = cx.focus_handle();
    this.focus.focus();
    cx.bind_keys([
      {keystroke:"secondary-s", action:"save-image", context:"ChatrixImageViewer"},
      {keystroke:"escape", action:"close-image", context:"ChatrixImageViewer"},
      {keystroke:"tab", action:"image-next", context:"ChatrixImageViewer"},
      {keystroke:"shift-tab", action:"image-prev", context:"ChatrixImageViewer"},
    ]);
    this.viewport = {width:0, height:0};
    this.turns = 0;
    this.zoom = null; // null tracks the fitted size as the window changes.
    this.x = 0;
    this.y = 0;
  }

  save(cx) {
    if (this.saving || !this.canDownload) return;
    this.saving = true; this.error = ""; cx.notify();
    cx.spawn(async cx => {
      try { await saveViewerImage(); } catch (e) { this.error = String(e); }
      this.saving = false; cx.notify();
    });
  }

  navigate(action, cx) {
    cx.spawn(async cx => {
      try { await action(); closeSettings(); }
      catch (e) { this.error = String(e); cx.notify(); }
    });
  }

  render(prefs, label) {
    const metadata = imageViewer(prefs.autoplayGifs, this.turns);
    if (!metadata) return div();
    this.canDownload = metadata.canDownload !== false;
    const {title, picture, name, sender, avatar, fallback, timestamp, canViewSender} = metadata;
    const photo = avatar && thumbnail(avatar);
    const {width, height} = this.viewport;
    const [iw, ih] = picture?.dimensions || [0, 0];
    const ready = !!picture?.asset && iw > 0 && ih > 0 && width > 0 && height > 0;
    const fit = iw <= width && ih <= height ? 1 : Math.min(width / iw, height / ih) * 0.95;
    if (ready && this.refit) {
      if (fit === 1) this.zoom = null;
      this.refit = false;
    }
    const max = fit === 1 ? 2 : 1;
    const zoom = Math.max(fit, Math.min(this.zoom ?? fit, max));
    if (zoom === fit) { this.x = 0; this.y = 0; this.zoom = null; }
    const left = (width - iw * zoom) / 2 + this.x, top = (height - ih * zoom) / 2 + this.y;
    const inside = point => ready && point && point.x >= left && point.y >= top
      && point.x < left + iw * zoom && point.y < top + ih * zoom;
    const turn = (step, cx) => {
      this.turns = (this.turns + step + 4) % 4;
      this.refit = true;
      this.drag = null;
      cx.notify();
    };
    const magnify = (value, cx, anchor = {x:width / 2, y:height / 2}) => {
      const next = Math.max(fit, Math.min(value, max));
      const ratio = next / zoom;
      this.x = next === fit ? 0 : this.x * ratio + (anchor.x - width / 2) * (1 - ratio);
      this.y = next === fit ? 0 : this.y * ratio + (anchor.y - height / 2) * (1 - ratio);
      this.zoom = next === fit ? null : next;
      cx.notify();
    };
    const pane = div().id("image-viewport").h_full().min_h(0).w_full().relative().overflow_hidden()
      .on_size_change((size, cx) => { this.viewport = size; this.refit = true; cx.notify(); })
      .on_scroll_wheel((e, cx) => {
        if (inside(e.local_position)) {
          // One X11 wheel notch is three GPUI lines and 120 Chromium pixels.
          const pixels = e.delta_lines ? e.delta_lines.y * 40 : e.delta.y;
          magnify(zoom + pixels * 0.0025, cx, e.local_position);
          cx.stop_propagation();
        }
      })
      .on_mouse_down("left", (e, cx) => {
        if (!inside(e.local_position)) { closeSettings(); return; }
        if (zoom === fit) magnify(max, cx, e.local_position);
        else this.drag = {start:e.position, x:this.x, y:this.y};
        cx.stop_propagation();
      })
      .on_window_mouse_move((e, cx) => {
        if (!this.drag || e.pressed_button !== "left") return;
        this.x = this.drag.x + e.position.x - this.drag.start.x;
        this.y = this.drag.y + e.position.y - this.drag.start.y;
        cx.notify();
      })
      .on_window_mouse_up("left", (e, cx) => {
        if (!this.drag) return;
        const {start} = this.drag;
        this.drag = null;
        if (Math.abs(e.position.x - start.x) < 10 && Math.abs(e.position.y - start.y) < 10) magnify(fit, cx);
      });
    if (ready) pane.child(div().absolute().left(left).top(top).w(iw * zoom).h(ih * zoom).child(image(picture.asset).size_full()));
    else pane.child(label(picture?.failed ? "Image preview unavailable" : "Loading image…"));
    // Element darkens the room behind the picture. This frame replaces chat.
    const {fontDelta} = prefs;
    const muted = "#808994", field = "#21262c";
    const button = (id, text, action) => Button.new(id).accessibility_label(text).tooltip(text)
      .cursor_pointer().items_center().justify_center().rounded(6)
      .hover(el => el.bg(field)).focus(el => el.bg(field).border(2).border_color("#66dbc2"))
      .on_click((_, cx) => action(cx));
    const tool = (id, text, action, icon = id) => button(id, text, action).w(32).h(32).flex_none()
      .text_color(muted).child(svg(`shipped/icons/${icon}.svg`).w(24).h(24));
    const portrait = photo ? image(photo).w(32).h(32).rounded(16) :
      div().w(32).h(32).rounded(16).bg(fallback?.background || field)
        .text_color(fallback?.foreground || "#ffffff").font_bold().flex().items_center().justify_center()
        .child(fallback?.initial || (name || sender)[0]);
    const info = v_flex().min_w(0).text_size(15 + fontDelta)
      .child(div().truncate().font_bold().child(name || sender));
    if (timestamp) {
      const time = timestamp.date + " " + timestamp.clock;
      info.child(metadata.canViewInRoom === false ? label(time).text_color(muted).truncate() :
        button("image-timestamp", "View image in room", cx => this.navigate(viewImageInRoom, cx))
          .justify_start().text_color(muted).text_size(12 + fontDelta).child(div().truncate().child(time)));
    }
    const toolsWidth = (5 + Number(this.canDownload) + Number(!!metadata.canShowActions)) * 44 - 12;
    const toolbar = h_flex().role("toolbar").accessibility_label("Image tools")
      .flex_1().min_w(Math.min(toolsWidth, Math.max(0, width - 48))).flex_wrap().items_center().justify_end().gap(12)
      .child(tool("zoom-out", "Zoom out", cx => magnify(zoom - 0.1, cx)).disabled(!ready))
      .child(tool("zoom-in", "Zoom in", cx => magnify(zoom + 0.1, cx)).disabled(!ready))
      .child(tool("rotate-left", "Rotate left", cx => turn(-1, cx)).disabled(!ready))
      .child(tool("rotate-right", "Rotate right", cx => turn(1, cx)).disabled(!ready))
      .when(this.canDownload, el => el.child(tool("download-image", "Download image", cx => this.save(cx), "download").disabled(!!this.saving)))
      .when(metadata.canShowActions, el => el.child(tool("image-actions", "Image options", cx => {
        try { imageMessageActions(); closeSettings(); }
        catch (e) { this.error = String(e); cx.notify(); }
      }, "more")))
      .child(tool("close-image", "Close image", () => closeSettings(), "close").rounded(16).bg(field)
        .track_focus(canViewSender ? this.close : this.focus));
    return v_flex().size_full().bg(prefs.dark ? "#020203" : "#0d0d0d").text_color("#ffffff")
      .key_context("ChatrixImageViewer").track_focus(this.background).tab_stop(false)
      .on_action("image-next", () => canViewSender && this.close.is_focused() ? this.focus.focus() : window.focus_next())
      .on_action("image-prev", () => canViewSender && this.focus.is_focused() ? this.close.focus() : window.focus_prev())
      .on_action("save-image", (_, cx) => this.save(cx)).on_action("close-image", () => closeSettings())
      .child(h_flex().h(68).min_h(44).items_center().pl(32).pr(16)
        .when(width < 48 + 180 + toolsWidth, el => el.flex_none().flex_wrap().h_auto().min_h(96))
        .child(h_flex().min_w(180).flex_1().gap(12).items_center()
          .child(canViewSender ? button("image-sender", "View sender profile: " + name, cx => this.navigate(viewImageSender, cx))
            .track_focus(this.focus).flex_none().w(32).h(32).rounded(16).child(portrait) : portrait)
          .child(info))
        .child(div().min_w(0).flex_1().text_size(12 + fontDelta).text_center().truncate().child(title))
        .child(toolbar))
      .child(pane).when(!!this.error, el => el.child(label(this.error)));
  }
}

import { div, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { imageViewer, saveViewerImage, viewImageInRoom, imageMessageActions, thumbnail, closeSettings } from "account";

export class ImageViewer {
  constructor(cx) {
    this.focus = cx.focus_handle();
    this.focus.focus();
    cx.bind_keys([
      {keystroke:"secondary-s", action:"save-image", context:"ChatrixImageViewer"},
      {keystroke:"escape", action:"close-image", context:"ChatrixImageViewer"},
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

  render(prefs, button, label) {
    const metadata = imageViewer(prefs.autoplayGifs, this.turns);
    if (!metadata) return div();
    this.canDownload = metadata.canDownload !== false;
    const {title, picture, name, sender, avatar, timestamp} = metadata;
    const photo = avatar && thumbnail(avatar);
    const {width, height} = this.viewport;
    const [iw, ih] = picture?.dimensions || [0, 0];
    const ready = !!picture?.asset && iw > 0 && ih > 0 && width > 0 && height > 0;
    const fit = iw <= width && ih <= height ? 1 : Math.min(width / iw, height / ih) * 0.95;
    const max = fit === 1 ? 2 : 1;
    const zoom = Math.max(fit, Math.min(this.zoom ?? fit, max));
    if (zoom === fit) { this.x = 0; this.y = 0; this.zoom = null; }
    const left = (width - iw * zoom) / 2 + this.x, top = (height - ih * zoom) / 2 + this.y;
    const inside = point => ready && point && point.x >= left && point.y >= top
      && point.x < left + iw * zoom && point.y < top + ih * zoom;
    const turn = (step, cx) => {
      this.turns = (this.turns + step + 4) % 4;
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
    const pane = div().id("image-viewport").flex_1().min_h(0).w_full().relative().overflow_hidden()
      .on_size_change((size, cx) => { this.viewport = size; cx.notify(); })
      .on_scroll_wheel((e, cx) => {
        if (inside(e.local_position)) {
          magnify(zoom + e.delta.y * 0.0025, cx, e.local_position);
          cx.stop_propagation();
        }
      })
      .on_mouse_down("left", (e, cx) => {
        if (!inside(e.local_position)) { closeSettings(); return; }
        this.focus.focus();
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
    return v_flex().size_full().p(12).gap(8).bg(prefs.colors.panel).text_color(prefs.colors.text)
      .key_context("ChatrixImageViewer").track_focus(this.focus)
      .on_action("save-image", (_, cx) => this.save(cx)).on_action("close-image", () => closeSettings())
      .child(h_flex().items_center().gap(6)
        .child(photo ? image(photo).w(24).h(24).rounded(12) :
          div().w(24).h(24).rounded(12).bg(prefs.colors.selected).flex().items_center().justify_center().child((name || sender)[0]))
        .child(div().child(name || sender))
        .when(!!timestamp && metadata.canViewInRoom === false, el => el.child(div().child(timestamp.date + " " + timestamp.clock)))
        .when(!!timestamp && metadata.canViewInRoom !== false, el => el.child(button("image-timestamp", timestamp.date + " " + timestamp.clock, cx => {
          cx.spawn(async cx => {
            try { await viewImageInRoom(); closeSettings(); }
            catch (e) { this.error = String(e); cx.notify(); }
          });
        }).accessibility_label("View image in room"))))
      .child(h_flex().flex_wrap().items_center().gap(8).child(div().flex_1().truncate().child(title))
        .child(button("zoom-out", "Zoom out", cx => magnify(zoom - 0.1, cx)).disabled(!ready || zoom <= fit))
        .child(button("zoom-in", "Zoom in", cx => magnify(zoom + 0.1, cx)).disabled(!ready || zoom >= max))
        .child(button("rotate-left", "Rotate left", cx => turn(-1, cx)).disabled(!ready))
        .child(button("rotate-right", "Rotate right", cx => turn(1, cx)).disabled(!ready))
        .when(this.canDownload, el => el.child(button("download-image", "Download image", cx => this.save(cx)).disabled(!!this.saving)))
        .when(metadata.canShowActions, el => el.child(button("image-actions", "Image options", cx => {
          try { imageMessageActions(); closeSettings(); }
          catch (e) { this.error = String(e); cx.notify(); }
        })))
        .child(button("close-image", "Close image", () => closeSettings())))
      .child(pane).when(!!this.error, el => el.child(label(this.error)));
  }
}

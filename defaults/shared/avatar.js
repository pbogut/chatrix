import { div, image, svg } from "gpui-kit";
import { Button } from "gpui-base";
import { thumbnail, avatarFallback } from "chatrix";

export function avatar(ref, name, id, size, square = false) {
  const asset = ref && thumbnail(ref, size);
  const radius = size * (square ? 0.25 : 0.5);
  const box = div().flex().flex_none().w(size).h(size).items_center().justify_center()
    .rounded(radius).overflow_hidden();
  if (asset) return box.child(image(asset).size_full().rounded(radius));
  const fallback = avatarFallback(id, name || id);
  return box.bg(fallback.background).text_color(fallback.foreground).font_bold()
    .text_size(Math.min(60, Math.round(size * 0.5625))).child(fallback.initial);
}

export function addPhotoButton(id, label, face, colors) {
  return Button.new(id).accessibility_label(label).tooltip(label).cursor_pointer().relative().w(52).h(52).rounded(26)
    .focus(el => el.border(2).border_color(colors.accent)).child(face)
    .child(div().absolute().bottom(-6).right(-6).rounded(13).p(5).bg(colors.background).text_color(colors.muted)
      .child(svg("shipped/icons/camera.svg").w(16).h(16)));
}

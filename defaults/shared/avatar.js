import { div, image } from "gpui-kit";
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

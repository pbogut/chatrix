import { div, image } from "gpui-kit";
import { thumbnail } from "chatrix";

export function pictureAsset(row, large, autoplay) {
  if (autoplay && row.animatedImage) {
    const animation = thumbnail(row.animatedImage);
    if (animation) return animation;
  }
  const still = large ? row.largeImage : row.image;
  return still && thumbnail(still);
}

export function picture(asset, row, large) {
  const [width, height] = row.dimensions || [0, 0];
  const maxWidth = large ? 800 : height > width ? 183 : 324, maxHeight = large ? 600 : 324;
  const scale = width && height ? Math.min(1, maxWidth / width, maxHeight / height) : 1;
  const preview = image(asset).w(width ? Math.max(1, Math.round(width * scale)) : maxWidth)
    .h(height ? Math.max(1, Math.round(height * scale)) : maxHeight).max_w_full();
  return row.sticker ? div().max_w_full().tooltip(row.body).accessibility_label(row.body).child(preview) : preview;
}

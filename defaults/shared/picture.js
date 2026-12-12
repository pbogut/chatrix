import { div, image } from "gpui-kit";
import { Button } from "gpui-base";
import { thumbnail, VideoPreview } from "chatrix";

export function timelinePicture(room, row, large, prefs) {
  const asset = pictureAsset(row, large, prefs.autoplayGifs);
  const still = asset && picture(asset, row, large);
  if (!row.attachment?.video || !row.eventId || !prefs.autoplayVideo) return still;
  return VideoPreview.new("video-" + row.id, {roomId:room, eventId:row.eventId, large})
    .when(!!still, el => el.child(still));
}

export function pictureAsset(row, large, autoplay) {
  const animation = row.animatedImage && thumbnail(row.animatedImage);
  if (animation && autoplay) return {asset:animation};
  const id = large ? row.largeImage : row.image;
  const asset = id && thumbnail(id);
  return asset && {asset, animation};
}

export function picture({asset, animation}, row, large, pin) {
  const [width, height] = row.dimensions || [0, 0];
  const maxWidth = pin ? 239 : large ? 800 : height > width ? 183 : 324;
  const maxHeight = pin ? 150 : large ? 600 : 324;
  const scale = width && height ? Math.min(1, maxWidth / width, maxHeight / height) : 1;
  const sized = source => image(source).w(width ? Math.max(1, Math.round(width * scale)) : maxWidth)
    .h(height ? Math.max(1, Math.round(height * scale)) : maxHeight).max_w_full();
  const preview = sized(asset);
  if (row.sticker) return div().max_w_full().tooltip(row.body).accessibility_label(row.body).child(preview);
  const button = pin
    ? Button.new("pin-image-" + row.id).accessibility_label(pin.label).max_w_full().cursor_pointer()
      .focus(el => el.border(1).border_color(pin.accent)).on_click(pin.open).child(preview)
    : imageButton(row, preview, "Open image: " + row.body);
  return animation && row.eventId && row.attachment ? button.interaction_content(sized(animation)) : button;
}

export function imageButton(row, preview, label) {
  if (row.eventId && row.attachment && !row.attachment.video && !row.attachment.audio) {
    const action = "open-image:" + row.eventId;
    return Button.new(action).item_action(action).accessibility_label(label)
      .max_w_full().cursor_pointer().child(preview);
  }
  return preview;
}

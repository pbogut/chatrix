import { div, image } from "gpui-kit";
import { Button } from "gpui-base";
import { thumbnail, VideoPreview } from "chatrix";

export function timelinePicture(room, row, large, prefs, options = {}) {
  const asset = pictureAsset(row, large, prefs.autoplayGifs);
  const still = asset && picture(asset, row, large, options);
  if (options.previewOnly || !row.attachment?.video || !row.eventId || !prefs.autoplayVideo) return still;
  const {maxWidth, maxHeight} = options;
  return VideoPreview.new("video-" + row.id, {roomId:room, eventId:row.eventId, large, maxWidth, maxHeight})
    .when(!!still, el => el.child(still));
}

export function pictureAsset(row, large, autoplay) {
  const animation = row.animatedImage && thumbnail(row.animatedImage);
  if (animation && autoplay) return {asset:animation};
  const id = large ? row.largeImage : row.image;
  const asset = id && thumbnail(id);
  return asset && {asset, animation};
}

function picture({asset, animation}, row, large, options) {
  const [width, height] = row.dimensions || [0, 0];
  const maxWidth = options.maxWidth ?? (large ? 800 : height > width ? 183 : 324);
  const maxHeight = options.maxHeight ?? (large ? 600 : 324);
  const scale = width && height ? Math.min(1, maxWidth / width, maxHeight / height) : 1;
  const sized = source => image(source).w(width ? Math.max(1, Math.round(width * scale)) : maxWidth)
    .h(height ? Math.max(1, Math.round(height * scale)) : maxHeight).max_w_full();
  const preview = sized(asset);
  if (options.previewOnly) return div().role("image").accessibility_label(options.label)
    .max_w_full().child(preview);
  if (row.sticker) return div().max_w_full().tooltip(row.body).accessibility_label(row.body).child(preview);
  const button = imageButton(row, preview, options.label || "Open image: " + (row.formattedBody ? row.attachment.name : row.body));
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

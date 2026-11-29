import { div, image } from "gpui-kit";
import { thumbnail } from "chatrix";

const colors = ["#0f766e", "#674ea7", "#376c98", "#9a493d", "#536d39", "#8a477c"];

export function avatar(ref, name, id, size) {
  const asset = ref && thumbnail(ref);
  let hash = 0;
  for (const c of id) hash = (31 * hash + c.codePointAt(0)) >>> 0;
  const initials = Array.from((name || id).replace(/^[@#!]/, "").trim())[0]?.toUpperCase() || "?";
  return div().flex().flex_none().w(size).h(size).items_center().justify_center()
    .rounded_full().overflow_hidden().bg(colors[hash % colors.length]).text_color("#ffffff")
    .text_size(Math.round(size * 0.48)).child(asset ? image(asset).size_full().rounded_full() : initials);
}

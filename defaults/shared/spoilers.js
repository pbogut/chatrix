import { Button, SelectableText, TextView, v_flex } from "gpui-base";
import { messageMentionImages, messageSpoilers, plainMatrixLinks } from "chatrix";

// A timeline reveal is local to that message, not its menu or Files preview.
export function messageSummary(row) {
  return row.formattedBody ? messageSpoilers(row.formattedBody, []).text : row.body;
}

// Call only after masking spoilers so concealed links never load a picture.
export function formattedMessage(id, body, size, {colors, showMentionAvatars}) {
  const mentions = /matrix\.to\/#\/|matrix:/i.test(body) ? messageMentionImages(body, showMentionAvatars) : null;
  const view = TextView.html(id, mentions?.html ?? body).scrollable(false).text_size(size).text_color(colors.text);
  for (const asset of mentions?.assets ?? []) view.embedded_image(asset);
  return view;
}

// Keep the full text in one selection run, including whitespace around links.
export function plainMessage(id, body, index, colors) {
  const text = SelectableText.new(id, body, index).min_w(0);
  if (/[@#]|matrix:/.test(body)) {
    for (const {start, end, url} of plainMatrixLinks(body)) {
      text.item_text_action(start, end, url, colors.link);
    }
  }
  return text;
}

// Bound to one timeline. An edit replaces the old HTML and conceals it again.
export class Spoilers {
  constructor() {
    this.rows = new Map();
  }
  render(id, html, size, prefs) {
    const {colors, showCodeLineNumbers, expandCodeByDefault, enableSyntaxHighlightLanguageDetection} = prefs;
    const text = body => formattedMessage(id, body, size, prefs).copy_code_blocks()
      .item_link("https://matrix.to/#/").item_link("matrix:")
      .code_line_numbers(showCodeLineNumbers).expandable_code_blocks(expandCodeByDefault)
      .highlight_code_blocks(enableSyntaxHighlightLanguageDetection);
    if (!/data-mx-spoiler/i.test(html)) {
      this.rows.delete(id);
      return text(html);
    }
    let row = this.rows.get(id);
    if (!row || row.html !== html) {
      row = {html, keys:[], result:messageSpoilers(html, [])};
      this.rows.set(id, row);
    }
    const {controls} = row.result;
    return v_flex().min_w(0).gap(2).child(text(row.result.html)).children(controls.map(({key, reason, visible}, i) => {
      const number = controls.length > 1 ? ` ${i + 1}` : "";
      const label = (visible ? "Hide spoiler" : "Reveal spoiler") + number + (reason ? ": " + reason : "");
      const action = `spoiler:${key}:${id}`;
      return Button.new(action).item_action(action).accessibility_label(label).cursor_pointer().px(5).py(2)
        .text_size(size).text_color(colors.accent).child(label);
    }));
  }
  toggle(action, cx) {
    if (!action.startsWith("spoiler:")) return false;
    const separator = action.indexOf(":", 8), key = action.slice(8, separator);
    const row = this.rows.get(action.slice(separator + 1));
    if (row && row.result.controls.some(c => c.key === key)) {
      row.keys = row.keys.includes(key) ? row.keys.filter(k => k !== key && !k.startsWith(key + ".")) : [...row.keys, key];
      row.result = messageSpoilers(row.html, row.keys);
      cx.notify();
    }
    return true;
  }
}

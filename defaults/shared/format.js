// Indices from the native input and JavaScript strings both use UTF-16.
function formatRange(text, selection, tokens) {
  let {start, end} = selection;
  if (start === end) {
    const before = tokens.filter(t => t.range.end <= start).at(-1)?.range.end ?? 0;
    const after = tokens.find(t => t.range.start >= end)?.range.start ?? text.length;
    while (start > before && !/\s/.test(text[start - 1])) start--;
    while (end < after && !/\s/.test(text[end])) end++;
  }
  while (start < end && /\s/.test(text[start])) start++;
  while (end > start && /\s/.test(text[end - 1])) end--;
  return {start, end};
}

function emphasis(original, start, prefix, suffix = prefix) {
  // Blank lines separate Markdown paragraphs. Keep their whitespace intact.
  const paragraphs = original.split(/(\n[^\S\n]*\n(?:[^\S\n]*\n)*)/);
  const edits = [];
  let pos = start;
  for (let i = 0; i < paragraphs.length; i++) {
    const part = paragraphs[i];
    if (i % 2 === 0 && part.trim()) {
      const word = part.trim(), first = pos + part.indexOf(word), last = first + word.length;
      const wrapped = word.length > prefix.length + suffix.length && word.startsWith(prefix) && word.endsWith(suffix);
      edits.push(...(wrapped ? delimit(first, last, "", "", prefix.length, suffix.length)
        : delimit(first, last, prefix, suffix)));
    }
    pos += part.length;
  }
  return edits;
}

function delimit(start, end, prefix, suffix, left = 0, right = 0) {
  return [{start, end:start + left, add:prefix}, {start:end - right, end, add:suffix}];
}

function code(text, start, end) {
  const body = text.slice(start, end);
  const block = /^(`{3,})\n[\s\S]*\n\1$/.exec(body);
  if (block) return delimit(start, end, "", "", block[1].length + 1, block[1].length + 1);
  const inline = /^(`+)([^`][\s\S]*?)\1$/.exec(body);
  if (!body.includes("\n") && inline) return delimit(start, end, "", "", inline[1].length, inline[1].length);
  const longest = (body.match(/`+/g) || []).reduce((max, run) => Math.max(max, run.length), 0);
  if (body.includes("\n")) {
    const fence = "`".repeat(Math.max(3, longest + 1));
    const before = start && text[start - 1] !== "\n" ? "\n" : "";
    const after = end < text.length && text[end] !== "\n" ? "\n" : "";
    return delimit(start, end, before + fence + "\n", "\n" + fence + after);
  }
  const fence = "`".repeat(longest + 1), pad = /^`|`$/.test(body) ? " " : "";
  return delimit(start, end, fence + pad, pad + fence);
}

function quote(text, start, end) {
  const before = start && text[start - 1] !== "\n" ? "\n" : "";
  const edits = [{start, end:start, add:before + "> "}];
  for (let i = start; i < end; i++) {
    if (text[i] === "\n") edits.push({start:i + 1, end:i + 1, add:"> "});
  }
  edits.push({start:end, end, add:end < text.length && text[end] !== "\n" ? "\n\n" : "\n"});
  return edits;
}

export function formatDraft(input, style, closing) {
  const text = input.value(), selection = input.selected_range(), tokens = input.tokens();
  const {start, end} = formatRange(text, selection, tokens);
  if (start === end) return;
  const original = text.slice(start, end);
  let edits, linkCaret;
  switch (style) {
    case "bold": edits = emphasis(original, start, "**"); break;
    case "italics": edits = emphasis(original, start, "*"); break;
    case "code": edits = code(text, start, end); break;
    case "quote": edits = quote(text, start, end); break;
    case "link": {
      const link = /^\[([\s\S]+?)\]\(([^ \n]*)\)$/.exec(original);
      edits = link ? delimit(start, end, "", "", 1, link[2].length + 3) : delimit(start, end, "[", "]()");
      linkCaret = link ? start + link[1].length : end + 3;
      break;
    }
    default:
      if (closing === undefined || selection.start === selection.end) return;
      edits = emphasis(original, start, style, closing);
  }
  const replace = (start, end, value) => {
    input.set_selected_range({start, end});
    input.replace(value);
  };
  let formatted = "", pos = start;
  for (const edit of edits) {
    formatted += text.slice(pos, edit.start) + edit.add;
    pos = edit.end;
  }
  formatted += text.slice(pos, end);
  if (tokens.some(t => t.range.start < end && t.range.end > start)) {
    // Edit only the delimiters so mentions remain native, clickable tokens.
    for (const e of edits.slice().reverse()) replace(e.start, e.end, e.add);
  } else {
    replace(start, end, formatted);
  }
  if (linkCaret !== undefined) {
    input.set_selected_range({start:linkCaret, end:linkCaret});
  } else if (selection.start === selection.end && style !== "quote") {
    const offset = edits[0].add.length - (edits[0].end - edits[0].start);
    const caret = Math.min(start + formatted.length, Math.max(start, selection.start + offset));
    input.set_selected_range({start:caret, end:caret});
  } else {
    input.set_selected_range({start, end:start + formatted.length});
  }
}

export function quotedSelection(text) {
  return "\n" + text.trim().split(/\r?\n/).map(line => "> " + line).join("\n") + "\n\n ";
}

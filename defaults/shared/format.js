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

export function toggleEmphasis(input, marker) {
  const text = input.value(), selection = input.selected_range(), tokens = input.tokens();
  const {start, end} = formatRange(text, selection, tokens);
  if (start === end) return;
  const original = text.slice(start, end);
  // Blank lines separate Markdown paragraphs. Keep their whitespace intact.
  const paragraphs = original.split(/(\n[^\S\n]*\n(?:[^\S\n]*\n)*)/);
  const edits = [];
  let pos = start;
  for (let i = 0; i < paragraphs.length; i++) {
    const part = paragraphs[i];
    if (i % 2 === 0 && part.trim()) {
      const word = part.trim(), first = pos + part.indexOf(word), last = first + word.length;
      const wrapped = word.length > 2 * marker.length && word.startsWith(marker) && word.endsWith(marker);
      const remove = wrapped ? marker.length : 0, add = wrapped ? "" : marker;
      edits.push({start:first, end:first + remove, add}, {start:last - remove, end:last, add});
    }
    pos += part.length;
  }
  const replace = (start, end, value) => {
    input.set_selected_range({start, end});
    input.replace(value);
  };
  let formatted = original;
  for (const edit of edits.slice().reverse()) {
    formatted = formatted.slice(0, edit.start - start) + edit.add + formatted.slice(edit.end - start);
  }
  if (tokens.some(t => t.range.start < end && t.range.end > start)) {
    // Edit only the delimiters so mentions remain native, clickable tokens.
    for (const e of edits.slice().reverse()) replace(e.start, e.end, e.add);
  } else {
    replace(start, end, formatted);
  }
  if (selection.start === selection.end) {
    const offset = edits[0].add.length - (edits[0].end - edits[0].start);
    const caret = Math.min(start + formatted.length, Math.max(start, selection.start + offset));
    input.set_selected_range({start:caret, end:caret});
  } else {
    input.set_selected_range({start, end:start + formatted.length});
  }
}

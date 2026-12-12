function change(deleted, added) {
  return (deleted ? `<mark color="#ff4c551a"><font color="#ff4c55"><del>${deleted}</del></font></mark>` : "") +
    (deleted && added ? "&#8201;" : "") +
    (added ? `<mark color="#1aa97b1a"><font color="#1aa97b"><u>${added}</u></font></mark>` : "");
}

// Keep whitespace and emoji sequences together. Trim common ends before
// looking for unchanged words between edits. Bound the work for long pastes.
function words(before, after) {
  if (before === after) return after;
  const left = before.match(/\s+|\S+/g) || [], right = after.match(/\s+|\S+/g) || [];
  let start = 0, m = left.length, n = right.length;
  while (start < m && left[start] === right[start]) start++;
  while (m > start && n > start && left[m - 1] === right[n - 1]) { m--; n--; }
  const prefix = left.slice(0, start).join(""), suffix = right.slice(n).join("");
  const stride = n - start + 1, cells = (m - start + 1) * stride;
  if (cells > 65536 || m === start || n === start) {
    return prefix + change(left.slice(start, m).join(""), right.slice(start, n).join("")) + suffix;
  }
  // Longest common subsequence of words. Whitespace alone shouldn't split
  // a replacement into a series of alternating red and green words.
  const lengths = new Uint16Array(cells);
  const at = (i, j) => (i - start) * stride + j - start;
  const same = (i, j) => left[i] === right[j] && !/^\s/.test(left[i]);
  for (let i = m - 1; i >= start; i--) {
    for (let j = n - 1; j >= start; j--) {
      lengths[at(i, j)] = same(i, j) ? 1 + lengths[at(i + 1, j + 1)]
        : Math.max(lengths[at(i + 1, j)], lengths[at(i, j + 1)]);
    }
  }
  let i = start, j = start, result = prefix;
  while (i < m && j < n && lengths[at(i, j)]) {
    const a = i, b = j;
    while (!same(i, j)) {
      if (lengths[at(i + 1, j)] >= lengths[at(i, j + 1)]) i++;
      else j++;
    }
    let e = i, f = j;
    while (e > a && f > b && left[e - 1] === right[f - 1]) { e--; f--; }
    result += change(left.slice(a, e).join(""), right.slice(b, f).join(""));
    while (i < m && j < n && left[i] === right[j]) { i++; j++; }
    result += left.slice(e, i).join("");
  }
  return result + change(left.slice(i, m).join(""), right.slice(j, n).join("")) + suffix;
}

// Rust supplies sanitized, serialized HTML with masked spoilers. Keep tags
// and their quoted attributes intact. Never splice markup inside a tag.
function markup(version) {
  return version.formattedBody ?? version.body.replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/\n/g, "<br>");
}

export function changedText(before, after) {
  const left = markup(before), right = markup(after);
  if (left === right) return null;
  const tags = /(<(?:[^">]|"[^"]*")*>)/g;
  const a = left.split(tags), b = right.split(tags);
  if (a.length !== b.length || a.some((part, i) => i % 2 && part !== b[i])) {
    // A changed link target or formatting is a change even for identical text.
    return change(left, right);
  }
  return b.map((part, i) => i % 2 ? part : words(a[i], part)).join("");
}

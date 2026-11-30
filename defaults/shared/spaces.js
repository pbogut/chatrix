export function descendantsOf(space, spaces) {
  const descendants = new Set(), pending = space ? [...space.children] : [];
  while (pending.length) {
    const id = pending.pop();
    if (descendants.has(id)) continue;
    descendants.add(id);
    const child = spaces.get(id);
    if (child) pending.push(...child.children);
  }
  return descendants;
}

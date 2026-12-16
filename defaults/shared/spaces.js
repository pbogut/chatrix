import { contactLabel } from "chatrix";

export function visibleDirectoryRooms(rooms, showNsfw) {
  return showNsfw ? rooms : rooms.filter(room =>
    ![room.name, room.topic].some(value => value?.toLowerCase().includes("nsfw")));
}

export function matchesChat(room, query) {
  if (room.space || room.access.tombstone?.replaced) return false;
  return !query || [room.name, room.id, room.canonicalAlias, room.dmPartner, room.dmPartnerName, ...room.altAliases]
    .some(value => value?.toLowerCase().includes(query))
    || !!(room.dmPartner && room.activeMemberCount <= 2 && contactLabel(room.dmPartner)?.toLowerCase().includes(query));
}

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

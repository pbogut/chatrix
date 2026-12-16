import { contactLabel } from "chatrix";

export function roomGroupName(id, allRoomsInHome) {
  if (id === "home-space") return allRoomsInHome ? "All chats" : "Home";
  if (id === "orphans-space") return "Rooms outside of a space";
  if (id === "video-rooms-space") return "Video rooms and conferences";
}

export function matchesRoomAddress(room, query) {
  return [room.name, room.id, room.canonicalAlias, ...room.altAliases]
    .some(value => value?.toLowerCase().includes(query));
}

export function visibleDirectoryRooms(rooms, showNsfw) {
  return showNsfw ? rooms : rooms.filter(room =>
    ![room.name, room.topic].some(value => value?.toLowerCase().includes("nsfw")));
}

export function matchesChat(room, query) {
  if (room.space || room.access.tombstone?.replaced) return false;
  return !query || matchesRoomAddress(room, query) || [room.dmPartner, room.dmPartnerName]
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

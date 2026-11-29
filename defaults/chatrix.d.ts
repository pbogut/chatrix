declare module "chatrix" {
  /** Session-scoped reference to Matrix media, not a URL or filesystem path. */
  export type MediaRef = string;
  export interface Presentation {
    theme: "system" | "light" | "dark"; dark: boolean; compact: boolean; fontDelta: number; font: string;
    colors: Record<"background" | "panel" | "text" | "muted" | "border" | "field" | "selected" | "accent" | "button" | "buttonText", string>;
  }
  export function presentation(): Presentation;
  export interface Room { id: string; name: string; space: boolean; children: string[]; avatar: MediaRef | null; topic: string; direct: boolean }
  export interface Member { id: string; name: string; avatar: MediaRef | null }
  export interface Row { id: string; sender: string; name: string; avatar: MediaRef | null; image: MediaRef | null; timestamp: number | null; body: string; status: string }
  /** Asset name for gpui-kit image(), or null until loaded. Updates the view when ready. */
  export function thumbnail(ref: MediaRef): string | null;
  /** Joined rooms and spaces. A space's children are Matrix room IDs. */
  export function rooms(): Room[];
  export interface OtherRoom { id: string; name: string; avatar: MediaRef | null; membership: "invited" | "left" | "knocked" }
  export interface DirectoryRoom { id: string; name: string | null; alias: string | null; topic: string | null; avatar: MediaRef | null; members: number; joinRule: string }
  export function otherRooms(): OtherRoom[];
  export function createRoom(name: string, listedPublicRoom: boolean, encrypted: boolean): Promise<string>;
  export function searchRooms(query: string, next: string): Promise<{ rooms: DirectoryRoom[]; next: string | null }>;
  export function joinRoom(idOrAlias: string): Promise<string>;
  export function knockRoom(idOrAlias: string, reason: string): Promise<void>;
  export function leaveRoom(id: string): Promise<void>;
  export function forgetRoom(id: string): Promise<void>;
  export function selectedRoom(): string;
  /** Empty string means all rooms. */
  export function selectedSpace(): string;
  export function selectRoom(id: string): void;
  export function selectSpace(id: string): void;
  export function members(): Member[];
  export interface Profile extends Member { shared: string[]; ignored: boolean; own: boolean }
  export function profile(): Profile | null;
  /** Pass an empty ID to close the profile. */
  export function openProfile(userId: string): Promise<void>;
  export function contacts(): Record<string, string>;
  export function contactLabel(userId: string): string | null;
  export function searchPeople(query: string): Promise<Member[]>;
  /** Device-private; pass an empty label to remove without changing any room. */
  export function setContactLabel(userId: string, label: string): Promise<void>;
  export function startDM(userId: string): Promise<void>;
  /** Send a Matrix verification request; SAS comparison and confirmation stay in the account screen. */
  export function verifyContact(userId: string): Promise<void>;
  export function invitePerson(userId: string, roomId: string): Promise<void>;
  export function setIgnored(userId: string, ignored: boolean): Promise<void>;
  export function timelineLength(): number;
  export function timelineIndex(id: string): number | null;
  export function timelineItem(index: number): Row | null;
  export function loadEarlier(roomId: string): void;
  /** Resolves after the SDK accepts the local echo, before server acknowledgement. */
  export function sendText(roomId: string, body: string): Promise<void>;
  export interface AttachmentDraft { id: MediaRef; name: string; type: string; size: number }
  /** Opens a native chooser. Resolves to the draft ID, or null on cancel. */
  export function chooseAttachment(roomId: string): Promise<MediaRef | null>;
  export function attachment(roomId: string): AttachmentDraft | null;
  export function discardAttachment(roomId: string, id: MediaRef): void;
  export function sendAttachment(roomId: string, id: MediaRef, caption: string): Promise<void>;
  export function openSettings(): void;
}

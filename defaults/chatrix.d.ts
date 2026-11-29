declare module "chatrix" {
  /** Session-scoped reference to Matrix media, not a URL or filesystem path. */
  export type MediaRef = string;
  export interface Room { id: string; name: string; space: boolean; children: string[]; avatar: MediaRef | null; topic: string; direct: boolean }
  export interface Member { id: string; name: string; avatar: MediaRef | null }
  export interface Row { id: string; sender: string; name: string; avatar: MediaRef | null; image: MediaRef | null; timestamp: number | null; body: string; status: string }
  /** Asset name for gpui-kit image(), or null until loaded. Updates the view when ready. */
  export function thumbnail(ref: MediaRef): string | null;
  /** Joined rooms and spaces. A space's children are Matrix room IDs. */
  export function rooms(): Room[];
  export function selectedRoom(): string;
  /** Empty string means all rooms. */
  export function selectedSpace(): string;
  export function selectRoom(id: string): void;
  export function selectSpace(id: string): void;
  export function members(): Member[];
  export function timelineLength(): number;
  export function timelineIndex(id: string): number | null;
  export function timelineItem(index: number): Row | null;
  export function loadEarlier(roomId: string): void;
  /** Resolves after the SDK accepts the local echo, before server acknowledgement. */
  export function sendText(roomId: string, body: string): Promise<void>;
  export function openSettings(): void;
}

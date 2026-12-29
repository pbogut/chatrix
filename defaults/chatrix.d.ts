declare module "chatrix" {
  /** Session-scoped reference to Matrix media, not a URL or filesystem path. */
  export type MediaRef = string;
  export type RoomListSort = "Recency" | "Unread" | "Alphabetic";
  export interface Presentation {
    autoplayVideo: boolean; autoplayVideoDeviceOverride: boolean; autoplayVideoInherited: boolean;
    theme: "system" | "light" | "dark" | "light-high-contrast" | `custom-${string}`;
    /** Application language on this device. Independent of spell check. */
    language: "en" | "pl";
    shortcutModifier: "Cmd" | "Ctrl";
    preferredTheme: "light" | "dark" | "light-high-contrast" | `custom-${string}`; customThemes: string[];
    themeInherited: boolean; dark: boolean; compact: boolean; fontDelta: number; font: string;
    useSystemFont: boolean; systemFont: string; useBundledEmojiFont: boolean;
    messagePreviews: boolean; messagePreviewsInherited: boolean;
    roomListSort: RoomListSort;
    ircDisplayNameWidth: number;
    surroundWith: boolean; surroundWithInherited: boolean;
    showSections: boolean; deviceSectionsOverride: boolean; sectionsInherited: boolean;
    /** Edits to custom headings and order stay here while either has a device override. */
    deviceCustomSections: boolean;
    showRoomActivity: boolean; roomActivityInherited: boolean;
    threadNotificationsOnly: boolean; threadActivityInherited: boolean;
    timestampsInherited: boolean; twelveHourInherited: boolean;
    userTimezone: string | null;
    scrollToBottomOnSend: boolean; scrollToBottomInherited: boolean; scrollToBottomDeviceOverride: boolean;
    showCodeLineNumbers: boolean; codeLineNumbersDeviceOverride: boolean; codeLineNumbersInherited: boolean;
    expandCodeByDefault: boolean; expandCodeDeviceOverride: boolean; expandCodeInherited: boolean;
    autoplayGifs: boolean; autoplayGifsDeviceOverride: boolean; autoplayGifsInherited: boolean;
    enableSyntaxHighlightLanguageDetection: boolean; detectCodeLanguageDeviceOverride: boolean; detectCodeLanguageInherited: boolean;
    ctrlEnterToSend: boolean; ctrlEnterInherited: boolean;
    suggestEmoji: boolean; suggestEmojiInherited: boolean;
    showPollsButton: boolean; pollsButtonDeviceOverride: boolean;
    accountPollsButton: boolean; pollsButtonInherited: boolean;
    showStickersButton: boolean; stickersButtonDeviceOverride: boolean;
    accountStickersButton: boolean; stickersButtonInherited: boolean;
    autocompleteDelay: number; autocompleteDelayInherited: boolean;
    readMarkerInViewThresholdMs: number; readMarkerInViewThresholdMsInherited: boolean;
    readMarkerOutOfViewThresholdMs: number; readMarkerOutOfViewThresholdMsInherited: boolean;
    bigEmoji: boolean; bigEmojiInherited: boolean;
    showMentionAvatars: boolean; mentionAvatarsDeviceOverride: boolean; mentionAvatarsInherited: boolean;
    useOnlyCurrentProfiles: boolean; currentProfilesDeviceOverride: boolean; currentProfilesInherited: boolean;
    locationSharing: boolean;
    /** Deployment choice for creating public spaces; private creation stays available. */
    allowPublicSpaces: boolean;
    /** Deployment choice for creating public rooms; existing room access is unchanged. */
    allowPublicRooms: boolean;
    /** Device-local spellcheck, using installed dictionaries. */
    spellcheck: boolean;
    spellcheckLanguages: string[];
    spellcheckAvailable: string[];
    spellcheckOverride: boolean;
    /** Words accepted by this device's personal spelling dictionary. */
    spellingDictionary: string[];
    /** Visibility is effective for the open room. The inherited flags report whether the account has an explicit global choice. */
    showRedactions: boolean; redactionsInherited: boolean;
    showJoinLeaves: boolean; joinLeavesInherited: boolean;
    showDisplaynameChanges: boolean; displaynameChangesInherited: boolean;
    showAvatarChanges: boolean; avatarChangesInherited: boolean;
    showNsfwPublicRooms: boolean; nsfwPublicRoomsInherited: boolean;
    autoReplaceEmoji: boolean; autoReplaceEmojiInherited: boolean;
    insertTrailingColon: boolean; trailingColonInherited: boolean;
    ctrlFForSearch: boolean; searchShortcutInherited: boolean;
    developerMode: boolean; developerModeInherited: boolean; developerModeDeviceOverride: boolean;
    showHiddenEventsInTimeline: boolean;
    /** Skip automatic receipts, read markers, outgoing typing and avatar loads. */
    lowBandwidth: boolean;
    showReadReceipts: boolean; readReceiptsInherited: boolean;
    layout: "group" | "bubble" | "irc"; layoutInherited: boolean; imageSize: "normal" | "large"; imageSizeInherited: boolean; timestamps: boolean; twelveHour: boolean; markdown: boolean; markdownInherited: boolean;
    colors: Record<"background" | "panel" | "rail" | "railTile" | "listText" | "listMuted" | "text" | "link" | "muted" | "border" | "panelDivider" | "rowDivider" | "buttonBorder" | "field" | "eventCard" | "widgetBar" | "widgetIcon" | "reaction" | "ownReaction" | "selected" | "activeMembers" | "messageHighlight" | "readMarker" | "accent" | "brand" | "critical" | "activityDot" | "notificationBadge" | "highlightBadge" | "button" | "buttonText" | "infoIcon" | "onlineIcon" | "awayIcon" | "secondaryIcon" | "verifiedIcon" | "untrustedIcon" | "infoBadge" | "infoText" | "successBadge" | "successText" | "criticalBadge" | "criticalText", string>;
  }
  export function presentation(): Presentation;
  /** Format epoch milliseconds using the device clock. date is ISO; dayLabel uses the application language and deployment's relative date preference. */
  export function formatTimestamp(millis: number, timezone?: string): {clock: string; date: string; dayLabel: string} | null;
  export function setDeviceTheme(theme: Presentation["theme"]): Promise<void>;
  /** Override the room list preview setting on this device. */
  export function setRoomListMessagePreviews(show: boolean): Promise<void>;
  export function setRoomListSort(order: RoomListSort): Promise<void>;
  /** Set the IRC sender width in pixels (20–600) for the open room; pass "" for the device default. Omit width to reset. */
  export function setIrcDisplayNameWidth(roomId: string, width?: number): Promise<void>;
  export interface RoomAccess {
    /** replaced requires a joined successor with a matching creation predecessor. */
    tombstone: {replacementRoom: string | null; replaced: boolean} | null;
    /** Current power to send m.room.tombstone. */
    canUpgrade: boolean;
    elementCall: boolean | null; canChangeElementCall: boolean;
    join: string; history: string; guests: boolean; encrypted: boolean | null; knockSupported: boolean;
    canEditTopic: boolean; canEditAvatar: boolean; canEditCanonicalAlias: boolean;
    stateEncrypted: boolean;
    /** Upgrade target if the current user can upgrade this older room for the join rule. */
    knockUpgrade: string | null; restrictedUpgrade: string | null;
    restrictedSupported: boolean; allowedSpaces: string[]; canJoinRule: boolean; canHistory: boolean; canGuests: boolean; canEnableEncryption: boolean;
    encryptionForceDisabled: boolean;
  }
  export interface Room { id: string; name: string; space: boolean; children: string[]; avatar: MediaRef | null; topic: string; direct: boolean; dmPartner: string | null; canRedactOwn: boolean; canRedactOthers: boolean;
    leaveVersion: string | null;
    sectionTags: string[];
    spacePeople: {enabled: boolean; inherited: boolean; dmPartners: string[]} | null;
    access: RoomAccess;
    canonicalAlias: string | null;
    /** Alternative addresses published in m.room.canonical_alias. */
    altAliases: string[];
    formattedTopic: string | null;
    activeMemberCount: number;
    /** Cached room display name of the single DM partner in a chat with at most two active members. */
    dmPartnerName: string | null;
    /** Presence of the other joined person in a DM, when enabled for the homeserver. */
    dmPresence: "online" | "unavailable" | "offline" | "busy" | null;
    /** Joined space where this user can change its avatar, name, topic or join rule. */
    canOpenSpaceSettings: boolean;
    /** Permission to add reactions. Removing your own uses canRedactOwn. */
    canReact: boolean;
    /** Room power levels permit sending a poll response. */
    canVote: boolean;
    /** Room is active and power level permits m.room.encrypted in encrypted rooms, m.room.message elsewhere. */
    canSendMessages: boolean;
    /** Sender meets notifications.room. Rust checks the server again before queuing a room mention. */
    canNotifyRoom: boolean;
    /** Display name for the preview prefix, including own emotes. Null for ordinary own messages. */
    previewSender: string | null;
    previewEmote: boolean;
    /** A newer reaction to a cached message. A null sender means you reacted. */
    previewReaction: {sender: string | null; key: string; message: string} | null;
    canManageChildren: boolean; canInvite: boolean; canInviteByEmail: boolean; childLinks: Record<string, { eventId: string; suggested: boolean; order: string | null }>;
    unread: number; notificationCount: number; mentions: number; markedUnread: boolean; favourite: boolean; lowPriority: boolean; muted: boolean; timestamp: number; preview: string; pinnedEvents: string[]; canPin: boolean; callRoom: boolean }
  export interface Member { id: string; name: string; avatar: MediaRef | null }
  /** Render Matrix HTML with unrevealed spoiler spans masked. Keys belong to this version of the HTML. */
  export function messageSpoilers(html: string, revealed: string[]): {html: string; text: string; controls: {key: string; reason: string; visible: boolean}[]};
  export function messageMentionImages(visibleHtml: string, showAvatars?: boolean): {html: string; assets: string[]};
  export interface Row { id: string; sender: string; name: string; avatar: MediaRef | null; image: MediaRef | null; largeImage: MediaRef | null; animatedImage: MediaRef | null; dimensions: [number, number] | null; timestamp: number | null; body: string; formattedBody: string | null; emojiOnly: boolean; emote: boolean; status: string;
    externalUrl: string | null;
    divider: "date" | "read" | null; stateEventType: string | null; sticker: boolean;
    encryptionChange: "enabled" | "changed" | "unsupported" | null;
    pinChange: {kind: "pinned" | "unpinned"; eventId: string} | {kind: "changed"} | null;
    thirdPartyInvite: {revoked: boolean; name: string | null} | null;
    widgetChange: {kind: "added" | "modified" | "removed"; name: string} | {kind: "layout"} | null;
    /** Matrix ID addressed by an in-room verification request. These requests cannot be forwarded. */
    verificationRecipient: string | null;
    selfJoin: boolean;
    /** The affected member can differ from the sender, for example on an invitation. */
    membership: {kind: "join" | "invite" | "leave" | "kick" | "ban" | "unban" | "reject" | "revoke" | "other";
      target: string; name: string | null; reason: string | null} | null;
    /** The receiving user's push rules marked this message for highlighting. */
    highlighted: boolean;
    hiddenByPolicy: boolean;
    hasPreviewLinks: boolean;
    location: [number, number] | null;
    eventId: string | null; attachment: {name: string; audio:boolean; video:boolean; voice:boolean; durationMs:number|null;
      /** 39 normalized voice amplitude samples in [0, 1], or empty when absent. */
      waveform: number[]} | null;
    edited: boolean; editedAt: number | null; editable: boolean; own: boolean; message: boolean; replyTo: string | null; threadRoot: string | null; relatedEvent: string | null; reactions: Record<string, number>; ownReactions: string[]; failedReactionCount: number;
    /** Editor text with recovered member links, or null to use body. */
    editBody: string | null;
    /** UTF-16 starts in editBody ?? body for unambiguous room mentions. */
    roomMentions: number[];
    /** In SDK order, with distinct visible Matrix IDs for each key. */
    reactionGroups: {key: string; shortcode: string | null; senders: string[]}[];
    /** A thread root can have a count even when its latest reply is unavailable or hidden. */
    threadSummary: {count: number; latest: {sender: string; name: string | null; avatar: string | null; body: string} | null} | null;
    poll: {ended: boolean; maxSelections: number; total: number | null; voteCount: number | null; answers: {id: string; text: string; selected: boolean; votes: number | null}[]} | null;
    /** Read-only results at a focused poll end. relatedEvent identifies the start. */
    pollEnd?: NonNullable<Row["poll"]>;
    /** Matrix IDs with a receipt at this event, excluding the sender and the current user. */
    readBy: string[];
    /** Newest first, including the sender's implicit receipt. Excludes the current user. */
    readReceipts: {userId: string; timestamp: number | null}[] }
  /** Asset name for gpui-kit image(), or null until loaded. Updates the view when ready. */
  export function thumbnail(ref: MediaRef, avatarSize?: number): string | null;
  /** Save the original attachment or sticker through a native dialog. False if cancelled. */
  export function downloadAttachment(roomId: string, eventId: string): Promise<boolean>;
  /** Open a visible image attachment in the app's image viewer. */
  export function openImage(roomId: string, eventId: string, threadRoot?: string): void;
  /** Show the open group room's current picture in the app-owned image viewer. */
  export function openRoomAvatar(roomId: string): void;
  /** Show the current profile's picture in the app-owned image viewer. */
  export function openProfileAvatar(userId: string): void;
  /** Consume a viewer's request to open this timeline's message menu. Returns its current row ID, or null. */
  export function takeMessageMenuRequest(roomId: string, threadRoot?: string): string | null;
  export interface AudioPlayback { event:string; status:"loading"|"playing"|"paused"|"failed"; decoding:boolean; error:string|null; positionMs:number; durationMs:number|null }
  export function audioPlayback(): AudioPlayback | null;
  /** Includes a voice message paused earlier on this device. */
  export function audioPlayback(roomId: string, eventId: string): AudioPlayback | null;
  /** Seek audio or a voice message in the open room. Idle and paused audio stay paused.
   * Voice positions are saved on this device until playback finishes. */
  export function seekAudio(roomId: string, eventId: string, positionMs: number): void;
  /** Percentage slider for audio and voice messages. Pass null for percent while loading or if duration is unknown.
   * In public history set preview: true and pass message.audio.id as audioId, plus durationMs.
   * Release rechecks the recording and access. */
  export const AudioSeekBar: { new: (id: string, props: {roomId: string; eventId: string; label?: string; percent: number | null; accent?: string; track?: string; preview?: boolean; audioId?: string; durationMs?: number | null}) => import("gpui-kit").NativeElement };
  /** Play, pause or resume this audio message. Toggling while loading cancels. */
  export function toggleAudio(roomId: string, eventId: string): void;
  export function playVideo(roomId: string, eventId: string): Promise<void>;
  /** Draw muted inline frames when autoplay and media visibility permit them.
   * Children supply the poster. maxWidth and maxHeight can reduce the default size in pixels.
   * Set preview for the current unjoined room. Rust resolves its source from the current preview snapshot.
   * Hidden or removed components release their decoder. */
  export const VideoPreview: { new: (id: string, props: {roomId: string; eventId: string; large?: boolean; preview?: boolean; maxWidth?: number; maxHeight?: number}) => import("gpui-kit").NativeElement };
  /** Open the app's microphone recorder. The user reviews and attaches the recording to this composer. */
  export function openVoiceRecorder(roomId: string, threadRoot?: string): void;
  export function openLocationShare(roomId: string, threadRoot?: string): void;
  /** Send a static WGS84 map pin in a room or thread. Does not request the device's location. */
  export function shareLocationPin(roomId: string, latitude: number, longitude: number, description: string, threadRoot?: string): Promise<void>;
  export function avatarFallback(matrixId: string, name: string): { initial: string; background: string; foreground: string };
  /** Joined rooms and spaces. A space's children are Matrix room IDs. */
  export function rooms(): Room[];
  /** Joined rooms with failed sends on this device. Rust restores parked sends and observes retries/cancellation. */
  export function failedSendRooms(): string[];
  export interface RoomListSection { tag: string; name: string; spaceId: string | null }
  /** Effective sections, including Favourites, Chats, and Low priority. */
  export function roomListSections(): RoomListSection[];
  /** Create a heading and return its tag. Heading edits sync unless presentation().deviceCustomSections is true. */
  export function createRoomListSection(name: string, spaceId: string): Promise<string>;
  export function renameRoomListSection(tag: string, name: string): Promise<void>;
  /** Remove a custom heading without leaving its rooms. */
  export function removeRoomListSection(tag: string): Promise<void>;
  /** Move a custom section or Chats to the position of another unpinned section. */
  export function reorderRoomListSection(sourceTag: string, targetTag: string): Promise<void>;
  /** Move a joined room or invitation to a section, or back to "chats". Preserves unrelated account tags. */
  export function moveRoomToSection(roomId: string, tag: string): Promise<void>;
  export type RoomListPage = "rooms" | "directory" | "startChat" | "createRoom" | "createSpace" | {invitation: string} | {spacePreferences: string}
    | {spaceContents: string} | {inviteTo: string} | {createRoomIn: string} | {createSpaceIn: string}
    | {createPublicRoom: {name: string; request: string}}
    | {linkedRoom: {room: string; event: string | null; via: string[]}};
  export function roomListPage(): RoomListPage;
  /** Navigation runs in request order, including after selectSpace().
   * startChat and createRoom keep the current conversation open until a chat is selected.
   * spacePreferences opens the named joined space without changing the selected group or chat.
   * spaceContents lists the named joined space's children and its permitted management actions.
   * inviteTo opens an invitation form for a joined room or space without selecting it.
   * createRoomIn opens room creation for a joined space where the user can manage children.
   * createPublicRoom seeds the standalone form with a proposed name. The form stays private
   * when public rooms are disabled. The user must confirm creation. roomListPage() returns
   * a new request ID on each opening, even for the same name.
   * createSpaceIn opens subspace creation for that space.
   */
  export function showRoomListPage(page: Exclude<RoomListPage, {linkedRoom: unknown}> | {createPublicRoom: {name: string}}): void;
  export function connection(): "" | "syncing" | "online" | "offline" | "blocked";
  export function sidebar(): { roomsReady: boolean; spaceSelectionRevision: number; chatDialogOpen: boolean; home: boolean; allRoomsInHome: boolean; accountAllRoomsInHome: boolean; allRoomsInHomeDeviceOverride: boolean; allRoomsInHomeInherited: boolean; orphans: boolean; videoRooms: boolean; videoRoomsAvailable: boolean; guestCalls: boolean; sectionsAnnouncementSeen: boolean };
  /** Acknowledge the room-list introduction for this account, without changing its sections. */
  export function dismissSectionsAnnouncement(): Promise<void>;
  export function setAllRoomsInHome(enabled?: boolean): Promise<void>;
  export interface OtherRoom {
    id: string; name: string; space: boolean; direct: boolean; avatar: MediaRef | null;
    membership: "invited" | "left" | "knocked";
    leaveVersion: string | null;
    favourite: boolean; lowPriority: boolean; sectionTags: string[];
  }
  /** Refresh the account tags omitted from invitation sync. Updates otherRooms(). */
  export function refreshInvitationTags(id: string): Promise<void>;
  export interface DirectoryRoom { id: string; name: string | null; alias: string | null; topic: string | null; avatar: MediaRef | null; members: number; joinRule: string; roomType: string | null; worldReadable: boolean }
  export function otherRooms(): OtherRoom[];
  /** Rejects public creation when presentation().allowPublicRooms is false.
   * An omitted or empty topic leaves the room without an m.room.topic event. */
  export function createRoom(name: string, listedPublicRoom: boolean, encrypted: boolean, topic?: string): Promise<string>;
  export function roomCreationPolicy(): Record<"public" | "private" | "direct", {enabled: boolean; locked: boolean}> & {
    /** Whether discovery expects encryption in existing private rooms. */
    expectsPrivateEncryption: boolean;
  };
  /** Rejects public creation when presentation().allowPublicSpaces is false.
   * With parentSpace, checks child-management permission before creating. Private subspaces
   * allow parent members by default; pass membersCanJoin=false for invitation-only access.
   * Call setSpaceChild() separately to link the returned space. */
  export function createSpace(name: string, publicSpace: boolean, aliasLocalpart: string, topic: string, parentSpace?: string, membersCanJoin?: boolean): Promise<string>;
  /** Pass the reviewed childLinks entry's eventId, or "" to require an unlinked child. */
  export function setSpaceChild(spaceId: string, childId: string, suggested: boolean, order: string, expectedEventId?: string): Promise<void>;
  /** Include DMs with members of this space and its subspaces. Omit enabled to reset. */
  export function setSpacePeople(spaceId: string, enabled?: boolean): Promise<void>;
  /** Pass the reviewed childLinks entry's eventId to reject replacement links. */
  export function removeSpaceChild(spaceId: string, childId: string, expectedEventId?: string): Promise<void>;
  /** Third-party network instances advertised by this homeserver. An empty instance ID searches Matrix. */
  export function directoryNetworks(): Promise<{ id: string; name: string }[]>;
  export function directoryServers(): { home: string; selected: string; configured: string[]; personal: string[] };
  export function selectDirectoryServer(server: string): Promise<void>;
  /** Adding a personal directory checks it through the homeserver first. */
  export function editDirectoryServer(server: string, add: boolean): Promise<void>;
  /** Omit kind for all room types. A filtered page can be empty and still have a next token. */
  export function searchRooms(query: string, next: string, instanceId?: string, server?: string, kind?: "room" | "space"): Promise<{ rooms: DirectoryRoom[]; next: string | null }>;
  export function joinRoom(idOrAlias: string, viaServer?: string): Promise<string>;
  /** Open a matrix: or matrix.to link. Rooms outside your membership prompt before joining. */
  export function openMatrixLink(link: string): Promise<void>;
  export function joinLinkedRoom(roomId: string): Promise<void>;
  /** Read metadata for the current linked-room confirmation without joining. */
  export function previewLinkedRoom(roomId: string): Promise<{
    id: string; name: string | null; topic: string | null; alias: string | null;
    members: number; avatar: string | null; worldReadable: boolean | null; joinRule: string | null;
  }>;
  export interface LinkedRoomPreviewPage {
    /** formattedBody is sanitized HTML with spoilers concealed, reply fallbacks and inline images removed.
     * image identifies an image attachment for thumbnail(); it contains no MXC URL or encryption descriptor. */
    messages: {eventId: string; sender: string; timestamp: number; body: string; formattedBody: string | null;
      version: string; spoilers: {key: string; reason: string; visible: boolean}[];
      image: {id: string; animatedId: string | null; dimensions: [number, number] | null} | null;
      file: {id: string; name: string; mimeType: string | null; size: number | null} | null;
      audio: {id: string; name: string; voice: boolean; durationMs: number | null;
        /** 39 normalized voice amplitude samples in [0, 1], or empty when absent. */
        waveform: number[]} | null;
      video: {id: string; name: string; durationMs: number | null; dimensions: [number, number] | null;
        thumbnail: {id: string; dimensions: [number, number] | null} | null} | null}[];
    next: string | null;
  }
  /** Read text previews without joining. Pass next as before to load an older page. */
  export function previewLinkedRoomMessages(roomId: string, before?: string): Promise<LinkedRoomPreviewPage>;
  /** Read the currently linked message and nearby text without joining. Validates both link IDs. */
  export function previewLinkedRoomEvent(roomId: string, eventId: string): Promise<LinkedRoomPreviewPage & {focus: string}>;
  /** Fetch a message with only the requested spoiler keys revealed. Rejects a changed message version or room link.
   * Default pages and live snapshots remain concealed. Discard revealed text when version changes. */
  export function previewLinkedRoomSpoilers(roomId: string, eventId: string, version: string, revealed: string[]): Promise<LinkedRoomPreviewPage["messages"][number]>;
  /** Open the app-owned image viewer for a readable image in the current room preview, without joining. */
  export function openPreviewImage(roomId: string, eventId: string): Promise<void>;
  /** Save the original preview image through the native Save dialog. Returns false on cancel.
   * Paths and media sources stay app-owned; the room, session and source must still match after choosing a file. */
  export function downloadPreviewImage(roomId: string, eventId: string): Promise<boolean>;
  /** Save a file attachment from the current preview through the native Save dialog.
   * Returns false on cancel. Rechecks access and source after file selection; no path or source URL reaches mods. */
  export function downloadPreviewFile(roomId: string, eventId: string): Promise<boolean>;
  /** Save the original audio attachment through the native Save dialog without changing playback.
   * Returns false on cancel. Rechecks access, source, route and session after file selection. */
  export function downloadPreviewAudio(roomId: string, eventId: string): Promise<boolean>;
  /** Save the original preview video through the native Save dialog without changing playback.
   * Returns false on cancel. Rechecks access, source, route and session after file selection. */
  export function downloadPreviewVideo(roomId: string, eventId: string): Promise<boolean>;
  /** Refetch and play video from the current public preview in the native player.
   * Rust owns playback across mod reloads; preview closure, replacement and redaction stop it.
   * Resolves when the player closes. */
  export function playPreviewVideo(roomId: string, eventId: string): Promise<void>;
  /** Check message.audio.id against the current preview, media visibility and moderation rules. */
  export function previewAudioAvailable(roomId: string, eventId: string, audioId: string): boolean;
  /** Refetch and toggle audio or a voice message in the current preview. Playback survives mod reloads.
   * Pass message.audio.id from the rendered row. Required after the recording changes.
   * Closing the preview, losing access, redacting or replacing the recording stops playback. */
  export function togglePreviewAudio(roomId: string, eventId: string, audioId?: string): Promise<void>;
  /** Includes a paused position saved on this device for the same accessible voice recording. */
  export function previewAudioPlayback(roomId: string, eventId: string): AudioPlayback | null;
  /** Seek a visible audio attachment or voice message in public history without joining.
   * Idle and paused messages stay paused. Playing messages continue at the new position.
   * Pass message.audio.id from the rendered row. Required after the recording changes.
   * Rust rechecks the event and rejects stale requests. Voice positions stay on this device. */
  export function seekPreviewAudio(roomId: string, eventId: string, positionMs: number, audioId?: string): Promise<void>;
  /** Latest page polled by Rust every five seconds while online and a preview is open.
   * History contains refreshed previously read pages after streamed edits/redactions.
   * Null until the first response or after closing/changing the link. Revision changes with data or errors. */
  export function linkedRoomPreviewUpdate(): {revision: number; page: LinkedRoomPreviewPage | null; error: string | null; history: LinkedRoomPreviewPage["messages"]} | null;
  export function knockRoom(idOrAlias: string, reason: string, viaServer?: string): Promise<void>;
  /** Pass the original summary's non-null leaveVersion across a confirmation or async work.
   * Without it, Rust captures the visible membership when called. */
  export function leaveRoom(id: string): Promise<void>;
  export function leaveRoom(id: string, leaveVersion: string): Promise<void>;
  export function forgetRoom(id: string): Promise<void>;
  export function setFavourite(id: string, favourite: boolean): Promise<void>;
  export function setLowPriority(id: string, lowPriority: boolean): Promise<void>;
  export type RoomNotificationMode = "default" | "all" | "mentions" | "mute";
  /** Current account push rules for this room, or null before the first sync. */
  export function roomNotificationMode(id: string): RoomNotificationMode | "custom" | null;
  /** Signed-in accounts can change a joined room or pending invitation without opening it. */
  export function setRoomNotificationMode(id: string, mode: RoomNotificationMode): Promise<RoomNotificationMode>;
  export function markUnread(id: string, unread: boolean): Promise<void>;
  /** Send a public or private receipt for a displayed event. The fully-read marker advances separately. */
  export function readThrough(roomId: string, eventId: string, threadRoot?: string): Promise<void>;
  export function readMarkerRow(): string | null;
  export function advanceReadMarker(roomId: string, eventId: string): Promise<void>;
  export function selectedRoom(): string;
  /** Current room encryption, or null until known. */
  export function selectedRoomEncrypted(): boolean | null;
  /** Current room and thread posting permission, or null until the room is available. */
  export function selectedRoomCanSendMessages(): boolean | null;
  /** Null for an active room. A redacted upgrade may have no destination. */
  export function selectedRoomTombstone(): RoomAccess["tombstone"];
  /** Follow the displayed upgrade, joining the replacement if necessary. */
  export function openReplacementRoom(roomId: string, replacementRoom: string): Promise<void>;
  /** Identity and device trust for the selected DM. Independent of message encryption. */
  export function selectedDmTrust(): "verified" | "untrusted" | null;
  /** Show Home. The selected room becomes empty; its draft remains saved. */
  export function openHome(): void;
  /** Device-local text for the selected room. Null until its SDK draft has loaded. */
  export function composerDraft(): string | null;
  export function draftRoomMentions(threadRoot?: string | null): number[];
  export function setComposerDraft(roomId: string, text: string, threadRoot?: string | null, roomMentions?: number[]): void;
  export function messageEditDraft(threadRoot?: string): {eventId: string; text: string; rowId: string | null; roomMentions: number[]} | null;
  export function setMessageEditDraft(roomId: string, eventId: string, text: string | null, threadRoot?: string | null, roomMentions?: number[]): void;
  export function moveMessageEdit(roomId: string, direction: "previous" | "next", fromEvent: string | null, threadRoot?: string): "edit" | "composer" | null;
  export function takeMessageEditFocus(roomId: string, eventId: string, threadRoot?: string): boolean;
  /** Remember the room editor's UTF-16 selection on blur. Ignored if its draft has changed. */
  export function rememberComposerSelection(roomId: string, draft: string, start: number, end: number): void;
  /** Replace the saved selection, or append at the end of the room draft. Does not send. */
  export function insertComposerText(roomId: string, text: string): void;
  /** Return keyboard focus to the visible room or thread composer, preserving its selection. */
  export function focusComposer(roomId: string, threadRoot?: string): void;
  /** A room editor restoring the draft consumes the caret after an insertion, once. */
  export function takeComposerCaret(roomId: string): number | null;
  /** Recall recently submitted text for this open room or thread. Moving past the newest entry restores the unsent draft. */
  /** Update the draft and return its text. Returns null when already at the end of the history. */
  export function recallComposerDraft(roomId: string, direction: "older" | "newer", threadRoot?: string): string | null;
  export function composerDraftError(): string;
  export function setTyping(roomId: string, typing: boolean): void;
  /** Other users typing in the selected room. Excludes ignored users. Empty when display is disabled. */
  export function typingUsers(): string[];
  export type RoomPanel = "info" | "people" | "pins" | "threads" | "files" | "extensions" | "timeline";
  /** Visible attachments in loaded room history, newest first. Guests get an empty list. */
  export function roomFiles(): {items: (Row & {eventId: string; attachment: NonNullable<Row["attachment"]>})[]; atStart: boolean};
  /** Whether a sender's media in this room should be previewed. Check before requesting a thumbnail. */
  export function mediaPreviewVisible(roomId: string, sender: string, eventId?: string): boolean;
  export function mediaPreviewOverride(eventId: string): boolean | null;
  /** Override one timeline message on this device. Omit visible to follow the room policy again. */
  export function setMediaPreview(roomId: string, rowId: string, visible?: boolean): Promise<void>;
  export function loadEarlierFiles(roomId: string): Promise<void>;
  export function roomPanel(): RoomPanel | null;
  export function hasRoomPanel(): boolean;
  export function hasWidgetPanel(): boolean;
  export function openWidgetEvent(): string | null;
  export function openRoomWidget(roomId: string, eventId: string): Promise<void>;
  export const RoomWidget: { new: (id: string, props: {roomId: string; eventId: string}) => import("gpui-kit").NativeElement };
  export function loadRoomWidget(roomId: string, eventId: string, inline?: boolean): Promise<void>;
  /** Loaded room widget that can run outside Chatrix after negotiation, or null. */
  export function widgetPopoutEvent(): string | null;
  /** Open the approved widget in the system browser without exposing its URL to the mod. */
  export function popoutRoomWidget(roomId: string, eventId: string): Promise<void>;
  /** Loaded widget event offering snapshots in the selected room, or null. */
  export function widgetScreenshotEvent(): string | null;
  /** Ask the widget for an image and stage it for review in the room composer. */
  export function takeWidgetScreenshot(roomId: string, eventId: string): Promise<void>;
  export function openIntegrationManager(roomId: string, widgetEventId?: string): void;
  export function openStickerPicker(roomId: string, threadRoot?: string | null): void;
  export function showRoomPanel(page: RoomPanel): void;
  export function closeRoomPanel(): void;
  /** Available rows among the first 100 IDs in Room.pinnedEvents. */
  export function pinnedMessages(): Row[];
  /** Fails if the room's pin list changed after confirmation was requested. */
  export function unpinAllMessages(roomId: string, expectedEventIds: string[]): Promise<void>;
  /** Oldest first. Spoilers stay concealed and hidden senders are omitted. */
  export function pinnedPreviews(): {eventId: string; threadRoot: string | null; body: string}[];
  /** Active room definitions, empty for guests, null when disabled. Reading them does not contact the widget. */
  export function roomWidgets(): {canEdit: boolean; canPublishLayout: boolean; maximised: string | null; pinned: string[]; pinnedWidths: number[]; pinnedHeight: number | null; defaultHeightPx: number; items: {id: string; eventId: string; type: string; avatar: string | null; name: string; origin: string; sender: string; canLoad: boolean; canRevokeLoad: boolean; canEditInManager: boolean}[]} | null;
  export function revokeRoomWidgetLoad(roomId: string, id: string, eventId: string): Promise<void>;
  export function maximiseRoomWidget(roomId: string, id: string): Promise<void>;
  export function setRoomWidgetPinned(roomId: string, id: string, pinned: boolean): Promise<void>;
  export function movePinnedRoomWidget(roomId: string, id: string, direction: "left"|"right"): Promise<void>;
  export function resizePinnedWidgetPair(roomId: string, leftId: string, rightId: string, leftFraction: number): Promise<void>;
  export function publishRoomWidgetLayout(roomId: string): Promise<void>;
  export function setPinnedWidgetHeight(roomId: string, pinnedId: string, percent: number): Promise<void>;
  export function removeRoomWidget(roomId: string, id: string, eventId: string): Promise<void>;
  /** Reveal a policy-hidden event on this device and keep the rule in effect for other messages. */
  export function revealPolicyMessage(roomId: string, eventId: string): Promise<void>;
  export interface ThreadSummary { root: string; sender: string; timestamp: number; body: string;
    latest: string | null; latestSender: string | null; count: number }
  export function roomThreads(): {items: ThreadSummary[]; mine: boolean; more: boolean; loading: boolean; error: string};
  export function setThreadListFilter(roomId: string, participatedOnly: boolean): Promise<void>;
  /** Rooms with unread threads, sorted by notification level then by most recent reply. */
  export type ThreadLevel = "activity" | "notification" | "highlight";
  export function threadActivity(): {room: string; level: ThreadLevel; roots: Record<string, ThreadLevel>; timestamp: number}[];
  export function loadMoreThreads(roomId: string): void;
  /** Open a thread, even before its first reply. The visible room panel receives focus-chat.
   * Requires a non-guest account. Guest panels can openSettings("signIn") instead. */
  export function openThread(roomId: string, rootEventId: string): Promise<void>;
  export function threadConversation(): { root: string; rows: Row[]; atStart: boolean; sendRevision: number; target: string | null; targetRevision: number; draft: string; draftError: string } | null;
  export function loadEarlierReplies(roomId: string, rootEventId: string): Promise<void>;
  /** Requires a non-guest account. */
  export function setMessagePinned(roomId: string, eventId: string, pinned: boolean): Promise<void>;
  /** A space ID, "home-space", "orphans-space", or the empty string for all rooms. */
  export function selectedSpace(): string;
  /** Enabled room groups and root spaces, in number-shortcut order.
   * Includes "" only when Home is disabled. selectSpace("") always opens all rooms. */
  export function spaceOrder(): string[];
  /** Paths whose expansion differs from the default: roots collapsed, nested spaces expanded. */
  export function spaceTreeOverrides(): string[][];
  export function setSpaceBranchExpanded(path: string[], expanded: boolean): Promise<void>;
  export function showRoomSwitcher(open: boolean): void;
  export function recentRoomSearches(): string[];
  /** Rooms visited on this account, newest first. Includes the current room if visited. */
  export function recentlyViewedRooms(): string[];
  /** Open a chat and focus its composer, or select a joined space's room list.
   * Signed-in users also record the ID in account recent searches. */
  export function selectRoomSearchResult(id: string): void;
  export function clearRecentRoomSearches(): Promise<void>;
  export function accountMenuOpen(): boolean;
  export function showAccountMenu(open: boolean): void;
  export function spaceRailExpanded(): boolean;
  export function expandSpaceRail(expanded: boolean): void;
  /** Open a joined room's timeline, including a space's diagnostic timeline.
   * The visible composer receives focus-chat. selectSpace() only changes the room-list group. */
  export function selectRoom(id: string): void;
  export function selectSpace(id: string): void;
  /** Role labels describe the selected room. Use the room's can* flags for permissions. */
  export interface RoomMember extends Member {
    role: "owner" | "admin" | "moderator" | null;
    /** Last synced presence, or null when disabled for this homeserver. */
    presence: Room["dmPresence"];
  }
  export function members(limit?: number): RoomMember[];
  /** Pending Matrix ID invitations in the selected room, separate from joined members. */
  export function invitedMembers(): Member[];
  /** Outstanding invitations not yet mapped to a Matrix user in the selected room. */
  export function thirdPartyInvites(): {eventId: string; name: string; sender: string; canRevoke: boolean}[];
  export function revokeThirdPartyInvite(roomId: string, eventId: string): Promise<void>;
  /** Signed-in account, or null before sign-in. Uses its Matrix ID until its name and avatar load. */
  export function myProfile(): (Member & {
    /** False for guests and until the homeserver allows account picture changes. */
    canChangeAvatar: boolean;
  }) | null;
  export interface Profile extends RoomMember { shared: string[]; ignored: boolean; own: boolean; timezone: string | null;
    /** Cross-signing identity status, independent of the room and individual device trust. */
    verification: "checking" | "unavailable" | "available" | "verified";
    /** Actions permitted against this person in the selected room. */
    moderation: ModerationAction[];
    /** False for existing members, pending invitations and banned users. */
    canInvite: boolean;
    /** Joined member's room power. A null level or maximum means infinite creator power. */
    power: { level: number | null; defaultLevel: number; maximum: number | null; editable: boolean;
      /** Minimum power to post in this room. Null in spaces and replaced rooms. */
      messageLevel: number | null } | null;
    /** A public or implicit read receipt for another user in the selected room. */
    hasReadReceipt: boolean;
    /** Live membership in the selected room. Null if neither joined nor invited. */
    roomMembership: "join" | "invite" | null }
  export function profile(): Profile | null;
  /** Pass an empty ID to close the profile. */
  export function openProfile(userId: string): Promise<void>;
  /** Highlight the open profile's latest read position in the selected room. */
  export function jumpToReadReceipt(userId: string, roomId: string): Promise<void>;
  /** Insert the open profile's Matrix mention at the room draft's saved caret. */
  export function mentionProfile(userId: string, roomId: string): Promise<void>;
  /** Change a joined member's power after checking the open profile and current server permissions. */
  export function setProfilePowerLevel(userId: string, roomId: string, previous: NonNullable<Profile["power"]>, level: number): Promise<void>;
  export function contacts(): Record<string, string>;
  export function contactLabel(userId: string): string | null;
  /** Other joined members cached across joined non-DM rooms, one per Matrix ID. Never fetches missing members. */
  export function cachedPeople(): Promise<Member[]>;
  /** Search the homeserver directory. A full Matrix ID also checks the public profile if missing. */
  export function searchPeople(query: string): Promise<Member[]>;
  /** Device-private; pass an empty label to remove without changing any room. */
  export function setContactLabel(userId: string, label: string): Promise<void>;
  /** Signed-in accounts only. With firstMessage, create a new chat and queue plain text.
   * Reject if a DM already exists. Omit firstMessage to open or create a chat. */
  export function startDM(userId: string, firstMessage?: string): Promise<void>;
  /** Create a private room with at least two distinct invitees and queue plain text. Signed-in accounts only. */
  export function startGroupChat(userIds: string[], firstMessage: string): Promise<void>;
  /** Send a Matrix verification request; SAS comparison and confirmation stay in the account screen. */
  export function verifyContact(userId: string): Promise<void>;
  /** Resolves after sending. If the profile is unknown the app asks before inviting, unless warnings are disabled. */
  export function invitePerson(userId: string, roomId: string): Promise<void>;
  /** Open the app-owned directory and address review. Only confirmation sends the invite. */
  export function reviewEmailInvite(address: string, roomId: string): Promise<void>;
  export type ModerationAction = "kick" | "withdraw" | "ban" | "unban";
  export function moderationActions(userId: string, roomId: string): Promise<ModerationAction[]>;
  export function moderatePerson(userId: string, roomId: string, action: ModerationAction, reason: string): Promise<void>;
  /** Count loaded live events for the open profile, excluding protected room state. */
  export function reviewRecentMessages(userId: string, roomId: string): Promise<{review: string; messages: number; system: number}>;
  /** Consume the review once. Default the user's choice of preserveSystem to true. */
  export function removeRecentMessages(userId: string, roomId: string, review: string, preserveSystem: boolean): Promise<number>;
  export function setIgnored(userId: string, ignored: boolean): Promise<void>;
  /** Row order stays stable during layout. Keep IDs rather than indices across updates. */
  export function timelineLength(): number;
  export function timelineIndex(id: string): number | null;
  export function timelineItem(index: number): Row | null;
  /** Transient effects for new messages in the active live room. */
  export function roomEffects(): ("confetti" | "fireworks" | "rainfall" | "snowfall" | "spaceinvaders" | "hearts")[];
  /** Report visible list indices for local scroll diagnostics. Ignored unless debug_scroll_panel is on. */
  export function reportTimelineViewport(first: number, last: number, atEnd: boolean): void;
  /** Loads preview metadata from the homeserver for links in this event when its room and device settings permit it. */
  export function linkPreviews(roomId: string, eventId: string, expanded: boolean, threadRoot?: string): { hidden: boolean; total: number; cards: { url: string; title: string; description: string; image: MediaRef | null }[] } | null;
  export function composerLinkPreview(roomId: string, threadRoot?: string): { url: string; title: string; description: string; image: MediaRef | null } | null;
  export function setLinkPreviewsHidden(roomId: string, eventId: string, hidden: boolean, threadRoot?: string): Promise<void>;
  export type SearchMessage = Pick<Row, "id" | "sender" | "name" | "avatar" | "body" | "timestamp" | "highlighted">;
  /** Neighbours include room settings and visible membership and profile changes. Bans omit the affected member. */
  export type RoomSearchMessage = SearchMessage & Pick<Row, "membership" | "stateEventType">;
  /** Matches in the selected room's loaded history, newest first, with one visible event on either side when available. */
  export function searchRoomHistory(query: string): { items: (RoomSearchMessage & { before: RoomSearchMessage | null; after: RoomSearchMessage | null })[]; atStart: boolean };
  /** Check every match and neighbour on each render. Pass editId so redacting either the edit or the original hides the preview. Open searches also follow live join, leave and profile settings. */
  export function canShowSearchMessage(roomId: string, sender: string, eventId: string, editId?: string | null): boolean;
  export type GlobalSearchMessage = RoomSearchMessage & {room: string; timestamp: number; editId: string | null};
  /** Whether this session indexes messages locally. Independent of current-room history filtering. */
  export function deviceSearchEnabled(): boolean;
  /** Neighbours can include membership, profile and room setting changes. Filter with canShowSearchMessage before display. Bans omit the affected member. Device searches require deviceSearchEnabled() and only use cached history. */
  export function searchMessages(query: string, next: string, source?: "server" | "device"): Promise<{ items: (GlobalSearchMessage & { before: GlobalSearchMessage | null; after: GlobalSearchMessage | null })[]; next: string | null }>;
  export function loadEarlierHistory(roomId: string): Promise<void>;
  /** Reveal an event in a joined room. Loads its surrounding history if needed. */
  export function openTimelineEvent(roomId: string, eventId: string): Promise<void>;
  /** Jump to m.fully_read or, if absent, the room receipt captured on entry. */
  export function openReadMarker(roomId: string): Promise<void>;
  /** Visible marker row index, estimated side of an unloaded marker, or null if unset. */
  export function readMarkerPosition(): number | "before" | "after" | null;
  export function dismissReadMarker(roomId: string, returnToEnd?: boolean): Promise<void>;
  export function timelineNavigation(): { target: string | null; viewportFraction: number; revision: number; generation: number; received: number; historical: boolean; atStart: boolean; atEnd: boolean };
  export function loadLaterHistory(roomId: string): Promise<void>;
  export function returnToLive(roomId: string): Promise<void>;
  export function roomSearchOpen(): boolean;
  /** Null when closed. Changes when the window asks the search input to take focus. */
  export function roomSearchRequest(): number | null;
  /** Read on a new request. Null means keep the existing query; "" clears it. */
  export function roomSearchInitialQuery(): string | null;
  /** Supplying a query dismisses the switcher and starts in the selected room. */
  export function showRoomSearch(open: boolean, initialQuery?: string): void;
  export function loadEarlier(roomId: string): void;
  /** true enables explicit user links. An array also requests room mentions at selected @room token starts (UTF-16). */
  export type MentionSelection = boolean | number[];
  /** Resolves after the SDK accepts the local echo, before server acknowledgement. */
  export function sendText(roomId: string, body: string, markdown?: boolean, threadRoot?: string | null, interpretCommands?: boolean, notifyMentions?: MentionSelection): Promise<void>;
  /** An explicit user mention for insertion into a text draft. Only notifies when sendText opts in. */
  export function mentionMarkup(userId: string): string;
  /** UTF-16 offsets of explicit user links outside code in the draft. */
  export function mentionSpans(text: string): {start:number, end:number, user:string}[];
  /** Eligible UTF-16 positions for offering completion. Never treat these as selected tokens. */
  export function roomMentionPositions(text: string): number[];
  /** UTF-16 ranges for visible Matrix IDs, aliases and permalinks in plain text. */
  export function plainMatrixLinks(text: string): {start:number, end:number, url:string}[];
  /** Local dictionary checks for drafts up to 64 KiB. Ranges use UTF-16 offsets. */
  export function checkSpelling(text: string): {start:number, end:number, word:string}[];
  export function spellingSuggestions(word: string): string[];
  /** Accept a word on this device. Does not edit or send the draft. */
  export function addSpellingWord(word: string): Promise<void>;
  /** Look up Unicode emoji by name or shortcode. Returns up to eight matches. */
  export function emojiSuggestions(query: string): {emoji:string, name:string, shortcode:string | null}[];
  /** Unicode emoji in picker order, grouped for browsing without a search. */
  export function emojiCatalog(): {name:string, choices:{emoji:string, name:string, shortcodes:string[]}[]}[];
  /** Up to 24 choices from the account's emoji history, most frequently used first. */
  export function frequentEmoji(): {emoji:string, name:string, shortcode:string | null}[];
  /** Count a deliberate picker selection. Removing a reaction does not count. */
  export function recordEmojiUse(emoji: string): void;
  /** Message actions take the stable timeline row ID, including for local echoes. */
  /** Message writes require a non-guest account, including replies, reactions, votes and reports. */
  export function replyTo(roomId: string, row: string, body: string, markdown?: boolean, notifyMentions?: MentionSelection): Promise<void>;
  /** Use the row ID from the originating room, thread or pinnedMessages(). */
  export function voteInPoll(roomId: string, row: string, answers: string[]): Promise<void>;
  export function endPoll(roomId: string, row: string): Promise<void>;
  export function createPoll(roomId: string, question: string, answers: string[], hidden: boolean, threadRoot?: string): Promise<void>;
  export function replyInThread(roomId: string, row: string, body: string, markdown?: boolean, notifyMentions?: MentionSelection): Promise<void>;
  /** Queue a standalone copy. Rust derives mentions from the current body or caption. */
  export function forwardMessage(roomId: string, row: string, destinationRoomId: string): Promise<void>;
  /** Show the replaceable Forward dialog for a visible room, thread or pin row. */
  export function openForward(roomId: string, row: string): void;
  export function closeForward(): void;
  export function forwardTarget(): {room: string; row: Row} | null;
  /** Pass the event ID from the editor to reject a row reused by a rebuilt timeline. */
  export function editText(roomId: string, row: string, body: string, markdown?: boolean, notifyMentions?: MentionSelection, expectedEventId?: string): Promise<void>;
  /** Use the row ID from the room, open thread or open pinned messages panel. */
  export function openMessageEdits(roomId: string, row: string): void;
  export function closeMessageEdits(): void;
  export function messageEditsTarget(): {room: string; row: string; eventId: string; canRemove: boolean; editedAt: number | null; revision: number} | null;
  export function removeMessageEdit(roomId: string, row: string, editEventId: string): Promise<void>;
  export function messageEdits(roomId: string, row: string, from?: string | null): Promise<{
    versions: {eventId: string; timestamp: number; original: boolean; body: string; formattedBody: string | null}[];
    next: string | null;
  }>;
  export function toggleReaction(roomId: string, row: string, key: string): Promise<boolean>;
  export function redactMessage(roomId: string, row: string, reason: string): Promise<void>;
  export function reportMessage(roomId: string, row: string, reason: string): Promise<void>;
  export function reportRoom(roomId: string, reason: string): Promise<void>;
  export function reportNotice(): string | null;
  export function messageLink(roomId: string, row: string): Promise<string>;
  /** Open the share dialog for a sent event in the active timeline. */
  export function openMessageShare(roomId: string, row: string): Promise<void>;
  /** Share the open room or a joined space without selecting it. Spaces share only their room link. */
  export function openRoomShare(roomId: string): Promise<void>;
  /** Share the Matrix ID of the open profile. No display name or private label is included. */
  export function openProfileShare(userId: string): void;
  export function openRoomExport(roomId: string): void;
  /** Pass a version ID from the open history in developer mode for read-only inspection. */
  export function openMessageSource(roomId: string, row: string, versionEventId?: string): Promise<void>;
  export function retryMessage(roomId: string, row: string): Promise<void>;
  export function retryReactions(roomId: string, row: string): Promise<void>;
  export function cancelMessage(roomId: string, row: string): Promise<void>;
  export interface AttachmentDraft { id: MediaRef; name: string; type: string; size: number }
  /** Opens a native chooser. Resolves to the draft ID, or null on cancel. */
  export function chooseAttachment(roomId: string, threadRoot?: string): Promise<MediaRef | null>;
  export function attachment(roomId: string, threadRoot?: string): AttachmentDraft | null;
  export function discardAttachment(roomId: string, id: MediaRef, threadRoot?: string): void;
  export function sendAttachment(roomId: string, id: MediaRef, caption: string, notifyMentions?: MentionSelection, threadRoot?: string): Promise<void>;
  /** Open app-owned settings. linkDevice starts QR linking when supported.
   * Guests confirm before leaving their session. If registration is disabled, register offers sign-in. */
  /** "avatar" opens the app-owned file chooser and account picture preview. Requires a non-guest account. */
  /** Hidden "labs" or "mjolnir" tabs fall back to Account. */
  export function openSettings(page?: "account" | "avatar" | "security" | "sessions" | "labs" | "mjolnir" | "linkDevice" | "feedback" | "manageAccount" | "signIn" | "register"): void;
  /** True while the current Matrix session is a guest account. */
  export function isGuest(): boolean;
  /** Conditional account-menu actions offered by the deployment and account provider. */
  export function accountMenuActions(): { feedback: boolean; manageAccount: boolean; registration: boolean };
  export function openRoomSettings(roomId: string, tab?: "general" | "avatar" | "topic" | "security" | "notifications" | "bridges" | "polls" | "advanced" | "leave" | "developer"): void;
  export function roomLink(roomId: string): Promise<string>;
  export function threadLink(roomId: string, rootEventId: string): Promise<string>;
}

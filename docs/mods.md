# Replace the room list

Start Chatrix once to install the mod sources. Leave it open and signed in while making these changes.

```sh
home=${CHATRIX_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/chatrix}
cp -R "$home/shipped/mods/rooms" "$home/mods/my-rooms"
```

Edit `mods/my-rooms/main.js` in that directory. For a quick visual check, change `"All rooms"` to `"My rooms"`. To change the order, sort the `visible` array before rendering it:

```js
visible.sort((a, b) => b.name.localeCompare(a.name));
```

In `$home/layout.json`, find the block with `"id": "rooms"`. Change only its `content`:

```json
{"mod": "my-rooms"}
```

Save the layout. With **All** selected, the panel now says **My rooms**. Click a room in your replacement: the header, timeline, composer and member list follow it. Further edits to `main.js` reload on save. A syntax error in a running mod keeps the last working view and prints the error in Chatrix's terminal; fix the file and save again. Switch `content.mod` back to `rooms` to undo the replacement.

The window sends `previous-room` and `next-room` actions to the root element of the `rooms` block for Alt+Up and Alt+Down. Adding Shift sends `previous-unread-room` or `next-unread-room`. Handle them with `.on_action(name, handler)` and select from the rows in your mod's current order. The shortcut works while the composer has focus.

F6 moves focus through the active space, the room-search button, a room row and the message field. Shift+F6 reverses the order. The window sends `focus-active-space` to the `spaces` block, `focus-room-search` and `focus-room-row` to `rooms`, and `focus-chat` to `composer` or to `timeline` on Home. Add each handler to the rendered root only when its target exists. In the room list, wrap the search control in a `div().key_context("ChatrixRoomListSearch")` so F6 continues from search. Focus the selected room if it is in the list, otherwise the first room shown. Moving focus leaves the open chat unchanged.

After cancelling an inline reply or edit, call `focusComposer(roomId)` to return typing to the room draft. The visible composer receives `focus-chat` while that room is open. Focus the existing editor so it keeps its selection. A thread panel should focus its own reply field after cancelling a thread edit.

## Layout files

The app watches `layout.json`. You can keep named copies beside it and copy one over `layout.json` to activate it. Rows lay out their `children` horizontally; columns lay them out vertically. A `block` has an `id` and a `content.mod` name. IDs identify panel instances, so use a different ID for each block. A size of `{"px": 220}` fixes that dimension. `{"weight": 1}` shares the remaining space. The default members block has `"when":"roomDetails"`: it takes space only while a room panel is open. Remove `when` to keep members visible, or remove the block to omit the panel.

Personal mods live under `mods/<name>/`. The host looks there before `shipped/mods/<name>/`. Startup refreshes the shipped files and API declarations. Personal mods and `layout.json` survive updates. To restore the default layout, copy `shipped/layout.json` over `layout.json`.

Use `"when":"room"` to hide a block on the welcome screen. The default layout uses this on the header and composer. Its timeline mod renders Home when `selectedRoom()` is empty.

A horizontal panel with a fixed pixel width can set `"resize":{"min":200,"max":372}`. Drag its right edge to resize. Double-click the edge to collapse the panel and click the collapsed handle to restore its width. Chatrix saves the width and collapsed state with this device's room selection. At 768 px or narrower, the room list collapses automatically. Select a space or click the handle to open it; selecting a room closes it again. Widening the window restores the manual setting.

A resizable `"when":"roomDetails"` panel has its handle on the left. It starts at 320 px in the default layout and can grow to half its parent row, which contains the chat and details. Its configured minimum still applies in narrow windows. Closing details and restarting Chatrix both preserve the width.

## The mod API

A mod exports a `View` from `main.js`, imports elements from `gpui-kit` or `gpui-base`, and imports Matrix data and actions from `chatrix`. A render reads the current window state. Rust refreshes mounted panels as sync, timeline updates, or selection changes arrive.

| Exports | What a chat mod can do |
|---|---|
| `rooms()`, `selectedSpace()`, `selectSpace(id)`, `sidebar()` | Read joined rooms and spaces, their child rooms and the account's sidebar choices. A room summary includes its `canonicalAlias`, its history and encryption settings in `access`, and the member's `access.canEditTopic` permission. An empty ID selects **All**. `home-space` selects Home, `orphans-space` selects rooms outside a space, and `video-rooms-space` selects call rooms when the group is enabled. |
| `spaceOrder()` | Enabled room groups and root spaces, in the order used by the rail's Ctrl+1 through Ctrl+9 shortcuts (Cmd on macOS). Use a space's `children` to find its nested spaces. |
| `spaceTreeOverrides()`, `setSpaceBranchExpanded(path, expanded)` | Each path is an array of space IDs from the root to the branch. Roots start collapsed; nested branches start expanded. The getter returns paths where this device has chosen the opposite. Expanding a branch opens the rail. |
| `setAllRoomsInHome(enabled?)` | Include space children in Home for this account. Omit the argument to inherit the deployment default. Read the effective choice from `sidebar().allRoomsInHome`. |
| `setDeviceTheme(theme)` | Use `"system"` to follow the OS and keep the last explicit theme. A built-in theme or `"custom-" + name` selects that theme and turns off system matching. `presentation().customThemes` lists available names. |
| `setSpacePeople(spaceId, enabled?)` | Show or hide DMs with members of a space and its subspaces. Omit `enabled` to reset the account's choice for this space. Each space's `spacePeople` gives its effective choice and its own joined or invited DM partners. The selected space's choice applies to the whole tree. Explicit child rooms remain visible. |
| `accountMenuOpen()`, `showAccountMenu(open)` | Read or change the window's account menu. The pointer and keyboard shortcut use the same state. |
| `spaceRailExpanded()`, `expandSpaceRail(expanded)` | Read or change the expanded spaces rail. A layout size such as `{"px":68,"expandedRailPx":182}` chooses widths for both states. The rail starts collapsed on launch. |
| `showRoomSwitcher(open)` | Open or dismiss the keyboard room picker. The window loads `mods/switcher` if installed, otherwise the shipped `switcher` mod. Selecting a room closes the picker. |
| `recentRoomSearches()`, `selectRoomSearchResult(id)`, `clearRecentRoomSearches()` | The picker remembers up to ten distinct room IDs on the account, newest first. Selecting a search result opens it and moves it to the front. Clearing the list keeps the rooms and their drafts. |
| `recentlyViewedRooms()` | Up to twenty room IDs in the account's viewing history, newest first. The shipped picker omits the current room and rooms the account has left. Opening one uses `selectRoom(id)` and leaves search history alone. |
| `selectedRoom()`, `selectRoom(id)`, `openHome()` | Read or change the selected room in this window. Opening Home clears the selection and keeps the room's draft. |
| `roomListPage()`, `showRoomListPage(page)` | Open the rooms, directory or create-space page, or pass `{invitation: roomId}` for one invitation. Activating an invitation banner opens that page in the current room-list mod. |
| `roomCreationPolicy()` | Read the encryption default (`enabled`) and whether the server requires that choice (`locked`) for `private`, `public` and `direct` chats. `createRoom(name, public, encrypted)` rejects a choice that conflicts with the server requirement. |
| `Room.topic`, `Room.formattedTopic` | Room summaries include the plain topic and, when available, sanitized Matrix HTML for `TextView.html`. Use the plain text in an editor. |
| `setRoomListMessagePreviews(show)` | Set this device's message preview preference. Read the effective value from `presentation().messagePreviews`. Reset the override in Preferences. |
| `setRoomListSort(order)` | Set `Recency`, `Unread` or `Alphabetic` on this device. Read the choice from `presentation().roomListSort`. Room summaries include `muted` for sorting quiet rooms. |
| `presentation().showSections` | Whether to group the room list. The shipped mod uses each room's `favourite` and `lowPriority` flags and sorts within each section. With grouping off it offers those tags as filters. |
| `roomListSections()` | Read section tags and names in account order, including Chats. Match custom tags against `room.sectionTags`. A custom section's `spaceId` identifies where its heading appears when empty. Built-in sections have a null `spaceId`. |
| `createRoomListSection(name, spaceId)` | Create an empty section before Chats and return its tag. Use `selectedSpace()` for the space ID. The section follows the account to Element. |
| `renameRoomListSection(tag, name)` / `removeRoomListSection(tag)` | Rename or remove a custom section. Renaming keeps its tag, order and rooms. Removing its heading leaves the rooms joined. |
| `moveRoomToSection(roomId, tag)` | Move a joined room to a tag from `roomListSections()`. Use `chats` to clear its section tags. Other tags keep their order and the open chat keeps its draft. |
| `reorderRoomListSection(sourceTag, targetTag)` | Move a custom section or Chats to the target section's previous index. Favourites and Low priority stay pinned. |
| `hasRoomPanel()`, `roomPanel()`, `showRoomPanel(page)`, `closeRoomPanel()` | Check whether the layout has a room-details slot. Open room info or the people list there. Closing it restores focus to the control that was active before it opened. |
| `connection()`, `setFavourite(id, enabled)`, `setLowPriority(id, enabled)`, `markUnread(id, unread)` | Read sync status, set a room tag or change its read marker. `rooms()` includes unread and mention counts, tags, and the latest message preview and timestamp. |
| `recallComposerDraft(roomId, direction, threadRoot?)` | Use `older` or `newer` to recall sent text in the open composer. The call updates the stored draft and returns its text for immediate display, or `null` if there is no further entry. Moving forward to the end restores the unsent draft. |
| `timelineLength()`, `timelineItem(index)`, `timelineIndex(id)` | Read the open room's rows, including decrypted text, stable row IDs, and pending or failed send status. `body` is the plain fallback. `formattedBody`, when present, contains SDK-sanitized Matrix HTML for `TextView.html`. `stateEventType` identifies room state changes; `selfJoin` marks a sender's own join. On encryption events, `encryptionChange` distinguishes initial setup, parameter changes and unsupported algorithms. `divider` marks dates (with a millisecond `timestamp`) and the user's read marker. Read individual rows when a lazy list draws them. |
| Timeline visibility | Room and thread rows already respect the preferences for removed messages, joins and leaves, display names and profile pictures. Hidden notices keep their underlying Matrix events. Switching off join/leave notices keeps invitations, kicks and bans visible. |
| `messageSpoilers(html, revealedKeys)` | Returns sanitized `html` and a list of spoiler controls with `key`, `reason` and `visible`. Start with an empty list of keys. Render the returned HTML so concealed text and links stay out of the view. Keep reveal choices per row and clear them when its formatted content changes. |
| `showRoomSearch(open)`, `roomSearchOpen()`, `searchRoomHistory(query)`, `loadEarlierHistory(roomId)` | Open or close the room search. Match case-insensitive text in loaded messages on this device, including decrypted messages. Results carry stable row IDs and are newest first. Page back for older matches. To show a result, pass its `timelineIndex(id)` as the measured list's `scrollTo` option. |
| `searchMessages(query, next)` | Search unencrypted messages across joined rooms on the homeserver. Submit only when the user chooses server search. Pass an empty string for the first page, then use the returned `next` token. Each result's `room` and `id` can be passed to `openTimelineEvent`. |
| `searchMessages(query, next, "device")` | Search the SDK's local index across joined rooms. Chatrix reads result bodies from the event cache, including decrypted messages. Neither the query nor a request for missing results goes to the homeserver. |
| `mediaPreviewVisible(roomId, sender, eventId?)` | Check before requesting a message thumbnail. A device choice for this event takes priority, followed by the sender's own previews, the room override and the account setting. |
| `mediaPreviewOverride(eventId)`, `setMediaPreview(roomId, rowId, visible?)` | Read or change this device's choice for one message. The getter returns `null` when the event follows the room policy. Omit `visible` to remove the override. |
| `revealPolicyMessage(roomId, eventId)` | Reveal a `hiddenByPolicy` timeline, thread or pinned message on this device. The other messages from that sender still follow the moderation rules. |
| `openTimelineEvent(roomId, eventId)`, `timelineNavigation()`, `loadLaterHistory(roomId)`, `returnToLive(roomId)` | On a new `revision`, scroll to `target` if it is a row ID, or to the bottom if it is `null`. A new `generation` means the SDK replaced the timeline. When `historical` is true, the mod can page in either direction or return to live messages. |
| `openMatrixLink(link)`, `joinLinkedRoom(roomId)` | Open a Matrix user, room, space or event link. If the room is not joined, `roomListPage().linkedRoom` contains its resolved room ID, event and routing servers. Ask before joining. Cancel with `showRoomListPage("rooms")`. |
| `roomLink(roomId)` | Get the SDK's `matrix.to` permalink for a joined room or space. It uses an alias when available, otherwise a room ID with routing servers. |
| `loadEarlier(roomId)`, `sendText(roomId, body, markdown?)` | Page back or queue a message in the open room. Sends, replies, thread replies and edits accept a final Markdown flag. Omit it for plain text, or pass `presentation().markdown` to follow Preferences. The timeline reports delivery after the SDK queues a message. |
| `sendText(roomId, body, markdown, threadRoot, true)` | Interpret `/me`, `/plain`, `/shrug`, `/tableflip`, `/unflip` and `/lenny` in a composer. Use `null` for the room timeline. `//` sends a literal slash. Unknown commands reject and keep the draft. With the fifth argument omitted, `sendText` treats commands as ordinary text. `Row.emote` identifies action messages. |
| `Row.sticker` | For `m.sticker`, `body` is the image description. Check `mediaPreviewVisible` before requesting `image` or `largeImage`, as for other pictures. Forwarding preserves the sticker event type. |
| `toggleAudio(roomId, eventId)`, `audioPlayback()` | Play a visible `attachment.audio` message through the device's audio output. Toggle again to pause, resume, cancel loading or retry a failure. `audioPlayback()` identifies the active event, its status and any decoder or device error. Rust downloads and decrypts audio on demand. |
| `playVideo(roomId, eventId)` | Play a visible `attachment.video` in a separate player window. The promise resolves when playback ends or the user changes rooms. Rust fetches the original on request and passes a private file descriptor to mpv. |
| `openVoiceRecorder(roomId, threadRoot?)` | Open the recorder for the active room or thread. The user starts the microphone in an app-owned window view. Choosing **Use recording** stages a voice message for that composer. `sendAttachment` then sends it with its duration and waveform. |
| `shareLocationPin(roomId, latitude, longitude, description, threadRoot?)` | Send an `m.location` pin with WGS84 coordinates. Pass an empty description for an unlabelled pin. `Row.location` contains `[latitude, longitude]` for valid location messages. The shipped timeline opens the map only when the reader clicks its link. |
| `openLocationShare(roomId, threadRoot?)` | Open an app-owned view for the active room or thread. On Linux the user can request a single position from the desktop location portal, review it and post it as `m.location` with asset `m.self`. The call returns no coordinates to the mod. When `presentation().locationSharing` is false, this action and `shareLocationPin` are disabled. Received pins still display. |
| `mentionMarkup(userId)`, `mentionSpans(text)` | Insert a member's Matrix ID as a profile link in a draft. `mentionSpans` returns UTF-16 ranges for restoring inline tokens. Pass `true` as the sixth argument to `sendText`, or the fourth to `sendAttachment`, to include the linked IDs in `m.mentions`. Private contact labels belong in the picker and never go in the event. |
| `emojiSuggestions(query)` | Search Unicode emoji names and shortcodes without network access. In the shipped room and thread composers, `presentation().suggestEmoji` controls suggestions after `:` and two or more characters. Insert the chosen `emoji` as ordinary text. |
| `composerDraft()`, `setComposerDraft(roomId, text, threadRoot?)`, `composerDraftError()` | The selected room's unsent text lives in the device's encrypted SDK store. `null` means the room draft has not loaded yet. A thread has its own `threadConversation().draft`. Pass the root to `setComposerDraft` and `sendText` to use it. A queued send clears only the matching draft. |
| `setTyping(roomId, typing)`, `typingUsers()` | Report a text edit in the open room, or `false` when typing stops. Restoring a draft should not report typing. `typingUsers()` returns the other users' Matrix IDs. Rust enforces the account's send and display preferences. |
| `members()` | Read the open room's joined members and display names. |
| `searchPeople(query)`, `openProfile(id)`, `profile()` | Search the Matrix directory and open a contact card with the Matrix ID and shared rooms. An empty ID closes the card. Override `mods/profile/` to replace it. |
| `contacts()`, `contactLabel(id)`, `setContactLabel(id, label)` | Read, save or remove device-private contact names. The empty label removes a contact without changing a Matrix room or profile. |
| `startDM(id)`, `invitePerson(id, roomId)`, `setIgnored(id, ignored)` | Open an existing DM or create one, send a room invitation, and update the account's Matrix ignore list. |
| `moderationActions(userId, roomId)`, `moderatePerson(userId, roomId, action, reason)` | List the kick, ban or unban actions available for a person in the selected room. Confirm the choice before applying it. Rust checks the current membership and power levels again on submit. |
| `verifyContact(id)` | Request verification in a DM and open the account screen to compare emoji or numbers with the contact. |
| `presentation()` | Read effective theme colors, message layout, density, font, text and image size, and timestamp preferences. The host refreshes the panel after a device setting, Matrix account setting or system appearance change. |
| `editText`, `replyTo`, `replyInThread`, `toggleReaction`, `redactMessage` | Pass the open room ID, the stable timeline row ID and text, a reaction or a redaction reason. Rust resolves the current local echo or remote event and queues the operation. |
| `voteInPoll(roomId, row, answers)` | Submit the selected answer IDs for an open poll. A later vote replaces the previous one. `timelineItem(i).poll` includes each option, whether you voted for it, and the counts the timeline may display. |
| `createPoll(roomId, question, answers, hidden, threadRoot?)` | Queue a single-choice poll with 2 to 20 answers in the room or open thread. Set `hidden` to keep the tally hidden until the poll ends. |
| `endPoll(roomId, row)` | Close voting and publish the final results. The sender needs permission to redact the poll. |
| `messageLink`, `retryMessage`, `cancelMessage` | Get a routable Matrix permalink, retry a rejected send or cancel an unsent message by room and row ID. Chat mods can write a permalink to the clipboard. |
| `forwardMessage(roomId, row, destinationRoomId)` | Queue a standalone copy in a joined room. Forwarding preserves the selected room. |
| `reportMessage(roomId, row, reason)` | Report a server event to the homeserver administrator. Supply a nonempty reason. Ignoring the sender is a separate account action. |
| `reportRoom(roomId, reason)` | Report a joined room to your homeserver administrator. Requires a nonblank reason and leaves membership unchanged. |
| `reportNotice()` | Read the deployment's instructions for reporting a room or message, as sanitized HTML. Returns `null` when no notice is configured. |
| `setMessagePinned(roomId, eventId, pinned)`, `pinnedMessages()` | Pin or unpin by Matrix event ID, which is shared between the main timeline and pinned messages. `showRoomPanel("pins")` subscribes to decrypted pins until the panel is closed or switched. `Room.canPin` reflects the current user's power level. |
| `showRoomPanel("threads")`, `roomThreads()`, `loadMoreThreads(roomId)` | Read the paged thread list, including each root event ID, its text and the latest reply. The host keeps the list subscribed while the panel is open. |
| `openThread(roomId, rootEventId)`, `threadConversation()`, `loadEarlierReplies(roomId, rootEventId)` | Open a thread timeline alongside the room. Its rows use the same message and media types as the main timeline. Scroll the thread to the bottom when `sendRevision` changes in that conversation. Showing the thread list again releases its timeline. |
| `openMessageShare(roomId, rowId)` | Open the share dialog for a sent timeline row. It starts with the event permalink. The user can switch to the room link before copying or sharing. |
| `openRoomShare(roomId)` | Share the open room. If the live timeline has an event, the user can link to its most recent event instead. |
| `openRoomExport(roomId)` | Open the app's export screen for the selected room. The user chooses where to save the transcript in a native dialog. Mods receive neither the transcript nor its destination. |
| `openMessageSource(roomId, rowId)` | Inspect a sent room or thread row. Pass the row's `id` from `timelineItem` or `threadConversation`. An edit shows the replacement event. The app owns the source editor, checks send permissions and returns no event JSON to the mod. |
| `readThrough(roomId, eventId, threadRoot?)` | Pass the last visible reply from the thread timeline's `on_last_visible_item` callback and the thread root to mark that conversation read. The host uses the account's public or private receipt setting. Omit the root for the live main timeline. A notification for a row that has left the open timeline is ignored. |
| `threadActivity()` | Read rooms with unread thread replies, ordered by highlights, notifications and quiet activity. `presentation().threadNotificationsOnly` controls whether the shipped spaces rail includes quiet rooms. |
| `otherRooms()`, `searchRooms(query, next)` | Read invites, pending join requests and left rooms, or search the public directory. Pass an empty pagination token for the first page. |
| `createRoom(name, public, encrypted)`, `joinRoom(idOrAlias)`, `knockRoom(idOrAlias, reason)`, `leaveRoom(id)`, `forgetRoom(id)` | Create a room, accept an invite, request membership, decline or leave, and forget history for a left room. Joining or creating opens the room. |
| `createSpace(name, publicSpace, aliasLocalpart, topic)` | Create and select a space. Public spaces accept an optional address localpart. Private spaces require an invitation. |
| `setSpaceChild(spaceId, childId, suggested, order)`, `removeSpaceChild(spaceId, childId)` | Add a joined room or subspace, change its suggestion and sort order, or unlink it without leaving the room. `Room.children` gives the ordered IDs. `childLinks` gives their suggestion and order values. `canManageChildren` controls editing. |
| `chooseAttachment(roomId, threadRoot?)`, `attachment(roomId, threadRoot?)`, `discardAttachment(roomId, id, threadRoot?)`, `sendAttachment(roomId, id, caption, notifyMentions?, threadRoot?)` | Open the system file picker, preview a chosen file or discard it, and queue it for delivery. Pass the same thread root to stage and send a thread reply. Each thread and its room keep separate attachments across mod reloads. The mod sees the filename, size, MIME type and an opaque ID. `thumbnail(id)` can show an image preview. |
| `downloadAttachment(roomId, eventId)` | Offer to save an image, audio clip, video or file from the open room. `row.attachment.name` is the suggested filename. Chatrix opens the system save dialog and decrypts the original. The promise returns `false` on cancel; the mod never receives a path or the file contents. |
| `showRoomPanel("files")`, `roomFiles()`, `loadEarlierFiles(roomId)` | Browse image, file, audio and video messages in the selected room, newest first. The list follows decrypted timeline updates. Load an older page until `atStart` is true. |
| `thumbnail(ref, avatarSize?)`, `avatarFallback(id, name)` | Resolve a room/member avatar, sender avatar, or timeline image to an `image()` asset. Pass an avatar's display size to request a square crop. A missing or loading image returns `null`. `avatarFallback` supplies Element's initial and theme colors. Use `room.dmPartner` for the fallback color in a direct chat. References belong to the signed-in session. |
| `openSettings()`, `openRoomSettings(roomId, tab?)` | Open the app-owned account screen or settings for a joined room or space. The default tab is `"general"`. Use `"security"` for Security & Privacy or space Visibility. Use `"leave"` to review leaving the named room or space and choose which children to leave. Opening any of these keeps the current chat and its draft. |

The installed `chatrix.d.ts` describes these functions, and `gpui-kit.d.ts` describes the native UI elements. Chat mods can read decrypted messages and send messages as the signed-in user. The host grants no shell, file, or arbitrary network access. It keeps credentials, recovery keys, and device verification actions in a separate JS runtime available only to the app-owned account screen.

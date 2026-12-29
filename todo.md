# Chatrix roadmap

First milestone: sign in, open an encrypted room, exchange messages with another client, then swap the room-list mod without losing your place.

## Open a modded window

- [x] Pin a Herdr revision and bring over `crates/herdr-shell`, its matching GPUI dependencies, and the layout and mod loading code. Record the revision and retain the applicable license notices. Check that Chatrix builds and opens without Ghostty or a running `herdr-core`.
- [x] Load a shipped room-list mod in a GPUI window from a JSON layout. Use sample rooms until sync is available. Give Chatrix its own config directory.
- [x] Support personal copies of layouts and mods. Select a different mod by name in the layout and hot-reload it on save. Try a syntax error, fix it, and verify the last working panel stays usable. Check that updating shipped files preserves the personal copy.

## Read and send in one encrypted room

- [x] Connect `matrix-sdk` and `matrix-sdk-ui`. Add an app-owned sign-in screen, persist the SDK session and crypto store, and confirm a restart restores the same device.
- [x] Expose room summaries, the selected room ID, and a room-selection action through a typed `chatrix` JS module. Replace the sample rooms with live data. Selecting a room in either the shipped or a personal room list should open the same timeline.
- [x] Build the timeline mod. Subscribe to the selected room, apply incremental changes, and page back without jumping to the bottom. Release the old subscription when switching rooms or reloading the mod.
- [x] Build a separate composer mod for plain-text messages. Show pending sends and failures in the timeline, and reconcile a pending message with its server event so it appears once.
- [x] Add device verification with an existing Matrix client. Confirm that a message received before its key arrives updates in place after decryption.
- [x] Run the milestone with two clients in an encrypted room: send and receive in both directions, hot-swap the room list, then restart Chatrix. Check the selected room, personal layout, and restored session.

## Complete the default client

- [x] Add the spaces rail and room header mods. Selecting a space filters the room list; an all-rooms view keeps DMs and rooms outside spaces reachable.
- [x] Add the optional members mod on the right. Show membership changes for the open room and let the user hide the panel in the layout.
- [x] Add app-owned settings, new-device pairing, key recovery, and sign-out. Test pairing a fresh device and recovering access when no other device is available.
- [x] Write a mod-author walkthrough using the room-list replacement. Ship the JS API declarations with the app and document which data and actions each mod can access.

The Rust window owns the SDK timeline subscription. Switching rooms releases it. Reloading a mod replaces only the view, so the new mod can read the same timeline without starting another subscription.

See [Verify](README.md#verify) for the repeatable checks, [the Herdr revision](licenses/herdr/ORIGIN.md) for the source record, and [the mod-author walkthrough](docs/mods.md) to replace a panel.

## Current milestone: Element Desktop chat parity

Use Element Desktop **1.12.25** as the first visual and behavioral reference. Its matching [Element Web source at `a2a996a`][element-src] defines the shared UI. Compare the actual desktop app as well: OS permissions, menus, shortcuts and desktop preferences do not all live in the web settings registry. When moving to a newer Element release, record what changed and add those differences to the checklist.

The first usable slice is opening the same room in both apps, recognizing the same people and room image, opening a contact from a message, and changing an image without restarting. Then complete the everyday chat workflows and their settings. Keep the shipped chat panels replaceable throughout.

Live voice and video calls, screen sharing, and features behind Labs switches belong to the [future milestone](#future-milestone-calls-screen-sharing-and-labs). Their settings and tests are outside this release. Voice messages and audio/video attachments remain part of chat.

### 1. Establish what to match

- [x] Use two disposable accounts to seed the same space, DM, encrypted room, invited room, unread mention and image history for both apps. Capture Element's home view, open room, room details, member profile and settings at the same window size, scale, font and theme used for Chatrix. Run `scripts/test-synapse --reference` to regenerate all five views in both clients.
- [x] Inventory user-visible actions by entry point: app menus, spaces, room list, header, message menu, composer, right panel, dialogs and shortcuts. For each, record the Element path, any prerequisite, the Chatrix milestone and a way to demonstrate it. Include actions available only to owners, moderators or invited users. See the [action inventory](docs/element-actions.md).
- [x] Make a **per-control** settings checklist from the [user, room and space dialogs][element-dialogs], their nested screens, [settings registry and storage levels][element-settings], desktop menus and contextual overrides. Record label/path, choices and default, storage scope, visibility conditions, user-visible effect and test. Include buttons such as export and reset as well as toggles. The [dialog checks](docs/element-dialog-checks.md) map 13 user, nine room and four space tabs to the [control checklist](docs/element-controls.md), including conditional controls and Element-specific behavior. The [registry inventory](docs/element-settings.md) lists all 169 definitions. The [contextual audit](docs/contextual-settings.md) covers all 17 room-scoped keys, including controller exceptions and the unused forced-count setting.

`--settings-explorer` matched all 169 Element keys and the 127 expected on Linux. The [explorer inventory](docs/element-controls.md#settings-explorer-inventory) accounts for the other 42. The [audit record](docs/element-dialog-checks.md#checks-performed) separates saved Desktop observations from manual procedures. [Permission selector gaps](docs/element-controls.md#permissions), Windows capture protection and other implementation and acceptance checks remain open in sections 5 and 6.

### 2. Make the default main window look and behave like Element

Guest-session storage is covered by `scripts/test-synapse --guest-session`: a disposable guest joins a public room, restarts with the same identity and reads its world-readable history. `--guest` enters through Continue as guest, finds the room through the public directory and reads its history in the timeline. Restart restores the same session and room. Guest visits stay device-local, and viewing the timeline does not send unsupported receipts. Ending the session removes local credentials even when Synapse rejects guest logout. Deployment `disable_guests` hides guest entry.

The guest account menu offers Sign in and Create account instead of profile, device-linking and security actions. The app-owned confirmation preserves the guest and open room on Cancel. Continue opens the requested authentication form. `--guest` checks both routes and then signs in as Alice. Full guest-preview parity and remaining guest controls stay open.

`--guest-denied` uses a homeserver with guest access disabled. The error remains on the sign-in form without saving a session or device store. Signing in as Alice still works.

The guest room composer offers sign-in and registration instead of send and attachment controls. Home's DM/group actions and the rail's Create space action open registration. `--guest` cancels each flow without losing the guest or timeline, then checks that ordinary composer controls return after sign-in. Rust rejects guest message and attachment sends before enqueueing them.

The guest Threads panel offers the same authentication routes without making a thread-list request, which Synapse rejects for guests. `--guest` cancels both routes and keeps the room and guest session. `--threads` still passes its authenticated history, draft, receipt, image, voice, location and navigation checks.

`--threads` checks that the room and its open thread each keep their latest clock. Harvest kept its clock while the clock had focus and OrchardReply arrived. Moving focus to Thread options hid the earlier clock. Clicking the latest clock highlighted OrchardReply in the thread and kept the room draft.

The open thread shares the thread list's 64 px header. At 1120 × 740, `--element-messages` measured both Thread options buttons at x=1036 with 28 px sides. The menu opens below the button without shifting replies. `--threads` copied Cedar's link with the keyboard. Escape in `--send-scroll` and an outside click in `--element-messages` dismissed the menu.

In `--element-messages`, both clients offered View in room on the thread root Birch and omitted it on the reply Branch. Activating it in Chatrix highlighted Birch in the room and kept Leaflet visible in the thread.

`--timezone` showed Crocus and Iris on separate days in the open thread in Honolulu and grouped them under January 15 in Tokyo. Aster and Peony used Yesterday and Today. Disabling relative dates and restarting restored full dates in the room and thread.

Short threads start next to the composer. `--element-messages` found Leaflet within 65 px of the thread composer. `--threads` checked receipt delivery and older replies. `--edit-keys` edited Laurel without changing either draft.

Closing the thread can leave only edits in its last cached page. The inline summary now uses the stored replies when that happens. `--edit-keys` checked that removing edits to Sumac and Laurel kept Cedar in the preview. Redacting Cedar changed the count from three to two and showed Balsa instead.

Modern thread messages use the same five-minute grouping rule as the room. A thread summary breaks the group only in the room. `--threads` measured FigTree, Foliage and Harvest at x=865 with one 32 px sender picture at x=817. `--element-messages` shows the same insets in Element. `--message-selection` checked the event IDs after pinning, quoting, editing and redacting grouped replies.

The room and thread share the reader list. `--threads` opened Alice's receipt beside OrchardReply, dismissed the list with Escape and opened her profile from the receipt time. Resetting visibility restored her avatar while Bob's read position stayed private. `--receipts` checked room and device overrides, restart and reset.

Sending `Chestnut.png` overflowed a Tokio worker while the SDK looked up the previous thread event. The debug build already used 1.53 MiB for the command handlers. Rust now awaits queue acceptance in a separate Tokio task. All 20 `--threads` checks passed on the default stack. Cedar received the captioned image, voice message and location pin while the room kept `Ledger` and `UnsentDraft`.

The reader list now opens above or below the receipt without moving the conversation. At 1120 and 640 px, Bob's 196 × 46 px row started 63 px above the receipt. `--receipt-group` kept Mint focused when Ivy joined the list, opened Ivy's profile with Enter and returned focus to the receipt with Escape. Clicking outside dismissed the list without activating the room underneath.

**Reply in thread** opened Birch in the side panel before anyone replied. In `--element-messages`, typing immediately sent Branch to the encrypted thread. Element replied with Leaflet and received the forwarded Branch in the DM. In `--send-timing`, Bob received Willow with Marigold as its `m.thread` root. Orchid stayed in the room draft and became the next file's caption.

`--recent-emoji` measured Garden's two-reply summary at x=522 and 267 × 40 px in both apps. Bob's next message started a new sender group. In the narrower timeline, `--threads` opened FigTree from the count beside Harvest. OrchardReply updated the count and preview while the thread was open. A location pin sent after a voice recording reached that same thread without overflowing the worker stack.

`--thread-activity` found Candle's red dot after restart. Enter opened the thread and reading Nightlight cleared the dot. `--mjolnir` hid the Rosemary root and its preview under a server rule. With only Bob's user rule left, the root and count returned. Removing the rule restored Lavender in both previews with its spoiler still concealed.

`--threads` typed FernDraft under FigTree before the first reply. Returning to the empty thread list sent no receipt for the root. Opening the summary after Harvest restored FernDraft. In `--guest`, cancelling registration from Reply in thread kept the original message menu and guest session.

The Threads panel has a 64 px title bar and a 60 px filter row. `--recent-emoji` measured the Show button at x=866 in both clients, y=80 in Chatrix and y=80.5 in Element. Opening the menu kept Garden in place. In `--thread-activity`, Down focused My threads and Escape kept All threads selected.

`--recent-emoji` measured Garden at x=809, y=637, 299 × 89 px in both clients. In `--thread-activity`, new replies moved Candle and then Wax to the bottom. Mark all as read cleared both dots and advanced both receipts to the latest replies. `--threads` reopened FigTree with Enter and found it again above the newer roots after paging. `--mjolnir` checked that hiding Bob's reply removed his avatar too.

`--recent-emoji` found React, Reply, Reply in thread, Pin and Options on Aster in both clients. Element's bar measured 180 × 36 px. Chatrix's 28 px buttons started at x=616, 652, 688, 724 and 760, with 4 px on each end. `--send-timing` clicked both reply actions above Marigold and checked the two different Matrix relations.

`--element-messages` and `--message-sharing` placed Share's 416 × 48 px Copy link button at x=352 in both clients. The five 48 px social buttons start at x=416, 60 px apart. Chatrix keeps the timeline mounted while the dialog is open. `--send-scroll` copied Alder's permalink and checked its position after Escape.

`--timestamps` tabbed from the earlier sender to React without moving either message. Focusing Room info hid the bar. In `--roles`, restricting `m.room.encrypted` removed both reply buttons from Bob's toolbar while React stayed available. Enter opened Options. Restoring permission brought both replies back in the open right-click menu.

`--message-selection` pinned, unpinned and reacted to Green fern leaf from its thread toolbar. Reply sent Woodland with Willow as the thread root and Green fern leaf as the direct reply target. RoomDraft and NextReply stayed in their composers. `--edit-keys` walked the room and thread edits independently and delivered one replacement in each.

`--element-messages` opened the encrypted Maple to Birch edit. Both dialogs placed the 28 px Close button at x=892. `--message-selection` reopened an edited thread reply after restart. `--edit-keys` reached the original after 12 replacements, refreshed the dialog after an intermediate redaction, and restored focus to the marker on Escape.

`--edit-keys` confirmed removal of one room edit and one thread edit. Both clients restored Sumac, the thread restored Laurel, and both drafts survived. At 640 px the other member could inspect the edit but had no Remove button. Two live formatted edits changed Red to Blue and Fox to Jay. The unchanged word Evergreen kept its normal color and both spoilers stayed concealed.

`--message-source` matched the encrypted and decrypted event IDs for Nectarine, its intermediate edit Clementine and the latest edit Mandarin. Developer mode exposed each source read-only. Close restored focus to the selected version. Redacting Clementine closed its viewer and kept the two surviving versions.

Turning developer mode off invalidates pending inspections. In `--message-source`, a delayed response for Clementine could no longer open after the account setting went off and back on. Turning it off while viewing Mandarin returned to the edit history.

`--message-source` copied Mountainberry's reply ID and Huckleberry's root ID. Escape kept both positions within 2 px and preserved BerryDraft in the thread and DraftFern in the room. Ctrl+End then reached Blackthorn without clicking back into the thread.

`--element-messages` showed Birch's pin badge in the room and its thread. The badge started at x=865 in both thread panels and measured 26 px high in Chatrix and 26.5 px in Element. `--message-selection` checked that cancelling left the reply unmarked and unpinning removed its badge.

`--pins` opened Juniper and Foxglove from a bulk pin notice. Clicking the unpin link highlighted Juniper while the panel kept Foxglove. Enter on the next notice highlighted Linden and kept PinDraft.

The pin banner measured 64 px at y=64 in Chatrix and Element Desktop. `--pins` cycled from Foxglove to Juniper and back despite reverse pin order, toggled the list, and kept Violet out of the preview after a timeline reveal.

`--pins` followed an edit and redaction with the panel closed. In the panel, Escape cancelled Unpin all. Adding Linden during confirmation left all three pins intact. A fresh confirmation cleared the list, preserved an unrelated nested field on Synapse and displayed the empty panel.

The first pinned tile has a 32 px avatar at x=817, y=80 in both desktop captures. Body text started at x=865 in Chatrix and x=866 in Element. `--pins` opened the 24 px menu with the pointer and unpinned the oldest message by keyboard. The panel and banner both kept Violet concealed while the timeline displayed it.

`--pins` forwarded Linden from the pin menu, cancelled deletion with Escape and then deleted the pinned original. Synapse retained the copy and the original pin ID. `--search` opened Beginning from the banner and from View in timeline and returned to live messages each time.

The pin banner opened Pear in the thread panel and highlighted Dahlia 41 replies earlier. The thread link in the pin list returned to Pear. `--pins` checked the highlight and both drafts while the room stayed live.

`--pins` repeated the jump after 42 replies arrived with Chatrix closed. Opening the list saved the two IDs in `im.vector.room.read_pins`. Browsing the banner left the previous IDs intact. `--message-selection` checked that pinning a reply with the list closed added only that reply and preserved a nested extension.

`--pins` replaced the list with one inaccessible ID and checked that the old banner and tiles disappeared. With 101 pins, the panel counted the first 100 IDs and scrolled from Juniper to Yarrow. The banner showed 99 available messages. Changing ID 101 blocked a stale Unpin all confirmation. Removing Juniper brought Zinnia into both the banner and the saved read list.

`--pin-media` opened attachments outside the loaded timeline. The test recorded the 625 Hz audio and 455 Hz voice message, checked the waveform and saved Note.bin byte for byte. Unpinning Note.bin during a second save prevented the write. A 200 × 150 video played silently with device autoplay enabled. Reset restored the poster. Enter opened the original in mpv and switching rooms closed it.

The same journey forwarded Note.bin to Workshop DM and confirmed deletion of the original. The copy retained its media URL. Clicking the poster opened mpv, and the saved WebM matched Synapse byte for byte. `--pins` checked that Fern's formatted image caption kept Marigold concealed in both panels, the viewer title, Image options and Files.

`--pin-media` also saved the forwarded bytes with Enter in Files, paged back past 65 messages and checked that the redacted original was gone. The gallery played Bay.webm and the Garden voice message. Seeking five seconds into Bell.ogg and opening its timestamp showed the same paused recording in the timeline and kept the draft.

Files uses a live timeline with its own history position. `--pin-media` received Reply.bin while the room stayed on Bell.ogg. The timestamp opened the reply in its thread and kept MediaDraft. In a separate Synapse run the room stayed on Beginning, 65 messages back, while Juniper.bin appeared in Files and disappeared on redaction. `--attachments` found the older Workshop swatch automatically. `--visual` checked that the empty workshop had no more pages to request.

`--polls` loaded Alice's earlier vote in a pinned poll 72 messages back. Bob lost and regained voting permission while the panel was open. He voted by keyboard and changed his vote by pointer. Synapse recorded both responses and the tally showed two votes for Morning. The hidden poll showed Bob's choice without counts until it ended.

Room, thread and pin panels share the poll card. `--polls` checked the 16 px gap between answers, a tie, a changed vote and the hidden poll's final tally in both panels. Granting pin permission while the thread menu was open enabled Pin. Keyboard Unpin removed the ended poll and left both drafts intact. The guest poll check opened registration on Enter and verified that the pin menu offered only View in timeline.

`--element-messages` pinned Orchard in the encrypted workshop. Chatrix chose Plum and Element chose Apricot. Both showed one vote each. The first pinned option measured `[865, 249, 229, 54]` in Chatrix and `[865, 247.5, 229, 54.5]` in Element. `--polls` submitted Clover and Poppy in a single response and measured two half-width bars. Both won when voting ended.

`--polls` reproduced a missing vote when initial sync included a reaction but skipped the older poll and response. The pin loader now requests the poll's relations even when the cache has some. Solstice showed Alice's earlier vote, then both Morning votes after Bob changed his vote and Alice repinned the poll.

`--pins` held the request for Beginning while the open list showed Loading. The room's read IDs changed to Newest before the request finished. Releasing it showed Newest in the panel and banner without another pin change. LoadDraft stayed in the composer.

The pin panel opens edit history without loading the surrounding messages. `--pins` opened Sunrise and its original Beginning, restored focus on Escape, reopened with Enter and dismissed the dialog on unpin. `--element-messages` checked the encrypted Birch edit and Maple original from the same panel.

`--send-queue` clicked Delete on rejected messages in both timelines. Retry delivered Dogwood once in its thread and Chestnut once in the room. The failed-send indicator survived a personal rail reload and restart, then cleared after retry in the muted room.

In `--send-queue`, General refused to leave Arboretum while Dogwood was in flight. Both composers switched to read-only before the proxy released the send. After Synapse rejected it, General and the directory still kept Bob joined. Deleting a failed reaction required separate confirmation. Confirm leave then removed only Arboretum.

Cancelling Hazel while sending required a server redaction. General blocked leave while the proxy held it. In `--leave-review`, going offline paused Clover. Confirm leave kept the room joined and reconnecting delivered one copy.

`--send-queue` retries Linden from a personal rail while General shows **Confirm delete failed send**. It checks that the old decision leaves Bob joined and that Synapse keeps one intact copy. The test reads back Hazel's redaction by ID and checks that it takes priority over Rowan. Rust tests cover repeated failures, reverted edits, reactions, redactions and failed thumbnail and file uploads.

`--send-queue` held the thread message after `Chestnut.png` uploaded. Bob started a new draft while the image was pending. Synapse rejected the message after Alice revoked posting permission. Once she restored it, Retry delivered one image under Mulberry with the original Willow caption. Birch stayed in the thread composer and RoomQueueDraft stayed in the room.

`--attachments` cancelled both downloads in the message menu, then used the toolbar to save Ochre and Nettle. The decrypted image and text file matched the originals byte for byte. In `--stickers`, Download on the thread reply saved the original Hibiscus PNG and preserved both drafts.

`--threads` hid Chestnut, restored the room setting and saved the original picture. In `--video`, Hide stopped the encrypted room clip. Its thread reply still played silently until the panel closed.

`--timestamps` checked one tab stop for Message Actions, wrapping arrows, Home and End. In `--edit-keys`, Enter on Edit opened Cedar in the thread. Escape returned to ThreadDraft. `--recent-emoji` moved the pointer through the gap left of React and opened the original message's picker. In `--send-scroll`, the wheel over Options scrolled the thread.

Options opens above or below the button, with its right edge inset 16 px. The popup leaves the message in place. `--send-scroll` opens Share and copies the first visible room message's permalink. The first visible thread reply keeps Options at y=88 and accepts Home, End and Enter after the pointer leaves. `--timestamps` opens Options at 640 × 740 with all six toolbar actions visible.

`--guest` also checks room creation from the public directory and Message, Verify identity, Ignore user and Room moderation from a member profile. Each opens registration; cancellation retains the profile, room and guest session. Guests do not see the account-wide Sections announcement.

All 50 `--guest` checks pass. Synapse recorded guest sync across registration and restart without requests for the secret-storage key or backup version. `--guest-session` restored guest membership and read public history. With `UIFeature.registration` off, Create space offers sign-in instead. `--registration` checks registration and password reset independently, and `--registration-token` restores the newly registered device.

Guest message-menu Reply, Thread, React, Forward and Report actions open registration. Clicking an active poll does too. `--guest` cancels each flow and copies the original message's permalink afterward. Rust rejects guest message writes and pins before enqueueing or publishing them.

`--guest-session` checks those backend rejections through the same command path mods use, then reads a permalink. All 15 authenticated `--message-selection` checks still pass, including forwarding, reporting, reactions, pins, edits and restart.

Guest Request to join and directory entries for approval-only rooms open registration. `--guest` cancels both flows, retains the directory and guest session, and confirms that the server has no membership event for the guest in that room. `--guest-session` also checks that Rust rejects a direct knock command before publishing it.

The linked-room Continue and join action also routes guests to registration. `--guest` opens a Matrix link and activates the accessible button, cancels registration and checks that the link and guest session remain intact without joining. `--guest-session` checks the backend rejection. Join and Cancel in the linked-room confirmation now expose button actions.

The shared `previewLinkedRoom(roomId)` API reads metadata using the current link's routing servers. The shipped room list shows the name, topic, member count, avatar and public-history availability before joining. `--guest` checks the name, topic and history notice without membership, then retries an unavailable preview and cancels back to the directory.

`--guest-session` confirms that Synapse serves world-readable messages to an unjoined guest through `/messages`, without creating an SDK room or a membership event on the server.

The shared `previewLinkedRoomMessages(roomId, before?)` API returns chronological text previews with an older-page cursor. `--guest-session` reads 31 messages over two pages, checks concealed spoilers and removed text, and confirms that neither the joined-room list nor server membership changes. Stale room IDs and private-history requests are rejected.

The shipped timeline uses that API for a read-only text preview when an unjoined room link is open. `--guest` reads public messages in the main panel, loads an older page and refreshes a newly sent message, then verifies absent membership. Its authenticated check hides the previous room's composer, header actions and details during the preview, then cancels and restores the same room, draft and details without joining. Rich content remains open.

Guest directory results open that preview rather than joining. `--guest` reads a world-readable room that forbids guest membership. Cancellation retains the directory results and guest identity. Explicit Join by ID or alias still joins guest-enabled rooms.

`--guest` also covers a maximised widget in the previous room. Public history replaces the widget; closing the preview restores the widget and details. Show chat restores the draft, and the saved widget layout remains unchanged.

The previous details panel is hidden during the preview. `--guest` checks a 640 px window: Refresh, earlier messages and Close preview fit beside the collapsed room list; closing from the timeline restores the previous room and draft.

`--guest` covers device-local preview restoration. Restart reloads the guest's unjoined history and routing server without membership. Closing removes the saved preview, and another restart keeps it closed. An authenticated restart retains the preview and previous selected room; closing restores that room's saved draft and details. All 12 `--links` regression checks pass, including routed aliases, event links, back/forward navigation and launch links.

`--guest-session` also confirms that `/context` returns an older linked message and its surrounding events to an unjoined guest, after 40 later messages. It creates neither an SDK room nor server membership.

The shared `previewLinkedRoomEvent(roomId, eventId)` API returns chronological text, an older-page cursor and the linked target ID. The live test checks surrounding messages, display-only fields, absent membership, stale event IDs and private-history denial.

All 20 `--guest` GUI checks pass. An unjoined event link opens its highlighted older message and nearby text in the shipped timeline. Latest messages and Linked message switch between the newest page and that target; restart restores the target without membership.

`--notification-prompt` checks the previous room while a public-history preview is active. Its new mention reaches the native notification history. Closing restores the draft and suppresses banners for visible messages again. Notification opt-in, dismissal, disabled banners and restart checks still pass.

The explorer edits desktop banners, message text and sound independently. `--notification-prompt` checked both devices after restart. Resetting previews restored the message text on a silent laptop. Resetting sound and banners restored the 740 Hz chime and the deployment's no-banner setting. The remote session switch and its extra field stayed intact.

`--notification-prompt` also checks the session switch itself. Muting `deviceNotificationsEnabled` suppresses banners and sound after restart. The server still receives the mention. Reset removes only `is_silenced` from the selected notification target and restores delivery after restart.

Rust polls the open preview's newest text page every five seconds while online. `linkedRoomPreviewUpdate()` exposes a revision, page or error to mods. The live backend test receives new and redacted messages, then closes the link and verifies that the snapshot stays cleared. Route generations reject stale responses, and signing out stops the watcher.

`--guest` checks live text previews. The latest page updates without Refresh, including edits and redactions. Reading older history keeps its position until New messages is pressed. A distinctly named personal timeline receives updates through the same API. Rich content remains open.

`--guest-session` verifies the [room-preview event stream](https://spec.matrix.org/v1.19/client-server-api/#peeking_get_matrixclientv3events): an unjoined guest receives new messages, edits and redactions through `/events` without an SDK room or membership.

The Rust watcher now uses that stream to refresh previously requested pages and linked-message context after edits or redactions. `linkedRoomPreviewUpdate().history` lets mods update those messages by ID. All 24 `--guest` GUI checks pass: older-page edits, restoration after redacting an edit, and original-message redactions update without Refresh. The older page's anchor stays within two pixels. Guest and authenticated linked-message targets update outside the newest page; closing restores the draft without membership. New messages has a fixed toolbar position to avoid moving the history when it becomes available.

Preview messages expose sanitized `formattedBody` through the same shared API. Rust removes concealed spoiler contents, reply fallbacks and images before returning HTML. `--guest` checks bold, italic and code rendering, copying concealed spoilers, formatted edits and a personal timeline. The sanitizer test checks nested hidden text and links, unsafe link attributes and image removal. `--guest-session` still passes without membership changes. Preview media remains open.

`previewLinkedRoomSpoilers` reveals chosen spoiler keys after checking the open room and message version. Default pages and live snapshots stay concealed. All 26 `--guest` GUI checks pass: reveal, hide, copying both states, and fresh concealment after replacing the mod or receiving formatted and hidden-only edits. `--guest-session` checks reveal and concealment through the shared command path and rejects the previous version after a hidden-only edit.

Preview image attachments expose an opaque media ID and dimensions through the shared API. Rust owns fetching and caching; mods use `thumbnail()` for still images. `--guest-session` fetches an image as an unjoined guest without exposing its MXC source or creating membership. `--guest` checks personal and shipped timelines rendering incoming image pixels, replacing them after an edit and removing them after redaction without Refresh. Authenticated previews also respect account Off, Private-only and On media choices. Other preview attachment types remain open.

`openPreviewImage` opens the app-owned viewer without joining. Rust refetches the image context and tracks its source, route, session and media visibility. `--guest-session` fetches the full-size image and checks that live redaction invalidates its viewer target. All 29 `--guest` checks pass: the journey opens the viewer from shipped and personal timelines, measures full-size pixels, zoom and rotation, closes with the button and Escape, and returns to the preview after live redaction. All nine `--attachments` regression checks pass, including joined-room zoom, rotation, downloads and draft restoration.

`downloadPreviewImage` saves the original image through the native Save dialog. The viewer also offers Download image and Ctrl+S. Rust rechecks the preview after file selection; paths and source descriptors stay app-owned. All 30 `--guest` checks pass, including cancellation from the timeline and viewer, byte-for-byte saving after rotation, personal-mod downloads and unchanged membership. The three saved files have matching SHA-256 hashes. `--guest-session` checks original bytes and filename sanitization; all nine `--attachments` regressions still pass.

File previews now expose an opaque ID, sanitized filename, MIME type and byte size alongside the caption. `downloadPreviewFile` opens the native Save dialog and rechecks the event after file selection. All 32 `--guest` checks pass: the shipped and personal timelines display file metadata, cancel without saving and save original bytes. Redacting the file while Save is open prevents the write and removes its action. The live backend test checks file metadata, source concealment, original bytes and rejection after redaction without membership. Further audio controls and video previews remain open.

Audio previews expose metadata through the shared API and use `togglePreviewAudio` and `previewAudioPlayback` for native playback. All 33 `--guest` checks pass. The journey records the uploaded tone, checks silence before Play and the decoded one-minute duration, preserves the paused position across a personal timeline replacement, then verifies that closure and live redaction stop output without joining. Playback belongs to Rust; mods do not own an audio worker. Voice-specific acceptance and video remain open.

`seekPreviewAudio` and the shared native `AudioSeekBar` now support ordinary preview audio. All 34 `--guest` checks pass: arrow keys seek five seconds before Play without starting output, the slider seeks while paused, and the same paused position survives personal-mod replacement. The screenshot shows resumed playback at 0:30 of the one-minute file. Closing and redaction still stop output without membership. All seven joined-room `--audio` regressions pass, including thread seeking, missing-duration decoding and device-local voice resume.

`downloadPreviewAudio` saves original bytes through the native Save dialog without changing playback. All 36 `--guest` checks pass: cancel before Play stays silent, shipped and personal timelines save byte-identical WAV files at the same paused position, and redaction while Save is open prevents the write. The original and both saved files have matching SHA-256 hashes. Membership stays unchanged; all 15 app tests pass.

Voice-message previews now restore Resume from the saved device-local position before playback starts. All 37 `--guest` checks pass. The journey pauses a two-tone Ogg recording, closes and reopens the preview, restarts, then records only the remaining tone. Completion clears the saved position; Download audio saves the original Ogg bytes. Membership stays unchanged.

Video previews expose an opaque ID, sanitized name, declared dimensions and duration. `playPreviewVideo` refetches the event and opens the existing native player. All 39 `--guest` checks pass: the video waits for Play, shows its blue opening frame, seeks to yellow while paused, survives a personal-mod replacement, and stops when the preview closes. Playing from the personal timeline also stops on live redaction. Membership stays unchanged. All 15 app tests and the live backend regression pass.

`downloadPreviewVideo` saves original bytes through the native Save dialog without changing playback. All 41 `--guest` checks pass: cancel does not start a player, shipped and personal timelines save identical MP4s while keeping the paused frame, and redaction while Save is open prevents writing. The original and saved files have matching SHA-256 hashes. Membership stays unchanged; all 15 app tests pass.

Video thumbnails now expose opaque media IDs and dimensions through the shared API. All 42 `--guest` checks pass: still pixels open the native player, update after edits in shipped and personal timelines, disappear after redaction, and follow account Off, Private-only and On media choices. The live backend test fetches a thumbnail without fetching its video source or creating membership. All 15 app tests pass.

The shared native `VideoPreview` component now supports public-history previews. Rust resolves media from the current preview snapshot and uses separate decoder state for each route and source. All 44 `--guest` checks pass: autoplay stays off by default, enabled video advances silently inside shipped and personal timelines, and minimising, media Off, closure and redaction release the decoder. Replacing the source shows the new frames and releases the previous decoder. Turning autoplay off restores the still thumbnail. Membership remains unchanged. All 15 app tests and all three joined-room `--video` checks pass, including device overrides, room/thread playback and decoder cleanup.

Voice previews draw 39 normalized waveform bars and a live clock. All 58 `--guest` checks passed. Before Play, Right and Left moved five seconds, stopped at both ends and kept the output silent. Right during playback skipped to the 870 Hz tone. Dragging while paused moved the waveform and clock to 0:06 of 0:09. The same position survived a personal timeline replacement, closure and restart. Resume played only the remaining tone and completion cleared the position.

A signed-in listener also sought by slider and keyboard without joining. Synapse logged only GET requests from both listeners during these checks. Hiding media cleared the saved position. Removing waveform data left a flat line. Replacing the recording cleared Resume and seeking used the new recording's decoded minute despite a three-second label. Redaction stopped output and removed the waveform and slider.

`--guest` checks both frames of a GIF in public history. Hover and focus play it, and moving away or pressing Tab restores the original still. Account autoplay works in the shipped and personal timelines and in the rotated viewer. Private-only hides the GIF and redaction removes it. `--gif-autoplay` also checks room and thread playback, restart and reset with Element Desktop.

- [x] Use [LoggedInView, LeftPanel, RoomView and RightPanel][element-layout] to match panel order, initial widths, resize handles, collapsed states and narrow-window navigation. `--reference` opens room info from the title and General settings from the room avatar. `--layout` opens settings from the account menu, drags and restores both sidebars, and selects a room at 640 px. Opening and closing room details keeps an older message at the same height and returns typing to the same room draft.

The explorer edits `RightPanel.phases` for a room on this device. `--layout` opens People after restart and checks that resetting the separate `RightPanel.phasesGlobal` value keeps People open. Profiles and verification do not overwrite the saved card.

`--widget-permissions` checked both columns in Element's explorer with Fern open. The room had panel history and two widget decisions. The global values stayed `null` and `{}`. Chatrix checks those values across panel and widget edits in `--layout` and `--widget-permissions`.

`--layout` resized Bob's profile, reopened People at that width after restart and copied his ID after removing the details slot from the running layout. `--receipt-group` checked that opening Ivy's profile beside the chat kept both the receipt and Send visible. Escape restored the full room width and returned focus to the receipt.
- [ ] Apply shared GPUI colors, spacing, type, icons, avatar sizes, dividers, badges and focus indicators across the default JS mods. Match light, dark and system themes, compact and comfortable layouts, text scaling, hover/selected states and keyboard navigation.

`--message-tools` paired [Message Actions](docs/element-actions.md#message-actions) in light and dark, compact and comfortable, at 1120 × 740 and 640 × 740. The 28 px buttons sit 36 px apart. Five icons match Element's painted dimensions. Reply in thread is one pixel taller. Chatrix draws the white or amber focus ring inside the button.

The [compact room measurements](docs/element-actions.md#compact-room-measurements) check text and highlights separately. At 640 px Birch now starts at x=165 and its highlight spans 100..528 in both clients. At 1120 px both highlights end at 1008. Juniper wraps alike at equal room widths, including four lines at 22 px in the narrow window. After resizing, Element's divider moves 4 px and one word changes lines. Other fonts, formatted text and narrower split views still need comparison.

- [ ] Match the spaces rail and room list: account menu, Home, space switcher, search, room creation, filters, favourites, DMs, invites, unread counts, mentions, previews and ordering. Include empty, loading, offline and long-list states.
- [ ] Match the open-room view: room avatar, name, topic and header actions; grouped senders with avatars, timestamps, date and unread dividers, receipts and typing indicators; composer toolbar and message actions. Open people, room info, files, pins and threads in the right panel as in Element.

`--timeline-dividers` compares [date and unread dividers](docs/element-actions.md#date-and-unread-dividers) in 16 pairs with Element Desktop 1.12.25. At 640 px the date rules span x=100..608 with a gap around each label. The green line is two pixels tall in both themes. Across it, Cedar and Maple now sit 28 px apart in comfortable Chatrix and 27 px in Element at default size. Today is one pixel narrower in Chatrix. At 22 px the first comfortable date sits 14 px lower, 4 px relative to the read line.

With Birch read at 23:59, the line now sits 15 px above Today in Chatrix and 14 px above it in Element. Shift+Page Up reaches Willow in both clients. Chatrix's jump button sits 22 px lower and lacks Element's green dot. Both omit the date and read line on a partial page within January 14. Element still offers the unread jump there. Chatrix offers Return to live.

`--message-tools` reached grouped room and thread messages by Tab with the pointer over another sender. Escape returned to Options and React. Bob edited Cedar while Options was open. Synapse confirmed two reactions and a reply on the original event, plus two reactions and a direct reply to Rose under Plant. RoomDraft and ThreadDraft stayed separate.

`--image-viewer` compared the [message image toolbar](docs/element-actions.md#image-viewer) in both themes. Seven 32 px buttons start at x=808 in a 1120 px window and x=328 at 640 px, spaced 44 px apart. Tab cycles through the sender, timestamp and tools. Escape restored the source image and kept `ViewerDraft`. Enter on the sender opened Bob's profile.

People uses the same 64 px header as Threads and Pins. At 1120 × 740, Element's first member row starts at (801, 176.5) and measures 309 × 56 px. Chatrix starts at (801, 177), with the same width, height and 32 px picture. `--accessibility` opens Invite, filters to Bob by Matrix ID and checks that leaving People clears the filter. Search stays visible at 20 members. In smaller rooms Chatrix keeps directory search available through the magnifying glass.

`--visual` checks the font before capturing Element. In both themes, six samples across the People header, Invite outline, member count, row dividers and panel edge matched pixel for pixel.

`--avatars` invites Bob to a room with 19 members. The 288 px Invite button shrinks to 36 px beside search. The divider counts toward the 20-row breakpoint but not the member count. End focuses Bob below the joined members. When he accepts, the withdrawal prompt closes, the Invited label disappears and the search still finds him. `--presence` checks the 8 px dot on his picture in a group and a DM, including after a restart with presence disabled for his homeserver.

`--moderation` withdraws Bob's invitation from his profile and checks that the directory result offers Invite again. `/remove` and `/kick` still withdraw pending invitations with the supplied reasons. `--avatars` opens an email invitation and checks its sender. Changing the kick threshold hides Revoke invite. A replacement closes the old card, and revoking the replacement clears only its state key.

- [x] Compare paired screenshots of Home, a DM and an encrypted room at wide and narrow sizes in light and dark themes. `--visual` produces 12 side-by-side comparisons at 1120 and 640 px. Home's three buttons stack at the narrower size. `--room-settings` checks the private DM's unencrypted-room notice: only the owner sees the settings link, and enabling encryption removes the notice for both members. `--reference` locates the room and space invitation buttons side by side and opens each form independently, by mouse and by its screen-reader action. Header and composer actions, rail icons and sidebar styling still differ.

`--keyboard` runs Ctrl+K, the DM name, Enter, `/whois @bob:chatrix.test` and Escape in Element Desktop and Chatrix. Both return to typing in the DM. Chatrix repeats the journey with a hot-reloaded personal room list and keeps the workshop draft.

Selecting a room by click, Enter or Ctrl+K focuses its composer. `--keyboard` types into the DM and appends to the workshop draft without clicking either editor.

`--visual` checks the 64 px search row above the room-list title. Search opens the same switcher as Ctrl+K. Only Home shows the compass beside Search. It opens the public room directory. Room Options > Filter rooms focuses the local filter, and closing it restores the full list.

`--message-sharing` found Workshop DM by the private label Juniper in Filter rooms, Ctrl+K and Forward. At both 1120 and 640 px the picker showed Bob's picture and Matrix ID. Enter at 640 px restored `MapleDraft`. Removing the label cleared the match. `--historical-profiles` found the DM by Fern and then Sorrel after Bob renamed himself.

`--recent-searches` found Bob's existing DM once in Ctrl+K > People in both clients. Chatrix sent a directory query only on submission. Cancelling Fern's first message created no room. At 640 px, sending `Snowdrop` created one DM and focused its composer. `--creation-policy` found one encrypted event and `--account` found one plaintext event with encryption disabled. Returning to the workshop restored `PickerDraft`.

In Ctrl+K > People > Start a group chat, `--creation-policy` and `--account` selected Bob and Fern and cancelled the first message without creating a room. Send created one private room with history visible from invitation. Both tests checked the two invitations, the event type on Synapse and the separate workshop draft.

`--first-send-recovery` reproduced a rejected composer message appearing above the earlier picker message. The DM now restores `Fern` first and the group restores `Rose` first. Both keep `🍃 @room @room` above `New @room` with just the tokens at UTF-16 offsets 14 and 24 selected. A failed SDK write showed a storage error and the group draft survived a room switch. After saving and restarting, each explicit retry sent one encrypted event without creating another room. A second restart left both composers empty.

`--recent-searches` measured the Ctrl+K menu and bell buttons at 20 × 20 px in both clients at 640 and 1120 px. `--room-notifications` changed the DM's favourite tag and push rule without navigating away from the workshop. Renaming the target from another session dismissed its menu and restored typing in the query.

`--sections` verified that priority changes kept Grove membership and the order on `u.botany`. `--long-list` opened and dismissed the fifth result's menu without moving the trigger. Down resumed scrolling.

`--space-people` measured the Lab result's Space options button at x=856 in both clients. Lab offered Settings and Add, while Bay offered Leave. Returning to Create space from Preferences put typing back in the name field and preserved the chat draft. Public Invite copied Cove's room-only link after restart. `--recent-searches` opened a recent space's menu at 640 px and checked that Home had no menu.

Ctrl+Alt+Up recalled `Snowdrop` in the new chat. Ctrl+Alt+Down restored `FernDraft` without sending again. `--creation-policy` also blocked the selection write after Mint's invitation. The unsent text survived restart. Enter sent it to Mint as one message in the same room, even though it started with `/msg @bob:chatrix.test`.

With Synapse paused, `--recent-searches` found Charlie from Encrypted workshop while Alice was in Outside space. Starting a directory search and closing the picker let her return to the workshop draft while the request was still pending.

`--recent-searches` measured the same Workshop DM row in both People pickers. At 1120 × 740 it started at (240, 244) and measured 630 × 36 px. At 640 × 740 it started at (144, 244) and measured 342 × 36 px. `--message-sharing` checked the picture at both widths and selected the DM by keyboard.

`--recent-searches` compared the arrows above the dialog at y=88 and the Enter cue on the selected DM. Left and Right stopped at the ends of Recently viewed. Down moved to the first recent search and Up returned to the first visit. Backspace cleared an empty filter, including with the directory selector open.

`--links` joined Juniper from its full alias, rejected malformed addresses and opened the exact joined match ahead of a longer alias. In `--guest`, cancelling registration returned to the editable alias without joining.

`--element-directory` counted one request per submitted Ctrl+K public search and none for typing or changing filters. View opened GalleryDahlia without joining. At 640 px Join selected Botanical commons and kept PetalDraft. The picker followed a remote reset of Show NSFW content. `--directory-servers` loaded 32 entries in two pages, requested membership in Seed bank and joined Botanical exchange through the selected server.

In both clients Garden Fern measured 352 × 56 px at (144, 253) in the 640 px window and 640 × 56 px at (240, 253) in the 1120 px window. `--element-directory` checks the 24 px picture and visible room ID, member count and topic. Chatrix keeps an explicit Search button beside the directory selector.

`--element-directory` switched between Public rooms, People and Public spaces by keyboard and pointer without sending a query to either directory. `--directory-servers` checked that repeated Enter during pagination kept membership unchanged. The highlight moved to result 31, then Down reached 32 and wrapped to the original first room.

`--public-rooms` opened Create new room from both public filters. Cancelling the private-only form kept the workshop draft. At 640 px the personal room list offered Public and listed. Editing the name and confirming created one public Lupin grove. `--guest` cancelled registration and returned to the same directory results.

`--recent-searches` found Lab in both clients. Chatrix switched the room list to Lab, Home and then the recent Lab after restart at 640 px. The workshop, draft and visits stayed intact. `--space-tree` found Sapling by ID without expanding either parent branch.

`--element-sidebar` selected All rooms with Home disabled, then Video rooms and conferences and Rooms outside of a space. Ctrl+K followed the enabled groups after account changes and omitted disabled groups.

`--visual` compares the filter order, 8 px gaps and 28 px expand button. In Element, selecting Invites and collapsing the list puts Invites first. In Chatrix, `--invites` checks the same action after restart. Dragging the divider with Mentions selected moves it first, then widening restores the usual order. `--sections` checks keyboard expansion and the Low priority filter when sections are off.

`--visual` clears empty Unreads, Mentions and Invites in both clients. `--language` checks the Polish Mentions notice and action. Empty spaces offer Start chat. `--spaces` opens New room with Iris's public default. In `--space-people`, the same account has no permission to add rooms to Cove, so its personal room list omits New room.

`--room-loading` holds the first sync and measures the alternating 48 px placeholders below the filters. A failed sync shows Offline. After restart the list shows cached rooms immediately, People still filters them offline and reconnecting keeps the workshop draft.

`--long-list` adds 24 rooms and sorts by name. In Element and Chatrix, Unread messages skips the manual mark on Grove 12 and centres Grove 14 at y=457, within 2 px. The next jump reveals Workshop DM. The button respects the People and Rooms filters. If the DM is inside a collapsed section, the button reveals its heading without expanding it, opening the DM or marking it read.

Clearing People starts at the top of Home when the open room belongs to Lab. With Grove 13 open, clearing People places its row at the top instead. `--long-list` measures the row centre at y=200 in both clients and checks that returning from Lab restores the same position and draft.

Creating a section scrolls to its heading. Section created and Chat moved replace Unread messages for 15 seconds or until dismissed. `--sections` checks that changes made in Element don't trigger a local confirmation. `--long-list` checks the timeout and clicks Close over a room row without opening it.

`--sections` drags Larch onto collapsed Grove, then Favourites and Chats. Grove stays collapsed until expanded. Synapse keeps the `u.botany` order at `0.41` and the workshop draft stays open.

`--section-keys` uses Space, Down and Space to move Grove after Chats. Escape restores the original order and focus. Moving Outside space into collapsed Grove focuses the heading, where Enter reveals the room. The selected workshop and draft stay open.

In the pointer part of `--section-keys`, a 4 px movement still clicked the heading. Escape cancelled a 6 px drag without opening the room. Moving Grove over Chats highlighted Chats. A drop, Escape and release outside the list each restored the previous mix of expanded and collapsed sections.

`--creation-policy` and `--account` open New conversation by keyboard, cancel New section, find Bob by name and return to Charlie's draft by Matrix ID. Both check the encryption state of a room created through New room. `--space-people` checks the same menu in a personal room list with and without permission to add rooms. `--guest` checks registration and cancellation for Start chat and New room.

The room and thread composers use a paperclip for the file picker. `--video` measures each button at 26 × 26 px, opens it by pointer and sends the selected clip to the corresponding timeline. `--recent-emoji` measures the smiley button at the same size in Element and in both Chatrix composers. Selecting a sunflower inserts it at the room caret; sending a rocket in a thread leaves the room draft in place.

`--recent-emoji` also checks the explorer against the picker after restart. Reset removes only the current emoji list. The legacy counts and unrelated account data survive.

The room and thread timelines group reactions by key. `--recent-emoji` compares the 24 px sunflower and its selected colors in both apps. Clicking Pollen raised the count to two. Enter removed only Alice's reaction. `--message-selection` checks the same action on a thread reply. `--roles` revokes permission to add reactions while Bob's menu is open and checks he can still remove his own. `--send-queue` holds the outgoing request until Synapse revokes permission, then retries each rejected reaction once.

Both apps showed all nine reaction groups. At ten, both showed eight and Show all. Enter expanded the room reactions and a click expanded the thread reactions without disturbing the room draft. In `--mjolnir`, Bob's reaction stayed hidden after revealing Valerian and returned when the publisher removed the rule. In `--privacy`, Bob's heart on Alice's message stayed hidden after the next encrypted send.

`--roles` opens Add reaction with Enter and revokes permission while the picker is open. The picker and button disappear together. In `--message-selection`, searching for a thumbs up and pressing Enter added Alice's reaction to the thread reply. Typing continued in the thread composer, with RoomDraft still in the room. `--visual` captured all 12 window pairs after inline SVGs began following hover and focus colors.

`--themes` measures the collapsed rail's Quick settings button at 32 × 32 px in both clients. Chatrix's 24 px gear changes colour with the theme. The expanded rail adds the Settings label.

`--thread-activity` checks the rail's 32 px Threads button, its green notification, red mention and grey activity indicators, and opening it with Enter or the pointer. After restart, choosing Lantern by its accessible name opens that room's threads. Reading the reply clears both the rail and header indicators.

`--settings-explorer` confirmed that both clients resolve `feature_hidebold` to false and `Notifications.showbold` to true by default. In `--room-activity`, quiet Orchard showed a dot beside its name and on Home but stayed out of Unreads until a mention arrived. Both keys edited the same device value. Reset restored the deployment's hidden activity. `--thread-activity` separately restored SilentGarden and its grey dot under a deployment that includes quiet threads.

`--visual` also measures the Threads and Quick settings buttons in every paired view. Both clients use 32 × 32 px buttons and 24 px icons. The icons use `#656d77` in light mode and `#808994` in dark mode.

At 640 px, the room list collapses to a two-stroke grip and the conversation starts at x=82 in both clients. `--keyboard` checks Element's divider keys. `--layout` focuses the Chatrix divider, moves it with the arrows, toggles it with Enter and checks both limits with Home and End. The narrow resize leaves the previous wide width intact.

At 1× the 68 px rail places the account avatar at (18, 12), Home's 40 px outline at (14, 68) and the first space avatar at (18, 120). `--visual` checks the rail in all 12 paired views. `--account-menu` checks that hovering the rail or focusing Expand spaces reveals the toggle. Enter expands the rail.

Collapsed spaces use 32 px avatars inside the same 40 px selection outline, with their names in tooltips. `--visual` compares the dimensions and selected outline in both themes and widths. `--space-tree` clicks the collapsed branch arrow, then checks independent parent paths, cycles, restart and notification navigation in the expanded rail.

Other and Video use 18 px room and camera icons. `--element-sidebar` measures Element's icons, checks Chatrix's visible icons and restored selection outline, and expands and collapses the rail. The journey still checks filtering, synced visibility choices, reset and the original draft.

In `--element-sidebar`, a device override kept the workshop in All chats across restart. A second device followed the account and excluded it from Home. The rail menu showed the account value. Reset in Preferences restored Home and kept the draft. `--settings-explorer` verified account edits for Home and room sections in both directions with Element.

`--visual` compares the red Home counter at (38, 64) in both themes and widths. Element uses 10 px digits on a 16 px circle with a 2 px border. Mark unread shows a solid grey counter. `--room-activity` checks that muting removes it. Quiet activity uses an 8 px dot when enabled, except in low-priority rooms. The choice survives restart and reset hides the dot. Enter on the expanded badge opens an unread mention. Reading it clears the counter and returning to the original room restores its draft.

`--space-tree` sends a mention into a nested room with two parent paths, a direct link and a cycle. Every ancestor counts it once. Enter on Nursery's badge opens that room in Nursery; reading clears both paths. Mark unread survives restart. An invitation linked to Orchard appears in both Orchard and Home. Declining through Orchard's badge removes the invitation count and keeps the existing unread mark and workshop draft.

`--spaces` opens the rail's Create space button by pointer, Space and Enter. Expanding the rail adds its label. The journey creates private and public spaces, checks their server state and alias, and restores the selected space after restart.

`--public-spaces` disables public creation in Element and Chatrix through `UIFeature.allowCreatingPublicSpaces`. Both create private spaces without aliases. Chatrix keeps the restriction after restart, rejects a public request from a personal mod and restores the public selector when the deployment removes the key. Another device and the open draft are unaffected.

`--public-rooms` checks the independent `UIFeature.allowCreatingPublicRooms` setting. Element and Chatrix create encrypted private rooms. Chatrix applies the choice to both creation entry points and the mod API, retains it after restart and restores public creation when the key is removed. Existing room access and the original draft stay intact.

`--account-menu` opens the account menu with Enter, Space, the shortcut, pointer and its accessibility action. Up/Down wrap through the items; Home/End reach the first and last. My profile, Home and All settings work, and Escape restores focus. Expanded and personal rails retain the draft across hot reload and offline restart. Quick settings also activates its focused button with Space. `--visual` still captures all 12 paired views; the remaining rail appearance and conditional account-menu actions stay open.

In a wide window, Enter and Space on the rail's Home control select its room group and retain focus. Shift+F10, Menu and right-click open its context menu with Show all rooms focused. `--account-menu` toggles that choice with Enter and Space, cancels with Escape and keeps the original chat and draft.

Home's menu offers **All rooms** when Home excludes space children. `--account-menu` selects it with Down and Enter or Space, then returns to Home without changing the saved preference. `--keyboard` reaches Home with F6 while browsing All rooms. `--spaces` selects Lab with Ctrl+2 and Home with Ctrl+1. `--element-sidebar` checks that hiding Home restores a separate All button.

The same journey opens Security & Privacy directly and follows Link new device on a homeserver without QR login. `--login-qr` starts QR linking from the account menu on MAS. It expires an unused code, rejects a wrong check code and completes sign-in using both confirmation codes from the accessibility tree. The new device decrypts history, restarts verified and sends an encrypted reply.

`--diagnostics` checks that Feedback requires a remote collector and `UIFeature.feedback`. Enter opens the form. It follows both configured issue links and sends comments with and without contact permission. The collector checks the exact fields and receives no logs with feedback. Help still offers local downloads or separate remote reports. Rejected reports retain their context for retry. Cancellation and completion preserve the room draft.

`--managed-account` opens the provider's management URL from the account menu and My profile. After restart, Enter on Manage account opens the same URL with the draft intact. Device-management links preserve the provider's query parameters and add the requested device ID.

The same journey follows Alt+Up and Alt+Down around each client's filtered list, including the invitation. Alt+Shift+Up and Alt+Shift+Down skip read rooms. Reversing the order in a personal mod reverses the shortcuts in Chatrix.

On Linux, Alt+Left and Alt+Right retrace the workshop, a DM and a space without losing either room's draft. Opening Home after going back starts a new forward history.

`--keyboard` follows F6 and Shift+F6 from the composer through the active space, room search and a room row in both clients. In Chatrix, filtering out the selected room focuses the first remaining room; Enter opens it. A personal list scrolls its selected room into view. Opening People adds no stop, and collapsing or removing the list lets F6 move straight from the active space to Home.

`--recent-searches` opens two rooms from Element's search. After a Chatrix restart, Ctrl+K opens their saved order. Element shows the DM first in Recent searches and the last room opened in Recently viewed. Clearing searches keeps the visits and workshop draft. Opening two rooms offline and restarting publishes their visit order after reconnect.

In Element and Chatrix, Ctrl+K → Messages found `Newest` in Outside space. `--recent-searches` also opened Messages over an all-room search in Chatrix. Typing `2` narrowed `Archive entry 6` to `Archive entry 62`. Escape restored the draft caret and the visit order stayed the same. `--language` followed the same route through **Wiadomości**.

The shipped layout gives search the composer's space. `--recent-searches` checked that Send disappeared, F6 reached Home and Shift+F6 returned to the query. Typing after Escape continued `SearchDraft` as `SearchDraftKept`.

The same journey edits `SpotlightSearch.recentSearches` and `breadcrumb_rooms` independently in the explorer. An empty visit list survives restart. Reset restores the older list without changing searches or unrelated account data.

`--space-people` checks a DM with someone in a nested space. Changing People in Lab's preferences hides the DM in Lab while leaving it on Home. A subspace member can change their own preference without admin rights. Resetting Lab in Chatrix restores the DM in Element.

The same journey opens preferences by right-clicking Lab while another group is selected. The shared `showRoomListPage({spacePreferences: id})` route preserves that group and the chat. Reloading personal rail and room-list mods keeps the preferences open. Shift+F10 and Menu open the menu, arrows focus Preferences, Escape restores the avatar, and Enter opens the choice after restart.

The avatar menu offers Settings when the member can edit the space's avatar, name, topic or visibility. Other members get Leave space. `--space-people` checks the owner entry against Element, follows Up/Down and Home/End through the menu, opens Settings with Enter and opens Leave with Space as an ordinary member. Cancelling keeps membership, selection and the draft.

The room list puts Space home under the 24 px arrow beside the space name. `--visual` checks the filters start at y=124 on Home and in Lab. `--space-people` compares the owner's menu with Element, checks the shorter menu in Bay and uses Invite in private and public spaces.

The menu's Home and Manage/Explore entries select the space and open its contents through `showRoomListPage({spaceContents: id})`. `--space-people` uses a personal rail and list for both owner entries. An ordinary member opens a child room from Explore, then uses navigation history to restore the previous chat and draft.

The private-space Invite entry uses `showRoomListPage({inviteTo: id})`. The same journey opens Lab's form from a personal rail while Home stays selected, closes without sending, then reopens and invites Bob. The chat and draft stay unchanged. A member without invite permission has no Invite entry.

Public spaces offer Invite even without permission to invite by Matrix ID. It opens the app-owned share dialog for the space without changing the open chat. `--space-people` checks Element's public sharing control, copies Cove's space-only link, decodes its QR code and repeats after restart. `--message-sharing` passes the existing room/event, QR and external-sharing checks.

The space menu's Add > Room form uses `showRoomListPage({createRoomIn: id})`. `--space-people` checks cancellation, encrypted private creation and both hierarchy links. A personal list forces a denied link, then retries with the created room ID. Exactly one room is created, and returning to the original chat restores its draft.

Add > Space uses `showRoomListPage({createSpaceIn: id})`. Private parents default to member-only access; public parents default to public access. Invitation-only access remains a separate choice. `--space-people` checks cancellation, both hierarchy links and Bob's allowed or rejected join. Public-creation restrictions and existing space administration remain covered by `--public-spaces` and `--spaces`.

Developer mode adds See room timeline to the space menu. `selectRoom(spaceId)` opens that timeline without changing the room-list group. `--devtools` uses a personal rail to open Lab by keyboard, receives a live message and checks separate drafts through back/forward navigation and restart.

The toolbox and Preferences show separate account and device switches for Developer mode. The device opt-out hid the command in Quick settings across restart while a second device kept it. Reset brought the command back. `--settings-explorer` exchanged 29 account switches with Element, including `developerMode`, `breadcrumbs` and `useCustomFontSize`, in addition to the seven room-scoped keys and three appearance choices.

`--debug-settings` types straight into the explorer filter and uses Enter to inspect a single read-only result. Back restores the query and focus. Edit offers the writable scopes for `showJoinLeaves`. Cancelling a personal-room edit leaves the server data intact. The device-only timeline switch opens directly.

At 1120 and 640 px, the explorer shows all six `showJoinLeaves` levels in separate global and room groups. `--debug-settings` clicks the personal-room button in the narrow window, checks the inverse field, and reads the input limits for `fontSizeDelta` and choices for `Images.size`.

`--debug-settings` checks the four device debug switches against the local console. It logged visible rows, timeline changes and the start and end of confetti. The second device stayed quiet. Reset stopped those entries while registration logging survived sign-out. The console entries omitted the test messages, passwords, access token and user and device IDs.

`--send-timing` checks the deployment-only `Performance.addSendMessageTimingMetadata` switch. Bob received one matching response event per message, reply, thread and upload in a DM. In the encrypted workshop both events were encrypted. Removing the flag stopped timing and restarting did not repeat any responses.

`--send-timing` typed Thyme immediately after sending Basil and Birch immediately after sending Willow in a thread. Both composers contained only the new draft. Typing Sage again left one delivered message and one unsent Sage. The Rust rejection test dropped the waiting mod and recovered its caption above the next draft.

`--invites` checks the explorer's Matrix 1.18 and MSC4155 rules separately. Synapse rejected invitations after each block and restart. A nonempty stable policy took priority over the older wildcard. Both editors were locked on Synapse 1.99.

`--analytics` verified both explorer controls with a local collector. Changing the legacy device preference affected only the prompt. Explicit account consent enabled reports after restart. Reset stopped reports while preserving the ID and unrelated fields.

`--bandwidth` checked the toolbox and explorer against Synapse. With `lowBandwidth` enabled, sync requested offline presence and the client skipped avatar downloads, outgoing typing and automatic read updates. Bob could read the encrypted message. An explicit device opt-out restored downloads, typing, receipts and the fully-read marker. Reset followed deployment and the second device kept its own choice.

All 17 `--devtools` checks pass. Turning on hidden events from a thread showed a custom state event in its room after restart. A second device showed only the ordinary message. Setting `showHiddenEventsInTimeline` to `null` from another room removed the override and hid the custom event without losing the draft.

Developer tools now has a settings explorer for the six timeline visibility keys. `--devtools` checks the exact owner and member editors, rejects a non-boolean JSON value, writes five scopes, restarts and resets each override without losing unrelated nested fields. Receipt visibility excludes shared-room edits. `--guest-session` rejects synced changes by guests. In `--effects`, Linux reduced motion locked an open editor and forced both effective values off. Restoring motion brought back the original choices.

`--devtools` kept the encrypted workshop selected while the DM explorer followed account changes, personal-room changes and redaction of the shared default. Bob lost and regained permission during a shared edit. Save locked until permission returned and the editor kept his unsaved text.

`--settings-explorer` writes account and personal-room overrides in Element for joins and leaves, redactions, display names, avatars, read receipts, chat effects and badge counts. Chatrix displays both values, reverses them and checks that Element reads them back. The test checks the five inverse storage keys and resets each scope without losing unrelated nested data or the draft. After restart with widgets disabled, the explorer locks Stickers while Poll remains editable.

The explorer edits `mjolnirRooms` and `mjolnirPersonalRoom` independently at account scope. `--mjolnir` restored a shared list from a second device without rejoining it. `--element-mjolnir` edited a personal rule after resetting subscriptions and restarting. The new message stayed visible until resubscription, then both clients hid it.

Element set an account `notificationSound` and a room override of `false`. Chatrix reversed the choices and Element read both back. `--room-sound` recorded the standard 740 Hz tone after restart, then the account's 520 Hz WAV after resetting the room. Clearing the account kept a separate room sound, the draft and unrelated settings.

`--room-sound` also [compares both desktops after failed saves](docs/element-controls.md#custom-sound-failures-and-retry). Both uploaded audio-only Reed.ogv as `audio/ogg`. Cancelling Browse kept the selection. Chatrix kept the saved name and retryable file separate after both 403s. Element 1.12.25 showed Reed after a rejected settings write and Lute after a successful retry until restart. Both played Reed at 960 Hz after restart and inherited Lute at 520 Hz after Reset.

`--room-sound` changed Lute to Lyre on the server while the explorer was editing the room override. The saved account name updated in place. Saving the typed `null` inherited Lyre and kept the other room fields. `--devtools` followed a remote badge override and reset for the inspected DM without switching chats.

The explorer also supports the account and room-account levels of `Notifications.alwaysShowBadgeCounts`. The same journey checks stored and inherited values after reopening and reset. Like the pinned Element renderer, Chatrix does not use this flag to change badge rendering.

The Poll and Stickers button settings expose their existing account and device overrides in the explorer. `--devtools` checks device precedence after restart, resets each device override to hide its toolbar button, then resets the account to restore the default. The draft and unrelated account fields survive.

The explorer also edits Markdown, emoji autocomplete and emoticon replacement. `--devtools` checks their formatting menu, suggestion popup and replaced draft text with device overrides enabled, after restart and after reset. A second device keeps the disabled account choices. Preferences displays the account values separately from device overrides. Reset removes only the chosen values and preserves the draft and unrelated nested account data.

`--settings-explorer` disables those three settings through Element's explorer, enables them through Chatrix's explorer and reads the values back in Element. Chatrix's reset restores each default and removes the underlying override, including the inverse emoji-suggestion key.

The same cross-client journey now checks `MessageComposerInput.ctrlEnterToSend`. Element reads Chatrix's enabled value, and removing the account override restores the default without changing the saved draft or unrelated settings.

`--devtools` checks the device send-shortcut override before and after restart. Enter inserts a newline and Ctrl+Enter sends the two-line message. A second device retains the account choice and sends with Enter; resetting the first device restores that behavior. Preferences displays the account choice separately from the device override, and returning to the original room preserves its draft.

The explorer also edits `MessageComposerInput.surroundWith` and `MessageComposerInput.insertTrailingColon`. `--devtools` checks selected-text wrapping and punctuation after a leading mention before and after restart, then on a second device with both account choices off. Resetting the device restores the account behavior; resetting the account restores each default. Preferences separates the account choices from device overrides.

`--settings-explorer` checks both keys in both directions with Element alongside the other four composer behavior settings. Element auto-writes the leading-colon default on read, so this fixture changes its existing boolean rather than waiting for an echo of an unchanged or removed value.

The explorer also edits `scrollToBottomOnMessageSent`. `--send-scroll` enables its device override through the explorer, restarts with a disabled deployment default and verifies that sending jumps to the new message. Clearing the device override in Preferences and the account override in the explorer restores the deployment behavior. `--settings-explorer` checks account edits in both directions with Element and removes the override.

The explorer's numeric `autocompleteDelay` control exposes only device editing. `--autocomplete-delay` rejects booleans, strings, negative numbers, fractions and overflow without changing saved preferences. The first suggestion appeared in the accessibility tree after 0.95 s by default and 3.24 s after saving 2400 ms and restarting. A second device kept the default at 0.96 s. Reset with `null` restored the 900 ms deployment value, with the first suggestion at 1.75 s. The test checks the avatar separately.

`--read-markers` checks the two-pixel "Read up to here" line between Rosemary and Welcome. If the room has no `m.fully_read`, the initial divider uses the user's receipt on entry. It stays there when the public receipt advances and disappears when the fully-read marker reaches the live end. After a jump into history, Escape also checks the stored main-room receipts. `--timeline-dividers` verifies that the marker reaches Dogwood even with an older unthreaded receipt at Birch and keeps the draft intact.

`--timeline-frame` sends 40 messages and moves the marker 20 times while a personal timeline draws. Each row checks its ID, index and list length again after reading its neighbours. Before Chatrix kept one row order per GPUI update, sync could change these values during layout and give two rows the same accessibility ID. The test also checks that the room preview catches up to the last message. Rust processes activity updates in the same queue as room-list rebuilds so a slow rebuild can't overwrite a newer count or preview.

The same personal timeline switches six times between the DM and the encrypted workshop. It waits for a switch to finish during row measurement and checks that the old list finishes with its original rows. Moderation still checks each event against its own room.

At 3200/7200 ms, the visible and offscreen markers advanced after 4.45/7.63 seconds, independently of receipts. Restart retains both overrides; a second device keeps its defaults. Explorer reset with `null` restores the deployment's 1600/4800 ms values in Preferences and preserves the draft.

`--timezone` checks that Honolulu splits two messages at midnight, Tokyo groups them on one day and disabling relative dates restores full dates after restart.

The explorer also edits `autoplayGifs` and `autoplayVideo`. `--settings-explorer` checks both account values in both directions with Element and removes their overrides. `--video` enables account autoplay and disables it on the device through the explorer. The device choice survives restart; reset restores playback. Room and thread videos remain muted, and hiding them or closing the thread releases the decoder.

`--gif-autoplay` turns off GIF playback on the device through the explorer, restarts with the room draft intact, then resets the account value through the explorer. Element's open Preferences follows the reset. Hover/focus playback, the rotated viewer and room/thread message actions still pass.

`--timestamps` checks separate account and device controls for `alwaysShowTimestamps` and `showTwelveHourTimestamps`. The first device hid earlier timestamps and kept its 12-hour override across restart while the second displayed 24-hour times. Resetting visibility kept the local clock. Resetting the clock through the explorer restored the account format, then clearing the account setting restored the deployment format. The draft survived.

`--timestamps` focused the earlier sender without moving the pointer. The clock appeared without moving the messages. Focusing Room info hid that clock. Hovering the message revealed it again and clicking the time highlighted the message. The explorer set `ircDisplayNameWidth` to 104 px on one device and 136 px for an unopened DM. After restart, resetting the DM and device moved the text back to the 104 px and 80 px columns. The workshop draft survived.

`--element-emoji` measures sunflower pixels in a room and its open thread. After Element switched off big emoji, a Chatrix device override enlarged both without changing a second device. The override survived restart. Resetting it restored small emoji, and removing the account override restored the large glyphs in both clients. With `TextualBody.disableBigEmoji` set by deployment, explorer `true` enlarged the emoji and `null` restored the small size. `--settings-explorer` checks the inverse account value in both clients.

`--typing` checked Alice's picture and name above Bob's composer. Bob's local choices survived restart while his laptop followed the opposite account settings. Resetting each override restored the account choice and kept his draft. Explicit account switches beat deployment defaults. Clearing the overrides removed the active indicators. `--settings-explorer` checks both switches in Element and Chatrix, including inverse storage for sending.

`--receipt-group` measured three typing pictures at 14 px intervals. A fourth person changed the label to two names and a count. Opening Fern's profile and ignoring Fern immediately removed that name and picture. Unignoring Fern restored both while the same people were typing.

`--element-directory` checks the public room filter against both room names and topics. Element enabled the account switch. One Chatrix device hid both matches across restart while the laptop showed them. Clearing the device override restored the results in the open list. Resetting the account hid them again in both clients.

`--directory-servers` replaces `room_directory_servers` in the explorer and opens the saved directory after restart. Reset returns the picker to the homeserver and keeps configured directories. Forbidden and duplicate entries fail validation.

The explorer edits `Pill.shouldShowPillAvatar` using inverse `Pill.shouldHidePillAvatar` storage, and `useOnlyCurrentProfiles`. `--mention-images` and `--historical-profiles` set device overrides through the explorer, restart and verify the resulting pictures and names in room and thread messages. Removing account overrides in the explorer restores the defaults in both clients. Event links, spoilers, historical membership pictures and the original draft still pass.

`--settings-explorer` checks both profile keys alongside the nine composer and media settings. It writes account values in Element, changes them in Chatrix, reads them back in Element and removes the overrides without losing unrelated fields.

The explorer also edits `showCodeLineNumbers`, `expandCodeByDefault` and `enableSyntaxHighlightLanguageDetection`. `--settings-explorer` checks all three account values in both directions with Element and removes their overrides while retaining unrelated fields.

`--code-blocks` sets each device override in the explorer and checks the rendered gutter, block height or keyword colour after restart. Resetting the account in the explorer restores the default in both clients. Copy preserves the original code, and the 4096 UTF-16-unit highlighting limit still passes.

`--sections` compares the first 40 px heading and 52 px room row in both clients. Willow's manual unread mark shows a solid 20 px counter. Collapsing Favourites moves the count to its heading. Marking Larch unread and then read adds and removes its counter without opening the room.

`--sections` checks Favourites, Chats and Low priority, collapsing headings and switching spaces with an unsent draft. Turning sections off in Element replaces the headings with tag filters in Chatrix. Resetting the choice in Chatrix restores the headings in Element. The same test creates Orchard in Element and moves Maple into it. Renaming Orchard in Chatrix keeps Maple in its section across restart. Cancelling removal keeps the heading; confirming removes it in both clients without losing Maple or the draft. Dragging an empty section below Chats in Chatrix changes its order in Element. Moving Larch there removes its Low priority tag and keeps its unrelated tag.

The room menu can also create a section for a room without opening its chat. In `--sections`, choosing the checked Grove section sends Larch back to Chats. Creating Hazel moves Larch into it. Removing Larch from Hazel leaves the workshop draft in place.

`--sections` checks grouping on two devices. Disabling grouping on one device kept the flat list across restart. A second device still showed Grove. Clearing the device override restored Grove and Hazel without losing the workshop draft, and account reset restored the deployment's flat list. Dismissing Introducing Sections with a device override left the other device's announcement visible.

The explorer also edits `RoomList.CustomSectionData` and `RoomList.OrderedCustomSections` independently. Both devices showed Elm. Moving and renaming a local copy survived restart without changing Elm on the laptop. Independent resets restored the account and deployment values.

In `--element-sidebar`, a local `Spaces.enabledMetaSpaces` map kept Other selected through an account edit. Reset restored the account groups, then the deployment groups. Enabling Home kept the configured Video group on the device with video rooms enabled.

`--room-order` compares all three orders with Element, then uses the explorer to sort one device alphabetically and restore Latest activity with `null`. `--previews` checks the same reset for room-list previews. The preview showed Petals and concealed Magnolia, even after revealing the spoiler in the timeline.

The room list drops quoted text from replies and reads the replacement content of edits. In `--previews` the plain reply shows Seedling. The edited HTML reply shows Dogwood and a spoiler placeholder, without the quote, the old reply or the concealed word.

Element showed `bob: Welcome` even in the two-person DM. Its room name and preview used 15 px and 13 px text with 1.5 line spacing. The shipped list uses those measurements and formats `previewSender` and `previewEmote` separately from `Room.preview`. `--timeline-frame` checks that the personal mod still receives the message body alone.

`--polls` checks incoming and outgoing questions in the room list. Neither the fallback nor the answers appeared. Ending the poll and restarting kept Supper visible. `--stickers` checks the Marigold description in the list and the sticker image in the DM.

`--recent-emoji` captured "You reacted 🌻 to Aster" in both lists. Removing a heart and redacting an older message that Bob reacted to each restored Coneflower. The reaction preview uses the room cache and leaves SDK activity timestamps alone. `--previews` showed Dogwood after the edit, without the quote or spoiler. `--privacy` hid the reaction to Campion when Alice ignored Bob.

The open room keeps its position within its section while other rooms change order. Opening another room, switching spaces, moving the room between sections or filtering it out releases that position. The position belongs to the room-list mod, so each device can keep a different room in place.

Hovering or focusing a joined room shows More Options and Notification options in place of its badge. `--keyboard` tabs through both controls in the shipped and personal lists. `--room-notifications` opens each menu with a pointer and mutes a DM without switching away from the workshop draft.

`--room-rows` compares 72 pairs of rows in Element Desktop 1.12.25 and Chatrix at 1× with Noto Sans. Both kept the first DM at 48 px and the next room at 52 px in compact and comfortable layouts. The focus border used to add 4 px and move the buttons. The ring now leaves the 24 px targets in place. Both text lines started 65 px into the row and ended in three dots, with at least 9 px clear before the badge or actions in both themes.

At 640 px, clicking the grip after a manual wide resize reopened a 205.2 px row in Element and a 205 px row in Chatrix. The earlier 204.3 px result came from clicking during window resize. With no saved width Element opened to 376.2 px and Chatrix kept its 371 px layout limit. The preview still starts 1 px lower in Chatrix. See the [row measurements](docs/element-actions.md#long-room-rows) for the breakpoint, Enter and the remaining differences.

`--layout` saved a 333 px list at 900 px. After restart at 1120 px, the list still measured 333 px and the grip kept its 40% share. It opened a 229 px panel at 640 and a 280 px panel at 768. Selecting Lab kept the chat and `AshTree` draft. A temporary resize in a personal layout left the wide 285 px setting, saved collapse and second device unchanged.

At 640 px, `--keyboard` found that Element Desktop 1.12.25 focused each space's last room and kept the list closed or open at 205.203 px. Chatrix opens the filtered list and returns typing to the current chat. `--layout` used clicks, Enter and Ctrl+1/2, then typed into `AshTree` and `BookmarkHere` without clicking the composer. It repeated the room switches after restart with personal panels and the wide list saved closed. See [the drafts and widths at 1120 px](docs/element-actions.md#typing-after-selecting-a-space).

`--layout` also checked the divider, visible row, room filter, room and account menus, Ctrl+K and Settings across resizes. Escape from Ctrl+K restored typing when its original row had disappeared. Reopening Lab while the room menu was hidden dismissed it before typing resumed.

The bell opens four choices 8 px below the button without shifting the list. `--visual` compares them with Element and dismisses the menu with an outside click. `--keyboard` wraps through the choices and returns focus to the row with Escape. `--element-notifications` reads Element's mute and verifies that Element receives All messages from Chatrix.

[`--notify-replies`](docs/element-controls.md#reply-and-keyword-delivery) compared Mentions & keywords with Element Desktop 1.12.25 on Synapse 1.166.0. Of nine events in each room, five raised banners on both desktops. Replies without a mention or keyword stayed quiet. The feed held five plaintext IDs and no encrypted IDs. Two thread alerts left the room badge at 3. Restart, mute and reset kept unrelated rules and separate drafts. `--thread-activity` verified that reset restored all four muted thread indicators.

[`--thread-read-all`](docs/element-controls.md#mark-all-as-read-across-threads) compared **Threads > Mark all as read** in both directions on Bob's account. Element's single unthreaded receipt and Chatrix's additional per-thread receipts cleared Alder and Birch on both desktops. Ordinary room reads now use `main` and leave both threads unread. Private marks kept the public targets intact. Muting hid the unread indicators on both thread rows without advancing a receipt.

More Options uses the same anchor and keyboard controls. `--visual` compares the five DM actions with Element. `--long-list` clicks Favourited for Grove 00, checks its new section and reopens the menu to verify the switch. `--sections` exercises the shared actions from the right-click menu.

Right-click opens the room menu at the pointer. `--sections` checks that the DM stays in place, Notifications and Back keep the same anchor, and Escape focuses the DM row without switching away from the workshop draft.

Shift+F10 and Menu open that menu at the focused row. List buttons can request their window coordinates for individual keyboard shortcuts with `item_key_action(keystroke, key, true)`.

Move to opens a submenu beside the room menu. `--visual` compares the 200 px panel with Element and clicks New section. Cancel restores the submenu. `--keyboard` enters with Right or Enter and returns with Left or Escape. `--sections` clicks Grove and checks the selected state after moving Larch there.

`--invites` mutes a pending invitation from its bell. After restart the Invites filter shows the saved choice. Match default settings removes the account rule. Both actions leave the invitation pending and the workshop open.

The invitation's More Options menu copies a link, clears a manual unread flag without sending a receipt and opens confirmation before declining. Invitation sync omits room tags, so Rust caches them and refreshes them on menu open and after edits. `--invites` moves Aster through Favourites, Low priority and Wildflowers, checks a remote favourite and preserves an unrelated tag. `--visual` compares both shortcuts and six actions with Element.

`--visual` gives each client a copy of the same seeded homeserver before either reads the DM. In both 1120 px dark windows, Workshop DM's 20 px accent-colored mention icon starts at x=375. The counter shows one at x=399, leaving a 4 px gap. The test checks the icon separately from the counter. `--sections` checks the same pair beside the invitation in collapsed Chats. Expanding Chats removes the badges from the heading and restores the DM row.

Opening the DM clears both the icon and the counter, reduces Home's count from two to one and shows the mentioned message on a highlighted background. `--visual` checks the Home count and message highlight in both themes at both widths. Opening the remaining invitation from Chatrix's Home badge and declining clears the badge without losing the workshop draft. The selected room has a separate edge marker in the list.

`--themes` measures the text color of a link in the timeline. Switching between dark, light and a configured theme changes the link to the corresponding accent. Restart restores the configured color.

`--timezone` sends two backdated events two minutes apart. Honolulu puts them on different days; Tokyo puts them on the same day. The test reads the clocks in both windows, restarts the first, and resets its timezone without losing the draft. It also checks a weekday, Yesterday and Today against the full dates after the deployment disables relative dates. `--settings-explorer` shows the deployment flags without editors.

`--read-markers` follows a public receipt and `m.fully_read` separately on Synapse. With delays set to 3.2 and 7.2 seconds, the marker advanced after 3.53 seconds in view and 7.79 seconds offscreen. Settings and minimising the window each interrupted a pending advance. A second device kept its own delays. `--thread-activity` checks that explicit bulk-read still advances the room marker and thread receipts immediately.

`--element-messages` sends nested text colors from Element into the encrypted workshop. Chatrix displays the outer gold on the bold word and on the text after the orchid span.

With Markdown off, the same journey sends `/rainbow Gardenia` to the room and `/rainbowme sprouts!` to a thread. Element renders the second as an emote. Both have the same eight letter colors as Element's own `/rainbow Hyacinth`.

`--effects` reproduced a lost member mention in `/confetti`. Bob received the draft link and empty `m.mentions`. All six effects now send the selected Matrix ID in the body and `user_ids`. Bob received alerts for all six. Selecting him twice alongside `@room` kept both names in the body and one ID in the list. Demoting Bob from 50 to 49 before he sent `/hearts` kept Alice's ID and dropped only the room flag.

In the encrypted workshop Bob's [decrypted source](docs/element-controls.md#room-mentions) matched three ciphertext event IDs. His desktop alerted for Juniper and Clover and skipped the literal Birch. The DM's escaped link, dismissed suggestions, six unselected effects and `/snowfall` fallback emote all carried `{}` and stayed out of his feed.

The thread composer kept the rejected `/confetti` draft. Neither an incoming custom effect nor a party emoji in a thread animated the room. Turning off chat effects kept the message visible. Linux reduced motion stopped an animation in progress.

Chatrix reveals Element's two spoilers independently, with their reasons. Element receives `/spoiler Elderberry <Bud>` in the encrypted thread and reveals the angle brackets as literal text. `--previews` reveals Magnolia in the encrypted room while the sidebar keeps it hidden. `--room-notifications` checks the native banner contains `Petals [Spoiler]` without the concealed word.

`--receipts` also checks receipt-avatar visibility through device, room-device, personal-room and account overrides. Restart keeps the device choice; resetting each scope restores the next level without losing unrelated fields. A second device stays independent, and shared room state cannot control personal receipt visibility. Public/private receipt delivery remains separately tested.

`--visual` checks Bob's implicit read position on his latest event in both clients. `--receipts` opens his profile from the list of readers and checks the local time. `--receipt-group` shows four overlapping pictures, then three pictures and +2 when a fifth person reads the message. The open list updates and closes when everyone reads the next message.

`--receipts` timed out on Hyacinth even though Synapse had Bob's `m.read` on Hyacinth and `m.read.private` on Coriander. With People open, Alice saw Bob below Marigold at x=496. Closing his profile widened the room. In `receipt-hyacinth.png`, the 24 × 24 `Read by bob` button at (1054, 631) contained 124 cyan pixels beside Hyacinth. The old sample ended at x=794 below the text and found none. The test now checks the button's pixels and position against the named message in both layouts.

All eight `--receipts` checks passed twice on fresh accounts. Bob synced Coriander and Hyacinth while Preferences covered the room. Neither receipt moved until he returned to chat. Alice saw Bob stay on Marigold for the private read and move to Hyacinth after the reset. `--receipt-group`, `--read-markers` and `--thread-activity` also passed.

With **Send public receipts on this device** off, Synapse advanced only Bob's private position after restart. His laptop sent a public receipt that Alice could see. Resetting the first device restored public delivery and kept the draft. `--settings-explorer` checks `sendReadReceipts` in both directions with Element.

With Fern hiding Chat, a replacement mod submitted both read callbacks for Foxglove. Neither the Synapse receipt nor `m.fully_read` moved to that message. Opening Chat restored PrivateDraft and sent the public receipt.

The room and thread now show a hollow circle during a send, a red exclamation on failure and a check on the latest successful outgoing message. `--send-queue` held each request before rejection and checked all three states on retry. `--receipt-group` saw four readers replace the check on Meadow. In Chat beside Fern, the check sat at x=1084 at 1120 px and x=604 at 640 px. A later widget notice left it on Cedar.

`--receipts` also runs against Synapse advertising only Matrix 1.3. With no private receipt support, Preferences hides both switches and the explorer reports public delivery with no editors, even when the deployment requests private receipts.

### 3. Avatars, room images and editable contacts

`--message-sharing` copied Bob's Matrix ID with a private contact name set. Share profile generated links and QR codes for Bob and Alice using only their Matrix IDs. Escape returned to Share profile and kept the room draft. The Element desktop reference placed Share User's 416 × 48 px Copy link button at (352, 469.5). Chatrix placed it at (352, 469).

`--receipt-group` opened Ivy's profile and followed her read position from Brook to Willow without closing the card at 1120 px. At 640 px the card closed to reveal the message. `--avatars` saw Jump to read receipt become available when Bob joined. `--receipts` checked that Alice still jumped to Marigold after Bob read Coriander privately.

`--commands` inserted Bob's mention before selected words and sent both messages with only Bob in `m.mentions`. At 640 px, Enter closed the profile and returned focus to the room draft. A deployment with `MessageComposerInput.insertTrailingColon` off omitted the colon at both widths. `--threads` mentioned Alice from a thread receipt in the room draft and kept the thread open.

`--avatar-commands` cancelled the Home camera, chose a photo and checked that Bob saw no change before Save picture. The saved picture survived restart and opened Alice's profile. `--visual` compares the camera on the 52 px placeholder in both themes and widths.

`--avatar-commands` opened the picture with Enter, rotated the preview and saved the original PNG byte for byte. Escape returned focus to the picture. Changing Alice's room picture closed Bob's viewer and updated her open profile.

`--accessibility` measured Bob's 120 px profile picture at y=112. Send message, Jump to read receipt, Share profile and Mention measured 277 × 40 px at both window widths. `--presence` followed Bob from Online to Away and hid the status for a disabled homeserver. Back kept People open. Close dismissed both cards. `--avatars` returned to the same row at the bottom of the gallery.

In both themes, `--visual` measured the four profile actions at x=817 and y=491, 531, 571 and 611 in both clients. Bob's picture started at x=895.5 in Element and x=895 in Chatrix.

`--roles` rejected 7.5 and saved 75 on Bob's profile without losing custom room data. Alice promoted him with Enter. Bob confirmed his own demotion, cancelled a promotion to his own level and lost the open confirmation when Alice lowered his power. Default restored the room's level of 5.

`--role-order` compares [Roles & Permissions](docs/element-controls.md#room-and-space-settings--roles--permissions) in the encrypted workshop and Lab on one Synapse. In Element Desktop 1.12.25 and Chatrix, `_ivy` preceded `-ash` at 25 and `elm` preceded `Yarrow` at -2. Lab's explicit admin sorted last. Neither v12 creator appeared in the workshop's override lists. Chatrix kept both read-only in All.

Changing Default role from 0 to 5 moved Charlie into Muted and took Amber out of Privileged. Both kept their explicit levels. Bob inherited 5 and could set the topic. His desktop showed the new default. Synapse kept the custom event threshold and the nested extension. Alice searched for `sAGe` and saw Charlie appear in Privileged on promotion. Member set him back to an explicit 0.

With Alice's sync paused, `--role-order` confirmed that a pending promotion could not overwrite a new mute or a change to the default that put Charlie below it. A stale reset of Lab's default left the newer 50 intact. Revoking Bob's edit permission closed his open confirmation.

[`--permission-defaults`](docs/element-controls.md#inherited-and-explicit-permissions) compared Garden and Lab in Element Desktop 1.12.25 and Chatrix on Synapse 1.166.0. At Send messages 50, Bob could react at explicit 0 and sent his draft Iris when `m.room.message` got its own 0. At Change settings 50, both inherited topic writes failed while explicit avatar 0 still worked. Changing `org.example.flower` from 0 to 37 blocked custom messages in Garden and custom state in both targets.

Both clients followed each other's edits. Element's first write added seven explicit event levels in each target. Lowering the defaults to 0 left both topics at 50. Chatrix changed one field and kept Ivy's and Elm's pending reviews. Raising Change permissions to 100 locked out Bob at 50. With sync held, Rust stopped nine stale confirmations before PUT. Synapse rejected both writes delayed past revocation. Refresh showed the saved levels and retry preserved a newer nested field.

After reentry and restart, Garden kept custom 37 and Lab kept 25. Bob at 0 wrote Aster to both explicit topic exceptions. Ordinary and custom message writes and both custom state writes still failed. The four Noto Sans screenshot pairs show Element's inline selectors and Chatrix's separate list.

`--permission-defaults` reproduced a false rejection when a Lab update restored inherited topic 0 after Alice had saved explicit 0. With power events held back, Alice now raises Change settings to 50 immediately in Garden and Lab. Synapse keeps both exceptions. The role tabs share confirmed levels through [delayed sync](docs/element-controls.md#delayed-sync-and-permission-reviews). Refresh showed custom 25 and Bob at 51 across tab changes and kept Ivy's and Elm's pending reviews. In both targets, a revocation delivered by a poll already open at Refresh closed Bob's review before the next response.

Enabling encryption elsewhere made Bob's open Send messages review stale without changing the power event. Refresh showed that `m.room.encrypted` inherited the default while `m.room.message` kept explicit 0. Neither the stale review nor a later one after revocation sent a PUT. A fresh confirmation saved only `events_default: 50`. Matrix still allows a race between the last reads and the write.

Repeated `--permission-defaults` runs passed on the default stack. `--guest-session` let a level 100 guest read the lists and rejected all seven writes. `--room-mentions` changed only Notify everyone from 50 to 0 and back across restarts. In `--join-requests`, People kept the tabs visible and sent no invite or kick after power loss. `--guest`, `--roles`, `--role-order`, `--admin-warning`, `--privileged-picker`, `--moderation`, `--requests`, `--room-settings` and `--addresses` also passed.

`--unban-permissions` timed out once waiting for Confirm unban in Lab after a replacement ban. An unchanged rerun passed in both targets, including the identical replacement and the removed moderator's permission edit. The broader settings and layout checks stay open.

[`--profile-levels`](docs/element-controls.md#name-and-picture-permissions) checked the name and picture permissions in the encrypted workshop and Lab. Chatrix and Element Desktop 1.12.25 followed each other's edits and restored separate overrides after restart. Removing one override made only that field follow the new default. Element could show a refused avatar level of 50 after reopening while Synapse and Chatrix kept 0.

Synapse refused all four Chatrix permission edits after revocation. A fresh review saved each one. With General open, Bob at 50 retried both clients' rejected renames and pictures after Alice lowered each threshold from 51 to 50. Chatrix kept both drafts and reused the upload without repeating the saved rename. The other target, Bob's membership and account profiles and the chat draft stayed intact. Broader permissions and settings checks stay open.

[`--privacy-levels`](docs/element-controls.md#history-and-encryption-permissions) checked Change history visibility and Enable room encryption. Chatrix saved 19 and 21. Element Desktop 1.12.25 saved 47 and 49. Both restored the same power event after restart and recovered from rejected edits. At 50 Bob switched history from shared to public and back. Cancelling either encryption prompt kept each room unencrypted. After confirmation Alice read IrisDraft in Garden and Clover in Orchard. Synapse stored both as Megolm ciphertext. Broader permission and layout checks stay open.

Chatrix now discards encryption confirmations when permission or the join rule changes. With sync held, three join changes and two revocations stopped stale actions before PUT. After Element enabled encryption, Bob's failed attempt to publish history updated Chatrix's encryption state. Alice read Willow before Bob's sync resumed. `--permission-defaults`, `--guest-session`, `--account` and `--room-settings` also passed.

[`--upgrade-level`](docs/element-controls.md#upgrade-the-room) compared Upgrade the room in Garden. Chatrix saved 39 and Element Desktop 1.12.25 saved 43 after Synapse refused each client's pending edit. Both restored the same event after restart, followed the owner's reset and hid Lab's explicit 37. In `--guest-session`, a guest with power 100 read the room version. Rust rejected the permission edit, all three upgrade routes, visiting a replacement and updating links.

At 50 against 51, Element submitted and showed a 403. Chatrix withheld Upgrade. At 50 against 50 both created v12 replacements with matching predecessors. With sync paused, Chatrix stopped stale confirmations after a power change, a competing upgrade or removal from the room. Rust now checks current membership even when the former member can still read state. Advanced upgraded Poppy without join-rule power. Security & Privacy required both permissions. `--upgrade` and `--upgrade-commands` also passed. Broader permissions and layout checks stay open.

[`--address-level`](docs/element-controls.md#main-address-permissions) compared Change main address in Garden and public Lab. Chatrix and Element Desktop 1.12.25 followed each other's edits, recovered from refused saves and restored 41 after restart. Explicit 50 survived a default of 0. Removing the override after explicit 0 restored inheritance. Join rules stayed at 75.

At 28 Bob could create local `birch` and `willow` but Synapse refused publication. At 29 both clients changed main and alternative addresses. Raising the threshold to 30 during four delayed lookups stopped all four Chatrix writes. Each retry succeeded once. Membership, listings and both drafts survived. `--guest-session` rejected all six guest address writes. Broader permission and layout checks stay open.

[`--notify-level`](docs/element-controls.md#notify-everyone) compared Notify everyone in Chatrix and Element Desktop 1.12.25. Cancel kept the original event. Chatrix distinguished inherited 50 from explicit 50, then saved 49. Bob at 49 gained `@room`. Element saved 37 and added eight explicit event defaults. Demotion before Chatrix confirmation with sync held sent no PUT. Synapse refused both clients' in-flight edits. Element retried at 41 and Chatrix at 43, preserving a newer sibling rule and nested data. Both devices reopened at 43 with `@room` available. Broader permission and layout checks stay open.

[`--acl-level`](docs/element-controls.md#change-server-acls) compared Change server ACLs in Chatrix and Element Desktop 1.12.25. Both omitted it in Lab. In Garden, Synapse accepted Bob's ACL changes at inherited 50, explicit 50, Chatrix's 39, Element's 37 and 41 after restart. Each attempt one level below returned 403 and kept the saved ACL. Demotion before confirmation stopped the power edit. Synapse refused an in-flight save and retry preserved newer nested data. Removing the override restored inheritance. Broader permission and layout checks stay open.

[`--widget-level`](docs/element-controls.md#modify-widgets) compared Modify widgets in Chatrix and Element Desktop 1.12.25 in Garden. Cancel kept inherited 17. Chatrix saved only the widget override at 19. Element saved 37 and added seven defaults. A stale Chatrix review sent no PUT. Both clients restored explicit 39 after restart. Raising the threshold to 51 blocked Bob at 50. With sync held, Chatrix stopped add, update and removal before PUT. Synapse refused Element's manager update and open deletion with 403. Restoring 39 let each retry succeed once. Personal pins and load approval remained separate. Broader permissions, integrations and layout checks stay open.

[`--message-levels`](docs/element-controls.md#manage-pinned-events-and-send-reactions) compared Manage pinned events and Send reactions in Garden. Chatrix and Element Desktop 1.12.25 followed each other's edits and restored 39 and 38 after restart. Both recovered from a Synapse 403 on each setting. After Alice removed the overrides, Bob pinned and unpinned Aster in Element at inherited 17 and added a sunflower at 13. Broader permission and layout checks stay open.

At explicit 39 in Chatrix, Bob pinned, unpinned and reacted to Orchard in the Mulberry thread. Raising either threshold to 40 blocked that action even with sync held. A fresh unpin preserved Cedar and a newer nested field. RoomDraft and Willow survived. `--send-queue` blocked reaction retries during revocation and rejected both Add and Resend when the permission lookup failed.

[`--invite-level`](docs/element-controls.md#invite-users) compared Invite users in Garden and Lab on Synapse 1.166.0. Chatrix and Element Desktop 1.12.25 followed each other's edits, recovered from rejected saves and restored 41 after restart. Explicit zero and removing `invite` both showed 0. At 29 Bob invited people in both targets and approved knocks in Garden with `kick` at 75.

Raising `invite` to 30 during a profile lookup reproduced a rejected invitation POST. Rust now rechecks power before sending. With sync paused, the proxy saw no POST for the open form, delayed lookup or stale approval. Ivy's knock and the room and thread drafts survived. Broader permission and layout checks stay open.

[`--space-level`](docs/element-controls.md#manage-rooms-in-this-space) compared Manage rooms in this space in Element Desktop 1.12.25 and Chatrix on Synapse 1.166.0. Both hid Garden's explicit 31, followed Lab's inherited 17, recovered from rejected saves and restored 37 after restart. Removing the override restored inherited 50. Setting an explicit 50 kept it at 50 when the default fell to 17.

At 37 Bob added, suggested and removed Iris in both clients. At 38 Synapse refused removal. Chatrix rejected replaced links, rechecked membership and power during delayed reads, and kept Iris's parent event when only Lab allowed removal. Garden's room and thread drafts survived. `--guest-session` blocked a level 100 guest's edit and removal. Broader permission and layout checks stay open.

[`--privileged-picker`](docs/element-controls.md#adding-privileged-users) compared Add privileged users in Element Desktop 1.12.25 and Chatrix in the v12 workshop and Lab space. Both suggested Charlie and Mint under the same name, Sage. Chatrix selected by keyboard and pointer, removed a hidden pick and kept both IDs and the proposed 37 after a rejected write. One confirmed grant set both levels to 37, preserved a newer nested field and reset the open form to 5. Ivy's and Elm's pending edits survived.

With sync paused, Rust blocked the whole grant after Charlie left or changed level and after Bob's own level or permission changed. Revocation in flight returned 403. Element's inline picker includes invited users and relies on the server to reject excessive levels. Chatrix requires joined members, limits the proposed value and keeps a separate confirmation. With Noto Sans at 1120 × 740, Mint's row measured 636 × 38.5 px in Element and 420 × 39 px in Chatrix. The broader settings and layout checks stay open.

[`--admin-warning`](docs/element-controls.md#reviewing-the-last-administrator) compares the member level controls in Element Desktop 1.12.25 and Chatrix. The v12 workshop and Lab each have one explicit Administrator at 100, a custom 125 and two immutable creators. Privileged and Muted each keep one change. Continue opens the review, Cancel restores the saved level, and Apply sends the reviewed number.

Both clients saved Bob's 73 only on Apply. With nobody at 100, both warned when Bob edited Charlie and again when Bob lowered his own 125 to 117. Chatrix also warned when Alice changed Ash from 125 to 137.

With sync paused, Rust blocked stale edits to Charlie, loss of a second 100 and revoked permission before PUT. Element overwrote Charlie's newer 25 and left Apply available after revocation. Synapse returned 403. Chatrix kept an unrelated 33 and a nested field changed before its final read. A concurrent change after that read can still be overwritten in both rooms and spaces.

[`--unban-permissions`](docs/element-controls.md#unban-with-different-permissions) compares the workshop and Lab on Synapse 1.166.0. At level 50, Bob saw Unban in Element Desktop 1.12.25 with Ban users at 50 and Remove users at 75. Synapse returned 403. Reversing the thresholds hid the button and Synapse still returned 403. With both at 50, the server rejected targets at 50 and 75.

Bob changed both thresholds from 50 to 0 and back in Chatrix. Alice's open settings followed all eight edits. Her changes to 75 appeared read-only on Bob's desktop. Chatrix preserved the encrypted room's level-100 encryption rule, which Element omitted on a rejected edit, and kept custom fields in both targets.

Chatrix closed Confirm unban when either permission disappeared. With sync paused, Bob sent no unban after a revocation, a replacement ban with the same reason or a lifted ban. Synapse rejected both a permission edit and an unban when Alice revoked access in flight. At `kick` 25 and `ban` 50, Bob confirmed again and unbanned Charlie at 49. Matrix has no conditional unban, so a replacement after the final read can still race the request.

`--requests` restored Bob's ability to knock. `--moderation`, `--roles` and `--role-order` passed the profile, command, permission and override checks. The remaining items in the [per-control checklist](docs/element-controls.md#room-and-space-settings--roles--permissions) stay open.

`--identity` kept Alice's profile open on Bob's device across an identity reset. The 20 px Verified badge changed to Verify User. Comparing the new code restored the badge and Bob's signature covered only the new master key. `--accessibility` showed verification as unavailable for a contact without cross-signing keys.

Both DM windows in `--identity` displayed a verification request with the other person's Matrix ID. The sender saw "You sent a verification request" and the recipient saw "alice wants to verify". Both context menus offered Copy link and omitted Forward.

`--roles` muted Bob from his profile and checked that he lost the composer at level -1. Alice used Enter to unmute him after the encrypted posting threshold changed to 4. His composer returned and Synapse showed level 4, even though plaintext messages required level 10.

`--accessibility` wrapped through the profile actions, used Tab to reveal the private contact field, moved through both shared rooms with End and the arrows, then returned to Copy Matrix ID with Shift+Tab. `--avatars` skipped the disabled receipt action before Bob joined.

`--moderation` checked the direct Remove from room, Ban from room and Unban from room actions against Synapse, including Escape, keyboard reopening and each saved reason. The banned profile had no Invite action. `--roles` closed an open ban confirmation on demotion. Restoring Admin did not revive it. `--avatars` replaced Withdraw invitation with Remove from room when Bob joined.

`--bulk-redaction` removed two encrypted messages without removing Bob's join, Alice's message or a message Bob sent after review began. At 640 px, clearing Preserve system messages included the join in the next removal. Reopening then showed no recent messages. Demoting Bob during a separate review closed it without removing Alice's message.

[`--redaction-levels`](docs/element-controls.md#removing-your-own-and-other-peoples-messages) changed both removal controls independently in Element Desktop 1.12.25 and Chatrix on Synapse 1.166.0. Lowering `redact` to 0 left both messages protected from a member while sending `m.room.redaction` required 50. At 50, Bob could remove his own message with `redact` at 100. At 50 for both, he could also remove Alice's.

Rust reads current power levels before removing a sent message, edit or reaction and before each removal in a bulk review. With sync held, four stale confirmations and a failed lookup sent no redaction PUTs. A revocation after the read returned 403. Chatrix kept Mint visible and retry removed it once. Both accounts agreed on all 21 redaction IDs and targets across the two clients.

Element kept stale Remove actions until Bob reopened the menu or edit history. Chatrix updated them live. With several threads cached, `--redaction-levels` reproduced Linden staying in the thread while history showed only Laurel. After the routing fix, both the thread and room preview restored Laurel with the PUT response first and Cedar with sync first. Each last removal closed history and cleared the marker. Element showed blank bodies until reload.

`--edit-keys` kept history open for Birch in the room and Lily in a second thread. Removing those last edits restored Willow and Iris and kept the drafts. After restart, a remote edit removal changed the room preview from Acorn to Oak before the thread opened. `--message-source` checked that removing the intermediate encrypted edit Clementine kept Mandarin and the original in history.

In `--links`, Alice opened an older thread reply by Matrix URI. She could inspect Bob's edit Magnet but could not remove it. Bob removed it remotely. History closed, Lodestone lost its edited marker and the next room message had no thread relation.

Both clients kept the moderator's own-only permission after restart. With Synapse paused and neither permission, Bob cancelled Tulip locally. Magnolia arrived once. The wider Roles & Permissions checklist remains open.

`--visual` measured Mute, Remove messages, Remove from room, Ban from room and Ignore in both themes. Element and Chatrix placed the 277 × 40 px actions at x=817 and y=676, 716, 756, 796 and 861 before scrolling. The captures also check the red text and icons in each row.

`--privacy` pressed Escape on Ignore and checked that Bob's invitation stayed visible. Confirming hid it in the room list and in the second device's bulk invitation actions. The account event kept Ivy's entry and nested fields. After restart, Unignore on the other device restored the invitation and Bob's next message.

The second device had Campion open in the room and as a thread root. Ignore removed it from both views and kept `ThreadDraft` in the open thread. In `--grouped-notifications`, Bob enabled invitation alerts and ignored Alice. Her Hickory invitation produced no room row, desktop banner or sound. After Unignore, clicking the Hazel banner opened the invitation and Bob joined.

The room introduction offers the same picker when the room has no picture and the member can change it. The preview belongs to the room's General settings. Save changes publishes `m.room.avatar` without editing either profile.

Clicking an existing group picture opens the image viewer. `--visual` zooms the 64 px original in both themes at 640 px, checks that message actions are absent and closes with Escape. `--avatar-commands` compares the download with the original Matrix bytes and replaces the picture while the viewer is open. The viewer closes on replacement.

- [x] Add typed media references to room, member and timeline records. Rust should fetch authenticated Matrix media and thumbnails, decrypt encrypted attachments, cache by account and invalidate changed images. Give mods renderable image handles without exposing access tokens, local file paths or arbitrary network access. The live fixture checks the decrypted pixel color, broken-image fallback and rejection of another account's image reference.
- [x] Render user, room, DM and space avatars in the rail, list, header, timeline, mentions, member list and profile card. The shared avatar renderer requests the displayed size. `--reference` checks Element's light and dark fallback colors, `--spaces` checks the rail, and `--commands` checks mention avatars. `--avatars` checks a DM partner's picture, scrolls to the last member of a 48-person room with Synapse paused, and verifies the new thumbnail arrives in place after reconnect. A missing image still opens the member's profile with its fallback.
- [x] Let users preview, upload, replace and remove their own avatar and edit their display name, globally or for a room where supported. Add room and space name, topic and image editing for members with the required power level. Show upload progress and server errors; retain the old image if a save fails.
- [x] Add a people search and contact card with Matrix ID, profile, shared rooms and actions to message, invite, verify or ignore. For **edit contact**, let the user save, rename and remove a private contact label keyed by Matrix ID. Show the ID alongside the label; never publish the label as the other person's display name. Removing a contact must not leave the DM or delete its history.
- [x] Test with two clients: change a profile and room image and see both update live; remove the image and see the fallback; deny a room-image change as an ordinary member. Save a private contact label, restart, and confirm the other account still sees the original name. `scripts/test-synapse` exercises the SDK updates and permissions; `--windows` checks the rendered images and contact label.

### 4. Complete the workflows behind the controls

`scripts/test-synapse --registration` creates an account in Chatrix and restores the same device after restart. `--registration-token` repeats the journey with token-only registration and tries a rejected token before using the valid one. On a delegated homeserver, `--oauth` follows **Create account** to the provider's signup form. The homeserver confirms the new user's Matrix ID and device after returning to Chatrix.

`scripts/test-synapse --sso` cancels a browser sign-in, then signs in through a disposable Synapse CAS provider in Chromium and verifies the restored device. `--oauth` registers Chatrix with Matrix Authentication Service 1.30.0, cancels once, then approves sign-in in Chromium. After the access token expires, Chatrix restarts on the same device and sends its saved draft to the encrypted room. Signing out revokes the refresh grant at the provider.

`--refresh` gives refreshable Matrix access tokens a 12-second lifetime. A peer decrypts a message after expiry. Chatrix then closes with a draft, restarts after its replacement token expires and sends the restored draft from the same device.

`--links` opens a contact from a Matrix URI, cancels and confirms joining an aliased room at a specific event, and returns to the encrypted draft. It launches a URI through the registered Linux handler with Chatrix already running, then opens an event link from a cold start on the same device. It also invites a directory result from another room's context menu and re-invites by Matrix ID from Room info after the invitee declines. `--reference` opens the room and parent-space invitation forms and topic settings from the room introduction.

- [x] **Sign-in and discovery:** homeserver discovery, account creation, password reset, SSO/OIDC and QR login where offered; device onboarding and room/user/event deep links. `--account` follows homeserver discovery and restores the device with discovery offline. `--notification-email` resets a password using a link delivered by SMTP. `--links` creates a DM from Charlie's profile and reopens it without creating another room. `--invites` accepts and declines invitations. `--directory-servers` requests access to one federated room, joins another, leaves it and forgets it across restart. See the registration, QR and room creation journeys above and under Sessions.
- [x] **Rooms and spaces:** create spaces and subspaces, manage children and suggested rooms, reorder and invite; manage aliases, directory visibility, room upgrades and predecessors. Support member roles, invite/kick/ban/unban, moderation reasons and reports with server permission checks. `scripts/test-synapse --spaces` and the live suite cover hierarchy, invites and ordering. `--addresses` resolves aliases from another account; `--room-settings` publishes a space and finds it in the directory. `--roles` exercises promotion and demotion; `--moderation` checks report delivery, membership changes and reasons. `--upgrade` follows a replacement room back to its predecessor and checks the hierarchy after upgrading its parent space.
- [ ] **Messaging:** formatted text and Markdown, emoji, mentions and autocomplete, replies, edits, redactions, reactions, threads, forwards, pins, permalinks, polls and slash commands. Match draft, read/unread, retry and cancel behavior. `scripts/test-synapse --element-messages` checks that an edit from Element updates Chatrix and that a Chatrix reply lands in the original message's thread in Element. `--threads` opens a thread alongside its room and receives a live reply. After restart, Ctrl+Enter sends the two-line draft to its original thread and leaves the room draft untouched.

[`--edit-pages`](docs/element-controls.md#edits-across-historical-pages) reproduced Alder winning after Cypress was removed, although Birch and Cedar were one millisecond newer. After two backward pages and **Earlier edits**, the timeline and history agreed on the larger event ID at the tied timestamp. Pine from a different sender stayed out. Removing the last valid edit restored Redwood without its marker. Delayed encryption keys remain untested here.

`--edit-pages` also reproduced Hemlock outranking Cypress in Message edits with valid `m.new_content` but no outer `msgtype`. History now rejects Hemlock and keeps Birch when its real event arrives on the next page with the same ID. When the proxy stripped `msgtype` from Spruce, the source viewer stayed closed and confirming Remove sent no redaction. `--message-source` matched the encrypted and decrypted edit IDs. `--edit-keys` kept both drafts and concealed spoilers, then restored Oak after restart when Acorn was removed.

`--edit-pages` reproduced **View source** jumping from Cypress to Newest behind Message edits. Cypress now stays at y=116 through Escape, an Earlier edits retry and Close. Removing each replacement showed Birch, Cedar, Alder and Redwood at y=115 in one run. Adding and removing Elm kept the same event selected without a new `/context` request. ForestDraft and WorkshopDraft survived. After inspecting Spruce on a fresh permalink, Return to live reached Newest.

`--room-mentions` compares [room-wide completion](docs/element-controls.md#room-mentions) with Element Desktop at 1120 and 640 px. **Notify everyone** changed only `notifications.room` and survived restart. With ordinary message alerts off, Alice received Bob's selected mentions at 50 and 51. A forced room flag at 49, demotion before sending, a literal `@room` and a disabled room mention rule all stayed quiet. An edit that added the mention alerted once. Matrix omits token positions, so editing a sent message with several possible matches requires selecting the intended one again.

After restart the room and thread drafts kept their selected mentions. The dismissed suggestion stayed literal, including on edit, where Element converted it to a pill. In the encrypted workshop Alice's desktop notified her after decrypting the selected room, thread and `/confetti` mentions. Both literals stayed quiet. Synapse saw the thread relation and ciphertext. With generic encrypted alerts off, all five messages stayed out of the server feed.

`--room-mentions` also changed the selected offsets without changing either draft's text. Clearing the room and thread selections kept both events out of Alice's feed, even when an old restore callback ran late. Fresh selections worked after reloading the mods. Both multiline edits kept the second-line `@room` and put the room flag only in `m.new_content.m.mentions`. Neither edit alerted Alice again. Selecting `@room` in `/confetti Congratulations @room` notified Alice at 50. A literal and a selection followed by demotion to 49 stayed quiet.

In `--room-mentions`, a personal mod moved and cleared `@room` while Bob edited Birch in the room and Maple under CedarRoot. The text stayed identical and Confirm showed the new offsets. Synapse stored `m.replace` against each original event with empty `m.mentions` both outside and inside `m.new_content`. Clearing in the change or Ctrl+Enter handler and losing power from 50 to 49 also kept both edits out of Alice's feed. At 50, selecting again notified Alice. Adding her member link kept the room flag only in `m.new_content` and listed just Alice in the outer mentions.

`--draft-send-races` reproduced the loss of both `/plain` drafts and both pending edits when only their selected `@room` offsets changed during the permission check. After the fix, the room kept `[]` and the thread kept the second token at UTF-16 offset 27 in the composer and 20 in the edit. All four survived a room switch and restart. Bob typed more during a rejected edit and retried it against the original thread reply. A rejected attachment kept `Lime.txt` and one copy of its caption after he cleared the selection. Only explicit retries sent those changes.

Bob then submitted `Spruce @room @room` with both tokens selected and re-entered the same draft before acceptance. The second copy and the text he typed while editing Spruce survived restart. Unchanged submissions cleared and stayed empty after restart. Of the eleven new message events, Alice's feed contained exactly the two initial sends, the later selected thread reply and Spruce. All five replacements, the later room literal and the attachment stayed quiet.

Typing `!` immediately after opening the Canyon edit appended it after `@room Meadow` on line two. Shift+Enter added line three. The replacement kept the mention without a second alert. All 19 `--edit-keys` checks passed, including returning to RoomDraft and ThreadDraft independently.

`--large-drafts` exercises the room and thread composers and edits with 147 member links, emoji and two `@room` occurrences. Full token objects exceeded the component bridge's 1,024-key budget. [Compact spans](docs/mods.md) restore up to 1,000 tokens and 65,536 UTF-16 code units together with the selection. Larger or rejected snapshots keep the original text and offsets for recovery. Copy the full text before discarding the draft or cancelling the edit. The clipboard carries member links but no room alert selections. The bridge still limits strings to 1 MiB per call.

The companion checks passed with the default worker stack. `--drafts` and `--keyboard` restored the right room draft after a mod change. `--edit-keys`, `--message-selection` and `--threads` kept the two composers independent across edits and restarts. `--formatting` preserved a mention through Undo and Redo.

The room editor starts 42 px from the left in both encrypted and unencrypted rooms. Emoji and More stay together. The paperclip moves into More when the room is at most 500 px wide or the thread is at most 400 px wide. Chatrix keeps Send and the Markdown formatting button. Its native recorder works in narrow panels, and threads can post polls. Element hides both of those actions in narrow threads.

`--accessibility` opened More with People visible, checked all six actions in order and closed the menu with Escape. Alice typed Calen, resized across the 500 and 501 px boundary, then typed dula without refocusing. Bob decrypted Calendula. `--element-media` played a voice recording in each direction and checked the video poster and playback in Element.

`--formatting` checks Bold and Italic in personal room and thread composers, with menu and keyboard activation, toggling, combined styles and Undo/Redo. It reads the sent Matrix HTML and thread relation, restarts with the room draft intact, and disables both menus through the Markdown preference. The native selection operation retains mention tokens and handles emoji offsets.

The same journey checks Strike-through and Code, pointer activation, End and Escape. Inline code preserves embedded backticks, multiline text becomes a fenced block, and both forms toggle back to plain text. The sent replies keep their thread relation and the room draft.

Insert link places the caret in the address. `--formatting` enters a URL, removes the selected link through the menu and restores it with Undo. The sent HTML retains its label, address and thread relation. Closing the menu cancels pending menu focus so it cannot steal focus back from the draft.

Quote prefixes each selected line and splits partial lines from surrounding text. The same journey checks a multiline selection, one-step Undo/Redo and the resulting thread message. The native `prefix_selected_lines` test preserves a mention beside an emoji and restores its original position on Undo.

The formatting toolbar and shortcuts use the same action path. `--formatting` checks current-word caret restoration, whitespace-only selections, separate emphasized paragraphs and a sent formatted mention through Undo/Redo. Multi-paragraph emphasis containing mentions now uses one native edit transaction. The journey restores both original paragraphs with one Undo and checks the redone message's emphasis, mention and thread relation. `--element-composer` passes the existing typed-wrapper, emoji, code, link and quote checks.

The selection bar uses native text geometry in both replaceable composers. `--formatting` selects text by keyboard and drag, measures its 28 px buttons above the selected word, applies Bold by pointer, undoes and closes with Escape. The thread bar follows a window resize, remains inside the window and sends the selected text as an italic reply while preserving the room draft. Its six SVG icons follow the theme. End, Home, Right and Enter navigate and activate the focused bar; Escape returns to the unchanged draft in dark mode. `--element-composer` measures the same six 28 px buttons above a selected word in Element and sends italic text after Right and Space activate its control. Both journeys check a partial multiline selection: the bar sits above the first selected line at the left edge of the full selection, including its later lines.

The passive selection bar handles navigation keys only while one of its buttons has focus. Collapsing a copied selection keeps typing and Enter in the native editor. The formatting journey checks the visible text and received message without another pointer click. Editor wrappers keep stable IDs as popup controls change.

The room composer grows with its draft through content-sized layout blocks. `--formatting` uses a personal composer to check explicit newlines, soft wrapping, a twelve-line paste, scrolling to both ends, 36 px text and a 640 px window. Restart restores all twelve lines; sending delivers them and restores the original compact height. Native tests check the caret after pasting into a height-limited editor and clearing it. `--layout` passes sidebar resizing, personal layout reload, independent devices, narrow navigation and scroll-anchor restoration.

`--thread-activity` marks two threads read without opening them, checks both receipts on Synapse and restarts with the room draft intact. **My threads** finds replies and older threads started on another device. Reading someone else's thread does not add it.

`--commands` completes a member mention and checks Bob's avatar in the picker, in the draft and after restart. Bob receives the linked Matrix ID and `m.mentions`. `--threads` checks a completed mention on a thread reply. The live suite decrypts an image with a mention in its caption.

All 15 `--links` checks pass. Clicking a plain ID in Bob's message opened Charlie's profile. Clicking a room alias in a thread opened Juniper's public history with a linked user ID. Closing it restored the thread without joining. A `matrix.to` mention opened Bob's profile and a `matrix:` link returned to the encrypted workshop draft.

All 16 `--message-selection` checks pass. A drag inside a linked Matrix ID copied just those characters. Selecting the surrounding words copied the full ID in place. The 12 `--visual` pairs check Element's link colors in the welcome message in both themes and widths.

`--mention-images` measures Bob's blue picture beside a received mention and the workshop's pink picture inside a thread reply. Both disappear when Element disables mention avatars. A Chatrix device override restores them across restart; resetting the account restores the switch in Element.

`--historical-profiles` compares Marigold before and after the sender changes her name and picture. Switching to historical profiles in Element restores the old sender in Chatrix's room timeline. The thread keeps the current sender and the membership notice keeps its old picture. Restart preserves the device override and the room draft.

`--visual` checks Bob's sender color in Element and Chatrix, then opens his profile from his name. In Modern layout at both window sizes the name, message and room introduction line up. The mention highlight extends 64 px into the avatar column. `--timestamps` checks the compact and IRC layouts independently.

The 30 px sender picture ends where the mention highlight starts. `--visual` compares the picture, name, highlight and receipt in each DM capture. The default line is 26 px high, including 1 px above the text and 3 px below.

Opening Saffron by permalink shows Juniper's earlier name and blue picture even though neither membership change is in view. Chatrix reads the member state from the existing `/context` response. Switching back to current profiles shows Sorrel in pink.

`--message-selection` copies parts of two messages in display order. It quotes a word at the saved room caret and a formatted reply in its own thread. The peer receives both edits, and the room draft survives the thread send. Whitespace can be copied but not quoted.

The same journey pins, unpins, reacts to and forwards a thread reply. Bob receives the forward in the encrypted workshop. Alice edits a multiline reply and removes it with a reason. The edit targets the reply's original event ID. Both drafts survive.

Forward lists recent chats first. Search narrows the list by name, alias or room ID. In `--roles`, restricting encrypted sends disabled Send while the picker was open. Clicking the room name after the restriction lifted opened the destination without forwarding. Enter on Send in `--pins` queued one copy and disabled that destination.

Room messages, thread replies and pins share the replaceable `mods/forward` dialog. `--pin-media` installed a personal dialog and forwarded Note.bin from outside the loaded timeline. In `--pins`, the preview concealed Violet after a timeline reveal and followed the visibility of the Fern photo. Clicking outside returned to pins. Unpinning the original dismissed Forward without sending another copy.

In `--long-list` both clients showed 20 Forward results and a 502 × 44 button for four more. Enter expanded the list without sending. Up and Down wrapped through the 24 rooms. Searching by Matrix ID found both DMs. A second Grove 13 appeared while the first was highlighted. Enter twice sent one Cypress copy to the original Grove 13. Escape returned typing to GroveDraft. Reopening Forward and clicking the button revealed five more rooms.

At 1120 × 740, Forward on Branch placed Close at `(816,58)` in both clients. Chatrix's first Send measured 74 × 32 at `(732,285)`. Element's measured 73.94 × 32 at `(732.06,284.5)`. Clicking Clear search restored Workshop DM.

The Forward preview follows the message layout. In Bubbles, Branch started at x=653 in Chatrix and x=652 in Element, with the sender's 30 px avatar on the right. In IRC, the 14 px avatar started at x=351 and the name at x=370 in both clients. The message started at x=451 and x=450 respectively.

In `--mention-images`, both copies contained `m.mentions` for Bob and the room. Neither included the forwarding account or an unrelated user from the original metadata. Forward showed Bob's picture, respected the device override on a room link and kept a revealed spoiler concealed. Element's rounded mention labels still differ from the inline links in Chatrix.

In `--addresses`, Bob found Encrypted workshop by its alternative address in Ctrl+K and Forward after Alice cleared its main address. Deleting the address removed the result from the open dialog. In `--roles`, the same room showed Lab beside its name while Send was disabled.

`--location` forwarded two locations from the encrypted workshop into a DM. Synapse stored both as `m.pin` without a source relation. The named pin kept `Sundial`. The device location kept its coordinates and dropped the original sender's `My location` description.

`--code-blocks` measures the indentation and blank lines of a formatted Python block in the room. A thread reply without a language label keeps its indentation through nested HTML. Copying either block preserves its original text, including angle brackets, emoji and the final newline.

`--send-queue` makes Synapse reject new messages in a room and its thread. Cancel removes the failed message locally. Once the owner restores sending permission, Retry delivers the other message once, with its original thread relation or as an ordinary room message.

Revoking posting permission replaces both editors with a read-only notice. `--roles` checks that Bob can still react in an encrypted room and that his draft returns with posting permission. `--send-queue` checks this in an unencrypted room with two replies open. Both Confirm buttons disappeared, and restoring permission recovered both replies and both drafts without sending them.

`--room-loading` checks the connection warning above the composer at 1120 and 640 px. A message queued offline survives restart. A homeserver resource limit replaces the warning and keeps the message queued. The first successful sync releases it once.

The same journey rejects a thumbs-up reaction on a thread reply and on a room message. Resending from each message's menu delivers one reaction to the original event and preserves both drafts.

The rail shows a red `!` for these failures, including in a muted room. `--send-queue` checks the alert beside the room, in Unreads and on the collapsed section. A personal rail still opens the failed room after restart. Cancelling or successfully retrying clears the alert and keeps the muted bell. Rust observes the SDK queue and restores parked failures without relying on an open timeline or mod.

`--send-scroll` checks the viewport after sending from older history, a manually scrolled room and a thread. Disabling jump on send in Element leaves the old message in place in Chatrix. Enabling it reveals the new message. A room send while reading a historical thread reply has no thread relation.

`--link-previews` serves three pages to Synapse and checks which titles appear in the timeline. Encrypted rooms send no preview request before opt-in. The journey expands and collapses the cards, hides one event across restart and resets the device and room choices. It also hides a thread reply's card while its root's card remains visible.

Turning off account link previews on a second device hid the first device's open card. A local override brought it back. Account reset removed only `disable` from `org.matrix.preview_urls`, preserving a nested field and the local override.

All ten `--link-previews` checks pass. The explorer showed different global and room values in both directions. Clearing the room override updated the open card. Encrypted previews had only a device editor. Deployment and homeserver opt-outs locked both keys. `--settings-explorer` exchanged account edits through `org.matrix.preview_urls` with Element and checked the inverse flag after each write.

`--roles` uses `/op` to grant the default moderator level and a custom negative level. A member's attempted promotion fails. Cancelling `/deop` keeps the member's own admin level; confirming removes the override and preserves the room's other power levels.

`--invite-warning` cancels `/invite` for a private profile and checks no invitation arrived. Sending the retained command again and confirming delivers the reason in the membership event. Returning to the encrypted workshop restores its draft. `--discovery` cancels an email invitation with the identity server disconnected. Confirming connects to the reviewed server and creates `m.room.third_party_invite` in the chosen room.

`--discovery` also invites Orchid from the Potting shed menu while the workshop stays open. The directory receives the selected room ID and address only after confirmation. The workshop draft survives. With `UIFeature.identityServer` off, the menu and `/invite` reject email addresses but the form still accepts Matrix IDs.

Element saw Chatrix's account opt-out for invitation warnings and turned warnings back on. With a local opt-out, only the first device invited Mint without prompting after restart. Resetting that override restored the prompt for Sage. The test checks the actual invitations on Synapse.

`--avatar-commands` changes the account picture on the rail and the room picture on a peer's screen. Cancelling the native chooser leaves the room picture alone. Changing the room profile by media URL preserves its name, a custom membership field and the account picture.

`--upgrade-commands` checks `/upgraderoom` from an ordinary member and an owner. Cancel keeps the version 11 room. Confirm creates a version 12 replacement with the requested additional creator, an invitation and a link to the predecessor. Returning to the workshop restores its draft.

The room list, rail counts and Ctrl+K skip old chats once a joined successor links back to them. In `--upgrade-commands`, Bob still saw Myrtle while invited. Both accounts saw only Myrtle Garden after joining. Back reopened the old thread. Redacting the upgrade restored both entries and kept the old conversation read-only.

Both editors in the old room showed the replacement notice. Enter on the thread link accepted the invitation. Back restored the old thread. Clicking the room link reopened the new room at its creation event with `NewDraft` intact. The links fit at 640 px and with 36 px text. Redacting the upgrade removed both links and kept the old room read-only.

`--polls` cancels a poll in the thread composer, posts another, votes for Fern and ends voting from the reply menu. The peer receives the thread relation and the final result. Both composers keep their drafts.

`--poll-buttons` hides Poll in Element and both Chatrix composers. A Chatrix device override survives restart without changing Element. Resetting the account override restores the deployment default and preserves unrelated account data.

The Threads button in the room header opens and closes the right panel. `--thread-activity` checks the header's red indicator and screen-reader label for an unread mention. Reading the reply clears both.

The header uses 32 px buttons with 24 px icons and 12 px gaps. `--accessibility` opens Search with the mouse, opens Room info by its screen-reader action and checks the active colours for People, Room info and Threads. `--visual` measures the header at both widths in light and dark. The member count uses the same compact numbers as the rail and keeps the full number in its accessible label.

The room title fills the 63 px above the header border in both clients. `--visual` clicks near the top and bottom of the title to open and close Room info in the DM and encrypted room at 640 and 1120 px, in both themes.

`--visual` set the topic to Wildflowers and gave the workshop a long name. At 1120 and 640 px in both themes, the title pixels ran from y=24 through 41 in both apps. The first letter sat within 1 px of Element's distance from the avatar. Both names ended in an ellipsis. Wildflowers appeared in the group introduction and Room info.

Element Desktop uses 17 px semibold text and leaves 6 px before the history icon and 64 px between the icon and the first action. Chatrix keeps Search where Element has two call buttons, so the name has about 44 px more space. When Room info leaves just 74 px for the title button, Chatrix limits its right padding to a quarter of that width so the name and history icon still fit.

Removing the details slot from a live layout at 1120 and 640 px left a plain title, the history icon, Search and the avatar shortcut. The group introduction still showed Wildflowers and the composer kept `HomeBadgeDraft`.

`--room-settings` checks that Bob sees Alice change the join rule and history visibility independently. `--visual` compares the size and colour of the shared-history icon beside the encrypted room name.

`--identity` checks the DM shield before and after an identity reset and a fresh verification. `--recipients` checks that a verified contact's new unsigned session replaces the shield with a warning and that the group header has neither icon. In the open DM details the red Untrusted badge appeared alongside Unencrypted.

`--presence` checks the 8 px dot on the room list and header avatars. It follows the other person's Online, Away, Busy and Offline states. The deployment can hide both indicators for a specific homeserver with `enable_presence_by_hs_url`.

The room list replaces the dot with a 16 px badge for low priority, video or public rooms, in that order. `--presence` checks the badge as priority and join rules change. `--element-sidebar` checks the camera on Studio.

`--visual` checks that both clients show "alice invited bob" and that Chatrix aligns the invitation with the creator. `--reference` expands and collapses the creation summary beside People, then checks the encryption and history badges in Room info. `--moderation` checks the visible removal, ban, unban and invitation withdrawal notices and their stored reasons. All six `--membership-events` checks passed, including independent resets and a second device.

Room info opens with the topic expanded. In `--reference`, collapsing a long topic left two lines and hid Edit in the panel. Expanding it restored the last line, Edit and the original position of Favourite. The timeline kept its own Edit action.

`--accessibility` clicked Search in Room info and typed Peony without clicking the input. At 1120 px the panel stayed beside search. At 640 px it disappeared to expose the Close button. Clicking Close restored Room info and kept the Calendula draft.

The collapsed summary and membership notices use 14 px pictures. Expanding hides the summary picture and text. In both themes at 1120 and 640 px, `--visual` measured Bob's receipt 2 px above his join picture in both clients. Chatrix's invitation and join pictures start 21 px apart. The join picture opens Bob's profile.

Ban notices hide the affected name until the reader selects "a user". The reason stays visible. Selecting the name hides it again. Each ban has its own reveal state, which clears on changing rooms or loading a different timeline.

The room introduction uses a 24 px heading with 30 px line height and emphasizes the room name in the first paragraph. `--visual` checks the secondary text colour in both themes, compares the 28 px gap above the invitations and opens Bob's profile from the 52 px DM avatar at 640 px. `--reference` opens the topic editor and both invitation forms. The space and room buttons measured 148 × 40 and 220 × 40 px.

`--visual` measures the encryption cards in both themes and widths. The cards use a 15 px title and 13 px detail text. Hovering over the encrypted room card shows its time in the left gutter without moving the introduction. `--room-settings` opens Security & Privacy from the warning as the owner and checks that the other member has no enable action.

The room and thread composers show a crossed-out lock beside unencrypted drafts. `--formatting` found both warnings with a personal composer and the thread open. `--room-settings` kept Bob's draft while Alice enabled encryption. Both warnings cleared, Bob read the next message and Synapse stored ciphertext.
- [ ] **Media and search:** attach by picker, paste or drop; preview, caption, send, cancel, retry and download images, files, audio and video. Add gallery, voice messages, stickers, location sharing, room and global search, jump to result and local encrypted-history search. `scripts/test-synapse --element-media` verifies an encrypted image round trip with Element Desktop, including the native picker, caption and decoded pixels.

`--image-viewer` paired 16 captures at 1× with Noto Sans. At 1120 × 740 the 1600 × 900 image painted at 1064 × 599 in Chatrix and 1064 × 598 in Element Desktop 1.12.25. At 640 × 740 both painted 608 × 342. The large portrait held at 362 × 644. Small pictures still enlarge to 2×. Wheel zoom kept Elm's marker at 540,389 and dragging moved it to 625,354. Redacting Fir closed the viewer and removed access. See the [measurements and remaining differences](docs/element-actions.md#image-viewer).

`--attachments` also covers dropped and pasted files, image paste, downloads and older files in the gallery. In the viewer, rotating an encrypted image leaves the downloaded original unchanged. With autoplay off, `--gif-autoplay` plays a GIF reply on hover or keyboard focus and checks that the room image stays still. The viewer's timestamp jumps to that reply, and Image options copies its permalink.

When Bob lost posting permission, the voice and location forms closed. The native picker was still open when Alice restricted posting again. Choosing a picture and pasting one while read-only left `Seedling.txt` and its caption intact after Alice restored permission.

With `Ledger` staged in the room, Bob pasted an image into the thread, dropped `Hazel.txt` on its replies and pasted `Chestnut.png` from the file manager. The two composers kept their own attachments and captions.

`--search` finds two offline room matches with a shared neighbour and jumps to an older event among 65 messages. Searching all rooms finds Amber in two plaintext rooms and one encrypted room. The device-only search finds both neighbours of an encrypted hit with Synapse paused; opening it restores the draft. `--search-index` enables persistent indexing after receiving a message, stops Synapse, restarts Chatrix in another room and finds the message there. Removing the index keeps the draft and encrypted history.

While the Amber results were open, `--search` ignored Bob from a second device. His encrypted and plaintext matches disappeared along with their context. Alice's match stayed visible. Unignore restored both matches without another search.

In `--search`, redacting the edit Copper Sycamore restored one match for the original Amber Sycamore. Redacting the original and the encrypted neighbour Foxglove left Sequoia and Persimmon in the open Amber results. Device-only search dropped Zinnia and the shared neighbour Dahlia after reconnecting. The deleted text disappeared from the accessibility tree. Both queries stayed in place, Synapse received no further search requests, and opening Sequoia and Aster kept the drafts.

[`--search`](scripts/context_edits_journey.py) also opens Cypress from another room by device search. Removing Cypress keeps the live edit Chestnut. While Chatrix is paused the laptop removes Chestnut and sends Juniper and Walnut. The test checks that Walnut wins, then removes both edits and checks Hemlock in history, the timeline and room search. After paging forward and returning to live, the original permalink still shows Hemlock. Across two pages of edits, removing Elmwood keeps Hemlock, removing Hemlock restores Birch and removing Alder keeps Birch. Removing Birch restores Redwood without the marker, including after restart. Removing Redwood clears its accessible search result. Both room drafts survive and Synapse sees no extra search requests.

[`--edit-pages`](scripts/edit_pages_journey.py) kept the search hit highlighted through a failed parent read and a stale Cypress response. Both drafts survived. The Maple permalink recovered Hazel on retry and Walnut after a room switch. A delayed Aspen response could not replace Willow. Removing Maple during another read kept it out of the timeline and room search. After the [bounded retries](docs/element-controls.md#edits-across-historical-pages), recovery needs another timeline update or subscription.

With Synapse paused, `--search` measured one 30 px picture for Bob's five messages in room search. Device search showed the Encrypted workshop heading, date, Bob's cached name and picture, and `Ultramarine Aster` between Lupin and Dahlia. End scrolled the final context row into view and showed its clock.

`--search` highlighted both Scarlet matches for `sCaRlEt`, showed the clock on hover and opened Aster by clicking the highlighted word. In `--visual`, Welcome matched Element's dark `#129a78` and light `#007a61` highlights at both widths.

`--search-index` measured the mention background around Welcome in Workshop DM, first in the offline index and then in homeserver-only results. Both kept the green mark on the search term.

`--membership-events` found a removal beside Welcome and a profile picture change beside Parsley. Enter highlighted the picture change and kept the draft. Revealing a banned name in the timeline left it concealed in the search preview and its accessibility label.

`--search-index` found Myrtle between a topic change and a history visibility change in the open room, after an offline restart and on the homeserver with local indexing off. All three searches counted just the message.

The same three searches found Mallow between an invitation and a ban. They showed who was invited and kept the banned member and reason out of the results.

Offline and homeserver search showed the join and name change beside Welcome in Workshop DM. With the workshop selected, a DM override hid both notices. A new search started with both hidden. Resetting the override brought them back without submitting the query again. `--membership-events` also checks an open all-room search while another client hides and restores the picture change beside Parsley.

The paired captures also show the 84 px search header, 40 px icon tile, red Close icon and a separate mention background. The last line ends 18 px above the bottom. Chatrix keeps the query editable and moves the scope button below it when the search panel is narrower than 520 px. `--previews` highlighted both matches in `A+b <br> & a+B` on one line and kept spoilers hidden.

`--previews` found the edited reply `Dogwood [Spoiler]` in room and all-room search without its quotation. The combined search returned one match and opened the edited reply in the timeline. After revealing Magnolia in the timeline, device search still showed `Petals [Spoiler]`. The neighbouring message also kept its spoiler hidden in the window and in the accessibility tree.

`--threads` hides a reply's image preview, restores the room setting and downloads the PNG from the reply menu. Its bytes match the original file. The room keeps its own staged attachment and caption.

`--search-index` also measures the interval between history requests while changing it in **Manage message search**. A new encrypted message increases the searchable count by one. Restart keeps the interval and reset restores the default.

All 23 `--search-index` checks passed with a disposable profile. Damaging the encrypted workshop index left chat and in-memory search working. Under **Message search > Advanced**, **Reset search index** opened a separate confirmation. Cancel kept the key and every index file byte for byte. Reset rejected a blocked key path and a stale confirmation after the key changed.

After a fresh confirmation Chatrix restarted with the same Matrix device, Outside space, `LavenderDraft` and 650 ms interval. The crawler completed four rooms. With Synapse stopped, another cold start found both `Ultramarine Foxglove` and `Wisteria`. Rust tests covered denied cleanup, changed preferences and a second device store. [Element 1.12.25](docs/element-dialog-checks.md#security-and-privacy) re-enables indexing in place. Chatrix still asks before saving an encrypted index and checks for failed opens at startup.

If a room fails to load or write during the rebuild, the SDK retries stored history on the next start. Coverage remains open for individual event lookup errors and for history missed when a temporary storage failure clears without a reset.

`--search-index` checks that the explorer reads cached badge choices, so a stopped homeserver doesn't block device settings. After a cold start offline, the explorer changed `crawlerSleepTime` from 650 to 875 ms. Both editors restored 3000 ms. Removing the index locked editing and kept the draft.

Disabling `enableEventIndexing` deleted the saved index and key. The encrypted workshop still received Coriander. Reset restored in-memory search and found Rosemary without recreating the index on disk. `--search` also opened a pin outside cached history and returned to live messages.

`--element-media` also receives a sticker in a DM with previews disabled. Chatrix shows its description until the user reveals it. Forwarding it to the encrypted room displays the same sticker in Element. In `--stickers`, the thread shortcut opens the empty picker. The integration manager installs a picker without loading it. After cancellation and two selections, the recipient sees one `m.sticker` in the thread and one in the room, with independent drafts intact.

Alice restricted Bob's posting twice, first during sticker review and then with the picker window open. Each time the picker closed. Restoring permission brought back `Parsley` and the room still contained just the two earlier stickers.

Restricting only `m.sticker` kept text available. Forward showed Retry for the DM and Send for the encrypted workshop. Restoring permission and retrying delivered a single Marigold copy.

`--audio` plays an encrypted WAV attachment on the receiving device, records its 625 Hz tone, pauses and resumes playback, and switches rooms while paused. `--element-media` records a voice message through Element's composer and checks the 810 Hz microphone tone at Chatrix's audio output. In the other direction, Chatrix cancels a recording, records again, listens before sending, and Element plays the 725 Hz tone from the encrypted voice message.

All 14 `--audio` checks passed. The room player expands two amplitudes to 39 bars. Paused progress survives restart on the listening device only. A thread voice reply with no samples shows a flat baseline and a moving progress color. Space plays and pauses it.

Element 1.12.25's `RecordingPlayback.tsx` pairs the timeline waveform with `LegacySeekBar.tsx`, whose arrow keys move five seconds. Chatrix uses the same slider for voice messages in joined rooms and public history. In `--guest-session`, an unjoined guest sought to five seconds in an Opus recording. Rust rejected a stale route, a stale media handle, hidden audio, an ignored sender, a replaced source and a redacted recording.

Synapse could still return an old public event through `/context` after the room switched to members-only history. Chatrix now checks `/messages` too. `--guest-session` confirmed that the change blocked both Seek and Resume and cleared the paused position. A missing media file also left no position to resume.

The device saves a digest of the recording source with each voice position. Rust tests check that a metadata edit keeps the time, a different recording starts at zero and clearing a room leaves other rooms alone. Previews discard old positions that have no source digest. A rate limit or server outage allows another attempt, but a 403 blocks the recording.

In `--audio`, Right before Play left the voice message paused at five seconds. Both arrows stopped at the ends. Dragging while paused moved the waveform to six seconds. After a room change and restart, Resume played only the 870 Hz tone. A second device played both 455 and 870 Hz. Listening to the end cleared the saved position.

Dragging the idle slider updated the room and thread together. Right during a thread reply kept it playing. After an edit, seeking played the replacement's 660 Hz tone and used its decoded nine seconds despite a three-second label. `--pin-media` checked that reopening the pin list preserved voice playback and that Files still played the recording.

`--video` sends a captioned MP4 in the encrypted workshop. The sender sees its first frame before sending and the recipient sees the decrypted preview before opening mpv. The recipient pauses on blue and seeks to yellow. Switching to the DM closes the video window. With autoplay enabled, the clip advances in the timeline without opening an audio output. A device opt-out survives restart, and hiding the event's media removes the moving picture. `--element-media` checks the poster and plays a five-second 480 × 270 WebM sent from Chatrix in Element Desktop.

`--location` posts a labelled pin in an encrypted room. It rejects an invalid latitude, checks the recipient's OpenStreetMap URL and keeps the sender's draft. `--threads` checks the coordinates and thread relation on an unlabelled pin. The Linux location journey uses a private D-Bus portal with known coordinates. It denies a request, checks that cancelling a pending lookup disconnects, discards a reviewed position, then posts a fresh fix to the encrypted room. Native device-location providers on other platforms remain open.

- [ ] **Integrations:** exercise widgets, integrations and bridges, including their permission prompts. Verify what a widget can do after the user grants or denies permission.

`--widget-permissions` checks load approval and revocation in both Chatrix and Element. Extensions opens the reviewed site in a separate window. Replacing the state event closes it. A peer decrypts the message type the user approved; the widget receives an error for the deselected type and another room. An OpenID denial creates no token, and the service verifies an approved token with Synapse.

On Linux X11, **Load widget** on a maximised or pinned card displays the approved page below its title. `--widget-permissions` clicks and types in the same test field in Element Desktop and Chatrix. At 1120 and 640 px, Pear stayed beside Chat. WebKit reported a 251 × 611 viewport in the narrow window and 652 × 223 when pinned. Unmaximising kept the same interactive page and process. Typing in the draft left Pear alone. Settings and the OpenID prompt covered the page. Replacement, switching rooms, revocation and unpinning each stopped the old process. Returning to the room made no new request until Load.

[`--widget-permissions`](scripts/widget_permission_journey.py) turned the wheel over a list inside the widget, clicked **Pick** after it came into view, then scrolled the page beside the list. Both moved independently from 0 to 60 px and back. In Chatrix at 1120 and 640 px, the Poppy notice stayed at y=619 and 603 beside the maximised widget and y=635 below either pin. A wheel over chat moved the notice up 60 px. Typing before and after the wheel produced `DahliaXY` in the draft. Neither Settings nor the OpenID prompt passed wheel input to the page.

In Element Desktop 1.12.25, chat held its offset at 1299 px beside the maximised widget at 1120 and 1000 px wide and 791 px below the pin at 1120 px. Scrolling over chat moved it to 1399 and 891 px respectively. Both clients kept composer focus while scrolling the list.

Still open: inline display on other platforms and GTK scale factors above one, drag, full keyboard and input method support, native page controls and accessibility inside the page. **Load in separate window** reloads the site for these interactions. Only one viewer runs at a time. Inline rendering copies changed WebKit frames at up to 12.5 fps and scales the viewport proportionally to fit within 2048 × 2048 px.

Iris negotiated `m.capability.screenshot` in the live widget window. `--widget-permissions` checks account and device preferences, restart, invalid replies and revocation. The green image appeared in the composer, and the peer decrypted it with the Dahlia caption only after Send.

`--widget-permissions` also clicked Popout widget on the pinned and maximised title bars. Both browser launches kept the expanded widget ID and fragment but omitted the embed parameters. Replacing the widget hid Popout, and the replacement negotiated `io.element.requires_client` so the button stayed hidden.

At 1120 × 740 with Extensions open, both clients placed the pinned widget picture at (465, 85) and the first letter of Fern at x=498. Maximise, Minimise and Options measured 24 × 24 at x=696, 728 and 760. The title background matched in dark and light themes. With two narrow cards, Options > Unpin removed Mint and left the draft intact.

Maximising Fern kept the same title colours and picture position. Options moved to (740, 83). Escape returned focus to Options after a keyboard removal review. At 640 × 740, replacing Fern with Rose cancelled a second review. Deleting Rose after a fresh review left Mint and ForestDraft intact.

Closing Chat beside Fern hid the timeline and composer across restart. Ctrl+. brought back ForestDraft. Searching the room and cancelling restored the closed state. Editing `RightPanel.phases` with `Timeline` closed and reopened Chat. From Pinned messages, View in timeline replaced the list with Chat and highlighted Juniper beside Fern.

At 1120 × 740, the Chat title started at (797, 26) in both clients. Both dividers matched in dark and light themes. The 28 px Close button started at (1076, 17) in Chatrix and (1076, 18) in Element. At 640 × 740 the room controls fit to the left of Chat, the full topic hint wrapped above Invite, and Close and Chat restored the draft. Ctrl+. worked while typing and after clicking Unmaximise at both sizes.

The Chat sender picture started at x=786, the name and message at x=825, and the 24 px reader button at x=1084 in both clients. At 640 px, hovering Juniper used to wrap the message onto another line. Reserving the timestamp gutter kept the sender in place. Clicking the reader picture opened Bob's receipt at both widths.

The compact Chat composer measured 56 px in both clients. At 1120 px, its draft started at x=789 and its controls at x=1016. At 640 px, Emoji, More and Send stayed on one line. With the keyboard, More > Text formatting > Bold wrapped ForestDraft at 1120 px and removed the markers at 640 px. Clicking Send posted the draft. Unmaximising restored the main editor with the next draft intact.

`--notification-prompt` activated a desktop banner while Fern hid Chat and another during room search. Both opened the live conversation. A message visible beside Fern produced no duplicate banner.

When the moderator revoked posting permission while Iris held a screenshot request, Take screenshot disappeared. Chatrix rejected the late image. Restoring permission brought back Dahlia without an attachment.

`--widget-permissions` also edits remembered OpenID choices and room load approvals in the explorer. Resetting the identity decision restored the prompt without losing the approved message type. Holly loaded on one device after restart. A synced denial closed the viewer and resetting both maps restored the load prompt.

`--integration-provisioning` checks the same account manager in Chatrix and Element. A cancelled connection makes no request. The manager verifies the Matrix ID with Synapse and receives the selected room. If the manager requires terms, cancelling sends no agreement. Changing a policy during review requires a new selection. Restart reuses previously accepted policy URLs.

`--widgets` adds two custom widgets with `/addwidget`, one from a URL and one from an iframe embed. Another member sees both in Element's Extensions panel. A member without the state-event permission cannot add a third. Disabling `UIFeature.widgets` blocks the command even for the owner.

The Chatrix Extensions panel lists both definitions. `--widgets` checks that cancelling a removal preserves the widget, a replacement invalidates the displayed confirmation, and removing one widget updates the other member's open panel. Disabling widgets restores Room info instead of the saved Extensions panel.

The empty Extensions, Pins and Threads panels use the same header as Files. At 1120 × 740 in both themes, Add extensions measured 277 × 36 at x=817, y=88 in both clients. The three titles started at y=377, 367 and 354. `--integration-provisioning` opened Add extensions, checked the disabled and unconfigured states and connected to the reviewed manager.

The first two Extensions rows started at y=173 and 213 in both clients. Options and Pin measured 24 × 40 at x=1038 and 1062. Escape cancelled deletion and returned keyboard focus to Options. A second member could revoke their own approval on the widget card. Promotion gave them Options, and demotion cancelled a pending deletion without losing their draft. The 24 px widget picture uses Matrix media. In a two-theme Synapse run, replacing Fern's Matrix picture with a web URL restored the calendar icon. An unnamed widget showed "Unknown App".

The timeline names the widget and the person who added, changed or removed it. A Synapse run added Fern, renamed it Iris, published the room layout and removed Iris. Reusing the widget ID for Mint and restarting preserved all four notices and ForestDraft.

The explorer edits `Widgets.layout` and `Widgets.pinned` at account and personal room scope. Both follow synced changes without replacing an open JSON editor. `--widgets` changes pins remotely during an edit, checks that a room map replaces the account map and restarts with a personal placement. Resetting each value restores its fallback without changing the draft.

### 5. Implement Element settings for this release

Start the settings store with the first theme or notification preference. Add the rest alongside the feature each setting controls. Reuse Chatrix's existing login, verification and recovery flows.

- [ ] Implement a typed Rust settings store with Element's effective scopes: default, deployment config, platform, device, account, room, per-account-in-room and per-device-in-room. Match precedence, inheritance/reset and locked values. Use interoperable Matrix account data, push rules and room state where Element does. Keep personal layouts intact on upgrade.
- [ ] Build app-owned user, room and space settings navigation, including direct links from the relevant panel. Give mods typed access to effective presentation preferences. Keep credentials, exported keys, device trust, and sensitive OS or account operations in app-owned flows.

[Room and space settings](docs/element-controls.md#room-and-space-settings-navigation) keep the side tabs visible on General, Security & Privacy and both Roles & Permissions lists. Eligible rooms also keep them on People. `--room-tabs` measured 220 × 40 px tabs in both clients at 1120 and 640 px. The panels started at x=342 and x=324. At 600 px Chatrix switched to 40 × 40 px icons. Keyboard and pointer switches kept a pending space rename. A personal header opened the DM's Security & Privacy from the workshop. Visiting the DM's permission list kept both drafts and the workshop selection. In the DM, Enter opened People and Space returned to Security & Privacy. Removing the focused People tab returned focus to General.

[`--room-tabs`](docs/element-controls.md#room-and-space-settings--roles--permissions) paired Element and Chatrix with Noto Sans. At 640 px Change permissions wrapped inside 258 px. At 560 px tall, Page Down, Tab and the wheel reached controls at all three widths in both Chatrix dialogs. Cancelling a Default role change restored Permission levels. `--permission-defaults` checked that switching lists kept unrelated reviews, leaving Roles cleared them, a late 403 stayed out and a pending write blocked navigation. `--unban-permissions` checked temporary power loss inside Banned users and removal from the space.

At 640 × 740 the saved workshop picture had shrunk to 53 px wide. `--room-tabs` now measures 72 × 72 px for saved pictures, previews and placeholders in both dialogs at 1120, 640 and 600 px. At 640 px both picture buttons started at x=408 and fit inside the 258 px form. At 560 px tall, the room form scrolled to Leave room at each width while the tabs stayed in place.

`--leave-review` compared [General leave confirmations](docs/element-controls.md#leave-confirmations) with Element Desktop 1.12.25. Both clients matched on the last member, private access, sole administrator, tied administrators and sole moderator. Both warned for checked Maple and left only Maple and Garden. Cancel kept both Chatrix selections and FernDraft. A changed role, changed child membership or held child send stopped the batch before any leave request. Upgrade-chain parity stays open.

[`--leave-intent`](scripts/leave_intent_journey.py) delayed sync during Report room, invitation and withdrawal confirmations. Four stale decisions sent no leave request and preserved the exact membership events on Synapse, including an invitation with a changed reason. A verification read saw a withdrawal before ordinary sync resumed. Both queued declines from a personal mod preserved the identical reinvitation. The directory reset Leave after reinvitation. Delaying verification while sync delivered Bob's profile edit also stopped Leave. Fresh declines, withdrawal and leave succeeded. `--send-queue` kept Bob joined with Dogwood unsent. [Limits](docs/element-controls.md#leave-confirmations) remain for identical stripped invitations with no observed update and changes between verification and `/leave`.

The same journey used to pass with three rejected sync responses, one for Encrypted workshop and two for Garden. Declining an invitation left the SDK's room state behind when it forgot the cache. The [Rust regression](src/backend/leaving.rs) reproduced the duplicate insertion and now reopens the same room and thread while rejecting old handles. The latest-event tracker also refreshes its handle. The rerun saw four confirmed leaves, two automatic forgets and no rejected sync responses. After Bob rejoined the workshop, both running clients received seven encrypted events and two redactions. Both previews showed Willow. Room and thread edits, removals and later sends reached both timelines. Garden and Birch stayed left and Workshop DM kept `OrchidDraft`. [Coverage and remaining SDK diagnostics](docs/element-controls.md#leave-confirmations).

`--notification-tabs` measured [room Notifications](docs/element-controls.md#room-settings--notifications) at (62, 300) in a 1120 × 740 window and (44, 295) at 640 × 740 and 600 × 740 in both clients. At 600 px Element kept labels and Chatrix used 40 px icons. At 480 px tall, Tab and scrolling reached Refresh with the tabs fixed. Returning from sound and account Notifications kept the workshop rename. A delayed failure left the synced custom rule intact. Retrying Mute after switching tabs removed the old rule. Direct DM entry preserved the workshop draft and both rules across restart.

`--poll-tabs` compared [Polls](docs/element-controls.md#room-settings--polls) in the same DM at 1120, 640 and 600 px. Both clients kept Polls selected in Active polls, Past polls and detail. At 480 px tall, Chatrix restored focus to Iris at y=293 after scrolling to View poll in timeline and back. A personal header opened the DM's polls without leaving the workshop. The unsaved DM rename survived switches through Roles & Permissions and the workshop draft survived Escape.

`--bridge-tabs` kept [Bridges](docs/element-controls.md#room-settings--bridges) between Notifications and Polls in both clients with zero and three cards. At 480 px tall, Chatrix wrapped the long channel inside 638, 258 and 426 px at window widths of 1120, 640 and 600. A personal header opened the DM's Bridges at 1120 × 360 without leaving the workshop. Switching through Notifications kept the unsaved DM name. Escape restored `WorkshopDraft`. `--bridges` checked live link removal and focus recovery for an ordinary member.

In `--bridge-tabs`, Atrium grew from 30 to 126 px and the next card gained an avatar. Orchard kept keyboard focus and stayed painted at y=386 in a 1120 × 480 window and y=274 at 640 × 400. Page Up held its place through two unrelated room renames. Enter opened Orchard once. After a URL change under the same label, Enter returned to General.

`--room-settings` opened Security & Privacy from the encryption warning, checked that confirmation hid the tabs and verified the next encrypted message on the other device. Disabling Advanced removed it in both dialogs. Rooms still need persistent tabs on Voice & Video.

[`--room-tabs`](docs/element-controls.md#room-and-space-settings--advanced) kept the room and space tabs visible on Advanced at 1120, 640 and 600 px wide, at heights of 740 and 560 px. With Noto Sans, Element Desktop 1.12.25 kept its labels and scrolled horizontally at the two narrower widths. Chatrix gave Copy ID 638, 258 and 426 px respectively. Direct entry to the DM kept the workshop selected and both drafts intact. With Advanced disabled the same request opened General.

`--upgrade` held Bob's sync while Alice upgraded. Refresh information found the replacement and Bob opened it. A late 403 stayed out of a new visit. Revoking Bob's permission stopped him from upgrading even before sync. Retrying a failed unlink wrote only the missing change. The room and space predecessors led back to the original IDs.

Account, Sessions, Appearance, Notifications, Preferences, Keyboard, Sidebar, Security & Privacy, Encryption and Help & About share persistent [user settings tabs](docs/element-controls.md#user-settings-navigation). Labs and Ignored users use the same tabs when available. `--keyboard` checks All settings, Ctrl+/, keyboard and pointer switches, and Back to settings. It measures 220 × 40 px tabs at 1120 px and 40 × 40 px icons at 640 px. The Sessions list has 638 and 466 px for content at those widths.

`--session-reminders` checks direct entry from new and unverified login prompts. Leaving Sessions clears the selection, filter, expanded cards, draft name and scroll position. `--keyboard` leaves during refresh and `--login-qr` leaves during Link new device. Neither reply changes the new page. QR login, verification and sign-out confirmations stay separate.

`--keyboard` opened Appearance and Sidebar in both clients at 1120 and 640 px. Chatrix kept all 11 tabs in place while Appearance scrolled. The content columns measured 638 and 466 px wide. Enter selected Light and Dark on this device. Space opened Sidebar. Changing Other updated the account while Show all rooms in Home changed only on this device. Clicking Appearance returned to the top with the chosen theme.

`--keyboard` opened Preferences from the Keyboard tab at both widths. Element and Chatrix kept the saved autocomplete delays of 431 and 672 ms after switching tabs and cleared the Honolulu search. In Chatrix, Set timezone, Device timeline overrides and Moderation and safety kept Preferences selected. Back restored the saved value after a rejected edit. A pending timestamp save blocked tab switches until Synapse replied.

`--fonts` switched to Sidebar before Apply font and found the original empty field on return. The applied family survived restart. `--themes` checked Quick settings and palette inheritance. `--element-appearance` and `--element-sidebar` checked separate account and device choices for image size, layout and sidebar groups. `--layout` returned from Ctrl+/ to the same draft and caret.

`--notification-tabs` measured Notifications at (62, 260) in both clients at 1120 px and (44, 255) at 640 px. Chatrix kept all 11 tabs through the legacy and grouped rules, keyword editor and email targets. Enter opened Notifications, Space switched to Appearance and clicking Notifications returned to the top. Back to room notifications restored focus to the account link and kept the room's Mentions & keywords rule.

Neither a late rules error nor a late push targets error appeared on Sidebar. Both Chatrix editors locked navigation during saves. Switching tabs cleared the rejected keyword Sorrel. Saving Mint and reopening showed the new rule. Element allows tab changes during saves and keeps the controls on one page. Its grouped editor needs the older mention rules for [the write comparison](docs/element-controls.md#user-settings--notifications). Synapse 1.99.0 supplied them and 1.166.0 returned 404.

`--recovery-indicator` compared the 8 px dot on Encryption in both clients and themes. At 1120 px it sits 16 px from the right edge, vertically centred. At 640 px it sits 4 px from the top and right. Setup on another device cleared the dot, rotation and restart kept it hidden, and deleting the default secret storage key brought it back. The test also covered an unverified device, backup without recovery, offline restart, guest access and switching accounts.

`--security-tabs` measured [Security & Privacy](docs/element-controls.md#user-settings--security--privacy) at (62, 420) and (44, 415) in Chatrix at 1120 and 640 px. Element's Voice & Video puts the tab 40 px lower. The account menu and disabled integration manager opened the same tab. Scrolling kept the tabs fixed. Down and Enter opened Encryption. Escape from the tabs after Ctrl+/ restored typing in the original draft.

In Light and Dark both clients used 638 and 480 px columns. The 36 × 20 px integration switch started at (342, 279) and (116, 296). The other two switches matched Element's 16 px off thumbs. The eleven heading positions differed by at most 1 px at 1120 and 2 px at 640. Chatrix counts indexed messages where Element counts rooms. It names the analytics recipient and keeps Open Encryption beside the heading. The host in the integration explanation still uses regular weight.

Element allowed tab switches during an integration permission save. Chatrix kept navigation open during the offline device check. Saving integration permission, analytics consent or session recording locked the switches, tabs and both exits. A 403 left each account event unchanged on Synapse. Chatrix keeps the tabs on Discovery, analytics information, search management and safety. Element shows Discovery inline, opens analytics over settings and closes settings after Done in message search. Both clients retained the saved 725 ms interval.

`--discovery` switched to Sessions during a lookup. On a second lookup it returned to Discovery before the old reply arrived. The new validation error stayed visible. Cancelling directory consent, unsharing or verification restored focus to Back to Security & Privacy. These decisions, analytics consent and changes that restart local search stay outside the tabs.

`--encryption-tabs` measured the selected Encryption tab at (62, 460) in Chatrix and (62, 500) in Element at 1120 px. At 640 px it starts at (44, 455) and (44, 495). Element includes Voice & Video above it. On an unverified session Element offers only verification. Chatrix also shows backup and recovery controls. The verification button spans 638 and 466 px in Chatrix and about 192 px in Element.

Enter opened [Encryption](docs/element-controls.md#user-settings--encryption), Space switched away and clicking the tab reset the scroll position. Back restored the Sessions filter or returned to Security & Privacy. A late status error stayed off Sidebar. Saving locked both exits until the status refresh began. Recovery, verification, key files and confirmations opened in separate app-owned screens.

`--help-tabs` measured [Help & About](docs/element-controls.md#user-settings--help--about) at (62, 540) and (44, 535) in Chatrix, one row above Element at both widths. The update button measured 638 and 466 px wide. The tabs stayed fixed while Help scrolled. Reentry reset the scroll position and cleared the release link and copy notice. Switching tabs, closing settings, cancelling a cache reload and returning from Debug logs all concealed the token.

`--conditional-tabs` compared [Labs and Ignored users](docs/element-controls.md#labs-and-ignored-users) at both widths. Enabling New ways to ignore people inserted Ignored users between Labs and Help & About. Disabling it removed the tab. In Chatrix, Enter opened Labs and Space opened Ignored users. Switching tabs cleared the subscription and personal rule drafts.

After restart with both betas disabled, both clients hid Labs and kept Ignored users. Changing Developer mode on the account moved Help without losing focus in Chatrix. Direct links to hidden tabs opened Account. Removing an open list remotely returned to the top of the subscriptions. A pending read allowed tab changes and a pending subscription locked both exits.

User settings, one checkbox per in-scope Element tab:

- [x] **Account:** profile, email/phone management, password change, delegated account management, deactivation and sign-out. `--windows` checks visible profile edits. `--notification-email` verifies, lists and removes an email. `--account` checks the changed password from a fresh login and both existing sessions. Address publication in Discovery has its own checks under Security & Privacy.

`--phone` verifies a phone number through a disposable SMS delegate and checks it from another session. `--managed-account` opens the provider's account and device links. `--deactivate` covers both erasure choices, and `--sessions` checks the recovery warning before local sign-out. Sharing addresses with an identity server is a separate control under Security & Privacy.
- [x] **Sessions:** current and other sessions, device details and naming, verification, QR pairing and individual or bulk sign-out. `--sessions` checks fingerprints, renaming, filters and sign-out. Cancelling an individual sign-out preserves a different device's selection. Sign out all other sessions includes devices outside the filter and excludes logins after the review opens. `--managed-account` checks the provider links, failed discovery and retry.

`--session-records` measured the same 26 px Show control and four option sizes in Element and Chatrix. `--sessions` opens the dropdown with Down and wraps from All to Inactive with Up. Escape keeps All. Choosing Unverified while the device list refreshes keeps that filter when the reply arrives.

`--session-records` compared both section headings and their 24 px Options buttons. Current session offers local removal and the full count of other sessions. Other sessions offers the same bulk review. `--managed-account` checks that provider-managed devices have no local bulk actions or application metadata.

`--sessions` shows both security recommendations at 640 and 1120 px. Clicking View all on Inactive reveals Archive. Enter on Unverified reveals Desk and clears the previous selection. `--session-records` measured the same 40 px icon background and 73 px action inset in both clients.

`--login-qr` checks that Show QR code explains missing keys before encryption setup. After setup, Enter displays a code that the second device can scan. On a server without QR login, `--session-records` measured the disabled button at 173 × 39 px in Chatrix and 173.4 × 38.5 px in Element with Noto Sans.

After a scan, `--login-qr` switches back to the original window and types without clicking. A malformed code stays in the field. Pressing Enter twice with a valid code opens the review once. The account provider opens only after a separate confirmation.

All nine `--login-qr` checks passed with disposable Synapse and MAS accounts. After a mismatch, cancelling on both devices removed the temporary store and kept the browser closed. The test delayed the next retry by queuing it behind a search on paused Synapse. While **Checking QR sign-in availability…** was visible, Tab skipped both buttons, neither offered an AT-SPI action and clicks and Enter had no effect. Clicking Cancel on the replacement code returned to Sessions without opening the provider.

On the next mismatch, repeated Enter kept focus on the error. Tab and Enter on **Show new QR code** produced a different QR payload. The [fresh scan requirement](docs/element-controls.md#user-settings--sessions) differs from Element Desktop 1.12.25's inline retry because the Rust SDK accepts one submission per scan. After approval, the new device read `Foxgloves`, restarted verified with the same device ID and sent `Hyacinth` to the encrypted room. The original device kept `ClematisDraft`.

`--session-reminders` verifies a laptop from Sessions. Cancelling the comparison leaves it in Unverified. Confirming matching numbers on a new request moves just the laptop to Verified. A new tablet starts its own comparison with **Verify session** under Current session. The laptop retries a failed device read and adds the tablet to its open Verified list. `--dehydration` follows **Open Encryption** from the same picker and recovers a message with the replacement key.

`--pairing-qr` verifies two signed-in sessions using the displayed QR code. Cancelling after scanning cancels on both devices. Confirming a fresh scan verifies the second session across restart. In the separate `--login-qr` flow, scanning an expired image leaves the new device signed out.

`--session-push` changes a device's HTTP push registration on Synapse. A token refresh stops the pending write. Retrying preserves the latest registration data and the desktop mute. Multiple registrations, a changed push key and a signed-out device all block stale changes. `--room-notifications` verifies native delivery before and after a remote desktop mute.

`--manual-verification` reads a second device's fingerprint from Encryption settings. Cancelling `/verify` or confirming the wrong fingerprint leaves the device unsigned. Confirming the matching fingerprint publishes the account's cross-signature for that device. Repeating the command reports that the session is already verified.
- [x] **Appearance:** theme, layout/density, fonts and scaling, message and image sizing. `--themes` checks system matching, inheritance and configured palettes. `--timestamps` measures compact spacing. `--element-appearance` exchanges image-size choices with Element, checks Bubbles and IRC in chat and restores a deployment default after restart. Importing theme URLs is a Labs feature.

The two settings explorers exchanged `layout` and `Images.size` in both directions. All five `--element-appearance` checks pass. A local Large image survived restart while Element kept Default. Removing the local Modern layout revealed the account's IRC clock. Resetting device appearance restored the deployment image size and kept the draft.

`--fonts` measures the same message at 9 and 36 px, compares bundled and system emoji, and checks the second device stays unchanged. Restart restores the selected family and size; resetting restores the original text width.

`--themes` and `--fonts` also check independent explorer resets. Matching the desktop retains the device palette. Disabling the system font retains the family name. `--settings-explorer` exchanges high contrast and Dark with Element. The migration test starts from a saved theme and font that predate both switches.

`--themes` checks `custom_themes` separately from the selected theme. A local Plum palette took precedence after restart. An empty list hid the account palette. Resetting the device and account lists restored Plum and then the deployment's Fern palette.

`--settings-explorer` exchanged Fern, Plum and `RoomList.backgroundImage` with Element. Element marked the room list as having an avatar but never requested or painted the image. Chatrix rejected an HTTPS address, kept a device-only Matrix URL after restart and restored the deployment URL on reset.

- [x] **Notifications:** desktop, sound and email delivery; push rules, keywords, mentions, DMs, encrypted messages, per-room overrides and notification testing. The [notification journeys](docs/element-controls.md#user-settings--notifications) compare delivered and suppressed events in the account feed, desktop banners, recorded audio and two email inboxes. The device test covers independent channels, session silence and account mute.
- [ ] **Preferences:** language, spellcheck, clock/time zone, read receipts, typing, timeline events, composer behavior, link previews, autoplay, directory and advanced preferences. Include desktop startup, window, graphics and content-protection options where Element offers them.

Element saves numeric delays as you type. Chatrix still uses Save buttons and separate pages for the timezone list, device timeline overrides and safety controls. The [navigation checks](docs/element-controls.md#user-settings-navigation) cover those differences.

`--startup` checks the same Linux startup entry in Preferences and the explorer. Three Openbox logins show a visible window, a minimised window and no window after resetting `Electron.autoLaunch`.

`--language` switches sign-in to Polish, opens the room's People panel and checks Preferences on two devices. The explorer rejects unknown language codes. Restart keeps the room draft. The deployment can hide the selector before sign-in. Polish covers common controls so far. The rest of the interface and other translations remain open.

`--language` searched the room and this device for `People`. The accessible result included the original English message and room name. The controls, device search explanation and `1 wynik` count used Polish. Closing search restored `Dahlia` in the composer.

`--spellcheck` checks Linux's local dictionary underlines and corrects `wrld` to `world`, then undoes and redoes the correction. Disabling survives restart. Switching to Polish accepts `żółw` across restart while another device retains English. Reset restores the default dictionary and preserves the draft. Other-platform spellcheck backends remain open.

`--spellcheck-thread` opens corrections by right-click and clicks `world` in the thread menu. The room draft stays unchanged, and both drafts survive restart. Switching the layout to a personal composer keeps its draft and its working keyboard correction menu. `--commands` still completes mentions and emoji with Enter and Tab.

`--spellcheck-dictionary` adds `wrld` to this device's personal dictionary without changing the draft. Restart keeps the word accepted while another device still underlines it. Resetting spellcheck preferences keeps learned words. Removing the word in Preferences restores its underline across restart.

`--editor-menu` cuts and pastes a selected word, copies a word and the whole draft, pastes plain text and uses native Undo/Redo. Cut and Copy are disabled without a selection. Escape returns to typing, and restart restores the draft. `--spellcheck-thread` also undoes and redoes a thread correction from its menu while preserving the room draft.

`--tray` uses snixembed and trayer on Linux/X11. Closing hides the chat while a tray host is available. The tray restores the same session and draft. Losing the host also restores the hidden window. The device's tray choice survives restart, and Quit in the tray menu exits Chatrix.

`--tray`, `--desktop-menus` and `--graphics` also edit the platform settings in the explorer. Each override resets independently. The checks observe the tray icon, menu bar, quit prompt and software renderer after restart. Xvfb cannot verify switching back to a physical GPU.
- [ ] **Keyboard:** match the shortcut list and actual key behavior on each OS, including when the composer has focus.

On Linux `--keyboard` compares all 53 chat shortcuts in Element Desktop with the six groups in Chatrix. Up and Down scroll 40 px, Page Down reaches Room, End reaches Autocomplete and Home returns to the composer bindings. `--language` checks the Polish list at 640 px. `--accessibility` changes the send key and checks which shortcuts are disabled. Windows and macOS still need native checks.

`--edit-keys` checks Up and Down in a room and its open thread. Each composer kept its draft. The peer received one replacement of the older room message and one of the older thread reply.

In `--search`, the account enabled Ctrl+F, but one device kept the shortcut in its composer across restart. The second device opened room search. Clearing the device override restored the account shortcut, Escape returned focus to the draft, and clearing the account value restored the default.

All 13 `--links` checks pass. With keyboard focus on **Close room preview**, Ctrl+F left the hidden timeline alone. Enter closed the preview. Ctrl+F opened search immediately, and Escape returned to the encrypted draft.

All 48 `--guest` checks pass, including the same shortcut in a 640 px window after restoring a public preview.

- [x] **Sidebar:** [Spaces to show](docs/element-controls.md#user-settings--sidebar--spaces-to-show) lists Home, Show all rooms, Rooms outside of a space and the conditional Video rooms and conferences group. `--element-sidebar` checks DM, ordinary room, space child and call room membership, restart and account data against Element Desktop.

`--keyboard` measured 20 × 20 px checkboxes in both clients. At 1120 px Chatrix placed them at x=342, 366, 342 and y=259, 321, 383. At 640 px they started at x=116, 140, 116 and y=254, 316, 378. Element placed each one 0.25 px lower. Tab skipped checked Home. Space enabled Other and the device override. A click on the Other label and a device reset reversed those changes.

`--element-sidebar` enabled Home with Space in both clients. Show all rooms stayed visible and disabled until then. The open Chatrix tab picked up Element's changes to Show all rooms and Video. Restoring the deployment default, then clearing Show all rooms with Space, kept the device override checked. After restart the workshop stayed in Home on that device. The laptop followed the account and excluded it.

Chatrix keeps Back to settings and Back to chat beside the heading. The extra This device section separates the local Show all rooms override and group reset from the account checkboxes. The introduction is 1 px taller than Element's. The focus highlight spans the label, and the Home icon and text rendering still differ.

- [x] **Security & Privacy:** `--privacy`, `--invites` and `--element-previews` check ignored messages, invitation policy and media visibility. `--widget-permissions` and `--integration-provisioning` check consent and revocation against the service. `--analytics` checks both clients and the collector after opt-out. `--search-index` removes the encrypted index and its key without losing history or drafts. See the [control checklist](docs/element-controls.md#user-settings--security--privacy).

`--element-previews` checks the explorer's `showMediaEventIds` and `mediaPreviewConfig` against the images visible on two devices. The message choices stay local. Both devices follow a personal room override, then the account choice and finally the default as each scope resets.

`--discovery` publishes an email and a phone number at the selected identity server. It follows the email link, rejects an incorrect SMS code, then revokes the phone listing without changing either email listing. Removing a listing keeps the identifier on the Matrix account.
- [x] **Encryption:** trust and verification, recovery setup/use/reset, backup status, key export/import and device dehydration where supported. `--sessions` compares the session fingerprints on two devices to their published Ed25519 keys. `--keys` decrypts older history after a file import. The [Encryption control checklist](docs/element-controls.md#user-settings--encryption) links the remaining journeys.

`--dehydration` enables MSC3814 on Synapse. The sender closes Chatrix after sending an encrypted message while the recipient is offline. A fresh recipient device recovers it using the replacement recovery key, with the message's Megolm session absent from backup. The journey also checks that deleting key storage removes the offline device and its stored secret.

`--identity` verifies Alice and Bob, resets Alice's cryptographic identity, and checks that Bob's signature does not carry over. After restart Alice can still read local history. A second SAS comparison signs her replacement master key.

`--sso` also resets Alice's identity on a homeserver with password login disabled. She approves the reset through the CAS provider in Chromium, then finishes in Chatrix on the same device.

`--recipients` checks **Never send encrypted messages to unverified devices** with two receiving devices. Only the SAS-verified device decrypts the message while the restriction is on. The sender keeps its room, draft and device ID across the change. Turning the restriction off restores delivery to both devices.

The same journey restricts recipients in one encrypted room. The other room and Alice's second device still reach both receivers. After restart, a room can allow unverified devices despite a verified-only device default. Resetting that room restores the device default on the next send.

`--recipients` also checks `UIFeature.advancedEncryption` against actual delivery in both rooms. The settings explorer edits `blacklistUnverifiedDevices` for a single room or the sending device. Reset removes the chosen override and keeps the draft.

- [x] **Help & About:** `--about` checks installed versions, an optional release feed, server details, configured links and explicit access-token reveal. A newer release opens in the browser. `--account` checks offline identity-server discovery data, `--diagnostics` downloads and submits reports, and `--cache` clears cached timelines without losing drafts or keys.

Room, space and platform settings:

`--about` opens a deployment notice link and dismisses the notice. Restart keeps it dismissed on that device. A second device still shows it. A notice with `show_once` off reappears on restart above the saved draft.

- [x] **Room settings:** General; People and join requests; Security & Privacy; Roles & Permissions; Notifications; Bridges; Polls; Advanced. `--addresses`, `--room-settings` and `--room-alternatives` compare what the owner and an ordinary member can change. `--requests` tests knocks and bans; `--roles` follows promotions on the member's open settings page. `--upgrade` reopens Security on the replacement and checks its version and join rule. The [room controls](docs/element-controls.md#room-settings--notifications) cover notification rules and sounds. `--recipients`, `--redactions` and `--membership-events` cover personal overrides.

`--room-settings` cancels pending General edits and reopens after Escape. Alice saves Marigold with spaces on both sides. Synapse stores the trimmed name and keeps the formatted topic. Bob can initially edit neither field. With topic permission alone he clears the text and HTML. General reopens with Marigold and an empty topic. Both account profiles, room memberships and the selected chat draft stay intact.

In [Room settings > People](docs/element-controls.md#room-settings--people), `--join-requests` opened two long reasons at once in Element Desktop 1.12.25 and Chatrix. Bob collapsed each separately. Charlie withdrew and sent the same reason again. Only Charlie's replacement collapsed in Chatrix. At 640 and 600 px, Element required horizontal scrolling to reach the buttons. Chatrix kept both in the panel in light and dark. At 560 px tall, Tab revealed each decision at all three widths and Page Down reached the error below a long name and reason.

Switching between People, Security & Privacy and General kept the unsaved room name. When the join rule changed to invite, People disappeared and General regained selection and keyboard focus. Switching tabs during an approval kept the pending row disabled. A late rejection and a delayed list error stayed out of the next visit. Escape and restart kept the chat draft. The same knock remained on Synapse.

Synapse rejected both decisions after Alice raised the thresholds while the requests were in flight. Element showed a dialog. Chatrix kept each error with its request. At level 50, Bob retried with invite power alone for Charlie and kick power alone for Fern. Synapse recorded `invite` and `leave`. Charlie joined and Fern knocked again.

With sync paused, Rust blocked decisions on stale requests and revoked powers before sending. Chatrix sent one POST per decision even when the proxy returned 429 or forced token renewal with 401. Fern joined while Bob was denying the new request. The final membership read stopped the kick. `--requests` checked approval, denial and joining. `--unban-permissions` checked the separate confirmation and permission rules for bans in the workshop and Lab.

In `--guest-session`, a joined guest at power level 100 read requests, bans, member roles and permissions. Rust required sign-in for approval, denial, unban, a single role change, Add privileged members, a permission edit and self-demotion confirmation. The guest kept the same session. Synapse kept the original knock, ban and power-level event IDs. The signed-in checks passed in `--join-requests`, `--requests`, `--unban-permissions` and `--roles`.

In [Room settings > General > Moderation and safety](docs/element-controls.md#room-media-checks), `--element-previews` checked Always hide and Always show in both desktop clients. Neither radio matched inherited `private`. Both followed account `off` and `on`, then synced room choices in both directions. Chatrix restored each override after restart. Reset followed the live join rule. Alice's Sienna stayed visible. The 1120 × 740 captures went from zero Violet pixels to 4,004 in Element and 4,096 in Chatrix.

Both clients drew 20 px radios at x=342. Element spaced them 34.5 px apart and AT-SPI reported 638 × 34 px rows in Chatrix. A proxy held the first Hide request and refused it with HTTP 403. All seven tabs and both Back buttons stayed disabled during the write. Always show stayed checked and Space retried the change. With sync paused, Hide, Show and reset each matched Synapse.

Alice's account, her other room and Bob's separate override stayed intact. Chatrix's Use account setting removed only `media_previews`, preserving invitation avatars and a nested extension. Element replaces the event with the two resolved fields and has no room reset.

[`--profile-retry`](scripts/profile_retry_journey.py) rejected the room avatar after the rename and upload succeeded. Element Desktop 1.12.25 disabled Save and Cancel. Editing the topic enabled Save. Saving again repeated the rename and upload. Chatrix kept `Fern` and the picture preview. Retry reused the upload and sent only the avatar and topic. After the test rejected the topic, Bob's laptop changed the name and picture. Saving the corrected Markdown topic left both laptop edits intact.

Before the side tabs, a refused avatar write could push the last pixel of Save changes and Cancel below the window. General now scrolls the [profile actions](docs/element-controls.md#profile-actions-after-a-refusal) into view with the error or permission warning. Typing leaves the fields in place.

With the tabs visible, `--profile-retry` measured both 30 px buttons at y=678 in the room at 1120 × 740 and 640 × 740. In the space they started at y=507 and y=543 respectively. Tab reached both buttons at each width. Clicking Save changes at 640 px reused the upload and sent only the avatar. After Alice withdrew text permission, Cancel discarded the picture and pending text and kept the laptop's rename to `Laurel` in both forms.

Narrowing the window from 1120 to 640 px with the [same picture error](docs/element-controls.md#resizing-or-losing-topic-permission-with-an-error-open) pushed the room buttons to y=826. The space already fit at y=543. `--profile-retry` now finds the room buttons at y=678, ending at the panel edge 32 px above the bottom. `--room-tabs` kept the 72 px pictures at 1120, 640 and 600 px. `--reference` opened Add and Edit directly in the topic field and kept the chat draft.

When Alice revoked only topic permission, the unchanged 887-character text wrapped to 924 px at the narrow width. Both forms kept the error, Save changes and Cancel visible without scrolling by hand. Click and Enter each retried just the avatar. Cancel sent nothing. Scrolling back to Name and typing through another resize kept focus and the chosen scroll position.

Bob corrected Iris back to Sorrel before sync delivered the first rename. Cancel kept Sorrel and the saved picture. When Alice revoked picture permission during a later upload with sync paused, Chatrix checked the live power levels and stopped before the avatar write. Once Alice restored permission, Bob saved the picture and topic without uploading again. Restart kept both and the workshop draft.

`--room-alternatives` checks that Cancel and Escape discard a new room's topic. Synapse received no topic for Glasshouse and preserved the exact text submitted with Enter for Seedlings. In Fernery, saving a topic with state encryption enabled sent ciphertext. General showed the decrypted topic after restart.

In `--room-alternatives`, Enter in Topic focused the missing name. Create then focused Room address. Cancelling, editing or choosing Private discarded pending address checks. A failed lookup allowed retry. Bob claimed `#sprout:chatrix.test` before Alice's request reached Synapse. Alice stayed in the form and created one listed Glasshouse with `#glasshouse:chatrix.test` in the same request. Seedlings had no local alias. The workshop kept `Bluebell`. In public Pavilion, Add a room address disappeared once Bob could resolve `#pavilion:chatrix.test`.

With `feature_ask_to_join` enabled, `--room-alternatives` switches to Ask to join during a public address lookup. Clearing the directory checkbox creates unlisted Arbour. Checking it from the private form creates listed Orangery. Synapse reports `knock` and no aliases in both rooms. Bob needs Alice's approval in People to join Orangery. A guest needs an invitation in both rooms and in Seedlings. Glasshouse forbids guest membership.

The same journey checks encryption after switching between Public and Private, a server that withdraws knock support and the v7 fallback. `--public-rooms` checks the directory switch in Element and Chatrix with Public disabled. It also checks the server's encryption locks and verifies that a private room created through the chat mod API keeps shared history.

In `--room-alternatives`, Element Desktop 1.12.25 opened Show advanced from the new public room link in Security & Privacy. With `default_federate` true, the block started off and the help described internal teams. With false, it started on and the help described external teams. The text stayed the same after toggling. Switching to Private and collapsing the controls kept the choice. After reload, Advanced warned about remote servers only in the room with `m.federate: false`. Hiding advanced settings still created a local room with the false default.

Chatrix showed the same two explanations. Cancel reset the block. The next selection survived Hide advanced, Private, Public and the failed attempt to claim `sprout`. The request and Synapse's `m.room.create` event agreed: Glasshouse and Orangery had `m.federate: false`, while Seedlings and Arbour omitted the field. Advanced showed no warning in the new Seedlings room. After restart, reopening Glasshouse showed the warning.

`--public-rooms` hid advanced settings in Chatrix and set `default_federate` to false. Synapse recorded `m.federate: false` in Cowslip, created from Security & Privacy. The directory created Fernery with no federation field and shared history. On a second device with `default_federate` true, the block started unchecked and Crocus kept its required encryption.

In Room settings > Timeline visibility, `--redactions` and `--membership-events` switched from shared to this device and back to personal without changing Matrix data. After restart, clearing device Hide restored Borage's placeholder and the name change beside Parsley on that device. Alice's laptop still followed personal Hide. Clearing each lower override restored the next choice and kept unrelated fields on Synapse.

`--membership-events` caught a shared editor reopening when Bob regained permission. Chatrix now keeps personal editing selected until he chooses shared again. His next edit changed only his DM account data and kept the workshop draft. `--guest-session` confirmed that Rust rejects guest writes to account, personal room and shared room visibility settings.

`--effects` sampled confetti on both devices through the same overrides, restart and resets. With personal Show saved, Linux reduced motion locked all three choices in each room editor on Alice's desktop. Both devices showed Primrose, but only the laptop animated it. Restoring motion kept the saved choice and both animated Lavender.

In [`--room-settings`](scripts/allowed_spaces_journey.py), Manage spaces grouped Lab and its parent Orchard above an unknown ID and three other spaces. Search worked with Synapse paused. Cancel kept the original `m.room.join_rules` event ID. Confirm saved six entries while only Sage was visible. Reopening showed four names, **& 2 more** and all six checks. Revoking Bob's permission removed Confirm. He could join through Lab until Alice cleared the list and confirmed the invite-only warning. Marigold kept the draft `Unsaved`.

The [access checks](scripts/guest_access_journey.py) in `--room-settings` kept Marigold's `joined` event ID while both windows showed Members since invited. At 1120 × 740 Alice clicked Enable guest access in public Lab and Marigold without scrolling. A separate guest joined each with `can_join`, left and got HTTP 403 on rejoining with `forbidden`. Bob lost guest and history permissions separately in each open panel. `--guest-session` rejected guest edits to both events and the join rule even when the room allowed level 0.

After setup, Synapse logged exactly three preview changes, five guest access changes and two room join rule changes. Opening settings, Show advanced, Hide advanced and restart added no writes to these events. Alice kept the Lab and Marigold selection, `Unsaved` and her account, space and room `im.vector.web.settings` data. Lab reopened with preview and guest access on. Marigold kept guests off.

`--polls` checked the DM's [Past polls](docs/element-controls.md#room-settings--polls) while the workshop stayed selected. Trellis hid its tally until it ended. Reopening kept Apple as the winner. Redacting the end hid the tally again. After the second end, removing the only response showed zero votes with no winner. Removing the question returned to the list.

All 24 `--polls` checks passed. In [active poll detail](scripts/poll_journey.py#L284), Alice clicked Apple and pressed Enter on Pear. Despite repeats, Bob read exactly two `m.reference` responses from Alice for Harvest, first `["a"]`, then `["p"]`. `history-vote.png` shows Pear selected with two votes. Redacting the replacement restored Apple. Removing her first vote hid the answer counts again.

[Rain](scripts/poll_journey.py#L763) checks Retry vote with the same Matrix transaction ID. The proxy holds a replacement while Alice returns to the list and reopens Rain. Revoking permission makes the answers read-only. After Synapse rejects the change, restoring permission leaves Pear selected without a tally or a stale error.

Element sends only one answer from detail. Chatrix keeps [Choose multiple answers](scripts/poll_journey.py#L561) for polls that allow it. Only this mode uses Submit vote. In Meadow, Retry sends Clover and Poppy together after a failed submission. After redaction, choosing Poppy alone sends it immediately.

The [Orchard test](scripts/poll_journey.py#L663) checked the 30-day search. Retry kept Rain at 29.5 days and found Thaw at 30.5 days. The empty Past tab offered Load more polls. While a request waited, Thaw ended and reopened. Retry fetched one page without a match and kept the button. Switching to the workshop discarded a delayed error. Paging to the start of Orchard removed the button and found Frost with one Pear vote. View poll in timeline opened its 58-day-old end.

Removing Thaw kept the search period at 31 days. Alice lacked permission to end Rain. Her end event left voting open, counts hidden and the link pointing to the question. Both votes counted when Rain's creator ended it.

In the encrypted workshop, Bob voted on Canopy from settings while the DM stayed selected. Alice read Bob's `m.room.encrypted` event on Synapse and checked its reference to the question. The [accessibility check](scripts/poll_journey.py#L37) found Elm selected with no vote counts. The single Elm vote appeared when Alice ended the poll.

Meadow showed Poppy with two of three votes. After Alice removed her vote, Synapse held one response with two selections. The list and detail showed Clover and Poppy tied at one vote each, two total. The initial search found Solstice behind 72 messages. Removing Bob's changed vote restored his earlier choice in both views.

In [View poll in timeline](scripts/poll_journey.py#L330), Enter highlighted Trellis with Apple selected and counts hidden. Alt+Left restored Sorrel in the workshop. Linux Ctrl-click and Super-click sent the exact Matrix links to `xdg-open` without leaving detail. Ending Trellis, removing the end and ending it again changed the link each time. Chatrix uses the system URL handler. Cmd on macOS remains untested.

Clicking Solstice highlighted its end above Dusk. Synapse's 20-event context there omitted the question. `poll-target-Solstice.png` shows the final tie and two votes. Alt+Right returned to the result after Alt+Left. The SDK folds poll ends into their questions, so the timeline shows a separate result card only for the selected end.

Alice removed the DM's Solstice end while the workshop was open. Forward opened the live DM at Meadow and Back restored Sorrel. Removing Trellis's end after Bob used Back hid the counts again. [Bob's same-room jumps](scripts/poll_journey.py#L520) highlighted Harvest with Pear selected and Understory's end with Fern winning. Both kept `VoteDraft`, `ThreadDraft` and the open thread. Back returned to ElmTree each time.

`--bridges` checks the help URL with and without a card. Atrium and Grove open distinct channel and network URLs. After a replacement card supplies `file:` and `javascript:` URLs, clicking Maple and Grove opens nothing. Manager defaults to the sender. The test checks both profile IDs before and after Alice names Bob as manager and herself as creator. Bob's Labs choice survives an appearance reset and restart. Resetting it and applying a deployment override leave Alice's tab hidden.

- [x] **Space settings:** General, Security & Privacy, Roles & Permissions, Advanced. `--spaces` previews, cancels and saves image/name/topic edits, checks the rail and selects which children to leave. `--room-settings` covers public/private access, restricted joins and directory listing. `--roles` verifies a space moderator's permissions; `--upgrade` checks the replacement space and its children. The [control checklist](docs/element-controls.md) records the deployment and permission conditions.

`--spaces` clears Iris and reopens General with the full alias. Adding only spaces around Lupin changes the name on Synapse. Reopening preserves those spaces after Escape and clearing the description keeps the alias, access rules, child link and workshop draft.

In [space General](docs/element-controls.md#partial-saves-in-general), `--profile-retry` rejected the description while Element saved the padded name and picture. Save Changes and Cancel stayed available. Correcting the description in Element repeated the picture upload and avatar write. Chatrix sent only the corrected description. When Bob's laptop removed the picture or cleared the name, the open form dropped the matching pending edit. After a later retry and restart, General showed Lab, the new picture and Orchard. Bob's account and membership profiles stayed unchanged.

In `--room-settings`, Bob had knocked on Lab. He read `LabOrchid` in Chatrix while Preview space was on. Turning it off wrote `shared`. Reopening the link showed History unavailable and HTTP 403. A guest with no membership could read Marigold's child link only with public history. Closing both previews restored `PreviewDraft`. Disabling the room history controls and Advanced tabs left the space preview and guest switches available.

In [`--addresses`](scripts/space_addresses_journey.py), Bob created `willow` in public Lab but could neither publish it nor delete Alice's `linden`. Alice published `willow` as an alternative, switched the main address twice, cleared it and restored `linden`. After restart she tested Cancel for both unlisting and deletion. Synapse still resolved `willow` after she unlisted it. Deleting the republished alternative and then the main address left Lab listed until Unpublish. Bob refreshed both lists. Both clients kept their accounts, devices, selected rooms and Lab selection. The workshop and DM composers still contained `CloverDraft` and `BirchDraft`.

[`--alias-validation`](scripts/alias_validation_journey.py) compared existing addresses with Element Desktop 1.12.25. For `chatrix.test`, Element stopped at 241 local characters. Chatrix kept all 242 for correction and sent no lookup. Both rejected `bad name` and the taken `cedar`. After HTTP 403 on the workshop's local alias list, Bob pressed Enter on Retry and got Add a room address. Retrying after `iris` existed cleared both actions. Element showed a warning without either action.

In the workshop and public Lab, Chatrix rejected wrong-room addresses and duplicates without rewriting canonical state. Alice moved `hazel` during validation, claimed `rush` after Bob's availability check and revoked publishing permission while his sync was paused. Bob could correct the text and retry rejected writes. A late lookup failure after Back left `UnsavedProfile` in the topic and space description. Restart restored `CrocusDraft` and both editors showed the saved addresses. Alice verified event IDs, alias destinations and directory visibility on Synapse, including Lab's 255-byte alternative. [Address checks and remaining differences](docs/element-controls.md#room-general--room-addresses-and-public-space-security--privacy--address) cover first-address rollback and restoring a missing mapping.

[`--directory-visibility`](scripts/directory_visibility_journey.py) unlisted the invite-only workshop in Element Desktop 1.12.25 and Chatrix. Element writes immediately. Chatrix asks for confirmation and drops it if the member loses main-address permission. Synapse rejected one unlisting and two publications with HTTP 403. Bob retried after Alice restored his permission. Alice verified the saved listings, unchanged `knock` and canonical alias event IDs, and both alias destinations. Bob reopened each public listing after restart on the same device with Lab selected and `DahliaDraft` in the workshop.

Bob kept topic permission to open space settings. With Ask to join, he could change the listing with main-address permission even when he couldn't change the join rule. Swapping those permissions left the listing read-only. When Alice switched the workshop and Lab to invite-only with Bob's sync paused, Rust checked the rule on Synapse and blocked both publications before the PUT. `--guest-session` rejected a guest publication even with the canonical alias threshold at 0.

Element checks the join rule on its checkbox. Chatrix also checks main-address permission and server support for space listings. With Matrix v1.3 and no `org.matrix.msc3827.stable`, neither public nor knock Lab offered Room directory. The workshop still did.

`--general-avatars` opens the native picker in room and space General. Cancelling the picker or losing picture permission keeps the preview and pending text. Cancel discards both. The test retries rejected uploads and removals, checks the PNG and exact `m.room.avatar` content on Synapse, then restarts Chatrix after each save. The account and membership pictures, selected space, workshop and draft stay intact.

- [ ] **Conditional and desktop controls:** exercise homeserver capabilities, deployment flags, integrations, OS permissions and platform menus with each in-scope prerequisite on and off. Implement a native equivalent for browser/Electron behavior. Record any missing equivalent as an open gap; a hidden or inert control does not count as parity.

### 6. Acceptance and ongoing parity

- [ ] For every in-scope settings row, change it through the UI, observe its effect, reopen settings and restart Chatrix. For synced settings verify both directions with Element; for device-local settings verify a second device is unaffected. Exercise reset, permission denial and failed saves where applicable.
- [x] Run cross-client journeys on disposable accounts: onboarding, contacts and avatars, encrypted chat/media, invites and moderation, search, recovery and sign-out. `--registration` restored the newly registered device. `--windows` exchanged encrypted messages after reconnect and preserved a private label through restart. `--element-media` played voice messages in both directions and the 480 × 270 video in Element. `--moderation` checked the recorded reasons for a kick and ban. `--search` opened an offline result; the live SDK suite recovered history with the other devices signed out. `--sessions` verified token revocation. `--keyboard` repeated the contact journey with a personal room list after hot reload; `--accessibility` sent a message by its screen-reader action. At 36 px, `--fonts` composed and sent a sunflower with the second device still at its original size.

`--accessibility` uses the Linux AT-SPI tree, as a screen reader does, to find header, composer and settings buttons by name. It opens Room info, People and room settings, copies the Matrix ID from My profile and returns to chat. **Send message** delivers a draft to a second device in the encrypted workshop. `--notification-email` activates the password reset buttons through the same interface and signs in with the new password.
- [ ] Close the milestone only when the action and settings lists have no unexplained omissions, every in-scope control has a working equivalent and the visual comparisons pass. Record the versions and test evidence. On each Element baseline bump, diff the inventories before carrying forward the parity claim.

## Future milestone: calls, screen sharing and Labs

- [ ] Support one-to-one and group voice and video calls, call rooms, ringing, reconnect and screen sharing. Test with a configured Element Call service and a real peer in Element Desktop: confirm the peer hears the audio, sees the video and can see the shared screen.
- [ ] Complete **Voice & Video** in user and room settings: microphone, speaker and camera selection, permissions, preview, voice processing and connection fallback. Switch devices during a live call and verify the change. `scripts/test-synapse --room-calls` already checks room call permissions for an ordinary member in private and public rooms.
- [ ] **Labs:** implement every exposed beta/Labs switch and its underlying feature. Test enabling and disabling each one. This includes setting and clearing a user status when the server supports MSC4429.
- [x] **Mjolnir:** enable **Ignored users** in Labs to manage personal rules and shared lists. `--mjolnir` joins a list by alias, views its rules, rejects an inaccessible list and leaves on unsubscribe. `--element-mjolnir` creates a personal rule in Chatrix and replaces it in Element Desktop. Both clients hide matching messages; revealing one on Chatrix leaves it hidden in Element.

[element-src]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src
[element-dialogs]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/dialogs
[element-settings]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/settings
[element-layout]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/structures

# Element Desktop action inventory

Reference: Element Desktop 1.12.25 on Linux with Element Web [`a2a996a`](https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src). The fixture has Alice and Bob, a space named Lab, an encrypted workshop, an invitation and a DM. Stages refer to [the roadmap](../todo.md). An entry here describes the reference behavior; it does not mean Chatrix implements it.

| Where to start in Element | Action | Prerequisite | Chatrix stage and demonstration |
|---|---|---|---|
| Welcome → Sign in | Discover homeserver; use password, browser sign-in or QR login | Server advertises the chosen method | 4. Sign in on a fresh device, restart and check the device ID. |
| Welcome → Create account / Forgot password | Complete registration, interactive auth or reset | Enabled registration or recovery address | 4. Use the resulting credentials on another client. |
| User menu → profile / settings | Open account, profile, status or settings | Signed in | 3, 5. Change Alice's profile; Bob sees the update. |
| User menu → Sessions / Sign out | Inspect devices or end the current session | Second device for remote comparison | 5. Verify the removed access token is rejected. |
| Home / space rail | Switch between Home and joined spaces; reorder the rail | Two spaces for drag ordering | 2. Show the filtered room list, then return to rooms outside Lab. |
| Rail → Add | Create a public/private space, invite people or skip onboarding | Server permits room creation | 4. Open the new space on the second device. |
| Space menu → Manage and explore / Add | Add existing room, new room, video room or subspace; suggest and reorder children | Child-management power level; video rooms require the feature | 4. Verify the hierarchy as another member. |
| Space menu → Invite / Settings / Preferences / Leave | Invite by ID or link; configure the space; manage which child rooms to leave | Membership, power for shared settings | 4, 5. Leave one child joined and confirm it is still on Home. |
| Sidebar → Search | Find rooms, people and messages, open a result | Joined rooms or visible directory entries | 2, 4. Open a result with the keyboard and get back to the composer. |
| Ctrl+K → Public rooms / Public spaces | View public history, join a room or space, or request membership | A published room or space. Guests need an account to request membership. | `--element-directory` separates rooms from spaces and switches between Matrix and Orchard bridge. `--directory-servers` requests membership without leaving the draft, then joins a federated room. |
| Ctrl+K → Messages | Search the current room with the text from the picker | A selected room, outside public previews | `--recent-searches` searches for Newest in Element and Chatrix. `--links` chooses Messages below a matching DM with Down, clears the query with Up from an empty picker and checks that Home and a public preview omit Messages. |
| Room list → New conversation | Start chat, New room or New section | A second user, permission to create rooms or sections enabled | 4. Select an existing DM, create a private room and compare the new section on a second device. |
| Home → Explore public rooms | Browse or search public rooms | A discoverable room | 4. Join using the other account and exchange messages. |
| Room list → filters / sections | Unreads, People, Rooms, Mentions, Invites, plus Favourites and Low priority when sections are off. Expand, collapse, sort and manage sections. | Matching room types; unread DM mention | 2. Check which fixture rooms remain under each filter. |
| Room list → unread mention | Collapse Chats to see the mention on the heading. Expand it and open the DM to clear the mention and count. | Unread mention in Workshop DM, sections enabled | 2. `--visual` checks the 20 px accent icon and 4 px gap before the unread counter, then checks that both clear on read. `--sections` compares the collapsed heading in both clients. |
| Room list → long names and previews | Turn on Show message previews. Hover over the row or focus it and Tab through More Options and Notification options. | Long room and DM names, two-digit counts and a DM mention | 2. `--room-rows` compares the painted ellipses, badge and button positions, accessible names and menu actions at three list sizes. |
| Room context menu → Favourite / Low priority | Add or remove room tag | Joined room | 2, 4. Compare the tag on another signed-in device, then remove it. |
| Room context menu → Mark read / unread | Change the room's read state | Unread event or joined room | 2, 4. Check badge and read position after restart. |
| Room context menu → Notifications | Choose room notification level or inherit default | Joined room, push rules | 5. Trigger a mention and ordinary message under both settings. |
| Room context menu → Copy link / Invite / Leave / Forget | Copy permalink, invite person, leave room, remove left room | Forget requires a left room; invite requires permission | 4. Resolve the link, join as Bob, then leave and forget as Bob. |
| Invitation / room preview | Accept, decline, join or request to join | Invite, public room or knockable room respectively | 4. Compare membership from both clients. |
| Room header → avatar / name | The avatar opens room settings. The single-line title toggles Room info. Read the topic there or in the group room introduction. | Room-state permission to save edits | 2, 3, 5. `--visual` checks both edges of the 63 px title target, the ellipsis before the history icon and the gap to the first action with a populated topic. `--room-settings` checks that Bob sees Alice's topic edits. |
| Room header → face pile / info / threads | Open members, summary or thread list | Open room; at least one thread for nonempty list | 2, 4. Preserve draft, scroll anchor and selected room. |
| Room header → Chat | Show or hide the conversation beside a widget. Close in the Chat header hides it too. | Maximised room widget and a layout with a right panel | `--widgets` checks reopening after restart, the room draft and a second device. `--layout` checks the saved chat width after switching cards. |
| Header → voice / video | Start, join, minimise or maximise a call; handle ringing | Peer, configured calling service and devices | 4. Hear the other party; share a screen and reconnect. |
| Timeline → sender / avatar | Open person's card | Visible event | 3. `--polls` opens the sender's profile without voting. `--audio` opens it in both the room and thread without playing either recording. `--historical-profiles` checks pictures and names before and after a rename. |
| Timeline → date and unread dividers | Read a date, jump to the first unread message with Shift+Page Up or dismiss with Escape. | Joined room spanning midnight, unread messages above the viewport | [Paired measurements](#date-and-unread-dividers). `--read-markers` also clicks the jump and Mark all as read buttons and checks receipt timing. |
| Timeline → timestamp / reply reference | Jump to an event or related event | Event or relation | `--timestamps` hovers an earlier message and clicks its clock to highlight it. Check the target event after paging back. |
| Timeline or thread → Matrix ID or room alias | Open a profile, room or public preview | Plain message with a full ID or alias | `--links` opens Charlie's profile from Bob's message and previews Juniper from a thread. `--message-selection` drags within and across an ID. |
| Room or thread → read receipts | Open the list beside the receipt. Up and Down wrap, Home and End go to the ends, and Enter opens a profile. Escape, Tab or a click outside dismisses the list. | Other readers on an event and receipt visibility enabled | `--receipts` checks Bob's clock and profile. `--receipt-group` checks keyboard focus as readers arrive and leave. `--threads` opens Alice's profile without losing the room draft. `--visual` compares the popup with Element. |
| Room or thread → Message Actions | Hover a message or Tab to it. Move between actions with Left, Right, Home and End. Escape returns from Options or the reaction picker. | Actions depend on the event, sender and room permissions. | [Paired measurements](#message-actions). `--message-tools` checks the same events in both clients. `--edit-keys` continues to Edit after cancelling React. |
| Message menu → Reply / Reply in thread / Quote | Address a message in a room or thread; insert selected text as a Markdown quotation | Reply needs a remote event ID. Quote needs nonblank text from one message body. | 4. `--message-selection` inserts a quote between two words in a draft. The peer receives the edited text. Quoting a formatted thread reply leaves the room draft intact. |
| Message menu → Edit / Remove | Edit own content; redact with optional reason | Own editable event or sufficient redact power | 4. Verify the original row changes on both clients. |
| Message → (edited) | Compare versions, including changes to formatting and links | Visible edited message in the room, thread or pin list | 4. `--edit-keys` swaps bold and italic on both sides of Pinecone. The two replacements appear in red and green. Pinecone appears once in its normal color. |
| Message menu → React | Add or retract an emoji reaction | Reactable event | 4. Compare counts on the same event on both accounts. |
| Message menu → Copy / Copy link / Share / Forward | Copy selected text or a permalink, share a link to the room or event, forward to another room | Copy needs a selection in the panel. Forward needs a writable destination. | 4. `--message-selection` copies within and across messages and checks panel boundaries. `--message-sharing` opens Alice's event link as Bob. `--element-messages` receives a forwarded thread reply as an ordinary DM. |
| Message menu → Pin / Unpin | Update the room's pinned events | Pin state permission | 4. Open Pins as Bob; the same event appears and disappears. |
| Message menu → Report / View source / View related event | Report with reason; inspect and edit source; navigate to a relation | View source needs no developer setting. Editing requires ownership of an editable message or permission to send state. View related event requires a relation and developer mode. | 4, 5. `--message-source` sends a formatted replacement from the JSON editor, changes a room topic as the owner and checks the ordinary member's controls. It follows a reply 35 events back, distinguishes missing keys from a cached-only source offline and preserves both drafts. |
| Message menu → preview / external link / map | Control link preview or open referenced URL/location externally | Link, preview or `geo:` location | 4, 5. Compare enabled/disabled previews and map coordinates. |
| Message → image | View the sender, jump to the message, zoom, drag, rotate, download, open Options or close | The source must still be visible. Public previews and profile pictures omit the sender profile button, message jump and Options. | 2, 4. [Image viewer measurements](#image-viewer). |
| Pending or failed item → retry / cancel | Retry a message or failed reactions; discard unsent item | Offline or rejected send | 4. Restore permission, retry once, cancel another send and check the recipient. |
| Poll → vote / results / end | Vote, inspect results or end poll | Poll event; end requires author or moderation permission | 4. Vote as Bob and end as Alice; compare results. |
| Composer → text / formatting / emoji | Send text, Markdown or rich text, emote and emoji; complete a mention | Writable room | 4. Check rendered formatting and notification of the mentioned user. |
| Composer → attachment / paste / drop | Preview, caption, send or cancel file | Readable selected file or clipboard/drop data | 4. Compare decrypted image pixels or file contents on the recipient. |
| Composer → voice message / sticker / location / poll | Record and review audio, choose sticker, share location, create poll | Microphone or OS permission; sticker integration for stickers | 4. Play, display or vote on the result as Bob. |
| Composer → slash command | Format/send, navigate, edit room/profile, moderate, verify, debug or control call | Depends on command and user role | 4. `--commands` opens `/help` without posting an event, changes the topic, ignores and unignores a sender, rotates a Megolm session and converts a DM in both directions. `--links` opens and sends to an existing DM. See [the pinned registry][commands] for the full list. |
| Right panel → People → member list | Click a row or use Up, Down, Home and End, then Enter to open a profile | A joined room | `--accessibility` measures 56 px rows and a 32 px photo, checks each focus change and opens Bob's profile with Enter. |
| Profile → Back / Close | Back or Escape returns to the previous card. Close dismisses the whole panel. | A previous card adds Back. Profiles opened from chat alone have Close. | `--avatars` keeps the member list scrolled to Zinnia. `--presence` checks the open profile as Bob goes away, then hides presence by homeserver and closes both cards. |
| Profile → actions / shared rooms | Tab between groups. Up and Down wrap within a group. Home and End go to its first and last entries. | Skip disabled actions. Keep the focused row in view. | `--accessibility` checks the actions, contact editor and shared rooms. `--avatars` skips an invitee's unavailable receipt. |
| Profile → picture | View, zoom, rotate and save the original image | A profile picture is set | `--avatar-commands` compares the download with the uploaded PNG and replaces the picture while another person is viewing it. |
| Profile → Verify User | Compare a one-time code on both devices. A verified identity shows a green badge. | A contact with cross-signing keys and a device. Guests get the sign-in flow. | `--identity` checks the open profile across a reset and a second comparison. `--accessibility` checks the unavailable state. |
| Timeline → verification request | Show the request and the other user's Matrix ID. Copy its link. | An in-room `m.key.verification.request`. Only the app-owned verification screen can confirm a match. | `--identity` checks both sides of the DM and the context menus. |
| Profile → Power level | Select Default, Moderator, Admin or a custom integer. Restricted sets level zero when the room default differs. | Joined member. Read-only without permission. Confirm self-demotion and promotions to your own level. | `--roles` checks custom levels, preserved room data, keyboard selection and a permission change during confirmation. |
| Profile → Mute / Unmute | Set the member's power just below the posting threshold or restore it to that threshold. | Another joined member with lower power in an active chat. Requires power-level permission. | `--roles` checks Bob's composer and changes the threshold while his profile stays open. Chatrix uses `m.room.encrypted` in encrypted rooms so the action affects the event type sent. Element 1.12.25 always reads `m.room.message`. |
| People → room roles | Show Owner for a creator with infinite power, Admin from 100 and Moderator from 50. A directory match keeps the person's room name, picture and role. | Room power levels. Invite follows the room's invitation threshold. | `--accessibility` changes Bob's level from 75 to 100 and back to the default. Demotion removes Send invitation while the form is open. The guest check in `--guest` filters People without offering Invite. |
| People → Invite / Search room members | Invite opens the room invitation form. Filter members by name, Matrix ID or private label. Enter also searches the homeserver directory. | Invite requires permission. At 20 rows, including the divider before invitations, search stays open and Invite becomes an icon. Chatrix also offers search in smaller rooms. | `--accessibility` opens Invite, filters to zero and one result and returns through Room info. `--avatars` opens a room with 48 members. |
| People → Invited → Withdraw invitation | Show the pending invitation on the profile. Withdraw it with an optional reason. | Requires permission to kick this invitee. Accepting the invitation cancels the open confirmation. | `--avatars` accepts while the prompt is open. `--moderation` withdraws an invitation, checks the directory result and sends `/remove` and `/kick` with reasons. |
| Profile → Remove from room / Ban from room / Unban from room | Review the person and room, add an optional reason and apply or cancel. Escape returns to the action. | The moderator needs the corresponding permission and higher power than the target. | `--moderation` checks the stored membership and reason for each action. `--roles` demotes the moderator during a ban review. |
| Profile → Remove messages | Review the loaded events from one sender. Preserve system messages starts checked. Always exclude redactions, redacted events, room creation, server ACLs and encryption. Chatrix shows the review inline and keeps the original set when new messages arrive. | Joined room, permission to redact others. Includes your own profile and higher-power targets. Excludes spaces. | `--bulk-redaction` checks demotion, cancellation, both checkbox states, an intervening encrypted message and the empty review. |
| People → pending email invitation | Search by display name, open the invitation to see who sent it and choose Revoke invite. | Power above the kick threshold and permission to send `m.room.third_party_invite` state. | `--avatars` changes the threshold while the card is open. Replacing the invitation closes the old card. Revoking the replacement clears only its state key. |
| Timeline → email invitation | Show the name used when sending or revoking the invitation. If the previous name is missing, show "someone". | Room history. The name comes from the event, independent of the current member list. | `--avatars` shows Orchid, the new invitation to Orchard and the revocation for Orchard. A signed exchange for Yarrow leaves one Matrix invite in People even though the original email state still exists. |
| Right panel → People → contact | Message, mention, invite, share ID, jump to read receipt, ignore or verify | Another member; cross-signing for verification | 3, 4. Persist an ignore change; compare SAS on both accounts. |
| Profile → Ignore / Unignore | Review the Matrix ID and confirm Ignore. Escape cancels. Unignore takes effect immediately. | Another person, signed-in accounts only. Guests get the registration prompt. | `--privacy` checks cancellation, encrypted previews, pending invitations and unignore on another device. `--receipt-group` checks the live typing indicator. |
| Profile → Copy Matrix ID / Share profile | Click the ID to copy it. Share profile offers a matrix.to link, QR code and external sharing. | Any open profile, including your own. `UIFeature.shareQrCode` and `UIFeature.shareSocial` control the optional buttons and code. | `--message-sharing` compares both clipboard values with the Matrix ID, decodes the QR codes for Alice and Bob and checks that Bob's private label stays local. |
| Profile → Jump to read receipt | Highlight the latest event the person has read in this room. Keep the profile open beside the conversation. | Another person with a known room receipt. Disabled without a receipt or in a space. | `--receipt-group` follows Ivy's receipt from Brook to Willow with the pointer and Enter. `--receipts` checks that Bob's private receipt never moves Alice's target. |
| Profile → Mention | Insert a mention at the room caret and focus the editor. Preserve the selected text and the thread draft. | Another person in a room where you can post. | `--commands` checks the draft at both widths and the delivered `m.mentions`. `--threads` opens a reader's profile in a thread and checks the room draft. |
| People → member actions | Grant/revoke role, kick, ban, unban, remove messages, process join requests | Moderator/owner outranks target | 4, 5. Verify changed membership or power from a second client and deny a lower-power attempt. |
| Right panel → Files / Pins / Threads / Polls | Browse related events, open original, download or unpin | Matching event type; permission to unpin | 2, 4. Open an older result and return to the timeline. |
| Room info → Files | Browse room and thread attachments, open the original event, play media or save a file. Back returns to Room info. Guests can sign in or create an account. | Registration follows the deployment setting. | `--attachments` checks live encrypted files, older history and both header buttons. `--pin-media` opens a live thread reply from Files. `--visual` compares the empty panel in both themes. The guest journey cancels both account prompts and returns to Files. |
| Room info → Room picture / Leave room | Open the full-size picture or review leaving the room. | A fallback initial has no picture to open. Leaving requires confirmation. | `--room-report` clicks the picture, closes the viewer and cancels Leave room. The draft stays visible and the peer still sees a joined member. |
| Room info → Action menu | Tab into the menu. Move with Up, Down, Home or End. Press Enter to activate the focused action. | The menu skips disabled actions. | `--room-report` wraps between Favourite and Leave room, checks that the focused row scrolls into view and presses Enter to review leaving. |
| Room info → Search / Export chat / Share / Report | Search joined history, export messages/media, share the room or latest event, or report the room | Local index for encrypted search; readable history | 4, 5. `--message-sharing` checks both links. `--search-index` finds an event offline. `--room-report` verifies delivery and membership. `--chat-export` checks all three formats and ranges, cancels history pagination offline and compares a decrypted attachment with its sender's file. A file over the selected limit retains its caption in the transcript. |
| Right panel → Extensions / widget menu | Add, open, approve or revoke permissions, pop out or remove a widget | Sign-in for widget actions. Room permissions for shared changes. | `--widget-permissions` verifies which messages reach a peer and when a standalone URL opens. `--guest` cancels sign-in and registration, then checks the registration switch after restart. |
| Account settings → Encryption / Sessions | Pair, verify, recover, manage backup or import/export keys | Keys, second device or recovery credentials | 5. Recover old history with the other sessions offline. |
| Room / space settings → General / Advanced | Manage aliases, publishing, access, version/upgrade and predecessor | Administrator; published directory for visibility checks | 4, 5. Resolve the alias and follow the replacement room from another account. |
| Desktop menus / tray | Open preferences, use edit/clipboard actions, zoom, manage windows, invoke help, quit | OS and configured tray/window options | 5. See the [per-command desktop checklist](element-controls.md#desktop-menus). |
| Keyboard shortcuts | Composer editing/autocomplete, room/space movement, timeline navigation, panels, search, calls and help | Appropriate focused panel; OS-dependent modifiers | 2, 5. Drive every applicable [binding][keys] via the window system, including while typing. |

### Date and unread dividers

`scripts/test-synapse --timeline-dividers` opens Midnight as Alice in Element Desktop 1.12.25 and Chatrix. A Synapse application service sends the same messages to both clients with explicit timestamps. The test holds both marker timers at 180 seconds for screenshots. `--read-markers` checks the timers separately.

The 16 `pair-{theme}-{density}-{size}-{width}.png` files show Element on the left. Both windows use Noto Sans at 1×, 1120 × 740 or 640 × 740. The table gives window y coordinates at 640 px in both themes. The three one-pixel rules label "Mon, Jan 15, 2024", "Yesterday" and "Today". The last column gives the top of the two-pixel line after Cedar.

| Layout and text size | Element dates | Chatrix dates | Read line, Element / Chatrix |
|---|---|---|---|
| Comfortable 16 px | 318, 415, 513 | 324, 421, 518 | 596 / 602 |
| Compact 16 px | 361, 446, 532 | 361, 446, 531 | 600 / 600 |
| Comfortable 22 px | 223, 346, 468 | 237, 358, 479 | 574 / 584 |
| Compact 22 px | 266, 377, 487 | 263, 375, 487 | 578 / 580 |

Both clients inset the date rules 18 px on the left and 32 px on the right. At 640 px the Today rule spans x=100..309 and 399..608 at default size, excluding the right endpoints. The solid green spans 103..605 in Element and 102..605 in Chatrix. Element tints the end pixels. After resizing back to 1120 px, Element's room can start at x=452 instead of 440. The test measures each gutter from the room edge.

| Paint | Dark | Light |
|---|---|---|
| Date rule | `#26282d` | `#e1e6ec` |
| Date text | `#ebeef2` | `#1b1d22` |
| Read line | `#007a62` | `#009b78` |

`scripts/divider_pixels.py` counts ink where the green channel differs from the background by more than 48. At 640 px and default size the three labels measure 119, 66 and 41 px wide in Element and 119, 66 and 40 px in Chatrix. At 22 px they measure 163, 91 and 56 px in Element. Chatrix's Today is still one pixel narrower and Yesterday measures 90 px in light mode. The largest vertical difference is 14 px on the first comfortable 22 px rule. Relative to the read line, the difference drops to 4 px.

At 1120 px, comfortable 16 px, Cedar and Maple were 72 px apart in Chatrix because the read line repeated the sender. Their text now starts 28 px apart, compared with 27 px in Element. A date still starts a new group. Both clients expose the date as a named separator. Clicking Today leaves it unfocused. Chatrix also names the read line "Read up to here" for assistive technology.

`pair-midnight.png` puts `m.fully_read` on Birch at 23:59. Element draws the line at y=499 above Today at 513. Chatrix used to put it below Today. It now draws the line at 505 and Today at 520. Cedar at 00:00 starts a new sender group.

With 67 messages after Willow, both clients show a 38 px jump button. Element places it at (1054, 88) with a green dot. Chatrix places it at (1058, 110) below Load earlier messages and omits the dot. `pair-jump.png` shows the result of Shift+Page Up from the draft. Chatrix highlights Willow, the last read message. Element leaves it unhighlighted. The line starts at y=265 in Element and 293 in Chatrix. Spruce, the first unread message, starts a new group eight minutes after Willow.

Escape returns to Dogwood with the draft intact. Before Escape, Synapse has the unthreaded receipt at Birch, the main receipt at Dogwood and `m.fully_read` at Willow. Chatrix used to leave the marker at Willow when Dogwood was outside the historical page. It now checks the stored main receipts too. The test verifies Chatrix's write to Dogwood before pressing Escape in Element, since both clients share Alice's account.

`pair-partial.png` shows a link to Seed150, halfway through 300 messages on January 14. Neither client inserts a date or read line on this page. Element shows its jump button even though the read position is newer. Chatrix offers Return to live. Ctrl+Home reaches Acacia in Chatrix, then Crocus after loading 40 earlier messages. Return to live restores Dogwood.

### Message Actions

`scripts/test-synapse --message-tools` opens the same Workshop DM in Element Desktop 1.12.25 and Chatrix on Synapse. Alice can pin and send. She and Bob each send two consecutive messages in the room and in Plant's thread. The test visits both the first line and the continuation at 1120 × 740 and 640 × 740, 1× Noto Sans, in light and dark with comfortable and compact spacing.

| Where | Alice's messages | Bob's messages | Toolbar widths, own / peer |
|---|---|---|---|
| Room | Maple, Birch | Willow, Cedar | 216 / 180 px |
| Thread | Garden, Tulip | Orchid, Rose | 180 / 144 px |

The [action order](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/viewmodels/room/EventTileActionBarViewModel.ts) is React, Reply, Reply in thread, Edit, Pin, Options. Only Alice's own messages offer Edit. Inside Plant, neither sender gets Reply in thread. The [buttons](https://github.com/element-hq/element-web/blob/a2a996a/packages/shared-components/src/room/timeline/event-tile/actions/ActionBarView/ActionBarView.module.css) measure 28 × 28 px, 36 px apart, with 4 px between each end button and the edge of the bar.

Element places the [36 px bar](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/res/css/views/messages/_MessageActionBar.pcss) immediately above the body. The room bar ends 8 px inside the message line. In a [thread](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/res/css/views/right_panel/_ThreadPanel.pcss) the right edges coincide. In the first Chatrix captures, compact room Options started at x=1080 instead of 968 at 1120 px. Thread Options started at x=1064 instead of 1068. On Garden, its top was 93 px above the text centre, compared with 47 px on the continuation Tulip.

After the fixes, Options starts at x=968 or 488 in the room and x=1068 or 588 in the thread. Garden's buttons start 45 px above the text centre. Chatrix dropped the large toolbar shadow. The border is `#323539` in dark mode and `#cdd3da` in light mode. The highlighted message uses `#1d1f24` and `#f0f2f5` respectively.

#### Compact room measurements

`--message-tools` measures the letters separately from the hover background in `pair-{dark,light}-compact-{640,1120}-Birch.png`. The table gives x ranges in window pixels, with the right edge excluded. The ink measurement uses a green-channel difference above 50. Light Chatrix ends one pixel earlier than dark on the last letter.

| Window | Birch | Chatrix before | Chatrix now, dark | Element |
|---|---|---|---|---|
| 640 | Ink | 127..161 | 165..199 | 165..199 |
| 640 | Hover | 126..624 | 100..528 | 100..528 |
| 1120 after resize | Ink | 485..519 | 523..557 | 527..561 |
| 1120 after resize | Hover | 484..1104 | 458..1008 | 462..1008 |

Both clients start the [message line](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/res/css/views/rooms/_EventTile.pcss) 18 px inside the room. Alice's name, Maple and Birch share a text column 64 px farther in. At 640 px the 30 px picture starts at x=108, the clock centres near x=123 and text starts at x=164. Birch has no second sender. Its 22 px highlight starts at y=550 in Chatrix and y=549 in Element. Bob's 14 px receipt beside Cedar spans x=579..593 or 1059..1073 in both clients. Previously Chatrix put the receipt below Cedar and used a 22 px sender picture.

`pair-initial-1120.png` starts both rooms at x=440. Juniper wraps after "toward" in both. On returning from 640 px, Element's room starts at x=444 and Chatrix's stays at 440. That accounts for the four-pixel shift above. In `pair-wrap-1120.png`, Element now moves "toward" to the second line. The sidebar widths remain unchanged in Chatrix.

At 640 px Element allows 330 px of text, leaving 34 px inside the highlight. `pair-wrap-640.png` shows three lines. The ink ends at x=482, 463 and 353 in Chatrix and 482, 464 and 353 in Element. Copy preserves the original string across both soft wraps. With timestamps on and text size set to 22 px, `pair-large.png` shows four lines in 120 px versus 121 px. GPUI counts the trailing space when wrapping. The shipped timeline allows one space in the end margin and approximates Compound's letter spacing with a 2% smaller Noto Sans size for plain text. Other fonts and formatted messages can wrap differently.

Hiding readers gives the line 80 px back in `pair-hidden.png`. Options moves from x=488 to 568. With readers restored, following Juniper's clock selects only its three body lines. `pair-selected.png` shows a 4 px stripe at x=100 and the background ending at x=528. The dark stripe is `#ecedef` in Chatrix and `#ebeef2` in Element. The wrapped highlight starts 3 px lower in Chatrix. Timelines narrower than 520 px and the side-panel chat keep their existing layout.

At 22 px the receipt centre is at y=614 in Chatrix and y=611 in Element. Clicking the restored receipt at default size opens the reader list. Escape returns focus to the receipt.

The six Juniper comparisons use dark mode. A separate Chatrix check hides readers in a 640 px window and adds a long thread reply to Alice's latest message, Marigold. The 24 px sent check used to start at y=614, inside the thread button at y=606..646. It now starts at y=575 beside the text, leaving 7 px above the button.

#### Toolbar checks

Alongside the six Juniper pairs, the test saves 64 hover pairs, 16 keyboard focus pairs and two clipped messages as `pair-*.png`, Element on the left. It counts pixels whose green channel differs from the button background by more than 25, allowing one pixel for antialiasing. React paints 18 × 18 px, Reply 16 × 14, Edit 17 × 17, Pin 14 × 18 and Options 14 × 4 in both clients. Reply in thread paints 18 × 16 in Element and 18 × 17 in Chatrix. The white focus ring on dark and amber `#e59700` ring on light span 30 × 30 px in Element. Chatrix draws its two-pixel ring inside the 28 × 28 button.

The focus pairs show Reply on Cedar and Rose. At 1120 px, with the pointer over a different sender, Tab reached Birch and Tulip in Chatrix. These continuations have a Tab stop on the row because they lack a sender button and a persistent timestamp. On the tall messages clipped at the top, Element placed Options above the viewport. Chatrix kept Options visible at y=80 in the room and y=88 in the thread. `--send-scroll` exercises the controls on scrolled rows.

Pointer Reply in Element previewed Cedar and Rose. After Escape closed Options, Element sometimes focused the document body and sometimes the button. Chatrix returned to Options and, after cancelling the picker, to React. Bob edited Cedar to Cypress while Options was open. Forward kept focus. Alice then clicked React and Reply on the edited message and on Rose. Synapse recorded both users' thumbs up on each original event. The room reply addressed Cedar's original ID. The thread reply addressed Rose under Plant. Both drafts survived.

### Image viewer

`scripts/test-synapse --image-viewer` opens Bob's four PNGs from the same Workshop DM events in Element Desktop 1.12.25 and Chatrix. The `pair-*.png` files show Element on the left. At 1× with Noto Sans, the test measures the solid picture pixels and a green marker inside them. It allows two pixels for filtered edges. These fitted bounds, `x, y, width, height` in window pixels, held in light and dark themes.

| Original | 1120 × 740 | 640 × 740 |
|---|---|---|
| Elm, 200 × 120 | 460, 341, 200, 120 | 220, 341, 200, 120 |
| Ash, 120 × 200 | 500, 301, 120, 200 | 260, 301, 120, 200 |
| Oak, 1600 × 900 | 28, 102, 1064, 598 in Element and 599 high in Chatrix | 16, 230, 608, 342 |
| Fir, 900 × 1600 | 379, 79, 362, 644 | 139, 79, 362, 644 |

Element's [68 px panel](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/res/css/views/elements/_ImageView.pcss) shrinks to 62.28 px above the picture. Chatrix used to wrap the toolbar at 640 px, putting Options and Close at y=88. The seven buttons now measure 32 × 32 px at y=15 in Chatrix and y=15.14 in Element. Zoom out starts at x=808 or 328. Zoom in, Rotate left, Rotate right, Download, Options and Close follow at 44 px intervals.

Focus starts on the sender picture. Tab visits the timestamp, then all seven tools, then the sender again. Chatrix also checks Shift+Tab back to Close and opens Bob's profile with Enter. Escape returns to the image link in Element and the keyboard source in Chatrix, with `ViewerDraft` intact. Opening by pointer in Chatrix preserves the previous draft caret. Redacting Fir while open closes the viewer and removes its image button.

| Action at 1120 × 740, dark | Element painted size | Chatrix painted size |
|---|---|---|
| Elm, one Zoom in | 220 × 132 | 218 × 130 |
| Elm, one X11 wheel notch from fit | 260 × 155 | 258 × 154 |
| Elm, click at the green marker from fit | 400 × 240 | 398 × 238 |
| Fir, one Zoom in | 452 × 678 | 452 × 678 |
| Fir, one wheel notch from fit | 631 × 678 | 632 × 678 |
| Fir, click from fit, clipped vertically | 899 × 678 | 900 × 678 |

Both clients held Elm's marker at 540,389 during wheel zoom. Drag moved it to 625,354. Clicking again restored fit. As in [ImageView.tsx](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/components/views/elements/ImageView.tsx), small pictures can enlarge to 2×. Rotating enlarged Elm right returned it to 120 × 200 with the marker at 572,381. Rotate left restored the original marker. Narrowing the window with Ash enlarged restored 120 × 200. Rotating fitted Fir gave Oak's landscape bounds.

Chatrix uses an opaque frame. Its top-left pixel matches Element's dimmed room at `#020203` in dark and `#0d0d0d` in light. It keeps an accent focus ring, a numeric date and a caption without the byte count.

Two differences on rotation or resize come from reading `setZoomAndRotation`, outside the measured cases. Chatrix centers a small picture when it fits again. Element keeps the previous pan offset. For an enlarged large picture, Chatrix keeps zoom at least as high as the new fit so Zoom out cannot make it bigger. Element can retain a zoom below that minimum.

Options returns to the originating message menu. `--gif-autoplay` exercises that menu and the timestamp in a thread. `--attachments`, `--guest` and `--avatar-commands` compare the saved original with the uploaded bytes after rotation. Public previews and profile pictures keep Download without the message actions. Chatrix sets initial focus to Close for these viewers. The tests do not check their Tab order.

### Long room rows

Run `scripts/test-synapse --room-rows` with Element Desktop 1.12.25, 1× scale and Noto Sans. Each `pair-*.png` shows Element on the left. The fixture leaves both chats unread. Garden has a long sender name and 11 unread messages. Rosalind has one mention followed by 11 messages. Both latest messages break after `Meeting`.

| Measurement | Element | Chatrix |
|---|---|---|
| Row x and width at 1120 × 740, default | 69, 370 px on launch, 367.5 px after manual End | 68, 371 px |
| Minimum expanded row width at 1120 × 740 | 199.8 to 200 px | 199 px |
| Grip at 640 × 740 without a saved width | 376.2 px | 371 px |
| Grip at 640 × 740 after manual maximum in dark or minimum in light | 205.2 px | 205 px |
| Enter at 640 × 740 after an intermediate wide width | 205.2 px | 205 px |
| Grip at 768 × 740 with 35% saved at 1120, resizing through 769 | 244.3 px | 244 px |
| First DM and next room height, both densities | 48 and 52 px | 48 and 52 px |
| First painted pixel of the name and preview, relative to row left | 65 px | 65 px |
| DM name and preview top, relative to row top | 7 and 27 px | 7 and 28 px |
| Space after the final painted dot | 9 to 18 px | 9 to 17 px |

Both buttons measure 24 × 24 px, with their left edges 72 and 44 px from the right edge of the row. The journey clicks inside More Options at 640 px and opens Notification options with Tab and Enter at minimum width. Escape closes each menu. Chatrix keeps the workshop draft. Its focus ring uses the accent color. Element uses a contrasting outline. Font rendering and the final visible letter can differ.

Element announces "12 unread mentions" for Rosalind. Chatrix announces "12 unread notifications, including 1 mention". Both keep the full name available when only a few letters fit. Chatrix includes the chat name in both action labels. `--previews` checks concealed spoilers in the row and its tooltip.

#### How Element reopens the list

Element Desktop 1.12.25 uses [200 to 370 px limits](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/components/structures/LoggedInView.tsx#L700-L716). [ResizerViewModel](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/viewmodels/structures/ResizerViewModel.ts) saves whole percentages on the device. A grip click requests the saved percentage or 100% on a fresh device. Enter uses the last expanded share remembered by [react-resizable-panels 4.12.2](https://github.com/bvaughn/react-resizable-panels/blob/4.12.2/lib/global/event-handlers/onDocumentKeyDown.ts). [Window resizing](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/viewmodels/structures/auto-collapse/behaviours/CollapseOnWindowResizeBehaviour.ts) collapses the list at 768 px or below.

At 1120 px, End after a manual resize saved 35%. The minimum was 200 of 1050 px. Rounding down to 19% hit the minimum again and left the previous setting intact. A drag to 262.5 px saved 25%. At 640 px, both saved percentages fell below the minimum. The grip left 558 px for the two panels. Element rounded 200 of 558 to 36%, giving 200.875 px. After the 50 ms debounce the grip became a border, leaving 570 px. The row settled at 205.203 px. With no saved size, the same steps gave 66%, first 368.28 px and then 376.20 px.

The earlier 204.3 px capture came from clicking while [UIStore](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/stores/UIStore.ts) still marked the window as resizing. Element skipped rounding and kept 35.842% even after that one-second interval ended. `--room-rows` waits for the interval to **end before clicking**, then checks the separator, percentage, device value and painted row.

Chatrix stores the wide width in pixels and the grip percentage separately in the device's `selection.json`. Editing the width in the explorer clears the percentage. Chatrix respects layout limits even when Element's border change takes the row past its nominal maximum. A narrow drag or arrow key changes the temporary width. Collapse and reopen to keep it. Widen the window to restore the wide width and collapse choice. Element saved 48% after the narrow drag and carried the resized panel back into the wide window.

#### Typing after selecting a space

On Linux with Noto Sans at 1×, `--keyboard` clicked the active Outside space row in Element Desktop 1.12.25. The row kept focus until the first letter of `Birch` moved focus to the composer. At 640 px, [SpaceStore](https://github.com/element-hq/element-web/blob/a2a996a/apps/web/src/stores/spaces/SpaceStore.ts) restored Encrypted workshop for Lab and Outside space for Home. Each switch focused that room's composer. The test typed the last letter of each Home draft after widening to 1120 px.

| At 640 px | Lab, then Home | List at 1120 px | Workshop draft | Outside draft |
|---|---|---:|---|---|
| Closed, 35% saved | Click, Enter | 367.5 px | `Ash` | `BirchLeaf` |
| Grip reopened, 36% saved | Enter, click | 200.875 px | `AshTree` | `BirchLeafBud` |

Both switches left the closed list closed. With the grip open, the list stayed at 205.203 px of 570 px through both switches.

Chatrix opens the filtered list beside the current chat. In `--layout`, clicking Lab at 640 px left Outside space open even though its row disappeared. Typing produced `BookmarkHereLab`. Enter on Home followed by widening produced `BookmarkHereHome`. The test removed each suffix before the next step. Selecting the workshop produced `AshTrees`, then returning to Outside space produced `BookmarkHereNow`. The same edits worked after restart with personal copies of the rail, room list and composer and the wide list saved closed.

A focused row keeps focus if it survives the resize. If it disappears, typing resumes in the visible chat. Widening with a room menu open restored its keyboard controls. Clicking Lab to reopen the hidden list dismissed that menu and let the next keys reach the draft.

### Conditional slash commands

The [command registry][commands] assigns commands to room or thread composers. `/help` should list commands that the current composer can use. The following entries have separate prerequisites or acceptance checks.

| Command | When Element offers it | What to check |
|---|---|---|
| `/invite <address> [reason]` | Room composer, invitations enabled | Try a Matrix ID, a private profile and an email address. Cancel the private-profile warning and check membership. An email invite needs an identity server. With none selected, cancel the offer to use the configured default and check that no address was sent. |
| `/addwidget <url or embed code>` | Room composer, widgets and adding integrations enabled | Add a web URL and an iframe URL as an admin. Deny a member without permission to set the widget state. Check loading and capability consent on the receiving client. Jitsi calls belong to the calls milestone. |
| `/devtools` | Room or thread composer | Open Matrix developer tools for the current room or thread. Closing the tools should restore the draft. The desktop application's inspector is a different control. |
| `/confetti`, `/fireworks`, `/rainfall`, `/snowfall`, `/spaceinvaders`, `/hearts` | Room composer | Run `--effects` to check the [message type][effects], plain body and [selected mentions](element-controls.md#room-mentions) on the receiving account. Check the fallback emote with no argument. Disable **Show chat effects** and verify the text remains visible. Thread replies should not trigger animations. |
| `/jumptodate <YYYY-MM-DD>` | Labs: Jump to date | Future milestone. Open the first event at or after the date. Invalid input should leave the room open. |
| `/status <emoji> <text>` | Labs: User status | Future milestone. Compare the published emoji and status text on a second client. |
| `/holdcall`, `/unholdcall` | Room composer, call in progress for the action to apply | Calls milestone. Verify the effect on the peer during a live call. |

[commands]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/slash-commands/SlashCommands.tsx
[effects]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/effects/index.ts
[keys]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/accessibility/KeyboardShortcuts.ts

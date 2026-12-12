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
| Room list → New conversation | Start chat, New room or New section | A second user, permission to create rooms or sections enabled | 4. Select an existing DM, create a private room and compare the new section on a second device. |
| Home → Explore public rooms | Browse or search public rooms | A discoverable room | 4. Join using the other account and exchange messages. |
| Room list → filters / sections | Unreads, People, Rooms, Mentions, Invites, plus Favourites and Low priority when sections are off. Expand, collapse, sort and manage sections. | Matching room types; unread DM mention | 2. Check which fixture rooms remain under each filter. |
| Room context menu → Favourite / Low priority | Add or remove room tag | Joined room | 2, 4. Compare the tag on another signed-in device, then remove it. |
| Room context menu → Mark read / unread | Change the room's read state | Unread event or joined room | 2, 4. Check badge and read position after restart. |
| Room context menu → Notifications | Choose room notification level or inherit default | Joined room, push rules | 5. Trigger a mention and ordinary message under both settings. |
| Room context menu → Copy link / Invite / Leave / Forget | Copy permalink, invite person, leave room, remove left room | Forget requires a left room; invite requires permission | 4. Resolve the link, join as Bob, then leave and forget as Bob. |
| Invitation / room preview | Accept, decline, join or request to join | Invite, public room or knockable room respectively | 4. Compare membership from both clients. |
| Room header → avatar / name / topic | Open room settings or details; change room metadata | Room-state permission to save | 2, 3, 5. Alice edits; Bob gets the change without reopening the room. |
| Room header → face pile / info / threads | Open members, summary or thread list | Open room; at least one thread for nonempty list | 2, 4. Preserve draft, scroll anchor and selected room. |
| Header → voice / video | Start, join, minimise or maximise a call; handle ringing | Peer, configured calling service and devices | 4. Hear the other party; share a screen and reconnect. |
| Timeline → sender / avatar | Open person's card | Visible event | 3. `--polls` opens the sender's profile without voting. `--audio` opens it in both the room and thread without playing either recording. `--historical-profiles` checks pictures and names before and after a rename. |
| Timeline → unread marker / timestamp / reply reference | Jump to unread position, event or related event | Marked/read event or relation | `--timestamps` hovers an earlier message and clicks its clock to highlight it. Check the target event after paging back. |
| Timeline or thread → Matrix ID or room alias | Open a profile, room or public preview | Plain message with a full ID or alias | `--links` opens Charlie's profile from Bob's message and previews Juniper from a thread. `--message-selection` drags within and across an ID. |
| Timeline → read receipts | Show readers and local times, open a profile or close the list | Other readers on an event and receipt visibility enabled | `--receipts` checks Bob's clock, profile and Escape. `--receipt-group` checks the fourth and fifth readers and the open list as receipts move. |
| Message menu → Reply / Reply in thread / Quote | Address a message in a room or thread; insert selected text as a Markdown quotation | Reply needs a remote event ID. Quote needs nonblank text from one message body. | 4. `--message-selection` inserts a quote between two words in a draft. The peer receives the edited text. Quoting a formatted thread reply leaves the room draft intact. |
| Message menu → Edit / Remove | Edit own content; redact with optional reason | Own editable event or sufficient redact power | 4. Verify the original row changes on both clients. |
| Message menu → React | Add or retract an emoji reaction | Reactable event | 4. Compare counts on the same event on both accounts. |
| Message menu → Copy / Copy link / Share / Forward | Copy selected text or a permalink, share a link to the room or event, forward to another room | Copy needs a selection in the panel. Forward needs a writable destination. | 4. `--message-selection` copies within and across messages and checks panel boundaries. `--message-sharing` opens Alice's event link as Bob. `--element-messages` receives a forwarded thread reply as an ordinary DM. |
| Message menu → Pin / Unpin | Update the room's pinned events | Pin state permission | 4. Open Pins as Bob; the same event appears and disappears. |
| Message menu → Report / View source / View related event | Report with reason; inspect and edit source; navigate to a relation | View source needs no developer setting. Editing requires ownership of an editable message or permission to send state. View related event requires a relation and developer mode. | 4, 5. `--message-source` sends a formatted replacement from the JSON editor, changes a room topic as the owner and checks the ordinary member's controls. It follows a reply 35 events back, distinguishes missing keys from a cached-only source offline and preserves both drafts. |
| Message menu → preview / external link / map | Control link preview or open referenced URL/location externally | Link, preview or `geo:` location | 4, 5. Compare enabled/disabled previews and map coordinates. |
| Pending or failed item → retry / cancel | Retry a message or failed reactions; discard unsent item | Offline or rejected send | 4. Restore permission, retry once, cancel another send and check the recipient. |
| Poll → vote / results / end | Vote, inspect results or end poll | Poll event; end requires author or moderation permission | 4. Vote as Bob and end as Alice; compare results. |
| Composer → text / formatting / emoji | Send text, Markdown or rich text, emote and emoji; complete a mention | Writable room | 4. Check rendered formatting and notification of the mentioned user. |
| Composer → attachment / paste / drop | Preview, caption, send or cancel file | Readable selected file or clipboard/drop data | 4. Compare decrypted image pixels or file contents on the recipient. |
| Composer → voice message / sticker / location / poll | Record and review audio, choose sticker, share location, create poll | Microphone or OS permission; sticker integration for stickers | 4. Play, display or vote on the result as Bob. |
| Composer → slash command | Format/send, navigate, edit room/profile, moderate, verify, debug or control call | Depends on command and user role | 4. `--commands` opens `/help` without posting an event, changes the topic, ignores and unignores a sender, rotates a Megolm session and converts a DM in both directions. `--links` opens and sends to an existing DM. See [the pinned registry][commands] for the full list. |
| Right panel → People → contact | Message, mention, invite, share ID, jump to read receipt, ignore or verify | Another member; cross-signing for verification | 3, 4. Persist an ignore change; compare SAS on both accounts. |
| People → member actions | Grant/revoke role, kick, ban, unban, remove messages, process join requests | Moderator/owner outranks target | 4, 5. Verify changed membership or power from a second client and deny a lower-power attempt. |
| Right panel → Files / Pins / Threads / Polls | Browse related events, open original, download or unpin | Matching event type; permission to unpin | 2, 4. Open an older result and return to the timeline. |
| Room info → Search / Export chat / Share / Report | Search joined history, export messages/media, share the room or latest event, or report the room | Local index for encrypted search; readable history | 4, 5. `--message-sharing` checks both links. `--search-index` finds an event offline. `--room-report` verifies delivery and membership. `--chat-export` checks all three formats and ranges, cancels history pagination offline and compares a decrypted attachment with its sender's file. A file over the selected limit retains its caption in the transcript. |
| Right panel → Extensions / widget menu | Add, open, approve/revoke capabilities or remove widget | Widget service, configured integration and sufficient power | 4, 5. Deny then allow the requested capability; verify the difference. |
| Account settings → Encryption / Sessions | Pair, verify, recover, manage backup or import/export keys | Keys, second device or recovery credentials | 5. Recover old history with the other sessions offline. |
| Room / space settings → General / Advanced | Manage aliases, publishing, access, version/upgrade and predecessor | Administrator; published directory for visibility checks | 4, 5. Resolve the alias and follow the replacement room from another account. |
| Desktop menus / tray | Open preferences, use edit/clipboard actions, zoom, manage windows, invoke help, quit | OS and configured tray/window options | 5. See the [per-command desktop checklist](element-controls.md#desktop-menus). |
| Keyboard shortcuts | Composer editing/autocomplete, room/space movement, timeline navigation, panels, search, calls and help | Appropriate focused panel; OS-dependent modifiers | 2, 5. Drive every applicable [binding][keys] via the window system, including while typing. |

### Conditional slash commands

The [command registry][commands] assigns commands to room or thread composers. `/help` should list commands that the current composer can use. The following entries have separate prerequisites or acceptance checks.

| Command | When Element offers it | What to check |
|---|---|---|
| `/invite <address> [reason]` | Room composer, invitations enabled | Try a Matrix ID, a private profile and an email address. Cancel the private-profile warning and check membership. An email invite needs an identity server. With none selected, cancel the offer to use the configured default and check that no address was sent. |
| `/addwidget <url or embed code>` | Room composer, widgets and adding integrations enabled | Add a web URL and an iframe URL as an admin. Deny a member without permission to set the widget state. Check loading and capability consent on the receiving client. Jitsi calls belong to the calls milestone. |
| `/devtools` | Room or thread composer | Open Matrix developer tools for the current room or thread. Closing the tools should restore the draft. The desktop application's inspector is a different control. |
| `/confetti`, `/fireworks`, `/rainfall`, `/snowfall`, `/spaceinvaders`, `/hearts` | Room composer | With an argument, compare the [effect message type][effects] and its text on a second client. With no argument, check the fallback emote. Disable **Show chat effects** and verify the animation disappears while the text remains. Thread replies should not trigger animations. |
| `/jumptodate <YYYY-MM-DD>` | Labs: Jump to date | Future milestone. Open the first event at or after the date. Invalid input should leave the room open. |
| `/status <emoji> <text>` | Labs: User status | Future milestone. Compare the published emoji and status text on a second client. |
| `/holdcall`, `/unholdcall` | Room composer, call in progress for the action to apply | Calls milestone. Verify the effect on the peer during a live call. |

[commands]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/slash-commands/SlashCommands.tsx
[effects]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/effects/index.ts
[keys]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/accessibility/KeyboardShortcuts.ts

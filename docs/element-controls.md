# Element settings controls

Baseline: Element Desktop 1.12.25. The [registry](element-settings.md) gives the storage levels for each key. The scope below is where the dialog writes. A test describes what to observe; a script name identifies an automated check.

## Room and space settings > General

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Name, topic and picture | Save changes applies the edited fields. Cancel restores their original values. Topics support Markdown. | A separate state permission controls each field | `--spaces` saves a picture, name and topic together and checks the rail. In `--room-settings`, cancelling restores the picture and discards a topic edit. Saving a bold word writes both plain and HTML topic content. Bob sees the formatted topic in Room info and the plain fallback in the read-only editor. |
| Leave / Cancel | Keep all child memberships by default. For a space, choose all or specific joined descendants. | Changes only the signed-in user's membership; the dialog warns about losing the last administrator | `--spaces` cancels once, leaves a private space while keeping the open chat, then leaves another space and its selected child. It checks all three resulting memberships on the server. |

## Room and space access

Element 1.12.25 exposes room access under **Security & Privacy** and space access under **Visibility**. The homeserver stores these choices. `scripts/test-synapse --room-settings` opens both settings pages from the chat UI and checks what a second user can see or do.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Who can join | Current `m.room.join_rules`; invitation only, public or members of selected spaces. Ask to join requires a supported room version and the `feature_ask_to_join` switch. | Room or space state; editing requires permission to send the join rule. The space picker is available in room versions supporting Element's restricted-room baseline. | Cancel making an encrypted room public, then confirm and check the member's view. The peer knocks on the space, then joins after it becomes public. |
| Space members > Apply selection / Cancel | Choose one or more spaces. With none selected, applying restores invitation-only access. | `m.room.join_rules.allow`; existing unknown rooms are shown by ID. | `--room-settings` attempts to join the same restricted room before and after joining an allowed space: the first request fails, the second succeeds. Clear the selection and check the join rule again. |
| Ask to join / Space members > Upgrade required | Upgrade to version 7 for knocks or version 9 for space membership. Cancel keeps the current room. | Older rooms; requires permission to change join rules and upgrade. Ask to join also requires `feature_ask_to_join`. | `--upgrade` opens version 7 of Cloister and enables knocks there. Upgrading again opens version 9, where Lab members can join. The confirmation warns about Bay, whose child link the user cannot edit. Bay keeps its original link. |
| Enable encryption | Permanent. New messages use Megolm; existing messages keep their original format. Public rooms have an additional confirmation. | Room state, requires permission to send `m.room.encryption` | `--room-settings` checks the ordinary member's read-only status, cancels, then enables encryption in an existing public room. The peer reads the next message while the server stores ciphertext. |
| Enable encryption > Learn more | Open the deployment's `help_encryption_url`, default `https://element.io/help#encryption` | Final confirmation before sending `m.room.encryption` | `--room-settings` opens the configured guide, then cancels. The member still sees encryption disabled. |
| Enable encryption in public room > Create a private room instead | Start room creation with private access and encryption on | Alternative in the first confirmation. The original room keeps its join rule and encryption state. | `--room-alternatives` creates Seedlings. The server records Megolm there and rejects Bob's join. Glasshouse remains public and unencrypted. |
| Make encrypted room public > Create a public room instead | Start room creation with public access and encryption off | Alternative to changing the original room's join rule | `--room-alternatives` cancels once and compares the joined room IDs, then creates Glasshouse. Bob can join it without an invitation. After leaving the original workshop he cannot rejoin it; Alice's workshop draft survives. |
| Who can read history | Current `m.room.history_visibility`; shared by default. Choices depend on encryption, join rule and whether this is a space. | Room or space state; separate history visibility permission. `UIFeature.roomHistorySettings` controls the room setting. | `--room-settings` changes history, then restarts with the room control disabled. The space's world-readable setting stays visible. |
| Who can read history > Learn more | Open Element's [history-sharing explanation](https://element.io/en/help#e2ee-history-sharing) | Available with the room history control, including for members without edit permission | `--room-settings` opens the link as Bob and checks the address passed to the desktop. Disabling the history setting on Alice's device removes its help link too. |
| Advanced > Guest access | Allowed or forbidden; reflects `m.room.guest_access`. | Public room or space; requires permission to change guest access. | Toggle in the space. The peer reads the resulting `can_join` state after joining. |
| Publish in the room directory | Listed or unlisted on this homeserver. | Separate from the join rule. Server publication rules apply; listing spaces requires server support. | Publish a public space and find its ID by name using another account's directory search. Unpublish and repeat the search. |
| Ask to join > Room directory | Publish or unpublish without changing who can join | Available when the join rule is knock and Ask to join is enabled. Listing a space also requires server support. | In `--room-settings` Bob knocks on Lab, then reads its directory visibility as Alice publishes and unpublishes it. Returning to Visibility still shows knock. |
| Create or delete a local address | `#name:server`; a bare name uses the signed-in user's server. | This homeserver's alias directory. Server policy and alias ownership determine who can delete. | `--addresses` resolves the new name from another account, checks a member's rejected deletion, cancels the owner's deletion, then removes the name. |
| Show / hide local addresses | Collapsed on entry unless the editor can publish and the local list is empty | Dialog only. Members without publishing permission load local addresses when they expand the list. | `--addresses` opens the empty list as Alice, hides it and edits the published addresses. Reopening with an existing alias leaves the local list collapsed. Bob can expand it without permission to publish. |
| Set or clear the main address | One resolving address or none. The first local address becomes the main address if the creator can publish it. | `m.room.canonical_alias`, requires state permission. | Set and clear the main address and read the state from another account. Clearing it keeps its local directory entry. |
| Add or unlist an alternative address | Zero or more aliases resolving to the same room. | `m.room.canonical_alias.alt_aliases`, same permission. | `--addresses` advertises a local alias, changes the main address independently, unlists the alternative and checks that it still resolves. |

The [room Security & Privacy tab][room-security] also distinguishes these read-only states:

- `--account` advertises `io.element.e2ee.force_disable: true` and a conflicting legacy value. The owner's unencrypted DM shows the server restriction, including after restart with discovery offline. A new workshop message still reaches the server as ciphertext. Without the policy, `--room-settings` lets the owner enable encryption. The legacy `im.vector.riot.e2ee` object applies when the newer one is absent.
- `--room-alternatives` checks that only Fernery, which encrypts room state, shows the read-only **State encryption enabled** indicator. Saving its topic writes an encrypted state event rather than a plaintext `m.room.topic`. General displays the decrypted topic after restart.
- A public room with world-readable history warns that making the room private will also restrict future history. `--room-alternatives` adds an address from the warning in Glasshouse and resolves it as Bob. With the address warning gone, choosing world-readable history shows the history warning. Restoring shared history removes it.
- In the same journey Alice can edit Pavilion's join rule but cannot edit its history. Her attempt to make it private leaves both server settings unchanged. After Bob grants her history permission, the same action sets the join rule to `invite` and history to `shared`.

[room-security]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/room/SecurityRoomSettingsTab.tsx

When creating a room, a server-enforced preset takes precedence over the discovery policy. `--creation-policy` combines Synapse's required encryption for invite-only chats with the legacy `im.vector.riot.e2ee.force_disable` discovery key. Home creates an encrypted group and DM; Manage creates an unencrypted public room. `--account` runs the same controls after restart on a server that only supplies the discovery restriction. All three new rooms are unencrypted there. Existing rooms keep their encryption state.

## Room and space settings > Roles & Permissions

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Member role | Member (the room default), Moderator (50), Administrator (100), or a custom integer. Room-version 12 creators keep their immutable creator role. | `m.room.power_levels.users`; changes require permission to edit the target and cannot grant more power than the editor has. | `--roles` cancels a promotion, promotes a member who changes the room topic, then demotes them and checks the same request is denied. A promoted space member unlinks a child. Unrelated power-level fields survive the changes. |
| Add privileged members | Select one or more joined users at or below the default level, then apply one level to the selection | Sends a single power-level event after checking every selected user | `--roles` cancels a group promotion and tries again after another session changes Charlie's level. Neither user changes on rejection. After Charlie returns to Member, retry promotes both Charlie and Bob without losing unrelated fields. |
| Show all / privileged / muted members | All initially. Privileged and muted mean above and below the room's default member level. | A list filter for the open settings page. Ordinary members can inspect it. | `--roles` keeps Bob's list open while his promotion and demotion sync. Charlie appears in Muted at level −1 and disappears when his override is removed. |
| Permission levels | Member, Moderator, Administrator or custom. Each action initially shows its explicit level or the applicable default. | Room or space power levels. The editor cannot change a threshold above their own level. Room-only permissions are omitted for spaces; encrypted rooms omit the permission to enable encryption. | `--roles` lets an ordinary member change the topic by lowering that event's threshold, then restores the moderator threshold. The member's own level and unrelated state fields are preserved. |
| Banned members / Unban | Name, ID, moderator and reason for each current ban | Room or space membership; unban requires sufficient ban and kick power over the target | `--requests` receives a new ban while the list is open, cancels unbanning, then confirms. The former member can request access again. |

## Room settings > People

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Join requests / See more / See less | Pending knocks show the person's ID, name, time and reason. Long reasons start truncated. | People appears for a knock room with `feature_ask_to_join` enabled. Expansion is local to the dialog. | In `--requests` neither user sees People in the invitation-only room. After the join rule changes, only Alice's enabled device shows the tab. She receives a new knock without reopening the page and expands a reason longer than 120 characters. |
| Approve / Deny | Invite the requester or reject the knock | Invite and kick permissions are checked independently | `--requests` denies the first knock, approves the next and joins as the requester using the resulting invitation. |

## Room settings > Notifications

The [room notification tab](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/room/NotificationSettingsTab.tsx) changes the signed-in user's settings. No moderator permission is required.

`--room-notifications` mutes a DM from its room-list menu while the encrypted workshop stays open with a draft. It exercises all four levels, compares event IDs in the recipient's notifications feed and checks that a custom rule survives reset. In `--element-notifications`, Element mutes a room, Chatrix shows that choice in the sidebar, and Element reads back **All messages** after Chatrix changes it there.

`--element-notifications` mutes the encrypted workshop in Element Desktop while Chatrix has the room's settings open. Chatrix displays the new level, chooses All messages, and Element shows All messages when the room settings reopen.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Default | Inherit account rules, the initial setting | Remove the room notification rule and room-wide mute override | Reopen after resetting. Check unrelated conditional rules and the other user's rules. |
| All messages | Notify with the default sound | `room` push rule | Send an ordinary message; check the notification contains its event ID and a sound tweak. |
| Mentions & keywords | Suppress ordinary room messages | `room` push rule below mention and content rules | Send ordinary and mentioned messages and compare the resulting notifications. |
| Mute | Suppress mentions as well as ordinary messages | `override` push rule for this room | Restart, send a mention and verify it is absent from the receiver's notifications. |
| Notification settings link | Open the account notification page | Available from the room notification settings | `--room-notifications` follows this link after resetting the room to Default. Turning account notifications off suppresses a mention in the DM; turning them back on restores delivery. |
| Browse / Save sound | Choose an audio file, then upload it | `notificationSound` in room account data, falling back to the account setting | `--room-sound` selects a WAV with the native file picker. The room setting changes only on Save. After restart, the test checks its name and records 520 Hz. Reset preserves unrelated settings and restores the default 740 Hz tone. Setting an account sound then plays 520 Hz without creating a room override. |
| Reset sound | Return to default | Requires a custom sound | Reset, restart and compare this room's sound with a second room. |

## Room settings > Poll History

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Active polls / Past polls | Active initially; open a poll to see its answers | The room whose settings are open, even while chatting in another room | `--polls` receives a new poll while the list is open. It switches to Past polls and checks the ended poll and vote counts. |
| Select answers / Submit vote | An active poll permits up to its stated maximum; the current vote starts selected | Votes are room events. An undisclosed poll hides totals until it ends. | Vote in the DM's settings while composing in the encrypted workshop. The peer receives the vote on the correct poll; the draft stays in the workshop. |
| Load earlier polls / Show in timeline | Load another page when history remains. Open shows the selected event in context. | Paging stays in the settings dialog; opening the event selects its room | `--polls` finds a poll behind 72 messages, opens it and checks the neighbouring messages. |

## Room settings > Voice & Video

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Element Call | Enabled or disabled according to the room's call membership threshold | Changes two entries in `m.room.power_levels`. Requires permission to edit power levels. Hidden for spaces and when `element_call.disable` is true. | `--room-calls` verifies the server accepts an ordinary member's call membership event only after the admin enables calls. In a private room the member can also create a call; in a public room creation requires the moderator level. The test checks the peer's read-only control and preserves unrelated power levels. This exercises state authorization, not audio or video delivery. |

## Room and space settings > Advanced

Both dialogs show Advanced by default. `--room-settings` restarts with `setting_defaults["UIFeature.advancedSettings"]` set to false and checks that both tabs disappear.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Copy internal ID | Current immutable room ID | Room or space; clipboard on this device | `--upgrade` reads back the original ID from both members' clipboards and the replacement ID after opening the new room. |
| Room version and federation | Version from `m.room.create`; show when the room cannot federate | Read-only creation state | `--upgrade` compares the replacement version with the server default and checks the federation notice in Conservatory. |
| Upgrade / confirm / cancel | Recommended homeserver default when the current version is unstable | Requires permission to send `m.room.tombstone`; unavailable after upgrading | `--upgrade` cancels once, then confirms. Check the new ID and version, old tombstone, predecessor and space hierarchy. An ordinary member sees the recommendation without the upgrade action. |
| Invite members to the replacement | On when opening the confirmation for an invitation-only or ask-to-join room or space | Invites joined and invited members except the user doing the upgrade | In `--upgrade` Bob was a member and Charlie had a pending invitation. The replacement invited both. Turning invitations off for the space left Bob uninvited there. |
| Report a problem | Open Debug logs without starting the upgrade | Requires a configured `bug_report_endpoint_url`; `local` offers download only | `--upgrade` opens Debug logs, checks that Send logs is absent, then returns to the confirmation with invitations still turned off. |
| Open predecessor / replacement | Open the previous chat at its referenced event if present, or select the related room or space | Requires a related room; server controls membership | `--upgrade` follows both kinds of predecessor. Conservatory links to Snowberry in the previous timeline. Opening the replacement space keeps the current chat. |

## Room settings > Bridges

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Labs > Bridge information / Reset | Off by default. Reset removes the device choice. | This device; a deployment can lock it with `features.feature_bridge_state`. | `--bridges` opens the tab as an ordinary member, restarts, resets the switch, and tests a deployment that enables the tab. The other device keeps its own setting. |
| Bridge details | Protocol, channel, network, manager and creator, when present | Joined room state. Supports `m.bridge` and `uk.half-shot.bridge`. | `--bridges` publishes a card, updates its channel and clears it while the member watches. A stable event with the same state key takes precedence. Selecting the manager opens their Matrix profile. Channel and network links open in the browser when the bridge supplies an HTTP or HTTPS URL. |

## User settings > Account

Sources: [Account tab][account], [global profile][profile], [email and phone editor][threepid], [password editor][password] and [deactivation dialog][deactivate]. All profile and credential changes below belong to the Matrix account.

`--notification-email` also adds an address through My profile. Continuing before verification leaves the account unchanged. After the test follows the link in MailHog, the address appears on the homeserver. It reopens the list after restart, cancels removal, then confirms removal and checks that both other addresses remain.

| Control | Choices and initial value | Availability | Effect and test |
|---|---|---|---|
| Avatar: choose / remove | Existing profile image or fallback; remove requires an image | Server permits changing the avatar | Upload a distinguishable image, observe it on another client, then remove it. A rejected upload must keep the previous image. |
| Display name: edit, save, cancel | Current global display name | Server permits changing the display name | Cancel an edit and compare both clients. Save a second edit and check a room with a separate room profile. |
| Set status / clear | Meeting, focus time, on the road, be right back or away; clear the existing status | Future Labs milestone: `feature_user_status` is off by default and requires MSC4429 server support. | With Labs enabled, set a status, check emoji and text on another client, then clear it. An active call can supply the status when there is no custom one. |
| Copy username | Read-only Matrix ID | Signed-in account profile | `--account` copies the username from My profile and compares the system clipboard with the ID returned by a separate login. |
| Manage account | External link | Auth metadata supplies an account management URL | `--managed-account` opens the provider's advertised address from My profile, including its query string. Returning to chat keeps the draft. |
| Sign out / review recovery / cancel / confirm | Current device | Signed in; warns if there is no other verified session and no confirmed recoverable backup | `--sessions` cancels from Device details and checks the token still works. After setting up recovery, it signs out from My profile and checks the server rejects the token and Chatrix removes the store. |
| Email address / Add / Continue | Empty input; existing verified addresses are listed | Third-party IDs enabled; editing requires server capability | Enter an address, follow the verification email, then continue. Continuing before verification must not add it. Reopen in another session. |
| Phone number / country / Add / verification code / Continue | Country code and national number, then SMS code | Same prerequisites as email; SMS delegate required for delivery | `--phone` rejects a wrong code, verifies the number and checks the homeserver record. After restart, cancelling removal keeps the number; confirming removes it. |
| Remove email / phone, confirm or cancel | One action per existing identifier | Identifier is editable | Cancel removal, reopen the list, then remove. Check the result from another device. |
| Current password / new password / confirmation / change password | Empty masked fields | `m.change_password` is not disabled | `--account` rejects a mismatch and wrong current password, changes a disposable account's password, signs in with the new one, rejects the old one, and checks both existing tokens. |
| Deactivate / erase / confirm | Erasure off by default | `UIFeature.deactivate` enabled; account not managed externally | `--deactivate` cancels, rejects a wrong password, then revokes both sessions and refuses a fresh login. It checks the server's erasure record separately for two accounts and restarts with deactivation disabled. `--sso` completes browser approval. |

## User settings > Sessions

Sources: [device panels][devices], including `FilteredDeviceList`, `CurrentDeviceSection`, `DeviceDetails` and `LoginWithQRSection`. Filters, expansion and checkbox selection are dialog state.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Expand / collapse session | Current or other device | Details depend on what the server and application report | `--sessions` opens the inactive device and checks its recorded application name, version and web address. `--session-records` opens a native Chatrix session in Element and checks that it has no application URL. |
| Session name / save / cancel | Current device name; input limited to 100 characters | Server device record | Cancel a name edit, then save a different name. `--sessions` checks the saved name from a second session. |
| Verify session | Starts verification | Unverified session with an available verification method | Compare on both devices. Cancel a request, then complete a new one and check the trust state. |
| Pair by QR / show code / scan image / confirm | Pick which device shows the code after the peer accepts | Two signed-in sessions, a cryptographic identity and compatible verification methods | `--pairing-qr` scans a screenshot of the first window through the second window's file chooser. It cancels once after scanning. Confirming a fresh code verifies the second session across restart. |
| Learn more | Explains the current verification, inactivity or rename state | Contextual information only | Open and dismiss without modifying trust, the session name or the active filter. |
| Show sessions | All, verified, unverified or inactive | Other sessions only; inactive requires a known last activity older than 90 days | Include verified, unverified and inactive devices. Compare the IDs in each filter; Show all clears it. |
| Security recommendations / View all | Unverified or inactive | Requires a matching device other than the current one | `--sessions` compares the unverified count to the server's device list and finds one device last seen 91 days ago. Opening help keeps the selection. Switching filters clears it before bulk sign-out. |
| Select / select all / deselect all / cancel | No devices selected initially | Other sessions; selection applies to the displayed list | Filter, select all, compare IDs and cancel. The current device must never be included. |
| Sign out session / selected sessions / all others | Confirm the displayed device names and IDs | Server devices; delegated accounts offer Manage instead of remote sign-out | `--sessions` selects Desk, cancels signing out Fern, then confirms from Fern's details. Fern's token stops working while both other devices stay signed in. It also checks bulk revocation and the recovery warning before local sign-out. |
| Manage session | External account-management link for the device | Homeserver advertises a management endpoint | `--managed-account` opens the current and another device's details. Each link carries the correct ID and the provider's supported `org.matrix.session_view` action. Neither device offers bulk selection. |
| Push notifications for this session | Defaults to enabled when pusher has no enabled flag | Requires a pusher or local notification settings; server support determines editability | Send notifications before and after toggling. Check the targeted device and an unaffected second device. |
| Link a new device by QR / Scan a login QR image | Review the homeserver and connection origin, enter the new device's two-digit code on the original device, then approve with the account provider | The displaying device needs cross-signing keys, MSC4108 and an OAuth provider with device authorization | `--login-qr` cancels the file chooser, expires a code and rejects an incorrect check code. After MAS approval, a distinct device gets a refresh token and reads the old encrypted history. It restarts verified and sends a reply to the original device without changing that device's draft. |

## User settings > Appearance

Sources: [Appearance tab][appearance], [theme selector][theme], [layout switcher][layout] and [font scaling][font].

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Match system theme | On by default | Device | `--themes` switches the Linux desktop portal to dark with the chat open, restarts, then turns matching off. The room returns to its previous high-contrast theme. |
| Theme | Light by default when not following the system; Dark, Light high contrast and configured palettes | Device override above account and deployment; hidden while following the system | `--themes` measures a configured palette's rail, room list and timeline after restart. Replacing the palette list through account data changes the open room. Resetting reveals the account choice and then the deployment default. |
| Add custom theme | URL, initially empty | Custom themes Labs feature; list saved to account | Import a theme with a unique name and color, select it and inspect the room. An invalid response must leave the previous list available. |
| Cancel theme import | Action after opening the URL editor | Dialog only | Type a URL and cancel. Reopen: the field is empty and the list is unchanged. |
| Delete custom theme | One action per imported theme | Account, same Labs prerequisite | Remove the active theme. Check fallback on this device and disappearance from the other device's theme list. |
| Message layout | Modern by default; Bubbles or IRC | Device override, with account and deployment fallbacks | Modern combines consecutive messages by one sender; Bubbles draws a background; IRC puts the sender beside the message. `--element-appearance` checks the latter two in chat and restarts in Bubbles. |
| Compact layout | Off by default | Device, enabled only for Modern | `--timestamps` measures less indentation and vertical space between two messages. A second device keeps its spacing. After restarting in IRC, Modern restores compact spacing; turning it off restores both measurements. |
| Font size | 9 through 18 in one-pixel steps, then 20 through 36 in two-pixel steps; 16 px default in Chatrix | Device | `--fonts` measures timeline words at 9 and 36 px, restarts at 36 px and resets to the original width. Another device keeps its size. |
| Show / hide advanced | Initially collapsed | Dialog only, requires the advanced-settings UI feature | `--fonts` opens the advanced controls, then starts with `UIFeature.advancedSettings` off and checks that the control is absent. |
| Use bundled emoji font | On by default | Device, advanced section | `--fonts` compares the colored petals of a sunflower from Twemoji Mozilla to the system glyph on Linux. Ordinary text keeps its width; the second device keeps the bundled glyph. |
| Use a system font | Off by default | Device, advanced section | `--fonts` applies DejaVu Sans Mono, restarts, then disables it. The room returns to its original proportional text width. |
| System font name | Initially empty; accepts a comma-separated list of families | Device, editable only with system font enabled | `--fonts` puts a missing family before quoted `DejaVu Sans Mono`. The saved list survives restart. Chatrix uses the installed monospace family and the second device keeps its proportional font. |
| Image size in the timeline | Default or Large; initially Default | Account override above deployment `Images.size` | `--element-appearance` changes to Large in Element, measures the picture in Chatrix, selects Default in Chatrix and reopens the control in Element. After restarting with a Large deployment default, the picture stays small until **Use deployment image size** removes the override. |

## User settings > Notifications

[Notifications](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/Notifications.tsx) reads the signed-in user's Matrix push rules. The server supplies the initial rule actions and enabled flags. A notification in the server feed, a desktop alert and a sound are separate observations.

`--room-notifications` checks account-wide suppression on Synapse. On Linux it also runs Dunst on a private session bus, receives a desktop notification for a DM and activates it. Another message in the open DM produces no alert. Hiding the preview survives restart; disabling desktop delivery leaves the message visible in chat.

The same test opens the receiving device's details from another session. Silencing that device stops its desktop alerts while the other session stays enabled and the notification still appears in the account feed. Re-enabling the receiver restores its next alert.

For the sound check, the test routes the receiver's ALSA output to a WAV file. A noisy mention produces the 740 Hz tone with desktop banners disabled. After sound is turned off and the client restarts, the next mention displays a banner without opening the audio output.

`--message-notifications` sends twelve messages from Chatrix. The receiver changes Off, On and Noisy for each of four categories: plaintext and encrypted messages in two-person and three-person rooms. The test compares each event ID and its actions in the homeserver notification feed.

With read-receipt sharing disabled, the receiver then chooses **Mark all as read**. The unread filter empties without switching rooms. Synapse stores the private read position for the last message in each room and clears the four manual unread flags.

`--notification-email` uses MailHog as Synapse's SMTP server. It enables email delivery to two account addresses and checks the DM text in both inboxes. After Chatrix restarts, disabling the first address removes only that pusher. The second inbox receives the next DM.

`--event-notifications` compares Off, On and Noisy in the server feed for structured user and room mentions, invitations, call invites, bot notices and room upgrades. A call invite tests the notification rule; the test does not establish a call. Run with `SYNAPSE_IMAGE=matrixdotorg/synapse:v1.99.0` to include legacy display-name matching. The receiver changes their room name to Clementine, then the sender uses that name in plain text without a structured mention.

`--keyword-notifications` adds two keywords, including one while delivery is off. It checks suppression, highlight and sound actions, restarts, then removes one word. The remaining keyword still notifies, and the test checks that a custom rule from another client retains its actions.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Enable notifications for this account | Normally on; inverse of `.m.rule.master.enabled` | Account push rule | Disable and send a mention. Re-enable and send another. Compare event IDs in the account's notifications. |
| Enable notifications for this device | On by default | Device; hides desktop, preview and sound switches when off | Compare this session and another session of the same account. |
| Desktop notifications | A new desktop device follows the account's master rule. Element Desktop reports native notifications as supported and permitted; the OS controls actual delivery. | Device; reset drops the local override | `--room-notifications` receives a Linux banner before any local choice. Changing the preview preserves inheritance. Reset and restart restore delivery. Denying `Notify` on the test desktop bus suppresses banners while the server feed and audio still work. Restoring permission resumes banners. |
| Show message in desktop notification | On by default | Device; requires desktop notifications for delivery | Disable, restart and check that the desktop notification omits the message even when the room can decrypt it. |
| Audible notifications | On by default | Device; independent of desktop banners | Compare an ordinary and a noisy push rule, then mute sound without disabling desktop alerts. |
| Test notification on this device | Requests the enabled banner and sound | Chatrix account screen; respects account and session mute | `--room-notifications` compares the banner and recorded audio with each channel enabled alone, together and neither. Muting the account or silencing the session stops both. Testing leaves the current room and account feed unchanged. |
| Email notifications | One switch per verified email, on when its email pusher exists | Account; email pusher and homeserver email delivery | Enable a single address and check its inbox, disable and verify removal. Leave another address enabled. |
| Direct messages | Off, On, Noisy | Account, `.m.rule.room_one_to_one` and corresponding poll rules | `--message-notifications` enables Synapse's poll rules and compares delivery and sound actions for a DM, poll start and poll end at all three levels. |
| Encrypted direct messages | Off, On, Noisy | Account, `.m.rule.encrypted_room_one_to_one` | Compare delivery and sound for encrypted and plain DMs. |
| Group messages | Off, On, Noisy | Account, `.m.rule.message` and corresponding poll rules | `--message-notifications` repeats the message and poll checks in a room with three joined members. |
| Encrypted group messages | Off, On, Noisy | Account, `.m.rule.encrypted` | Send encrypted messages to a group and a DM with different settings. |
| My username / user mention | Off, On, Noisy | Account; username rule and `.m.rule.is_user_mention` when present | Compare a structured mention and ordinary prose. |
| My display name | Off, On, Noisy | Account, `.m.rule.contains_display_name` when offered by the server | Send a legacy message containing the receiver's display name; compare an unrelated name. |
| `@room` | Off, On, Noisy | Account; room mention rules and sender permission | Try the same room mention from a moderator and ordinary member. |
| Keywords / add / remove | Off, On, Noisy; empty keyword list initially | Account, content rules | Add two keywords, remove one, check delivery for both and preserve rules from another client. |
| Invitations | Off, On, Noisy | Account, `.m.rule.invite_for_me` | `--event-notifications` checks all three account rules. `--grouped-notifications` checks a muted invitation and an enabled one. Activating the banner opens the specific invitation; Accept opens the joined room. |
| Incoming calls | Off, On, Noisy | Account, `.m.rule.call` | Compare a call invite with a text message; check ringing separately. |
| Bot notices | Off, On, Noisy | Account, `.m.rule.suppress_notices` | Compare `m.notice` and `m.text` events from the same sender. |
| Room upgrades | Off, On, Noisy | Account, `.m.rule.tombstone` | Upgrade the room and check the receiver's notification. |
| Show all activity in the room list | Off by default | Device, `Notifications.showbold`, stored as the inverse `feature_hidebold` | `--room-activity` sends a quiet message. Enabling activity adds the room to Unreads, including after restart. Reset hides the room until a mention arrives. The server notification feed contains only the mention. |
| Only show notifications in the thread activity centre | On by default | Device, `Notifications.tac_only_notifications`; reset restores the deployment default | `--thread-activity` sends a quiet reply and a mention in different rooms. Reading the mention clears it. Turning off the filter shows the quiet room after restart on just that device. Reset restores the deployment choice, tested with both defaults. |
| Push targets | Read-only app and device names | Account; requires a registered pusher | Compare names against the homeserver's pusher list. |
| Mark all as read | Available with unread activity | Account read markers and manual unread flags | Mark two rooms unread, clear both from settings and check another client. |

With `feature_notification_settings2`, Element uses the [new tab](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/notifications/NotificationSettings2.tsx). Its grouped settings still change Matrix push rules.

| Control | Choices and initial value after reset | Effect and test |
|---|---|---|
| Default notification level | All messages; people, mentions and keywords; mentions and keywords only. Initially all messages. | Send a DM, group message and explicit mention under each setting. |
| Play a sound for people / mentions and keywords / calls | Three independent switches. Reset selects default, default and ring respectively. | `--grouped-notifications` toggles each switch and sends a DM, structured mention or call invite. All six events produce banners. The test records a 740 Hz tone only for the three enabled cases. |
| Invitations / room activity / bot notices | Independent switches; reset to on, off, on | `--grouped-notifications` invites the receiver, upgrades a joined room and sends a bot notice with each switch off and on. Only enabled events reach the account feed. |
| `@room` / mentions of me / keywords | Three independent switches, initially on | `--grouped-notifications` sends structured room and user mentions with each switch off and on, then compares event IDs. Silencing a keyword suppresses its next match. |
| Add / remove keyword | Empty after reset | Change one keyword, preserve the others and check from another session. |
| Proceed | Shown when existing rules need reconciliation | Compare rules before and after accepting the proposed changes. |
| Reset | Restore the new tab's default notification rules | Compare returned rules and verify fresh delivery; unrelated room-specific settings must retain their scope. |

The new tab also exposes the account switch, desktop delivery, preview, sound, activity display, email pushers, push targets and Mark all as read described above.

`--grouped-notifications` sets conflicting plaintext and encrypted DM rules and checks that opening the new tab leaves them alone. Proceed brings them into agreement. The test sends a group message, a DM and a structured mention under the different levels, adds and silences a keyword, and disables invitations. After restart, Reset removes the keyword and restores group delivery while preserving an unrelated override.

**Labs > New notification settings** changes the editor on this device. The same test turns it off, restarts, and checks that a second device on the same account still uses the deployment's grouped editor. **Use deployment default** restores the grouped editor on the first device without changing any push rule.

## User settings > Preferences

Source: [Preferences tab][preferences]. Other controls in this tab still need acceptance checks.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Send typing notifications | On by default | Account; Element stores the inverse in `dontSendTypingNotifications` | `--typing` types on one device and checks the other user's composer. Turn sending off and restart; typing remains private until re-enabled. |
| Show typing notifications | On by default | Account, `showTypingNotifications` | `--typing` checks the incoming indicator disappears after a send and stays hidden when disabled. Your own typing never appears in it. |
| Show read receipts | On by default. Reset restores the deployment default. | Preferences writes the inverse `hideReadReceipts` account value used by Element. | `--receipts` checks the peer's avatar below a read message, hides it, restarts and restores the default to show it again. |
| Send public receipts | On by default. When off, advance a private read receipt and the fully-read marker. | `sendReadReceipts` account value overrides the deployment default. Requires private receipt support. | `--receipts` checks Bob's public and private positions separately on Synapse and checks the corresponding avatar on Alice's screen. Settings covering the timeline stops delivery. After restart, resetting the preference restores public delivery. |
| Show message previews | Off by default | Device overrides the `RoomList.showMessagePreview` deployment default | `--previews` sends a new encrypted message and checks the sidebar text on two devices of one account. It restarts, sets a different deployment default and resets the override. |
| Moderation and safety > Hide avatars in room invites | Show by default; hide or show | Account, `invite_avatars` in `io.element.msc4278.media_preview_config` | `--invites` opens an invitation without joining, hides its picture and checks the fallback after restart. Changing the account setting remotely restores the picture. Saving preserves the media preview choice. |
| Moderation and safety > Allow new invitations | Allowed by default | Account. Requires Matrix 1.18, `org.matrix.msc4380.stable` or `org.matrix.msc4155`. Prefer the stable setting; allowing clears blanket blocks in both supported formats. | `--invites` blocks new invitations and restarts. Synapse returns `M_INVITE_BLOCKED` to the inviter and leaves a pending space invitation alone. Allowing again lets the same invite succeed. With Synapse 1.99 the page reports that invitation controls are unavailable. |
| Moderation and safety > Show media in timeline | Always hide, in private rooms, always show (default) | Account, `media_previews` in the same event. The sender's own images remain visible. Element treats invite, knock and restricted rooms as private. | `--element-previews` changes the rule in Element and checks the two senders' image colors in Chatrix. It selects private rooms in Chatrix and checks Element's radio button. Making the room public hides the peer's picture. |
| Room settings > General > Show media in timeline | Show, hide or inherit the account setting | Room account data; all joined members can change their own preference | `--element-previews` makes an exception for the public room, restarts and sees the picture again. Reset hides it and preserves the unrelated room account data. |
| Message menu > Show preview / Hide preview / Use room setting | Follow the room's policy by default | Device, one event | `--element-previews` reveals a peer's hidden picture and hides the user's own picture. Both choices survive restart, a second device follows the room policy, and resetting restores both pictures' inherited visibility. |
| Always show message timestamps | Off by default | Preferences writes the account value above the deployment default | `--timestamps` shows the time on two open Modern timelines, then restores the default and checks both. IRC always has a time column. |
| Show timestamps in 12 hour format | Off by default | Preferences writes the account value above the deployment default | `--timestamps` checks the rendered time with a 12-hour deployment default, an explicit 24-hour override, then a reset. |
| Enable Markdown | On by default | Preferences writes the account value above the deployment default | `--element-messages` sends `**Present**` from Chatrix and finds bold text in Element. It disables Markdown, restarts Chatrix and checks that Element displays the asterisks around the next message. |
| Enable Emoji suggestions while typing | On by default. Type `:sunflower` and use Tab, Enter or a click to choose a result. | Account; Element stores the inverse in `MessageComposerInput.dontSuggestEmoji`. Reset inherits the deployment default. | `--commands` receives the Unicode character and checks disabling, restarting and resetting. `--element-composer` disables suggestions in Element, receives the literal shortcode from Chatrix, then receives the completed emoji and checks the reopened switch after Chatrix resets it. |
| Insert a trailing colon after user mentions at the start of a message | On by default; mentions later in the message use a space | `MessageComposerInput.insertTrailingColon` account override | `--commands` checks the peer's text and explicit mention before and after disabling the colon, restarting and resetting. |
| Require Ctrl/Cmd + Enter to send | Off by default; Shift+Enter inserts a line | Preferences writes `MessageComposerInput.ctrlEnterToSend` to account data; reset inherits the deployment choice | `--commands` receives a two-line message. With the setting on after restart, Enter inserts a line and Ctrl+Enter sends both. Reset restores plain Enter to send. |
| Use Ctrl/Cmd+F to search the timeline | Off by default | `ctrlFForSearch` account override; reset inherits the deployment choice | `--search` enables the shortcut, restarts, and searches from the focused composer without a mouse. Escape returns typing to the draft. Reset leaves Ctrl+F available to the focused control. |

The following rows complete the inventory of the Preferences tab. They describe checks still to run. The scope is where this tab writes the choice. The [settings registry](element-settings.md) lists other levels that can override it.

| Section / control | Choices and initial value | Scope and availability | Effect to check |
|---|---|---|---|
| Language / Application language | List of translations; registry fallback English | Device; changing language reloads the app | Select a translation. Check labels after reload and that another device retains its language. |
| Language / Allow spellcheck | On by default | Desktop spellchecker | Misspell a word in a draft. Toggle checking and compare underlining and suggestions. |
| Language / Add or remove spellcheck language | Supported dictionaries, initially the platform's languages | Desktop; requires spellcheck on; macOS manages dictionaries itself | Add a second language, check a word in each and remove one. Reopen the draft after restart. |
| Room list / Show sections | On by default | Preferences writes the account override for `RoomList.showSections`. Reset inherits the deployment default. | `--sections` turns grouping off in Element and filters Favourites and Low priority in Chatrix. After restart, resetting in Chatrix restores both clients' section headings. A separate run in the same journey checks an off deployment default. |
| Spaces / Show all rooms in Home | Off by default | Account override, then deployment; also on the Sidebar tab | `--element-sidebar` enables it in Element, disables it from the Chatrix rail and checks Preferences and Sidebar. After restart, resetting in Preferences restores the deployment setting and Home shows the space child again. |
| Keyboard / View shortcuts | Opens the Keyboard tab | Dialog only | `--accessibility` follows the link from Preferences, returns to the same draft and sends it to a second device. |
| Time / Set timezone | Default follows the system; searchable IANA zone list | Device | Pick two zones on opposite sides of midnight and compare the time and date of the same event. Reset to system. |
| Time / Publish timezone on public profile | Off by default | Device switch; requires extended profiles. Published value is public account data in the user's profile. | Read the timezone on a second client. Change it while publishing, then turn publishing off and check removal. |
| Composer / Automatically replace plain text Emoji | Off by default | Account override, `MessageComposerInput.autoReplaceEmoji`, then deployment | `--element-composer` enables replacement in Element and restarts Chatrix. Inserting `:-)` and a space in the middle of a draft gives 🙂; `mixD` stays literal. Element receives the final `<3` as ❤️. After a Chatrix reset, Element receives literal faces and shows the switch off. `--threads` sends a restored two-line reply ending in `<3` and another with a mention and `:-)`, then recalls both replies. |
| Composer / Surround selected text when typing special characters | Off by default | Account, `MessageComposerInput.surroundWith`; reset inherits the deployment default | `--element-composer` enables the switch in Element. After restart, typing `[` around selected text in Chatrix leaves the outer spaces untouched and selects `[Ivy]`. Typing `[` again unwraps it. After reset, `[` replaces the selection and Element shows the switch off. |
| Composer / Show stickers button | On by default | Account; picker needs an integration | Toggle the entry point without removing the integration or changing the draft. |
| Composer / Show polls button | On by default | Device, then account, then deployment. Each override can be reset. | `--poll-buttons` hides Poll through Element's settings explorer. Chatrix restores its room and thread buttons on one device across restart. Changing the account setting in Chatrix makes Poll appear in Element's open menu. |
| Code blocks / Detect highlighting language | Off by default | Account | Compare an unlabelled code block and one with an explicit language. |
| Code blocks / Expand by default | Off by default | Account | Reopen a room with a long code block and compare its initial height. Check that manual expansion still works. |
| Code blocks / Show line numbers | On by default | Account | Compare the gutter of a multiline block; copied code must retain its original contents. |
| Link previews / Enable previews | On by default | Device; can also be overridden for a room | Post a URL with known metadata. Check the card and whether the homeserver received a preview request. |
| Link previews / Enable in encrypted rooms | Off by default | Device; requires previews enabled | Repeat in an encrypted room. Check that disabling the parent control suppresses previews there as well. |
| Media / Autoplay GIFs | Off by default | Account | Compare two frames of an animated attachment before any click, with autoplay off and on. |
| Media / Autoplay videos | Off by default | Account | Open the same video event twice and check playback before pressing Play. |
| Timeline / Show a placeholder for removed messages | On by default | Preferences writes the inverse account value `hideRedactions`; reset inherits the deployment default | `--redactions` redacts Borage beside Marjoram in a DM. Turning the switch off in Element hides the placeholder in Chatrix, including after restart. Resetting it in Chatrix restores the placeholder in both clients and keeps the neighbouring message, draft and unrelated account data. |
| Timeline / Show join and leave messages | On by default | Account, inverse `hideJoinLeaves` | `--membership-events` hides joins and voluntary leaves from Element. After restarting Chatrix, invitations and a kick still appear beside the message. Resetting in Chatrix brings the joins and leaves back. |
| Timeline / Show display name changes | On by default | Account, inverse `hideDisplaynameChanges` | In the same journey Bob changes his room name to Coriander. Resetting name changes restores the notice while his picture-change notice stays hidden. |
| Timeline / Show profile picture changes | On by default | Account, inverse `hideAvatarChanges` | Resetting picture changes in Chatrix restores the notice in both clients. Element shows all three switches on; the resets preserve the draft and unrelated account data. |
| Timeline / Show chat effects | On by default | Account | Receive a confetti message with effects off and on; check that its text remains readable. |
| Timeline / Show avatars in mentions | On by default | Account | Compare a user mention, a room link and an event link with each choice. Their destinations stay the same. |
| Timeline / Enable big emoji in chat | On by default | Account, then deployment | `--element-emoji` measures the same emoji sequence in a room and a thread. Turning the setting off in Element shrinks both in Chatrix. After restart, resetting in Chatrix restores both sizes and Element's 48 px rendering. |
| Timeline / Jump to bottom when sending | On by default | Device override, account `scrollToBottomOnMessageSent`, then deployment | `--send-scroll` turns the switch off in Element. After restart, Chatrix sends an ordinary room message while an old thread reply stays at the same height. Resetting it restores the switch in Element. The same test scrolls up in a live room and a thread, sends with both choices and checks the visible message and its Matrix relation. A device override survives restart; clearing both overrides restores the deployment choice. |
| Timeline / Use current profiles in history | On by default | Account | Send a message, change the sender's room name and picture, then revisit the older event. |
| Room directory / Show NSFW content | Off by default; reset restores the deployment default | Account, `SpotlightSearch.showNsfwPublicRooms`; applies to public room searches | `--element-directory` lists three public rooms. By default both clients hide rooms with `nsfw` in the name or topic, regardless of case. Enabling the switch in Element reveals both in Chatrix's open list and after restart. Resetting it in Chatrix hides them in both clients. |
| General / Prompt before inviting unknown users | On by default | Device override, account, then deployment | `--invite-warning` sends to a known profile without a warning. Element shows the account opt-out saved in Chatrix; turning the warning back on updates Chatrix's open Preferences. Reset preserves unrelated account settings. |
| General / Autocomplete delay | Milliseconds; 200 by default | Device, then deployment | `--autocomplete-delay` times the first member suggestion for the same prefix. A saved 2400 ms delay survives restart. A second device keeps the built-in delay, and resetting the first restores its 900 ms deployment default. |
| General / Read marker lifetime in view | Milliseconds; 3000 by default | Device | Stay active with the marker visible and measure when it advances. |
| General / Read marker lifetime offscreen | Milliseconds; 30000 by default | Device | Repeat with the marker outside the viewport and compare with the visible-marker timeout. |

`--membership-events` also supplies conflicting timeline settings for the DM. Each switch checks the device-wide choice first, then the room on this device, personal room account data, the account, shared room state and deployment defaults. Choosing Show for the room on one device restores the picture notice; a second device keeps it hidden. A device-wide Hide wins after restart. Resetting each override restores the choice below it. The four switches use the inverse keys in `im.vector.web.settings` at each Matrix level.

Desktop-only Preferences use the [pinned desktop settings handlers](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/desktop/src/settings.ts). These controls do not sync to a Matrix account.

| Section / control | Choices and initial value | Platform | Effect to check |
|---|---|---|---|
| Startup / Open when you log in | No by default; Yes or Minimised | Desktop with auto-launch support | Log in to a fresh OS session for each choice and check process and window visibility. |
| General / Show tray icon and minimise to it on close | On by default | Linux and Windows | Close the window, reopen from the tray, disable it and check close behavior after restart. |
| General / Enable hardware acceleration | On by default | Desktop | Restart and inspect the active renderer; check that chat still draws with acceleration off. |
| General / Enable content protection | Off by default | Windows only in the pinned release | Compare a capture of the window with protection enabled and disabled. |
| General / Always show the window menu bar | Off by default | Linux and Windows | `--desktop-menus` reads File, Edit, View, Window and Help from Element's X11 window. Chatrix pins the menu, restores it after restart and hides it again when disabled. |
| General / Warn before quitting | On by default | Desktop | `--desktop-menus` cancels quit in Chatrix, turns off the warning, restarts and quits without a prompt. A fresh device of the same account still asks before quitting; confirming there exits. |

## Context menus and controls in the room view

Element writes these settings outside the account settings dialog. The [room list header](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/viewmodels/room-list/RoomListHeaderViewModel.ts), [section actions](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/stores/room-list-v3/section.ts) and [space preferences dialog](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/dialogs/SpacePreferencesDialog.tsx) define the entry points. These are acceptance checks unless a passing journey is named.

| Path | Choices and initial value | Scope and availability | Effect to check |
|---|---|---|---|
| Room Options > Sort | Latest activity (default), Unread first, A-Z | Device, `RoomList.preferredSorting` | `--room-order` compares six rooms in both clients. Latest activity puts low-priority rooms before low-priority muted rooms, then muted rooms. Unread first puts the marked room first and groups both low-priority rooms by recency. A-Z survives restart and controls Alt+Down; a second device keeps Latest activity. |
| Room Options > Appearance > Show message previews | Off unless configured | Device; same `RoomList.showMessagePreview` as Preferences | `--previews` opens and closes Room Options by pointer, then enables previews by screen-reader action. The decrypted sidebar text survives restart. A second device keeps previews off. Reset in Preferences restores the deployment choice. |
| Section heading / Room Options > Collapse all sections or Expand all sections | Expanded initially | Current space's list, when it has section headings | `--sections` collapses Favourites, switches spaces and expands it on return. Bulk collapse hides every room row and bulk expand restores them. A list with only Chats has no heading. |
| Space menu > Preferences > Appearance > People | On by default | Account in the selected space, `Spaces.showPeopleInSpace`; no space admin permission required | `--space-people` turns People off in Element for Lab. In Chatrix, a subspace member's DM disappears from Lab but stays on Home and in the subspace. After restart, resetting Lab restores the DM in both clients and preserves the subspace's separate choice. |
| Create section | Name or cancel; no custom sections initially | Account, sections enabled; records the space where an empty section belongs | `--sections` cancels one name, then creates Grove from Room Options. Element shows Grove on Home. Chatrix hides its empty heading in Lab and restores it on Home after restart. |
| Section header > Edit section / Remove section | Rename, cancel, confirm removal | Custom sections only; `RoomList.CustomSectionData` and `RoomList.OrderedCustomSections` | `--sections` renames Orchard to Copse in Chatrix and checks the heading in Element. After restart Maple is still in Copse. Cancelling removal keeps the heading; confirming removes it from both lists and keeps Maple. |
| Reorder sections | Custom sections and Chats can move; Favourites and Low priority have fixed positions | Account, sections enabled | `--sections` moves Grove down and up using the accessible buttons in Room Options, then drags its heading onto Chats. Grove stays expanded and Element displays it below Chats. |
| Room menu > Move to section | Choose a custom section. Choosing the checked section returns the room to Chats. Favourites and Low priority have their own toggles in the room menu. | Per-user room tags, sections enabled | `--sections` moves Maple into Orchard from Element. Moving Larch from Low priority to Grove in Chatrix puts it under Grove in Element and keeps its unrelated `u.botany` tag. Choosing Grove again returns Larch to Chats. |
| Room menu > Move to section > New section / Remove from section | Cancel or name the new section. Remove is available when the room belongs to a custom section. | New section in account settings, membership in per-user room tags | `--sections` cancels Alder, then creates Hazel for Larch. Collapsing Hazel hides Larch. Remove returns it to Chats, keeps Hazel and leaves the workshop draft open. |
| Section header / Collapse all / Expand all | Expanded initially; no bulk action for a flat list | Visible grouped list; remembers expanded headers while switching spaces | Collapse a section containing an unread room. Check the header's indicator, then expand and select the unread room. |
| Room menu > Notifications | Per-room push rule; see [Room settings > Notifications](#room-settings--notifications) | Same account override from either entry point | `--room-notifications` changes the rule on another room without leaving the open draft. |
| Room menu > Favourite / Low priority | Toggles, both off for an untagged room. Choosing one replaces the room's previous section. | The user's `m.favourite` and `m.lowpriority` room tags | `--sections` marks Larch as a favourite, changes it to Low priority, then restores its priority. Synapse keeps `u.botany` with order 0.41 throughout. |
| Room menu > Mark as unread / Mark as read | Mark an otherwise read room, or clear unread activity | The user's manual unread flag and read position in this room | `--sections` uses the named buttons to set then clear `m.marked_unread` for Larch while composing in the workshop. |
| Room menu > Copy link / Invite | Copy the room permalink or open an invitation form. Neither appears on a DM row; inviting also requires room permission. | Clipboard on this device or membership in the named room | `--links` copies Juniper's published alias and invites someone to Foxglove without selecting it. `--sections` checks that the DM menu omits both buttons. |
| Room menu > Leave room / Space menu > Leave space | Cancel or confirm. A space initially keeps all its children; choose some or all to leave with it. | Membership of the signed-in user in the named room or space | `--links` cancels, then confirms leaving Juniper from the workshop. The workshop stays open with its draft. `--spaces` opens the child list from Iris's menu and cancels without changing the selected space or chat. |
| Room settings > Timeline visibility | Show, Hide or Inherit for each notice; initially inherited | Personal room account data. Editing shared room defaults requires permission to send `im.vector.web.settings` state. | `--membership-events` changes the shared picture setting as the owner. An ordinary member opens the DM's settings from the workshop, sets a private override and returns to the workshop draft. The shared value and unrelated keys survive. |
| IRC timeline > drag sender-column divider | 80 px by default; 20 to 600 px | Room on this device before the device default, `ircDisplayNameWidth`; IRC layout only | `--timestamps` drags the divider by 48 px and measures the message text at its new position after restart. A second room and device keep their original widths. Double-click restores the first room's default. |
| Right panel > open, close or change room card | Closed initially; Ctrl+. opens the last card, or Room info on first use | Room on this device. Element uses `RightPanel.phases` for room cards and `RightPanel.phasesGlobal` for device-wide cards. | `--threads` restores the DM's open thread and draft after switching to a room with People open and restarting. `--layout` keeps a closed card across restart, restores an open card when the layout adds the panel back, and checks that closing it leaves a second device's card open. |
| Room settings > Security & Privacy > Only send messages to verified users | Inherit the device setting, require verified devices or allow unverified devices | Encrypted room, on this device, `blacklistUnverifiedDevices` | `--recipients` restricts Herbarium while the workshop and a second sending device still reach both receivers. After restart the explicit room choice survives. Allowing unverified devices overrides a strict device default; inheriting it again withholds the next message from the unverified receiver. |
| Extensions > widget name | Open the widget in the right panel. Unpin or minimise it first if already shown elsewhere. | Room widget with a state event; opening it does not grant load or Matrix permissions | Open a widget added by another member and decline loading it. Check the service receives no request. |
| Extensions > Pin / Unpin | Move between the right panel and the top of the chat. Up to three widgets can be pinned. | Personal account layout for this room, `Widgets.layout`; legacy `Widgets.pinned` applies when neither a personal nor shared placement exists | Pin three widgets. Check the fourth Pin is disabled, unpin one and pin the fourth. Reopen on another session. A different member should still see the room layout. |
| Pinned widget menu > Move left / Move right | One position per press; only offer directions with a neighbour | Personal order within the room's pinned widgets | Move the middle widget to the left. Check the order after restart and that the leftmost menu no longer offers Move left. |
| Pinned widget dividers | Drag between widgets to change their relative widths; drag below them to change their common height. Unspecified widths divide the space equally. | Personal room layout; widths and height stored as percentages | Widen one of two widgets, change their height, then open the room on a second session at a different width. Compare proportions and order. |
| Widget > Maximise / Unmaximise / Minimise | Maximise puts one widget in the centre and moves other pinned widgets to the right panel. Unmaximise pins it; Minimise returns it to the right panel. | Personal room layout; shown on tiles with layout buttons | Maximise one of two pinned widgets, unmaximise it, then minimise it. Check both widgets remain available in Extensions and the room draft survives. |
| Extensions > Set room layout | Publish the current widget placements, including pinned order and size | At least one room widget and permission to send `io.element.widgets.layout` with empty state key | Save a personal layout as an ordinary member. Publish a different arrangement as the owner. Check the old personal layout no longer overrides the newer shared event and that subsequent personal changes reference its event ID. |
| Room list divider > resize / collapse / expand | Starts at the layout width; remembers the last nonzero width | Device; Element stores `RoomList.panelSize` separately from `RoomList.isPanelCollapsed` | Drag the list wider, collapse it and reopen it after restart. Check the expanded width and the independent width on another device. `--layout` covers dragging and restoring the Chatrix sidebars. |
| Search > Recent searches / Clear | Empty initially; up to ten distinct room IDs, most recent first | Account, `SpotlightSearch.recentSearches`; Clear appears when there are recent results | `--recent-searches` selects two results in Element. After restart, Chatrix opens the older DM from Recent searches. Element lists the DM first, with no duplicate. Clearing from either picker keeps the workshop and its draft. |
| Room header > Search > Search all rooms / Search this room | Starts in the current room | Current search only; no account or device setting | `--search` opens a decrypted result with the server paused, switches to all rooms, requests another page and opens a DM result by its screen-reader name. The name includes the sender, room and matching message. |
| Message search > Cancel | Close search without opening a result | Current search | `--search` closes with Escape and types at the previous caret in the original draft. |
| Invite > unable to find profiles > Close / Invite anyway / Invite anyway and never warn me again | Warn by default | Only the last choice writes the account preference `promptBeforeInviteUnknownUsers` | `--invite-warning` uses profiles visible only to people in a shared room. Close leaves Fern uninvited. Invite anyway sends to Fern and still prompts for Mint. Never warn sends to Mint and lets Chatrix invite Sage after restart without another prompt. The workshop draft stays open. |
| Home context menu > Show all rooms | Off by default | Account, `Spaces.allRoomsInHome`; same choice as Sidebar and Preferences | `--element-sidebar` right-clicks Home while Video is selected. Turning Show all rooms off keeps the Video list and workshop draft. Element's Sidebar checkbox clears, and Home excludes the workshop after restart. |
| Quick settings > Theme | Match system, Light, Dark or a configured theme. Light also represents the high-contrast choice in Appearance. | Device; shares `use_system_theme` and `theme` with Appearance | `--themes` selects Light from Quick settings in Element and Chatrix and checks Appearance. Chatrix follows the desktop switch to dark, then restores its high-contrast choice. Selecting Fern recolors the timeline, rail and room list and keeps the draft after restart. |
| Search > Recently viewed | Up to twenty distinct rooms, most recent first; the picker omits the open room | Account, `im.vector.setting.breadcrumbs.recent_rooms`; falls back to `im.vector.riot.breadcrumb_rooms.rooms` | `--recent-searches` opens Outside space after Workshop DM in Chatrix. Element shows Outside space first under Recently viewed and the DM first under Recent searches. Clearing searches keeps the visits. Two offline visits survive restart and sync without losing the workshop draft or an unrelated account-data field. |
| Emoji picker > Frequently used | Empty initially. Shows up to 24 choices by use count, newest first on ties. Stores the last 100 distinct choices. | Account, `m.recent_emoji`; when a legacy `io.element.recent_emoji` entry also exists, the higher count wins. | `--recent-emoji` starts with overlapping histories. Selecting a sunflower in the room and a rocket in a thread preserves the higher counts and an unrelated field. Element shows the sunflower first. After Element picks the rocket, Chatrix restarts and shows the rocket first on equal counts. Picking it again updates its single entry. |
| Emoji picker > Search / category tabs | Empty filter; the first category is Frequently used if populated, otherwise Smileys & People. | Current picker. Search filters by name, shortcode, emoticon or glyph. Categories with no matches are disabled. | `--recent-emoji` browses from Smileys & People to Flags, Symbols and Frequently used with End, Left, Right and Home. Escape keeps the draft. A search for `:-)` finds the slightly smiling face. Searching for sunflower and pressing Enter inserts it at the original cursor. |
| Emoji picker > Quick reactions | Thumbs up, thumbs down, smile, party popper, confused, heart, rocket and eyes | Current composer or reaction picker. Hover shows the emoji's name and shortcode. | Pick a rocket in a thread composer. Check the room draft and confirm no thread reply arrives until Send. |
| Message > React > select or remove emoji | Existing reactions from this user are selected. Adding counts as a use; removing does not. | Reaction on one event. Removing requires permission to redact the user's own reaction. | `--recent-emoji` adds a heart on Bob's message and checks the reaction from his account. Opening React again offers Remove red heart. Choosing it takes the reaction off the message and leaves the heart's use count at one. |
| Enable desktop notifications prompt > Enable / Dismiss | Offered to a signed-in non-guest when desktop notifications are supported, disabled and the prompt hasn't been hidden | Enable writes the device setting and unsilences its notification target; Dismiss saves `notifications_hidden` locally | Dismiss, restart and verify the prompt stays hidden. On another device, accept, receive a banner, then turn banners off from Notifications. |
| Public room directory > Network | This homeserver, configured servers, then personal servers. The homeserver also lists its third-party protocol instances when available. | The server and instance determine which directory is queried. The selected server stays on this device. | `--element-directory` switches from Matrix to Orchard bridge and back in both clients. Only the bridge lists Garden Apple. `--directory-servers` finds 32 rooms across two pages on another homeserver. After restart it requests to join Seed bank, then joins Botanical exchange there. |
| Network > Add a new server | Empty address initially. Add requires a successful one-room public-directory request through the user's homeserver. | Account, `room_directory_servers`, initially empty. Adding selects the new server. | `--directory-servers` rejects a forbidden server and an unavailable directory without saving either. It adds a reachable server through Chatrix. Element opens the home directory and lists the new server in the picker. |
| Network > Remove server | Only personally added servers have a remove button; the homeserver and `room_directory.servers` entries cannot be removed here. | Same account list. Configured servers take precedence over duplicates. | `--directory-servers` checks the remove buttons for home, configured and personal entries. Removing the selected server in Element returns Chatrix to its home directory. The other personal server, unrelated account data and workshop draft survive. |
| Room list > Introducing Sections > Ok | Appears for an unseen announcement when no other toast is showing | Account, `releaseAnnouncementData.room_list_section`; the initial announcement map is empty | `--sections` dismisses the introduction in Chatrix while it is open in Element. Both close it and preserve the other announcement flag. Dismissing in Element hides the introduction in Chatrix across restart. The rooms, sections and workshop draft remain available. |
| Sign-in screen > Language | Current application language; choose another translation to reload | Same device `language` as Preferences. The selector is absent when `disable_login_language_selector` is set. | Change language before signing in. Check the reloaded sign-in labels, the selection in Preferences after sign-in and the unchanged language on another device. |

Sources for the directory, release announcement and sign-in controls: [NetworkDropdown](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/directory/NetworkDropdown.tsx), [ReleaseAnnouncementStore](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/stores/ReleaseAnnouncementStore.ts) and [LanguageSelector](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/auth/LanguageSelector.tsx).

Widget placement follows [ExtensionsCard](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/right_panel/ExtensionsCard.tsx), [AppTile](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/elements/AppTile.tsx) and [WidgetLayoutStore](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/stores/widgets/WidgetLayoutStore.ts). The widget rows above are acceptance checks still to run.

Element's [message search](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/Searching.ts) requests one event on either side of a match. Its [results view](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/structures/RoomSearchView.tsx) merges overlapping context. `--search` finds two decrypted messages in the open room with the homeserver paused. Their three neighbours appear in reading order, with the shared neighbour shown once. A homeserver search shows Archive entry 43 as context before 20 matches. Fetching the next page shows entry 23 before 40 matches.

With **On this device** selected and the homeserver paused, the same test finds Aster between Lupin and Dahlia in another encrypted room. The default **Search all rooms** finds Amber in two unencrypted rooms and the encrypted workshop. Each match appears once.

The [emoji picker, category tabs and reaction picker](https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/emojipicker) define which interactions update Frequently used. Hovering, searching and switching tabs leave the account history unchanged.

Element implements these controls in [SpacePanel](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/spaces/SpacePanel.tsx), [QuickThemeSwitcher](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/spaces/QuickThemeSwitcher.tsx), [BreadcrumbsStore](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/stores/BreadcrumbsStore.ts), the [recent emoji store](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/emojipicker/recent.ts) and the [notification prompt](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/toasts/DesktopNotificationsToast.ts).

Element's [Matrix developer tools](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/dialogs/DevtoolsDialog.tsx) have their own settings. The desktop inspector in the View menu is a separate command. These checks are pending.

| Developer tools control | Default | Scope and prerequisite | Effect to check |
|---|---|---|---|
| Developer mode | Off | Device override, account, deployment | `--message-source` enables the account setting, restarts Chatrix and follows **View related event** on a reply. Ordinary messages have no such action. Reset removes the account override. The room developer tools entry still needs a check. |
| Show hidden events in timeline | Off | Device | Send an otherwise hidden state event, turn visibility on, and reopen the room. Check the same event stays hidden on the other device. |
| Enable widget screenshots on supported widgets | Off | Account; the widget must support screenshot requests | Open the menu for a supporting widget and one without that capability. Capture an image of the former. Disable screenshots from a second device and reopen both menus. |
| Disable bandwidth-heavy features | Off; changing it requests a reload | Device above deployment | Compare avatar requests and typing notifications on two devices. Check the warning and the active choice after reload. |
| Settings explorer > Save setting values | Inspect explicit values by level, globally and for the current room | Each key's supported, writable levels and the user's room permissions | Change a writable room override and check the effective value in that room. Remove it and verify inheritance. Invalid JSON must leave the prior values intact. |

## Desktop menus

The [desktop menu template](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/desktop/src/vectormenu.ts) and [tray menu](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/desktop/src/tray.ts) are separate from the Keyboard tab. `--desktop-menus` exercises the Linux application menu: Alt and F10, arrow navigation, Escape back to the draft, Cut, Undo, Redo and Paste, View > Preferences, fullscreen, minimize and close. It checks the window manager's fullscreen and hidden states and restores the draft after close. Help > Chatrix Help opens the README by default. After restart with `help_url` configured, the same menu command opens the deployment's support page. The tray, macOS and Windows still need platform checks.

| Menu / command | Platform and target | What to check |
|---|---|---|
| File > Quit; app menu > Quit on macOS | Application | Cancel the quit warning, continue typing, then quit and reopen on the same device. |
| Edit > Undo | Focused editor with an edit | Undo typing in a reply and check the reply target survives. |
| Edit > Redo | Focused editor with an undone edit | Restore the same text and selection. |
| Edit > Cut | Editable selection | Cut part of a draft. Paste into another field and compare both fields. |
| Edit > Copy | Selected text | `--desktop-menus` copies the selected word from a DM draft, then deletes the selection and checks the clipboard still contains the word. |
| Edit > Paste | Focused editor and clipboard | Paste text at the caret; in the composer also check an image from the clipboard. |
| Edit > Paste and Match Style | Focused editor and clipboard text | `--desktop-menus` offers both plain and bold Mulberry on the clipboard. The menu inserts the plain word and the homeserver receives a text message without HTML. Ctrl+Shift+V with only an image on the clipboard keeps the text selected and stages no attachment. |
| Edit > Delete | Focused editor | `--desktop-menus` deletes Elm from the DM draft. The clipboard retains Elm. |
| Edit > Select All | Focused editor | `--desktop-menus` selects the whole DM draft, copies it and returns to a different draft in the workshop. |
| Edit > Speech > Start Speaking | macOS, selected text | Listen for that selection using the OS speech service. |
| Edit > Speech > Stop Speaking | macOS, speech in progress | Stop a long selection before it finishes. |
| View > Zoom In | Current window | Enlarge both the room list and composer. Repeat with the numeric keypad shortcut. |
| View > Zoom Out | Current window | Reduce the same controls by one step; compare with the keypad shortcut. |
| View > Actual Size | Current window | Reset to the original widths with the menu and with Mod+Num0; the chat font preference should survive. |
| View > Preferences; app menu > Preferences on macOS | Current window | Open account settings from a room draft, dismiss and send the draft. |
| View > Toggle Full Screen | Current window | Enter and leave full screen. Check the window manager's state and the restored bounds. |
| View > Toggle Developer Tools | Desktop developer tools | Open and close the inspector without restarting sync or sending the draft. |
| Window > Minimize | Current window | Minimize, restore from the window manager and check the current conversation. |
| Window > Close | Current window; affected by the tray preference | Close with the tray enabled and disabled. Compare process lifetime. |
| Window > Zoom | macOS | Maximize and restore the window; compare its bounds. |
| Window > Bring All to Front | macOS, application windows | Move another app in front, then bring the Chatrix windows forward. |
| App menu > About | macOS | Compare the displayed app name and version with the installed build. |
| App menu > Services | macOS, services provided by the OS | Select text and invoke a service that accepts the selection. |
| App menu > Hide | macOS | Hide the app and restore the same window through the Dock. |
| App menu > Hide Others | macOS, another app visible | The chat stays visible while the other app hides. |
| App menu > Unhide | macOS, hidden apps | Restore the hidden apps. |
| Help > Element Help | Deployment `help_url` | Capture the URL opened by the system browser and compare it with the configured help URL. |
| Tray > Show/Hide | Linux or Windows, tray enabled | Hide and restore the window, then continue typing the same draft. |
| Tray > Quit | Linux or Windows, tray enabled | Quit from the tray and check that the process exits. |

## Message menu > Share

The [share dialog](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/dialogs/ShareDialog.tsx) starts with the selected event's permalink. `--message-sharing` exercises these controls in a DM.

| Control | Choices and scope | Effect and test |
|---|---|---|
| Link to this message | On each time the message dialog opens; off selects the room | Bob opens Alice's event link from another room. Turning it off removes the event ID. |
| Room info > Share room > Link to most recent message | Off when opened from Room info; available when the live timeline has an event | The initial link contains only the room. Selecting the checkbox copies the same event link as sharing the latest message directly. |
| Copy link | Current dialog selection | The clipboard contains the event or room permalink. Closing the dialog preserves the draft. |
| QR code | Deployment `UIFeature.shareQrCode`, on by default | Both on-screen codes decode to the copied links. Turning the feature off removes the code but keeps Copy link. |
| Facebook / Twitter / LinkedIn / Reddit / Email | Deployment `UIFeature.shareSocial`, on by default | The system URL handler receives the chosen permalink in the service's query or email body. Disabling these buttons leaves the QR code available. |

## User settings > Keyboard

Element's [Keyboard tab](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/KeyboardUserSettingsTab.tsx) lists shortcuts. It does not edit or store key bindings. The [action list](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/accessibility/KeyboardShortcuts.ts) supplies the defaults. [Display rules](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/accessibility/KeyboardShortcutUtils.ts) account for the OS, desktop client and composer settings. `Mod` below means Ctrl on Linux and Windows, Cmd on macOS. Rows without a named journey describe checks still to run.

| Control | Default shortcut | Scope and availability | Effect and test |
|---|---|---|---|
| Upload a file | Ctrl+Shift+U on Linux and Windows, Cmd+Shift+U on macOS | Focused room or thread composer | `--attachments` types a caption, cancels the chooser, reopens it and sends with Enter. The recipient saves a byte-for-byte copy in the encrypted room. `--threads` uses the same shortcut in a thread and checks the attachment's `m.thread` relation. The room keeps its staged file and text. |
| Send message | Enter, or Mod+Enter with the send shortcut enabled | Room or thread composer | `--threads` sends the restored thread draft with Ctrl+Enter. |
| New line | Shift+Enter, or Enter with the send shortcut enabled | Composer | `--threads` checks that the received message contains both lines. |
| Toggle bold | Mod+B | Markdown composer | `--element-messages` selects a word, toggles bold and sends it. Element renders the word in `strong`. |
| Toggle italics | Mod+I | Markdown composer | `--element-messages` formats the word at the caret. Element renders it in `em`; toggling italics twice on the next selection sends plain text. |
| Toggle quote | Mod+Shift+`>` | Markdown composer | `--element-composer` checks that Element renders both selected lines in one blockquote. |
| Toggle link | Mod+Shift+L | Markdown composer | `--element-composer` types a URL after formatting a selection and checks the link's label and destination in Element. |
| Toggle code | Mod+E | Markdown composer | `--element-composer` sends code containing asterisks. Element displays the literal characters inside `code`. |
| Undo edit | Mod+Z | Composer | `--drafts` uses Ctrl+Z on Linux to remove the final letter from a two-line draft. The previously sent message stays in the timeline. |
| Redo edit | Ctrl+Y, Cmd+Shift+Z on macOS | Composer | `--drafts` restores the final letter with Ctrl+Y on Linux and copies both lines from the editor. |
| Start / end of draft | Mod+Home / Mod+End | Composer | `--drafts` inserts a letter at each end with Ctrl+Home and Ctrl+End on Linux. The preceding message stays at the same height. |
| Cancel reply or edit | Escape | Focus in a room reply, room edit or thread edit | `--message-selection` cancels a room reply and edit, types at the original draft caret and sends an ordinary message with no reply or edit relation. Cancelling a thread edit returns typing to the thread draft. Neither discarded edit reaches the peer. |
| Edit previous / next message | Up / Down | Composer, at the edit navigation boundary | Walk between two editable messages and check which one changes after saving. |
| Previous / next send history | Ctrl+Alt+Up / Down | Focused composer. The latest 100 entries per room or thread stay in memory for this session. | `--drafts` recalls two messages, restores the unsent text and repeats after replacing the composer. Another room keeps its own history. `--threads` recalls a mention and a multiline reply in the thread, then returns to the unsent thread draft. |
| Sticker picker | Mod+semicolon | Composer, sticker integration available | Cancel once, then pick a sticker and check its event type on the peer. |
| Search in room | Mod+F | Open room, search shortcut enabled | `--search` opens room search from the composer and returns to the draft. |
| Dismiss read marker | Escape | Room timeline | From an unread marker, return to the bottom and check the updated marker. |
| Oldest unread message | Shift+Page Up | Room with unread history | Start below the read marker; check which message appears after the jump. |
| Scroll up / down | Page Up / Page Down | Timeline | Scroll several messages in both directions without changing rooms. |
| First / last downloaded message | Ctrl+Home / Ctrl+End | Timeline | Compare the first and last visible events with the loaded history. |
| Select room | Enter | Focused room-list item | `--keyboard` filters out the workshop, focuses the first DM without leaving the workshop, then opens the DM with Enter. |
| Collapse / expand section | Left / Right | Focused section heading | `--sections` collapses Favourites and expands it again in Element and Chatrix. Right on the expanded heading focuses Willow. Left on Willow returns to the heading. The workshop draft stays open. |
| Next / previous room-list item | Down / Up | Focus in room list | `--keyboard` checks the focused row while the open room stays selected. Home and End focus the first and last displayed items. Chatrix repeats the check with a personal room list in reverse order. |
| Toggle user menu | Mod+backtick | Main window | `--keyboard` opens and closes the menu in both clients. In Chatrix, typing continues in the same draft. |
| Toggle right panel | Mod+period | Open room with a details panel | `--layout` reopens People and restores typing to the draft on close. |
| Toggle spaces panel | Mod+Shift+D | Main window | `--keyboard` expands and collapses the rail in both apps without changing rooms. In Element the fixture measures 69 and 182 px. Chatrix shows the account name and creation label in its expanded rail and returns the width to chat on collapse. |
| Show shortcuts | Mod+slash | Main window | `--layout` opens Keyboard from the composer. |
| Home view | Ctrl+Alt+H, Ctrl+Shift+H on macOS | Main window | `--reference` opens Home from the composer, visits the directory and a DM, restarts on Home and returns to the original room draft. It also creates a private encrypted group from Home. |
| Find room | Mod+K | Main window | `--layout` opens the picker from a draft. Escape restores typing after an empty search; Enter opens a matching room and a second search returns to the original draft. |
| Next / previous room | Alt+Down / Alt+Up | Main window | `--keyboard` wraps in both directions through the Rooms filter in Element and Chatrix, including the pending invitation. Chatrix repeats in reverse order with a personal mod. Filtering out the active DM leaves its draft alone. |
| Next / previous unread room | Alt+Shift+Down / Alt+Shift+Up | Main window | `--keyboard` marks Meadow unread in each client. Both directions skip read rooms and visit the invitation when it lies between the current room and Meadow. |
| Open user settings | Cmd+comma | Desktop; listed by Element on macOS | `--layout` checks Chatrix's Ctrl+comma equivalent on Linux. |
| Switch to space by number | Mod+1 through Mod+9 | Desktop | `--spaces` selects Lab, All and Home from the composer. An unassigned ninth shortcut leaves the space unchanged; typing continues in the original room draft. |
| Back / forward | Alt+Left / Alt+Right; Cmd+[ / Cmd+] on macOS | Desktop navigation history | Visit a room and a space, retrace both, and follow a new branch. |
| Next / previous landmark | F6 / Shift+F6 | Desktop main window | `--keyboard` wraps in both directions through the active space, room search, selected or first room row, and composer or Home. Chatrix skips a collapsed or removed room list. Opening People does not add a stop. |
| Dismiss dialog or menu | Escape | Focus in an open dialog or menu | Close the topmost dialog and check focus returns to its trigger. |
| Activate button | Enter | Focused button | Tab to a control and activate it once. |
| Save | Mod+S | Editor with a save action | Change a value, save, then reopen the editor. |
| Cancel completion | Escape | Open suggestion list | Dismiss the list without sending and check the shortcode stays in the draft. |
| Next / previous suggestion | Down / Up | Open suggestion list | Highlight a different match and check the inserted text. |
| Accept suggestion | Enter | Open suggestion list | Accept the highlighted name without submitting the message. |
| Force completion | Tab | Composer completion | `--commands` completes a member mention. The peer receives the member's Matrix ID. |

The call category and the Labs shortcut for showing hidden events belong to the future milestone. The registry also defines key names used to draw key combinations, such as Delete and Space. The tab omits definitions that have no action label.

## User settings > Sidebar > Spaces to show

Source: [Sidebar tab][sidebar]. Element writes both settings to `im.vector.web.settings`. Changing one group must preserve the other entries in `Spaces.enabledMetaSpaces`.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Home | On by default; can re-enable a previously disabled Home | Account; disabled once checked | Start with Home off in account data, enable it, then check a DM and an ungrouped room appear there. |
| Show all rooms | Off by default | Account; requires Home | `--element-sidebar` enables it in Element and checks a space child appears in Chatrix's Home. Disable in Chatrix. Check Home keeps the DM and ungrouped room after restart. |
| Rooms outside of a space | Off by default | Account | `--element-sidebar` enables the group in Chatrix, checks the Element checkbox and reopens Chatrix. The group must contain the ungrouped room and exclude both the DM and the space child. |
| Video rooms and conferences | Off by default | Account; requires the video rooms feature. A configured guest call service changes the description. | `--element-sidebar` checks the control is absent without the prerequisite, then enables the group in Element. Only the joined call room appears in Chatrix, including after restart. Disable in Chatrix and check the Element checkbox and unrelated account settings. |

## User settings > Voice & Video

Source: [Voice & Video tab][voice]. The microphone selector also supplies the input for voice messages. The legacy call controls appear when Element Call is disabled, or when the deployment permits legacy calls and the user has enabled them.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Request permissions | OS permission prompt | Before device labels are available | Deny and reopen. Grant access and check that device names appear and the temporary enumeration stream stops. |
| Microphone | Available input devices; system default initially | Device, once inputs are available | Record a voice message and make a call using two distinguishable inputs. Listen on the peer. Unplug the selected input and reopen the list. |
| Enable Legacy voice/video calls | On by default | Device, when Element Call is available and not exclusive | Disable and reopen the page. Confirm the legacy controls disappear, Element Call remains usable, and the device setting survives restart. |
| Audio output | Available outputs; system default initially | Device, legacy calls and output selection supported | Route incoming audio to each output. If selection fails, the selector should show the output still in use. |
| Automatic gain control | On by default | Device, legacy audio | Change the input level during a call. Compare the delivered level on the peer with gain control on and off. |
| Camera | Available video inputs; system default initially | Device, legacy calls and cameras available | Switch between two distinct camera pictures. Check both local preview and remote video. |
| Mirror local video feed | On by default | Account, legacy video | Hold printed text to the camera. Switch mirroring; the preview changes while the peer's picture retains its orientation. Check another session. |
| Allow Peer-to-Peer for 1:1 calls | On by default | Device, legacy calls | Establish a direct call, disable the option and reconnect through a working TURN relay. Inspect the selected candidate pair. |
| Allow fallback ICE server | Unset by default | Device, legacy advanced settings, only when writable | Use a homeserver without TURN service. Check which server is contacted with fallback allowed, then denied. |
| Noise suppression | On by default | Device, voice processing | Compare the peer's recording with steady background noise before and after toggling. Check the saved choice after restart. |
| Echo cancellation | On by default | Device, voice processing | Introduce an acoustic echo. Compare the signal at the peer with cancellation on and off. |

## User settings > Security & Privacy

Source: [Security & Privacy tab][security]. The advanced section includes ignored users and pending room invitations.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Ignored users / Unignore | Empty until a user is ignored; one action per Matrix ID | Account, `m.ignored_user_list` | `--privacy` ignores a sender from their profile, checks that a new message is hidden, restarts, then unignores on a second device and receives the sender's next message. |
| Accept all room invites | Shows number of pending invitations | Account membership, requires at least one invited room; excludes spaces | `--invites` accepts invitations to two rooms and checks the memberships from the inviter. The space invitation stays pending and the current chat stays open. |
| Reject all room invites | Same invitation set as Accept all | Account membership | `--invites` rejects the two rooms before re-inviting the user. The inviter sees both leave. The user can still accept the space invitation separately. |
| Secure backup / offline device | Read-only device ID | Account; homeserver supports MSC3814 and has an offline device | `--dehydration` checks the ID is visible after a fresh device recovers a message whose key was absent from backup. |
| Message search / enable or remove encrypted index | In-memory by default; confirm to store or remove the encrypted index and restart | This device and Matrix session | `--search-index` finds a previously received encrypted message after a cold start with the homeserver stopped. Cancelling removal keeps the index. Confirming deletes its files and key; the room draft and message history survive. |
| Manage message search > Index status / Done | Current room or idle, disk usage, indexed messages, completed and pending rooms | Read-only on a device with an active index | `--search-index` waits for idle, checks disk usage and sees the count rise by one when Bob sends an encrypted message. Reopening shows the new count. |
| Manage message search > How fast should messages be downloaded | Milliseconds between pages; default 3000, minimum effective wait 100 | Device, `crawlerSleepTime`; requires an active index | `--search-index` measures Synapse's requests for a room with 310 older messages. Saving 650 ms changes the interval while indexing. Restart retains the choice; reset restores 3000. |
| Analytics > Send analytics data / Learn more | Unset until the user chooses; on or off | Account, `pseudonymousAnalyticsOptIn` in `im.vector.analytics`; shown for deployments with analytics enabled | Open Learn more and dismiss without changing consent. Approve on one session, disable on another and check the collector stops receiving usage events. |
| Analytics consent prompt > Yes / No / Learn more | New users can accept, decline or leave the decision open. A previous opt-in gets a migration prompt; an explicit legacy opt-out gets no prompt. | Same account consent as Security & Privacy | Dismiss Learn more without choosing. Reopen and decline; check no events reach the collector. Test the migration dialog's **That's fine** and **Stop** choices on separate accounts. |
| Privacy > Sessions > Record the client name, version, and URL | Off by default | Account, `deviceClientInformationOptIn`; visible when the deployment configures PostHog, independent of analytics consent | `--session-records` opts in from Element, opens the Chatrix session there and reads its name and version. After a Chatrix restart, resetting the choice removes those fields and unchecks Element's switch. Both clients stay signed in; the draft and unrelated account data survive. |
| Discovery > Check server / connect | Enter an HTTPS address and review the server's policy links. Connecting shares the Matrix ID. Email and phone sharing are separate. | Account, `m.identity_server` and `m.accepted_terms`; requires `UIFeature.thirdPartyId` | `--discovery` cancels a review before any OpenID exchange. A change to the terms requires fresh consent. The approved directory verifies the token with Synapse. Restart restores the address and the room draft. |
| Discovery > Check address sharing | Review the directory, then look up the verified email addresses and phone numbers on the account | Current identity server; requires SHA-256 lookup support | `--discovery` checks the salted hashes received by the directory. Only a mapping to the current Matrix ID counts as shared. Cancelling sends no lookup. |
| Discovery > Stop sharing / Cancel | One confirmation per shared address | The homeserver requests removal at the selected directory. The identifier stays on the Matrix account. | `--discovery` cancels once, then checks that Synapse sends the signed unbind request for the selected address and retains all three account identifiers. |
| Discovery > Share / Request verification / Publish address | Select one verified account address. Follow an email link or enter an SMS code, then confirm publication. | Mapping at the reviewed identity server | `--discovery` tries an unverified email and a wrong SMS code. After successful verification both addresses resolve to the current user. Revoking the phone leaves both email listings in place. |
| Discovery > Disconnect / Cancel | Current identity server from account data, discovery or deployment; disconnect writes `base_url: null` | Account, `m.identity_server`; requires `UIFeature.thirdPartyId` and a connected identity server | `--account` changes the directory from a second session while the confirmation is open. Cancel keeps the new address. Confirm disconnects it across the account, including after restart. It does not remove identifiers previously shared with that server. |

### Integrations and widget permissions

These checks are pending. Element asks separately before loading a room widget, granting Matrix actions, or sharing proof of identity. The [widget driver](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/stores/widgets/ElementWidgetDriver.ts) and [permission store](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/stores/widgets/WidgetPermissionStore.ts) define which decisions carry over.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Security & Privacy > Manage integrations > Enable the integration manager | On by default | Account, `enabled` in `im.vector.setting.integration_provisioning`; requires `UIFeature.widgets` | Disable in Element. Try to open the manager in Chatrix and check that the service receives no request. Enable in Chatrix, then open the manager from Element. |
| Integrations disabled > Settings / OK | Open Security & Privacy or dismiss | Attempt to open the manager with provisioning disabled | Both actions leave provisioning disabled. Check that OK returns to the same draft. |
| Room widget > Continue | Leave unloaded or allow the displayed domain to load | A widget added by someone else, without deployment preapproval. Element records the widget **event ID** in `im.vector.setting.allowed_widgets` in room account data. | Check the service receives no request before Continue, then loads after consent. Reopen on a second device. Replace the widget state and check the new event requires a fresh decision. |
| Room widget menu > Revoke permissions | Withdraw approval to load this widget. Offered for an approved room widget or one you created; excludes user widgets, local Jitsi widgets and module-preapproved widgets. | The [widget menu](https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/viewmodels/room/right-panel/WidgetContextMenuViewModel.tsx) sets this event ID to `false` in the same room account data. | Approve two room widgets. Revoke one, then reopen the room on another device. Check that only the revoked widget asks again and that it makes no load request before approval. |
| Approve widget permissions > requested capabilities | One checkbox per additional request, initially selected | Widget instance; the requested event type, send/receive direction, state key and room determine what the grant covers | Request two capabilities, deselect one, approve, and attempt both. Check the allowed operation at a peer and the rejection at the widget. |
| Approve / Decline All | Grant the selected requests or none of the additional requests | Current negotiation; preapproved capabilities remain available if requested | Decline a request to send room messages. Check that no event arrives. An account sticker picker may still send `m.sticker` if it requested its preapproved sticker capability. |
| Remember my selection for this widget | On by default | Device-local approved capability list for the widget ID | Reopen after restart and request the same grants plus a new one. Only the new request should need approval. With remembering off, a fresh instance asks again. |
| Allow this widget to verify your identity > Continue / Cancel | Issue an OpenID token or deny the request | Widget requesting proof of the Matrix ID | Cancel and check the service receives no token. Continue and verify the identity with the homeserver's OpenID endpoint. This permission does not grant message sending. |
| Remember this | Off by default for the identity prompt | Device-local `widgetOpenIDPermissions` allow/deny lists; keyed by template URL and room or account, with modal widgets separate | Repeat a remembered denial after restart. Change the URL or device and check the prompt returns. |
| Composer > Stickers > Add some now / choose sticker | An empty picker opens the manager; otherwise choose from the account's picker | `m.stickerpicker` in `m.widgets` account data; the open composer supplies the room or thread | Select a new sticker in a configured picker. Check the receiving client sees the image, description and thread relation. Close without choosing and check no event arrives. |

## User settings > Encryption

Sources: [Encryption tab][encryption] and its [key storage, recovery and advanced panels][encryption-panels].

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Verify this session | Opens device pairing | Current device needs verification | `--sessions` starts a verification request from Encryption and cancels it. The live suite compares both devices' SAS numbers and confirms trust. |
| Allow key storage | Current backup state; off opens a deletion confirmation | Server key backup | `--rotate` re-enables storage after restart and checks the new backup version, active upload status and `m.key_backup.enabled`. |
| Key storage help | Deployment `help_key_storage_url`, defaults to `https://element.io/help#encryption5` | Key storage panel | `--about` opens the configured guide through the desktop URL handler and returns to the same room. |
| Delete key storage / cancel / back | No deletion until confirmation | Existing server backup | `--rotate` checks that cancelling preserves the backup version. Confirming removes the server version and recovery key. The original device still decrypts its conversation after restart. |
| Set up recovery / change recovery key | Depends on whether a secret storage key exists | Key storage enabled | Generate a key. Cancel a change and then rotate it. Recover encrypted history on a fresh device with all other sessions signed out. The replaced key should fail. |
| Copy / continue / enter recovery key / confirm | Generated key must match the confirmation | Setup or change dialog | `--rotate` compares the server's default secret storage key ID before and after a wrong entry, cancellation and successful confirmation of the copied key. The live SDK suite recovers offline history with the replacement. |
| Enter recovery key / forgot key | Existing key, initially blank | Device missing secrets or recovery out of sync | `--identity` cancels the forgotten-key warning without changing the backup, then tests the failed-recovery route with a retired key. `--dehydration` recovers with a valid key. |
| Session ID / session key | Read-only; each can be copied | Current device | `--sessions` copies both from two signed-in windows and compares them with the device IDs and public Ed25519 keys on the homeserver. Both values differ between the sessions. |
| Export room keys | Passphrase and repeat; choose file | Device-local export | `--keys` selects a path in the native save dialog and checks the encrypted Megolm file. |
| Import room keys | File and passphrase | Device-local import | `--keys` rejects a wrong passphrase, imports on a fresh device and shows the previously unreadable message. |
| Reset cryptographic identity / continue / cancel | Warns about the loss of server backup and device trust before starting | Account; authentication depends on the homeserver | `--identity` verifies Alice and Bob by SAS, cancels a reset, then resets with a wrong password followed by the right one. Bob sees Alice's replacement identity signing the same device. His signature appears on her new master key only after a second SAS comparison. The old recovery key fails; local history survives restart. |
| Never send encrypted messages to unverified devices | Off by default; confirm to apply and restart | This sending device. An explicit choice in an encrypted room takes precedence. | `--recipients` verifies Bob by SAS and signs him in on another, unverified device. Both read Alice's first encrypted message. After Alice enables the setting, only the verified device reads her restored draft. Bob's other device still reads Bob's sends. Turning the setting off lets both read Alice's next message. Alice keeps her device ID throughout. |

`--sso` exercises the browser alternative to a password challenge. On an SSO-only homeserver, Alice opens the authentication page from Chatrix and approves the reset with the same CAS account in Chromium. The server still has her original master key before approval; after she chooses **Finish identity reset**, it has her replacement.

## User settings > Mjolnir

Element calls this tab **Ignored users** when the **New ways to ignore people** Labs feature is on. `scripts/test-synapse --mjolnir` checks live user and server rules from a subscribed room, revealing just one message across a restart, and restoring messages after the publisher removes a rule or the user resets Labs. Sources: [settings tab][mjolnir], [list subscriptions and rule matching][mjolnir-lists], and [message rendering][mjolnir-render].

`--element-mjolnir` creates the first personal rule in Chatrix and checks the private room and account subscription. Element Desktop hides the matching message even after Chatrix has revealed it. Element removes the user rule and adds a server pattern. Removing that pattern in Chatrix restores the hidden message; Element then shows the personal list as empty.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| New ways to ignore people | Off by default | Device, subject to deployment `feature_mjolnir` | Enable on one device. Check that the tab appears, then disable it. Existing subscriptions and list-room memberships should survive. |
| Server or user ID to ignore / Ignore | Empty text field; accepts a Matrix user ID or server pattern with `*` | State in the personal list room. First use creates the private room “My Ban List” and records it in the account's `mjolnirPersonalRoom` and `mjolnirRooms` settings. | Add a user rule and a server wildcard. Send matching and nonmatching messages. Check that only matching bodies are hidden, including on another device that enabled the feature. |
| Remove | One per personal rule | Requires permission to update list-room state | Remove one rule. Check that messages hidden only by that rule reappear, the other rule remains, and no sender was kicked or banned from the chat. |
| Room ID or address of ban list / Subscribe | Empty field | Joins the shared room and records its ID in the account's `mjolnirRooms` | Subscribe by alias, then change a user rule from the publisher's account. Check the subscriber's chat. Try an inaccessible list and verify it is not recorded as subscribed. |
| View rules / Close | One dialog per subscribed list; separate lists for servers and users | Reads current list-room state | Open a list with both rule types. Compare the displayed patterns with the publisher's list. Closing must leave membership and subscriptions intact. |
| Unsubscribe | One per shared list | Removes the account subscription and leaves that list room | Unsubscribe and restart. Check room membership from the publisher, check the remaining lists, and send another matching message. |
| Show a hidden message | Hidden until explicitly revealed | Device, keyed by room and event | Reveal one message and restart. Another message from the same sender and the copy on a second device should still be hidden. |

## User settings > Help & About

Sources: [Help & About][help] and the [debug logs dialog][report]. Link destinations come from the deployment unless noted.

| Control | Choices and initial value | Scope and availability | Effect and test |
|---|---|---|---|
| Submit debug logs | Opens a dialog | Configured bug report endpoint | `--diagnostics` opens and cancels. The collector receives nothing. |
| Issue URL / additional context | Both start empty | Per report; omitted in local-only mode | `--diagnostics` tries an empty submission, then checks the issue link and description in the uploaded report. |
| Download logs | Save a local gzip archive | Report dialog; primary action in local-only mode | `--diagnostics` cancels the native chooser, then saves and opens the archive. It checks that the message, Matrix ID, device ID and access token are absent. |
| Send logs / cancel | Send one report; show progress | Remote collector configured | `--diagnostics` opens the policy link on rejection and retries. The collector checks the compressed log and confirms the second report. |
| Report a Matrix security issue | External link | Reporting section | Open the Matrix security disclosure policy in the system browser. |
| FAQ | External link | Configured help URL | Check the destination and return to the same settings page. |
| Copy versions | App and crypto versions | Clipboard on this device | Paste both lines and compare them to the installed app and crypto implementation. |
| Check for updates | Idle, checking, current, newer release or error | Desktop distribution supplies `update_feed_url` | `--about` checks the installed version, retries after HTTP 503 and opens the newer release in the system browser. Opening Help sends no request. The control is absent without a feed. |
| Legal links | One link per configured text and URL | Deployment terms list present | Set two distinct entries; open each and check both destinations. Remove the list and reopen settings. |
| Credits | Font and artwork credits | Shipped assets | `--about` opens the Twemoji Mozilla source and the Twemoji artwork licence. Chatrix does not ship Element's cover photo. |
| Homeserver / identity server | Read-only endpoints | Account data, then cached homeserver discovery, then matching `default_server_config`. An explicit null in account data opts out. | `--account` displays the discovered identity server after its discovery endpoint goes offline and after restarting. `--about` checks a deployment default, a synced override and opting out. |
| Reveal / copy access token | Initially concealed | Signed-in session, app-owned dialog | `--about` reveals and copies the token, calls `whoami` and verifies both account and device. Reopening the page conceals it. |
| Clear cache and reload | Confirm or cancel on this device | Timeline cache; staged attachments must be sent or removed first | `--cache` restarts offline with the same draft and personal room list. The cleared message returns and decrypts on the same device after reconnect. |

[help]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/HelpUserSettingsTab.tsx
[mjolnir]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/MjolnirUserSettingsTab.tsx
[mjolnir-lists]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/mjolnir
[mjolnir-render]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/messages/MessageEvent.tsx
[encryption]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/EncryptionUserSettingsTab.tsx
[voice]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/VoiceUserSettingsTab.tsx
[security]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/SecurityUserSettingsTab.tsx
[encryption-panels]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/encryption
[report]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/dialogs/BugReportDialog.tsx
[appearance]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/AppearanceUserSettingsTab.tsx
[theme]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/ThemeChoicePanel.tsx
[layout]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/LayoutSwitcher.tsx
[font]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/FontScalingPanel.tsx
[sidebar]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/SidebarUserSettingsTab.tsx
[preferences]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/PreferencesUserSettingsTab.tsx
[account]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/tabs/user/AccountUserSettingsTab.tsx
[profile]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/UserProfileSettings.tsx
[threepid]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/AddRemoveThreepids.tsx
[password]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/ChangePassword.tsx
[deactivate]: https://github.com/element-hq/element-web/blob/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/dialogs/DeactivateAccountDialog.tsx
[devices]: https://github.com/element-hq/element-web/tree/a2a996ae50d802878bf48e4bbf3730004bdcc55c/apps/web/src/components/views/settings/devices
### Room info > Export chat

These choices apply to one export. Chatrix reads deployment locks from `force_chat_export_parameters` at startup. A locked field has no editable control.

| Control | Choices and default | Effect and check |
|---|---|---|
| Format | HTML by default; plain text or JSON | `--chat-export` reads each file. HTML preserves bold text and escapes literal markup. JSON preserves event IDs and exports the latest edited content. |
| Export range | Current timeline by default; last N or from the beginning | The fixture saves the last three messages and all 65 seeded messages. It excludes another room's events. |
| Number of messages | Last N only. Default 100; 1 to 100,000,000 | Zero produces a validation message. After restart the configured limit of two applies to the actual plain-text file. |
| Include attachments / Total attachment size limit | Off; when on, 8 MiB by default, 1 to 2000 MiB | A ZIP contains a decrypted copy of the peer's file. At 1 MiB, a larger file retains its caption without its bytes. |
| Save / Cancel export / Continue / Stop | Native destination picker. Confirm to stop an export already in progress. | Cancelling the picker or stopping during history pagination leaves no destination file. The room panel and unsent draft survive. |

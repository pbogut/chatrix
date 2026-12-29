# Chatrix

Chatrix is a Matrix desktop client written in Rust with GPUI. Its default layout has a spaces rail, room list, chat timeline and composer, and a member list. Each of those panels, including the room header, is a replaceable JavaScript mod.

## Run

With a recent stable Rust toolchain and the native build dependencies for GPUI installed:

```sh
cargo run --locked
```

On Linux the build needs a C/C++ toolchain, CMake, pkg-config, ALSA, fontconfig, OpenSSL, X11/XCB, Wayland, xkbcommon, GTK 3, Enchant 2 and WebKitGTK 4.1 development files. Install Hunspell dictionaries for the languages you write in. Run in a graphical session with a working GPU driver or Vulkan software renderer. There is no Node runtime, Ghostty, or Herdr daemon to install.

Enter your Matrix ID and password. Chatrix looks up the homeserver for the domain in your ID. You can also enter a server name or URL; a username without a domain defaults to matrix.org. Select a room, type a message, and press Enter to send it. **Load earlier messages** pages back through history.

Click **Search** above the room list or press Ctrl+K to see recent searches and recently viewed rooms. On Home, the compass beside Search opens the public room directory. To narrow the current list, choose **Room Options > Filter rooms**. Closing the filter clears the text.

With the Ctrl+K field empty, Left and Right move along **Recently viewed**. Down moves into the list and Up returns to the first visit. Enter opens the highlighted chat. Backspace removes a filter when its search field is empty.

Ctrl+K, Filter rooms and Forward search joined chats by room name, ID or alias. For a one-to-one chat, you can also type the other person's Matrix ID, their display name in that chat or your private contact label. These lookups work offline.

In Ctrl+K, hover over a chat or highlight it with the arrow keys. Use **More Options** to change its priority or mark it read. The bell changes notifications for that chat. Escape closes the menu and returns to your query.

Ctrl+K also finds joined spaces, including nested spaces under collapsed branches, and enabled sidebar groups such as Home. Picking one changes the room list and keeps the open chat and draft. Joined spaces appear in recent searches alongside rooms.

Open **Space options** on a result to explore its rooms or change your preferences. If you can manage the space, **Add** opens a form for a new room or subspace. **Invite** opens a share link for public spaces and an invitation form for private spaces where you can invite people.

**Leave space** keeps you in its rooms by default. Choose **All** to leave every listed room and subspace, or **Choose rooms** to start with an empty selection. Search by name or address. Changing the search keeps earlier selections, including rooms you can no longer see. Check the count before you choose **Confirm leave**.

Enter a full address such as `#garden:example.org` in Ctrl+K to open a joined room or choose **Join**. The address stays on this device until you activate an action. Guests can sign in or register to join.

In Ctrl+K, choose **Public rooms** or **Public spaces**, select a server or bridge, then press Enter or click **Search**. With text in the field, you can switch directly between either directory and **People**. Typing and switching filters keep the query on this device. **View** opens a joined room or a public preview. **Join** opens the room or selects the space. **Ask to join** sends a membership request. Escape returns to the previous list with your query intact.

**Create new room** in either public search opens a form with your search text as the proposed name. Check the name and visibility before choosing **Create room**. Deployments can restrict new rooms to private access.

Choose **People** in Ctrl+K to see direct chats, contacts and members cached from your rooms. **Search user directory** sends the query to your homeserver. Try a full Matrix ID if a name doesn't appear. Selecting someone who has no DM with you opens a message field. Sending the first message creates the chat and invites them. Escape goes back without sending an invitation.

For a private group, choose **People > Other options > Start a group chat**. Select each recipient, then choose **Start chat** to review their Matrix IDs. Sending the first message invites everyone on the list. If you choose one person, Chatrix opens your DM or lets you start one.

If Chatrix creates the chat but can't queue your first message, retry in that chat. The composer puts unsent messages in the order you submitted them, above anything you typed next. Review the combined draft before sending it. If saving fails, copy the draft before quitting. Chatrix can keep it in memory while you switch rooms.

With a room open, choose **Messages** in Ctrl+K to search that room for the text you typed. If no room name matches, Enter selects **Messages**. The query stays on this device unless you choose **Search all rooms** and submit it to your homeserver.

Use **+** beside the room list title to start a chat, create a room or add a section. **Start chat** accepts a name or Matrix ID. In a space, **New room** appears if you can add rooms there. **New section** appears when sections are enabled.

Drag a chat onto a section heading to move it. You can also drag a custom heading or Chats to reorder sections. With the keyboard, focus the chat or heading, press Space, choose a destination with Up or Down and press Space again. Escape cancels the move.

Clearing searches keeps your visits. In the settings explorer, `SpotlightSearch.recentSearches` takes up to ten distinct room IDs and `breadcrumb_rooms` takes up to twenty, newest first. Enter `[]` to clear a list. Resetting visits with `null` restores any older list saved by Element.

**Continue as guest** asks the selected homeserver for a guest session. The session survives restart. In Account settings, **End guest session** returns to sign-in. Deployments can hide guest entry with `"disable_guests": true` in `config.json`.

The guest account menu offers **Sign in** and **Create account**. Cancel keeps the guest and its open room. Continue ends the guest session and opens the chosen form.

Deployments can hide **Create account** and **Forgot password?** independently. Set `UIFeature.registration` or `UIFeature.passwordReset` to `false` under `setting_defaults` in `config.json`. When registration is disabled, guest actions that require an account offer sign-in.

In a guest room, the composer offers the same authentication flows. Creating a DM, group or space also opens registration.

Threads require a signed-in account. The guest Threads panel offers sign-in and registration while keeping the room open.

Guests can open Files and Extensions to sign in or create an account. A shared widget layout cannot replace guest chat.

For guests, **Request to join** and directory entries for rooms that require approval open registration. Cancelling returns to the directory without sending a membership request.

The linked-room **Continue and join** action also opens registration for guests. Cancelling keeps the link open and leaves membership unchanged.

Opening an unjoined room link loads its name, topic, member count and public-history availability before you decide whether to join. A failed metadata lookup offers **Retry preview**.

The main timeline shows a read-only text preview when the room's history is public. **Load earlier messages** pages backwards; **Refresh** reloads the newest messages. **Close preview** restores the previous room and draft, even with the room list collapsed.

Guests can open public-directory results to preview history without joining, including rooms that forbid guest membership. **Join by ID or alias** explicitly joins a guest-enabled room.

An open preview survives restart on this device. Chatrix saves the room link and routing servers, then reloads the history from the homeserver. Closing the preview removes that saved route.

An event link opens its highlighted message with nearby text. **Latest messages** loads the newest history; **Linked message** returns to the target. Restart restores the linked message.

Previews check for updates every five seconds while online. The room event stream also refreshes edits and redactions in previously loaded pages and linked-message context. Reading older history keeps your place and offers **New messages** instead of jumping to the bottom. Rust owns these updates, so replacing or reloading the timeline mod keeps them running.

Preview messages retain text formatting, including bold, italics and code. **Reveal preview spoiler** shows a spoiler; **Hide preview spoiler** conceals it again. Copying follows its current visibility. Edits and replacing the timeline mod conceal spoilers again. Inline HTML images and reply quotations are omitted.

Image attachments update after edits or redaction. Public previews follow the account's media-preview setting. Click an image to open the full-size app viewer, with zoom and rotation. Close or Escape returns to the preview. Redacting or replacing the image closes its viewer.

In the settings explorer, `mediaPreviewConfig` controls timeline media and invitation pictures. For example, `{"media_previews":"private","invite_avatars":"off"}` shows media in private rooms and hides invitation pictures. A personal room choice inherits omitted fields from your account. Set `null` to reset both fields at the selected scope.

Use **Moderation and safety** to block or allow new invitations. In the settings explorer, `blockInvites` changes the Matrix 1.18 rule and `inviteRules` changes the older wildcard rule. Each requires support from your homeserver. Resetting one keeps the other rule and any individual blocks.

`showMediaEventIds` replaces the preview choices on this device. Each event ID maps to `true` to show the preview or `false` to hide it, even on your own messages. Use **Use room setting** on a message to reset just that preview, or enter `null` in the explorer to reset them all.

GIFs stay still by default. Hover over a GIF or give it keyboard focus to play it inline. **Autoplay GIFs** also plays GIFs automatically in public previews and the viewer.

**Download image** in the preview or viewer opens the native Save dialog. Ctrl+S also works in the viewer. Cancel keeps your place; saving writes the original image, regardless of rotation or zoom.

File attachments show their filename, type, byte size and caption. **Download file** opens the same native Save dialog. Rust rechecks the file after selection and saves its original bytes.

Guests and signed-in people can seek through audio attachments and voice messages in public history without joining. Drag the slider or focus the playback button and press Left or Right to move five seconds. Seeking before Play or while paused stays silent. During playback the recording continues from the new position.

**Download audio** saves the original attachment through the native Save dialog without changing playback or the paused position. Chatrix rechecks the event after file selection.

Replacing the timeline mod keeps audio playing. Closing the preview stops playback. Reopen it, even after restarting Chatrix, to **Resume voice message** on this device. Finishing the recording clears the saved position. If the recording changes, disappears or becomes inaccessible, Chatrix stops playback and drops the old position. Older versions saved only the playback time, so those previews start over once after upgrading.

Voice messages in rooms, threads and public previews draw 39 amplitude bars and mark the portion already played. The clock and progress update during playback. Pausing keeps them in place. Missing waveform data shows a flat baseline. Focus the playback button and press Space to play or pause.

Video attachments show their declared dimensions and duration, plus a still thumbnail when the sender supplied one. Thumbnails follow the media-preview setting and update after edits or redaction. Clicking the thumbnail or **Play video** opens the existing native player, where Space pauses and arrow keys seek. Playback survives timeline replacement; closing the preview or receiving a video redaction or replacement stops it.

**Download video** saves the original attachment through the native Save dialog without changing playback. Chatrix rechecks the event after file selection.

With video autoplay enabled, public previews play muted video inline. It defaults to off and follows the same account, device and deployment choices as joined rooms. Hiding media, minimising the window, closing the preview or receiving a redaction releases the decoder. Replacing a video's source starts a new decoder for that source.

Choose **Create account** and enter the homeserver. If it delegates registration, Chatrix opens the provider's signup page in your browser. Otherwise, enter a username and password in Chatrix, then a registration token if the homeserver requires one.

Chatrix checks new passwords locally during registration, password reset and password changes. The default minimum is 3 out of 4. During registration, changing your username updates the score. Press Enter to submit or move to the first field that needs attention.

Choose **Sign in with browser** for Matrix SSO or a homeserver that advertises OAuth dynamic client registration. Complete sign-in with the provider and return to Chatrix. Cancel closes the pending sign-in without saving a device. Chatrix renews expiring tokens on the same device, including after restart.

Use **Room info** in the header to open the right panel. In a group room, click the member avatars and count to open the people list. In a DM, choose **Room info > People**. Tab into the list, move with Up, Down, Home or End and press Enter to open a profile. You can also click a sender or member to see their profile, open a DM or save a contact name that only this device uses.

Choose **Invite** in People to invite someone to the room. **Search room members** filters by name, contact label or Matrix ID. The search field opens automatically when the list reaches 20 rows, including the divider before invitations. Press Enter to search the homeserver directory.

Pending invitations appear below the joined members. To cancel a Matrix invitation, open the person's profile and choose **Withdraw invitation**. For an email invitation, open it to see who sent it and choose **Revoke invite**. Both actions require permission.

Moderators can choose **Remove from room** or **Ban from room** on a profile. Enter an optional reason and select **Apply action**, or press Escape to cancel. To lift a ban, search for the person in People, open their profile and choose **Unban from room**.

**Remove messages** counts the person's events in the room history currently loaded on this device. Scroll up before opening the review to include older messages. Leave **Preserve system messages** checked to keep membership, profile and other room changes. Confirmation removes the reviewed events for everyone. Messages that arrive after you open the review are excluded.

Choose **Ignore** on a profile to hide the person's messages and invitations across your account. Check the Matrix ID and confirm, or press Escape to cancel. **Unignore** on the profile or in **Security & Privacy** brings back invitations that are still pending.

Under **Account**, edit your global profile, your profile in the selected room, or the room or space itself. Choose a picture to preview it before saving.

The Home badge counts notifications and room invitations in that group. A red counter means a mention or invitation. Other notifications use a grey counter. A solid grey circle means you marked a room unread. Clicking the badge opens the first room with the highest notification priority. Muted rooms do not contribute. If room activity is enabled, quiet unread rooms show a smaller dot unless they are low priority.

Space badges include nested rooms, counting a shared child once. DM notifications stay on Home while Home is enabled. Invitations appear on Home even when the room belongs to a space.

A red **!** means a send failed on this device, including in a muted room. Click it to open the room. Hover over the failed message in the room or thread and choose **Retry** to send it again or **Delete** to discard it.

If unsent messages block **Confirm leave**, you can choose **Delete failed send** and confirm the item shown. If it changed or retried while you were deciding, Chatrix keeps it and asks you to check the queue again. Deleting a failure keeps you in the room until you confirm leaving separately.

Home shows DMs, invitations and rooms outside spaces. Right-click Home or press Shift+F10 or Menu while it has focus. Choose **All rooms** to browse every room without changing your preferences. Select Home again to return to its usual list. To include rooms from spaces by default, turn on **Show all rooms in Home**. If you hide Home in Sidebar settings, the rail shows **All** instead.

Right-click a space avatar, or focus it and press Shift+F10, to open **Preferences** for that space without switching your room group. The People choice controls whether its members' DMs appear in that space's room list.

The same menu opens a space's contents and offers Settings or Leave according to your permissions. **Invite** opens the invitation form for a private space or a shareable link and QR code for a public space.

If you can manage children, **Add > Room** and **Add > Space** create and link a child. A private subspace allows members of its parent to join by default; choose **Invite only** to require invitations instead. If linking fails after creation, retry adds the existing child without creating another.

Each room remembers its open panel on this device, including which thread you were reading. Close the panel to keep it closed on return. Press Ctrl+. or Cmd+. to reopen the last card.

Click the reply count below a message to open its thread. The dot on the count marks unread replies in that thread. Reading the thread clears its dot and keeps your room draft.

The settings explorer shows this room's saved cards under `RightPanel.phases`. For example, `{"isOpen":true,"history":[{"phase":"MemberList"}]}` opens People. Use `null` to forget the room's panel. `RightPanel.phasesGlobal` is a separate device value. Element 1.12.25 does not use it as a fallback for rooms.

Enter `/help` in the room or thread composer to see its supported commands. `/whois @user:server` opens a contact from the keyboard. Escape closes the profile and returns focus to the draft.

Enter `/devtools` to copy the room or thread ID or see how many joined users belong to each homeserver. **Developer mode** adds **Developer tools** to Quick settings and the room menu. Set it for your account or just this device in Preferences or the toolbox. `/devtools` still works when the menus are hidden.

**Disable bandwidth-heavy features** in Developer tools stops avatar downloads, outgoing typing notices and automatic read updates on this device. The next sync stops advertising you as online. You can still send and read encrypted messages. Reset `lowBandwidth` to `null` in the settings explorer to follow the deployment default.

In **Developer tools > Settings explorer**, type part of a setting key. Press Enter to inspect a single match or click **Edit** beside a result to choose where to save it. For switches, enter JSON `true` or `false`. Use `null` to inherit. If you lose permission to edit shared timeline defaults, Save becomes unavailable and the editor keeps your text.

The setting definition shows the expected type, default and any choices or limits. **Global overrides** and **Room overrides** show what each level stores. While you edit, these rows still show the saved values.

Filter for `debug_` to log visible row ranges, timeline updates, chat animations or registration steps to the local console. Each switch defaults to off and applies to this device across sign-out. If you set `RUST_LOG`, include `chatrix::debug=debug` to see these entries.

`Performance.addSendMessageTimingMetadata` is off by default. When a deployment enables it in `setting_defaults`, messages and attachments include the send start time. After the homeserver accepts the message, Chatrix sends the response time and message ID to the same room in an `io.element.performance_metric` event. Room members can read both times.

The explorer also stores `breadcrumbs` and `useCustomFontSize` for compatibility with Element. As in Element 1.12.25, neither switch changes the display. Ctrl+K shows recent rooms and `fontSizeDelta` controls the text size.

The explorer also reads and edits `Notifications.alwaysShowBadgeCounts` for compatibility with Element. The pinned Element version stores this flag but does not use it to draw badges.

The latest message in a room or thread shows its time. To see the time on an earlier message, hover over it, focus a control in it or open its menu. Click a time to jump to that message. IRC shows a clock on every line.

**Always show timestamps** and **Use 12 hour timestamps** have separate account and device controls in Preferences. The explorer keys are `alwaysShowTimestamps` and `showTwelveHourTimestamps`. Choose **Use account timestamp visibility** or **Use account clock format** to remove just that device override.

**Enable big emoji in chat** enlarges emoji-only messages in rooms and threads. Change it for your account or just this device. **Use account emoji size** clears the local choice. In the explorer, the setting is `TextualBody.enableBigEmoji`.

**Send typing notifications** controls whether other people see you typing. **Show typing notifications** controls whether you see them typing. Set either for your account or just this device. Turning off sending clears an active typing notice.

At the bottom of the conversation, click a typing person's picture to open their profile. Chatrix leaves ignored users out of the list. When more than three people type at once, it shows two names and a count of the others.

To open room search from the composer, enable **Use Ctrl+F to search the timeline** in Preferences. On macOS the shortcut uses Cmd+F. The shortcut is off by default. **Use account search shortcut** removes this device's override.

Press Ctrl+/ or choose **Preferences > View shortcuts** to see the keys for this device. The list shows which key sends a message and marks disabled shortcuts. Use Up, Down, Page Up, Page Down, Home or End to scroll it.

Use the arrow beside the room filters to see any that don't fit. The selected filter stays visible when you collapse the list or narrow the sidebar. Select it again to clear it.

**Preferences > Room list > Show sections** groups rooms under headings such as Favourites and Chats. Turn it off to use the Favourites and Low priority filters instead. You can choose a different view on each device. **Use account room sections** restores the account choice and your custom headings.

The settings explorer lets you replace custom headings in `RoomList.CustomSectionData` and arrange their tags in `RoomList.OrderedCustomSections`. A heading needs both a definition and a place in the order. While this device overrides either setting, changes to headings and order stay here. Moving rooms still syncs their tags.

Use **Room Options** to sort rooms or show the latest message below each room name. These choices apply to this device. In the settings explorer, `RoomList.preferredSorting` accepts `"Recency"`, `"Unread"` or `"Alphabetic"`. Enter `null` to return to Latest activity.

When the list has section headings, the button beside **Room Options** collapses or expands all sections in the current space.

In **Sidebar > Spaces to show**, check **Show all rooms** to include rooms inside spaces in Home. To change only this device, use **Show all rooms in Home on this device** under **This device**. Choose **Use account rooms in Home** to follow the account again. Preferences offers the same choices. The Home menu changes the account choice and shows when this device has its own setting.

To pick different sidebar groups on one device, edit `Spaces.enabledMetaSpaces` in the settings explorer. For example, `{"orphans-space":true}` shows the Other group and hides Home. The JSON object replaces the full list at the selected scope. **Use account sidebar groups** in Sidebar removes the device override.

The two `MessageComposerInput.show*Button` keys control Poll and Stickers. Inspect or reset their account and device overrides in the explorer. A device override takes precedence over the account. Disabling widgets in the deployment also locks the sticker control.

The explorer also edits Markdown, emoji autocomplete and emoticon replacement. Their device overrides affect both composers and survive restart. Preferences shows the account choices separately and offers a reset when this device overrides one.

`MessageComposerInput.ctrlEnterToSend` uses device, account and deployment values in that order. The explorer can edit or remove the device override. Preferences keeps the account choice separate and offers **Use account send shortcut setting** when this device has an override.

Selection wrapping and leading-mention punctuation use the same scope order. Their explorer keys are `MessageComposerInput.surroundWith` and `MessageComposerInput.insertTrailingColon`. Preferences shows the account choices and offers a reset for each device override.

The explorer also edits `scrollToBottomOnMessageSent`. It shows device, account and deployment values separately; `null` removes an override.

`autocompleteDelay` accepts a nonnegative integer in milliseconds, or `null` to inherit. The explorer exposes only its device override and read-only deployment value. Invalid types and values outside the stored 32-bit range leave the preference unchanged.

The read-marker delays use the same editor: `readMarkerInViewThresholdMs` defaults to 3000 ms and `readMarkerOutOfViewThresholdMs` to 30000 ms. Their overrides apply only to this device.

The `autoplayGifs` and `autoplayVideo` explorer controls show their device, account and deployment values. Both default to off. Resetting with `null` removes only the chosen override.

The explorer also edits `Pill.shouldShowPillAvatar` and `useOnlyCurrentProfiles` at device or account scope. Both default to true. Mention pictures use the inverse `Pill.shouldHidePillAvatar` storage key. Deployment values remain read-only.

Code blocks expose `showCodeLineNumbers`, `expandCodeByDefault` and `enableSyntaxHighlightLanguageDetection` in the explorer. Each supports device and account overrides. Line numbers default to on; expansion and automatic detection default to off.

With Developer mode on, a space's menu offers **See room timeline (devtools)**. This opens the space's own Matrix events. Back and Forward switch between it and the previous room, with separate drafts.

To verify another session on your account by fingerprint, copy its device ID and fingerprint from **Settings > Encryption** on that device. Enter `/verify <device-id> <fingerprint>` in the room composer on a device with your signing keys. Compare the details in the confirmation before choosing **Verify session**.

Use `/rainbow Gardenia` for colored text or `/rainbowme waves` for a colored emote. Both work in rooms and threads with Markdown on or off.

Use `/confetti`, `/fireworks`, `/rainfall`, `/snowfall`, `/spaceinvaders` or `/hearts` in a room to send an animated effect. Add a message after the command or leave it blank for the default emote. Turn off **Show chat effects** in Preferences to keep the message text without the animation.

To mention someone in an effect, type `/confetti Great work @` and choose a member. You can also select `@room` if you have permission to notify everyone. Press Escape to keep the typed text without sending a mention.

Use `/spoiler <message>` in a room or thread to send concealed text. Choose **Reveal spoiler** to read it. When a message has several spoilers, each has its own control. A reason appears on the control if the sender supplied one.

**Preferences > Link previews** controls whether the homeserver looks up links in drafts and messages. Set the account default or override it on this device. **Room settings** lets you make a local exception for one room. Encrypted rooms also require a separate opt-in on each device.

The explorer shows these choices under `urlPreviewsEnabled` and `urlPreviewsEnabled_e2ee`. Only the device can opt in to encrypted previews. Both settings are read-only when the homeserver or deployment disables previews.

While you type, the room or thread composer shows the first available card. A sent message shows up to two cards until you choose to show more.

With a remote `bug_report_endpoint_url`, **Account menu > Feedback** sends a comment, your Matrix ID, platform, app version and contact preference. Contact starts off. The form links to `feedback.existing_issues_url` and `feedback.new_issue_url` if configured. Set `UIFeature.feedback` to `false` under `setting_defaults` to hide the form.

Logs are separate. Open **Help & About > Debug logs**, `/bugreport [description]` or `/rageshake [description]` to review a report. A `local` endpoint only allows downloads. A remote collector receives logs when you choose **Send logs**.

If your deployment offers usage analytics, **Learn more about analytics** shows who receives room-visit counts and what Chatrix sends. Visits are reported only after you opt in. You can change that account-wide choice in **Security & Privacy** or in Element.

In the settings explorer, set `pseudonymousAnalyticsOptIn` to `false` to decline or `null` to clear the decision. Both stop reports. `analyticsOptIn` controls the older consent prompt on this device. It cannot authorize reporting.

`/query @user:server` opens your DM with that person. `/msg @user:server hello` also sends the supplied text there. To list the current room under People for your account, use `/converttodm`. `/converttoroom` removes it from People without changing membership or history.

Use `/goto #garden` to preview a room on your homeserver, or `/join #garden` to join it. Both accept full aliases, room IDs and Matrix event links. For a room ID, you can list routing servers after the ID. `/view` and `/j` are aliases for `/goto` and `/join`.

Use `/part` to leave the current room, or `/part #garden` to leave another joined room by its advertised alias. The confirmation shows which room you are leaving.

`/upgraderoom 12 @bob:example.org` opens the upgrade confirmation for the current room. Review the target version, additional creators and whether to invite members. Confirming creates a replacement room. Earlier history stays in the original room.

In the room composer, `/nick Holly` changes your account display name. `/myroomnick Holly` or `/roomnick Holly` changes it only in that room. Use `/roomname Conservatory` to rename a room if your role permits it.

Use `/myavatar`, `/myroomavatar` or `/roomavatar` to choose a picture for your account, your profile in the current room, or the room itself. Preview the file and save it, or supply an existing `mxc://` media URL after the command to use it directly.

If you don't have an account photo, click the camera on Home to choose one. Check the preview and click **Save picture** to publish it. Click the saved photo to open your profile.

At the start of a group chat, click the room picture to zoom, rotate or download it. If there's no picture and you can change it, click the camera to choose one and select **Save changes**. In a DM, the picture opens the other person's profile.

Enter `/topic` to read the room topic, or `/topic **New topic**` to change it if your role allows. `/ignore @user:server` hides that user's new messages across your account. `/unignore @user:server` shows their new messages again. In an encrypted room, `/discardsession` starts a new outbound encryption session on your next send.

Moderators can type `/kick @user:server reason` or `/remove @user:server reason` to remove someone or withdraw an invitation. `/ban @user:server reason` prevents rejoining until `/unban @user:server`. The reason is optional.

Use `/invite @user:server [reason]` in the room composer to invite someone by Matrix ID. If their profile is private or unavailable, the usual invitation warning applies. Cancelling leaves the command in the draft.

**Preferences > Prompt before inviting unknown users** controls this warning for your account or just this device. **Invite anyway** sends one invitation. **Invite anyway and never warn me again** turns off the account warning. A device override takes priority until you choose **Use account invitation warning**.

To invite someone by email, choose **Invite** in the room menu and enter their address, or type `/invite guest@example.org` in the room. Review the destination, address, identity server and its terms before sending. If you disconnected your identity server, Chatrix asks before connecting to the default one. Email invitations require both `UIFeature.identityServer` and `UIFeature.thirdPartyId` and do not support reasons.

If your role can manage room widgets, `/addwidget https://example.org/widget` adds a custom widget. You can also paste an iframe embed after the command. Chatrix stores its `src` URL in room state. Element users can find it under **Room info > Extensions**.

In **Room info > Extensions**, select a widget to see its site and who added or updated it. Choose **Pin** to show its name and origin above the chat. You can pin up to three in a room. This layout follows your Matrix account. Pinning does not contact the widget.

If you can manage room widgets, choose **Options > Remove for everyone** in Extensions or on a pinned or maximised widget. Check the name and site before choosing **Delete widget**. Escape cancels. **Set layout for everyone** shares your arrangement with the room.

The settings explorer shows `Widgets.layout` and the older `Widgets.pinned` map. Each room can override either account map. Enter `{}` to ignore the account map in this room or `null` to inherit it again. A personal layout takes precedence over a shared layout only when `overrides` matches the shared layout's event ID.

Choose **Load widget** to open its site. For a widget added by someone else, review the site and choose **Continue** or **Cancel**. **Options > Revoke permissions** closes the viewer and withdraws this account's approval for that widget. A replacement has its own approval.

On Linux with X11, loading from a pinned or maximised card shows the page below its title. Point at the page or a list inside it and turn the wheel to scroll. You can keep typing in your draft. Move the pointer over the conversation to scroll the chat.

Click inside the page for basic typing and click the composer to return to your draft. Maximising and unmaximising keep the page open. After a resize or a second without a fresh snapshot, scrolling resumes when the page repaints. Click again to resume typing. Minimising, unpinning or switching rooms closes the page. Only one widget can run at a time.

For drag gestures, complex text input or native controls, choose **Options > Load in separate window**. This reloads the site. Loading from **Extensions** also opens a separate window, as on other platforms and when GTK uses a scale factor above one. The integration manager and sticker picker keep their separate windows.

In **Developer tools**, turn on **Enable widget screenshots on supported widgets** for your account or just this device. Choose **Options > Take screenshot** on a loaded widget to request an image from it. Check the preview in the room composer, then choose **Send** or **Remove**. A screenshot cannot replace an existing attachment.

If a widget asks to read or send Matrix events, Chatrix lists the requested permissions for the open room. Deselect any you don't want to grant. **Remember my selection for this widget** saves granted permissions on this device. A separate prompt asks whether the widget may verify your Matrix ID. That choice lasts for one request unless you choose **Remember this**.

To forget remembered identity decisions on this device, set `widgetOpenIDPermissions` to `null` in the settings explorer. This keeps the widget's message permissions. `allowedWidgets` controls which widget sites may load without asking. A room's account approvals take priority over its local approvals.

Under **Room info > Extensions**, choose **Add extensions** to review the integration manager for that room. **Connect to manager** shares proof of your Matrix ID with the displayed service. **Security & Privacy > Manage integrations** shows the selected service and lets you disable it for your account.

Choose **… > Stickers** in the room or thread composer, or press Ctrl+; (Cmd+; on macOS). If you have no picker, **Add some now** opens the integration manager's sticker screen after confirmation. With a picker installed, **Choose a sticker** opens its site. Choosing an image posts it to that composer and keeps your draft.

On a pinned widget's title bar, choose **Maximise** to put it in the centre with the chat on the right. **Unmaximise** pins it above the chat again. **Minimise** returns it to Extensions. On narrow cards, open **Options** and choose **Maximise** or **Unpin**.

Use **Chat** in the room header to hide or reopen the conversation beside a maximised widget. Chatrix remembers that choice for this room on this device. **Ctrl+.** toggles the last panel you used. Opening a link to a message brings Chat back.

After you load a pinned or maximised widget, choose **Popout widget** in its title bar to open it in your browser. On narrow cards, look under **Options**. Popout appears only when the widget reports it can run outside the client.

With permission to manage roles, use `/op @user:server` to grant power level 50, or specify another level after the ID. `/deop @user:server` removes the override so the room default applies. Chatrix asks before lowering your own level.

Choose **Welcome home** from the account menu, or press Ctrl+Alt+H (Ctrl+Shift+H on macOS). Home lets you find someone to message, explore public rooms or create a private group. Private groups and new DMs use encryption by default unless the homeserver specifies otherwise. Home shows which choice applies before creating a group. Returning to a room restores its draft.

Open the account menu with Ctrl+backtick or Cmd+backtick, or focus the account avatar and press Enter or Space. Up and Down move between menu items; Home and End select the first and last. Escape returns focus to where you opened it.

The account menu opens **Security & Privacy** directly. **Link new device** opens Sessions and displays a login QR code when your provider supports it and this device has your cross-signing keys. Otherwise, sign in on the new device and verify it from Sessions.

When your account provider supplies a management page, **Manage account** in the account menu opens it in your browser and keeps your chat draft.

In **Settings > Appearance**, choose a text size to preview it and apply it to the open room. **Show advanced** lets you use an installed font family or switch between bundled and system emoji. These choices stay on this device.

The settings explorer takes `fontSizeDelta` in pixels relative to 16 px. For example, `6` gives 22 px. Set `systemFont` to a quoted family name and enable `useSystemFont` to apply it. Resetting the switch keeps the family for later. `useBundledEmojiFont` controls emoji separately.

Set `theme` for the account or this device in the explorer. While **Match system theme** is on, Chatrix remembers that choice and follows the desktop. Turn matching off to see the saved palette. Reset `use_system_theme` to follow the desktop again.

Drag the room list divider to resize it. Double-click to collapse the list and click the divider to reopen it. With the divider focused, use Left and Right to resize, Enter to collapse or restore the list, Home to collapse it and End to make it as wide as the layout allows.

At 768 px or narrower the list collapses automatically. Click the grip or choose a space to reopen it. A width you chose in a wide window scales to the space beside the rail, within your layout's limits. Resizing or collapsing the list here is temporary. Widening the window restores your previous width and collapse choice.

The settings explorer lets you reset `RoomList.panelSize` and `RoomList.isPanelCollapsed` separately on this device. Enter `null` for the width to follow `layout.json` again. The shipped layout uses 372 pixels and allows 200 to 372.

In the IRC layout, drag the divider between sender names and message text. Each room remembers its width on this device. Double-click to use the device default. In the settings explorer, set `ircDisplayNameWidth` to 20 through 600 pixels for this device or a single room. Enter `null` to remove that override. The built-in width is 80 pixels.

**Preferences > Set timezone** changes the clocks and date dividers on this device. To share the zone with people who can read your Matrix profile, turn on **Publish timezone on public profile**. Turning it off removes the public timezone and keeps your local clock.

The timeline labels recent days as Today, Yesterday or a weekday. Set `UIFeature.timelineEnableRelativeDates` to `false` under `setting_defaults` in `config.json` to show full dates instead. The settings explorer shows deployment flags as read-only.

In the settings explorer, use an IANA name such as `"Pacific/Honolulu"` for `userTimezone`. Reset `userTimezonePublish` on the publishing device to withdraw the public zone. Resetting that switch on a device that never published leaves the profile alone.

Choose **Application language** on the sign-in screen or in **Preferences**. Changing it restarts Chatrix on this device. Polish currently covers sign-in, settings navigation, common room controls and timeline dates. Untranslated labels use English. The language setting is independent of spell check. In `config.json`, `setting_defaults.language` accepts `en` or `pl`. Set `disable_login_language_selector` to `true` to hide the selector before sign-in.

On Linux, **Preferences > Enable spell check** checks room and thread drafts using installed Enchant dictionaries. Choose one or more **Spell check languages** for this device. Right-click an underlined word, or put the caret in it and press Shift+F10, to choose a correction. Corrections support Undo and Redo. **Restore default spell check** enables checking with the system language, falling back to an installed dictionary. Restart after installing dictionaries.

Choose **Add to dictionary** in the correction menu to accept a word on this device. This keeps the draft as written. **Preferences > Personal dictionary** lets you remove learned words. Resetting spellcheck preferences keeps the personal dictionary.

Right-click a room or thread draft, or press Shift+F10, for Undo, Redo, Cut, Copy, Paste, Paste and Match Style, and Select all. These actions use that composer's selection and edit history. Escape closes the menu and returns to typing.

With Markdown enabled, **Text formatting** offers Bold and Italic in both composers. Ctrl+B and Ctrl+I, or Cmd+B and Cmd+I on macOS, toggle the same styles on selected text or the word at the caret. Formatting the current word keeps the caret in place. Undo restores the selected paragraphs and their mention tokens in one step.

Selecting text also opens a formatting bar above the selection. It follows the input when you resize the window. Escape closes it without changing the draft; the Text formatting menu remains available when no text is selected.

The room composer grows with multiline drafts, up to eight lines or 220 px of text. Longer drafts scroll inside the editor. Sending restores the compact height. The default JSON layout sizes the composer by its content, so personal composer mods can use the same behavior.

The same menu offers **Strike-through** and **Code**. Ctrl+E or Cmd+E toggles code formatting. A selection with line breaks becomes a code block; inline code uses enough backticks to preserve any backticks in the text.

**Insert link**, or Ctrl+Shift+L and Cmd+Shift+L, turns selected text into a link and puts the caret in its address. Select a complete link and use the action again to keep just its label.

**Quote** prefixes every selected line with `> ` and separates the quote from surrounding text. Undo restores the original lines and mention tokens together.

Click **Settings** at the bottom of the spaces rail to change the theme without leaving your draft. Choose **All settings** there to open the full settings window.

On Linux, press Alt or F10 to open the application menu. Use the arrow keys to choose a command or Escape to return to the draft. **Preferences > Window** can keep the menu bar visible and change whether quitting asks for confirmation.

The settings explorer lists the window switches under **Platform**. `Electron.alwaysShowMenuBar` defaults to off. `Electron.warnBeforeExit`, `Electron.showTrayIcon` and `Electron.enableHardwareAcceleration` default to on. Use `null` to reset one switch. These preferences stay on this desktop across sign-out.

On Linux, **Preferences > Window > Open when you log in** can start Chatrix in a visible or minimised window. Choose **No** to remove its desktop autostart entry.

The settings explorer uses Element's `Electron.autoLaunch` key for this desktop preference. Enter `"enabled"`, `"minimised"` or `"disabled"`. Resetting it with `null` removes the startup entry.

On Linux desktops with a status notifier, closing the chat keeps Chatrix in the tray. Click the icon to return to the same conversation. You can turn this off in **Preferences > Window**. Without a tray host, closing the window exits Chatrix.

To try software rendering on Linux, turn off **Enable hardware acceleration** and restart. Preferences shows the active renderer and driver. If no software renderer can display the window, Chatrix uses a working hardware adapter.

To offer a color palette, put an Element `custom_themes` list in `config.json` under `setting_defaults`. Set `default_theme` to `custom-` followed by its name. Chatrix reads hex colors for the rail, room list, timeline, text and controls, including Compound color tokens. A palette can refer to another hex token it defines. Web stylesheets and downloadable theme fonts are unsupported.

In the settings explorer, `custom_themes` replaces the palette list for your account or just this device. Use `[]` to hide inherited palettes or `null` to restore them. The selected theme is saved separately. `RoomList.backgroundImage` stores a Matrix media URL for compatibility. Element 1.12.25 leaves the room list background plain.

Distributors can set `update_feed_url` in `config.json` to a GitHub-compatible latest-release endpoint. Chatrix checks after sign-in and hourly while signed in. Accounts created on this device get their first automatic check after 24 hours. **View release** opens the newer version's release page in the system browser. **Dismiss** hides that version on this device until 08:00 tomorrow. **Help & About > Check for updates** clears the deferral and checks immediately.

To show a notice above the chat, set `user_notice` in `config.json` with a `title` and a plain-text `description`. Readers can open links in the description. Set `show_once` to `true` to remember acknowledgement of that title on this device. Otherwise the notice reappears after restart.

Click your avatar at the top of the spaces rail and choose **All settings** to open the built-in account screen. The shortcut is Ctrl+, on Linux and Windows or Cmd+, on macOS. To pair a signed-in device, choose **Find my other devices**, select the device, and accept the request there. If a new device is missing, let it finish its first sync and choose **Find my other devices** again. Compare the emoji or numbers on both screens before confirming. **Enable recovery** creates a recovery key; keep a private copy. A fresh device can use **Recover keys** without a second device online. Sign-out revokes this device's session and removes its local store.

Under **My profile**, edit **Display name** and press Enter or choose **Save name**. **Cancel name change** restores the saved name. To use a different name in one room, send `/roomnick` followed by the name in that room.

**My profile > Change password** is available when the homeserver allows it. Changing your password keeps your other sessions signed in. `scripts/test-synapse --account` checks rejected passwords, a fresh sign-in and both existing device sessions.

From a verified device, open **Sessions** and choose **Show: All > Unverified**. Choose **Verify** beside the device you recognise. Accept the request there and compare the emoji or numbers on both screens. **Back to sessions** refreshes the same filter. Devices without encryption keys appear under Unverified but cannot accept a request.

On a new device, choose **Sessions > Verify session** under Current session. Pick a device that has already signed in and completed verification. If you don't have that device to hand, choose **Open Encryption** and enter your recovery key.

In **Sessions**, open **Show** to filter the other devices. Use the arrow keys to browse, Enter to apply the filter or Escape to keep the current one. Tick individual devices or **Select all shown**. The toolbar shows the count. Choose **Remove** to review those names and IDs before confirming, or **Cancel** to return to the filter.

To sign out everywhere else, choose **Current session > Options > Remove all other sessions**. The Options menu beside **Other sessions** also shows the full count. Both include devices outside the filter. Review the names and IDs before confirming. Devices that sign in after you open the review stay signed in. If your account provider manages sessions, choose **Device details > Manage session**.

You can also choose **Pair by QR** for another signed-in session. Accept the request there. Choose **Show verification QR code** on one device and **Scan verification image** on the other, then select an image of the displayed code. Confirm on the displaying device after the scan. This verifies an existing session; it does not sign in a new one.

Open **Sessions > Link new device > Show QR code**. If the button is disabled, the message below it explains why. If this device lacks your cross-signing keys, set up or restore encryption first.

On the signed-out device, choose **Scan a login QR image** and select an image of the displayed code. Review the homeserver. Switch back to the original device, type the two digits shown on the new device and press Enter. Choose **Open account provider** to review and approve the login. The new device imports the encryption keys before saving the session.

If the digits don't match, that scan ends. On the new device, choose **Cancel QR sign-in** if it's still waiting. On the original device, press Tab from the error message to **Show new QR code**, then press Enter. Scan the new image and use the digits shown for that scan. To stop instead, choose **Cancel QR sign-in** on the original device too.

**My profile > Deactivate account** permanently closes the account and signs out every device. Message erasure is a separate choice. If your homeserver delegates account management, **Manage account** opens the provider instead.

Use **My profile > Email addresses** to add a verified address or remove one. On the sign-in screen, **Forgot password?** sends a reset email through your homeserver. Other sessions stay signed in unless you select and confirm their sign-out.

Under **My profile > Phone numbers**, enter your two-letter country code and national number. If your homeserver supports SMS verification, enter the code to add the number to your account. You can remove it from the same screen.

**Account settings > Encryption** shows the session fingerprint, whether a backup exists on the homeserver, and whether this device is backing up its keys. During recovery setup or rotation, copy the new key somewhere private, then enter it to confirm. Cancelling keeps the current key. **Delete key storage** asks before deleting the server backup and recovery secrets. Room keys already on this device remain available.

On homeservers that support MSC3814, setting up recovery also creates an offline device to receive room keys while you're signed out of chat. Recovering with your key collects those messages. Changing the key asks for the current key first. Confirming **Delete key storage** also removes the offline device.

If you can't recover your account's encryption keys, **Encryption > Reset cryptographic identity** replaces the keys your contacts use to verify you. Continuing removes the old backup and offline device. Keep the window open to finish any authentication your homeserver requests. Then set up recovery and verify your other sessions again.

Under **Encryption**, turn on **Never send encrypted messages to unverified devices** to restrict which devices receive keys for your new messages. **Apply and restart** reopens the same session and room with your draft. Other sending devices keep their own setting.

In an encrypted room, **Room settings > Security & Privacy** lets you change the recipients for that room on this device. Choose **Verified devices only**, **Allow unverified devices** or **Use device setting**. The next send uses your choice.

The settings explorer calls this choice `blacklistUnverifiedDevices`. Set it to `null` to remove the override at one scope. If the deployment sets `UIFeature.advancedEncryption` to `false`, unverified devices can receive new messages. Chatrix keeps both saved choices for when the deployment enables the controls again.

If a warning offers **Create a public room instead** or **Create a private room instead**, enter a name and an optional topic for the new room. Press Enter to create it or Escape to discard the form. The original room keeps its topic, access rules and encryption settings.

**Public and listed** requires a room address. With `feature_ask_to_join` enabled and a compatible homeserver, **Ask to join** lets you choose whether to list the room without giving it an address. People still need approval to join. The directory box starts checked if the form opened on Public. Switching back to Private or Ask to join restores your encryption choice unless the server sets it.

Choose **Show advanced** to block people on other homeservers from joining the new room, even by invitation. This choice is permanent. **Hide advanced** keeps your selection. In `config.json`, setting `default_federate` to `false` checks the box by default. Setting `UIFeature.advancedSettings` to `false` under `setting_defaults` hides the control and keeps the deployment default.

**Room settings > Notifications** lets you mute a room, notify only for mentions and keywords, notify for all messages, or inherit your account rules. In **Account settings > Notifications**, you can silence the whole account or enable desktop alerts on this device. Turn off **Message preview** to keep the message text out of desktop notifications. Clicking an alert opens the room.

**Audible notifications** controls sound independently of desktop banners. Chatrix plays a short tone when the matching Matrix push rule requests sound. The current room stays quiet while you are viewing it.

**Notifications for this device** mutes both banners and sounds for this session. Reset `deviceNotificationsEnabled` to `null` in the settings explorer to allow delivery again using your existing banner and sound choices.

To silence another device, open **Sessions > Device details > Push notifications**. For a device with a registered push gateway, the switch controls that registration if the homeserver supports remote changes. Otherwise, a Chatrix desktop session uses its own banner and sound setting. If a device changes its registration, choose **Refresh sessions** before trying again.

**Labs > New notification settings** groups the individual rules into three levels: all messages, direct messages plus mentions and keywords, or mentions and keywords only. If existing rules disagree, Chatrix asks before combining them. Enabling the beta on one device leaves other devices' settings screens alone. Changes to push rules apply to the account.

To use a different sound for a room, open **Room settings > Notifications > Notification sound**, browse for an audio file and choose **Save sound**. This setting follows your Matrix account. **Reset** removes the room override.

In **Developer tools > Settings explorer**, `notificationSound` accepts the uploaded sound's `name`, `type`, `size` and `url` as a JSON object. Set it on your account to reuse the sound across rooms. Set a room to `false` for the standard tone or `null` to use the account choice.

To move room keys between devices using a file, choose **Export room keys** on the Encryption page. Enter a file passphrase twice and choose a destination. On the other device, choose **Import room keys**, enter that passphrase and select the file. These files use the Matrix Megolm export format. `scripts/test-synapse --keys` tests both native file dialogs and decrypts an older message on a fresh device. On Linux the test's termfilechooser fallback uses YAD to open files and KDialog to save them.

Click the paperclip, drop a file onto the chat, or paste an image or copied file into the composer. In a narrow chat, choose **… > Attach a file**. Add a caption and send, or choose **Remove** to discard the attachment. Image attachments show a preview. The SDK encrypts both the file and its message in encrypted rooms.

**Room Options > Manage rooms and invitations** opens the room directory from any space. You can join by ID or alias, request to join, leave rooms and forget rooms you've left.

The plus button below the spaces opens **Create space**. Deployments can set `UIFeature.allowCreatingPublicSpaces` to `false` in `config.json` under `setting_defaults` to offer only private spaces. Removing the key restores public creation.

`UIFeature.allowCreatingPublicRooms` controls the public choice in room creation separately. When it is `false`, the directory and the alternative creation form in room settings start on Private and omit Public. Ask to join has its own switch. Existing rooms keep their access rules.

Click an image in a room or thread to open the viewer. Use the wheel to zoom around the pointer and drag to pan. Rotate left or right to turn the picture. **Download image** or Ctrl+S (Cmd+S on macOS) saves the original, regardless of rotation. Escape returns to chat.

Right-click a timeline message to reply, start a thread, react or copy its link. You can edit your own text and remove or pin messages your role permits. **Room info > Pinned messages** shows the room's pins, including messages outside the current timeline. A pending message can be cancelled; a failed send can be retried.

Open a pinned photo at full size or seek through a voice message or audio attachment without leaving the conversation. Select a filename to save the original. Closing the pin list keeps audio playing.

Select **(edited)** beside a message or thread reply to see its earlier versions. The newest edit appears first. **Earlier edits** loads another page. To withdraw one edit, hover over it or use Tab, choose **Remove** and confirm. Escape cancels the confirmation or closes the history.

With developer mode on, **View source** in the history opens a read-only copy of that version, including the original if you select it. For encrypted messages you can compare the decrypted text with the encrypted event. Close returns to the selected version.

Select message text and right-click to copy it. If the selection is within one message, **Quote** inserts it at the cursor in the room or thread draft. You can edit the quote before sending.

In an open thread, hover over a message and choose **Reply** to answer that message. Your room and thread drafts stay in their composers. Right-click a reply to copy its link, share it, inspect its source or forward it to another room. You can edit your own text and remove messages your role permits. The source viewer shows the reply's event ID and thread root ID.

Choose **Forward** on a message, thread reply or pin to preview the copy. Search for a room or person, then use Up and Down to choose a chat. Enter or **Send** queues a copy and keeps the dialog open for other destinations. Clicking the room name opens that chat without sending. Escape returns to the original conversation.

Tab into a message's action bar. Left and Right cycle through its buttons. Home and End go to the first and last actions. Press Enter to choose one or Tab to leave the bar.

In **View source**, **Edit source** opens the event type and JSON content for an editable message or state event. Sending a message edit creates a replacement event; the original event ID stays in its relation. Changing room state requires permission for the chosen state event type.

Choose **Share** from the message menu to copy its link or scan a QR code. Clear **Link to selected message** to share the room instead. Press Escape or click outside the dialog to return to the same place in the conversation.

In **Room info**, choose **Copy link** to copy the room link or use the **Share room** icon beside it for the QR code and sharing options. Select **Link to most recent message** to share the latest event instead.

**Room info > Export chat** saves the current timeline, the last N messages, or the room history from the beginning. Choose HTML, plain text or JSON. The file contains readable copies of messages this device can decrypt. Unsent drafts stay in the composer. Stopping an export leaves the destination untouched.

Select **Include attachments** to save a ZIP with the transcript and media files. The total attachment limit defaults to 8 MiB. The transcript keeps messages for skipped files, and the export screen shows how many files were skipped.

To fix export options for a deployment, set `force_chat_export_parameters` in `config.json`. For example, `{"format":"PlainText","range":"LastNMessages","numberOfMessages":100,"includeAttachments":false}` fixes those four choices. Omitted fields remain editable. Other formats are `Html` and `Json`; other ranges are `Timeline` and `Beginning`. `sizeMb` sets the attachment limit in MiB.

**Room info > Report room** sends your reason to your homeserver administrator. You can stay in the room. Selecting **Leave room** asks for confirmation after the report is sent. Deployments can add instructions to the report form with `report_event.admin_message_md` in `config.json`.

Choose **View source** on a sent message to inspect or copy its Matrix event. For an encrypted message, you can compare the decrypted JSON with the original encrypted event. For an edit, the viewer shows the replacement event and its ID.

In the room directory, open **Network** to choose a directory on your homeserver, or enter another homeserver's name and choose **Add directory server**. Your saved servers follow your account. Each device remembers which server you last browsed.

To replace your saved directories, enter a JSON list of server names in `room_directory_servers` in the settings explorer. Chatrix checks new directories through your homeserver before saving. Reset with `null` to keep only your homeserver and the directories your deployment provides.

The directory hides rooms with `nsfw` in the name or topic by default. Change **Preferences > Room directory > Show NSFW content** for your account or just this device. **Use account directory filter** clears the local choice and updates the open list.

Hover over a message or focus its sender and press Tab to reach the message actions. Choose **Options** or right-click for the full menu.

Choose **Reply in thread** to start typing in the side panel. Your room draft stays in the main composer. If your layout has no side panel, the reply editor opens below the timeline.

**Room info > Threads** shows the newest reply at the bottom of the list. Choose **Show: All threads > My threads** to see conversations you started or replied to. Reading a thread doesn't add it to **My threads**.

**Threads** in the spaces rail shows rooms with thread notifications. To include quiet unread replies, turn off **Only show notifications in the thread activity centre** in account notification settings.

Choose **… > Attach a file to thread** to reply there with a file or picture. Wider threads show the paperclip beside Emoji. The room composer keeps its own attachment and caption. Ctrl+Shift+U, or Cmd+Shift+U on macOS, opens the picker for the composer you're typing in.

Type `:sunflower` in a room or thread and press Tab to insert 🌻. Use the arrow keys to choose another match or Escape to keep the shortcode. Under **Preferences > Composer**, you can turn off emoji suggestions or change whether a mention at the start of a message adds a colon.

The smiley button beside the room or thread composer opens the emoji picker. Browse a category or search by name, shortcode, emoticon or emoji. Select a result to insert it at the cursor. The same categories are available under **React** on a message. Frequently used emoji follow your account between Chatrix and Element.

In the settings explorer, `recent_emoji` accepts up to 100 distinct entries, newest first. For example, `[{"emoji":"🍒","total":8}]` records eight uses of cherries. The picker uses the higher count when an older client saved the same emoji. Reset with `null` to keep only the older history.

Turn on **Automatically replace plain text Emoji** to replace faces like `:-)` when you type a space or send the message. It works in rooms and threads and follows your account.

Open **Room info > Files** to browse attachments from the room and its threads. New files appear even while you're reading older messages. Click a picture to enlarge it, play audio, voice messages or video, or select a timestamp to jump to the message or thread reply. Select the filename to save the decrypted original. You can also right-click the timeline message and choose **Download**.

In a joined room, drag the slider below a voice message or audio attachment. With the playback button focused, Left and Right move five seconds and Space plays or pauses. Seeking before Play or while paused stays silent. If you're listening, playback continues from the new position.

The timeline, thread, pin list and Files share the same player. Opening another room stops playback. Chatrix remembers your place in each voice message on this device, even after restart. Listening to the end clears the saved position.

Choose **Play video** to watch a video attachment. This opens mpv, which must be installed on your `PATH`. Press Space to pause or resume, use the arrow keys to seek, and press Q to close. Switching rooms closes the player.

**Preferences > Images and videos > Autoplay videos** plays visible video attachments without sound inside the timeline. It starts off. You can override the account choice on this device. Inline playback requires FFmpeg.

With FFmpeg and ffprobe installed, selecting a video shows its first frame beside the caption. Chatrix sends that preview with the video. In encrypted rooms, the SDK encrypts both.

Open the **…** menu in the room or thread composer and choose **Voice message**, then **Start recording** to use your microphone. Stop and listen to the recording. **Use recording** attaches it to the composer, where you can send or remove it. Cancel discards the recording.

Choose **… > Location pin** to enter latitude and longitude with an optional description. **Post pin** sends the location to the room or thread. **Open map** opens those coordinates in OpenStreetMap.

On Linux, choose **… > Current location**, then **Locate me** to request a position from the desktop location portal. Review the coordinates and destination before choosing **Post location**. Cancel discards the position. This shares a single location.

In **Preferences > Moderation and safety**, choose whether to show other people's media everywhere, only in private rooms, or nowhere. Your own pictures stay visible. **Room settings > General** lets you override that choice for a single room. Both choices follow your account.

Under **Room settings > Timeline visibility**, choose **Show**, **Hide** or **Inherit** for removed messages, joins and leaves, and changes to a member's name or picture. These choices apply to your account in that room. If your role can change the room defaults, choose **Edit shared room defaults** to change what members see when they have no preference of their own.

Click the small pictures beside or below a message to see who read it and when. Select a reader to open their profile. The list updates as people read newer messages. Press Escape to close it.

**Timeline visibility** controls **Read receipts** for your account or just this room on this device. **Preferences > Device timeline overrides** takes priority across all rooms on this device. Inherit restores the next level. Receipt visibility cannot be set for other members and does not change whether you send public receipts.

To keep your own reading position private, turn off **Preferences > Send public receipts** for your account or just this device. **Use account receipt sharing** removes the device override. Homeservers without private receipts only support public delivery.

Choose **Edit overrides for this room on this device** to keep a choice local. **Preferences > Device timeline overrides** applies to all rooms on this device and takes priority over room-specific choices. **Inherit** removes only the choice at the level you are editing.

To see experimental switches in **Labs**, enable **Developer mode** or set `"show_labs_settings": true` in `config.json`. Turn on **New ways to ignore people** to add **Ignored users** before **Help & About**. The tab stays available when you turn Developer mode off. A deployment can set `features.feature_mjolnir` to `true` or `false` to lock that choice.

In **Ignored users**, add Matrix user or server patterns to your personal list, or subscribe to someone else's list by room ID or alias. Following a shared list joins its room; unsubscribing leaves it. Click **Reveal message** to show one matching message on this device.

The globe beside a room name means anyone can join. In encrypted rooms, a clock means new members can see history and a person icon means anyone can see history. Hover over an icon to read its label.

In a two-person direct chat, a dot on the other person's picture shows their presence. Green means online, grey means away, a bar means busy and an outline means offline. To hide these indicators for a homeserver, set `"enable_presence_by_hs_url": {"https://matrix.example.org": false}` in `config.json` using its base URL.

In a direct chat, a green shield means the contact and their sessions are verified. A red warning appears if a verified contact changes identity or has an untrusted session. These icons describe who you verified. Check the composer for whether messages are encrypted.

Choose **Search** in the room header to find text in loaded messages, including decrypted messages while offline. **Search earlier messages** loads another page of history. Select a result to read it in the timeline without losing your draft.

From the search field, press Down for the first match or Up for the last. Use the arrows to read surrounding messages, Home and End to reach either end of the list, and Enter to open the focused message. Up from the first row returns to the search field.

Choose **Search all rooms**, type a phrase and press Enter to search the homeserver and this device. The list includes encrypted messages that this device has indexed. Each match shows its room and the events on either side when available. Joins, departures and profile changes follow that room's timeline settings. Choose a message or notice to open it in the conversation.

Choose **On this device** before submitting to search decrypted messages across rooms without contacting the homeserver. By default this index lasts for the session. **Security & Privacy > Enable encrypted index** saves it on this device and indexes older history. You can then restart Chatrix offline and search messages from other rooms. **Remove encrypted index** deletes the index and its key after confirmation. Your messages, drafts and room keys stay on the device.

To turn off local indexing altogether, set `enableEventIndexing` to `false` in the settings explorer and choose **Apply and restart**. This deletes any saved index and its key. You can still search loaded messages in the current room. **Search all rooms** now uses only the homeserver. Reset the setting with `null` or choose **Security & Privacy > Enable local message search** to index incoming messages in memory again.

Open **Manage message search** to see which room is being indexed, how many messages are searchable and how much disk space the index uses. History downloads wait three seconds between pages by default. Saving a different interval applies it to the running download on this device.

With the encrypted index enabled, you can also edit `crawlerSleepTime` in the settings explorer, even offline. Enter a whole number of milliseconds or `null` to restore 3000 ms. The downloader waits at least 100 ms between pages.

Choose **… > Create poll** in a room or **… > Create thread poll** in a thread to post a question with up to 20 answers. In a room, thread or pinned message, click an answer or focus it and press Enter to vote. Choose another answer to change your vote. For polls that allow multiple answers, click the question in the room or thread, select your answers and choose **Submit vote**.

Open polls show the tally after you vote. Hidden polls show your choice but keep the tally private until the author or a moderator chooses **End poll** in the message menu. A trophy marks each winning answer.

When **Bridge information** is enabled in Labs or by your deployment, open **Room settings > Bridges** to see the channels connected to a room. Select the manager or creator to open their profile. Any signed-in member can view this information.

Right-click a room in the list and choose **Room settings > Polls** to see its active and past polls. You can vote there without switching chats. **View poll in timeline** highlights the question while voting is open and the final results where the poll ended. Ctrl-click or Cmd-click opens the Matrix link and leaves settings open.

Click a Matrix ID such as `@bob:example.org` in a message to open the profile. A room alias such as `#garden:example.org` opens the room or previews it before you join. Drag across a link to select its text.

You can also paste a `matrix:` URI or `https://matrix.to/` link into the room directory and press Enter. Event links show the message in its room.

You can also launch `chatrix 'matrix:u/alice:example.org'`. On Unix, a second launch opens the link in the window using the same data directory. On Linux, put `chatrix` on your `PATH` and install its Matrix URI handler with:

```sh
desktop-file-install --dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications" defaults/org.chatrix.Chatrix.desktop
xdg-mime default org.chatrix.Chatrix.desktop x-scheme-handler/matrix
```

Choose **Create a space** in the rail to create a private or public space. Its room list includes joined rooms in nested spaces. Expand the space in the rail and select a subspace to narrow the list without leaving the open chat.

Open the arrow beside the space name above the room list. **Space home** lists direct children in order. Space admins can add joined rooms, mark them as suggested, set a sort order, or unlink them. Removing a link keeps the room and its members. **Preferences** controls whether the list includes DMs with space members. **Invite** opens a share link for public spaces or an invitation form for private spaces where you can invite people.

## Change the UI

Follow the [room-list mod walkthrough](docs/mods.md) to replace a panel while chatting. Shipped and personal mods import the same `chatrix` API. The host renders native GPUI elements and keeps the selected room, sync, and send queue alive across a mod reload.

The default config directory is `$XDG_CONFIG_HOME/chatrix` or `~/.config/chatrix`. Device data lives separately under `$XDG_DATA_HOME/chatrix` or `~/.local/share/chatrix`. To try a separate profile, set **both** `CHATRIX_CONFIG_DIR` and `CHATRIX_DATA_DIR`.

## Verify

```sh
cargo test --locked -p chatrix
# With English and Polish dictionaries installed:
cargo test --locked -p chatrix spelling::tests -- --ignored
scripts/test-synapse
scripts/test-synapse --windows
scripts/test-synapse --interop
```

The first command runs local tests. The other commands provision disposable Synapse instances with Docker and Python 3. The window test drives two Linux GPUI clients on private X displays; it also needs Xvfb, Openbox, xdotool, ImageMagick, and English Tesseract data. The interoperability test needs Node 22+ and npm to run a separate `matrix-js-sdk` verification peer.

`scripts/test-synapse --reference` captures Element Desktop 1.12.25 and Chatrix against the same rooms. It needs the window test dependencies, Element Desktop, Noto Sans and Python Playwright. Set `PLAYWRIGHT_PYTHON` to the interpreter with Playwright installed and `CHATRIX_TEST_ARTIFACTS` to the directory for screenshots. Both clients use a disposable profile, a private display and a 1120 × 740 dark window at 1× scale.

`scripts/test-synapse --widget-permissions` compares widget approval and interaction in both clients. It checks where the page, a list inside it and the chat move when you turn the wheel. It uses the reference dependencies, xclip and pgrep. The Chatrix X11 checks use a loopback widget and save `inline-*.png` in the artifacts directory. Use `--widgets` for shared layouts and `--layout` for resizing Chat beside a widget.

`scripts/test-synapse --effects` compares effect mentions with Element Desktop and checks the receiving account's notifications and decrypted message source. It needs the `--reference` dependencies, Dunst and xclip.

`scripts/test-synapse --draft-send-races` pauses the permission check for `@room` after Send or Confirm Edit. A personal header changes the selection in the room and thread while the request waits. The test checks the drafts across restart and reads the events and recipient's notifications from Synapse.

`scripts/test-synapse --first-send-recovery` holds the first send in a new DM and group while a personal header submits a second message and starts another draft. It checks recovery order, selected `@room` offsets, a failed local write, restart and explicit retry in the same room.

Use `scripts/test-synapse --visual` for side-by-side screenshots of Home, the DM and the encrypted workshop in light and dark themes, at 1120 × 740 and 640 × 740. Each `pair-*.png` shows Element on the left and Chatrix on the right.

Use `scripts/test-synapse --room-rows` to compare long unread names and previews with the list at its default width, at minimum width and reopened at 640 × 740. The journey captures both themes and both layout densities. Each pair shows the same row at rest, under the pointer or with keyboard focus.

`scripts/test-synapse --settings-explorer` changes account and personal-room visibility through both clients' explorers. It checks inheritance, preserved account data and the deployment lock on stickers. It uses the same Element and Playwright dependencies as the reference captures.

`scripts/test-synapse --attachments` drives the native file picker, sends an image with a caption, and checks its color on the recipient's screen. The test starts a private D-Bus session with a GTK file chooser portal, or `xdg-desktop-portal-termfilechooser` and YAD on distributions where the GTK portal lacks a file chooser.

`scripts/test-synapse --guest` checks public previews, including GIF frames, video, audio and downloads. It records the sound after voice seeks and checks Synapse for writes by guest and signed-in listeners. `--guest-session` tests the backend with valid and stale requests. Set `CHATRIX_TEST_ARTIFACTS` to an empty directory to keep the screenshots and downloads. Run file-picker journeys one at a time when the termfilechooser portal uses a shared `/tmp/termfilechooser.portal` file.

`scripts/test-synapse --element-media` exchanges two images between Chatrix and Element Desktop in the encrypted workshop. It uses the file chooser and Playwright dependencies above. The test checks the received pixel colors and saves `chatrix-received-indigo.png` and `element-received-ochre.png` in `CHATRIX_TEST_ARTIFACTS`.

`scripts/test-synapse --element-messages` edits a message in Element, checks the update in Chatrix, and sends a thread reply from Chatrix. It checks the reply and its original message in Element's thread panel, then forwards the reply to a DM and checks the copy in Element. Use **Forward** in the message menu to choose a destination without leaving the original room.

In **Account > Appearance**, theme, font and message layout apply to this device. Timeline image size follows the Matrix account. The settings explorer lets you override `Images.size` on one device or set `layout` for the whole account. Enter `null` to remove one override. **Use account image size** restores the synced choice without changing it.

**Account > Sidebar** controls whether Home includes rooms in spaces and whether the rail shows a separate group for rooms outside spaces. Home includes DMs. The outside group excludes them. Set `{"features":{"feature_video_rooms":true}}` in `config.json` beside `layout.json` and restart to offer a third group for joined call rooms. `scripts/test-synapse --element-sidebar` checks all four controls against Element Desktop and verifies that saving them preserves other account settings.

See [todo.md](todo.md) for the implementation checklist and [the Herdr source record](licenses/herdr/ORIGIN.md) for the pinned runtime and license notices.

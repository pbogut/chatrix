# Chatrix roadmap

First milestone: sign in, open an encrypted room, exchange messages with another client, then swap the room-list mod without losing your place.

## Open a modded window

- [ ] Pin a Herdr revision and bring over `crates/herdr-shell`, its matching GPUI dependencies, and the layout and mod loading code. Record the revision and retain the applicable license notices. Check that Chatrix builds and opens without Ghostty or a running `herdr-core`.
- [ ] Load a shipped room-list mod in a GPUI window from a JSON layout. Use sample rooms until sync is available. Give Chatrix its own config directory.
- [ ] Support personal copies of layouts and mods. Select a different mod by name in the layout and hot-reload it on save. Try a syntax error, fix it, and verify the last working panel stays usable. Check that updating shipped files preserves the personal copy.

## Read and send in one encrypted room

- [ ] Connect `matrix-sdk` and `matrix-sdk-ui`. Add an app-owned sign-in screen, persist the SDK session and crypto store, and confirm a restart restores the same device.
- [ ] Expose room summaries, the selected room ID, and a room-selection action through a typed `chatrix` JS module. Replace the sample rooms with live data. Selecting a room in either the shipped or a personal room list should open the same timeline.
- [ ] Build the timeline mod. Subscribe to the selected room, apply incremental changes, and page back without jumping to the bottom. Release the old subscription when switching rooms or reloading the mod.
- [ ] Build a separate composer mod for plain-text messages. Show pending sends and failures in the timeline, and reconcile a pending message with its server event so it appears once.
- [ ] Add device verification with an existing Matrix client. Confirm that a message received before its key arrives updates in place after decryption.
- [ ] Run the milestone with two clients in an encrypted room: send and receive in both directions, hot-swap the room list, then restart Chatrix. Check the selected room, personal layout, and restored session.

## Complete the default client

- [ ] Add the spaces rail and room header mods. Selecting a space filters the room list; an all-rooms view keeps DMs and rooms outside spaces reachable.
- [ ] Add the optional members mod on the right. Show membership changes for the open room and let the user hide the panel in the layout.
- [ ] Add app-owned settings, new-device pairing, key recovery, and sign-out. Test pairing a fresh device and recovering access when no other device is available.
- [ ] Write a mod-author walkthrough using the room-list replacement. Ship the JS API declarations with the app and document which data and actions each mod can access.

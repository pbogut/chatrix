"""Use real homeserver rejection to exercise unsent messages in both timelines."""
from urllib.parse import quote
from threading import Event
from room_loading_journey import matrix_proxy
import json
import os
import shutil
import subprocess


def run(alice, bob, api, until, server, cleanup):
    pending, release = Event(), Event()
    refuse_levels = Event()
    redacting, release_redaction = Event(), Event()
    typing, redactions = [], []
    def intercept(path, body):
        if refuse_levels.is_set() and not body and path.rstrip("/").endswith("/state/m.room.power_levels"):
            return 403, {"errcode": "M_FORBIDDEN", "error": "Lookup refused"}
        if "/typing/" in path:
            typing.append(json.loads(body)["typing"])
        if "/send/m.reaction/" in path or "/send/m.room.message/" in path:
            pending.set()
            assert release.wait(30)
        if "/redact/" in path:
            redactions.append(path)
            redacting.set()
            assert release_redaction.wait(30)
    url = matrix_proxy(server, cleanup, intercept)
    cleanup.callback(release.set)
    cleanup.callback(release_redaction.set)
    bob.login(server=url)
    failed_label = "Home: failed sends. Open failed room"
    def failed(expected):
        until("failed-send rail indicator " + ("visible" if expected else "cleared"),
              lambda: (failed_label in json.loads(bob.accessible_controls())) == expected)
        def room_indicator():
            label = next((name for name in json.loads(bob.accessible_controls())
                          if name == "Arboretum" or name.startswith("Arboretum,")), None)
            if not label or ("failed sends" in label) != expected:
                return False
            x, y, w, h = bob.button_bounds(label, 68, 440)
            red = bob.color_area((255,91,101), f"60x{h}+{x+w-70}+{y}")
            return red > 100 if expected else red == 0
        until("failed-send state on the room row", room_indicator)
        if expected:
            x, y, w, h = bob.button_bounds(failed_label)
            assert (w, h) == (20, 20)
            until("red failed-send indicator", lambda: bob.color_area((213,25,40), f"{w}x{h}+{x}+{y}") > 120)
    room = api(alice, "createRoom", "POST", {"name":"Arboretum", "preset":"public_chat"})["room_id"]
    path = "rooms/" + quote(room, safe="") + "/"
    bob.send("/j " + room + " chatrix.test")
    until("Bob joined Arboretum", lambda: bob.selected() == room)
    thread = api(alice, path + "send/m.room.message/root", "PUT", {"msgtype":"m.text", "body":"Mulberry"})["event_id"]
    reply = api(alice, path + "send/m.room.message/reply", "PUT", {
        "msgtype":"m.text", "body":"Orchard", "m.relates_to":{"rel_type":"m.thread", "event_id":thread,
        "is_falling_back":True, "m.in_reply_to":{"event_id":thread}},
    })["event_id"]
    bob.press_button("Room info")
    bob.click("Threads", left=800)
    bob.click("Mulberry", left=800)
    bob.see("Orchard", left=800)
    original = api(alice, path + "state/m.room.power_levels")
    restricted = {**original, "events":{**original.get("events", {}), "m.room.message":100}}

    def send_permission(allow):
        api(alice, path + "state/m.room.power_levels", "PUT", original if allow else restricted)

    notice = "You do not have permission to post to this room"
    def read_only():
        for left, right in ((440, 800), (800, 1120)):
            bounds = until("read-only composer", lambda:
                bob.accessible_controls("--status-bounds", notice, str(left), str(right)).strip())
            assert json.loads(bounds)[3] == 60, bounds
        assert {"Send", "Send message", "Attach a file", "Attach a file to thread",
                "Choose room emoji", "Choose thread emoji", "More message options",
                "More thread reply options"}.isdisjoint(json.loads(bob.accessible_controls()))

    def menu(word, left, right, action, press=True):
        row = bob.see(word, left=left, right=right)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + int(row["width"]) // 2,
                int(row["top"]) + int(row["height"]) // 2, "click", 3)
        try:
            if press:
                bob.press_button(action)
            else:
                bob.button_bounds(action)
        except AssertionError:
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/queue-menu.png")
            print(word, row, bob.accessible_controls(), flush=True)
            raise

    def message_events(word):
        return [e for e in api(alice, path + "messages?dir=b&limit=60")["chunk"]
                if e["type"] == "m.room.message" and e["content"].get("body") == word]

    def messages(word):
        return [e["content"] for e in message_events(word)]

    def event(event_id):
        return api(alice, path + "event/" + quote(event_id, safe=""))

    def delivered(word):
        matches = message_events(word)
        if not matches:
            return None
        message, = matches
        return message["event_id"]

    def status(label, left, right):
        bounds = until(label, lambda: bob.accessible_controls(
            "--status-bounds", label, str(left), str(right or 1120)).strip())
        x, y, w, h = json.loads(bounds)
        assert (w, h) == (24, 24), bounds
        if label == "Failed to send":
            until("red send failure", lambda: bob.color_area((255, 91, 101), f"{w}x{h}+{x}+{y}") > 60)

    def failed_action(word, left, right, action):
        bob.xdo("mousemove", "--window", bob.window, 1, 1)
        row = bob.see(word, left=left, right=right)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4)
        buttons = {name:bob.button_bounds(name, left, right or 1120) for name in ("Retry", "Delete")}
        x, y, w, h = buttons[action]
        assert (w, h) == (28, 28) and buttons["Retry"][0] + 36 == buttons["Delete"][0], buttons
        assert "Options" not in json.loads(bob.accessible_controls())
        bob.xdo("mousemove", "--window", bob.window, x + 14, y + 14, "click", 1)

    def blocked_leave():
        bob.press_button("Open room settings")
        bob.button_bounds("Room addresses")
        bob.xdo("mousemove", "--window", bob.window, 560, 580, "click", "--repeat", 14, 5)
        bob.press_button("Leave room")
        bob.press_button("Confirm leave")
        until("leave refused without waiting for delivery", lambda: any(
            "Unsent messages in Arboretum" in text for text in json.loads(bob.accessible_controls("--status"))), 5)
        assert room in api(bob, "joined_rooms")["joined_rooms"]
        bob.press_button("Cancel")
        bob.press_button("Back to chat")
        assert bob.selected() == room

    for in_thread in (True, False):
        left, right = (800, None) if in_thread else (440, 800)
        retry, discard = ("Dogwood", "Privet") if in_thread else ("Chestnut", "Sumac")
        for word in (discard, retry):
            # Start from a writable composer, then revoke the role between
            # local queue acceptance and delivery to the real homeserver.
            pending.clear()
            release.clear()
            bob.type_message(word, left=left, right=right)
            bob.xdo("key", "Return")
            assert pending.wait(15)
            status("Sending your message…", left, right)
            if word == "Dogwood":
                blocked_leave()
            send_permission(False)
            if word == "Dogwood":
                read_only()
            release.set()
            bob.see("Failed", left=left, right=right)
            read_only()
            status("Failed to send", left, right)
            failed(True)
            assert not messages(word)
            if word == "Dogwood":
                blocked_leave()
                bob.open_directory()
                bob.press_button("Leave room")
                bob.press_button("Confirm leave room")
                bob.see("Unsent", left=70, right=438)
                bob.press_button("Back to rooms")
                assert room in api(bob, "joined_rooms")["joined_rooms"]
                print("PASS: General blocked leave with Dogwood held, synced the posting ban before release, "
                      "and blocked leave again after rejection. Direct leave also kept Bob joined.", flush=True)
            if word == "Privet":
                bob.press_button("Filter by Unreads")
                bob.button_bounds("Arboretum, failed sends", 68, 440)
                bob.press_button("Filter by Unreads")
            if word == "Chestnut":
                bob.room_notification_menu("Arboretum", "Arboretum")
                bob.press_button("Mute room")
                until("mute saved", lambda: "Back to room menu" not in bob.accessible_controls())
                bob.button_bounds("Arboretum, failed sends, muted", 68, 440)
                menu("Arboretum", 70, 438, "Favourite Arboretum")
                bob.press_button("Collapse Favourites")
                collapsed = until("failed send on collapsed section", lambda: next((label for label in
                    json.loads(bob.accessible_controls()) if label.startswith("Expand Favourites, failed sends")), None))
                x, y, w, h = bob.button_bounds(collapsed)
                assert bob.color_area((255,91,101), f"60x{h}+{x+w-60}+{y}") > 100
                bob.press_button(collapsed)
                menu("Arboretum", 70, 438, "Unfavourite Arboretum")
                until("favourites collapsed back to a flat list", lambda: "Collapse Favourites" not in bob.accessible_controls())
                personal = bob.config / "mods/queue-spaces"
                shutil.copytree(bob.config / "shipped/mods/spaces", personal)
                main = personal / "main.js"
                main.write_text(main.read_text().replace('"Account menu"', '"Queue account menu"'))
                layout = bob.config / "layout.json"
                layout.write_text(layout.read_text().replace('"mod":"spaces"', '"mod":"queue-spaces"'))
                bob.button_bounds("Queue account menu")
                failed(True)
                bob.xdo("key", "alt+F4")
                assert bob.app.wait(timeout=15) == 0
                bob.start()
                bob.see("Chestnut", left=left, right=right)
                read_only()
                failed(True)
                bob.all_rooms()
                bob.click("Encrypted", left=70, right=438)
                until("left the failed room", lambda: bob.selected() != room)
                bob.press_button(failed_label)
                until("badge returned to the failed room", lambda: bob.selected() == room)
                bob.see("Chestnut", left=left, right=right)
                assert not messages(word)
            if word == discard:
                if in_thread:
                    menu(word, left, right, "Cancel send")
                    bob.press_button("Keep pending message")
                    bob.see(word, left=left)
                failed_action(word, left, right, "Delete")
                until("cancelled local echo removed", lambda: not any(
                    w["text"] == word for w in bob.words() if int(w["left"]) >= left))
                assert "Failed to send" not in json.loads(bob.accessible_controls("--status"))
                send_permission(True)
            else:
                send_permission(True)
                failed_action(word, left, right, "Retry")
                sent = until("retried message delivered", lambda: messages(word))
                assert len(sent) == 1
                status("Your message was sent", left, right)
                if in_thread:
                    assert sent[0]["m.relates_to"]["event_id"] == thread and sent[0]["m.relates_to"]["rel_type"] == "m.thread"
                else:
                    assert "m.relates_to" not in sent[0]
            assert not messages(discard)
            failed(False)
            if word == "Chestnut":
                bob.button_bounds("Arboretum, muted", 68, 440)
                print("PASS: failed sends appeared in Unreads and on the collapsed section. Retry cleared the room's red indicator and kept its mute.", flush=True)
        print(f"PASS: the homeserver rejected both sends. Toolbar Delete removed {discard}; Retry delivered {retry} once in its original {'thread' if in_thread else 'room'}.", flush=True)

    reaction_limit = {**original, "events":{**original.get("events", {}), "m.reaction":100}}
    # Paste in one edit so permission can't change between queued keystrokes.
    bob.type_message("", left=440, right=800)
    subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"RoomQueueDraft", env=bob.env, check=True)
    typing.clear()
    bob.xdo("key", "ctrl+v")
    until("typing notice for the unsent draft", lambda: typing and typing[-1])
    send_permission(False)
    until("posting restriction cancelled typing", lambda: not typing[-1])
    read_only()
    send_permission(True)
    bob.see("RoomQueueDraft", left=440, right=800)
    assert not typing[-1], typing
    print("PASS: losing permission cancelled the active typing notice. Restoring the unsent draft did not announce new typing.", flush=True)
    # Keep the draft on one line beside the unencrypted-room indicator so
    # the same word is visible before and after the permission change.
    bob.type_message("Willow", left=800)
    bob.see("Willow", left=800)
    menu("Mulberry", 440, 800, "Reply")
    bob.button_bounds("Confirm Reply", 440, 800)
    bob.xdo("type", "RoomAnswer")
    bob.see("RoomAnswer", left=440, right=800)
    menu("Orchard", 800, None, "Reply")
    bob.button_bounds("Confirm Reply", 800, 1120)
    bob.xdo("type", "ThreadAnswer")
    bob.see("ThreadAnswer", left=800)
    send_permission(False)
    read_only()
    assert "Confirm Reply" not in json.loads(bob.accessible_controls())
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/posting-restricted.png")
    send_permission(True)
    for left, right, text in [(440, 800, "RoomAnswer"), (800, 1120, "ThreadAnswer")]:
        bob.button_bounds("Confirm Reply", left, right)
        bob.see(text, left=left, right=right)
        assert not messages(text)
    bob.press_button("Cancel thread Reply")
    x, y, w, h = bob.button_bounds("Close", 440, 800)
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    bob.see("RoomQueueDraft", left=440, right=800)
    bob.see("Willow", left=800)
    assert not messages("RoomQueueDraft") and not messages("Willow")
    print("PASS: both composers showed 60 px notices and both open replies lost Confirm. Restoring permission recovered both replies and both unsent drafts.", flush=True)
    def reacted(target):
        events = api(alice, path + "messages?dir=b&limit=60")["chunk"]
        return [e for e in events if e["type"] == "m.reaction"
                and e["content"]["m.relates_to"] == {"rel_type":"m.annotation", "event_id":target, "key":"👍"}]

    def failed_lookup(action, target):
        pending.clear()
        refuse_levels.set()
        try:
            bob.press_button(action)
            bob.see("Lookup", left=800)
            assert not pending.is_set() and not reacted(target)
        finally:
            refuse_levels.clear()

    for word, target, left, right in [("Orchard", reply, 800, None), ("Mulberry", thread, 440, 800)]:
        # Revoke permission after Bob's local permission check, before Synapse receives the send.
        pending.clear()
        release.clear()
        menu(word, left, right, "React")
        if target == reply:
            failed_lookup("React with thumbs up", target)
        bob.press_button("React with thumbs up")
        assert pending.wait(15)
        api(alice, path + "state/m.room.power_levels", "PUT", reaction_limit)
        release.set()
        until("reaction picker closed", lambda: "React with thumbs up" not in bob.accessible_controls())
        # Wait for the rejected echo before measuring the message again.
        failed(True)
        menu(word, left, right, "Resend 1 reaction(s)", press=False)
        assert not reacted(target)
        pending.clear()
        bob.press_button("Resend 1 reaction(s)")
        bob.see("cannot", left=left, right=right)
        assert not pending.is_set() and not reacted(target)
        api(alice, path + "state/m.room.power_levels", "PUT", original)
        if target == reply:
            bob.button_bounds("React", 800, 1120)
            failed_lookup("Resend 1 reaction(s)", target)
            print("PASS: A failed permission lookup blocked both Add and Resend despite cached permission.", flush=True)
        bob.press_button("Resend 1 reaction(s)")
        until("peer received the reaction on " + word, lambda: len(reacted(target)) == 1)
        failed(False)
    assert len(reacted(reply)) == len(reacted(thread)) == 1
    bob.see("RoomQueueDraft", left=440, right=800)
    bob.see("Willow", left=800)
    print("PASS: Resend sent no PUT while revoked. After restoration the peer received one thumbs up on Orchard and one on Mulberry. Both drafts survived.", flush=True)
    print("PASS: failed room and thread sends lit the rail even in a muted room. A personal rail and restart retained the error. The badge reopened the failed room; cancel and successful retry cleared it, including rejected reactions.", flush=True)

    # Hold the message after upload. The thread should already have a local
    # echo, and a retry must use its caption even after Bob resumes typing.
    picture = bob.data.parent / "Chestnut.png"
    subprocess.run(["magick", "-size", "64x64", "xc:#a16639", str(picture)], check=True)
    bob.drop_file(picture, thread=True)
    pending.clear()
    release.clear()
    bob.press_button("Send")
    assert pending.wait(15)
    status("Sending your message…", 800, 1120)
    bob.type_message("", left=800)
    subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"Birch", env=bob.env, check=True)
    bob.xdo("key", "ctrl+v")
    bob.see("Birch", left=800)
    send_permission(False)
    release.set()
    status("Failed to send", 800, 1120)
    read_only()
    assert not messages("Willow")
    send_permission(True)
    bob.see("Birch", left=800)
    failed_action("Willow", 800, 1120, "Retry")
    until("retried thread image", lambda: messages("Willow"))
    status("Your message was sent", 800, 1120)
    bob.see("RoomQueueDraft", left=440, right=800)
    bob.see("Birch", left=800)
    image, = messages("Willow")
    assert image["msgtype"] == "m.image" and image["filename"] == picture.name
    assert image["m.relates_to"]["rel_type"] == "m.thread" and image["m.relates_to"]["event_id"] == thread
    print("PASS: Retry delivered Chestnut.png once under Mulberry with its Willow caption. Birch and RoomQueueDraft stayed in their composers.", flush=True)

    pending.clear()
    release.clear()
    menu("Dogwood", 800, None, "React")
    bob.press_button("React with thumbs up")
    assert pending.wait(15)
    api(alice, path + "state/m.room.power_levels", "PUT", reaction_limit)
    release.set()
    failed(True)
    bob.press_button("Open room settings")
    bob.button_bounds("Room addresses")
    bob.xdo("mousemove", "--window", bob.window, 560, 580, "click", "--repeat", 14, 5)
    bob.press_button("Leave room")
    bob.press_button("Confirm leave")
    bob.press_button("Delete failed send")
    bob.press_button("Confirm delete failed send")
    until("discard completed", lambda: "Confirm delete failed send" not in json.loads(bob.accessible_controls()))
    before = set(api(bob, "joined_rooms")["joined_rooms"])
    assert room in before
    bob.press_button("Cancel")
    bob.press_button("Back to chat")
    api(alice, path + "state/m.room.power_levels", "PUT", original)
    failed(False)
    dogwood = delivered("Dogwood")
    assert dogwood and not reacted(dogwood)

    # The personal rail can retry from the same device while General is
    # open. Permission restoration triggers the retry only after review.
    pending.clear()
    release.clear()
    bob.type_message("", left=440, right=800)
    bob.xdo("key", "ctrl+a", "type", "Linden")
    bob.xdo("key", "Return")
    assert pending.wait(15)
    send_permission(False)
    release.set()
    read_only()
    failed(True)
    status("Failed to send", 440, 800)
    assert not delivered("Linden")
    rail = bob.config / "mods/queue-spaces/main.js"
    rail.write_text("""
        import { timelineLength, timelineItem, selectedRoomCanSendMessages, retryMessage } from "chatrix";
    """ + rail.read_text().replace("render(cx) {", """
        render(cx) {
          if (!this.retrying && !selectedRoomCanSendMessages()) {
            for (let i = 0; i < timelineLength(); i++) {
              const row = timelineItem(i);
              if (row?.body !== "Linden" || !row.status.startsWith("Failed:")) continue;
              this.retrying = true;
              const room = selectedRoom();
              cx.spawn(async cx => {
                for (let attempt = 0; attempt < 300; attempt++) {
                  if (selectedRoomCanSendMessages()) return retryMessage(room, row.id);
                  await cx.sleep(100);
                }
              });
              break;
            }
          }
    """).replace('"Queue account menu"', 'this.retrying ? "Linden retry ready" : "Queue account menu"'))
    bob.button_bounds("Linden retry ready")
    bob.press_button("Open room settings")
    bob.button_bounds("Room addresses")
    bob.xdo("mousemove", "--window", bob.window, 560, 580, "click", "--repeat", 14, 5)
    bob.press_button("Leave room")
    bob.press_button("Confirm leave")
    bob.press_button("Delete failed send")
    bob.button_bounds("Confirm delete failed send")
    pending.clear()
    release.clear()
    send_permission(True)
    assert pending.wait(15)
    bob.press_button("Confirm delete failed send")
    until("stale deletion rejected while retry is in flight", lambda: any(
        "failed send changed" in text for text in json.loads(bob.accessible_controls("--status"))), 5)
    assert "Confirm delete failed send" not in json.loads(bob.accessible_controls())
    assert set(api(bob, "joined_rooms")["joined_rooms"]) == before
    release.set()
    linden = until("Linden delivered once", lambda: delivered("Linden"))
    bob.press_button("Cancel")
    bob.press_button("Back to chat")
    failed(False)
    assert not redacting.is_set() and event(linden)["content"]["body"] == "Linden"
    print(f"PASS: stale deletion refused during retry. Synapse delivered Linden {linden} once and Bob stayed joined.", flush=True)

    # Cancellation can race a successful send. Leaving must wait for the
    # resulting server redaction even after the local echo has disappeared.
    pending.clear()
    release.clear()
    bob.type_message("", left=800)
    bob.xdo("key", "ctrl+a", "type", "Hazel")
    bob.xdo("key", "Return")
    assert pending.wait(15)
    def cancel_thread_send(word):
        menu(word, 800, None, "Cancel send")
        bob.press_button("Confirm cancel send")
        until("cancelled " + word, lambda: not any(
            w["text"] == word for w in bob.words() if int(w["left"]) >= 800))

    cancel_thread_send("Hazel")
    bob.type_message("Rowan", left=800)
    bob.xdo("key", "Return")
    bob.see("Rowan", left=800)
    status("Sending your message…", 800, 1120)
    release.set()
    assert redacting.wait(15)
    hazel = delivered("Hazel")
    assert hazel and not delivered("Rowan")
    # The redaction took priority over Rowan. Remove Rowan locally so only
    # the redaction can block the next leave attempt.
    cancel_thread_send("Rowan")
    blocked_leave()
    release_redaction.set()
    until("Hazel redacted", lambda: event(hazel).get("unsigned", {}).get("redacted_because"))
    original_event = event(hazel)
    assert original_event["content"] == {}
    cause = event(original_event["unsigned"]["redacted_because"]["event_id"])
    assert cause["type"] == "m.room.redaction"
    assert cause.get("redacts", cause["content"].get("redacts")) == hazel
    assert delivered("Linden") == linden and event(linden)["content"]["body"] == "Linden"
    assert "redacted_because" not in event(linden).get("unsigned", {})
    assert not reacted(dogwood) and not delivered("Rowan") and len(redactions) == 1
    print(f"PASS: Synapse redaction {cause['event_id']} targeted Hazel {hazel} ahead of Rowan. Linden remained intact.", flush=True)

    bob.press_button("Open room settings")
    bob.button_bounds("Room addresses")
    bob.xdo("mousemove", "--window", bob.window, 560, 580, "click", "--repeat", 14, 5)
    bob.press_button("Leave room")
    bob.press_button("Confirm leave")
    until("leave after resolving the queue", lambda: set(api(bob, "joined_rooms")["joined_rooms"]) == before - {room})
    print("PASS: deleting a failed reaction needed separate confirmation. Bob stayed joined until Confirm leave.", flush=True)

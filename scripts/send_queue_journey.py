"""Use real homeserver rejection to exercise unsent messages in both timelines."""
from urllib.parse import quote
import json
import shutil


def run(alice, bob, api, until):
    failed_label = "Home: failed sends. Open failed room"
    def failed(expected):
        until("failed-send rail indicator " + ("visible" if expected else "cleared"),
              lambda: (failed_label in json.loads(bob.accessible_controls())) == expected)
        if expected:
            x, y, w, h = bob.button_bounds(failed_label)
            until("red failed-send indicator", lambda: bob.color_area((255,91,101), f"{w}x{h}+{x}+{y}") > 50)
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

    def menu(word, left, right, action):
        row = bob.see(word, left=left, right=right)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        bob.press_button(action)

    def messages(word):
        return [e["content"] for e in api(alice, path + "messages?dir=b&limit=30")["chunk"]
                if e["content"].get("body") == word]

    for in_thread in (True, False):
        left, right = (800, None) if in_thread else (440, 800)
        retry, discard = ("Dogwood", "Privet") if in_thread else ("Chestnut", "Sumac")
        for word in (discard, retry):
            send_permission(False)
            bob.type_message(word, left=left, right=right)
            bob.xdo("key", "Return")
            bob.see("Failed", left=left, right=right)
            failed(True)
            assert not messages(word)
            if word == "Chestnut":
                bob.room_notification_menu("Arboretum", "Arboretum")
                bob.press_button("Mute")
                until("mute saved", lambda: "Back to room menu" not in bob.accessible_controls())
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
                failed(True)
                bob.press_button("All")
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
                menu(word, left, right, "Cancel send" if in_thread else "Cancel")
                bob.press_button("Confirm cancel send" if in_thread else "Confirm Cancel")
                until("cancelled local echo removed", lambda: not any(
                    w["text"] == word for w in bob.words() if int(w["left"]) >= left))
            else:
                send_permission(True)
                menu(word, left, right, "Retry")
                sent = until("retried message delivered", lambda: messages(word))
                assert len(sent) == 1
                if in_thread:
                    assert sent[0]["m.relates_to"]["event_id"] == thread and sent[0]["m.relates_to"]["rel_type"] == "m.thread"
                else:
                    assert "m.relates_to" not in sent[0]
            assert not messages(discard)
            failed(False)
        print(f"PASS: the homeserver rejected both sends. Cancel removed {discard}; Retry delivered {retry} once in its original {'thread' if in_thread else 'room'}.", flush=True)

    reaction_limit = {**original, "events":{**original.get("events", {}), "m.reaction":100}}
    bob.type_message("RoomQueueDraft", left=440, right=800)
    bob.type_message("ThreadQueueDraft", left=800)
    def reacted(target):
        events = api(alice, path + "messages?dir=b&limit=60")["chunk"]
        return [e for e in events if e["type"] == "m.reaction"
                and e["content"]["m.relates_to"] == {"rel_type":"m.annotation", "event_id":target, "key":"👍"}]
    for word, target, left, right in [("Orchard", reply, 800, None), ("Mulberry", thread, 440, 800)]:
        # A rejected request blocks later sends in this room until retried.
        api(alice, path + "state/m.room.power_levels", "PUT", reaction_limit)
        menu(word, left, right, "React")
        bob.press_button("React with thumbs up")
        until("reaction picker closed", lambda: "React with thumbs up" not in bob.accessible_controls())
        row = bob.see(word, left=left, right=right)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        until("reaction parked on " + word, lambda: "Resend 1 reaction(s)" in bob.accessible_controls())
        failed(True)
        assert not reacted(target)
        api(alice, path + "state/m.room.power_levels", "PUT", original)
        bob.press_button("Resend 1 reaction(s)")
        until("peer received the reaction on " + word, lambda: len(reacted(target)) == 1)
        failed(False)
    assert len(reacted(reply)) == len(reacted(thread)) == 1
    bob.see("RoomQueueDraft", left=440, right=800)
    bob.see("ThreadQueueDraft", left=800)
    print("PASS: the peer received one thumbs up on Orchard and one on Mulberry after retrying each rejected reaction in its own menu. Both drafts survived.", flush=True)
    print("PASS: failed room and thread sends lit the rail even in a muted room. A personal rail and restart retained the error. The badge reopened the failed room; cancel and successful retry cleared it, including rejected reactions.", flush=True)

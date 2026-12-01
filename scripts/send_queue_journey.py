"""Use real homeserver rejection to exercise unsent messages in both timelines."""
from urllib.parse import quote


def run(alice, bob, api, until):
    room = api(alice, "createRoom", "POST", {"name":"Arboretum", "preset":"public_chat"})["room_id"]
    path = "rooms/" + quote(room, safe="") + "/"
    bob.send("/j " + room + " chatrix.test")
    until("Bob joined Arboretum", lambda: bob.selected() == room)
    thread = api(alice, path + "send/m.room.message/root", "PUT", {"msgtype":"m.text", "body":"Mulberry"})["event_id"]
    api(alice, path + "send/m.room.message/reply", "PUT", {
        "msgtype":"m.text", "body":"Orchard", "m.relates_to":{"rel_type":"m.thread", "event_id":thread,
        "is_falling_back":True, "m.in_reply_to":{"event_id":thread}},
    })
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
            bob.type_message(word, left=left)
            bob.xdo("key", "Return")
            bob.see("Failed", left=left, right=right)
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
        print(f"PASS: the homeserver rejected both sends. Cancel removed {discard}; Retry delivered {retry} once in its original {'thread' if in_thread else 'room'}.", flush=True)

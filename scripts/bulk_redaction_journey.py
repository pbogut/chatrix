import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, until, server, room):
    base = server + "/_matrix/client/v3/rooms/" + quote(room, safe="")
    token = alice.session()["session"]["access_token"]
    user = bob.session()["session"]["user_id"]
    preserve = "Preserve system messages"

    def api(path, body=None):
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        with urlopen(Request(base + path, headers=headers, method="GET" if body is None else "PUT",
                             data=None if body is None else json.dumps(body).encode())) as response:
            return json.load(response)

    def events(sender, kind):
        return [e for e in api("/messages?dir=b&limit=100")["chunk"]
                if e["sender"] == sender and e["type"] == kind and "redacted_because" not in e.get("unsigned", {})]

    def checked(app):
        return app.accessible_controls("--checked", preserve).strip()

    def snapshot(app, name):
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/" + name + ".png")

    def review(app):
        app.click_room_action("Remove messages")
        try:
            until("preserve state by default", lambda: checked(app) == "true", 8)
            until("checkbox and label share a line", lambda:
                  (b := json.loads(app.accessible_controls("--checkbox-bounds", preserve) or "null"))
                  and 18 <= b[3] <= 30 and 64 <= b[1] < 710, 5)
        except AssertionError:
            snapshot(app, "missing-review")
            print(app.accessible_controls("--status"), flush=True)
            raise

    alice.send("Rosemary")
    bob.see("Rosemary", left=440)
    bob.open_member("alice")
    assert "Remove messages" not in json.loads(bob.accessible_controls())
    powers = "/state/m.room.power_levels/"
    initial = api(powers)
    api(powers, {**initial, "users": {**initial.get("users", {}), user: 50}})
    review(bob)
    bob.button_bounds("Remove 1 message")
    api(powers, initial)
    until("demotion closed the review", lambda: not checked(bob) and "Remove messages" not in json.loads(bob.accessible_controls()))
    bob.press_button("Back to People")
    assert len(events("@alice:chatrix.test", "m.room.encrypted")) == 1
    print("PASS: demotion closed the removal review without redacting the owner's message.", flush=True)

    from session_record_journey import account_data
    api(powers, {**initial, "users": {**initial.get("users", {}), user: 50}})
    bob.open_member("alice")
    bob.focus_button("Remove messages")
    bob.xdo("key", "ctrl+slash")
    bob.see("shortcuts")
    api(powers, initial)
    session = bob.session()["session"]
    settings = account_data(server, session, "im.vector.web.settings")
    account_data(server, session, "im.vector.web.settings", {**settings, "MessageComposerInput.ctrlEnterToSend": True})
    until("synced after demotion", lambda: "New line: Enter" in json.loads(bob.accessible_controls("--text")))
    account_data(server, session, "im.vector.web.settings", settings)
    until("Bob restored Enter to send", lambda: "New line: Shift+Enter" in json.loads(bob.accessible_controls("--text")))
    bob.xdo("key", "Escape")
    bob.button_bounds("Back to People")
    assert "Remove messages" not in json.loads(bob.accessible_controls())
    bob.xdo("key", "Escape")
    bob.button_bounds("View member profile: alice")
    print("PASS: losing Remove messages behind Keyboard restored Alice's profile. Escape returned to People.", flush=True)

    for word in ("Camellia", "Honeysuckle"):
        bob.send(word)
        alice.see(word, left=440)
    alice.open_member("bob")
    review(alice)
    alice.button_bounds("Remove 2 messages")
    until("checkbox focused", lambda: preserve in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "space")
    alice.button_bounds("Remove 3 messages")
    alice.xdo("key", "Escape")
    until("returned to Remove messages", lambda: "Remove messages" in json.loads(alice.accessible_controls("--focused")))
    assert len(events(user, "m.room.encrypted")) == 2 and len(events(user, "m.room.member")) == 1
    review(alice)
    bob.send("Lavender")
    alice.see("Lavender", left=440)
    snapshot(alice, "preserve")
    alice.click_room_action("Remove 2 messages")
    until("reviewed messages removed", lambda: "Messages removed: 2" in json.loads(alice.accessible_controls("--status")))
    assert len(events(user, "m.room.encrypted")) == 1 and len(events(user, "m.room.member")) == 1
    bob.see("Lavender", left=440)
    print("PASS: Escape kept both messages and the join. Confirmation removed only the reviewed pair, preserving the join and a later encrypted message.", flush=True)

    alice.xdo("key", "Escape")
    review(alice)
    alice.button_bounds("Remove 1 message")
    alice.xdo("windowsize", "--sync", alice.window, 640, 740)
    until("narrow review", lambda: 320 <= alice.button_bounds("Remove 1 message")[0] < 640)
    x, y, w, h = json.loads(alice.accessible_controls("--checkbox-bounds", preserve))
    assert 320 <= x and x+w <= 640 and 64 <= y and y+h < 740
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    x, y, w, h = alice.button_bounds("Remove 2 messages")
    assert 320 <= x and x+w <= 640 and 64 <= y and y+h < 740
    snapshot(alice, "include-state")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    until("join and remaining message removed", lambda: not events(user, "m.room.encrypted") and not events(user, "m.room.member"))
    until("completion", lambda: "Messages removed: 2" in json.loads(alice.accessible_controls("--status")))
    alice.xdo("key", "Escape")
    until("review closed", lambda: "Remove messages" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
    until("wide profile", lambda: alice.button_bounds("Remove messages")[0] > 800)
    alice.xdo("key", "Return")
    try:
        until("empty history", lambda: f"No recent messages by {user} found" in json.loads(alice.accessible_controls("--status")), 8)
    except AssertionError:
        snapshot(alice, "unexpected-review")
        print(alice.accessible_controls(), alice.accessible_controls("--status"), flush=True)
        raise
    assert len(events("@alice:chatrix.test", "m.room.encrypted")) == 1
    snapshot(alice, "empty")
    print("PASS: unchecking Preserve system messages removed Bob's remaining message and join. Reopening found no recent messages. Alice's message survived.", flush=True)

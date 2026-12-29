"""Review an explicit version and additional room creator from the composer."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, server, request, state, until):
    def command(app, text):
        app.type_message(text)
        app.press_button("Send message")

    def no_replacement(room):
        events = request("rooms/" + quote(room, safe="") + "/state")
        return not any(e["type"] == "m.room.tombstone" for e in events)

    alice.type_message("Guelder")
    alice.all_rooms()
    bob.all_rooms()
    bob_id = bob.session()["session"]["user_id"]
    original = request("createRoom", {"name":"Myrtle", "room_version":"11", "invite":[bob_id],
                       "power_level_content_override":{"events":{"m.room.tombstone":50}}})["room_id"]
    join = Request(server + "/_matrix/client/v3/join/" + quote(original, safe=""), b"{}", headers={
        "Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"})
    with urlopen(join) as response:
        assert json.load(response)["room_id"] == original
    for app in (bob, alice):
        app.press_button("Myrtle")
        until("Myrtle selected", lambda: app.selected() == original)
    command(bob, "/upgraderoom 12")
    bob.see("role", left=440)
    assert no_replacement(original)
    bob.type_message("", left=440)
    bob.xdo("key", "ctrl+a", "type", "OldDraft")
    bob.see("OldDraft", left=440)
    send = "rooms/" + quote(original, safe="") + "/send/m.room.message/"
    root = request(send + "root", {"msgtype":"m.text", "body":"Woodland"}, "PUT")["event_id"]
    request(send + "branch", {"msgtype":"m.text", "body":"Hawthorn", "m.relates_to":{
        "rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}}, "PUT")
    summary = until("Myrtle thread summary", lambda: next((label for label in json.loads(bob.accessible_controls())
                    if label.startswith("Open thread:") and "Hawthorn" in label), None))
    bob.press_button(summary)
    bob.type_message("OldThreadDraft", left=800)
    bob.see("OldThreadDraft", left=800)

    cmd = "/upgraderoom 12 " + bob_id
    command(alice, cmd)
    alice.see("creators")
    assert not json.loads(alice.accessible_controls("--tabs"))
    assert "Refresh information" not in json.loads(alice.accessible_controls())
    alice.press_button("Cancel")
    assert alice.selected() == original and no_replacement(original)

    command(alice, cmd)
    alice.press_button("Confirm upgrade to 12")
    alice.press_button("Open replacement")
    replacement = state(original, "m.room.tombstone")["replacement_room"]
    until("opened version 12 replacement", lambda: alice.selected() == replacement)
    create = state(replacement, "m.room.create")
    assert create["room_version"] == "12" and create["predecessor"]["room_id"] == original
    assert create["additional_creators"] == [bob_id]
    assert state(replacement, "m.room.member", bob_id)["membership"] == "invite"
    request("rooms/" + quote(replacement, safe="") + "/state/m.room.name", {"name":"Myrtle Garden"}, "PUT")
    alice.button_bounds("Myrtle Garden", 68, 440)
    bob.button_bounds("Myrtle", 68, 440)
    link = "The conversation continues here."
    notice = "This room has been replaced and is no longer active."
    def replaced():
        for left, right in ((440, 800), (800, 1120)):
            x, y, w, h = bob.button_bounds(link, left, right)
            assert x + w <= right and y + h <= 740, (x, y, w, h)
            assert bob.accessible_controls("--status-bounds", notice, str(left), str(right)).strip()
        assert {"Send message", "Send", "Attach a file", "Attach a file to thread",
                "More message options", "More thread reply options"}.isdisjoint(
            json.loads(bob.accessible_controls()))
    replaced()
    bob.see("upgraded", left=440, right=800)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-replaced.png")
    bob.focus_button(link)
    bob.xdo("key", "Return")
    until("joined the invited replacement", lambda: bob.selected() == replacement)
    assert state(replacement, "m.room.member", bob_id)["membership"] == "join"
    bob.type_message("NewDraft", left=440)
    bob.see("NewDraft", left=440)
    bob.button_bounds("Myrtle Garden", 68, 440)
    for app in (alice, bob):
        assert not app.accessible_controls("--bounds", "Myrtle", "68", "440").strip()
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Myrtle")
        app.button_bounds("Open Myrtle Garden")
        assert "Open Myrtle" not in json.loads(app.accessible_controls())
        app.xdo("key", "Escape")
        until("closed switcher", lambda: "Close room switcher" not in json.loads(app.accessible_controls()))
    print("PASS: the old room stayed listed before joining. Both members saw only Myrtle Garden in the room list and switcher after joining.", flush=True)
    bob.xdo("key", "alt+Left")
    until("back in Myrtle", lambda: bob.selected() == original)
    replaced()
    x, y, w, h = bob.button_bounds(link, 440, 800)
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    until("reopened the joined replacement", lambda: bob.selected() == replacement)
    bob.see("NewDraft", left=440)
    bob.see("live", left=440)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/replacement-opened.png")
    print("PASS: the upgrade replaced both editors with links. Enter joined the invitation. Back returned to the old thread and the room link reopened the replacement with its own draft.", flush=True)
    bob.xdo("key", "alt+Left")
    until("back at the replaced room", lambda: bob.selected() == original)
    replaced()
    bob.xdo("windowsize", "--sync", bob.window, 640, 740)
    x, y, w, h = bob.button_bounds(link, 320, 640)
    assert x + w <= 640 and y + h <= 740, (x, y, w, h)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/replacement-narrow.png")
    bob.xdo("windowsize", "--sync", bob.window, 1120, 740)
    replaced()
    def text_size(current, choice):
        bob.open_settings()
        bob.press_button("Appearance")
        bob.press_button(f"Text size: {current} px")
        bob.press_button(choice)
        bob.press_button("Back to chat")
        replaced()
    text_size(16, "36")
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/replacement-large.png")
    text_size(36, "16 (default)")
    path = "rooms/" + quote(original, safe="") + "/"
    event = next(e["event_id"] for e in request(path + "state") if e["type"] == "m.room.tombstone")
    request(path + "redact/" + quote(event, safe="") + "/remove-upgrade", {}, "PUT")
    until("redaction removed the upgrade links", lambda: link not in json.loads(bob.accessible_controls()))
    for left, right in ((440, 800), (800, 1120)):
        assert bob.accessible_controls("--status-bounds", notice, str(left), str(right)).strip()
    assert {"Send", "Send message"}.isdisjoint(json.loads(bob.accessible_controls()))
    bob.button_bounds("Myrtle", 68, 440)
    bob.button_bounds("Myrtle Garden", 68, 440)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/replacement-redacted.png")
    print("PASS: the links fit the narrow thread and 36 px text. Redacting the upgrade removed both links and kept the old conversation read-only.", flush=True)
    before = set(request("joined_rooms")["joined_rooms"])
    assert {original, replacement} <= before and alice.selected() == replacement
    alice.press_button("Open room settings")
    alice.button_bounds("Room addresses")
    alice.xdo("mousemove", "--window", alice.window, 560, 580, "click", "--repeat", 14, 5)
    alice.press_button("Leave room")
    alice.press_button("Confirm leave")
    until("only the chosen replacement left", lambda: set(request("joined_rooms")["joined_rooms"]) == before - {replacement})
    until("replacement removed after sync", lambda: "Myrtle Garden" not in json.loads(alice.accessible_controls())
          and "Myrtle" in json.loads(alice.accessible_controls()))
    print("PASS: leaving Myrtle Garden from General kept Alice joined to its version 11 predecessor.", flush=True)
    alice.press_button("Encrypted workshop")
    alice.see("Guelder", left=440)
    print("PASS: /upgraderoom denied a member and Cancel kept Myrtle at version 11. Confirm created a version 12 room with the reviewed additional creator, predecessor and invitation. The workshop kept its own draft.", flush=True)

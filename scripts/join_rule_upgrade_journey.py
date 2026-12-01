import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, server, request, state, until):
    original = request("createRoom", {"name":"Cloister", "room_version":"6"})["room_id"]
    alice.click("Cloister", left=70, right=438)
    until("opened version 6 room", lambda: alice.selected() == original and
          "Room info: Cloister" in json.loads(alice.accessible_controls()))
    alice.press_button("Open room settings")
    alice.press_button("Security & Privacy")
    alice.press_button("Ask to join (upgrade required)")
    alice.press_button("Cancel")
    old_state = request("rooms/" + quote(original, safe="") + "/state")
    assert not any(e["type"] == "m.room.tombstone" for e in old_state)

    def upgrade(rule, version, previous):
        alice.press_button(rule + " (upgrade required)")
        if rule == "Space members":
            alice.see("administrators")
        alice.press_button("Confirm upgrade to " + version)
        next_room = until("opened replacement for " + rule, lambda: alice.selected() if alice.selected() != previous else None)
        assert state(previous, "m.room.tombstone")["replacement_room"] == next_room
        assert state(next_room, "m.room.create")["room_version"] == version
        until("replacement access settings", lambda: rule in json.loads(alice.accessible_controls()))
        return next_room

    knocking = upgrade("Ask to join", "7", original)
    alice.press_button("Ask to join")
    until("new room permits knocks", lambda: state(knocking, "m.room.join_rules")["join_rule"] == "knock")
    def peer(path, body, method="POST"):
        headers = {"Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"}
        with urlopen(Request(server + "/_matrix/client/v3/" + path, json.dumps(body).encode(), headers, method=method)) as response:
            return json.load(response)
    parent = peer("createRoom", {"name":"Bay", "creation_content":{"type":"m.space"},
                                 "invite":["@alice:chatrix.test"]})["room_id"]
    peer("rooms/" + quote(parent, safe="") + "/state/m.space.child/" + quote(knocking, safe=""),
         {"via":["chatrix.test"]}, "PUT")
    request("join/" + quote(parent, safe=""), {})
    alice.press_button("Back to chat")
    alice.click("Bay", right=70)
    alice.see("Cloister", left=70, right=438)
    alice.press_button("Open room settings")
    alice.press_button("Security & Privacy")
    restricted = upgrade("Space members", "9", knocking)
    alice.press_button("Space members")
    alice.press_button("Lab")
    alice.press_button("Apply selection")
    def allowed():
        rule = state(restricted, "m.room.join_rules")
        return rule["join_rule"] == "restricted" and any(
            state(entry["room_id"], "m.room.name")["name"] == "Lab" for entry in rule["allow"])
    until("replacement admits space members", allowed)
    assert state(parent, "m.space.child", knocking)["via"] == ["chatrix.test"]
    print("PASS: cancellation kept the version 6 room. Upgrading from Security & Privacy opened the version 7 replacement for knocks, then the version 9 replacement for space membership.", flush=True)

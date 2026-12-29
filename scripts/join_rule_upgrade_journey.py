import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, server, request, state, until, proxy):
    charlie = "@charlie:chatrix.test"
    original = request("createRoom", {"name":"Cloister", "room_version":"6", "invite":[charlie]})["room_id"]
    alice.click("Cloister", left=70, right=438)
    until("opened version 6 room", lambda: alice.selected() == original and
          "Room info: Cloister" in json.loads(alice.accessible_controls()))
    alice.press_button("Open room settings")
    alice.press_button("Security & Privacy")
    alice.press_button("Ask to join (upgrade required)")
    alice.button_bounds("Cancel")
    assert not json.loads(alice.accessible_controls("--tabs"))
    assert "Refresh information" not in json.loads(alice.accessible_controls())
    alice.press_button("Invite members to the replacement: on")
    alice.press_button("Report a problem")
    alice.button_bounds("Download logs")
    alice.press_button("Back to upgrade")
    alice.button_bounds("Invite members to the replacement: off")
    alice.press_button("Cancel")
    alice.button_bounds("Ask to join (upgrade required)")
    assert [name for name, selected, *_ in json.loads(alice.accessible_controls("--tabs")) if selected] == ["Security & Privacy"]
    old_state = request("rooms/" + quote(original, safe="") + "/state")
    assert not any(e["type"] == "m.room.tombstone" for e in old_state)

    def upgrade(rule, version, previous):
        alice.press_button(rule + " (upgrade required)")
        alice.button_bounds("Invite members to the replacement: on")
        if rule == "Space members":
            alice.see("administrators")
        else:
            proxy.sync.clear()
            request("rooms/" + quote(original, safe="") + "/kick", {"user_id": charlie})
        alice.press_button("Confirm upgrade to " + version)
        if previous == original:
            until("upgrade submitted before sync", lambda: (original, version) in proxy.posts)
            proxy.sync.set()
        next_room = until("opened replacement for " + rule, lambda: alice.selected() if alice.selected() != previous else None)
        assert state(previous, "m.room.tombstone")["replacement_room"] == next_room
        assert state(next_room, "m.room.create")["room_version"] == version
        until("replacement access settings", lambda: rule in json.loads(alice.accessible_controls()))
        return next_room

    knocking = upgrade("Ask to join", "7", original)
    assert not any(e["type"] == "m.room.member" and e["state_key"] == charlie
                   for e in request("rooms/" + quote(knocking, safe="") + "/state"))
    print("PASS: the upgrade skipped Charlie's withdrawn invitation before sync.", flush=True)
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
    alice.press_checkbox("Lab")
    alice.press_button("Confirm")
    def allowed():
        rule = state(restricted, "m.room.join_rules")
        return rule["join_rule"] == "restricted" and any(
            state(entry["room_id"], "m.room.name")["name"] == "Lab" for entry in rule["allow"])
    until("replacement admits space members", allowed)
    assert state(parent, "m.space.child", knocking)["via"] == ["chatrix.test"]
    print("PASS: cancellation kept the version 6 room. Upgrading from Security & Privacy opened the version 7 replacement for knocks, then the version 9 replacement for space membership.", flush=True)

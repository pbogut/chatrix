import json
import os
import subprocess
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, server, room, lab, until):
    def api(device, path, body=None, method=None):
        headers = {"Authorization": "Bearer " + device.session()["session"]["access_token"],
                   "Content-Type": "application/json"}
        data = None if body is None else json.dumps(body).encode()
        with urlopen(Request(server + "/_matrix/client/v3/" + path, data, headers, method=method), timeout=10) as response:
            return json.load(response)

    def rooms(rid):
        return "rooms/" + quote(rid, safe="")

    state = rooms(room) + "/state"
    rules = state + "/m.room.join_rules/"

    def event():
        return next(e for e in api(alice, state) if e["type"] == "m.room.join_rules" and e["state_key"] == "")

    def restricted(*ids):
        return {"join_rule": "restricted", "allow": [{"type": "m.room_membership", "room_id": rid} for rid in ids]}

    def status(text, device=alice):
        until(text, lambda: text in json.loads(device.accessible_controls("--status")))

    def checked(name, value=True):
        until(f"{name} checked: {value}", lambda: alice.accessible_controls("--checked", name).strip() == json.dumps(value))

    def draft():
        alice.press_button("Back to chat")
        alice.see("Unsaved", left=440)
        assert alice.selected() == room

    def denied():
        try:
            api(bob, "join/" + quote(room, safe=""), {})
        except HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError("Bob joined without a qualifying space or an invitation")

    alice.press_button("Space members")
    checked("Lab")
    alice.press_button("Confirm")
    status("Who can join · restricted")
    saved = event()
    assert saved["content"] == restricted(lab)
    status("Lab", bob)
    assert "Manage spaces" not in json.loads(bob.accessible_controls())
    powers = state + "/m.room.power_levels/"
    levels = api(alice, powers)
    api(alice, powers, {**levels, "events": {**levels["events"], "m.room.join_rules": 0}}, "PUT")
    bob.press_button("Manage spaces")
    bob.press_checkbox("Lab")
    warning = "You're removing all authorised spaces. Access will default to invite only"
    status(warning, bob)
    api(alice, powers, levels, "PUT")
    status("Your role cannot change who can join.", bob)
    assert "Confirm" not in json.loads(bob.accessible_controls())
    bob.press_button("Cancel")
    status("Lab", bob)
    assert event()["event_id"] == saved["event_id"]
    api(bob, rooms(lab) + "/leave", {})
    api(bob, rooms(room) + "/leave", {})
    denied()
    api(bob, "join/" + quote(lab, safe=""), {})
    assert api(bob, "join/" + quote(room, safe=""), {})["room_id"] == room
    print("PASS: Lab was preselected. Revoking Bob's permission removed Confirm mid-edit. Synapse rejected him outside Lab and admitted him after joining it.", flush=True)

    def space(device, name):
        return api(device, "createRoom", {"name": name, "creation_content": {"type": "m.space"}})["room_id"]

    unknown = space(bob, "Private garden")
    orchard = space(alice, "Orchard")
    api(alice, rooms(orchard) + "/state/m.space.child/" + quote(lab, safe=""), {"via": ["chatrix.test"]}, "PUT")
    mint, pine, sage = [space(alice, name) for name in ("Mint", "Pine", "Sage")]
    empty = api(alice, rules, restricted(), "PUT")
    status("Who can join · invite")
    assert event()["event_id"] == empty["event_id"]
    alice.press_button("Space members")
    checked("Lab")
    alice.press_checkbox("Lab")
    status(warning)
    alice.press_button("Confirm")
    until("empty restricted rule changed to invite", lambda: event()["content"] == {"join_rule": "invite"})
    original = api(alice, rules, restricted(unknown), "PUT")
    status("Currently, one space has been authorised")
    alice.press_button("Manage spaces")
    checked(unknown)
    checked("Lab", False)
    first, second, third = [json.loads(alice.accessible_controls("--heading-bounds", title))[1] for title in (
        "Your spaces that contain this room", "Other spaces you are not member of", "Your spaces that do not contain this room")]
    assert all(first < alice.checkbox_bounds(name)[1] < second for name in ("Lab", "Orchard"))
    assert second < alice.checkbox_bounds(unknown)[1] < third
    assert all(third < alice.checkbox_bounds(name)[1] for name in ("Mint", "Pine", "Sage"))
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/manage-spaces.png")
    status("2 members · 1 room")
    status("1 member")
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        alice.xdo("type", " oRcH ")
        alice.check_focused_text(" oRcH ")
        checked("Orchard", False)
        assert not alice.accessible_controls("--checked", "Lab").strip()
        alice.press_checkbox("Orchard")
        alice.press_button("Clear search")
        alice.xdo("type", "!")
        checked(unknown)
        assert not alice.accessible_controls("--checked", "Orchard").strip()
        alice.press_checkbox(unknown)
        checked(unknown, False)
        assert warning not in json.loads(alice.accessible_controls("--status"))
        alice.press_button("Clear search")
        alice.xdo("type", "absent")
        status("No results")
        alice.press_button("Cancel")
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    status("Currently, one space has been authorised")
    assert event()["event_id"] == original["event_id"]
    print("PASS: Orchard and Lab appeared above the unknown ID and three other spaces. Focused search worked offline, matched names or the unknown ID and kept a hidden selection. Cancel left the join event unchanged.", flush=True)

    alice.press_button("Manage spaces")
    checked(unknown)
    checked("Orchard", False)
    for name in ("Orchard", "Lab", "Mint", "Pine", "Sage"):
        alice.xdo("type", name)
        alice.press_checkbox(name)
        checked(name)
        if name != "Sage":
            alice.press_button("Clear search")
    alice.press_button("Confirm")
    status("& 2 more")
    expected = restricted(unknown, orchard, lab, mint, pine, sage)
    saved = event()
    assert saved["content"] == expected, saved["content"]
    draft()
    alice.press_button("Open room settings")
    alice.press_button("Security & Privacy")
    status("& 2 more")
    summary = json.loads(alice.accessible_controls("--status"))
    assert {"Orchard", "Lab", "Mint", "Pine"} <= set(summary) and not {"Sage", unknown} & set(summary), summary
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/authorised-spaces.png")
    alice.press_button("Manage spaces")
    for name in (unknown, "Lab", "Mint", "Pine", "Sage", "Orchard"):
        checked(name)
        alice.press_checkbox(name)
    status(warning)
    assert event()["event_id"] == saved["event_id"]
    alice.press_button("Confirm")
    status("Who can join · invite")
    assert event()["content"] == {"join_rule": "invite"}
    api(bob, rooms(room) + "/leave", {})
    denied()
    api(alice, rooms(room) + "/invite", {"user_id": bob.session()["session"]["user_id"]})
    api(bob, "join/" + quote(room, safe=""), {})
    draft()
    print("PASS: confirming under a filter stored six ordered entries. Reopening showed four names, two more and all six checked. Clearing switched to invite only, blocked Bob even in Lab and kept Unsaved.", flush=True)

"""Verify the room's Element Call power levels against an ordinary member."""
import json
from urllib.error import HTTPError
from urllib.parse import quote
from itertools import count


def call_permissions(alice, bob, api, room):
    state = "rooms/" + quote(room, safe="") + "/state/"
    powers = state + "m.room.power_levels/"
    call = "org.matrix.msc3401.call"
    member = call + ".member"
    levels = api(alice, powers)
    levels["org.example.keep"] = {"number": 7}
    levels["kick"] = 65
    levels["events"][call] = levels["events"][member] = 100
    assert "event_id" in api(alice, powers, "PUT", levels)
    assert api(bob, powers) == levels
    assert api(bob, "account/whoami")["user_id"] == "@bob:chatrix.test"
    attempts = count(1)

    def write_as_member(kind, allowed):
        key, content = ("@bob:chatrix.test", {"memberships":[]}) if kind == member else ("canary", {"m.type":"m.voice", "m.intent":"m.room"})
        content["org.example.attempt"] = next(attempts)
        try:
            result = api(bob, state + kind + "/" + quote(key, safe=""), "PUT", content)
        except HTTPError as e:
            assert not allowed and e.code == 403
        else:
            assert allowed and "event_id" in result, (kind, result, api(bob, powers), api(bob, state+"m.room.create/"))

    for app in (alice, bob):
        app.press_button("Room info")
        app.click_room_action("Room settings")
        app.click("Video", buttons=True)
    bob.see("permissions")
    write_as_member(member, False)
    alice.click("disabled", buttons=True)
    bob.see("enabled")
    write_as_member(member, True)
    write_as_member(call, True)
    alice.click("enabled", buttons=True)
    bob.see("disabled")
    write_as_member(member, False)
    api(alice, state + "m.room.join_rules", "PUT", {"join_rule":"public"})
    # Reopen once the settings page reflects the public join rule.
    alice.click("General", buttons=True)
    alice.click("Privacy", buttons=True)
    alice.see("public")
    alice.click("General", buttons=True)
    alice.click("Video", buttons=True)
    alice.click("disabled", buttons=True)
    bob.see("enabled")
    write_as_member(member, True)
    write_as_member(call, False)
    saved = api(bob, powers)
    assert saved["events"].pop(call) == 65 and saved["events"].pop(member) == 0
    levels["events"].pop(call, None)
    levels["events"].pop(member, None)
    assert saved == levels
    bob.click("chat")
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    (bob.config / "config.json").write_text(json.dumps({"element_call":{"disable":True}}))
    bob.start()
    # Restart restores the open Room info panel. Toggling it would close it.
    bob.click_room_action("Room settings")
    bob.see("General")
    assert [name for name, *_ in json.loads(bob.accessible_controls("--tabs"))] == [
        "General", "Security & Privacy", "Roles & Permissions", "Notifications", "Polls", "Advanced"]
    assert not any(w["text"] == "Video" for w in bob.words(True, enlarged=True))
    assert api(bob, powers)["events"][member] == 0
    print("PASS: the member could send call state only at the configured levels. Public call creation required moderator power; unrelated fields survived. Disabling Element Call on one deployment hid the tab without changing the room.", flush=True)

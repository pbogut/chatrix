"""Review an explicit version and additional room creator from the composer."""
import json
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
    alice.click("All", right=69)
    bob.click("All", right=69)
    bob_id = bob.session()["session"]["user_id"]
    original = request("createRoom", {"name":"Myrtle", "room_version":"11", "invite":[bob_id],
                       "power_level_content_override":{"events":{"m.room.tombstone":50}}})["room_id"]
    join = Request(server + "/_matrix/client/v3/join/" + quote(original, safe=""), b"{}", headers={
        "Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"})
    with urlopen(join) as response:
        assert json.load(response)["room_id"] == original
    bob.click("Myrtle", left=70, right=438)
    alice.click("Myrtle", left=70, right=438)
    command(bob, "/upgraderoom 12")
    bob.see("role", left=440)
    assert no_replacement(original)

    cmd = "/upgraderoom 12 " + bob_id
    command(alice, cmd)
    alice.see("creators")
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
    alice.click("Encrypted", left=70, right=438)
    alice.see("Guelder", left=440)
    print("PASS: /upgraderoom denied a member and Cancel kept Myrtle at version 11. Confirm created a version 12 room with the reviewed additional creator, predecessor and invitation. The workshop kept its own draft.", flush=True)

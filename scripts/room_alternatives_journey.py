import json
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, server, original, until):
    def api(path, token=None, body=None):
        req = Request(server + "/_matrix/client/v3/" + path,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type":"application/json"})
        if token:
            req.add_header("Authorization", "Bearer " + token)
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    owner = alice.session()["session"]["access_token"]
    bob = api("login", body={"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                              "password":"chatrix-test-password"})["access_token"]

    def state(room):
        events = api("rooms/" + quote(room, safe="") + "/state", owner)
        return {event["type"]:event["content"] for event in events if event["state_key"] == ""}

    def open_access():
        alice.press_button("Open room settings")
        alice.press_button("Security & Privacy")

    def create(name, previous):
        alice.xdo("type", name)
        alice.press_button("Create room")
        room = until("new room selected", lambda: alice.selected() if alice.selected() != previous else None)
        assert state(room)["m.room.name"]["name"] == name
        return room

    def cannot_join(room):
        try:
            api("join/" + quote(room, safe=""), bob, {})
        except HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError("Bob joined a private room without an invitation")

    alice.type_message("Bluebell")
    open_access()
    before = set(api("joined_rooms", owner)["joined_rooms"])
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    alice.press_button("Cancel")
    assert set(api("joined_rooms", owner)["joined_rooms"]) == before
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    options = json.loads(alice.accessible_controls())
    assert "Public and listed" in options and "Encryption: off" in options
    public = create("Glasshouse", original)
    assert state(original)["m.room.join_rules"]["join_rule"] == "invite"
    assert state(original)["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
    assert api("join/" + quote(public, safe=""), bob, {})["room_id"] == public
    assert "m.room.encryption" not in state(public)

    open_access()
    alice.press_button("Add a room address")
    alice.click("Enter", 28)
    alice.xdo("type", "glasshouse")
    alice.press_button("Create local address")
    until("Glasshouse address created", lambda: "Delete local address" in json.loads(alice.accessible_controls()))
    assert api("directory/room/" + quote("#glasshouse:chatrix.test", safe=""), bob)["room_id"] == public
    alice.press_button("Back to Security & Privacy")
    alice.press_button("Anyone, including guests")
    until("world-readable history saved", lambda: state(public)["m.room.history_visibility"]["history_visibility"] == "world_readable")
    alice.see("restricts")
    assert "Add a room address" not in json.loads(alice.accessible_controls())
    alice.press_button("All members")
    until("shared history restored", lambda: state(public)["m.room.history_visibility"]["history_visibility"] == "shared")
    until("history warning removed", lambda: not any(w["text"] == "restricts" for w in alice.words()))
    print("PASS: an unaliased public room offered to add an address. Bob resolved the new address. The history warning appeared for world-readable history and cleared when shared history was restored.", flush=True)
    alice.press_button("Enable encryption")
    alice.press_button("Create a private room instead")
    options = json.loads(alice.accessible_controls())
    assert "Private" in options and "Encryption: on" in options
    private = create("Seedlings", public)
    assert state(private)["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
    cannot_join(private)
    assert "m.room.encryption" not in state(public)
    api("rooms/" + quote(original, safe="") + "/leave", bob, {})
    cannot_join(original)
    alice.click("All", right=70)
    alice.click("Encrypted", left=70, right=438)
    alice.see("Bluebell", left=440)
    print("PASS: cancelling creation kept the room list. Bob joined the new public Glasshouse without an invitation but could not join the encrypted Seedlings or rejoin the workshop. The workshop kept its draft and Glasshouse stayed unencrypted.", flush=True)

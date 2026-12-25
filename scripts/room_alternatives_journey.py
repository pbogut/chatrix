import json
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, server, original, until):
    def api(path, token=None, body=None, method=None):
        req = Request(server + "/_matrix/client/v3/" + path,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type":"application/json"}, method=method)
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

    def shows_encrypted_state():
        return "state encryption enabled" in " ".join(w["text"].lower() for w in alice.words())

    def create(name, previous, topic=None):
        alice.xdo("type", name)
        if topic is None:
            alice.press_button("Create room")
        else:
            alice.xdo("key", "Tab")
            alice.xdo("type", topic)
            alice.xdo("key", "Return")
        room = until("new room selected", lambda: alice.selected() if alice.selected() != previous else None)
        saved = state(room)
        assert saved["m.room.name"]["name"] == name
        if topic is None:
            assert "m.room.topic" not in saved
        else:
            assert saved["m.room.topic"]["topic"] == topic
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
    alice.see("recipients")
    assert not shows_encrypted_state()
    before = set(api("joined_rooms", owner)["joined_rooms"])
    original_topic = state(original).get("m.room.topic")
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    alice.xdo("type", "Nursery")
    alice.click("Topic", 28)
    alice.xdo("type", "Discarded")
    alice.see("Discarded")
    alice.press_button("Cancel")
    alice.button_bounds("Anyone can join")
    assert alice.selected() == original and state(original).get("m.room.topic") == original_topic
    assert set(api("joined_rooms", owner)["joined_rooms"]) == before
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    options = json.loads(alice.accessible_controls())
    assert "Public and listed" in options and "Encryption: off" in options
    public = create("Glasshouse", original)
    assert state(original).get("m.room.topic") == original_topic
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
    alice.click("Topic", 28)
    alice.xdo("type", "Discarded")
    alice.xdo("key", "Return")
    alice.see("Enter")
    alice.xdo("key", "Escape")
    alice.button_bounds("Enable encryption")
    assert set(api("joined_rooms", owner)["joined_rooms"]) == before | {public}
    alice.press_button("Enable encryption")
    alice.press_button("Create a private room instead")
    options = json.loads(alice.accessible_controls())
    assert "Private" in options and "Encryption: on" in options
    private = create("Seedlings", public, "  First shoots  ")
    assert state(private)["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
    assert "m.room.topic" not in state(public)
    print("PASS: Cancel and Escape discarded the topic. Synapse had no topic event for Glasshouse and kept the exact topic submitted with Enter for Seedlings.", flush=True)
    cannot_join(private)
    assert "m.room.encryption" not in state(public)
    api("rooms/" + quote(original, safe="") + "/leave", bob, {})
    cannot_join(original)
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.see("Bluebell", left=440)
    print("PASS: cancelling creation kept the room list. Bob joined the new public Glasshouse without an invitation but could not join the encrypted Seedlings or rejoin the workshop. The workshop kept its draft and Glasshouse stayed unencrypted.", flush=True)

    fernery = api("createRoom", owner, {"name":"Fernery", "initial_state":[{
        "type":"m.room.encryption", "state_key":"", "content":{"algorithm":"m.megolm.v1.aes-sha2",
        "io.element.msc4362.encrypt_state_events":True}}]})["room_id"]
    alice.click("Fernery", left=70, right=438)
    until("Fernery header", lambda: "Room info: Fernery" in json.loads(alice.accessible_controls()))
    open_access()
    until("state encryption indicator", shows_encrypted_state)
    assert not any("State encryption" in button for button in json.loads(alice.accessible_controls()))
    alice.press_button("Back to General")
    alice.xdo("mousemove", "--window", alice.window, 560, 585, "click", "--repeat", 12, 5)
    alice.click("topic", 28)
    alice.xdo("type", "Maidenhair")
    alice.press_button("Save changes")
    def encrypted_topic():
        events = api("rooms/" + quote(fernery, safe="") + "/state", owner)
        assert not any(e["type"] == "m.room.topic" and "Maidenhair" in str(e["content"]) for e in events)
        return any(e["type"] == "m.room.encrypted" and e["state_key"] == "m.room.topic:"
                   and e["content"].get("ciphertext") for e in events)
    until("room topic is encrypted on the server", encrypted_topic)
    alice.press_button("Back to chat")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.press_button("Open room settings")
    alice.see("General")
    alice.xdo("mousemove", "--window", alice.window, 560, 585, "click", "--repeat", 12, 5)
    alice.see("Maidenhair")
    alice.press_button("Security & Privacy")
    until("restored state encryption indicator", shows_encrypted_state)
    print("PASS: only Fernery showed state encryption. Saving its topic sent an encrypted state event; after restart General displayed Maidenhair.", flush=True)

    alice.press_button("Back to chat")
    pavilion = api("createRoom", bob, {"name":"Pavilion", "preset":"public_chat",
        "power_level_content_override":{"events":{"m.room.join_rules":0, "m.room.history_visibility":50}},
        "initial_state":[{"type":"m.room.history_visibility", "state_key":"", "content":{"history_visibility":"world_readable"}}]})["room_id"]
    api("join/" + quote(pavilion, safe=""), owner, {})
    alice.click("Pavilion", left=70, right=438)
    until("Pavilion header", lambda: "Room info: Pavilion" in json.loads(alice.accessible_controls()))
    open_access()
    alice.press_button("Invitation only")
    alice.see("cannot")
    before = state(pavilion)
    assert before["m.room.join_rules"]["join_rule"] == "public"
    assert before["m.room.history_visibility"]["history_visibility"] == "world_readable"
    powers = before["m.room.power_levels"]
    powers["events"]["m.room.history_visibility"] = 0
    api("rooms/" + quote(pavilion, safe="") + "/state/m.room.power_levels/", bob, powers, "PUT")
    until("permission to edit history arrived", lambda: "All members" in json.loads(alice.accessible_controls()))
    alice.press_button("Invitation only")
    def private():
        settings = state(pavilion)
        return settings["m.room.join_rules"]["join_rule"] == "invite" and settings["m.room.history_visibility"]["history_visibility"] == "shared"
    until("private join rule and shared history on server", private)
    print("PASS: without history permission the public room stayed world-readable. After Bob granted that permission, making the room invitation-only also restricted its history.", flush=True)

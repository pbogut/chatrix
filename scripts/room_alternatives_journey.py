import json
import os
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen
from room_loading_journey import matrix_proxy


BLOCK = "Block anyone not part of chatrix.test from ever joining this room."
INTERNAL = "You might enable this if the room will only be used for collaborating with internal teams on your homeserver. This cannot be changed later."
EXTERNAL = "You might disable this if the room will be used for collaborating with external teams who have their own homeserver. This cannot be changed later."


def federation(request, create, blocked):
    for content in (request.get("creation_content", {}), create):
        if blocked:
            assert content["m.federate"] is False
        else:
            assert "m.federate" not in content


def element(page, server, session, shot, federate, advanced):
    from playwright.sync_api import expect
    from public_rooms_journey import api
    def settings():
        panel = page.locator(".mx_RightPanel")
        if not panel.is_visible():
            page.get_by_role("button", name="Room info", exact=True).first.click()
        panel.get_by_role("menuitem", name="Settings").click()
    settings()
    page.locator(".mx_TabbedView_tabLabel").filter(has_text="Security & Privacy").click()
    page.get_by_text("Anyone", exact=True).click()
    page.get_by_text("new public room", exact=True).click()
    dialog = page.locator(".mx_CreateRoomDialog")
    expect(dialog.locator(".mx_CreateRoomDialog_aliasContainer")).to_be_visible()
    show = dialog.get_by_text("Show advanced", exact=True)
    hide = dialog.get_by_text("Hide advanced", exact=True)
    switch = dialog.get_by_role("switch", name=BLOCK)
    blocked = not federate
    if advanced:
        expect(switch).to_be_hidden()
        show.click()
        expect(switch).to_be_checked(checked=blocked)
        help_text = dialog.get_by_text(INTERNAL if federate else EXTERNAL, exact=True)
        expect(help_text).to_be_visible()
        shot("federation-" + ("internal" if federate else "external"))
        switch.click()
        blocked = not blocked
        expect(switch).to_be_checked(checked=blocked)
        expect(help_text).to_be_visible()
        hide.click()
    else:
        expect(dialog.locator("details, [name=unfederated]")).to_have_count(0)
        shot("federation-hidden")
    dialog.get_by_label("Room visibility").click()
    page.get_by_role("option", name="Private room").click()
    if advanced:
        show.click()
        expect(switch).to_be_checked(checked=blocked)
        hide.click()
    dialog.locator(".mx_CreateRoomDialog_name input").fill("Thicket")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/createRoom")) as response:
        dialog.get_by_role("button", name="Create room", exact=True).click()
    room = response.value.json()["room_id"]
    create = api(server, session["access_token"], "rooms/" + quote(room, safe="") + "/state/m.room.create")
    federation(response.value.request.post_data_json, create, blocked)
    if advanced:
        page.wait_for_function("id => decodeURIComponent(location.hash).includes(id)", arg=room)
        page.reload()
        page.get_by_role("button", name="Room info", exact=True).first.wait_for()
        settings()
        page.locator(".mx_TabbedView_tabLabel").filter(has_text="Advanced").click()
        tab = page.locator(".mx_RoomSettingsDialog")
        expect(tab).to_contain_text(room)
        expect(tab.get_by_text("This room is not accessible by remote Matrix servers")).to_have_count(int(blocked))
        shot("federation-" + ("local" if blocked else "allowed"))
    print(f"PASS: Element Security & Privacy, default_federate={federate}, advanced={advanced}. "
          f"Synapse m.federate={create.get('m.federate', 'absent')}.", flush=True)


def run(alice, server, original, until):
    checks, creates = [], []
    holds = {local: Event() for local in ("discard", "stale", "hidden", "abandoned")}
    create_release = Event()
    versions = None

    def capabilities(reply):
        if versions is not None:
            reply["capabilities"]["m.room_versions"] = versions

    def intercept(path, body):
        if "/directory/room/" in path:
            alias = unquote(path.split("/directory/room/")[1])
            checks.append(alias)
            if release := holds.get(alias[1:].split(":", 1)[0]):
                assert release.wait(45)
            if alias == "#sprout:chatrix.test" and checks.count(alias) == 1:
                return 403, {"errcode":"M_FORBIDDEN", "error":"Lookup unavailable"}
        if path.endswith("/createRoom"):
            request = json.loads(body)
            creates.append(request)
            if request.get("room_alias_name") == "sprout":
                assert create_release.wait(45)

    alice.login(server=matrix_proxy(server, alice.cleanup, intercept, edit_capabilities=capabilities))
    for release in [*holds.values(), create_release]:
        alice.cleanup.callback(release.set)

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
    guest = api("register?kind=guest", body={})

    def state(room):
        events = api("rooms/" + quote(room, safe="") + "/state", owner)
        return {event["type"]:event["content"] for event in events if event["state_key"] == ""}

    def open_access():
        alice.press_button("Open room settings")
        alice.press_button("Security & Privacy")

    def shows_encrypted_state():
        return "state encryption enabled" in " ".join(w["text"].lower() for w in alice.words())

    def status(text):
        until(text, lambda: text in json.loads(alice.accessible_controls("--status")))

    def selected(label):
        until(label + " selected", lambda: alice.accessible_controls("--pressed", label).strip() == "true")

    directory = "Make this room visible in the public room directory."
    def listing(value):
        expected = "" if value is None else json.dumps(value)
        until(f"directory checkbox {value}", lambda: alice.accessible_controls("--checked", directory).strip() == expected)

    def blocking(checked, help_text):
        def matches():
            state = json.loads(alice.accessible_controls("--checkbox-state", BLOCK) or "{}")
            return state.get("checked") is checked and state
        state = until(f"block remote servers: {checked}", matches)
        assert state["enabled"] and state["action"] and state["description"] == help_text, state

    def expand(checked, help_text):
        alice.button_bounds("Show advanced")
        assert not alice.accessible_controls("--checkbox-state", BLOCK).strip()
        alice.press_button("Show advanced")
        alice.button_bounds("Hide advanced")
        blocking(checked, help_text)

    def advanced_notice(blocked):
        alice.press_button("Open room settings")
        alice.press_button("Advanced")
        alice.button_bounds("Copy ID")
        notice = "This room cannot federate with other homeservers."
        assert (notice in json.loads(alice.accessible_controls("--status"))) == blocked
        if blocked:
            alice.see("federate")
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-federation-notice.png")
        alice.press_button("Back to chat")

    def replace(text):
        alice.xdo("key", "ctrl+a")
        alice.xdo("type", text)

    def created(name, previous, topic=None):
        room = until("new room selected", lambda: alice.selected() if alice.selected() != previous else None)
        saved = state(room)
        assert saved["m.room.name"]["name"] == name
        if topic is None:
            assert "m.room.topic" not in saved
        else:
            assert saved["m.room.topic"]["topic"] == topic
        return room

    def cannot_join(room, token=bob):
        try:
            api("join/" + quote(room, safe=""), token, {})
        except HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError("Unexpected join without an invitation")

    def access(room, join, listed, encrypted):
        saved = state(room)
        path = quote(room, safe="")
        assert saved["m.room.join_rules"]["join_rule"] == join
        assert api("directory/list/room/" + path, bob)["visibility"] == ("public" if listed else "private")
        assert saved["m.room.guest_access"]["guest_access"] == ("forbidden" if join == "public" else "can_join")
        assert saved["m.room.history_visibility"]["history_visibility"] == ("shared" if join == "public" else "invited")
        if encrypted:
            assert saved["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
        else:
            assert "m.room.encryption" not in saved
        if join != "public":
            assert "m.room.canonical_alias" not in saved and "room_alias_name" not in creates[-1]
            assert api("rooms/" + path + "/aliases", owner)["aliases"] == []
            cannot_join(room)
        cannot_join(room, guest["access_token"])
        if join != "public":
            api("rooms/" + path + "/invite", owner, {"user_id":guest["user_id"]})
            assert api("join/" + path, guest["access_token"], {})["room_id"] == room

    alice.type_message("Bluebell")
    open_access()
    alice.see("recipients")
    assert not shows_encrypted_state()
    before = set(api("joined_rooms", owner)["joined_rooms"])
    original_topic = state(original).get("m.room.topic")
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    alice.xdo("type", "Nursery")
    expand(False, INTERNAL)
    alice.press_checkbox(BLOCK)
    blocking(True, INTERNAL)
    alice.press_button("Hide advanced")
    alice.click("Topic", 28)
    alice.xdo("type", "Discarded")
    alice.see("Discarded")
    alice.xdo("key", "Return")
    status("Enter a room address.")
    alice.xdo("type", "discard")
    alice.xdo("key", "Return")
    until("pending check before Cancel", lambda: "#discard:chatrix.test" in checks)
    alice.press_button("Cancel")
    alice.button_bounds("Anyone can join")
    assert alice.selected() == original and state(original).get("m.room.topic") == original_topic
    assert set(api("joined_rooms", owner)["joined_rooms"]) == before
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    selected("Public and listed")
    status("Encryption: off")
    status("Room visibility")
    assert "Ask to join" not in json.loads(alice.accessible_controls())
    listing(None)
    holds["discard"].set()
    expand(False, INTERNAL)
    alice.press_checkbox(BLOCK)
    blocking(True, INTERNAL)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-federation-internal.png")
    alice.press_button("Hide advanced")
    alice.press_button("Private")
    alice.button_bounds("Encryption: off")
    alice.press_button("Public and listed")
    status("Encryption: off")
    alice.click("Topic", 28)
    alice.xdo("key", "Return")
    status("Enter a room name")
    # Type without clicking after each rejection to check where focus went.
    alice.xdo("type", "Glasshouse")
    alice.press_button("Create room")
    status("Enter a room address.")
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-address.png")
    alice.xdo("type", "bad address")
    alice.xdo("key", "Return")
    invalid = "Invalid room address. Try letters, numbers, dots, underscores or hyphens."
    status(invalid)
    replace("a" * 242)
    alice.xdo("key", "Return")
    status("The full room address must fit in 255 characters.")
    assert checks == ["#discard:chatrix.test"] and not creates
    print("PASS: Enter in Topic focused the missing name, then Create focused the empty address. Invalid and overlong addresses never reached the directory.", flush=True)

    replace("stale")
    alice.xdo("key", "Return", "Return")
    until("one pending check", lambda: "#stale:chatrix.test" in checks)
    status("Checking room address…")
    replace("sprout")
    holds["stale"].set()
    alice.xdo("key", "Return")
    status("Could not check the room address. Try again.")
    assert not creates and checks.count("#stale:chatrix.test") == 1
    alice.xdo("key", "Return")
    until("create after retry", lambda: creates)
    assert creates[0]["room_alias_name"] == "sprout"
    alice.xdo("key", "Return", "Escape")
    alice.button_bounds("Create room")
    # Bob claims the checked address before Synapse sees Alice's createRoom.
    other = api("createRoom", bob, {"name":"Sprout", "room_alias_name":"sprout"})["room_id"]
    create_release.set()
    status("This room address is already in use.")
    assert api("directory/room/%23sprout%3Achatrix.test", owner)["room_id"] == other
    assert creates[0]["creation_content"]["m.federate"] is False
    replace("bad#alias")
    alice.xdo("key", "Return")
    status(invalid)
    replace("sprout")
    expand(True, INTERNAL)
    alice.press_button("Hide advanced")
    alice.click("Topic", 28)
    alice.press_button("Create room")
    until("taken address checked again", lambda: checks.count("#sprout:chatrix.test") == 3)
    status("This room address is already in use.")
    assert len(creates) == 1 and set(api("joined_rooms", owner)["joined_rooms"]) == before
    print("PASS: Cancel and editing invalidated held lookups. A failed check allowed retry. Bob won the address race and the next check rejected the taken address without another create.", flush=True)
    replace("glasshouse")
    alice.xdo("key", "Return", "Return")
    public = created("Glasshouse", original)
    assert len(creates) == 2 and creates[1]["room_alias_name"] == "glasshouse"
    assert set(api("joined_rooms", owner)["joined_rooms"]) == before | {public}
    assert state(public)["m.room.canonical_alias"]["alias"] == "#glasshouse:chatrix.test"
    assert api("directory/room/%23glasshouse%3Achatrix.test", bob)["room_id"] == public
    access(public, "public", True, False)
    federation(creates[-1], state(public)["m.room.create"], True)
    assert "m.federate" not in state(original)["m.room.create"]
    assert state(original).get("m.room.topic") == original_topic
    assert state(original)["m.room.join_rules"]["join_rule"] == "invite"
    assert state(original)["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
    assert api("join/" + quote(public, safe=""), bob, {})["room_id"] == public

    open_access()
    alice.press_button("Anyone, including guests")
    until("world-readable history saved", lambda: state(public)["m.room.history_visibility"]["history_visibility"] == "world_readable")
    alice.see("restricts")
    assert "Add a room address" not in json.loads(alice.accessible_controls())
    alice.press_button("All members")
    until("shared history restored", lambda: state(public)["m.room.history_visibility"]["history_visibility"] == "shared")
    until("history warning removed", lambda: not any(w["text"] == "restricts" for w in alice.words()))
    print("PASS: Enter created one listed Glasshouse with its canonical alias in the create request. Bob resolved it. The history warning appeared for world-readable history and cleared when shared history was restored.", flush=True)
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
    selected("Private")
    alice.button_bounds("Encryption: on")
    status("Room visibility")
    assert "Ask to join" not in json.loads(alice.accessible_controls())
    alice.xdo("type", "Seedlings")
    alice.press_button("Public and listed")
    status("Encryption: off")
    alice.press_button("Create room")
    status("Enter a room address.")
    alice.xdo("type", "hidden")
    alice.xdo("key", "Return")
    until("pending check before switching to private", lambda: "#hidden:chatrix.test" in checks)
    alice.press_button("Private")
    alice.button_bounds("Encryption: on")
    holds["hidden"].set()
    alice.click("Topic", 28)
    alice.xdo("type", "  First shoots  ")
    alice.xdo("key", "Return")
    private = created("Seedlings", public, "  First shoots  ")
    assert len(creates) == 3
    access(private, "invite", False, True)
    federation(creates[-1], state(private)["m.room.create"], False)
    advanced_notice(False)
    assert "m.room.topic" not in state(public)
    print("PASS: Cancel and Escape discarded the topic. Synapse had no topic event for Glasshouse and kept the exact topic submitted with Enter for Seedlings.", flush=True)
    assert "m.room.encryption" not in state(public)
    api("rooms/" + quote(original, safe="") + "/leave", bob, {})
    cannot_join(original)
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.see("Bluebell", left=440)
    print("PASS: cancelling creation kept the room list. Bob joined the new public Glasshouse without an invitation but could not join the encrypted Seedlings or rejoin the workshop. The workshop kept its draft and Glasshouse stayed unencrypted.", flush=True)
    print("PASS: With Ask to join off, Public to Private retained encryption off. Private to Public to Private restored encryption on. The guest could only join Seedlings after an invitation and could not join Glasshouse.", flush=True)

    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"features":{"feature_ask_to_join":True}, "default_federate":False}))
    alice.start()
    alice.see("Bluebell", left=440)
    open_access()
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    selected("Public and listed")
    alice.xdo("type", "Arbour")
    expand(True, EXTERNAL)
    alice.press_checkbox(BLOCK)
    blocking(False, EXTERNAL)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-federation-external.png")
    alice.press_button("Hide advanced")
    alice.press_button("Create room")
    status("Enter a room address.")
    alice.xdo("type", "abandoned")
    alice.xdo("key", "Return")
    until("pending check before Ask to join", lambda: "#abandoned:chatrix.test" in checks)
    alice.press_button("Ask to join")
    listing(True)
    holds["abandoned"].set()
    alice.press_checkbox(directory)
    listing(False)
    alice.press_button("Encryption: off")
    alice.press_button("Public and listed")
    listing(None)
    status("Encryption: off")
    alice.press_button("Private")
    alice.press_button("Encryption: on")
    alice.press_button("Ask to join")
    listing(False)
    alice.button_bounds("Encryption: off")
    assert len(creates) == 3
    # A server change after the form opened must not silently create an invite room.
    versions = {"default":"6", "available":{"6":"stable"}}
    alice.press_button("Create room")
    status("your server does not support Ask to join")
    assert len(creates) == 3
    versions = None
    expand(False, EXTERNAL)
    alice.press_button("Hide advanced")
    alice.press_button("Create room")
    arbour = created("Arbour", original)
    assert len(creates) == 4 and "room_version" not in creates[-1]
    access(arbour, "knock", False, False)
    federation(creates[-1], state(arbour)["m.room.create"], False)
    print("PASS: Ask to join cancelled the pending public address check and started listed. The unchecked box and encryption choice survived visibility changes. Removing server support blocked creation. Retry created one unlisted, unencrypted Arbour without an alias.", flush=True)

    alice.click("Glasshouse", left=70, right=438)
    alice.button_bounds("Room info: Glasshouse")
    advanced_notice(True)
    print("PASS: Cancel reset the block. The next choice survived collapse, Private, Public and the failed create. Synapse stored m.federate=false and Advanced warned in Glasshouse after restart.", flush=True)
    open_access()
    alice.press_button("Enable encryption")
    alice.press_button("Create a private room instead")
    alice.xdo("type", "Orangery")
    alice.press_button("Ask to join")
    listing(False)
    alice.press_checkbox(directory)
    listing(True)
    alice.button_bounds("Encryption: on")
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-knock.png")
    versions = {"default":"6", "available":{"6":"stable", "7":"stable"}}
    alice.press_button("Create room")
    orangery = created("Orangery", public)
    versions = None
    assert len(creates) == 5 and creates[-1]["room_version"] == "7"
    assert state(orangery)["m.room.create"]["room_version"] == "7"
    access(orangery, "knock", True, True)
    federation(creates[-1], state(orangery)["m.room.create"], True)
    print("PASS: With default_federate=false, unchecking the block in Arbour omitted m.federate. Unopened advanced settings kept Orangery local. Seedlings used the federated default and had no Advanced warning.", flush=True)
    assert checks.count("#abandoned:chatrix.test") == 1
    path = quote(orangery, safe="")
    def membership():
        return api("rooms/" + path + "/state/m.room.member/%40bob%3Achatrix.test", owner)["membership"]
    api("knock/" + path, bob, {"reason":"Seed exchange"})
    assert membership() == "knock"
    alice.press_button("Open room settings")
    alice.press_button("People")
    until("Orangery People selected", lambda: [name for name, selected, *_ in
          json.loads(alice.accessible_controls("--tabs")) if selected] == ["People"])
    alice.press_button("Approve @bob:chatrix.test")
    until("Alice admitted Bob", lambda: membership() == "invite")
    assert api("join/" + path, bob, {})["room_id"] == orangery and membership() == "join"
    alice.press_button("Back to chat")
    assert state(original)["m.room.join_rules"]["join_rule"] == "invite"
    assert set(api("joined_rooms", owner)["joined_rooms"]) == before | {public, private, arbour, orangery}
    print("PASS: The private form started unlisted. Checking the box created an encrypted, listed v7 Orangery without an alias. Both knock rooms admitted an invited guest. Bob could not join directly. He knocked, Alice approved in People and Bob joined.", flush=True)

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
    versions = {"default":"6", "available":{"6":"stable"}}
    alice.start()
    alice.press_button("Open room settings")
    alice.see("General")
    alice.xdo("mousemove", "--window", alice.window, 560, 585, "click", "--repeat", 12, 5)
    alice.see("Maidenhair")
    alice.press_button("Security & Privacy")
    until("restored state encryption indicator", shows_encrypted_state)
    print("PASS: only Fernery showed state encryption. Saving its topic sent an encrypted state event; after restart General displayed Maidenhair.", flush=True)
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    selected("Public and listed")
    status("Room visibility")
    assert "Ask to join" not in json.loads(alice.accessible_controls())
    alice.press_button("Cancel")
    versions = None
    alice.press_button("Anyone can join")
    alice.press_button("Create a public room instead")
    selected("Public and listed")
    alice.button_bounds("Ask to join")
    alice.press_button("Cancel")
    print("PASS: With the feature enabled but only v6 advertised, the new-room form omitted Ask to join. Reopening after the server restored support brought it back.", flush=True)

    alice.press_button("Back to chat")
    pavilion = api("createRoom", bob, {"name":"Pavilion", "preset":"public_chat",
        "power_level_content_override":{"events":{"m.room.join_rules":0, "m.room.history_visibility":50}},
        "initial_state":[{"type":"m.room.history_visibility", "state_key":"", "content":{"history_visibility":"world_readable"}}]})["room_id"]
    api("join/" + quote(pavilion, safe=""), owner, {})
    alice.click("Pavilion", left=70, right=438)
    until("Pavilion header", lambda: "Room info: Pavilion" in json.loads(alice.accessible_controls()))
    open_access()
    alice.press_button("Add a room address")
    alice.press_button("Show local addresses")
    alice.click("Enter", 28)
    alice.xdo("type", "pavilion")
    alice.press_button("Create local address")
    alice.button_bounds("Delete local address: #pavilion:chatrix.test")
    assert api("directory/room/%23pavilion%3Achatrix.test", bob)["room_id"] == pavilion
    alice.press_button("Back to Security & Privacy")
    alice.button_bounds("Invitation only")
    assert "Add a room address" not in json.loads(alice.accessible_controls())
    print("PASS: unaliased public Pavilion offered Add a room address. Bob resolved the new address and the shortcut disappeared.", flush=True)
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

"""Exercise the public-room deployment setting across creation entry points."""
import json
import os
import shutil
from urllib.parse import quote
from urllib.request import Request, urlopen
from room_loading_journey import matrix_proxy


def api(server, token, path):
    with urlopen(Request(server + "/_matrix/client/v3/" + path,
                         headers={"Authorization": "Bearer " + token}), timeout=10) as response:
        return json.load(response)


def element(page, server, session):
    from playwright.sync_api import expect
    page.get_by_role("button", name="Create a Group Chat", exact=True).click()
    dialog = page.locator(".mx_CreateRoomDialog")
    expect(dialog.locator(".mx_JoinRuleDropdown_invite")).to_be_visible()
    expect(dialog.locator(".mx_JoinRuleDropdown_public")).to_have_count(0)
    expect(dialog.locator(".mx_JoinRuleDropdown_knock")).to_have_count(0)
    dialog.locator(".mx_CreateRoomDialog_name input").fill("Bluebell")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/createRoom")) as response:
        dialog.get_by_role("button", name="Create room", exact=True).click()
    room = response.value.json()["room_id"]
    state = api(server, session["access_token"], "rooms/" + quote(room, safe="") + "/state")
    assert any(e["type"] == "m.room.join_rules" and e["content"]["join_rule"] == "invite" for e in state)
    assert any(e["type"] == "m.room.encryption" for e in state)
    print("PASS: Element offered only private room creation and created encrypted Bluebell.", flush=True)
    expect(dialog).to_be_hidden()
    page.evaluate("window.mxSettingsStore.setValue('feature_ask_to_join', null, 'device', true)")
    page.evaluate("location.hash = '/home'")
    page.get_by_role("button", name="Create a Group Chat", exact=True).click()
    dialog.get_by_label("Room visibility").click()
    expect(page.get_by_role("option", name="Public room")).to_have_count(0)
    page.get_by_role("option", name="Ask to join").click()
    listing = dialog.get_by_role("switch", name="Make this room visible in the public room directory.")
    expect(listing).not_to_be_checked()
    listing.click()
    expect(listing).to_be_checked()
    expect(dialog.locator(".mx_CreateRoomDialog_aliasContainer")).to_have_count(0)
    print("PASS: With public creation disabled, enabling Ask to join in Element offered a separate directory switch, initially off, without a room address.", flush=True)


def chatrix(app, server, workshop, until, other):
    token = app.session()["session"]["access_token"]
    app.all_rooms()
    app.click("Encrypted", left=70, right=438)
    until("selected the seeded workshop", lambda: app.selected() == workshop)
    original_room = workshop
    app.button_bounds("More message options")
    app.type_room_draft("HeatherDraft")
    app.see("HeatherDraft", left=440)
    deployment = app.config / "config.json"
    config = json.loads(deployment.read_text()) if deployment.exists() else {}
    def restart(allowed):
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        defaults = config.setdefault("setting_defaults", {})
        if allowed is None:
            defaults.pop("UIFeature.allowCreatingPublicRooms", None)
        else:
            defaults["UIFeature.allowCreatingPublicRooms"] = allowed
        deployment.write_text(json.dumps(config))
        app.start()
        app.see("HeatherDraft", left=440)
    def directory():
        app.open_directory()
        app.see("Private", left=70, right=438)
    def room_state(room):
        return {e["type"]:e["content"] for e in api(server, token, "rooms/" + quote(room, safe="") + "/state")
                 if e["state_key"] == ""}
    def picker(filter_name, keyboard=False):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "  LuPIN  ")
        app.press_button(filter_name)
        app.button_bounds("Create new room")
        if keyboard:
            app.xdo("key", "Down", "Return")
        else:
            app.press_button("Create new room")
        app.button_bounds("Cancel room creation")
        app.see("Lupin", left=70, right=438)
        assert "Close room switcher" not in json.loads(app.accessible_controls())
    def private_created(history, blocked):
        room = until("new room selected", lambda: app.selected() if app.selected() != original_room else None)
        state = room_state(room)
        if blocked:
            assert state["m.room.create"]["m.federate"] is False
        else:
            assert "m.federate" not in state["m.room.create"]
        assert state["m.room.join_rules"]["join_rule"] == "invite"
        assert state["m.room.history_visibility"]["history_visibility"] == history
        assert state["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
        app.all_rooms()
        app.click("Encrypted", left=70, right=438)
        app.see("HeatherDraft", left=440)
    config["default_federate"] = False
    config.setdefault("setting_defaults", {})["UIFeature.advancedSettings"] = False
    restart(False)
    before = set(api(server, token, "joined_rooms")["joined_rooms"])
    picker("Public spaces")
    assert {"Private", "Public and listed"}.isdisjoint(json.loads(app.accessible_controls()))
    app.press_button("Cancel room creation")
    app.see("HeatherDraft", left=440)
    assert app.selected() == workshop and set(api(server, token, "joined_rooms")["joined_rooms"]) == before
    directory()
    assert {"Private", "Public and listed"}.isdisjoint(json.loads(app.accessible_controls()))
    app.click("Name", left=70, right=438)
    app.xdo("type", "Fernery")
    app.press_button("Create with this name")
    private_created("shared", False)
    restart(False)
    app.press_button("Open room settings")
    app.press_button("Security & Privacy")
    app.press_button("Anyone can join")
    app.press_button("Create a public room instead")
    until("alternative creation form", lambda: "Create room" in json.loads(app.accessible_controls()))
    assert {"Private", "Public and listed", "Show advanced", "Hide advanced"}.isdisjoint(json.loads(app.accessible_controls()))
    assert not app.accessible_controls("--checked", "Block anyone not part of chatrix.test from ever joining this room.").strip()
    app.xdo("type", "Cowslip")
    app.press_button("Encryption: off")
    app.button_bounds("Encryption: on")
    app.press_button("Create room")
    private_created("invited", True)
    print("PASS: Hiding advanced settings kept default_federate=false for Cowslip. Directory creation still omitted m.federate for Fernery.", flush=True)
    assert room_state(original_room)["m.room.join_rules"]["join_rule"] == "invite"
    config.pop("default_federate")
    config["setting_defaults"].pop("UIFeature.advancedSettings")
    config["features"] = {"feature_ask_to_join":True}
    restart(False)
    app.press_button("Open room settings")
    app.press_button("Security & Privacy")
    app.press_button("Anyone can join")
    app.press_button("Create a public room instead")
    app.button_bounds("Ask to join")
    assert "Public and listed" not in json.loads(app.accessible_controls())
    assert app.accessible_controls("--pressed", "Private").strip() == "true"
    app.press_button("Ask to join")
    listing = "Make this room visible in the public room directory."
    until("unlisted knock", lambda: app.accessible_controls("--checked", listing).strip() == "false")
    app.button_bounds("Encryption: off")
    app.press_checkbox(listing)
    until("listed knock", lambda: app.accessible_controls("--checked", listing).strip() == "true")
    app.press_button("Cancel")
    app.press_button("Back to chat")
    app.see("HeatherDraft", left=440)
    config.pop("features")
    print("PASS: Chatrix kept Public unavailable and started Private. Ask to join offered the same unchecked directory box as Element. Cancelling preserved the draft.", flush=True)
    personal = app.config / "mods/rooms"
    shutil.copytree(app.config / "shipped/mods/rooms", personal)
    source = personal / "main.js"
    original = source.read_text()
    source.write_text(original.replace("await createRoom(value(), !!this.public,",
                                       "await createRoom(value(), true,"))
    restart(False)
    directory()
    app.click("Name", left=70, right=438)
    app.xdo("type", "Forbidden")
    before = set(api(server, token, "joined_rooms")["joined_rooms"])
    app.press_button("Create with this name")
    app.see("disabled", left=70, right=438)
    assert set(api(server, token, "joined_rooms")["joined_rooms"]) == before
    app.press_button("Back to rooms")
    source.write_text(original)
    # The other device discovers conflicting encryption settings. The private
    # preset requires encryption, while discovery disables it for other presets.
    with urlopen(server + "/_matrix/client/versions", timeout=10) as response:
        versions = json.load(response)
    versions.setdefault("unstable_features", {})["io.element.e2ee_forced.private"] = True
    def policy(path, body):
        if path == "/.well-known/matrix/client":
            return 200, {"m.homeserver":{"base_url":proxy}, "io.element.e2ee":{"force_disable":True}}
        if path == "/_matrix/client/versions":
            return 200, versions
    peer = other()
    proxy = matrix_proxy(server, peer.cleanup, policy)
    peer.sign_in("alice", server=proxy)
    peer.open_directory()
    peer.press_button("Private")
    peer.see("Public", left=70, right=438)
    peer.xdo("key", "alt+F4")
    assert peer.app.wait(timeout=15) == 0
    (peer.config / "config.json").write_text(json.dumps({"features":{"feature_ask_to_join":True}, "default_federate":True}))
    peer.start()
    peer.all_rooms()
    peer.click("Encrypted", left=70, right=438)
    peer.button_bounds("Room info: Encrypted workshop")
    peer.press_button("Open room settings")
    peer.press_button("Security & Privacy")
    peer.press_button("Anyone can join")
    peer.press_button("Create a public room instead")
    def locked(label):
        until(label, lambda: label in json.loads(peer.accessible_controls("--status")))
        assert {"Encryption: on", "Encryption: off"}.isdisjoint(json.loads(peer.accessible_controls()))
    locked("Encryption disabled by server")
    peer.xdo("type", "Crocus")
    peer.press_button("Show advanced")
    until("federation on", lambda: peer.accessible_controls("--checked", "Block anyone not part of chatrix.test from ever joining this room.").strip() == "false")
    peer.press_button("Hide advanced")
    peer.press_button("Private")
    locked("Encryption required by server")
    peer.press_button("Public and listed")
    locked("Encryption disabled by server")
    peer.press_button("Ask to join")
    locked("Encryption required by server")
    peer.press_button("Create room")
    peer.button_bounds("Room info: Crocus")
    crocus = room_state(peer.selected())
    assert "m.federate" not in crocus["m.room.create"]
    assert crocus["m.room.join_rules"]["join_rule"] == "knock"
    assert crocus["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
    print("PASS: The public preset stayed locked off. Private and Ask to join stayed locked on, and Synapse recorded Megolm and knock in Crocus.", flush=True)
    restart(None)
    directory()
    app.press_button("Private")
    app.see("Public", left=70, right=438)
    app.press_button("Back to rooms")
    app.see("HeatherDraft", left=440)
    print("PASS: Chatrix created encrypted private rooms from the directory and room-settings alternative under the deployment restriction. Restart retained it; a personal mod's public request created nothing. Another device kept public creation, and removing the key restored it without changing the original room or draft.", flush=True)
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    before = set(api(server, token, "joined_rooms")["joined_rooms"])
    picker("Public rooms", keyboard=True)
    app.button_bounds("Public and listed")
    app.xdo("key", "ctrl+a")
    app.xdo("type", "OldName")
    app.press_button("Public and listed")
    app.button_bounds("Private")
    app.see("OldName", left=70, right=438)
    picker("Public rooms", keyboard=True)
    app.button_bounds("Public and listed")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-create-room.png")
    assert set(api(server, token, "joined_rooms")["joined_rooms"]) == before
    app.xdo("key", "ctrl+End")
    app.xdo("type", " grove")
    app.press_button("Create room")
    app.button_bounds("Room info: Lupin grove")
    room = app.selected()
    assert set(api(server, token, "joined_rooms")["joined_rooms"]) == before | {room}
    state = room_state(room)
    assert state["m.room.name"]["name"] == "Lupin grove" and state["m.room.join_rules"]["join_rule"] == "public"
    assert "m.room.encryption" not in state
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Encrypted workshop")
    app.xdo("key", "Return")
    app.see("HeatherDraft", left=82)
    print("PASS: Ctrl+K > Public spaces opened private-only Lupin and cancelled without creation. At 640 px Public rooms opened the same seed in the personal room list. Confirming the edited name created one public Lupin grove and kept the workshop draft.", flush=True)

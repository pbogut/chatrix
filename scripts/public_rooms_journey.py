"""Exercise the public-room deployment setting across creation entry points."""
import json
import os
import shutil
from urllib.parse import quote
from urllib.request import Request, urlopen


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
    dialog.locator(".mx_CreateRoomDialog_name input").fill("Bluebell")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/createRoom")) as response:
        dialog.get_by_role("button", name="Create room", exact=True).click()
    room = response.value.json()["room_id"]
    state = api(server, session["access_token"], "rooms/" + quote(room, safe="") + "/state")
    assert any(e["type"] == "m.room.join_rules" and e["content"]["join_rule"] == "invite" for e in state)
    assert any(e["type"] == "m.room.encryption" for e in state)
    print("PASS: Element offered only private room creation and created encrypted Bluebell.", flush=True)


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
    def private_created():
        room = until("new room selected", lambda: app.selected() if app.selected() != original_room else None)
        state = room_state(room)
        assert state["m.room.join_rules"]["join_rule"] == "invite"
        assert state["m.room.encryption"]["algorithm"] == "m.megolm.v1.aes-sha2"
        app.all_rooms()
        app.click("Encrypted", left=70, right=438)
        app.see("HeatherDraft", left=440)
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
    private_created()
    restart(False)
    app.press_button("Open room settings")
    app.press_button("Security & Privacy")
    app.press_button("Anyone can join")
    app.press_button("Create a public room instead")
    until("alternative creation form", lambda: "Create room" in json.loads(app.accessible_controls()))
    assert {"Private", "Public and listed"}.isdisjoint(json.loads(app.accessible_controls()))
    app.xdo("type", "Cowslip")
    app.press_button("Create room")
    private_created()
    assert room_state(original_room)["m.room.join_rules"]["join_rule"] == "invite"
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
    peer = other()
    peer.sign_in("alice")
    peer.open_directory()
    peer.press_button("Private")
    peer.see("Public", left=70, right=438)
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

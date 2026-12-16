import json
import os
import shutil
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data

PERSONAL_EDITORS = {"Edit Device", "Edit Room on this device", "Edit Your account in this room", "Edit Account"}


def editors(app):
    return {name for name in json.loads(app.accessible_controls()) if name.startswith("Edit ")}


def matrix(server, session, path, value=None):
    headers = {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"}
    with urlopen(Request(server + "/_matrix/client/v3/" + path,
                         None if value is None else json.dumps(value).encode(), headers,
                         method="GET" if value is None else "PUT")) as response:
        return json.load(response)


def run(app, server, until, other_user):
    def room_menu(word):
        bounds = app.see(word, left=70, right=438)
        app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
    def copy(control):
        # AT-SPI acknowledges the press before the app can claim the clipboard.
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"", env=app.env, check=True)
        app.press_button(control)
        return until(control, lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
    def no_quick_tools():
        app.press_button("Quick settings")
        until("quick settings open", lambda: "All settings" in json.loads(app.accessible_controls()))
        assert "Developer tools" not in json.loads(app.accessible_controls())
        app.xdo("mousemove", "--window", app.window, 470, 90, "click", 1)
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    workshop = app.selected()
    no_quick_tools()
    room_menu("DM")
    assert "Developer tools for Workshop DM" not in json.loads(app.accessible_controls())
    app.press_button("Close menu for Workshop DM")
    until("focus Lab with developer mode off", lambda: app.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
    until("Lab focus", lambda: "Lab" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "shift+F10")
    app.button_bounds("Space home")
    assert "View timeline for Lab" not in json.loads(app.accessible_controls())
    app.xdo("key", "Escape")
    app.type_message("/devtools")
    app.press_button("Send message")
    assert copy("Copy room ID") == workshop
    assert "Copy thread root ID" not in json.loads(app.accessible_controls())
    app.press_button("Developer mode: off")
    session = app.session()["session"]
    until("developer mode on the account", lambda: account_data(server, session, "im.vector.web.settings").get("developerMode") is True)
    app.press_button("Close")
    app.type_message("Roomdraft")
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    assert copy("Copy room ID") == workshop
    app.press_button("Close")
    app.xdo("key", "ctrl+alt+h")
    no_quick_tools()
    app.xdo("key", "alt+Left")
    app.see("Roomdraft", left=440)
    print("PASS: Quick settings opened developer tools for the workshop. Home and a room with developer mode off omitted the command. Back restored the workshop draft.", flush=True)
    space_timeline(app, server, session, workshop, until)
    room_menu("DM")
    app.press_button("Developer tools for Workshop DM")
    dm = copy("Copy room ID")
    assert dm != workshop and workshop == app.selected()
    app.press_button("View servers in room")
    app.see("joined")
    words = [w["text"] for w in app.words()]
    assert "2" in words and any("chatrix.test" in word for word in words), words
    app.press_button("Back to developer tools")
    state_explorer(app, server, session, dm, copy)
    settings_explorer(app, server, session, dm, until, other_user)
    app.press_button("Restore default developer mode")
    until("removed account override", lambda: "developerMode" not in account_data(server, session, "im.vector.web.settings"))
    app.press_button("Close")
    app.see("Roomdraft", left=440)
    print("PASS: /devtools copied the selected room ID. Enabling developer mode added the DM's room menu entry. It showed two joined users on chatrix.test without leaving the workshop draft. Reset removed the account override.", flush=True)

    app.click("DM", left=70, right=438)
    until("DM selected", lambda: app.selected() == dm)
    endpoint = server + "/_matrix/client/v3/rooms/" + quote(dm, safe="") + "/send/"
    def post(key, content, event_type="m.room.message"):
        with urlopen(Request(endpoint + event_type + "/" + key, json.dumps(content).encode(), {"Content-Type":"application/json",
                             "Authorization":"Bearer " + session["access_token"]}, method="PUT")) as response:
            return json.load(response)["event_id"]
    root = post("marigold", {"msgtype":"m.text", "body":"Marigold"})
    shoots = post("shoots", {"msgtype":"m.text", "body":"Shoots", "m.relates_to":{"rel_type":"m.thread",
                    "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    app.type_message("Peppermint")
    app.open_room_threads()
    app.click("Marigold", left=800)
    app.see("Shoots", left=800)
    app.type_message("/devtools", left=800)
    app.xdo("key", "Return")
    assert copy("Copy thread root ID") == root and copy("Copy room ID") == dm
    app.press_button("Close")
    app.see("Shoots", left=800)
    app.see("Peppermint", left=440, right=800)
    print("PASS: /devtools in a thread copied the exact root event ID and DM room ID. Closing it restored the thread next to the unsent room draft.", flush=True)
    bob = other_user("bob")
    bob.sign_in()
    if "Dismiss sections announcement" in json.loads(bob.accessible_controls()):
        bob.press_button("Dismiss sections announcement")
    bob.click("DM", left=70, right=438)
    bob.button_bounds("Room info: Workshop DM")
    bob.button_bounds("Choose room emoji")
    bob.type_message("/devtools")
    bob.press_button("Send message")
    bob.press_button("Explore room state")
    bob.press_button("org.chatrix.garden")
    bob.press_button("border")
    bob.press_button("Copy state event")
    assert json.loads(bob.run("xclip", "-selection", "clipboard", "-o").stdout)["content"] == {"plant":"fennel"}
    assert "Edit state event" not in json.loads(bob.accessible_controls())
    bob.press_button("Back to developer tools")
    bob.press_button("Settings explorer")
    bob.press_button("showJoinLeaves")
    bob.button_bounds("Edit Account")
    assert editors(bob) == PERSONAL_EDITORS
    def room_state(kind, content=None):
        return matrix(server, session, f"rooms/{quote(dm, safe='')}/state/{kind}/", content)
    key = "im.vector.web.settings"
    levels, shared = room_state("m.room.power_levels"), room_state(key)
    allowed = {**levels, "events":{**levels.get("events", {}), key:0}}
    room_state(key, {**shared, "hideJoinLeaves":True})
    until("live shared room default", lambda:
          "Value in this room: false" in json.loads(bob.accessible_controls("--status")))
    room_state("m.room.power_levels", allowed)
    bob.press_button("Edit Shared room")
    bob.button_bounds("Save setting value")
    bob.xdo("key", "ctrl+a", "type", "true")
    room_state("m.room.power_levels", levels)
    until("revoked shared edit", lambda: bob.accessible_controls("--can-press", "Save setting value").strip() == "false")
    assert "Shared room: false · Read only" in json.loads(bob.accessible_controls("--status"))
    assert room_state(key) == {**shared, "hideJoinLeaves":True}
    room_state("m.room.power_levels", allowed)
    until("restored shared edit", lambda: bob.accessible_controls("--can-press", "Save setting value").strip() == "true")
    assert "Shared room: false · Editable" in json.loads(bob.accessible_controls("--status"))
    bob.press_button("Save setting value")
    until("retained unsaved JSON", lambda: room_state(key) == {**shared, "hideJoinLeaves":False})
    room_state("m.room.power_levels", levels)
    room_state(key, shared)
    until("shared editor removed", lambda: editors(bob) == PERSONAL_EDITORS)
    print("PASS: Bob followed a shared default without refreshing. Losing permission locked Save. Regaining it kept his typed JSON, and revoking it again removed the shared editor.", flush=True)
    bob.press_button("Back to developer tools")
    print("PASS: the ordinary member read the owner's update but had no edit button.", flush=True)

    # The thread composer is empty; opening its tools must leave the room draft alone.
    def state_visible(device):
        return any("Heliotrope" in word["text"] for word in device.words(enlarged=True, region=(440, 1120)))
    app.type_message("/devtools", left=800)
    app.xdo("key", "Return")
    app.press_button("Show hidden events in timeline: off")
    app.press_button("Close")
    post("diagnostic-reply", {"msgtype":"org.chatrix.Verbena", "body":"Diagnostic reply",
         "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    def contains(device, name, left, right):
        return any(name.lower() in w["text"].lower() for w in device.words(enlarged=True, region=(left, right)))
    until("custom message type in the thread", lambda: contains(app, "Verbena", 800, 1120))
    assert not contains(app, "Verbena", 440, 780)
    post("edited-shoots", {"msgtype":"m.text", "body":"ReplacementFallback", "m.new_content":{"msgtype":"m.text", "body":"Nettle"},
                           "m.relates_to":{"rel_type":"m.replace", "event_id":shoots}})
    post("reaction", {"m.relates_to":{"rel_type":"m.annotation", "key":"Pollen", "event_id":shoots}}, "m.reaction")
    app.see("Nettle", left=800)
    reaction = "Remove Pollen reaction, 1"
    app.button_bounds(reaction, 800, 1120)
    assert not any(contains(app, text, 440, 1120) for text in ("ReplacementFallback", "m.reaction", "Shoots"))
    assert not app.accessible_controls("--bounds", reaction, "440", "800").strip()
    print("PASS: with hidden events shown, an edit replaced Shoots with Nettle and the thread displayed its Pollen reaction. No fallback or separate reaction event appeared.", flush=True)
    app.xdo("key", "ctrl+period")
    headers = {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"}
    peer_headers = {**headers, "Authorization":"Bearer " + bob.session()["session"]["access_token"]}
    def peer_event(kind):
        url = server + "/_matrix/client/v3/rooms/" + quote(dm, safe="") + "/send/org.chatrix." + kind + "/test"
        with urlopen(Request(url, b'{"value":12}', peer_headers, method="PUT")) as response:
            assert json.load(response)["event_id"]
    peer_event("Mimosa")
    until("custom room event visible", lambda: contains(app, "Mimosa", 440, 1120))
    ignore_url = server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/account_data/m.ignored_user_list"
    ignored = {"ignored_users":{bob.session()["session"]["user_id"]:{}}}
    with urlopen(Request(ignore_url, json.dumps(ignored).encode(), headers, method="PUT")):
        pass
    until("ignored sender's custom event hidden", lambda: not contains(app, "Mimosa", 440, 1120))
    peer_event("Wisteria")
    url = server + "/_matrix/client/v3/rooms/" + quote(dm, safe="") + "/state/org.chatrix.garden/Heliotrope"
    with urlopen(Request(url, b'{"season":"spring"}', headers, method="PUT")) as response:
        assert json.load(response)["event_id"]
    post("geranium", {"msgtype":"m.text", "body":"Geranium"})
    app.see("Geranium", left=440)
    until("visible custom state key in the room", lambda: state_visible(app))
    assert not contains(app, "Wisteria", 440, 1120) and not contains(app, "Verbena", 440, 1120)
    print("PASS: the thread showed the custom Verbena reply without adding it to the room. Ignoring the sender removed their Mimosa event and suppressed Wisteria while hidden events were enabled.", flush=True)
    laptop = other_user("laptop")
    laptop.sign_in("alice")
    if "Dismiss sections announcement" in json.loads(laptop.accessible_controls()):
        laptop.press_button("Dismiss sections announcement")
    laptop.click("DM", left=70, right=438)
    laptop.see("Geranium", left=440)
    assert not state_visible(laptop)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Geranium", left=440)
    until("same hidden state after restart", lambda: state_visible(app))
    app.see("Peppermint", left=440)
    app.click("Outside", left=70, right=438)
    until("outside room opened", lambda: app.selected() != dm)
    app.type_message("/devtools")
    app.press_button("Send message")
    app.button_bounds("Show hidden events in timeline: on")
    app.press_button("Settings explorer")
    app.press_button("showHiddenEventsInTimeline")
    app.button_bounds("Edit Device")
    assert [name for name in json.loads(app.accessible_controls()) if name.startswith("Edit ")] == ["Edit Device"]
    assert "Value: true" in json.loads(app.accessible_controls("--status"))
    app.press_button("Edit Device")
    app.click("JSON", dy=34)
    app.xdo("key", "ctrl+a", "type", "null")
    app.press_button("Save setting value")
    until("hidden events reset", lambda: "Value: false" in json.loads(app.accessible_controls("--status")))
    assert "showHiddenEventsInTimeline" not in json.loads((app.data / app.session()["store"] / "appearance.json").read_text())
    app.press_button("Back to developer tools")
    app.button_bounds("Show hidden events in timeline: off")
    app.press_button("Close")
    app.click("DM", left=70, right=438)
    app.see("Geranium", left=440)
    app.see("Peppermint", left=440)
    assert not state_visible(app)
    print("PASS: the thread toolbox revealed Heliotrope beside Geranium and kept it visible after restart. A second device saw only Geranium. Explorer null in another room removed the device key, hid the event and kept the DM draft.", flush=True)


def space_timeline(app, server, session, workshop, until):
    personal = app.config / "mods/personal-devspaces"
    shutil.copytree(app.config / "shipped/mods/spaces", personal)
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"spaces"', '"mod":"personal-devspaces"'))
    selection = app.data / app.session()["store"] / "selection.json"
    original = json.loads(selection.read_text())
    until("focus personal Lab", lambda: app.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
    until("personal Lab focused", lambda: "Lab" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "shift+F10")
    app.button_bounds("View timeline for Lab")
    app.xdo("key", "Down", "Down", "Down", "Down")
    until("space timeline entry focused", lambda: "View timeline for Lab" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    space = until("space timeline selected", lambda: app.selected() if app.selected() != workshop else None)
    app.button_bounds("Room info: Lab")
    assert json.loads(selection.read_text())["space"] == original["space"]
    endpoint = server + "/_matrix/client/v3/rooms/" + quote(space, safe="") + "/send/m.room.message/space-timeline"
    with urlopen(Request(endpoint, b'{"msgtype":"m.text","body":"SpaceMarigold"}',
                         {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                         method="PUT")) as response:
        assert json.load(response)["event_id"]
    app.see("SpaceMarigold", left=440)
    app.type_message("SpaceDraft")
    app.xdo("key", "alt+Left")
    app.see("Roomdraft", left=440)
    assert app.selected() == workshop
    app.xdo("key", "alt+Right")
    app.see("SpaceMarigold", left=440)
    app.see("SpaceDraft", left=440)
    main = personal / "main.js"
    main.write_text(main.read_text() + "\n// Reload while viewing a space timeline.\n")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds("Room info: Lab")
    app.see("SpaceMarigold", left=440)
    app.see("SpaceDraft", left=440)
    assert app.selected() == space
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Encrypted workshop")
    app.xdo("key", "Return")
    until("workshop restored after space timeline", lambda: app.selected() == workshop)
    app.see("Roomdraft", left=440)
    print("PASS: developer mode exposed Lab's timeline in a personal rail. A live message stayed in that space through sync, back/forward navigation and restart. Space and workshop drafts stayed separate.", flush=True)


def settings_explorer(app, server, session, room, until, other_user):
    user = quote(session["user_id"], safe="")
    paths = {
        "Account": f"user/{user}/account_data/im.vector.web.settings",
        "Your account in this room": f"user/{user}/rooms/{quote(room, safe='')}/account_data/im.vector.web.settings",
        "Shared room": f"rooms/{quote(room, safe='')}/state/im.vector.web.settings/",
    }
    def api(scope, value=None):
        return matrix(server, session, paths[scope], value)
    original = api("Account")
    api("Account", {**original, "org.chatrix.keep":{"nested":17}})
    for scope in ("Your account in this room", "Shared room"):
        api(scope, {"org.chatrix.keep":{"nested":17}})
    app.press_button("Settings explorer")
    # The filter sits directly above the first setting.
    x, y, _, _ = app.button_bounds("blacklistUnverifiedDevices")
    app.xdo("mousemove", "--window", app.window, x + 24, y - 25, "click", 1, "type", "showJoinLeaves")
    until("only the matching setting remains", lambda: "showReadReceipts" not in json.loads(app.accessible_controls()))
    app.press_button("showJoinLeaves")
    assert editors(app) == PERSONAL_EDITORS | {"Edit Shared room"}
    def effective(value, global_value):
        until("effective settings values", lambda: {
            "Value in this room: " + str(value).lower(), "Value: " + str(global_value).lower()
        }.issubset(set(json.loads(app.accessible_controls("--status")))))
    effective(True, True)
    for level in ("Account", "Your account in this room"):
        previous = api(level)
        api(level, {**previous, "hideJoinLeaves":True})
        effective(False, level != "Account")
        api(level, previous)
        effective(True, True)
    print("PASS: the open explorer followed account and room-account changes for the inspected DM while the encrypted workshop stayed selected.", flush=True)
    shared = api("Shared room")
    event = api("Shared room", {**shared, "hideJoinLeaves":True})["event_id"]
    effective(False, True)
    matrix(server, session, f"rooms/{quote(room, safe='')}/redact/{quote(event, safe='')}/clear-settings", {})
    effective(True, True)
    api("Shared room", shared)
    print("PASS: redacting the shared timeline default restored inheritance in the open explorer without a manual refresh.", flush=True)
    def edit(scope, value):
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
    edit("Account", "42")
    app.see("inherit")
    assert "hideJoinLeaves" not in api("Account")
    app.press_button("Cancel setting edit")
    for scope, value in (("Shared room", False), ("Account", True), ("Your account in this room", False)):
        edit(scope, str(value).lower())
        until("stored " + scope, lambda: api(scope).get("hideJoinLeaves") is (not value))
        app.button_bounds("Edit " + scope)
        effective(value, True)
    edit("Room on this device", "true")
    app.button_bounds("Edit Room on this device")
    effective(True, True)
    edit("Device", "false")
    app.button_bounds("Edit Device")
    effective(False, False)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/settings-explorer.png")
    app.press_button("Back to developer tools")
    app.press_button("Close")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Roomdraft", left=440)
    bounds = app.see("DM", left=70, right=438)
    app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
    app.press_button("Developer tools for Workshop DM")
    app.press_button("Settings explorer")
    app.press_button("showJoinLeaves")
    effective(False, False)
    for scope, expected in (("Device", True), ("Room on this device", False), ("Your account in this room", True), ("Account", False), ("Shared room", True)):
        edit(scope, "null")
        app.button_bounds("Edit " + scope)
        effective(expected, True)
    for scope in paths:
        stored = api(scope)
        assert "hideJoinLeaves" not in stored and stored["org.chatrix.keep"] == {"nested":17}, stored
    app.press_button("Back to settings list")
    app.press_button("showReadReceipts")
    assert editors(app) == PERSONAL_EDITORS
    app.press_button("Back to settings list")
    app.press_button("Notifications.alwaysShowBadgeCounts")
    effective(False, False)
    badge_key = "Notifications.alwaysShowBadgeCounts"
    previous = api("Your account in this room")
    api("Your account in this room", {**previous, badge_key:True})
    effective(True, False)
    api("Your account in this room", previous)
    effective(False, False)
    print("PASS: the DM explorer followed a personal badge override and reset without changing the global value or switching chats.", flush=True)
    assert not any(name in json.loads(app.accessible_controls()) for name in
                   ("Edit Shared room", "Edit Device", "Edit Room on this device"))
    edit("Account", "true")
    effective(True, True)
    edit("Your account in this room", "false")
    effective(False, True)
    app.press_button("Back to developer tools")
    app.press_button("Settings explorer")
    app.press_button("Notifications.alwaysShowBadgeCounts")
    effective(False, True)
    assert api("Account")["Notifications.alwaysShowBadgeCounts"] is True
    assert api("Your account in this room")["Notifications.alwaysShowBadgeCounts"] is False
    edit("Your account in this room", "null")
    effective(True, True)
    edit("Account", "null")
    effective(False, False)
    for scope in ("Account", "Your account in this room"):
        stored = api(scope)
        assert "Notifications.alwaysShowBadgeCounts" not in stored and stored["org.chatrix.keep"] == {"nested":17}, stored
    composer_keys = ("MessageComposerInput.showPollsButton", "MessageComposerInput.showStickersButton")
    for key in composer_keys:
        app.press_button("Back to settings list")
        app.press_button(key)
        assert not any(name in json.loads(app.accessible_controls()) for name in
                       ("Edit Shared room", "Edit Your account in this room", "Edit Room on this device"))
        edit("Account", "false")
        effective(False, False)
        edit("Device", "true")
        effective(True, True)
    app.press_button("Close")
    app.composer_menu()
    app.button_bounds("Create poll")
    app.button_bounds("Stickers")
    app.close_composer_menu()
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Roomdraft", left=440)
    app.composer_menu()
    app.button_bounds("Create poll")
    app.button_bounds("Stickers")
    app.close_composer_menu()
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    for key, control in zip(composer_keys, ("Create poll", "Stickers")):
        app.press_button(key)
        effective(True, True)
        assert api("Account")[key] is False
        edit("Device", "null")
        effective(False, False)
        app.press_button("Close")
        app.composer_menu()
        assert control not in json.loads(app.accessible_controls())
        app.close_composer_menu()
        app.press_button("Quick settings")
        app.press_button("Developer tools")
        app.press_button("Settings explorer")
        app.press_button(key)
        edit("Account", "null")
        effective(True, True)
        assert key not in api("Account")
        app.press_button("Back to settings list")
    assert api("Account")["org.chatrix.keep"] == {"nested":17}
    editing_keys = [
        ("MessageComposerInput.useMarkdown", "MessageComposerInput.useMarkdown", True),
        ("MessageComposerInput.suggestEmoji", "MessageComposerInput.dontSuggestEmoji", True),
        ("MessageComposerInput.autoReplaceEmoji", "MessageComposerInput.autoReplaceEmoji", False),
        ("MessageComposerInput.ctrlEnterToSend", "MessageComposerInput.ctrlEnterToSend", False),
        ("MessageComposerInput.surroundWith", "MessageComposerInput.surroundWith", False),
        ("MessageComposerInput.insertTrailingColon", "MessageComposerInput.insertTrailingColon", True),
    ]
    for key, stored, default in editing_keys:
        app.press_button(key)
        effective(default, default)
        edit("Account", "false")
        effective(False, False)
        edit("Device", "true")
        effective(True, True)
        assert api("Account")[stored] is (key != stored)
        app.press_button("Back to settings list")
    app.press_button("Close")

    shortcut_count = 0
    def send_shortcut(device, enabled):
        nonlocal shortcut_count
        shortcut_count += 1
        previous = device.selected()
        device.click("DM", left=70, right=438)
        until("DM selected for send shortcut", lambda: device.selected() == room)
        first, second = "ShortcutBirch" + str(shortcut_count), "Fir"
        def received(body):
            history = matrix(server, session, f"rooms/{quote(room, safe='')}/messages?dir=b&limit=20")
            return any(event.get("content", {}).get("body") == body for event in history["chunk"])
        x, y, _, h = device.button_bounds("Send message")
        device.xdo("mousemove", "--window", device.window, x - 40, y + h // 2, "click", 1, "type", first)
        device.xdo("key", "Return")
        if enabled:
            device.xdo("type", second)
            device.xdo("key", "ctrl+a", "ctrl+c")
            until("Enter inserted a newline", lambda:
                  device.run("xclip", "-selection", "clipboard", "-o").stdout == first + "\n" + second)
            assert not received(first)
            device.xdo("key", "ctrl+Return")
        until("send shortcut delivered one event", lambda: received(first + "\n" + second if enabled else first))
        device.xdo("key", "alt+Left")
        until("original room restored after send shortcut", lambda: device.selected() == previous)

    def editing_effects(device, draft, enabled):
        controls = json.loads(device.accessible_controls())
        assert ("Text formatting" in controls) is enabled, controls
        x, y, _, h = device.button_bounds("Send message")
        device.xdo("mousemove", "--window", device.window, x - 40, y + h // 2, "click", 1)
        device.xdo("key", "ctrl+End", "type", " :sunflower")
        if enabled:
            device.button_bounds("Insert sunflower")
        else:
            device.see("sunflower", left=440)
            assert "Insert sunflower" not in json.loads(device.accessible_controls())
        device.xdo("key", "ctrl+a", "BackSpace", "type", draft + " :) ")
        expected = draft + (" 🙂 " if enabled else " :) ")
        def copied():
            device.xdo("key", "ctrl+a", "ctrl+c")
            result = device.run("xclip", "-selection", "clipboard", "-o", check=False)
            return result.returncode == 0 and result.stdout == expected
        until("emoticon replacement in the focused draft", copied)
        device.xdo("key", "BackSpace", "type", "Bud")
        device.xdo("key", "ctrl+a", "bracketleft")
        expected = "[Bud]" if enabled else "["
        until("selection wrapping follows the device setting", copied)
        device.xdo("key", "BackSpace", "type", "@bo")
        device.press_button("Mention bob @bob:chatrix.test")
        until("mention inserted", lambda: "Mention bob @bob:chatrix.test" not in json.loads(device.accessible_controls()))
        expected = "[@bob:chatrix.test](<https://matrix.to/#/@bob:chatrix.test>)" + (": " if enabled else " ")
        until("leading mention punctuation follows the device setting", copied)
        device.xdo("key", "BackSpace", "type", draft)
        if draft:
            device.see(draft, left=440)
        send_shortcut(device, enabled)

    editing_effects(app, "Roomdraft", True)
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Developer mode on this device: on")
    app.button_bounds("Use account developer mode")
    app.button_bounds("Developer mode: on")
    app.press_button("Close")
    peer = other_user("explorer-peer")
    peer.sign_in("alice")
    if "Dismiss sections announcement" in json.loads(peer.accessible_controls()):
        peer.press_button("Dismiss sections announcement")
    editing_effects(peer, "", False)
    peer.press_button("Quick settings")
    peer.press_button("Developer tools")
    peer.button_bounds("Developer mode on this device: on")
    assert "Use account developer mode" not in json.loads(peer.accessible_controls())
    peer.press_button("Close")
    peer.xdo("key", "alt+F4")
    assert peer.app.wait(timeout=15) == 0
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Roomdraft", left=440)
    editing_effects(app, "Roomdraft", True)
    app.press_button("Quick settings")
    app.button_bounds("All settings")
    assert "Developer tools" not in json.loads(app.accessible_controls())
    app.xdo("mousemove", "--window", app.window, 470, 90, "click", 1)
    app.open_settings()
    app.press_button("Preferences")
    app.button_bounds("Developer mode: on")
    app.button_bounds("Developer mode on this device: off")
    assert api("Account")["developerMode"] is True
    app.press_button("Use account developer mode")
    app.button_bounds("Developer mode on this device: on")
    for label in ("Enable Markdown: off", "Automatically replace plain text Emoji: off",
                  "Enable Emoji suggestions while typing: off",
                   "Use account Markdown setting", "Use account emoji suggestions setting",
                   "Use account emoticon replacement setting", "Use account send shortcut setting",
                   "Require Ctrl/Cmd + Enter to send: off",
                   "Surround selected text when typing special characters: off",
                   "Insert a colon after mentions at the start of a message: off",
                   "Use account selection wrapping setting", "Use account mention punctuation setting"):
        app.button_bounds(label)
    app.press_button("Back to chat")
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    app.press_button("developerMode")
    effective(True, True)
    edit("Device", "false")
    effective(False, False)
    edit("Device", "null")
    effective(True, True)
    app.press_button("Back to settings list")
    print("PASS: the toolbox hid developer tools on one device across restart. A second device kept Quick settings access. Preferences and explorer resets restored account behavior and the draft survived.", flush=True)
    for key, _, _ in editing_keys:
        app.press_button(key)
        effective(True, True)
        edit("Device", "null")
        effective(False, False)
        app.press_button("Back to settings list")
    app.press_button("Close")
    editing_effects(app, "Roomdraft", False)
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    for key, stored, default in editing_keys:
        app.press_button(key)
        edit("Account", "null")
        effective(default, default)
        assert stored not in api("Account")
        app.press_button("Back to settings list")
    assert api("Account")["org.chatrix.keep"] == {"nested":17}
    app.press_button("Back to developer tools")
    print("PASS: explorer Markdown, emoji autocomplete and emoticon replacement followed device overrides across restart. A second device kept the disabled account values. Resetting device overrides changed the native editor; account resets restored each default without losing the draft or unrelated fields.", flush=True)
    print("PASS: the device send shortcut survived restart. Enter inserted a newline and Ctrl+Enter sent it; a second device and the reset device sent with Enter. Preferences kept the account choice separate and the original draft survived.", flush=True)
    print("PASS: device overrides wrapped selected text and added leading-mention punctuation before and after restart. A second device and device reset kept both account choices off; Preferences separated the choices and account reset restored each default.", flush=True)
    print("PASS: explorer composer controls followed device over account precedence across restart. Resetting the device hid each toolbar button; resetting the account restored it and kept unrelated fields and the draft.", flush=True)
    print("PASS: Settings explorer filtered timeline keys, rejected non-boolean JSON, wrote all five scopes and restored device values after restart. Null removed overrides while preserving nested data. Receipts omitted shared-room editing.", flush=True)
    print("PASS: the compatibility badge-count key exposed only account and personal-room scopes. Reopening kept both values; resetting restored inheritance without removing unrelated nested fields.", flush=True)


def state_explorer(app, server, session, room, copy):
    kind = "org.chatrix.garden"
    url = server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state/" + kind + "/"
    headers = {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"}
    def put(key, value):
        with urlopen(Request(url + key, json.dumps(value).encode(), headers, method="PUT")) as response:
            return json.load(response)["event_id"]
    first = put("border", {"plant":"lavender"})
    second = put("border", {"plant":"thyme"})
    put("retired", {})
    app.press_button("Explore room state")
    app.press_button(kind)
    app.press_button("Show empty content: on")
    assert "retired" not in json.loads(app.accessible_controls())
    app.press_button("border")
    source = json.loads(copy("Copy state event"))
    assert source["type"] == kind and source["state_key"] == "border"
    assert source["event_id"] == second and source["content"] == {"plant":"thyme"}
    if source.get("unsigned", {}).get("replaces_state"):
        app.press_button("Previous state event")
        previous = json.loads(copy("Copy state event"))
        assert previous["event_id"] == first and previous["content"] == {"plant":"lavender"}
        app.press_button("Newer state event")
    app.press_button("Back to state keys")
    app.press_button("Show empty content: off")
    app.press_button("retired")
    assert json.loads(copy("Copy state event"))["content"] == {}
    app.press_button("Back to state keys")
    app.press_button("border")
    app.press_button("Edit state event")
    def replace(text):
        app.click("content", dy=38)
        app.xdo("key", "ctrl+a", "type", text)
    replace("{")
    app.press_button("Send state event")
    app.see("Invalid")
    replace('{"plant":"sage"}')
    stale = put("border", {"plant":"basil"})
    app.press_button("Send state event")
    app.see("Refresh")
    app.press_button("Cancel edit")
    app.press_button("Back to state keys")
    app.press_button("Back to event types")
    app.press_button("Refresh room state")
    app.press_button(kind)
    app.press_button("border")
    assert json.loads(copy("Copy state event"))["event_id"] == stale
    app.press_button("Edit state event")
    replace('{"plant":"fennel"}')
    app.press_button("Send state event")
    saved = copy("Copy sent event ID")
    app.press_button("View sent event")
    current = json.loads(copy("Copy state event"))
    assert current["event_id"] == saved and current["content"] == {"plant":"fennel"}, (saved, current)
    app.press_button("Back to developer tools")
    print("PASS: the room state explorer showed a custom event type and both state keys. Hiding empty content removed only the retired key. Copied JSON matched the latest event ID and content.", flush=True)
    print("PASS: the state editor rejected invalid JSON and a stale source. After refresh, sending changed only the selected state key. View sent event showed the new Matrix event ID and content.", flush=True)

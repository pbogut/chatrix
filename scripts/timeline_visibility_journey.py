"""Exercise a room visibility row against the timeline used by its journey."""
import json
from urllib.error import HTTPError
from urllib.parse import quote

from devtools_journey import matrix
from session_record_journey import account_data


def open_dm(laptop):
    laptop.login("alice")
    laptop.click("Close", left=800)
    laptop.click("DM", left=70, right=438)
    laptop.button_bounds("Room info: Workshop DM")


def room_overrides(app, server, until, row, key, check_timeline):
    session = app.session()["session"]
    room = app.selected()
    event = "im.vector.web.settings"
    state = f"rooms/{quote(room, safe='')}/state/{event}/"
    account = account_data(server, session, event)
    personal = account_data(server, session, event, room=room)
    try:
        shared = matrix(server, session, state)
    except HTTPError as error:
        if error.code != 404:
            raise
        shared = {}
    assert key not in account and key not in personal and key not in shared
    shared["fixture"] = {"keep":"shared"}
    personal["fixture"] = {"keep":"personal"}
    matrix(server, session, state, shared)
    account_data(server, session, event, personal, room=room)
    hide = key.startswith("hide")
    local = app.data / app.session()["store"] / "appearance.json"

    def check_storage():
        assert matrix(server, session, state) == shared
        assert account_data(server, session, event, room=room) == personal
        assert account_data(server, session, event) == account

    def selected(choice):
        other = "Show" if choice != "Show" else "Hide"
        until(f"{choice} selected for {row}", lambda:
              app.accessible_controls("--can-press", choice + ": " + row).strip() == "false"
              and app.accessible_controls("--can-press", other + ": " + row).strip() == "true")

    def edit(scope, choice):
        if scope == "device":
            app.open_settings()
            app.press_button("Preferences")
            app.press_button("Device timeline overrides")
        else:
            app.press_button("Open room settings")
            app.press_button("Timeline visibility")
            if scope == "shared":
                app.press_button("Edit shared room defaults")
            elif scope == "roomDevice":
                app.press_button("Edit overrides for this room on this device")
            else:
                app.press_button("Edit shared room defaults")
                selected("Hide")
                app.press_button("Edit overrides for this room on this device")
                selected("Inherit")
                app.press_button("Edit my room overrides")
                selected("Hide" if key in personal else "Inherit")
                check_storage()
        app.press_button(choice + ": " + row)
        selected(choice)
        value = {"Inherit":None, "Show":not hide, "Hide":hide}[choice]
        if scope in ("shared", "personal"):
            target = shared if scope == "shared" else personal
            if value is None:
                del target[key]
            else:
                target[key] = value
        else:
            appearance = json.loads(local.read_text())
            target = appearance["timeline"] if scope == "device" else appearance.get("roomTimelines", {}).get(room, {})
            assert target.get(key) is value, target
        check_storage()
        app.press_button("Back to chat")
        app.button_bounds("Send message")

    # Each probe checks this desktop and a second device on the same account.
    edit("shared", "Hide")
    check_timeline(False, False)
    account[key] = not hide
    account_data(server, session, event, account)
    check_timeline(True, True)
    edit("personal", "Hide")
    check_timeline(False, False)
    edit("roomDevice", "Show")
    check_timeline(True, False)
    edit("device", "Hide")
    check_timeline(False, False)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds("Room info: Workshop DM")
    check_timeline(False, False)
    edit("device", "Inherit")
    check_timeline(True, False)
    edit("roomDevice", "Inherit")
    check_timeline(False, False)
    edit("personal", "Inherit")
    check_timeline(True, True)
    del account[key]
    account_data(server, session, event, account)
    check_timeline(False, False)
    edit("shared", "Inherit")
    check_timeline(True, True)
    print(f"PASS: {row} followed device, room device, personal room, account and shared room choices. Restart and each reset kept the other settings.", flush=True)

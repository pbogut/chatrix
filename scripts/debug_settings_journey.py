"""Verify the device debug switches against Chatrix's actual console output."""
import json
import os

from session_record_journey import account_data


def run(alice, other_device, server, until):
    def diagnostics(device):
        return [line for line in device.console.read_text().splitlines() if "chatrix::debug" in line]

    def logged(text):
        until(text, lambda: any(text in line for line in diagnostics(alice)))

    def send_effect(device, text):
        device.type_room_draft("/confetti " + text)
        device.press_button("Send message")
        try:
            until("visible confetti", lambda: device.color_area((252,83,125), "660x555+442+85") > 30, timeout=6)
        except AssertionError:
            device.run("import", "-window", device.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/effect.png")
            print("Effect failure:", os.environ["CHATRIX_TEST_ARTIFACTS"], diagnostics(device)[-8:], flush=True)
            print(device.accessible_controls("--text"), flush=True)
            raise
        device.see(text, left=440)

    alice.sign_in()
    alice.enable_device_tools()
    assert not diagnostics(alice)
    keys = ["debug_scroll_panel", "debug_timeline_panel", "debug_animation", "debug_registration"]
    def room_settings():
        return account_data(server, alice.session()["session"], "im.vector.web.settings", room=alice.selected())
    original = room_settings()
    alice.press_button("Quick settings")
    alice.press_button("Developer tools")
    alice.press_button("Settings explorer")
    alice.button_bounds(keys[0])
    alice.xdo("type", "sHoWjOiN")
    until("focused filter", lambda: keys[0] not in json.loads(alice.accessible_controls()))
    alice.press_button("Edit setting: showJoinLeaves")
    alice.button_bounds("Edit Shared room")
    alice.press_button("Edit Your account in this room")
    alice.button_bounds("Cancel setting edit")
    statuses = set(json.loads(alice.accessible_controls("--status")))
    assert {"Scope: Your account in this room", "Type: boolean · Default: true · Inverse of hideJoinLeaves",
            "Your account in this room: null · Editable", "Shared room: null · Editable",
            "Deployment: null · Read only"} <= statuses, statuses
    alice.xdo("key", "ctrl+a", "type", "false")
    alice.press_button("Cancel setting edit")
    alice.press_button("Edit Your account in this room")
    alice.button_bounds("Cancel setting edit")
    assert room_settings() == original
    alice.press_button("Cancel setting edit")
    alice.see("overrides")
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/setting-levels.png")
    alice.xdo("windowsize", "--sync", alice.window, 640, 740)
    until("narrow room controls", lambda: alice.button_bounds("Edit Shared room")[0] < 640)
    x, y, w, h = alice.button_bounds("Edit Your account in this room")
    assert 0 < x < x+w <= 640 and 0 < y < y+h < 740, (x, y, w, h)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/setting-levels-narrow.png")
    alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
    alice.button_bounds("Cancel setting edit")
    assert "Scope: Your account in this room" in json.loads(alice.accessible_controls("--status"))
    alice.press_button("Cancel setting edit")
    alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
    alice.press_button("Back to settings list")
    alice.button_bounds("showJoinLeaves")
    assert keys[0] not in json.loads(alice.accessible_controls())
    alice.xdo("key", "ctrl+a", "type", "Performance.addSend")
    timing = "Performance.addSendMessageTimingMetadata"
    alice.button_bounds(timing)
    assert "Edit setting: " + timing not in json.loads(alice.accessible_controls())
    alice.xdo("key", "Return")
    alice.button_bounds("Back to settings list")
    assert "Deployment: null · Read only" in json.loads(alice.accessible_controls("--status"))
    alice.press_button("Back to settings list")
    alice.button_bounds(timing)
    for key, summary in (("fontSizeDelta", "Type: integer · Default: 0 · Range: -7 to 20"),
                         ("Images.size", 'Type: enum · Default: "normal" · Choices: "normal", "large"')):
        alice.xdo("key", "ctrl+a", "type", key)
        alice.button_bounds(key)
        alice.xdo("key", "Return")
        alice.button_bounds("Back to settings list")
        assert summary in json.loads(alice.accessible_controls("--status"))
        alice.press_button("Back to settings list")
        alice.button_bounds(key)
    print("PASS: the explorer showed the inverse field, separate room and global overrides, read-only deployment, integer bounds and enum choices before saving.", flush=True)
    alice.xdo("key", "ctrl+a", "type", "debug_timeline")
    until("only the timeline switch", lambda:
          set(keys).intersection(json.loads(alice.accessible_controls())) == {keys[1]})
    x, y, w, h = alice.button_bounds("Edit setting: " + keys[1])
    assert 0 < x < x+w <= 1120 and 0 < y < y+h < 740, (x, y, w, h)
    # AT-SPI can expose the new button before X11 paints the filtered list.
    until("painted timeline switch beside Edit", lambda: y <= int(alice.see(keys[1], buttons=True)["top"]) < y+h)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/filtered-settings.png")
    alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
    alice.button_bounds("Save setting value")
    alice.xdo("key", "ctrl+a", "type", "true")
    alice.press_button("Save setting value")
    until("debug switch saved directly", lambda: "Value: true" in json.loads(alice.accessible_controls("--status")))
    alice.press_button("Close")
    print("PASS: the explorer focused and restored the filter, offered a scope choice for joins, opened the sole read-only result with Enter and edited debug_timeline_panel directly.", flush=True)
    for key in keys:
        if key != keys[1]:
            alice.edit_device_only(key, True, "true", invalid=1 if key == keys[0] else None, error_word="true")
    alice.click("DM", left=70, right=438)
    alice.button_bounds("Room info: Workshop DM")
    logged("timeline: subscribed")
    logged("scroll: visible")
    send_effect(alice, "Marigold")
    logged("animation: started")
    logged("animation: finished")
    assert any("changes," in line for line in diagnostics(alice))
    print("PASS: the explorer rejected a number. Switching rooms logged the visible range and row count. The confetti message logged timeline changes and animation start and finish.", flush=True)

    laptop = other_device()
    laptop.sign_in("alice")
    laptop.click("DM", left=70, right=438)
    laptop.button_bounds("Room info: Workshop DM")
    send_effect(laptop, "Lupine")
    assert not diagnostics(laptop)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    before = len(diagnostics(alice))
    alice.start()
    alice.button_bounds("Room info: Workshop DM")
    until("timeline logging restored", lambda: any("timeline: subscribed" in line for line in diagnostics(alice)[before:]))
    # A cached room can open before the first sync. Its backlog does not animate.
    laptop.type_room_draft("Primrose")
    laptop.press_button("Send message")
    alice.see("Primrose", left=440)
    for key in keys[:3]:
        alice.edit_device_only(key, None, "false")
    window = alice.data / "window.json"
    saved = json.loads(window.read_text())
    assert saved["debug_registration"] and not any(key in saved for key in keys[:3])
    before = diagnostics(alice)
    send_effect(alice, "Hibiscus")
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.button_bounds("Room info: Encrypted workshop")
    assert diagnostics(alice) == before
    print("PASS: the same account on a second device stayed quiet. Restart kept diagnostics. Reset stopped logging room changes and visible animations while keeping registration diagnostics.", flush=True)

    session = alice.session()["session"]
    alice.open_settings()
    alice.press_button("Sign out")
    alice.press_button("Confirm sign out of this device")
    alice.press_button("Create account")
    alice.button_bounds("Back to sign in")
    alice.click("Homeserver", 28)
    alice.xdo("key", "ctrl+a", "type", server)
    alice.xdo("key", "ctrl+a", "ctrl+c")
    until("registration homeserver", lambda:
          alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == server)
    alice.press_button("Continue")
    for field, value in [("Username", "orchid"), ("Password", "Fig-flower-39"), ("Repeat", "Fig-flower-39")]:
        alice.click(field, 28)
        alice.xdo("type", value)
    alice.click("Register", buttons=True)
    logged("registration: start")
    logged("registration: complete")
    alice.button_bounds("Quick settings")
    for value in ["Marigold", "Hibiscus", "Lupine", "Primrose", "orchid", "Fig-flower-39", session["access_token"],
                  session["user_id"], session["device_id"]]:
        assert all(value not in line for line in diagnostics(alice))
    print("PASS: after sign-out the console recorded registration stages. Debug entries omitted message bodies, credentials and account and device IDs.", flush=True)

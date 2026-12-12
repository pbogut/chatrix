"""Verify the device debug switches against Chatrix's actual console output."""
import json
import os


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
    for key in keys:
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
    alice.press_button("All")
    alice.click("Encrypted", left=70, right=438)
    alice.button_bounds("Room info: Encrypted workshop")
    assert diagnostics(alice) == before
    print("PASS: the same account on a second device stayed quiet. Restart kept diagnostics. Reset stopped logging room changes and visible animations while keeping registration diagnostics.", flush=True)

    session = alice.session()["session"]
    alice.open_settings()
    alice.press_button("Sign out")
    alice.press_button("Confirm sign out of this device")
    alice.press_button("Create account")
    alice.click("Homeserver", 28)
    alice.xdo("key", "ctrl+a", "type", server)
    alice.click("Continue", buttons=True)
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

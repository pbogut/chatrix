"""Exercise the rail account menu with keyboard, pointer and a personal mod."""
import json
import os
import shutil
import subprocess
from pathlib import Path


def run(app, until):
    app.login()
    app.type_message("Marigold")
    room = app.selected()

    def focused(label):
        try:
            until("focus on " + label, lambda: label in json.loads(app.accessible_controls("--focused")))
        except AssertionError:
            print("Focus:", app.accessible_controls("--focused"), "Controls:", app.accessible_controls(), flush=True)
            app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "account-menu-failure.png"))
            raise

    def focus(label):
        until("focusable " + label, lambda: app.accessible_controls("--focus-if-present", label).strip() == "focused")
        focused(label)

    def closed():
        until("account menu closed", lambda: "Welcome home" not in json.loads(app.accessible_controls()))

    selection = app.data / app.session()["store"] / "selection.json"
    assert "All" not in json.loads(app.accessible_controls())
    for key in ("Return", "space"):
        focus("Home")
        app.xdo("key", "shift+F10")
        focused("Show all rooms in Home: off")
        app.xdo("key", "Down")
        focused("All rooms")
        app.xdo("key", key)
        until("all rooms without changing Home settings", lambda: json.loads(selection.read_text())["space"] == "")
        app.button_bounds("Encrypted workshop", 68, 440)
        focus("Home")
        app.xdo("key", key)
        until("Home selected with " + key, lambda: json.loads(selection.read_text())["space"] == "home-space")
        until("Home excludes the space child again", lambda: not app.accessible_controls(
            "--bounds", "Encrypted workshop", "68", "440").strip())
        assert not any(name.startswith("Show all rooms in Home:") for name in json.loads(app.accessible_controls()))
    app.xdo("key", "shift+F10")
    focused("Show all rooms in Home: off")
    app.xdo("key", "Escape")
    focused("Home")
    x, y, w, h = app.button_bounds("Home")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 3)
    focused("Show all rooms in Home: off")
    app.xdo("key", "Return")
    app.button_bounds("All chats")
    focus("All chats")
    app.xdo("key", "Menu")
    focused("Show all rooms in Home: on")
    assert "All rooms" not in json.loads(app.accessible_controls())
    app.xdo("key", "space")
    app.button_bounds("Home")
    app.see("Marigold", left=440)
    assert app.selected() == room
    print("PASS: Enter and Space selected Home. Shift+F10 and Menu opened its context menu with the choice focused; Escape restored Home. Enter and Space changed the choice without changing the chat or draft.", flush=True)

    focus("Account menu")
    app.xdo("key", "Return")
    focused("My profile")
    assert "Manage account" not in json.loads(app.accessible_controls())
    assert "Feedback" not in json.loads(app.accessible_controls())
    for key, label in [("Up", "All settings"), ("Down", "My profile"),
                       ("Down", "Welcome home"), ("End", "All settings"), ("Home", "My profile")]:
        app.xdo("key", key)
        focused(label)
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "account-menu.png"))
    app.xdo("key", "Escape")
    closed()
    focused("Account menu")
    app.xdo("key", "space")
    focused("My profile")
    app.xdo("key", "End")
    focused("All settings")
    app.xdo("key", "Return")
    app.see("Preferences", buttons=True)
    app.press_button("Back to chat")
    app.see("Marigold", left=440)
    app.type_message("")
    app.xdo("key", "ctrl+grave")
    focused("My profile")
    app.xdo("key", "Escape")
    closed()
    app.xdo("key", "End")
    app.xdo("type", "!")
    app.see("Marigold!", left=440)

    x, y, w, h = app.button_bounds("Account menu")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    focused("My profile")
    app.press_button("My profile")
    app.press_button("Close profile")
    app.press_button("Account menu")
    app.press_button("Security & Privacy")
    until("direct Security & Privacy page", lambda: app.accessible_controls("--can-press", "Moderation and safety").strip() == "true")
    app.press_button("Back to chat")
    app.press_button("Account menu")
    app.press_button("Link new device")
    app.see("supported")
    assert "Sign in on the new device, then verify it from Sessions." in json.loads(app.accessible_controls("--status"))
    assert app.accessible_controls("--can-press", "Show QR code").strip() == "false"
    until("Sessions for a server without QR login", lambda: app.accessible_controls("--can-press", "Refresh sessions").strip() == "true")
    app.press_button("Back to settings")
    app.press_button("Back to chat")
    print("PASS: Account-menu shortcuts opened Security & Privacy and Sessions. A homeserver without QR login showed sign-in and verification instructions.", flush=True)
    app.press_button("Account menu")
    app.press_button("Welcome home")
    app.see("Welcome", left=440)
    app.all_rooms()
    app.click("Encrypted", left=70, right=438)
    until("original room", lambda: app.selected() == room)
    app.see("Marigold!", left=440)

    app.xdo("mousemove", "--window", app.window, 560, 400)
    x, y, w, h = app.button_bounds("Expand spaces")
    assert (y, w, h) == (19, 18, 18) and x + w <= 68, (x, y, w, h)
    def toggle_visible():
        return app.color_area((16, 19, 23), f"{w}x{h}+{x}+{y}") < 200
    until("toggle hidden away from the rail", lambda: not toggle_visible())
    app.xdo("mousemove", "--window", app.window, 26, 90)
    until("hovering Home revealed the toggle", toggle_visible)
    app.xdo("mousemove", "--window", app.window, 560, 400)
    until("leaving the rail hid the toggle", lambda: not toggle_visible())
    focus("Expand spaces")
    until("keyboard focus revealed the toggle", toggle_visible)
    app.xdo("key", "Return")
    app.button_bounds("Collapse spaces")
    print("PASS: hovering Home or focusing Expand spaces revealed the rail toggle. Enter expanded the rail.", flush=True)
    focus("Account menu")
    app.xdo("key", "Return")
    focused("My profile")
    app.xdo("key", "Escape")
    closed()
    app.press_button("Collapse spaces")
    personal = app.config / "mods/personal-spaces"
    shutil.copytree(app.config / "shipped/mods/spaces", personal)
    main = personal / "main.js"
    main.write_text(main.read_text().replace('"Account menu"', '"Personal account menu"'))
    layout = app.config / "layout.json"
    original = layout.read_text()
    replacement = original.replace('"mod":"spaces"', '"mod":"personal-spaces"')
    assert replacement != original
    layout.write_text(replacement)
    focus("Personal account menu")
    app.xdo("key", "Return")
    focused("My profile")
    app.xdo("key", "Escape")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        app.start()
        app.see("Marigold!", left=440)
        focus("Personal account menu")
        app.xdo("key", "space")
        focused("My profile")
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    app.xdo("key", "End")
    focused("All settings")
    app.xdo("key", "space")
    app.see("Preferences", buttons=True)
    app.press_button("Back to chat")
    app.see("Marigold!", left=440)
    focus("Quick settings")
    app.xdo("key", "Return")
    focus("All settings")
    app.xdo("key", "space")
    app.see("Preferences", buttons=True)
    app.press_button("Back to chat")
    app.see("Marigold!", left=440)
    print("PASS: Account menu opened with Enter, Space, shortcut, pointer and its accessible action. Arrow/Home/End navigation, profile, Home and settings worked. Escape restored focus. Expanded and personal rails kept the draft across hot reload and offline restart. Quick settings also activated its focused button with Space.", flush=True)

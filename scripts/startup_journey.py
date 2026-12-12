import json
from pathlib import Path
import subprocess


def run(app, root, until, stop):
    xdg = Path(app.env["XDG_CONFIG_HOME"])
    entry = xdg / "autostart/org.chatrix.Chatrix.desktop"
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
    app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1, "type", "Primrose")
    device = app.session()["session"]["device_id"]

    def choose(label):
        app.open_settings()
        app.press_button("Preferences")
        app.press_button("Open when you log in: " + label)
        if label == "No":
            until("disabled autostart", lambda: not entry.exists())
        else:
            until("saved desktop entry", lambda: entry.exists() and (" --minimised" in entry.read_text()) == (label == "Minimised"))
            app.run("desktop-file-validate", str(entry))
        app.press_button("Back to chat")
        app.see("Primrose")

    def end_session():
        window = app.window
        app.xdo("key", "alt+F4")
        until("session window closed", lambda: app.run("xprop", "-id", window, check=False).returncode != 0)
        if app.app is not None:
            assert app.app.wait(timeout=15) == 0
        app.app = None

    def login(mode):
        display = subprocess.Popen(["Xvfb", "-displayfd", "1", "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
                                   stdout=subprocess.PIPE, text=True)
        app.cleanup.callback(stop, display)
        app.env["DISPLAY"] = ":" + display.stdout.readline().strip()
        # Openbox runs its XDG autostart phase after mapping the desktop.
        completed = root / ("login-" + mode)
        script = completed.with_suffix(".sh")
        script.write_text('#!/bin/sh\n/usr/lib/openbox/openbox-xdg-autostart OPENBOX && touch "$CHATRIX_LOGIN_READY"\n')
        script.chmod(0o700)
        manager = subprocess.Popen(["openbox", "--sm-disable", "--startup", str(script)],
                                   env={**app.env, "CHATRIX_LOGIN_READY":str(completed)})
        app.cleanup.callback(stop, manager)
        until("desktop autostart finished", completed.exists)
        def windows():
            return app.run("xdotool", "search", "--class", "^chatrix$", check=False).stdout.split()
        if mode == "No":
            assert not windows()
            return
        app.window = until("Chatrix started by Openbox", windows)[-1]
        def hidden():
            return "_NET_WM_STATE_HIDDEN" in app.run("xprop", "-id", app.window, "_NET_WM_STATE").stdout
        if mode == "Minimised":
            until("login minimised the window", hidden)
        else:
            until("window visible after login", lambda: app.run("xdotool", "search", "--onlyvisible", "--class", "^chatrix$", check=False).returncode == 0)
            assert not hidden()
        app.xdo("windowactivate", "--sync", app.window)
        until("restored window is drawable", lambda: "Map State: IsViewable" in app.run("xwininfo", "-id", app.window).stdout and not hidden())
        until("restored session shows the composer", lambda: "Send message" in json.loads(app.accessible_controls()))
        app.see("Primrose")
        assert app.session()["session"]["device_id"] == device
        print(f"PASS: Openbox launched Chatrix {mode} with the saved device and draft.", flush=True)

    assert not entry.exists()
    app.enable_device_tools()
    choose("Minimised")
    choose("No")
    for mode, value in [("Yes", "enabled"), ("Minimised", "minimised"), ("No", None)]:
        app.edit_setting("Electron.autoLaunch", "Platform", value, value or "disabled", ("Platform",),
                         invalid="minimized" if mode == "Yes" else None)
        if value:
            app.run("desktop-file-validate", str(entry))
        else:
            assert not entry.exists()
        end_session()
        login(mode)
    print("PASS: Preferences and the explorer changed the same Linux startup entry. Openbox opened the chat for enabled, started it iconified for minimised and opened no window after reset. Restoring kept the device and Primrose draft.", flush=True)

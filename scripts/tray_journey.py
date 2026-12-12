"""Use snixembed and trayer on a private X display and session bus."""
import json
import re
import subprocess


def run(app, until, stop):
    def launch(*args):
        process = subprocess.Popen(args, env=app.env)
        app.cleanup.callback(stop, process)
        return process

    def service():
        return "org.kde.StatusNotifierItem-" + str(app.app.pid) + "-"

    def has_item():
        return service() in app.run("gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
            "--object-path", "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ListNames").stdout

    def listed():
        return app.window in app.run("xdotool", "search", "--onlyvisible", "--pid", str(app.app.pid), check=False).stdout.split()

    def close():
        app.run("wmctrl", "-ic", hex(int(app.window)))

    def find_icon():
        # snixembed embeds one GtkStatusIcon in trayer. Use the actual icon
        # bounds, since the panel shrinks to one pixel when it has no items.
        tree = app.run("xwininfo", "-root", "-tree").stdout
        return next((m for line in tree.splitlines() if "snixembed" in line.lower()
                     and (m := re.search(r"(\d+)x(\d+)[+-]\d+[+-]\d+\s+\+(\d+)\+(\d+)", line))
                     and int(m[1]) >= 12 and int(m[3]) > 1120), None)

    def icon():
        try:
            return until("visible Chatrix tray icon", find_icon)
        except AssertionError:
            print("Chatrix exit:", app.app.poll(), "tray service:", has_item(),
                  app.run("xwininfo", "-root", "-tree").stdout, flush=True)
            raise

    def tray_click(button=1):
        m = icon()
        app.xdo("mousemove", int(m[3]) + int(m[1]) // 2, int(m[4]) + int(m[2]) // 2, "click", button)

    def menu_item(label):
        tray_click(3)
        until("tray menu: " + label, lambda: app.run("/usr/bin/python3", "scripts/accessible-controls.py",
            str(watcher.pid), "--menu-item", label, check=False).stdout.strip() == "pressed")

    def preferences():
        app.open_settings()
        app.press_button("Preferences")

    label = "Show tray icon and minimise to it on close: "
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
    app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1, "type", "TrayGarden")
    session = app.session()["session"]["device_id"]
    app.see("TrayGarden", left=440)
    close()
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("TrayGarden", left=440)
    launch("trayer", "--edge", "bottom", "--align", "right", "--widthtype", "request", "--height", "32",
           "--SetPartialStrut", "false")
    watcher = launch("snixembed")
    icon()
    close()
    until("window withdrawn after close", lambda: not listed())
    assert app.app.poll() is None
    tray_click()
    until("tray reopened window", listed)
    app.see("TrayGarden", left=440)
    tray_click()
    until("tray hid focused window", lambda: not listed())
    stop(watcher)
    until("window restored after losing the tray host", listed)
    watcher = launch("snixembed")
    icon()
    preferences()
    app.press_button(label + "on")
    until("tray unregistered", lambda: not has_item())
    app.press_button("Back to chat")
    close()
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("TrayGarden", left=440)
    preferences()
    app.button_bounds(label + "off")
    assert not has_item()
    app.press_button(label + "off")
    icon()
    app.press_button("Back to chat")
    assert app.session()["session"]["device_id"] == session
    close()
    until("window withdrawn before tray quit", lambda: not listed())
    menu_item("Quit")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("TrayGarden", left=440)
    close()
    until("reenabled tray survived restart", lambda: not listed())
    menu_item("Show/Hide")
    until("Show/Hide restored window from the tray menu", listed)
    app.see("TrayGarden", left=440)
    print("PASS: close quit without a tray host. With the host running it hid the window. Clicking the icon restored the draft and losing the host restored the hidden window. Off and on each survived restart. The tray menu's Quit ended the process and Show/Hide restored the chat.", flush=True)
    app.enable_device_tools()
    key = "Electron.showTrayIcon"
    app.edit_setting(key, "Platform", False, "false", ("Platform",))
    until("explorer unregistered tray", lambda: not has_item())
    close()
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("TrayGarden", left=440)
    preferences()
    app.button_bounds(label + "off")
    assert not has_item()
    app.press_button("Back to chat")
    app.edit_setting(key, "Platform", None, "true", ("Platform",))
    icon()
    close()
    until("default close hides the window", lambda: not listed())
    tray_click()
    until("tray reopened after reset", listed)
    app.see("TrayGarden", left=440)
    print("PASS: disabling the tray in the explorer survived restart. Reset registered the icon again and restored hide on close without losing the draft.", flush=True)

"""Watch the same account's recovery changes in two settings windows."""
import json
import os
from pathlib import Path
import signal
import subprocess
from threading import Event

from room_loading_journey import matrix_proxy


COLORS = {"Light": "d51928", "Dark": "fd3e3c"}


def measure(image, theme, width, bounds, missing):
    x, y, w, h = bounds
    assert (w, h) == (220 if width == 1120 else 40, 40), bounds
    data = subprocess.check_output(["convert", image, "-crop", f"{w}x{h}+{x}+{y}", "-depth", "8", "rgb:-"])
    # Keep the subpixel antialiasing of the label out of the circle bounds.
    red = [(i % w, i // w) for i in range(w * h) if i % w >= w - 32 and data[3*i] - data[3*i+1] > 60]
    assert bool(red) == missing, (image, bounds, len(red))
    if missing:
        xs, ys = zip(*red)
        dot = min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        offset = 3 * ((dot[1] + 4) * w + dot[0] + 4)
        color = data[offset:offset+3].hex()
        print(image.name, "tab", bounds, "dot", (x + dot[0], y + dot[1]), color, flush=True)
        assert dot == ((196, 16, 8, 8) if width == 1120 else (28, 4, 8, 8)), dot
        assert color == COLORS[theme] and 44 <= len(red) < 64, (color, len(red))
        assert data.count(bytes.fromhex(color)) >= 30, "tab border obscured the dot"


def element(page, output, restarted=False):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    # The first-run reminder can arrive underneath the open user menu.
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_role("tab", name="Appearance").click()
    tab = dialog.get_by_role("tab", name="Encryption", exact=True)
    stages = ("restarted", "deleted") if restarted else ("missing", "setup", "rotated")
    previous = None
    for stage in stages:
        missing = stage in ("missing", "deleted")
        if not missing:
            # Wait for rotation itself even though it leaves the dot hidden.
            previous = page.wait_for_function("""previous => {
                const id = window.mxMatrixClientPeg.get().getAccountData("m.secret_storage.default_key")?.getContent().key;
                return id && id !== previous && id;
            }""", arg=previous, timeout=120000)
        page.wait_for_function("""missing => document.querySelectorAll(
            '.mx_UserSettingsDialog .mx_SettingsDialog_tabLabelsAlert').length === Number(missing)""",
            arg=missing, timeout=120000)
        for theme in COLORS:
            dialog.get_by_text(theme, exact=True).click()
            expect(dialog.get_by_role("radio", name=theme, exact=True)).to_be_checked()
            for width in (1120, 640):
                page.set_viewport_size({"width":width, "height":740})
                expect(tab).to_have_attribute("aria-selected", "false")
                expect(tab).to_have_css("width", "220px" if width == 1120 else "40px")
                expect(tab).to_be_visible()
                bounds = tab.evaluate("""tab => {
                    const {x, y, width, height} = tab.getBoundingClientRect();
                    return [x, y, width, height].map(Math.round);
                }""")
                image = output / f"element-{stage}-{theme}-{width}.png"
                page.screenshot(path=image, animations="disabled")
                measure(image, theme, width, bounds, missing)
            page.set_viewport_size({"width":1120, "height":740})
        (Path(os.environ["CHATRIX_RECOVERY_DIR"]) / stage).touch()


class Indicator:
    def __init__(self, app, server, root, until, cleanup):
        self.app, self.root, self.until = app, root, until
        self.output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
        self.offline = Event()
        self.probes = []

        def intercept(path, body):
            if path.endswith(("/account_data/m.secret_storage.default_key", "/room_keys/version")):
                self.probes.append(path)
            if self.offline.is_set() and path.endswith(("/sync", "/account_data/m.secret_storage.default_key")):
                return {"errcode":"M_UNKNOWN", "error":"Unavailable"}

        self.url = matrix_proxy(server, cleanup, intercept)
        app.login("alice", self.url)
        app.open_settings()
        self.peer = subprocess.Popen(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                                      os.environ.get("PLAYWRIGHT_PYTHON", "python3"), "scripts/capture-element.py", "--recovery-indicator"],
                                     env=dict(os.environ, TMPDIR=str(root), CHATRIX_RECOVERY_DIR=str(root)),
                                     start_new_session=True)
        cleanup.callback(self.stop_element)

    def stop_element(self):
        # If Chatrix fails mid-journey, Element may still be waiting for a key change.
        if self.peer.poll() is None:
            os.killpg(self.peer.pid, signal.SIGTERM)
            self.peer.wait(timeout=15)

    def check_local(self, app, missing):
        x, y, w, h = app.button_bounds("Encryption")
        color = bytes.fromhex(COLORS["Light" if app.corner() == "ffffff" else "Dark"])
        self.until("recovery indicator", lambda: (app.color_area(color, f"{w}x{h}+{x}+{y}") >= 24) == missing)

    def check(self, stage):
        app = self.app
        missing = stage in ("missing", "deleted")
        self.check_local(app, missing)
        app.press_button("Appearance")
        for theme in COLORS:
            app.press_button(theme)
            app.button_bounds("✓ " + theme)
            for width in (1120, 640):
                app.xdo("windowsize", "--sync", app.window, width, 740)
                self.until("resized tab", lambda: app.button_bounds("Encryption")[2] == (220 if width == 1120 else 40))
                tabs = json.loads(app.accessible_controls("--tabs"))
                [bounds] = [box for name, selected, *box in tabs if name == "Encryption" and not selected]
                assert [name for name, selected, *_ in tabs if selected] == ["Appearance"]
                image = self.output / f"chatrix-{stage}-{theme}-{width}.png"
                app.run("import", "-window", app.window, str(image))
                measure(image, theme, width, bounds, missing)
                if stage == "missing" and theme == "Dark":
                    app.focus_button("Security & Privacy")
                    for key, label in [("Down", "Encryption"), ("Tab", "Back to settings")]:
                        app.xdo("key", key)
                        self.until("focus on " + label, lambda: label in json.loads(app.accessible_controls("--focused")))
            app.xdo("windowsize", "--sync", app.window, 1120, 740)
        app.press_button("Account")

        def complete():
            assert self.peer.poll() in (None, 0), "Element check failed"
            return (self.root / stage).exists()

        self.until("Element " + stage, complete, timeout=75)
        if stage == "restarted":
            app.press_button("Encryption")
            app.button_bounds("Copy fingerprint")
            app.button_bounds("Verify this session")
            app.press_button("Back to settings")
            self.check_local(app, False)
            print("PASS: this unverified device has no recovery prompt on the tab.", flush=True)
        print(f"PASS: {stage} in both clients, both themes, 1120 and 640 px.", flush=True)

    def restart(self):
        app = self.app
        device = app.session()["session"]["device_id"]
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.open_settings()
        assert app.session()["session"]["device_id"] == device

    def finish(self):
        assert self.peer.wait(timeout=20) == 0
        app = self.app
        self.offline.set()
        app.press_button("Back to chat")
        self.until("offline", lambda: "Offline" in json.loads(app.accessible_controls("--status")), timeout=60)
        app.open_settings()
        self.check_local(app, True)
        self.restart()
        self.check_local(app, False)
        self.offline.clear()
        self.check_local(app, True)
        print("PASS: disconnection retained confirmed absence. An offline restart hid the dot until reconnect.", flush=True)
        app.press_button("Sign out")
        app.press_button("Confirm sign out of this device")
        app.click("Homeserver", 30)
        app.xdo("key", "ctrl+a", "type", self.url)
        self.probes.clear()
        app.press_button("Continue as guest")
        for restart in (False, True):
            if restart:
                app.xdo("key", "alt+F4")
                assert app.app.wait(timeout=15) == 0
                app.start()
            self.until("guest sync", lambda: "No chats yet" in json.loads(app.accessible_controls("--status")))
            assert app.session()["guest"] and not self.probes
        app.xdo("key", "ctrl+comma")
        app.press_button("End guest session")
        print("PASS: guest sync and restart made no default key or backup probes.", flush=True)
        self.offline.set()
        for field, value in [("Homeserver", self.url), ("Matrix", "bob"), ("Password", "chatrix-test-password")]:
            app.click(field, 30)
            app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Sign in")
        self.until("Bob offline", lambda: "Offline" in json.loads(app.accessible_controls("--status")))
        app.open_settings()
        self.check_local(app, False)
        self.offline.clear()
        self.check_local(app, True)
        print("PASS: Alice's warning stayed cleared until Bob's own initial sync confirmed absence.", flush=True)

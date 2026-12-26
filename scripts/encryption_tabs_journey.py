"""Exercise the Encryption tab on an unverified session in both desktop clients."""
import json
import os
import re
import subprocess
from pathlib import Path
from threading import Event

from recovery_indicator_journey import measure
from room_loading_journey import matrix_proxy


BOUNDS = {1120: [62, 460, 220, 40], 640: [44, 455, 40, 40]}
MARKER = "HibiscusDraft763"


def element(page, output):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    security = dialog.get_by_role("tab", name="Security & Privacy", exact=True)
    encryption = dialog.get_by_role("tab", name="Encryption", exact=True)
    verify = dialog.get_by_role("button", name="Verify this device", exact=True)
    for width, (x, y, w, h) in BOUNDS.items():
        page.set_viewport_size({"width":width, "height":740})
        security.click()
        security.press("ArrowDown")
        expect(encryption).to_be_focused()
        expect(security).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Enter")
        expect(encryption).to_have_attribute("aria-selected", "true")
        expect(verify).to_be_visible()
        expect(encryption).to_have_css("width", f"{w}px")
        expect(encryption).to_have_class(re.compile("mx_SettingsDialog_tabLabelsAlert"))
        box = encryption.bounding_box()
        bounds = [box[k] for k in ("x", "y", "width", "height")]
        assert bounds == [x, y + 40, w, h], bounds  # Voice & Video precedes Encryption.
        image = output / f"element-encryption-{width}.png"
        page.mouse.move(1, 1)
        page.screenshot(path=image, animations="disabled")
        measure(image, "Dark", width, bounds, True)
        print(f"PASS: Element {width}, Verify {verify.bounding_box()}", flush=True)
        encryption.press("ArrowUp")
        expect(security).to_be_focused()
        expect(verify).to_be_visible()
        page.keyboard.press("Space")
        expect(verify).to_have_count(0)
        encryption.click()
        expect(verify).to_be_visible()
        assert encryption.bounding_box() == box


def run(app, fresh, server, until, cleanup):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    started, release = Event(), Event()
    pending, reject = None, False
    rejection = "Encryption request refused"

    def intercept(path, body):
        if pending and path.endswith(pending):
            started.set()
            assert release.wait(30)
            if reject:
                return 403, {"errcode":"M_FORBIDDEN", "error":rejection}

    def hold(path, refuse=True):
        nonlocal pending, reject
        started.clear()
        release.clear()
        pending, reject = path, refuse

    def enabled(name, device=app):
        return device.accessible_controls("--can-press", name).strip() == "true"

    def refused():
        return rejection in app.accessible_controls("--text")

    def finish(control="Notifications", device=app):
        nonlocal pending
        pending = None
        release.set()
        until("request finished", lambda: enabled(control, device))

    def focused(name):
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")), 6)

    def key(combination, name):
        app.xdo("key", combination)
        focused(name)

    def check(active="Encryption"):
        tabs = json.loads(app.accessible_controls("--tabs"))
        assert [name for name, selected, *_ in tabs if selected] == [active], tabs
        assert [(name, box) for name, _, *box in tabs] == positions, tabs

    def click(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1,
                "mousemove", "--window", app.window, 1, 1)

    def rejected_save():
        hold("/account_data/m.key_backup")
        app.focus_button("Allow key storage")
        app.xdo("key", "Return")
        assert started.wait(6)
        until("busy indicator", lambda: "Working…" in json.loads(app.accessible_controls("--status")))
        for name in ("Appearance", "Back to settings", "Back to chat", "Allow key storage"):
            assert app.accessible_controls("--can-press", name).strip() == "false", name
        app.xdo("key", "Return")
        click("Appearance")
        check()
        finish()
        until("save refusal", refused)
        click("Sidebar")
        check("Sidebar")
        click("Encryption")
        app.button_bounds("Allow key storage")
        assert not refused()

    def retry_save():
        # The device lookup starts after the server has created the backup.
        hold("/dehydrated_device", refuse=False)
        app.press_button("Allow key storage")
        assert started.wait(10)
        assert enabled("Back to settings") and not enabled("Refresh status")
        key("Return", "Account")
        check("Account")
        finish()
        check("Account")
        click("Encryption")
        app.button_bounds("Delete key storage")
        check()
        print("PASS: Back worked during the refresh after saving. Reopening showed the new backup.", flush=True)

    def direct_links():
        click("Sessions")
        app.filter_sessions("Unverified")
        app.press_button("Verify session")
        hold("/room_keys/version")
        app.press_button("Open Encryption")
        assert started.wait(6)
        focused("Back to sessions")
        check()
        key("Return", "Back to settings")
        check("Sessions")
        finish()
        app.button_bounds("Show: Unverified")
        assert not refused()
        app.press_button("Verify session")
        app.press_button("Open Encryption")
        app.button_bounds("Copy fingerprint")
        click("Sessions")
        app.button_bounds("Show: All")
        click("Security & Privacy")
        app.press_button("Open Encryption")
        focused("Back to Security & Privacy")
        app.button_bounds("Copy fingerprint")
        check()
        key("Return", "Open Encryption")
        hold("/room_keys/version")
        key("Return", "Back to Security & Privacy")
        assert started.wait(6)
        key("Return", "Back to settings")
        assert enabled("Back to settings") and not enabled("Moderation and safety")
        finish("Open Encryption")
        assert enabled("Moderation and safety") and not refused()
        focused("Back to settings")
        app.focus_button("Open Encryption")
        key("Return", "Back to Security & Privacy")
        app.button_bounds("Copy fingerprint")
        click("Sidebar")
        click("Encryption")
        app.button_bounds("Copy fingerprint")
        focused("Back to settings")
        check()
        print("PASS: Back restored Unverified during a read and returned focus to Open Encryption. "
              "Changing tabs discarded both return links.", flush=True)

    def isolated(action, control):
        app.press_button(action)
        app.button_bounds(control)
        assert not json.loads(app.accessible_controls("--tabs"))

    def back(action="Back to Encryption"):
        app.press_button(action)
        focused("Back to settings")
        check()

    def secrets():
        # Never capture or print the private pages. Only compare the user's
        # explicit clipboard copy in memory, on the fixture's private display.
        def copy_key():
            isolated("Enable recovery", "Copy recovery key")
            app.press_button("Copy recovery key")
            value = app.run("xclip", "-selection", "clipboard", "-o").stdout
            assert len(value.replace(" ", "")) >= 48
            return value

        original = copy_key()
        isolated("Continue", "Use saved key")
        app.xdo("type", MARKER)
        app.xdo("key", "Tab", "type", MARKER)
        isolated("Back", "Copy recovery key")
        back("Cancel")
        replacement = copy_key()
        assert replacement != original
        back("Back")
        isolated("Enter recovery key", "Recover keys")
        assert not enabled("Recover keys")
        app.xdo("type", MARKER)
        isolated("Recover keys", "I can't recover my keys")
        assert not enabled("Recover keys")
        assert MARKER not in app.accessible_controls("--text")
        isolated("I can't recover my keys", "Continue with reset")
        isolated("Cancel", "Recover keys")
        back()
        isolated("Enter recovery key", "Recover keys")
        app.xdo("key", "ctrl+z")
        assert not enabled("Recover keys")
        assert "I can't recover my keys" not in json.loads(app.accessible_controls())
        back()
        for action, button in [("Export room keys", "Choose destination"), ("Import room keys", "Choose file")]:
            isolated(action, button)
            app.xdo("type", MARKER)
            back()
        isolated("Reset cryptographic identity", "Continue with reset")
        back("Cancel")
        isolated("Never send encrypted messages to unverified devices: Off", "Apply and restart")
        back("Cancel")
        isolated("Verify this session", "I can't verify this session")
        isolated("I can't verify this session", "Continue with reset")
        isolated("Cancel", "Back to Encryption")
        back()
        until("status refreshed", lambda: enabled("Refresh status"))
        print("PASS: private screens had no tabs. Cancel discarded the staged key.", flush=True)
        return original, replacement

    def enable_recovery():
        isolated("Enable recovery", "Copy recovery key")
        app.press_button("Copy recovery key")
        saved = app.run("xclip", "-selection", "clipboard", "-o").stdout
        assert len(saved.replace(" ", "")) >= 48
        isolated("Continue", "Use saved key")
        app.xdo("key", "ctrl+v", "Tab", "type", "chatrix-test-password")
        app.press_button("Use saved key")
        app.button_bounds("Change recovery key")
        check()
        return saved

    def offline_error(saved):
        other = fresh()
        other.login("alice", proxy)
        other.open_settings()
        other.press_button("Encryption")
        other.button_bounds("Forgot recovery key?")
        assert "Change recovery key" not in json.loads(other.accessible_controls())
        other.press_button("Enter recovery key")
        other.button_bounds("Recover keys")
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=saved, text=True, env=other.env, check=True)
        hold("/account_data/m.secret_storage.default_key")
        other.xdo("key", "ctrl+v")
        other.press_button("Recover keys")
        assert started.wait(10)
        finish("Back to Encryption", other)
        assert "I can't recover my keys" not in json.loads(other.accessible_controls())
        assert "Check your connection" in other.accessible_controls("--status")
        other.press_button("Back to Encryption")
        other.button_bounds("Forgot recovery key?")
        other.press_button("Enter recovery key")
        other.button_bounds("Recover keys")
        hold("/dehydrated_device")
        other.xdo("key", "ctrl+v")
        other.press_button("Recover keys")
        assert started.wait(10)
        assert not enabled("Back to Encryption", other)
        finish("Back to Encryption", other)
        assert "I can't recover my keys" not in json.loads(other.accessible_controls())
        assert "collect messages from your offline device" in other.accessible_controls("--status")
        other.press_button("Back to Encryption")
        other.button_bounds("Change recovery key")
        assert saved not in other.console.read_text() and saved not in other.accessible_controls("--text")
        print("PASS: the new device imported keys before its offline lookup failed. "
              "Back refreshed recovery status without offering an identity reset.", flush=True)

    def partial_delete():
        app.xdo("key", "ctrl+comma")
        app.press_button("Security & Privacy")
        app.press_button("Open Encryption")
        isolated("Delete key storage", "Confirm deletion")
        # Synapse already removed the backup by the time the preference is saved.
        hold("/account_data/m.key_backup")
        app.press_button("Confirm deletion")
        assert started.wait(10)
        assert not enabled("Cancel") and not enabled("Back to Encryption")
        finish("Cancel")
        assert not json.loads(app.accessible_controls("--tabs"))
        app.press_button("Cancel")
        app.button_bounds("Allow key storage")
        assert "Delete key storage" not in json.loads(app.accessible_controls())
        check()
        key("Return", "Open Encryption")
        assert not refused()
        print("PASS: Cancel after a partial deletion refreshed the backup controls.", flush=True)

    proxy = matrix_proxy(server, cleanup, intercept)
    app.login(server=proxy)
    cleanup.callback(release.set)
    for width, bounds in BOUNDS.items():
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.open_settings()
        positions = [(name, box) for name, _, *box in json.loads(app.accessible_controls("--tabs"))]
        assert len(positions) == 11 and ("Encryption", bounds) in positions, positions
        app.focus_button("Security & Privacy")
        key("Down", "Encryption")
        check("Account")
        hold("/room_keys/version")
        key("Return", "Back to settings")
        assert started.wait(6)
        assert enabled("Back to chat") and not enabled("Refresh status")
        key("shift+Tab", "Encryption")
        key("Up", "Security & Privacy")
        key("Up", "Sidebar")
        check()
        key("space", "Back to settings")
        check("Sidebar")
        assert not enabled("Encryption")
        finish()
        check("Sidebar")
        assert not refused()
        hold("/room_keys/version")
        click("Encryption")
        assert started.wait(6)
        finish()
        until("status error on active tab", refused)
        check()
        app.press_button("Refresh status")
        app.button_bounds("Copy fingerprint")
        assert not refused()
        verify = app.button_bounds("Verify this session")
        assert (verify[0], verify[2]) == ((342, 638) if width == 1120 else (116, 466)), verify
        check()
        image = output / f"chatrix-encryption-{width}.png"
        app.run("import", "-window", app.window, str(image))
        measure(image, "Dark", width, bounds, True)
        # All controls fit at 740 px. Shorten the panel while keeping the
        # selected tab visible, then switch away with the panel scrolled.
        app.xdo("windowsize", "--sync", app.window, width, 560)
        app.xdo("mousemove", "--window", app.window, verify[0] + 30, 480, "click", "--repeat", 10, 5)
        until("scrolled panel", lambda: app.button_bounds("Verify this session")[1] < verify[1], 6)
        check()
        click("Appearance")
        app.button_bounds("Light")
        click("Encryption")
        app.button_bounds("Copy fingerprint")
        focused("Back to settings")
        assert app.button_bounds("Verify this session") == verify
        check()
        app.xdo("windowsize", "--sync", app.window, width, 740)
        print(f"PASS: Chatrix {width}, Verify {verify}, keyboard and pointer switches reset scroll.", flush=True)
        rejected_save()
        print(f"PASS: {width}, late status error stayed off Sidebar, retry worked, rejected save locked both exits.", flush=True)
        direct_links()
        if width == 640:
            cancelled = secrets()
            retry_save()
            isolated("Delete key storage", "Confirm deletion")
            back()
            isolated("Delete key storage", "Confirm deletion")
            back("Cancel")
            app.button_bounds("Delete key storage")
            check()
            saved = enable_recovery()
        app.press_button("Back to chat")
    # Check what a replacement panel actually receives after closing settings.
    personal = app.config / "mods/check-rail"
    personal.mkdir(parents=True)
    (personal / "main.js").write_text("""
        import { View } from "gpui-kit";
        import { Button } from "gpui-base";
        import * as chat from "chatrix";
        export default class Rail extends View {
          render() {
            const state = [chat.myProfile(), chat.accountMenuActions(), chat.sidebar(), chat.presentation(), chat.composerDraft()];
            const privateApi = ["details", "perform", "stageRecoveryKey", "transferRoomKeys"];
            const exposed = privateApi.some(key => key in chat) || JSON.stringify(state).includes("MARKER");
            return Button.new("check").accessibility_label(exposed ? "Exposed" : "Private").child("Check");
          }
        }
    """.replace("MARKER", MARKER))
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"spaces"', '"mod":"check-rail"'))
    app.button_bounds("Private")
    app.xdo("key", "ctrl+comma")
    app.press_button("Encryption")
    app.button_bounds("Delete key storage")
    check()
    app.press_button("Back to chat")
    app.button_bounds("Private")
    for text in (app.console.read_text(), app.accessible_controls("--text")):
        assert all(value not in text for value in (MARKER, *cancelled, saved, "chatrix-test-password"))
    print("PASS: reopened on the ordinary page. Personal rail saw no private operations or test input.", flush=True)
    offline_error(saved)
    partial_delete()

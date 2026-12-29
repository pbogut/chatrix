"""Use a displayed MSC4108 code to sign in a fresh device with MAS."""
import json
import os
import re
import shutil
import subprocess
from unittest.mock import patch


def link(app, new_desktop, root, capture_qr_payload, code_image, issuer, pin, provider_session, until):
    from playwright.sync_api import sync_playwright

    with patch.dict(os.environ, SSL_CERT_FILE=str(root / "ca.pem")):
        fresh = new_desktop()
    session_file = fresh.data / "session.json"
    opened = root / "browser-url"
    opened.unlink(missing_ok=True)

    def assert_signed_out():
        assert not session_file.exists() and not opened.exists()

    def scan():
        fresh.xdo("windowactivate", "--sync", fresh.window)
        fresh.press_button("Scan a login QR image")
        fresh.pick_file(code_image)
        fresh.press_button("Sign in to this homeserver")

    fresh.press_button("Scan a login QR image")
    until("scan unavailable while choosing an image",
          lambda: fresh.accessible_controls("--can-press", "Scan a login QR image").strip() == "false")
    fresh.pick_file(None)
    until("scan restored after picker cancellation",
          lambda: fresh.accessible_controls("--can-press", "Scan a login QR image").strip() == "true")
    app.press_button("Back to settings")
    app.press_button("Back to chat")
    # Leave the direct entry while the initial /devices read is outstanding.
    # This account can issue a real login code as soon as the read completes.
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        app.press_button("Account menu")
        app.press_button("Link new device")
        until("direct Sessions load", lambda: "Working…" in json.loads(app.accessible_controls("--status")))
        tabs = json.loads(app.accessible_controls("--tabs"))
        assert [name for name, selected, *_ in tabs if selected] == ["Sessions"], tabs
        app.press_button("Keyboard")
        app.button_bounds("Back to chat")
        assert app.accessible_controls("--can-press", "Sessions").strip() == "false"
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    until("abandoned device read finished", lambda: app.accessible_controls("--can-press", "Sessions").strip() == "true")
    tabs = json.loads(app.accessible_controls("--tabs"))
    assert [name for name, selected, *_ in tabs if selected] == ["Keyboard"], tabs
    app.press_button("Sessions")
    until("fresh Sessions page", lambda: app.accessible_controls("--can-press", "Show QR code").strip() == "true")
    assert not opened.exists() and "Cancel QR sign-in" not in json.loads(app.accessible_controls())
    print("PASS: leaving Link new device during the initial read kept Keyboard open. Returning to Sessions waited for a new QR request.", flush=True)
    app.press_button("Back to settings")
    app.press_button("Back to chat")
    app.press_button("Account menu")
    app.press_button("Link new device")
    until("unused QR code for expiry", capture_qr_payload)
    assert not json.loads(app.accessible_controls("--tabs"))
    until("Synapse expired the unused rendezvous", lambda: "Done" in json.loads(app.accessible_controls()), timeout=150)
    app.see("expired")
    retry = "Show new QR code"
    assert retry not in json.loads(app.accessible_controls())
    app.press_button("Done")
    app.press_button("Back to settings")
    app.press_button("Sessions")
    until("reopening Sessions without issuing a new code",
          lambda: app.accessible_controls("--can-press", "Show QR code").strip() == "true")
    assert "Cancel QR sign-in" not in json.loads(app.accessible_controls())
    print("PASS: returning to Sessions did not repeat the account menu's request for a code.", flush=True)
    scan()
    fresh.see("expired")
    fresh.press_button("Done")
    assert_signed_out()
    print("PASS: an unused QR code expired on the original device. Scanning the old image did not sign in the fresh device.", flush=True)

    def displayed_code(prefix, pattern):
        labels = json.loads(fresh.accessible_controls("--text"))
        return next((text.removeprefix(prefix) for text in labels
                     if re.fullmatch(prefix + pattern, text)), None)

    def digits():
        return displayed_code("Check code: ", r"\d\d")

    def can_continue():
        return app.accessible_controls("--can-press", "Continue").strip() == "true"

    def enter_code(correct):
        scan()
        check = until("new device shows a two-digit check code", digits)
        # Switch windows without clicking the input. The form must focus it.
        app.xdo("windowactivate", "--sync", app.window)
        app.button_bounds("Continue")
        assert not can_continue()
        app.xdo("type", "x1")
        app.xdo("key", "Return")
        assert not can_continue() and not session_file.exists()
        app.check_focused_text("x1")
        app.xdo("key", "ctrl+a")
        entry = check if correct else f"{(int(check) + 1) % 100:02}"
        subprocess.run(["xdotool", "type", "--file", "-"], input=entry, text=True, env=app.env, check=True)
        until("complete check code", can_continue)
        assert "enter the two digits" not in app.accessible_controls("--status")

    def cancel_rejected_scan():
        until("focused mismatch guidance", lambda: "incorrect" in app.accessible_controls("--focused"))
        app.xdo("key", "Return")
        app.button_bounds(retry)
        status = app.accessible_controls("--status")
        assert "incorrect" in status and "Cancel QR sign-in" in status and "scan it" in status
        assert not re.search(r"\d{2}", status)
        assert not {"Continue", "Open account provider"}.intersection(json.loads(app.accessible_controls()))
        assert_signed_out()
        fresh.press_button("Cancel QR sign-in")
        fresh.button_bounds("Scan a login QR image")
        assert digits() is None and not list(fresh.data.glob("device-*"))
        assert_signed_out()

    app.press_button("Show QR code")
    until("login QR code for cancellation", capture_qr_payload)
    enter_code(correct=False)
    app.press_button("Continue")
    cancel_rejected_scan()
    app.press_button("Cancel QR sign-in")
    app.button_bounds("Show QR code")
    assert retry not in json.loads(app.accessible_controls())
    print("PASS: cancelling a mismatch restored Sessions and sign-in, discarded the temporary device and left MAS closed.", flush=True)

    def prepare_retry():
        app.press_button("Show QR code")
        previous = until("login QR code before retry", capture_qr_payload)
        enter_code(correct=False)
        app.xdo("key", "--delay", "0", "Return", "Return")
        cancel_rejected_scan()
        app.xdo("key", "Tab")
        until("Tab to retry", lambda: retry in json.loads(app.accessible_controls("--focused")))
        return previous

    def click_button(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    # Discovery can be cached. Hold the serial backend queue before the retry
    # check with an ordinary mod request. Pausing only the rendezvous would
    # leave the frame idle and cancellation available.
    previous = prepare_retry()
    layout = app.config / "layout.json"
    original = layout.read_text()
    rail = app.config / "mods/delay-search"
    rail.mkdir(parents=True)
    (rail / "main.js").write_text("""
        import { View, div } from "gpui-kit";
        import { searchMessages } from "chatrix";
        export default class Rail extends View {
          init(_, cx) {
            cx.spawn(async cx => {
              const search = searchMessages("Daffodil", "");
              cx.write_to_clipboard("Search queued");
              await search;
            });
          }
          render() { return div(); }
        }
    """)
    cancel = "Cancel QR sign-in"
    checking = "Checking QR sign-in availability…"
    subprocess.run(["docker", "pause", container], check=True)
    try:
        layout.write_text(original.replace('"mod":"spaces"', '"mod":"delay-search"'))
        until("search queued on the original device",
              lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == "Search queued")
        app.xdo("key", "Return")
        until("pending retry check", lambda: checking in json.loads(app.accessible_controls("--status")))
        for name in (retry, cancel):
            assert app.accessible_controls("--can-press", name).strip() == "false", name
            click_button(name)
            app.xdo("key", "Tab")
            assert not {retry, cancel}.intersection(json.loads(app.accessible_controls("--focused")))
            app.xdo("key", "Return")
        assert checking in json.loads(app.accessible_controls("--status"))
        assert_signed_out()
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
        layout.write_text(original)
    until("Cancel restored after retry", lambda: app.accessible_controls("--can-press", cancel).strip() == "true")
    assert checking not in json.loads(app.accessible_controls("--status"))
    assert until("replacement QR for cancellation", capture_qr_payload) != previous
    click_button(cancel)
    app.button_bounds("Show QR code")
    assert_signed_out()
    print("PASS: delayed retry disabled retry and Cancel for accessibility, keyboard and pointer. Clicking Cancel on the replacement returned to Sessions without opening MAS.", flush=True)

    previous = prepare_retry()
    app.xdo("key", "Return")
    # Two independent scans can show the same digits. Compare the QR payloads instead.
    assert until("fresh login QR code", capture_qr_payload) != previous
    print("PASS: repeated Enter left the mismatch guidance focused. Tab and Enter on Show new QR code produced a different QR payload.", flush=True)

    enter_code(correct=True)
    app.xdo("key", "--delay", "0", "Return", "Return")
    app.button_bounds("Open account provider")
    assert_signed_out()
    status = app.accessible_controls("--status")
    assert "message already sent" not in status and "no QR sign-in is waiting" not in status
    print("PASS: the empty field took typing, kept malformed input focused and accepted the new scan's digits. Repeated Enter stopped at provider review.", flush=True)

    app.press_button("Open account provider")
    url = until("account provider opened", lambda: opened.exists() and opened.read_text().strip())
    assert url.startswith(issuer + "/")
    code = until("six-character provider code", lambda: displayed_code("Provider code: ", "[A-Z0-9]{6}"))
    assert not session_file.exists()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"),
                                            args=["--ignore-certificate-errors-spki-list=" + pin])
        context = browser.new_context(storage_state=provider_session)
        page = context.new_page()
        page.goto(url)
        if page.locator("input[name=username]").is_visible():
            page.locator("input[name=username]").fill("iris")
        if page.locator("input[name=password]").is_visible():
            page.locator("input[name=password]").fill("Orchid-in-the-greenhouse-2026")
            page.get_by_role("button", name="Continue", exact=True).click()
        if page.locator("input[name=code]").is_visible():
            page.locator("input[name=code]").fill(code)
            page.get_by_role("button", name="Continue", exact=True).click()
        assert page.locator("label[for=confirm_device]").is_visible()
        assert "@iris:chatrix.test" in page.locator("body").inner_text()
        page.locator("label[for=confirm_device]").click()
        page.locator("button[value=consent]").click()
        page.locator(".icon.success").wait_for()
        browser.close()
    until("fresh verified session saved", session_file.exists, timeout=90)
    first, second = app.session()["session"], fresh.session()["session"]
    assert second["user_id"] == first["user_id"] and second["device_id"] != first["device_id"]
    assert fresh.session()["oauth_client_id"] and second["refresh_token"]
    app.press_button("Done")
    app.press_button("Back to settings")
    app.press_button("Back to chat")
    app.see("ClematisDraft", left=440)
    fresh.click("Greenhouse", left=70, right=438)
    fresh.see("Foxgloves", left=440)
    fresh.xdo("key", "alt+F4")
    assert fresh.app.wait(timeout=15) == 0
    fresh.start()
    fresh.see("Foxgloves", left=440)
    fresh.xdo("key", "ctrl+comma")
    fresh.see("Verified")
    assert fresh.session()["session"]["device_id"] == second["device_id"]
    fresh.press_button("Back to chat")
    fresh.type_room_draft("Hyacinth")
    fresh.xdo("key", "Return")
    app.see("Hyacinth", left=440)
    print("PASS: MAS approved the scanned login. The new device decrypted history, restarted verified with the same device ID and sent an encrypted message back to the original session.", flush=True)

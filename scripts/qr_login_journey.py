"""Use a displayed MSC4108 code to sign in a fresh device with MAS."""
import json
import os
import re
import shutil
import subprocess
from unittest.mock import patch


def link(app, new_desktop, root, capture, code_image, issuer, pin, provider_session, until):
    from playwright.sync_api import sync_playwright

    with patch.dict(os.environ, SSL_CERT_FILE=str(root / "ca.pem")):
        fresh = new_desktop()
    session_file = fresh.data / "session.json"
    opened = root / "browser-url"
    opened.unlink(missing_ok=True)
    def scan():
        fresh.xdo("windowactivate", "--sync", fresh.window)
        fresh.press_button("Scan a login QR image")
        fresh.pick_file(code_image)
        try:
            fresh.press_button("Sign in to this homeserver")
        except AssertionError as error:
            shutil.copyfile(code_image, os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], "failed-login-qr.png"))
            raise AssertionError("Scan did not open the homeserver review: " + " ".join(w["text"] for w in fresh.words())) from error

    fresh.press_button("Scan a login QR image")
    fresh.pick_file(None)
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
    until("unused QR code for expiry", capture)
    assert not json.loads(app.accessible_controls("--tabs"))
    until("Synapse expired the unused rendezvous", lambda: "Done" in json.loads(app.accessible_controls()), timeout=150)
    app.see("expired")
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
    assert not session_file.exists()
    print("PASS: an unused QR code expired on the original device. Scanning the old image did not sign in the fresh device.", flush=True)
    for correct in (False, True):
        app.press_button("Show QR code")
        until("fresh login QR code", capture)
        scan()
        fresh.see("check")
        def digits():
            return next((text.removeprefix("Check code: ") for text in
                         json.loads(fresh.accessible_controls("--text"))
                         if re.fullmatch(r"Check code: \d\d", text)), None)
        try:
            check = until("new device shows a two-digit check code", digits)
        except AssertionError:
            print("QR screen text:", fresh.accessible_controls("--text"), flush=True)
            fresh.run("import", "-window", fresh.window, os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], "check-code-failure.png"))
            raise
        # Switch windows without clicking the input. The form must focus it.
        app.xdo("windowactivate", "--sync", app.window)
        app.button_bounds("Continue")
        def can_continue():
            return app.accessible_controls("--can-press", "Continue").strip() == "true"
        assert not can_continue()
        app.xdo("type", "x1")
        app.xdo("key", "Return")
        assert not can_continue() and not session_file.exists()
        app.check_focused_text("x1")
        app.xdo("key", "ctrl+a", "type", check if correct else f"{(int(check) + 1) % 100:02}")
        until("complete check code", can_continue)
        assert "enter the two digits" not in app.accessible_controls("--status")
        if correct:
            app.xdo("key", "--delay", "0", "Return", "Return")
            app.button_bounds("Open account provider")
            assert not opened.exists() and not session_file.exists()
            status = app.accessible_controls("--status")
            assert "message already sent" not in status and "no QR sign-in is waiting" not in status, status
            print("PASS: malformed input stayed focused. Repeated Enter reached provider review without approving it.", flush=True)
        else:
            app.press_button("Continue")
        if not correct:
            app.see("incorrect")
            app.press_button("Done")
            fresh.press_button("Cancel QR sign-in")
            assert not session_file.exists()
            print("PASS: entering the wrong check code rejected the QR login without saving a session.", flush=True)

    app.press_button("Open account provider")
    url = until("account provider opened", lambda: opened.exists() and opened.read_text().strip())
    assert url.startswith(issuer + "/")
    fresh.see("Compare")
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
            def provider_code():
                labels = json.loads(fresh.accessible_controls("--text"))
                return next((text.removeprefix("Provider code: ") for text in labels
                             if re.fullmatch(r"Provider code: [A-Z0-9]{6}", text)), None)
            try:
                code = until("six-character provider code", provider_code)
            except AssertionError:
                print("QR screen text:", fresh.accessible_controls("--text"), flush=True)
                fresh.run("import", "-window", fresh.window, os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], "provider-code-failure.png"))
                raise
            page.locator("input[name=code]").fill(code)
            page.get_by_role("button", name="Continue", exact=True).click()
        assert page.locator("label[for=confirm_device]").is_visible(), page.locator("main").inner_text()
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

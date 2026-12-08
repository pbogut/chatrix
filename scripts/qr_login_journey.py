"""Use a displayed MSC4108 code to sign in a fresh device with MAS."""
import json
import os
import re
import shutil
from unittest.mock import patch


def link(app, new_desktop, root, capture, code_image, issuer, pin, provider_session, until):
    from playwright.sync_api import sync_playwright

    with patch.dict(os.environ, SSL_CERT_FILE=str(root / "ca.pem")):
        fresh = new_desktop()
    session_file = fresh.data / "session.json"
    opened = root / "browser-url"
    def scan():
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
    app.press_button("Account menu")
    app.press_button("Link new device")
    until("unused QR code for expiry", capture)
    until("Synapse expired the unused rendezvous", lambda: "Done" in json.loads(app.accessible_controls()), timeout=150)
    app.see("expired")
    app.press_button("Done")
    scan()
    fresh.see("expired")
    fresh.press_button("Done")
    assert not session_file.exists()
    print("PASS: an unused QR code expired on the original device. Scanning the old image did not sign in the fresh device.", flush=True)
    for correct in (False, True):
        app.press_button("Link a new device by QR")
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
        app.click("Two-digit", 28)
        app.xdo("type", check if correct else f"{(int(check) + 1) % 100:02}")
        app.press_button("Confirm check code")
        if not correct:
            app.see("incorrect")
            app.press_button("Done")
            fresh.press_button("Cancel QR sign-in")
            assert not session_file.exists()
            print("PASS: entering the wrong check code rejected the QR login without saving a session.", flush=True)

    opened.unlink(missing_ok=True)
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
    fresh.click("Write", left=440)
    fresh.xdo("type", "Hyacinth")
    fresh.xdo("key", "Return")
    app.see("Hyacinth", left=440)
    print("PASS: MAS approved the scanned login. The new device decrypted history, restarted verified with the same device ID and sent an encrypted message back to the original session.", flush=True)

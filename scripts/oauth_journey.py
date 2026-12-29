"""Native OAuth against Synapse and Matrix Authentication Service on loopback."""
import base64
import hashlib
import json
import os
import shutil
import ssl
import subprocess
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from directory_journey import create_tls_certificate


def provider(root, cleanup, server, until):
    synapse = os.environ["CHATRIX_TEST_CONTAINER"]
    image = "ghcr.io/element-hq/matrix-authentication-service:1.30.0"

    def docker(*args, **kwargs):
        return subprocess.check_output(["docker", *args], text=True, **kwargs).strip()

    def start(*args):
        container = docker("run", "-d", "--network", "container:" + synapse, *args)
        cleanup.callback(docker, "rm", "-fv", container)
        return container

    database = start("-e", "POSTGRES_PASSWORD=disposable", "postgres:17-alpine")
    until("disposable PostgreSQL", lambda: subprocess.run(
        ["docker", "exec", database, "pg_isready", "-h", "127.0.0.1"], capture_output=True).returncode == 0)
    issuer = "https://" + docker("port", synapse, "8443/tcp")
    generated = docker("run", "--rm", image, "config", "generate")
    config = json.loads(docker("exec", "-i", synapse, "python", "-c",
        "import json,sys,yaml; json.dump(yaml.safe_load(sys.stdin),sys.stdout)", input=generated))
    config["http"].update(public_base=issuer + "/", issuer=issuer + "/")
    listener = config["http"]["listeners"][0]
    config["http"]["listeners"].append({
        **listener, "name": "https", "binds": [{"address": "0.0.0.0:8443"}],
        "tls": {"certificate": (root / "server.pem").read_text(), "key": (root / "server.key").read_text()},
    })
    config["database"]["uri"] = "postgresql://postgres:disposable@127.0.0.1/postgres"
    config["matrix"].update(homeserver="chatrix.test", endpoint="http://127.0.0.1:8008", secret="disposable-mas-fixture")
    config["experimental"] = {"access_token_ttl": 15}
    config["account"] = {"password_registration_enabled": True, "password_registration_email_required": False}
    path = root / "provider.json"
    path.write_text(json.dumps(config))
    mas = start("--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{path}:/provider.json:ro",
                image, "server", "-c", "/provider.json")

    def ready():
        if docker("inspect", "--format", "{{.State.Running}}", mas) != "true":
            raise AssertionError(docker("logs", "--tail", "15", mas))
        try:
            with urlopen(server + "/_matrix/client/v1/auth_metadata", timeout=3) as response:
                return json.load(response)["issuer"].rstrip("/") == issuer
        except OSError:
            return False
    until("homeserver advertises MAS", ready)
    docker("exec", mas, "mas-cli", "manage", "register-user", "-c", "/provider.json", "--yes",
           "--password", "Orchid-in-the-greenhouse-2026", "iris")
    return issuer


def run(app, root, cleanup, server, until, new_desktop=None):
    from playwright.sync_api import sync_playwright

    create_tls_certificate(root)
    issuer = provider(root, cleanup, server, until)
    opened = root / "browser-url"
    opener = root / "xdg-open"
    opener.write_text('#!/bin/sh\necho "$1" > "$CHATRIX_BROWSER_URL"\n')
    opener.chmod(0o700)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.env.update(SSL_CERT_FILE=str(root / "ca.pem"), PATH=str(root) + ":" + app.env["PATH"],
                   CHATRIX_BROWSER_URL=str(opened))
    app.start()
    app.click("Homeserver", 28)
    app.xdo("type", server)

    def authorize(action="Sign in with browser"):
        opened.unlink(missing_ok=True)
        app.press_button(action)
        url = until("provider authorization URL", lambda: opened.exists() and opened.read_text().strip())
        assert url.startswith(issuer + "/")
        params = parse_qs(urlsplit(url).query)
        assert params["response_type"] == ["code"] and params["code_challenge_method"] == ["S256"]
        return url, params

    _, cancelled = authorize()
    app.click("Cancel", buttons=True)
    assert not (app.data / "session.json").exists()
    url, params = authorize()
    assert params["state"] != cancelled["state"] and params["code_challenge"] != cancelled["code_challenge"]
    # Trust this fixture's certificate in the disposable browser too.
    public = subprocess.check_output(["openssl", "pkey", "-in", root / "server.key", "-pubout", "-outform", "DER"])
    pin = base64.b64encode(hashlib.sha256(public).digest()).decode()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"),
                                            args=["--ignore-certificate-errors-spki-list=" + pin])
        page = browser.new_page()
        page.goto(url)
        page.locator("input[name=username]").fill("iris")
        page.locator("input[name=password]").fill("Orchid-in-the-greenhouse-2026")
        page.get_by_role("button", name="Continue", exact=True).click()
        page.get_by_role("button", name="Continue", exact=True).click()
        page.get_by_text("The authorization step is complete.", exact=False).wait_for()
        if new_desktop:
            provider_session = page.context.storage_state()
        browser.close()
    until("OAuth session saved", lambda: (app.data / "session.json").exists())
    saved = app.session()
    assert saved["oauth_client_id"] == params["client_id"][0]
    session = saved["session"]
    headers = {"Authorization": "Bearer " + session["access_token"], "Content-Type": "application/json"}
    whoami = Request(server + "/_matrix/client/v3/account/whoami", headers=headers)
    with urlopen(whoami) as response:
        assert json.load(response)["device_id"] == session["device_id"]
    assert session["user_id"] == "@iris:chatrix.test" and session["refresh_token"]
    room = {"name": "Greenhouse", "initial_state": [{"type": "m.room.encryption", "state_key": "",
            "content": {"algorithm": "m.megolm.v1.aes-sha2"}}]}
    with urlopen(Request(server + "/_matrix/client/v3/createRoom", json.dumps(room).encode(), headers)) as response:
        room_id = json.load(response)["room_id"]
    app.click("Greenhouse", left=70, right=438)
    if new_desktop:
        from identity_journey import enable_recovery
        from qr_login_journey import link

        app.type_room_draft("Foxgloves")
        app.xdo("key", "Return")
        app.see("Foxgloves", left=440)
        app.xdo("type", "ClematisDraft")
        app.open_settings()
        app.press_button("Sessions")
        missing = "Set up or restore encryption on this device to show a QR code."
        until("QR login requires cross-signing keys", lambda: missing in json.loads(app.accessible_controls("--status")))
        assert app.accessible_controls("--can-press", "Show QR code").strip() == "false"
        app.press_button("Back to settings")
        app.press_button("Back to chat")
        enable_recovery(app, password="")
        app.xdo("key", "ctrl+comma")
        app.press_button("Sessions")
        until("QR login available", lambda: app.accessible_controls("--can-press", "Show QR code").strip() == "true")
        app.focus_button("Show QR code")
        app.xdo("key", "Return")
        code = root / "login-qr.png"
        def capture_qr_payload():
            app.run("import", "-window", app.window, str(code))
            found = subprocess.run(["zbarimg", "-q", "--raw", "--set", "qrcode.binary=1", str(code)], capture_output=True)
            if found.returncode == 0 and found.stdout.startswith(b"MATRIX"):
                return found.stdout
        until("decodable login QR code", capture_qr_payload)
        print("PASS: Show QR code required local cross-signing keys. After setup, Enter displayed a decodable code.", flush=True)
        app.press_button("Cancel QR sign-in")
        link(app, new_desktop, root, capture_qr_payload, code, issuer, pin, provider_session, until)
        return
    app.type_room_draft("Iceland poppies")
    app.see("poppies", left=440)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    closed = app.session()["session"]

    def invalid(token):
        try:
            with urlopen(Request(whoami.full_url, headers={"Authorization": "Bearer " + token})):
                return False
        except HTTPError as error:
            assert error.code == 401 and json.load(error)["errcode"] == "M_UNKNOWN_TOKEN"
            return True
    until("closed device's access token expired", lambda: invalid(closed["access_token"]), timeout=60)
    app.start()
    app.see("poppies", left=440)
    app.press_button("Send message")
    until("OAuth refresh after restart", lambda: app.session()["session"]["access_token"] != closed["access_token"])
    restored = app.session()
    assert restored["oauth_client_id"] == saved["oauth_client_id"] and app.selected() == room_id
    assert restored["session"]["device_id"] == closed["device_id"]
    def sent():
        with urlopen(Request(server + f"/_matrix/client/v3/rooms/{room_id}/messages?dir=b&limit=5",
                             headers={"Authorization": "Bearer " + app.session()["session"]["access_token"]})) as response:
            return any(event["type"] == "m.room.encrypted" for event in json.load(response)["chunk"])
    until("encrypted event stored by Synapse", sent)
    app.xdo("key", "ctrl+comma")
    app.press_button("My profile")
    app.press_button("Sign out")
    latest = app.session()["session"]
    app.press_button("Confirm sign out of this device")
    app.see("Homeserver")
    assert not (app.data / "session.json").exists()
    with urlopen(server + "/_matrix/client/v1/auth_metadata") as response:
        endpoint = json.load(response)["token_endpoint"]
    grant = urlencode({"grant_type": "refresh_token", "client_id": saved["oauth_client_id"],
                       "refresh_token": latest["refresh_token"]}).encode()
    try:
        with urlopen(Request(endpoint, grant), context=ssl.create_default_context(cafile=root / "ca.pem")):
            raise AssertionError("signed-out OAuth session could still renew its access token")
    except HTTPError as error:
        assert error.code == 400 and json.load(error)["error"] == "invalid_grant"
    print("PASS: cancelled native OAuth, authorized Chatrix in MAS, renewed an expired session after restart, "
          "sent the restored draft encrypted and signed out.", flush=True)
    app.press_button("Create account")
    app.click("Homeserver", 28)
    app.xdo("key", "ctrl+a")
    app.xdo("type", server)
    url, params = authorize("Continue")
    assert params["prompt"] == ["create"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"),
                                            args=["--ignore-certificate-errors-spki-list=" + pin])
        page = browser.new_page()
        page.goto(url)
        page.locator("input[name=username]").fill("anemone")
        for field in ("password", "password_confirm"):
            entry = page.locator(f"input[name={field}]")
            entry.fill("Violet-treeline-80-Cedars")
            entry.press("Tab")
        page.get_by_text("This username is available", exact=True).wait_for()
        page.get_by_role("button", name="Continue", exact=True).click()
        page.locator("input[name=password_confirm]").wait_for(state="detached")
        if page.locator("input[name=display_name]").count():
            page.get_by_role("button", name="Skip", exact=True).click()
        page.get_by_role("button", name="Continue", exact=True).click()
        page.get_by_text("The authorization step is complete.", exact=False).wait_for()
        browser.close()
    until("new OAuth device saved", lambda: (app.data / "session.json").exists())
    created = app.session()
    assert created["oauth_client_id"] == params["client_id"][0]
    with urlopen(Request(whoami.full_url, headers={"Authorization": "Bearer " + created["session"]["access_token"]})) as response:
        identity = json.load(response)
    assert identity["user_id"] == "@anemone:chatrix.test" and identity["device_id"] == created["session"]["device_id"]
    print("PASS: Create account opened the provider's registration form and returned to Chatrix as the new Matrix user.", flush=True)

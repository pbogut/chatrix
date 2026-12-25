"""Open the account provider and a specific device from a disposable session."""
import json
import os
import socket
import subprocess
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen


def run(alice, root, cleanup, stop, until, server):
    # Keep real Matrix login, sync and device IDs. Supply provider metadata
    # and disable the account fields managed by that provider.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    issuer = "https://accounts.chatrix.test"
    management = issuer + "/account?lang=en"
    metadata = {
        "issuer": issuer, "authorization_endpoint": issuer + "/authorize",
        "token_endpoint": issuer + "/token", "revocation_endpoint": issuer + "/revoke",
        "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"], "account_management_uri": management,
        "account_management_actions_supported": ["org.matrix.session_view"],
    }
    config = root / "nginx.conf"
    capabilities = {"capabilities": {name: {"enabled": False} for name in (
        "m.3pid_changes", "m.set_displayname", "m.set_avatar_url", "m.change_password",
    )}}
    name_only = root / "allow-name"
    picture_only = root / "allow-picture"
    caps_unavailable = root / "permissions-unavailable"
    profile_unavailable = root / "profile-unavailable"
    partial = {"capabilities": {"m.profile_fields": {"enabled": True, "allowed": ["displayname"]},
                                "m.3pid_changes": {"enabled": False}, "m.change_password": {"enabled": False}}}
    picture = {"capabilities": {**partial["capabilities"], "m.profile_fields": {"enabled": True, "allowed": ["avatar_url"]}}}
    unavailable = root / "metadata-unavailable"
    config.write_text(f"""
daemon off;
pid {root}/nginx.pid;
error_log stderr;
events {{}}
http {{
    log_format route '$request_method $uri $status';
    access_log stderr route;
    client_body_temp_path {root}/body;
    proxy_temp_path {root}/proxy;
    server {{
        listen 127.0.0.1:{port};
        location ~ /auth_metadata$ {{
            default_type application/json;
            if (-f {unavailable}) {{ return 403 '{{"errcode":"M_FORBIDDEN","error":"Discovery unavailable"}}'; }}
            return 200 '{json.dumps(metadata)}';
        }}
        location ~ /capabilities$ {{
            default_type application/json;
            if (-f {caps_unavailable}) {{ return 403 '{{"errcode":"M_FORBIDDEN","error":"Permissions unavailable"}}'; }}
            if (-f {name_only}) {{ return 200 '{json.dumps(partial)}'; }}
            if (-f {picture_only}) {{ return 200 '{json.dumps(picture)}'; }}
            return 200 '{json.dumps(capabilities)}';
        }}
        location ~ /profile/ {{
            default_type application/json;
            if (-f {profile_unavailable}) {{ return 403 '{{"errcode":"M_FORBIDDEN","error":"Profile unavailable"}}'; }}
            proxy_pass {server};
        }}
        location / {{ proxy_pass {server}; }}
    }}
}}
""")
    proxy = subprocess.Popen(["nginx", "-p", str(root), "-c", str(config)])
    cleanup.callback(stop, proxy)
    proxy_url = f"http://127.0.0.1:{port}"
    def ready():
        assert proxy.poll() is None, "metadata proxy stopped"
        try:
            with urlopen(proxy_url + "/_matrix/client/v1/auth_metadata") as response:
                return json.load(response) == metadata
        except OSError:
            return False
    until("homeserver with OAuth metadata", ready)
    opener = root / "xdg-open"
    opener.write_text('#!/bin/sh\necho "$1" >> "$CHATRIX_OPENED_URLS"\n')
    opener.chmod(0o700)
    opened = root / "urls"
    alice.env.update(PATH=str(root) + ":" + alice.env["PATH"], CHATRIX_OPENED_URLS=str(opened))
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.login(server=proxy_url)
    device = alice.session()["session"]["device_id"]
    login = {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"alice"},
             "initial_device_display_name":"Fern", "password":"chatrix-test-password"}
    with urlopen(Request(server + "/_matrix/client/v3/login", json.dumps(login).encode(),
                         {"Content-Type":"application/json"})) as response:
        other = json.load(response)["device_id"]
    from session_record_journey import account_data
    account_data(server, alice.session()["session"], "io.element.matrix_client_information." + other,
                 {"name":"Fern Client", "version":"1.0", "url":"https://fern.example"})
    alice.type_message("Oriole")
    alice.xdo("key", "ctrl+alt+h")
    alice.button_bounds("Send a Direct Message")
    alice.button_bounds("My profile", 440, 1120)
    assert "Add a photo so people know it's you." not in json.loads(alice.accessible_controls())
    alice.xdo("key", "ctrl+k")
    alice.button_bounds("Close room switcher")
    alice.xdo("type", "Encrypted workshop")
    alice.xdo("key", "Return")
    alice.see("Oriole", left=440)
    alice.press_button("Account menu")
    alice.press_button("Manage account")
    until("account-menu management URL", lambda: opened.exists() and opened.read_text().splitlines() == [management])
    alice.see("Oriole", left=440)
    alice.xdo("key", "ctrl+comma")
    alice.see("pairing")
    alice.click("profile", buttons=True)
    alice.see("username", buttons=True)
    controls = set(json.loads(alice.accessible_controls()))
    assert not controls.intersection({"Deactivate account", "Phone numbers", "Email addresses",
                                      "Choose picture", "Remove picture", "Change password"}), controls
    status = json.loads(alice.accessible_controls("--status"))
    assert "Your account provider manages some profile details." in status, status
    assert "Display name: alice" in status, status
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/managed-profile.png")
    print("PASS: Home offered My profile instead of a camera. The provider-managed name remained visible without local profile, password or contact edits.", flush=True)
    alice.click("Manage", buttons=True)
    until("account management URL", lambda: opened.exists() and opened.read_text().splitlines() == [management, management])
    alice.click("Back", buttons=True)
    alice.click("Sessions", buttons=True)
    alice.press_button("Options: Current session")
    alice.button_bounds("Remove this device")
    controls = json.loads(alice.accessible_controls())
    assert "Options: Other sessions" not in controls and [s for s in controls if s.startswith("Remove ")] == ["Remove this device"], controls
    alice.xdo("key", "Escape")
    until("closed current-session options", lambda: "Remove this device" not in json.loads(alice.accessible_controls()))
    for name in ("Chatrix", "Fern"):
        alice.press_button("Device details for " + name)
        alice.button_bounds("Hide details for " + name)
    for number, (name, device_id) in enumerate([("Chatrix", device), ("Fern", other)], start=3):
        controls = json.loads(alice.accessible_controls("--text"))
        assert not any(s.startswith(("Session ID:", "Last activity:", "IP address:", "Name:", "Version:", "URL:"))
                       for s in json.loads(alice.accessible_controls("--status")))
        assert not any(s in ("Select all shown", "Deselect all", "Cancel selection") or
                       s.startswith(("Select session ", "Deselect session ", "Sign out session ", "Remove ",
                                     "Options: Other sessions"))
                       for s in controls), controls
        alice.press_button("Manage session: " + name)
        url = urlsplit(until("device management URL", lambda: len(lines := opened.read_text().splitlines()) == number and lines[-1]))
        assert url.netloc == "accounts.chatrix.test" and url.path == "/account"
        assert parse_qs(url.query) == {"lang": ["en"], "action": ["org.matrix.session_view"], "device_id": [device_id]}
    alice.click("Back", buttons=True)
    alice.click("chat", buttons=True)
    alice.see("Oriole", left=440)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Oriole", left=440)
    alice.press_button("Account menu")
    alice.focus_button("Manage account")
    alice.xdo("key", "Return")
    until("keyboard opened the provider after restart", lambda: len(lines := opened.read_text().splitlines()) == 5 and lines[-1] == management)
    alice.see("Oriole", left=440)
    print("PASS: The account menu and My profile opened the provider's account URL. Sessions opened each device without offering local bulk revocation. Enter reopened the menu link after restart, preserving the room draft.", flush=True)

    name_only.touch()
    alice.open_settings()
    alice.press_button("My profile")
    alice.click("Display", 28)
    alice.xdo("key", "ctrl+a", "type", "Bluebell")
    alice.button_bounds("Save name")
    assert "Choose picture" not in json.loads(alice.accessible_controls())
    name_only.unlink()
    alice.press_button("Save name")
    until("revoked display name permission", lambda: "does not allow changing the display name" in alice.accessible_controls("--status"))
    alice.press_button("Back to settings")
    alice.press_button("My profile")
    until("provider name unchanged", lambda: "Display name: alice" in json.loads(alice.accessible_controls("--status")))
    print("PASS: m.profile_fields allowed only the name. Revoking permission before Save kept the original name.", flush=True)
    alice.press_button("Back to settings")
    picture_only.touch()
    alice.press_button("My profile")
    alice.button_bounds("Choose picture")
    picture_only.unlink()
    alice.press_button("Choose picture")
    until("picture permission revoked before file chooser", lambda:
          "does not allow changing the profile picture" in alice.accessible_controls("--status"))
    assert "Choose picture" not in json.loads(alice.accessible_controls())
    alice.press_button("Back to settings")
    print("PASS: revoking picture permission in an open profile stopped Choose picture before the native picker and removed the control.", flush=True)

    picture_only.touch()
    alice.press_button("My profile")
    alice.button_bounds("Choose picture")
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    alice.xdo("key", "ctrl+alt+h")
    camera = "Add a photo so people know it's you."
    alice.button_bounds(camera, 440, 1120)
    picture_only.unlink()
    caps_unavailable.touch()
    alice.press_button(camera)
    alice.button_bounds("Manage account")
    status = json.loads(alice.accessible_controls("--status"))
    assert "Could not check permissions. Reopen My profile to try again." in status, status
    assert "Display name: alice" in status, status
    assert not set(json.loads(alice.accessible_controls())).intersection({"Choose picture", "Change password", "Deactivate account"})
    alice.press_button("Manage account")
    until("provider link available despite failed permissions", lambda: opened.read_text().splitlines()[5:] == [management])
    alice.press_button("Back to Home")
    alice.button_bounds("My profile", 440, 1120)
    assert camera not in json.loads(alice.accessible_controls())
    caps_unavailable.unlink()
    print("PASS: allowing avatar_url restored the Home camera. A permissions outage kept the name and Manage account link available and returned Home to My profile.", flush=True)

    picture_only.touch()
    alice.open_settings()
    alice.press_button("My profile")
    alice.button_bounds("Choose picture")
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    alice.button_bounds(camera, 440, 1120)
    picture_only.unlink()
    profile_unavailable.touch()
    caps_unavailable.touch()
    alice.press_button(camera)
    until("profile read failed", lambda: "Profile unavailable" in alice.accessible_controls("--status"))
    alice.press_button("Back to Home")
    alice.button_bounds("My profile", 440, 1120)
    assert camera not in json.loads(alice.accessible_controls())
    profile_unavailable.unlink()
    caps_unavailable.unlink()
    alice.xdo("key", "alt+Left")
    alice.see("Oriole", left=440)
    print("PASS: when both the profile and permissions failed, Home dropped the stale camera and the previous room kept Oriole.", flush=True)

    # Restart to drop the SDK's cached metadata before simulating failure.
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    unavailable.touch()
    alice.start()
    alice.see("Oriole", left=440)
    alice.press_button("Account menu")
    alice.press_button("Link new device")
    until("provider discovery failed", lambda: "Could not check the account provider" in alice.accessible_controls("--status"))
    assert "Sign in on the new device, then verify it from Sessions." in json.loads(alice.accessible_controls("--status"))
    assert alice.accessible_controls("--can-press", "Show QR code").strip() == "false"
    controls = json.loads(alice.accessible_controls())
    assert not any(s.startswith(("Select ", "Sign out", "Device details", "Options:")) for s in controls), controls
    unavailable.unlink()
    alice.press_button("Refresh sessions")
    alice.press_button("Device details for Fern")
    alice.button_bounds("Manage session")
    print("PASS: failed discovery kept manual linking instructions and offered no local sign-out. Refresh restored Fern's provider controls.", flush=True)

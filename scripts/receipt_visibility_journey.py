"""Check personal receipt visibility without changing receipt delivery."""
import json
import socket
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def public_only(new_desktop, server, root, cleanup, stop, until):
    # Keep Synapse login and sync. Advertise a server predating private receipts.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proxy_url = f"http://127.0.0.1:{port}"
    config = root / "public-only.conf"
    config.write_text(f"""
daemon off;
pid {root}/nginx.pid;
error_log stderr;
events {{}}
http {{
    access_log off;
    client_body_temp_path {root}/body;
    proxy_temp_path {root}/proxy;
    server {{
        listen 127.0.0.1:{port};
        location = /_matrix/client/versions {{ default_type application/json; return 200 '{{"versions":["v1.3"]}}'; }}
        location / {{ proxy_pass {server}; }}
    }}
}}
""")
    proxy = subprocess.Popen(["nginx", "-p", str(root), "-c", str(config)])
    cleanup.callback(stop, proxy)
    def ready():
        assert proxy.poll() is None
        try:
            with urlopen(proxy_url + "/_matrix/client/versions") as response:
                return json.load(response)["versions"] == ["v1.3"]
        except OSError:
            return False
    until("public-only server", ready)
    folder = root / "public-only" / "config"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"setting_defaults":{"sendReadReceipts":False}}))
    app = new_desktop("public-only")
    app.sign_in("bob", server=proxy_url)
    app.open_settings()
    app.press_button("Preferences")
    app.button_bounds("Show read receipts: on")
    assert not any(name.startswith("Send public receipts") for name in json.loads(app.accessible_controls()))
    app.press_button("Back to chat")
    app.type_room_draft("/devtools")
    app.press_button("Send message")
    app.press_button("Settings explorer")
    app.press_button("sendReadReceipts")
    until("public-only receipt policy", lambda: "Value: true" in json.loads(app.accessible_controls("--status")))
    app.see("homeserver")
    assert not any(name.startswith("Edit ") for name in json.loads(app.accessible_controls()))
    print("PASS: a Matrix 1.3 server without private receipts forced public delivery above a private deployment default. Preferences and the explorer offered no sharing editor.", flush=True)


def run(alice, bob, new_desktop, server, until):
    for app in (alice, bob):
        app.click("DM", left=70, right=438)
        app.button_bounds("Room info: Workshop DM")
    alice.send("Sedge")
    bob.see("Sedge", left=440)
    room = alice.selected()
    session = alice.session()["session"]
    user = quote(session["user_id"], safe="")
    settings = "im.vector.web.settings"
    account = f"user/{user}/account_data/{settings}"
    personal = f"user/{user}/rooms/{quote(room, safe='')}/account_data/{settings}"
    shared = f"rooms/{quote(room, safe='')}/state/{settings}/"

    def api(path, data=None):
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             data=None if data is None else json.dumps(data).encode(),
                             method="GET" if data is None else "PUT",
                             headers={"Authorization":"Bearer " + session["access_token"],
                                      "Content-Type":"application/json"})) as response:
            return json.load(response)

    def visible(app):
        text = app.see("Sedge", left=440)
        y = int(text["top"]) + int(text["height"])
        return app.color_area((42, 191, 206), f"355x29+440+{y}") > 62

    def check(shown, app=alice):
        until(f"{app.name} receipt visible={shown}", lambda: visible(app) == shown)

    def edit(scope, choice):
        if scope == "device":
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button("Device timeline overrides")
        else:
            alice.press_button("Open room settings")
            alice.press_button("Timeline visibility")
            if scope == "roomDevice":
                alice.press_button("Edit overrides for this room on this device")
        alice.press_button(choice + ": Read receipts")
        if scope == "personal":
            expected = {"Show":False, "Hide":True, "Inherit":None}[choice]
            until("saved personal receipt override", lambda: api(personal).get("hideReadReceipts") is expected)
        alice.press_button("Back to chat")
        alice.button_bounds("Send message")

    check(True)
    api(shared, {"hideReadReceipts":True, "other":{"keep":"shared"}})
    api(personal, {"other":{"keep":"personal"}})
    alice.press_button("Open room settings")
    alice.press_button("Timeline visibility")
    alice.press_button("Edit shared room defaults")
    assert "Hide: Read receipts" not in json.loads(alice.accessible_controls())
    alice.press_button("Back to chat")
    alice.button_bounds("Send message")
    check(True)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Show read receipts: on")
    until("account receipt visibility hidden", lambda: api(account).get("hideReadReceipts") is True)
    alice.press_button("Back to chat")
    alice.button_bounds("Send message")
    check(False)
    edit("personal", "Show")
    check(True)
    edit("personal", "Hide")
    check(False)
    edit("roomDevice", "Show")
    check(True)

    laptop = new_desktop()
    laptop.login("alice")
    laptop.click("DM", left=70, right=438)
    laptop.button_bounds("Room info: Workshop DM")
    check(False, laptop)
    edit("device", "Hide")
    check(False)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.button_bounds("Room info: Workshop DM")
    check(False)
    edit("device", "Inherit")
    check(True)
    check(False, laptop)
    edit("roomDevice", "Inherit")
    check(False)
    edit("personal", "Inherit")
    check(False)
    assert api(personal) == {"other":{"keep":"personal"}}
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Restore default receipt visibility")
    until("account receipt visibility inherited", lambda: "hideReadReceipts" not in api(account))
    alice.press_button("Back to chat")
    alice.button_bounds("Send message")
    check(True)
    check(True, laptop)
    assert api(shared) == {"hideReadReceipts":True, "other":{"keep":"shared"}}
    print("PASS: receipt visibility followed device, room-device, personal-room and account precedence. Restart kept the device override; each reset restored inheritance. A second device stayed independent, shared state had no effect and unrelated keys survived.", flush=True)

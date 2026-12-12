"""Check personal receipt visibility without changing receipt delivery."""
import json
import socket
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def group(app, server, room, until):
    owner = app.session()["session"]["access_token"]
    def post(path, data, token=None, method="POST"):
        headers = {"Content-Type":"application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(server + "/_matrix/client/v3/" + path, json.dumps(data).encode(), headers, method=method)) as response:
            return json.load(response)

    path = "rooms/" + quote(room, safe="") + "/"
    readers = {}
    for name in ("bob", "fern", "mint", "sage", "ivy"):
        user = post("login", {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":name},
                              "password":"chatrix-test-password"})
        readers[name] = user["access_token"]
        if name != "bob":
            post(path + "invite", {"user_id":user["user_id"]}, owner)
            post(path + "join", {}, readers[name])

    app.press_button("Close")
    def typing(name, active=True):
        post(path + "typing/" + quote(f"@{name}:chatrix.test", safe=""),
             {"typing":active, "timeout":60000}, readers[name], "PUT")
    def status(text):
        until(text, lambda: text in json.loads(app.accessible_controls("--status")))
    for name in ("sage", "mint", "fern"):
        typing(name)
    status("fern, mint and sage are typing …")
    faces = [app.button_bounds("View profile: " + name) for name in ("fern", "mint", "sage")]
    assert [face[0] - faces[0][0] for face in faces] == [0, 14, 28], faces
    assert all(face[2:] == [26, 26] for face in faces), faces
    typing("bob")
    status("bob, fern and 2 others are typing …")
    assert "View profile: mint" not in json.loads(app.accessible_controls())
    app.press_button("View profile: fern")
    app.press_button("Ignore user")
    app.button_bounds("Unignore user")
    status("bob, mint and sage are typing …")
    app.press_button("Unignore user")
    app.button_bounds("Ignore user")
    app.press_button("Close profile")
    status("bob, fern and 2 others are typing …")
    for name in ("sage", "mint", "fern", "bob"):
        typing(name, False)
    until("typing stopped", lambda: not any(" typing " in s for s in json.loads(app.accessible_controls("--status"))))
    print("PASS: three typing pictures overlapped at 14 px intervals. Four typists showed two names and +2. Opening Fern's profile and ignoring or restoring Fern updated the live group.", flush=True)
    app.send("Meadow")
    app.see("Meadow", left=440)
    def latest(previous=None):
        req = Request(server + "/_matrix/client/v3/" + path + "messages?dir=b&limit=10",
                      headers={"Authorization":"Bearer " + owner})
        with urlopen(req) as response:
            return next((e["event_id"] for e in json.load(response)["chunk"] if e["type"] == "m.room.encrypted"
                         and e["event_id"] != previous), None)

    first = until("encrypted Meadow", latest)
    def mark(name, event):
        post(path + "receipt/m.read/" + quote(event, safe=""), {}, readers[name])
    for name in ("bob", "fern", "mint", "sage"):
        mark(name, first)
    four = "Read by sage, mint, fern, bob"
    _, _, width, _ = app.button_bounds(four)
    assert width == 54, width  # Four 16 px pictures, spaced 10 px apart, plus padding.
    app.press_button(four)
    def names():
        return {s.split(",")[0] for s in json.loads(app.accessible_controls()) if s.startswith("View profile: ")}
    until("all four readers", lambda: len(names()) == 4)
    mark("ivy", first)
    five = "Read by ivy, sage, mint +2"
    app.button_bounds(five)
    until("two hidden readers included in the live list", lambda: names() == {"View profile: " + n for n in readers})
    print("PASS: four readers shared a 54 px button. A fifth moved the newest three to the front, showed +2 and updated the open list.", flush=True)
    app.send("Brook")
    second = until("encrypted Brook", lambda: latest(first))
    for name in readers:
        mark(name, second)
    until("empty receipt list dismissed", lambda: "Close read receipts" not in json.loads(app.accessible_controls()))
    app.press_button(five)
    app.button_bounds("Close read receipts")
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    assert "Close read receipts" not in json.loads(app.accessible_controls())
    print("PASS: the list closed when all five read positions advanced. Reopening on the new event and switching rooms cleared it again.", flush=True)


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

    def check(shown, app=alice):
        def matches():
            text = app.see("Sedge", left=440)
            y = int(text["top"]) + int(text["height"]) // 2
            bounds = app.accessible_controls("--bounds", "Read by bob").strip()
            if not shown:
                return not bounds
            if not bounds:
                return False
            x, top, w, h = json.loads(bounds)
            # Narrow timelines put the receipt below the message instead.
            return (top <= y + 16 and top + h >= y and
                    app.color_area((42, 191, 206), f"{w}x{h}+{x}+{top}") > 100)
        until(f"{app.name} receipt visible={shown}", matches)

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

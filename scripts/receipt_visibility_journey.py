"""Check personal receipt visibility without changing receipt delivery."""
import json
import os
import socket
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def highlighted(app, word):
    body = next((w for w in app.words(region=(440, 800), enlarged=True) if w["text"] == word), None)
    return body and app.color_area((38, 40, 45), f"80x10+645+{body['top']}") > 700


def bob_receipt(app, body, shown=True):
    text = app.see(body, left=440)
    bounds = app.accessible_controls("--bounds", "Read by bob").strip()
    if not shown:
        if bounds:
            return False
        # Hiding readers leaves the sent check on our latest message.
        bounds = app.accessible_controls("--status-bounds", "Your message was sent").strip()
    if not bounds:
        return False
    x, y, w, h = json.loads(bounds)
    left, top, width, height = (int(text[k]) for k in ("left", "top", "width", "height"))
    # With People open the picture sits just below the text. Closing the
    # profile widens the room and moves it into the same row's right margin.
    below = abs(x - left) <= 4 and 0 <= y - (top + height) <= 10
    beside = x >= left + width and abs(y + h / 2 - (top + height / 2)) <= 6
    if (w, h) != (24, 24) or not (below or beside):
        return False
    cyan = app.color_area((42, 191, 206), f"{w}x{h}+{x}+{y}")
    return cyan > 100 if shown else cyan == 0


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
    app.press_button("Ignore")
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
    def latest(previous=None):
        req = Request(server + "/_matrix/client/v3/" + path + "messages?dir=b&limit=10",
                      headers={"Authorization":"Bearer " + owner})
        with urlopen(req) as response:
            event = next((e["event_id"] for e in json.load(response)["chunk"] if e["type"] == "m.room.encrypted"), None)
            return event if event != previous else None

    sent = "Your message was sent"
    app.send("Birch")
    status(sent)
    birch = until("encrypted Birch", latest)
    app.send("Meadow")
    app.see("Meadow", left=440)
    first = until("encrypted Meadow", lambda: latest(birch))
    status(sent)
    def mark(name, event):
        post(path + "receipt/m.read/" + quote(event, safe=""), {}, readers[name])
    for name in ("bob", "fern", "mint", "sage"):
        mark(name, first)
    four = "Read by sage, mint, fern, bob"
    trigger = app.button_bounds(four)
    assert trigger[2] == 54, trigger  # Four 16 px pictures, spaced 10 px apart, plus padding.
    assert sent not in json.loads(app.accessible_controls("--status")), "a check remained on Meadow or Birch"
    print("PASS: the sent check moved from Birch to Meadow and cleared when reader pictures appeared.", flush=True)
    app.press_button(four)
    def names():
        return {s.split(",")[0] for s in json.loads(app.accessible_controls()) if s.startswith("View profile: ")}
    def focused(name):
        until("reader focus on " + name, lambda: any(s.startswith("View profile: " + name + ",")
              for s in json.loads(app.accessible_controls("--focused"))))
    until("all four readers", lambda: len(names()) == 4)
    assert app.button_bounds(four) == trigger, "opening readers moved the timeline"
    focused("sage")
    app.xdo("key", "Down")
    focused("mint")
    mark("ivy", first)
    five = "Read by ivy, sage, mint +2"
    app.button_bounds(five)
    until("two hidden readers included in the live list", lambda: names() == {"View profile: " + n for n in readers})
    focused("mint")
    for key, name in (("End", "bob"), ("Down", "ivy"), ("Up", "bob"), ("Home", "ivy")):
        app.xdo("key", key)
        focused(name)
    app.xdo("key", "Escape")
    until("focus back on the updated receipt", lambda: five in json.loads(app.accessible_controls("--focused")))
    print("PASS: four readers shared a 54 px button. A fifth moved the newest three to the front, showed +2 and updated the open list.", flush=True)
    app.send("Brook")
    second = until("encrypted Brook", lambda: latest(first))
    status(sent)
    app.send("Willow")
    third = until("encrypted Willow", lambda: latest(second))
    app.type_message("AlderDraft", left=440)
    app.see("AlderDraft", left=440)
    app.press_button(five)
    app.button_bounds("Close read receipts")
    for name in readers:
        mark(name, second)
    until("empty receipt list dismissed", lambda: "Close read receipts" not in json.loads(app.accessible_controls()))
    app.press_button(five)
    app.button_bounds("Close read receipts")
    app.click("DM", left=70, right=438)
    until("outside click dismissed readers", lambda: "Close read receipts" not in json.loads(app.accessible_controls()))
    assert app.selected() == room, "the dismissal also selected the underlying room"
    until("receipt regained focus", lambda: five in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    focused("ivy")
    app.xdo("key", "Return")
    app.button_bounds("Send message to ivy")
    assert app.button_bounds("Send message")[0] < 800
    assert app.button_bounds(five)[0] < 800
    app.xdo("key", "Escape")
    until("return from profile", lambda: five in json.loads(app.accessible_controls("--focused")))
    until("closing the profile restored the room width", lambda: app.button_bounds("More message options")[0] > 1000)
    app.xdo("key", "Return")
    focused("ivy")
    app.xdo("key", "Return")
    jump = "Jump to read receipt"
    until("Ivy has a public receipt", lambda: app.accessible_controls("--can-press", jump).strip() == "true")
    x, y, w, h = app.button_bounds(jump)
    app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", 1)
    until("Ivy read Brook", lambda: highlighted(app, "Brook"))
    assert not highlighted(app, "Willow")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/profile-brook.png")
    old_y = app.button_bounds(five)[1]
    for name in readers:
        mark(name, third)
    until("readers advanced to Willow", lambda: (bounds := app.accessible_controls("--bounds", five).strip())
          and json.loads(bounds)[1] > old_y)
    app.focus_button(jump)
    app.xdo("key", "Return")
    until("Ivy read Willow", lambda: highlighted(app, "Willow"))
    assert not highlighted(app, "Brook")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/profile-willow.png")
    app.see("AlderDraft", left=440)
    print("PASS: Jump to read receipt highlighted Brook. Ivy's profile stayed open, Enter followed her receipt to Willow and the draft survived.", flush=True)
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    until("narrow profile", lambda: app.button_bounds(jump)[0] < 640)
    app.press_button(jump)
    until("narrow profile uncovered the message", lambda: "Close profile" not in json.loads(app.accessible_controls()))
    app.see("Willow", left=82)
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    until("wide room restored", lambda: app.button_bounds(five)[0] > 800)
    app.press_button(five)
    app.button_bounds("Close read receipts")
    app.press_button(next(label for label in json.loads(app.accessible_controls()) if label.split(",")[0] == "Workshop DM"))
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


def widget_chat(alice, bob, server, latest, positions, until):
    """Deliver delayed callbacks from a replacement mod while the timeline is hidden."""
    headers = {"Authorization":"Bearer " + alice.session()["session"]["access_token"], "Content-Type":"application/json"}
    api = server + "/_matrix/client/v3/"
    room = "rooms/" + quote(alice.selected(), safe="")
    for path, body in (
        ("im.vector.modular.widgets/fern", {"type":"m.custom", "url":"https://widgets.example/fern", "name":"Fern"}),
        ("io.element.widgets.layout/", {"widgets":{"fern":{"container":"center"}}}),
    ):
        with urlopen(Request(api + room + "/state/" + path, json.dumps(body).encode(), headers, method="PUT")):
            pass
    bob.button_bounds("Unmaximise")
    if "Show chat" not in json.loads(bob.accessible_controls()):
        bob.press_button("Chat")
    bob.button_bounds("Show chat")
    assert "Send message" not in json.loads(bob.accessible_controls())
    alice.button_bounds("Unmaximise")
    if "Show chat" in json.loads(alice.accessible_controls()):
        alice.press_button("Show chat")
    alice.button_bounds("Choose room emoji")
    layout = bob.config / "layout.json"
    original = layout.read_text()
    mod = bob.config / "mods/late-read"
    mod.mkdir(parents=True)
    (mod / "main.js").write_text("""
        import { View, div } from "gpui-kit";
        import { Button } from "gpui-base";
        import { selectedRoom, timelineItem, timelineLength, readThrough, advanceReadMarker } from "chatrix";
        export default class LateRead extends View {
          render() {
            const room = selectedRoom(), item = timelineItem(timelineLength() - 1);
            if (!item?.eventId || item.body !== "Foxglove") return div();
            return Button.new("late").accessibility_label(this.done ? "Delivered" : "Late callbacks")
              .on_click((_, cx) => cx.spawn(async cx => {
                await readThrough(room, item.eventId);
                await advanceReadMarker(room, item.eventId);
                this.done = true; cx.notify();
              })).child(item.body);
          }
        }
    """)
    layout.write_text(original.replace('"mod":"widget"', '"mod":"late-read"'))
    alice.send("Foxglove")
    bob.press_button("Late callbacks")
    bob.button_bounds("Delivered")
    sent = "Your message was sent"
    bounds = until("sent check under the Chat clock", lambda: alice.accessible_controls("--status-bounds", sent).strip())
    x, y, w, h = json.loads(bounds)
    # Bob's typing indicator can still be visible below the last message.
    assert (x, w, h) == (1084, 24, 24) and 630 <= y <= 644, bounds
    event = latest()
    assert event not in positions().values(), "a hidden timeline advanced the receipt"
    session = bob.session()["session"]
    marker = api + "user/" + quote(session["user_id"], safe="") + "/" + room + "/account_data/m.fully_read"
    with urlopen(Request(marker, headers={"Authorization":"Bearer " + session["access_token"]})) as response:
        assert json.load(response)["event_id"] != event, "a hidden timeline advanced the fully-read marker"
    layout.write_text(original)
    bob.press_button("Show chat")
    bob.see("Foxglove", left=780)
    until("visible Chat advanced the receipt", lambda: positions().get("m.read") == event)
    alice.button_bounds("Read by bob", 780, 1120)
    until("Bob replaced the check", lambda: sent not in json.loads(alice.accessible_controls("--status")))
    bob.see("PrivateDraft", left=780)
    with urlopen(Request(api + room + "/state/io.element.widgets.layout/", b"{}", headers, method="PUT")):
        pass
    until("both room timelines returned to the centre", lambda: all(
        "Unmaximise" not in json.loads(app.accessible_controls()) for app in (alice, bob)))
    print("PASS: delayed callbacks could not mark Foxglove read behind Fern. Opening Chat restored the draft and sent the public receipt.", flush=True)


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
        until(f"{app.name} receipt visible={shown}", lambda: bob_receipt(app, "Sedge", shown))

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

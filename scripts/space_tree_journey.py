"""Use both paths to a shared subspace, then compare two devices on one account."""
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, second_device, server, until):
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"], "Content-Type": "application/json"}
    def api(method, path, body, token=None):
        auth = {**headers, "Authorization":"Bearer " + token} if token else headers
        req = Request(server + "/_matrix/client/v3/" + path, json.dumps(body).encode(), auth, method=method)
        with urlopen(req) as response:
            return json.load(response)

    spaces = {name: api("POST", "createRoom", {"name": name, "creation_content": {"type": "m.space"}})["room_id"]
              for name in ("Orchard", "Nursery", "Alder", "Sapling")}
    for parent, child in (("Orchard", "Alder"), ("Nursery", "Alder"), ("Alder", "Sapling"), ("Sapling", "Alder")):
        api("PUT", "rooms/" + quote(spaces[parent], safe="") + "/state/m.space.child/" + quote(spaces[child], safe=""),
            {"via": ["chatrix.test"]})

    def controls(device):
        return set(json.loads(device.accessible_controls()))
    def branch(device, *names):
        until("visible space controls: " + ", ".join(names), lambda: controls(device).issuperset(names))

    chat = app.selected()
    x, y, _, height = json.loads(app.accessible_controls("--bounds", "Send message"))
    app.xdo("mousemove", "--window", app.window, x - 40, y + height // 2, "click", 1)
    app.xdo("type", "Grafting")
    branch(app, "Expand Orchard", "Expand Nursery")
    assert not {"Sapling", "Alder"}.intersection(controls(app))
    selection = app.data / app.session()["store"] / "selection.json"
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", spaces["Sapling"])
    app.button_bounds("Open space Sapling")
    app.xdo("key", "Return")
    until("picked nested space by ID", lambda: json.loads(selection.read_text())["space"] == spaces["Sapling"])
    assert app.selected() == chat
    app.see("Grafting")
    branch(app, "Expand Orchard", "Expand Nursery")
    print("PASS: Ctrl+K found Sapling by ID under two collapsed roots and kept both collapsed.", flush=True)
    x, y, w, h = app.button_bounds("Expand Orchard")
    print("Collapsed branch arrow bounds:", (x, y, w, h), flush=True)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    try:
        branch(app, "Collapse spaces", "Collapse Orchard / Alder", "Sapling")
    except AssertionError:
        print("Space controls:", sorted(controls(app)), flush=True)
        app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "branch-click-failure.png"))
        raise
    app.press_button("Collapse Orchard / Alder")
    branch(app, "Expand Orchard / Alder")
    assert "Sapling" not in controls(app)
    app.press_button("Expand Nursery")
    branch(app, "Collapse Nursery / Alder", "Sapling", "Expand Orchard / Alder")
    app.press_button("Sapling")
    until("selected nested space", lambda: json.loads(selection.read_text())["space"] == spaces["Sapling"])
    app.see("Grafting")
    assert app.selected() == chat
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Grafting")
    app.press_button("Expand spaces")
    branch(app, "Expand Orchard / Alder", "Collapse Nursery / Alder", "Sapling")
    app.click("Grafting")
    app.xdo("key", "F6")
    def focused(name):
        until("keyboard focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")))
    focused("Sapling")
    app.xdo("key", "Left")
    focused("Alder")
    app.xdo("key", "Left")
    branch(app, "Expand Nursery / Alder")
    app.xdo("key", "Right")
    branch(app, "Collapse Nursery / Alder")
    app.xdo("key", "Right")
    focused("Sapling")

    laptop = second_device()
    laptop.sign_in("alice")
    laptop.press_button("Expand spaces")
    branch(laptop, "Expand Orchard", "Expand Nursery")
    assert not {"Sapling", "Alder"}.intersection(controls(laptop))
    laptop.press_button("Expand Orchard")
    branch(laptop, "Collapse Orchard / Alder", "Sapling")
    print("PASS: the shared Alder branch stayed collapsed under Orchard and expanded under Nursery after restart. A second device started with both roots collapsed. Selecting Sapling kept the chat and its draft. The link back to Alder did not repeat the branch.", flush=True)

    home_before = {name for name in controls(app) if name.startswith("Home:")}
    room = api("POST", "createRoom", {"name":"Seedling", "invite":["@bob:chatrix.test"]})["room_id"]
    token = api("POST", "login", {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                                "password":"chatrix-test-password"})["access_token"]
    api("POST", "join/" + quote(room, safe=""), {}, token)
    for parent in ("Orchard", "Sapling"):
        api("PUT", "rooms/" + quote(spaces[parent], safe="") + "/state/m.space.child/" + quote(room, safe=""),
            {"via":["chatrix.test"]})
    marked = "user/%40alice%3Achatrix.test/rooms/" + quote(room, safe="") + "/account_data/m.marked_unread"
    api("PUT", "rooms/" + quote(room, safe="") + "/send/m.room.message/seedling",
        {"msgtype":"m.text", "body":"Sprouting", "m.mentions":{"user_ids":["@alice:chatrix.test"]}}, token)
    def badge(name, unread=False):
        return name + (": marked unread" if unread else ": 1 notifications, mentions or invitations") + ". Open first unread room"
    for device in (app, laptop):
        branch(device, *(badge(name) for name in ("Orchard", "Nursery", "Alder", "Sapling")))
    assert {name for name in controls(app) if name.startswith("Home:")} == home_before, "a space child leaked into Home"
    label = badge("Nursery")
    until("space badge focused", lambda: app.accessible_controls("--focus-if-present", label).strip() == "focused")
    app.xdo("key", "Return")
    until("badge opened nested room in Nursery", lambda: app.selected() == room
          and json.loads(selection.read_text())["space"] == spaces["Nursery"])
    until("reading cleared every shared ancestor", lambda: not any(
        name.startswith(("Orchard:", "Nursery:", "Alder:", "Sapling:")) for name in controls(app)))
    app.all_rooms()
    app.click("Encrypted", left=180, right=560)
    app.see("Grafting")
    api("PUT", marked, {"unread":True})
    branch(app, badge("Orchard", True), badge("Nursery", True))
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Grafting")
    branch(app, badge("Orchard", True), badge("Nursery", True))
    print("PASS: both paths and every nested ancestor counted the shared room's mention once, despite the cycle and direct link. Home excluded the space child. Enter opened the target in Nursery and reading cleared both paths. Restart restored the marked-unread indicators and the original draft.", flush=True)
    def home_count():
        label = next((name for name in controls(app) if name.startswith("Home:")), None)
        return int(label.split(": ")[1].split()[0]) if label else 0
    before = home_count()
    invitation = api("POST", "createRoom", {"name":"Glasshouse", "invite":["@alice:chatrix.test"]}, token)["room_id"]
    api("PUT", "rooms/" + quote(spaces["Orchard"], safe="") + "/state/m.space.child/" + quote(invitation, safe=""),
        {"via":["chatrix.test"]})
    branch(app, badge("Orchard"))
    until("Home includes the space invitation", lambda: home_count() == before + 1)
    app.press_button("Home")
    app.button_bounds("Invitation to Glasshouse")
    app.press_button(badge("Orchard"))
    app.press_button("Decline")
    app.press_button("Confirm decline")
    branch(app, badge("Orchard", True))
    until("declining cleared Home's invitation count", lambda: home_count() == before)
    assert app.selected() == chat
    app.see("Grafting")
    print("PASS: a space's invitation appeared in both its badge and Home. The space badge opened the invitation; declining removed that count and retained the shared room's unread mark and the chat draft.", flush=True)

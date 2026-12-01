"""Use both paths to a shared subspace, then compare two devices on one account."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, second_device, server, until):
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"], "Content-Type": "application/json"}
    def api(method, path, body):
        req = Request(server + "/_matrix/client/v3/" + path, json.dumps(body).encode(), headers, method=method)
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
    app.press_button("Expand Orchard")
    branch(app, "Collapse spaces", "Collapse Orchard / Alder", "Sapling")
    app.press_button("Collapse Orchard / Alder")
    branch(app, "Expand Orchard / Alder")
    assert "Sapling" not in controls(app)
    app.press_button("Expand Nursery")
    branch(app, "Collapse Nursery / Alder", "Sapling", "Expand Orchard / Alder")
    app.press_button("Sapling")
    selection = app.data / app.session()["store"] / "selection.json"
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

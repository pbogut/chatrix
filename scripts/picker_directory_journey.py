"""Use the room switcher against Synapse's directory, including a bridge."""
import json
import os
import subprocess
from urllib.request import Request, urlopen


def check_public_row(width, box, image):
    assert box == [width // 5 + 16, 253, width * 3 // 5 - 32, 56], box
    rgb = subprocess.check_output(["magick", image, "-crop", f"210x56+{int(box[0])}+253", "-depth", "8", "rgb:-"])
    def ink(x, y, w, h):
        return sum(rgb[i:i+3] != b"\x1d\x1f\x24" for row in range(y, y+h)
                   for col in range(x, x+w) for i in [3*(row*210+col)])
    assert 440 < ink(4, 6, 24, 24) < 510, "24px circular avatar"
    assert ink(138, 6, 43, 22) > 80, "room ID"
    assert ink(36, 30, 51, 21) > 120, "member count"
    assert ink(104, 30, 46, 21) > 90, "Botany topic"


def check_filters(app, server, until):
    session = app.session()["session"]

    def joined():
        request = Request(server + "/_matrix/client/v3/joined_rooms",
                          headers={"Authorization":"Bearer " + session["access_token"]})
        with urlopen(request) as response:
            return set(json.load(response)["joined_rooms"])

    def controls():
        return json.loads(app.accessible_controls())

    def searches(endpoint="/publicRooms"):
        lines = subprocess.check_output(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                                         stderr=subprocess.STDOUT, text=True)
        return sum("Processed request:" in line and endpoint in line for line in lines.splitlines())

    def picker(query):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", query)

    before = joined()
    original = app.selected()
    app.type_message("PetalDraft")
    initial = searches()
    people = searches("/user_directory/search")
    picker("Botanical")
    app.press_button("Public spaces")
    app.button_bounds("Search public spaces")
    assert "Join: Botanical commons" not in controls()
    assert searches() == initial
    app.xdo("key", "Return")
    app.button_bounds("Join: Botanical commons")
    assert "View: Botanical gallery" not in controls()
    assert "Public spaces" not in controls() and "Messages" not in controls()
    app.xdo("key", "Up", "Return")
    app.button_bounds("Search user directory")
    assert "Messages" not in controls()
    # Start a group chat follows Public rooms in People.
    app.xdo("key", "Up", "Up", "Return")
    app.button_bounds("Search public rooms")
    for label in ("Public spaces", "Public rooms"):
        x, y, w, h = app.button_bounds(label)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
        app.button_bounds("Search " + label.lower())
    assert searches() == initial + 1
    app.xdo("key", "Return")
    app.button_bounds("View: Botanical gallery")
    assert searches() == initial + 2
    assert searches("/user_directory/search") == people
    print("PASS: Ctrl+K switched directly between Public spaces, People and Public rooms by keyboard and pointer. Synapse received one public request per submitted search and none for changing filters.", flush=True)
    assert "Join: Botanical commons" not in controls()
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-preview.png")
    app.xdo("key", "Return")
    app.button_bounds("Close room preview")
    app.see("GalleryDahlia", left=440)
    assert app.selected() == original and joined() == before
    app.press_button("Close room preview")
    app.see("PetalDraft", left=440)
    print("PASS: Ctrl+K kept Botanical when switching from spaces to rooms. View opened public history without joining. Closing restored PetalDraft.", flush=True)

    picker("Garden")
    app.press_button("Public rooms")
    app.press_button("Search public rooms")
    app.button_bounds("Join: Garden Fern")
    assert not any(n in controls() for n in ("Join: Garden Moss", "Join: Garden NSfW", "Join: Garden Apple"))
    for width in (640, 1120):
        app.xdo("windowsize", "--sync", app.window, width, 740)
        box = until("public room row after resize", lambda: bounds
                    if (bounds := app.button_bounds("Join: Garden Fern"))[0] == width // 5 + 16 else None)
        image = os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-public-{width}.png"
        app.run("import", "-window", app.window, image)
        print(f"Chatrix {width} public room: {box}", flush=True)
        check_public_row(width, box, image)
        x, y, w, h = app.button_bounds("Create new room")
        app.xdo("mousemove", "--window", app.window, x + 24, y - 24, "click", 1)
        app.button_bounds("Join: Garden Fern")
        assert "Cancel room creation" not in controls()
    app.press_button("Directory: chatrix.test")
    app.press_button("Orchard bridge")
    app.button_bounds("Directory: Orchard bridge")
    assert "Join: Garden Fern" not in controls()
    app.xdo("key", "Return")
    app.button_bounds("Join: Garden Apple")
    assert "Join: Garden Fern" not in controls()
    app.xdo("key", "Escape", "Escape")
    app.see("PetalDraft", left=440)
    assert app.selected() == original and joined() == before
    print("PASS: Ctrl+K hid flagged names and topics. Selecting Orchard bridge replaced Fern with Apple and Escape preserved membership.", flush=True)

    app.xdo("windowsize", "--sync", app.window, 640, 740)
    picker("Botanical")
    app.press_button("Public spaces")
    app.button_bounds("Search public spaces")
    app.xdo("key", "Return")
    x, y, w, h = app.button_bounds("Join: Botanical commons")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-space.png")
    app.xdo("mousemove", "--window", app.window, x + w - 24, y + h // 2, "click", 1)
    app.button_bounds("Open space menu")
    selection = app.data / app.session()["store"] / "selection.json"
    until("space joined and selected", lambda: json.loads(selection.read_text())["space"] in joined() - before)
    assert app.selected() == original and "Close room switcher" not in controls()
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.press_button("Home")
    app.see("PetalDraft", left=440)
    print("PASS: clicking Join at 640 px selected Botanical commons in the spaces rail and preserved the workshop draft.", flush=True)

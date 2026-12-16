"""Use the room switcher against Synapse's directory, including a bridge."""
import json
import os
import subprocess
from urllib.request import Request, urlopen


def check_filters(app, server, until):
    session = app.session()["session"]

    def joined():
        request = Request(server + "/_matrix/client/v3/joined_rooms",
                          headers={"Authorization":"Bearer " + session["access_token"]})
        with urlopen(request) as response:
            return set(json.load(response)["joined_rooms"])

    def controls():
        return json.loads(app.accessible_controls())

    def searches():
        lines = subprocess.check_output(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                                         stderr=subprocess.STDOUT, text=True)
        return sum("Processed request:" in line and "/publicRooms" in line for line in lines.splitlines())

    def picker(query):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", query)

    before = joined()
    original = app.selected()
    app.type_message("PetalDraft")
    initial = searches()
    picker("Botanical")
    app.press_button("Public spaces")
    app.button_bounds("Search public spaces")
    assert "Join: Botanical commons" not in controls()
    assert searches() == initial
    app.xdo("key", "Return")
    app.button_bounds("Join: Botanical commons")
    assert "View: Botanical gallery" not in controls()
    app.xdo("key", "Escape")
    app.press_button("Public rooms")
    app.button_bounds("Search public rooms")
    assert searches() == initial + 1
    app.xdo("key", "Return")
    app.button_bounds("View: Botanical gallery")
    assert searches() == initial + 2
    print("PASS: Synapse received exactly one public directory request per Enter, none for typing or changing filters.", flush=True)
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
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-public-{width}.png")
        print(f"Chatrix {width} public room: {box}", flush=True)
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

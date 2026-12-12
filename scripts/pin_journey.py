"""Check pin notices against real room state and follow their links."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server, until):
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    app.type_message("PinDraft")
    base = server + "/_matrix/client/v3/rooms/" + quote(app.selected(), safe="")
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"], "Content-Type": "application/json"}

    def put(path, content):
        with urlopen(Request(base + path, headers=headers, method="PUT", data=json.dumps(content).encode())) as response:
            return json.load(response)["event_id"]

    def pins(*events):
        put("/state/m.room.pinned_events", {"pinned": events})

    def snapshot(name):
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/" + name + ".png")

    def highlighted(word):
        text = app.see(word, left=440, right=800)
        return app.color_area((38, 40, 45), f"80x10+645+{text['top']}") > 700

    first, second = [put("/send/m.room.message/" + name, {"msgtype": "m.text", "body": name})
                     for name in ("Juniper", "Foxglove")]
    pins(first, second)
    app.button_bounds("See all pinned messages")
    assert "Go to pinned message" not in json.loads(app.accessible_controls())
    app.focus_button("See all pinned messages")
    app.xdo("key", "Return")
    for word in ("Juniper", "Foxglove"):
        app.see(word, left=800)
    snapshot("bulk-pins")
    print("PASS: a two-message pin linked to the list. Enter opened both messages in the right panel.", flush=True)

    pins(second)
    x, y, w, h = app.button_bounds("Go to unpinned message")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1,
            "mousemove", "--window", app.window, 1, 1)
    until("unpinned Juniper highlighted", lambda: highlighted("Juniper"))
    app.see("Foxglove", left=800)
    until("Juniper left the panel", lambda: not any(word["text"] == "Juniper" for word in app.words(region=(800, 1120))))
    snapshot("unpinned")
    print("PASS: clicking the unpin notice highlighted Juniper. Only Foxglove stayed in the open list.", flush=True)

    third = put("/send/m.room.message/Linden", {"msgtype": "m.text", "body": "Linden"})
    pins(second, third)
    app.focus_button("Go to pinned message")
    app.xdo("key", "Return")
    until("pinned Linden highlighted", lambda: highlighted("Linden"))
    app.see("Linden", left=800)
    app.see("PinDraft", left=440, right=800)
    snapshot("pinned")
    print("PASS: Enter on the new pin notice highlighted Linden. The open list updated and PinDraft survived.", flush=True)

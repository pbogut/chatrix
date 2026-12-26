"""Time the fully-read marker independently of a visible message's receipt."""
import json
import os
import subprocess
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from identity_journey import reveal_settings_button


def run(app, laptop, until, server):
    def api(path, method="GET", data=None, token=None):
        headers = {"Content-Type":"application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(server + "/_matrix/client/v3/" + path, method=method, headers=headers,
                             data=json.dumps(data).encode() if data is not None else None), timeout=10) as response:
            return json.load(response)

    peer = api("login", "POST", {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":"bob"},
                                 "password":"chatrix-test-password"})["access_token"]
    app.click("DM", left=70, right=438)
    until("initial divider at the private receipt", lambda: "Read up to here" in json.loads(app.accessible_controls("--status")))
    room = app.selected()
    session = app.session()["session"]
    path = "rooms/" + quote(room, safe="") + "/"
    marker_path = "user/" + quote(session["user_id"], safe="") + "/" + path + "account_data/m.fully_read"
    def marker():
        return api(marker_path, token=session["access_token"])["event_id"]
    def post(word):
        return api(path + "send/m.room.message/" + word, "PUT", {"msgtype":"m.text", "body":word}, peer)["event_id"]
    def receipt():
        query = "select event_id from receipts_linearized where room_id=? and user_id=? and receipt_type='m.read'"
        return subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import sqlite3,sys; print(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]).fetchone())",
            query, room, session["user_id"]], text=True)
    def preferences(device):
        device.xdo("key", "ctrl+comma")
        device.press_button("Preferences")
        # Leave room for the reset button that appears after saving the first delay.
        reveal_settings_button(device, "Save read marker lifetime offscreen", until, margin=80)
    def save_delay(label, value):
        save = "Save read marker lifetime " + label
        x, y, width, _ = until(save, lambda: json.loads(app.accessible_controls("--bounds", save).strip() or "null"))
        app.xdo("mousemove", "--window", app.window, x + width // 2, y - 18, "click", 1, "key", "ctrl+a", "type", str(value))
        app.press_button(save)
        until("saved " + label, lambda: "Use default read marker lifetime " + label in json.loads(app.accessible_controls()))
    def explorer_delay(key, stored, effective):
        app.press_button(key)
        assert not any(name in json.loads(app.accessible_controls()) for name in
                       ("Edit Account", "Edit Shared room", "Edit Your account in this room", "Edit Room on this device"))
        app.press_button("Edit Device")
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", json.dumps(stored))
        app.press_button("Save setting value")
        until("read-marker explorer value", lambda: {
            "Value: " + str(effective), "Value in this room: " + str(effective)
        }.issubset(set(json.loads(app.accessible_controls("--status")))))
        app.press_button("Back to settings list")
    welcome = api(path + "messages?dir=b&limit=1", token=peer)["chunk"][0]
    app.run("import", "-window", app.window, os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], "initial-marker.png"))
    assert welcome["content"]["body"].startswith("Welcome ")
    until("public receipt advanced past Rosemary", lambda: welcome["event_id"] in receipt())
    assert "Read up to here" in json.loads(app.accessible_controls("--status"))
    words = {w["text"]:int(w["top"]) for w in app.words(region=(440, 800), enlarged=True)}
    top, bottom = words["Rosemary"], words["Welcome"]
    assert bottom > top and app.color_area((0, 122, 98), f"240x{bottom-top}+480+{top}") == 480, words
    until("first fully-read marker at Welcome", lambda: "Read up to here" not in json.loads(app.accessible_controls("--status")))
    assert marker() == welcome["event_id"]
    print("PASS: without m.fully_read, the private receipt placed the divider at Rosemary. It stayed after the public receipt advanced and cleared at Welcome.", flush=True)
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    app.press_button("Settings explorer")
    explorer_delay("readMarkerInViewThresholdMs", 3200, 3200)
    explorer_delay("readMarkerOutOfViewThresholdMs", 7200, 7200)
    app.press_button("Close")
    app.type_message("MarkerGardenDraft", left=440)
    preferences(app)
    preferences(laptop)
    laptop.see("3000")
    laptop.see("30000")
    base = post("Clover")
    api(path + "read_markers", "POST", {"m.fully_read":base}, session["access_token"])
    near = post("Lavender")
    start = time.monotonic()
    app.press_button("Back to chat")
    until("receipt before fully-read", lambda: near in receipt())
    assert marker() == base
    until("accessible read marker", lambda: "Read up to here" in json.loads(app.accessible_controls("--status")))
    # Element draws a continuous two-pixel green line across the timeline.
    width = 680 if app.button_bounds("More message options")[0] > 800 else 360
    pixels = app.color_area((0, 122, 98), f"{width}x570+440+65")
    assert pixels == 2 * (width - 20 - 35), (width, pixels)
    app.see("Lavender", left=440)
    until("visible read marker advanced", lambda: marker() == near)
    near_time = time.monotonic() - start
    assert 3.0 <= near_time < 6.7, near_time
    until("marker disappeared at the live end", lambda: "Read up to here" not in json.loads(app.accessible_controls("--status")))
    print(f"PASS: the public receipt arrived first. With Clover's divider visible, m.fully_read advanced to Lavender after {near_time:.2f}s.", flush=True)

    # Hide the list after its timer has started.
    interrupted = post("Mimosa")
    until("receipt before covering chat", lambda: interrupted in receipt())
    app.xdo("key", "ctrl+comma")
    app.see("Appearance", buttons=True)
    time.sleep(3.4)
    assert marker() == near, "a timer advanced the covered room"
    for i in range(36):
        post("Fern" + str(i))
    far = post("Dogwood")
    start = time.monotonic()
    app.press_button("Back to chat")
    app.see("Dogwood", left=440)
    until("read receipt for Dogwood", lambda: far in receipt())
    assert marker() == near
    until("offscreen read marker advanced", lambda: marker() == far)
    far_time = time.monotonic() - start
    assert far_time > near_time + 2.4 and 6.9 <= far_time < 12, (near_time, far_time)
    print(f"PASS: Settings cancelled the visible timer. With Lavender offscreen, Dogwood's receipt arrived before its fully-read marker at {far_time:.2f}s.", flush=True)

    covered = post("Freesia")
    until("receipt before showing shortcuts", lambda: covered in receipt())
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    assert "Send message" not in json.loads(app.accessible_controls())
    incoming = post("Daisy")
    time.sleep(3.4)
    assert marker() == far and incoming not in receipt()
    start = time.monotonic()
    app.xdo("key", "Escape")
    until("receipt after closing shortcuts", lambda: incoming in receipt())
    assert marker() == far
    until("fresh timer after shortcuts", lambda: marker() == incoming)
    duration = time.monotonic() - start
    assert 3.0 <= duration < 6.7, duration
    print(f"PASS: Keyboard hid chat and withheld Daisy's receipt. Escape restored chat and the read marker advanced after {duration:.2f}s.", flush=True)

    hidden = post("Chicory")
    until("receipt before minimising window", lambda: hidden in receipt())
    app.xdo("windowminimize", app.window)
    time.sleep(3.5)
    assert marker() == incoming
    app.xdo("windowactivate", "--sync", app.window)
    until("marker resumed after restoring the window", lambda: marker() == hidden)
    print("PASS: minimising the window cancelled the pending marker. Restoring it advanced Chicory after the window became active again.", flush=True)

    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    (app.config / "config.json").write_text(json.dumps({"setting_defaults":{
        "readMarkerInViewThresholdMs":1600, "readMarkerOutOfViewThresholdMs":4800}}))
    app.start()
    app.see("MarkerGardenDraft", left=440)
    preferences(app)
    app.see("3200")
    app.see("7200")
    app.press_button("Back to chat")
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    explorer_delay("readMarkerInViewThresholdMs", None, 1600)
    explorer_delay("readMarkerOutOfViewThresholdMs", None, 4800)
    app.press_button("Close")
    app.see("MarkerGardenDraft", left=440)
    preferences(app)
    app.see("1600")
    app.see("4800")
    print("PASS: both lifetimes survived restart on the first device. The other device kept its 3000/30000 ms defaults; resetting restored the deployment's 1600/4800 ms.", flush=True)
    print("PASS: the explorer edited both read-marker delays only at device scope. Null removed their overrides, Preferences showed the inherited values and the original draft survived.", flush=True)

    for label in ("in view", "offscreen"):
        save_delay(label, 90000)
    for i in range(80):
        post("Aster" + str(i))
    newest = post("Oleander")
    app.press_button("Back to chat")
    until("receipt for Oleander", lambda: newest in receipt())
    jump = "Jump to first unread message"
    dismiss = "Mark all as read"
    def click_button(label, size):
        bounds = until(label, lambda: app.accessible_controls("--bounds", label).strip())
        x, y, w, h = json.loads(bounds)
        assert w == h == size, (label, bounds)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    click_button(jump, 38)
    app.see("Chicory", left=440)
    until("bar hidden at the marker", lambda: jump not in json.loads(app.accessible_controls()))
    app.press_button("Scroll to most recent messages")
    app.see("Oleander", left=440)
    app.xdo("mousemove", "--window", app.window, 650, 400, "click", "--repeat", 5, 4)
    def anchor():
        return next(((r["text"], int(r["top"])) for r in app.words(region=(440, 800))
                     if r["text"].startswith("Aster") and 180 < int(r["top"]) < 420), None)
    before = until("an intermediate Aster row", anchor)
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    app.xdo("key", "Escape")
    until("same visible row and pixel offset after Keyboard", lambda: anchor() == before)
    print(f"PASS: Ctrl+/ and Escape kept {before[0]} at y={before[1]} above the live edge.", flush=True)
    assert marker() == hidden
    click_button(dismiss, 18)
    try:
        until("mark all as read moved the marker to the receipt", lambda: marker() == newest)
    except AssertionError:
        print("Chicory", hidden, "Oleander", newest, "marker", marker(), "receipt", receipt(),
              "buttons", app.accessible_controls(), flush=True)
        raise
    until("bar hidden with the read marker below", lambda: jump not in json.loads(app.accessible_controls()))
    assert anchor() == before
    app.see("MarkerGardenDraft", left=440)
    print(f"PASS: the unread bar jumped to Chicory, then disappeared. Mark all as read moved the marker to Oleander and kept {before[0]} at y={before[1]} with the draft intact.", flush=True)

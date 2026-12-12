"""Verify the device policy against the requests Synapse actually received."""
import json
import os
import subprocess
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen


def run(alice, desktop, server, room, until):
    base = server + "/_matrix/client/v3/"
    path = "rooms/" + quote(room, safe="") + "/"

    def api(route, data=None):
        headers = {"Authorization":"Bearer " + alice.session()["session"]["access_token"],
                   "Content-Type":"application/json"}
        with urlopen(Request(base + route, headers=headers,
                             data=json.dumps(data).encode() if data is not None else None)) as response:
            return json.load(response)

    def latest():
        return api(path + "messages?dir=b&limit=1")["chunk"][0]

    def marker():
        return api("user/%40alice%3Achatrix.test/" + path + "account_data/m.fully_read")["event_id"]

    def receipt():
        query = "select event_id from receipts_linearized where room_id=? and user_id=? and receipt_type='m.read'"
        return subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import sqlite3,sys; print(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]).fetchone())",
            query, room, "@alice:chatrix.test"], text=True)

    def requests():
        log = subprocess.run(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True).stdout
        return [unquote(line.split('"', 1)[1].split(' HTTP/', 1)[0]) for line in log.splitlines()
                if "{@alice:chatrix.test} Processed request:" in line and '"' in line]

    def typing(app):
        return any(" is typing" in label for label in json.loads(app.accessible_controls("--status")))

    def room_picture(app):
        x, y, w, h = app.button_bounds("Open room settings")
        return app.color_area((237, 74, 163), f"{w}x{h}+{x}+{y}") > 500

    def workshop(app):
        app.button_bounds("Room info: Encrypted workshop")
        app.button_bounds("Send message")

    def tools():
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")

    def restart():
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        workshop(alice)

    start = len(requests())
    alice.sign_in()
    workshop(alice)
    # The first-run card casts a shadow over the lower half of the header photo.
    alice.press_button("Dismiss sections announcement")
    until("header photo unobscured", lambda: "Dismiss sections announcement" not in json.loads(alice.accessible_controls()))
    bob = desktop("bob")
    bob.sign_in()
    workshop(bob)
    alice.enable_device_tools()
    tools()
    alice.button_bounds("Disable bandwidth-heavy features: on")
    alice.press_button("Close")
    bob.type_room_draft("Primula")
    until("incoming typing still visible", lambda: typing(alice))
    bob.press_button("Send message")
    alice.see("Primula", left=440)
    alice.type_room_draft("Cyclamen")
    alice.see("Cyclamen", left=440)
    until("offline sync presence", lambda: any("set_presence=offline" in r for r in requests()[start:]))
    assert not room_picture(alice) and not typing(bob)
    quiet = requests()[start:]
    assert not [r for r in quiet if any(path in r for path in
                ("/thumbnail/", "/typing/", "/read_markers", "/receipt/", "/presence/"))]
    print("PASS: deployment lowBandwidth used offline sync presence and made no avatar, typing, receipt or read marker requests. Alice saw Bob typing and read his encrypted message.", flush=True)

    alice.press_button("Send message")
    bob.see("Cyclamen", left=440)
    event = latest()
    assert event["sender"] == "@alice:chatrix.test"
    assert event["type"] == "m.room.encrypted" and "Cyclamen" not in json.dumps(event["content"])
    assert event["content"]["algorithm"] == "m.megolm.v1.aes-sha2"
    print("PASS: Bob read Cyclamen. Synapse stored Alice's message as a Megolm event with no plaintext body.", flush=True)

    api(path + "read_markers", {"m.fully_read":event["event_id"]})
    bob.type_room_draft("Holly")
    bob.press_button("Send message")
    alice.see("Holly", left=440)
    start = len(requests())
    alice.edit_device_only("lowBandwidth", False, "false")
    until("device override loaded room picture", lambda: room_picture(alice))
    bob.type_room_draft("Freesia")
    bob.press_button("Send message")
    alice.see("Freesia", left=440)
    alice.type_room_draft("Aster")
    until("outgoing typing restored", lambda: typing(bob))
    freesia = latest()["event_id"]
    until("receipt restored", lambda: freesia in receipt())
    until("fully read restored", lambda: marker() == freesia)
    assert any("/thumbnail/" in r for r in requests()[start:])
    restart()
    alice.see("Aster", left=440)
    until("explicit false survived restart", lambda: room_picture(alice))
    print("PASS: the device override restored thumbnails, outgoing typing and read updates. Restart retained the picture and draft.", flush=True)

    alice.type_room_draft("Bud")
    until("typing before enabling bandwidth savings", lambda: typing(bob))
    tools()
    alice.press_button("Disable bandwidth-heavy features: off")
    alice.button_bounds("Disable bandwidth-heavy features: on")
    until("turning on cleared typing", lambda: not typing(bob))
    alice.press_button("Close")
    until("cached photo hidden", lambda: not room_picture(alice))
    restart()
    alice.see("AsterBud", left=440)
    assert not room_picture(alice)
    laptop = desktop("laptop")
    laptop.sign_in("alice")
    workshop(laptop)
    until("second device shows picture", lambda: room_picture(laptop))
    laptop.type_room_draft("Heather")
    until("second device sends typing", lambda: typing(bob))
    alice.edit_device_only("lowBandwidth", None, "true")
    assert not room_picture(alice) and room_picture(laptop)
    appearance = alice.data / alice.session()["store"] / "appearance.json"
    assert "lowBandwidth" not in json.loads(appearance.read_text())
    print("PASS: the toolbox switch cleared active typing and hid cached avatars across restart. Reset followed deployment, the other device showed photos and sent typing, and the draft survived.", flush=True)

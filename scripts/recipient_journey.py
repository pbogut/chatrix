import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen

from devtools_journey import matrix
from identity_journey import check_trust, enable_recovery, open_dm, open_settings, scroll_settings, verify_peers


def recipients(alice, desktop, room, until):
    def workshop_messages():
        session = alice.session()["session"]
        path = "rooms/" + quote(room, safe="") + "/messages?dir=b&limit=20"
        events = matrix(os.environ["CHATRIX_TEST_SERVER"], session, path)["chunk"]
        return {e["event_id"]: e["type"] for e in events
                if e["sender"] == session["user_id"] and e["type"] in ("m.room.encrypted", "m.room.message")}

    def open_policy(app):
        open_settings(app)
        app.click("Encryption", buttons=True)
        scroll_settings(app, True)
        app.click("Never", buttons=True)

    bob = desktop("bob")
    bob.login()
    for app in (alice, bob):
        enable_recovery(app)
    open_dm(alice)
    for label in ("Verified", "Untrusted"):
        assert not alice.accessible_controls("--image-bounds", label).strip()
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.open_room_people()
    verify_peers(alice, bob, until)
    open_dm(alice)
    check_trust(alice, "Verified", until)
    assert "Messages in this room are not end-to-end encrypted" in json.loads(alice.accessible_controls("--status"))
    alice.press_button("Room info: Workshop DM")
    until("unencrypted DM badge", lambda: "Unencrypted" in json.loads(alice.accessible_controls("--status")))
    assert "Untrusted" not in json.loads(alice.accessible_controls("--status"))
    other = desktop("unverified")
    other.login("bob")
    check_trust(alice, "Untrusted", until)
    until("new device warning beside the encryption badge", lambda:
          {"Untrusted", "Unencrypted"} <= set(json.loads(alice.accessible_controls("--status"))))
    x, y, w, h = json.loads(alice.accessible_controls("--status-bounds", "Untrusted", "800", "1120"))
    assert alice.color_area((71, 0, 0), f"{w}x{h}+{x}+{y}") > 900
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/untrusted-dm.png")
    alice.click("Close", left=800)
    print("PASS: Bob's new session added a red Untrusted badge to the open DM details alongside Unencrypted.", flush=True)
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    until("encrypted workshop selected", lambda: alice.selected() == room)
    alice.button_bounds("Room info: Encrypted workshop")
    assert not alice.accessible_controls("--image-bounds", "Untrusted").strip()
    print("PASS: the unencrypted DM showed no trust icon before verification, then Verified alongside its encryption warning. Bob's new session changed it to Untrusted. The group had no DM icon.", flush=True)
    device = alice.session()["session"]["device_id"]
    alice.send("Marjoram")
    for app in (bob, other):
        app.see("Marjoram", left=440)
    before = workshop_messages()
    alice.type_message("Cardamom")
    open_policy(alice)
    alice.click("Cancel", buttons=True)
    scroll_settings(alice, True)
    alice.click("Never", buttons=True)
    alice.apply_and_restart()
    alice.see("Cardamom", left=440)
    assert alice.selected() == room and alice.session()["session"]["device_id"] == device
    alice.button_bounds("Room info: Encrypted workshop")
    assert workshop_messages() == before, "Cardamom was sent before clicking Send"
    x, y, w, h = alice.button_bounds("Send message")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    bob.see("Cardamom", left=440)
    other.see("decryption", left=440)
    assert not any(w["text"] == "Cardamom" for w in other.words())
    sent = [kind for event_id, kind in workshop_messages().items() if event_id not in before]
    assert sent == ["m.room.encrypted"], sent
    print("PASS: both devices read Marjoram. After restart, Alice sent the restored Cardamom draft once to the workshop. Only the SAS-verified device read it.", flush=True)
    bob.send("Saffron")
    other.see("Saffron", left=440)
    open_policy(alice)
    alice.see("Unverified")
    alice.apply_and_restart()
    alice.see("Saffron", left=440)
    alice.send("Tarragon")
    for app in (bob, other):
        app.see("Tarragon", left=440)
    assert alice.session()["session"]["device_id"] == device
    print("PASS: Bob's sender policy was unchanged. After Alice disabled the restriction both devices decrypted her next message.", flush=True)

    def post(app, path, body):
        req = Request(os.environ["CHATRIX_TEST_SERVER"] + "/_matrix/client/v3/" + path,
                      json.dumps(body).encode(), {"Content-Type":"application/json",
                      "Authorization":"Bearer " + app.session()["session"]["access_token"]})
        with urlopen(req) as response:
            return json.load(response)
    herbarium = post(alice, "createRoom", {"name":"Herbarium", "invite":["@bob:chatrix.test"],
                     "initial_state":[{"type":"m.room.encryption", "state_key":"",
                                       "content":{"algorithm":"m.megolm.v1.aes-sha2"}}]})["room_id"]
    post(bob, "join/" + quote(herbarium, safe=""), {})
    def select(app, name):
        app.all_rooms()
        app.click(name, left=70, right=438)
        expected = herbarium if name == "Herbarium" else room
        until(f"{app.name}: {name} selected", lambda: app.selected() == expected)
        title = "Herbarium" if expected == herbarium else "Encrypted workshop"
        until(f"{app.name}: {title} header", lambda: "Room info: " + title in json.loads(app.accessible_controls()))
    def open_recipients(app):
        app.press_button("Open room settings")
        app.button_bounds("Timeline visibility")
        app.press_button("Security & Privacy")
        app.button_bounds("Back to General")
    def set_choice(app, choice):
        app.press_button(choice)
        until("recipient choice saved", lambda: choice not in json.loads(app.accessible_controls()))
        app.press_button("Back to chat")
    for app in (alice, bob, other):
        select(app, "Herbarium")
    alice.send("Cress")
    for app in (bob, other):
        app.see("Cress", left=440)
    open_recipients(alice)
    set_choice(alice, "Verified devices only")
    alice.send("Verbena")
    bob.see("Verbena", left=440)
    other.see("decryption", left=440)
    assert not any(w["text"] == "Verbena" for w in other.words())

    laptop = desktop("laptop")
    laptop.login("alice")
    select(laptop, "Herbarium")
    laptop.send("Thyme")
    for app in (bob, other):
        app.see("Thyme", left=440)
    for app in (alice, bob, other):
        select(app, "Encrypted")
    alice.send("Chervil")
    for app in (bob, other):
        app.see("Chervil", left=440)
    print("PASS: only the verified device read Verbena in Herbarium after both devices read Cress there. Both read Chervil in the workshop and Thyme from Alice's other device in Herbarium.", flush=True)
    open_policy(alice)
    alice.apply_and_restart()
    for app in (alice, bob, other):
        select(app, "Herbarium")
    open_recipients(alice)
    try:
        until("explicit choice survived restart", lambda: "Use device setting (verified devices only)" in json.loads(alice.accessible_controls()))
    except AssertionError as error:
        raise AssertionError(f"Room {alice.selected()} after restart: {alice.accessible_controls()}") from error
    assert "Verified devices only" not in json.loads(alice.accessible_controls())
    set_choice(alice, "Allow unverified devices")
    alice.send("Sorrel")
    for app in (bob, other):
        app.see("Sorrel", left=440)
    open_recipients(alice)
    set_choice(alice, "Use device setting (verified devices only)")
    alice.send("Anise")
    bob.see("Anise", left=440)
    def withheld_after(message):
        words = other.words()
        y = next((int(w["top"]) for w in words if w["text"] == message), None)
        return y is not None and any("decryption" in w["text"].lower() and int(w["top"]) > y for w in words)
    until("reset withheld the next message after Sorrel", lambda: withheld_after("Sorrel"))
    assert not any(w["text"] == "Anise" for w in other.words())
    print("PASS: after restart, allowing unverified devices in Herbarium overrode the verified-only device default. Inheriting it again withheld the next room key from the unverified receiver.", flush=True)

    def restart(advanced):
        alice.xdo("key", "alt+F4")
        until("sender closed", lambda: not alice.run("xdotool", "search", "--onlyvisible", "--class", "^chatrix$", check=False).stdout.strip())
        (alice.config / "config.json").write_text(json.dumps({"setting_defaults":{"UIFeature.advancedEncryption":advanced}}))
        alice.start()
        alice.button_bounds("Room info: Herbarium")
        assert alice.session()["session"]["device_id"] == device

    key = "blacklistUnverifiedDevices"
    def inspect(global_value, local_value):
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button(key)
        until("recipient settings", lambda: {
            "Value: " + json.dumps(global_value), "Value in this room: " + json.dumps(local_value)
        }.issubset(json.loads(alice.accessible_controls("--status"))))

    def send_from_chat(body):
        alice.type_room_draft(body)
        alice.press_button("Send message")
        alice.see(body, left=440)

    alice.enable_device_tools()
    open_recipients(alice)
    set_choice(alice, "Verified devices only")
    restart(False)
    open_recipients(alice)
    alice.button_bounds("Back to chat")
    assert "Allow unverified devices" not in json.loads(alice.accessible_controls())
    alice.press_button("Back to chat")
    open_settings(alice)
    alice.press_button("Encryption")
    alice.button_bounds("Reset cryptographic identity")
    assert not any(name.startswith("Never send encrypted messages") for name in json.loads(alice.accessible_controls()))
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    inspect(False, False)
    assert not any(name.startswith("Edit ") for name in json.loads(alice.accessible_controls()))
    alice.press_button("Close")
    send_from_chat("Basil")
    for app in (bob, other):
        app.see("Basil", left=440)
    for app in (alice, bob, other):
        select(app, "Encrypted")
    send_from_chat("Rosemary")
    for app in (bob, other):
        app.see("Rosemary", left=440)
    print("PASS: UIFeature.advancedEncryption=false allowed both devices to read Basil in a restricted room and Rosemary under the restricted device default.", flush=True)
    for app in (alice, bob, other):
        select(app, "Herbarium")
    restart(True)
    open_recipients(alice)
    alice.button_bounds("Use device setting (verified devices only)")
    assert "Verified devices only" not in json.loads(alice.accessible_controls())
    alice.press_button("Back to chat")
    send_from_chat("Oregano")
    bob.see("Oregano", left=440)
    until("strict delivery restored", lambda: withheld_after("Basil"))
    assert not any(w["text"] == "Oregano" for w in other.words())
    print("PASS: enabling advanced encryption again restored both choices and only the verified device read Oregano.", flush=True)

    scopes = ("Device", "Room on this device")
    alice.edit_setting(key, scopes[1], False, "true", scopes, invalid=1, error_word="true", expected_room="false")
    send_from_chat("Fennel")
    for app in (bob, other):
        app.see("Fennel", left=440)
    alice.edit_setting(key, scopes[1], None, "true", scopes, expected_room="true")
    send_from_chat("Parsley")
    bob.see("Parsley", left=440)
    until("inherited strict delivery", lambda: withheld_after("Fennel"))
    assert not any(w["text"] == "Parsley" for w in other.words())
    print("PASS: the explorer rejected a number. The room override let both devices read Fennel. Reset withheld Parsley from the unverified device.", flush=True)

    marker = alice.data / alice.session()["store"] / "verified-recipients-only"
    alice.type_room_draft("Coriander")
    for current, value in ((True, False), (False, None)):
        inspect(current, current)
        alice.press_button("Edit Device")
        alice.click("JSON", dy=34)
        alice.xdo("key", "ctrl+a", "type", json.dumps(value))
        alice.apply_and_restart()
        alice.see("Coriander", left=440)
        assert alice.session()["session"]["device_id"] == device
        if value is None:
            assert not marker.exists()
        else:
            assert json.loads(marker.read_text()) is False
    inspect(False, False)
    alice.press_button("Close")
    alice.press_button("Send message")
    for app in (bob, other):
        app.see("Coriander", left=440)
    print("PASS: explicit false and null survived separate explorer restarts. Reset removed the device override and both devices read the restored Coriander draft.", flush=True)

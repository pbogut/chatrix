import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen

from identity_journey import enable_recovery, open_settings, scroll_settings, verify_peers


def recipients(alice, desktop, room, until):
    def open_policy(app):
        open_settings(app)
        app.click("Encryption", buttons=True)
        scroll_settings(app, True)
        app.click("Never", buttons=True)

    bob = desktop("bob")
    bob.login()
    for app in (alice, bob):
        enable_recovery(app)
    verify_peers(alice, bob, until)
    other = desktop("unverified")
    other.login("bob")
    # Contact verification opens its DM. Return explicitly to the encrypted room.
    alice.click("All", left=0, right=70)
    alice.click("Encrypted", left=70, right=438)
    until("encrypted workshop selected", lambda: alice.selected() == room)
    device = alice.session()["session"]["device_id"]
    alice.send("Marjoram")
    for app in (bob, other):
        app.see("Marjoram", left=440)
    alice.type_message("Cardamom")
    open_policy(alice)
    alice.click("Cancel", buttons=True)
    scroll_settings(alice, True)
    alice.click("Never", buttons=True)
    alice.apply_and_restart()
    alice.see("Cardamom", left=440)
    assert alice.selected() == room and alice.session()["session"]["device_id"] == device
    alice.click("Send", left=440)
    bob.see("Cardamom", left=440)
    other.see("decryption", left=440)
    assert not any(w["text"] == "Cardamom" for w in other.words())
    print("PASS: both devices read Marjoram. After enabling verified recipients, only the SAS-verified device read the restored Cardamom draft.", flush=True)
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
        app.click("All", right=70)
        app.click(name, left=70, right=438)
        expected = herbarium if name == "Herbarium" else room
        until(f"{app.name}: {name} selected", lambda: app.selected() == expected)
        title = "Herbarium" if expected == herbarium else "Encrypted workshop"
        until(f"{app.name}: {title} header", lambda: "Room info: " + title in json.loads(app.accessible_controls()))
    def open_recipients(app):
        app.press_button("Open room settings")
        app.press_button("Security & Privacy")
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
    def withheld_after_sorrel():
        words = other.words()
        y = next((int(w["top"]) for w in words if w["text"] == "Sorrel"), None)
        return y is not None and any("decryption" in w["text"].lower() and int(w["top"]) > y for w in words)
    until("reset withheld the next message after Sorrel", withheld_after_sorrel)
    assert not any(w["text"] == "Anise" for w in other.words())
    print("PASS: after restart, allowing unverified devices in Herbarium overrode the verified-only device default. Inheriting it again withheld the next room key from the unverified receiver.", flush=True)

import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, until, server):
    def menu(app, text, action=None):
        bounds = app.see(text, left=440)
        app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
        if action:
            app.press_button(action)
        else:
            until("message menu open", lambda: "View source" in json.loads(app.accessible_controls()))

    def copy(label):
        alice.press_button("Copy " + label)
        return alice.run("xclip", "-selection", "clipboard", "-o").stdout

    def read_encrypted(text):
        menu(alice, text, "View source")
        alice.see("source")
        event = copy("event ID")
        clear = json.loads(copy("decrypted event source"))
        alice.press_button("Show original event source")
        original = json.loads(copy("original event source"))
        assert original["type"] == "m.room.encrypted" and original["event_id"] == event
        assert clear["type"] == "m.room.message" and clear["event_id"] == event
        assert copy("room ID") == alice.selected()
        path = "/rooms/" + quote(alice.selected(), safe="") + "/event/" + quote(event, safe="")
        request = Request(server + "/_matrix/client/v3" + path,
                          headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"]})
        with urlopen(request) as response:
            assert original["content"] == json.load(response)["content"]
        alice.press_button("Close")
        alice.see("DraftWillow", left=440)
        return event, clear["content"]

    bob.send("Nectarine")
    alice.type_message("DraftWillow")
    first, content = read_encrypted("Nectarine")
    assert content["body"] == "Nectarine"
    menu(bob, "Nectarine", "Edit")
    # The action editor is on the same row as its confirmation button.
    left, top, _, height = until("message edit field", lambda: json.loads(
        bob.accessible_controls("--bounds", "Confirm Edit").strip() or "null"))
    bob.xdo("mousemove", "--window", bob.window, left - 12, top + height // 2, "click", 1,
            "key", "ctrl+a", "type", "Clementine")
    bob.press_button("Confirm Edit")
    second, edit = read_encrypted("Clementine")
    assert second != first and edit["m.relates_to"] == {"rel_type":"m.replace", "event_id":first}
    assert edit["m.new_content"]["body"] == "Clementine"
    print("PASS: View source showed decrypted JSON and Synapse's ciphertext for the same event. After Bob's edit it showed the replacement ID, replacement content and relation to the original.", flush=True)

    alice.click("DM", left=70, right=438)
    until("opened Workshop DM", lambda: "Room info: Workshop DM" in json.loads(alice.accessible_controls()))

    from session_record_journey import account_data
    session = alice.session()["session"]
    def developer_settings():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Preferences")

    def send(txn, text, relation=None):
        body = {"msgtype":"m.text", "body":text}
        if relation:
            body["m.relates_to"] = relation
        url = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/send/m.room.message/" + txn
        request = Request(url, method="PUT", data=json.dumps(body).encode(),
                          headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"],
                                   "Content-Type":"application/json"})
        with urlopen(request) as response:
            return json.load(response)["event_id"]

    root = send("original", "Huckleberry")
    menu(alice, "Huckleberry", "View source")
    plain = json.loads(copy("original event source"))
    assert plain["type"] == "m.room.message" and plain["content"]["body"] == "Huckleberry"
    assert plain["event_id"] == copy("event ID") == root
    assert not any("decrypted" in label for label in json.loads(alice.accessible_controls()))
    alice.press_button("Close")
    alice.see("Huckleberry", left=440)
    print("PASS: In an unencrypted DM, the original source opened directly and had no decryption controls.", flush=True)
    for i in range(35):
        send(str(i), f"Leaf {i}")
    send("reply", "Cloudberry", {"m.in_reply_to":{"event_id":root}})
    alice.type_message("DraftFern")
    menu(alice, "Cloudberry")
    assert "View related event" not in json.loads(alice.accessible_controls())
    alice.press_button("Close")
    developer_settings()
    alice.press_button("Developer mode: off")
    until("synced developer mode", lambda: account_data(server, session, "im.vector.web.settings").get("developerMode") is True)
    alice.press_button("Back to chat")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    menu(alice, "Cloudberry", "View related event")
    alice.see("Huckleberry", left=440)
    alice.see("DraftFern", left=440)
    menu(alice, "Huckleberry")
    assert "View related event" not in json.loads(alice.accessible_controls())
    alice.press_button("Close")
    developer_settings()
    alice.press_button("Use default developer mode")
    until("removed developer mode override", lambda: "developerMode" not in account_data(server, session, "im.vector.web.settings"))
    print("PASS: the reply's related-event action appeared after enabling developer mode and restarting. It revealed Huckleberry 35 messages earlier and kept the draft. The root had no related-event action; reset removed the account override.", flush=True)

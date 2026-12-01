import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, until, server):
    def menu(app, text, action):
        bounds = app.see(text, left=440)
        app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
        app.press_button(action)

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
    menu(alice, "Welcome", "View source")
    plain = json.loads(copy("original event source"))
    assert plain["type"] == "m.room.message" and "Welcome" in plain["content"]["body"]
    assert plain["event_id"] == copy("event ID")
    assert not any("decrypted" in label for label in json.loads(alice.accessible_controls()))
    alice.press_button("Close")
    alice.see("Welcome", left=440)
    print("PASS: In an unencrypted DM, the original source opened directly and had no decryption controls.", flush=True)

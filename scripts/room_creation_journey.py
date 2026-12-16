import json
import os
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server, workshop, forced_private, until):
    session = app.session()["session"]

    def api(path, token=session["access_token"]):
        req = Request(server + "/_matrix/client/v3/" + path, headers={"Authorization":"Bearer " + token})
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    def check(room, encrypted):
        events = api("rooms/" + quote(room, safe="") + "/state")
        algorithms = [e["content"].get("algorithm") for e in events if e["type"] == "m.room.encryption"]
        assert algorithms == (["m.megolm.v1.aes-sha2"] if encrypted else []), algorithms
        return events

    def controls():
        return json.loads(app.accessible_controls())

    def directory_requests():
        lines = subprocess.check_output(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                                         stderr=subprocess.STDOUT, text=True)
        return sum("Processed request:" in line and "/user_directory/search" in line for line in lines.splitlines())

    app.type_message("PickerDraft")
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "bob")
    app.button_bounds("Open Workshop DM")
    app.xdo("key", "Down", "Down", "Down", "Return")
    app.button_bounds("Search user directory")
    assert "Open Workshop DM" in controls() and "Message @bob:chatrix.test" not in controls()
    before = directory_requests()
    app.press_button("Search user directory")
    until("submitted Bob's directory query", lambda: directory_requests() == before + 1)
    assert "Message @bob:chatrix.test" not in controls()
    app.xdo("key", "ctrl+a", "type", "@fern:chatrix.test")
    until("cleared previous suggestions", lambda: "Open Workshop DM" not in controls())
    assert directory_requests() == before + 1
    app.xdo("key", "Return")
    app.button_bounds("Message @fern:chatrix.test")
    assert directory_requests() == before + 2
    rooms = set(api("joined_rooms")["joined_rooms"])
    app.xdo("key", "Return")
    send = "Send message to @fern:chatrix.test"
    app.button_bounds(send)
    app.xdo("type", "NotSent")
    app.xdo("key", "Escape")
    app.button_bounds("Message @fern:chatrix.test")
    assert set(api("joined_rooms")["joined_rooms"]) == rooms
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    app.press_button("Message @fern:chatrix.test")
    app.button_bounds(send)
    app.xdo("type", "Snowdrop")
    app.see("Snowdrop")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-first-message.png")
    assert set(api("joined_rooms")["joined_rooms"]) == rooms
    app.xdo("key", "Return")
    until("new DM closed the picker", lambda: "Back to People" not in controls() and app.selected() not in rooms)
    app.see("Snowdrop", left=82)
    fern = app.selected()
    assert set(api("joined_rooms")["joined_rooms"]) == rooms | {fern}
    check(fern, forced_private)
    def messages():
        return [e for e in api("rooms/" + quote(fern, safe="") + "/messages?dir=b&limit=20")["chunk"]
                if e["type"] in ("m.room.message", "m.room.encrypted")]
    sent = until("one first message", messages)
    assert len(sent) == 1 and sent[0]["type"] == ("m.room.encrypted" if forced_private else "m.room.message"), sent
    if not forced_private:
        assert sent[0]["content"]["body"] == "Snowdrop"
    app.xdo("type", "FernDraft")
    app.see("FernDraft", left=82)
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Encrypted workshop")
    app.xdo("key", "Return")
    app.see("PickerDraft", left=440)
    app.xdo("key", "ctrl+a", "BackSpace")
    print("PASS: Ctrl+K > People kept Bob's existing DM, queried the directory only on request and cancelled Fern's first message without an invitation. Sending Snowdrop at 640 px created one DM and one event under the server's encryption policy. Both drafts stayed separate.", flush=True)

    app.xdo("key", "ctrl+alt+h")
    app.press_button("Create a Group Chat")
    app.see("encrypted" if forced_private else "unencrypted")
    app.xdo("type", "Cloister")
    app.press_button("Create room")
    until("created Cloister", lambda: "Room info: Cloister" in json.loads(app.accessible_controls()))
    group = app.selected()
    check(group, forced_private)

    app.xdo("key", "ctrl+alt+h")
    app.press_button("Send a Direct Message")
    app.xdo("type", "@charlie:chatrix.test")
    app.press_button("Find or message")
    direct = until("new DM selected", lambda: app.selected() if app.selected() not in ("", group, workshop) else None)
    events = check(direct, forced_private)
    assert any(e["type"] == "m.room.member" and e["state_key"] == "@charlie:chatrix.test" and
               e["content"]["membership"] == "invite" and e["content"]["is_direct"] for e in events)

    app.type_message("MenuDraft")
    app.focus_button("New conversation")
    app.xdo("key", "Return")
    def focused(label):
        until("focused " + label, lambda: label in json.loads(app.accessible_controls("--focused")))
    focused("Start chat")
    app.xdo("key", "End")
    focused("New section")
    app.xdo("key", "Return")
    app.press_button("Cancel section")
    app.press_button("New conversation")
    app.press_button("Start chat")
    app.see("Find", left=70, right=438)
    app.button_bounds("Find or message")
    app.xdo("type", "bob")
    app.xdo("key", "Return")
    app.press_button("Message @bob:chatrix.test")
    app.button_bounds("Room info: Workshop DM")
    app.press_button("New conversation")
    app.press_button("New room")
    app.button_bounds("Cancel room creation")
    app.xdo("type", "Cypress")
    assert "Encryption: on" not in json.loads(app.accessible_controls())
    assert "Encryption: off" not in json.loads(app.accessible_controls())
    app.press_button("Create room")
    app.button_bounds("Room info: Cypress")
    check(app.selected(), forced_private)
    app.press_button("New conversation")
    app.press_button("Start chat")
    app.button_bounds("Find or message")
    app.xdo("type", "@charlie:chatrix.test")
    app.press_button("Find or message")
    app.see("MenuDraft", left=440)
    assert app.selected() == direct
    print("PASS: New conversation opened New section by keyboard, found Bob, created Cypress under the server policy and returned to Charlie's draft.", flush=True)
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    def collapsed():
        controls = json.loads(app.accessible_controls())
        return "Send message" in controls and not {"New conversation", "Find or message"}.intersection(controls)
    until("narrow list collapsed", collapsed)
    app.press_button("Home")
    app.press_button("New conversation")
    app.press_button("Start chat")
    app.button_bounds("Find or message")
    app.xdo("type", "@charlie:chatrix.test")
    app.xdo("key", "Return")
    app.see("MenuDraft", left=84)
    assert collapsed() and app.selected() == direct
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.button_bounds("New conversation")
    print("PASS: selecting the open DM again at 640 px closed the sidebar and kept its draft.", flush=True)

    app.open_directory()
    until("private room creation form", lambda: "Private" in json.loads(app.accessible_controls()))
    assert "Encryption: on" not in json.loads(app.accessible_controls())
    assert "Encryption: off" not in json.loads(app.accessible_controls())
    app.press_button("Private")
    app.click("Name", left=70, right=438)
    app.xdo("type", "Courtyard")
    app.press_button("Create with this name")
    until("created Courtyard", lambda: "Room info: Courtyard" in json.loads(app.accessible_controls()))
    events = check(app.selected(), False)
    assert any(e["type"] == "m.room.join_rules" and e["content"]["join_rule"] == "public" for e in events)
    app.all_rooms()
    app.click("Encrypted", left=70, right=438)
    until("returned to workshop", lambda: app.selected() == workshop)
    print(f"PASS: Home created a private group and a direct invitation with encryption {'required' if forced_private else 'disabled'}. The directory created an unencrypted public room under the same discovery policy.", flush=True)

import json
import os
import subprocess
from threading import Event
from urllib.parse import quote
from urllib.request import Request, urlopen


def partial_creation_sync(server, cleanup):
    """Deliver only m.room.create until each new chat echoes the first message."""
    from room_loading_journey import matrix_proxy
    creating = Event()
    delayed = {}
    withheld = set()
    def intercept(path, body):
        if path.endswith("/createRoom") and "@fern:chatrix.test" in json.loads(body).get("invite", []):
            creating.set()
    def edit_sync(sync):
        for room, data in sync.get("rooms", {}).get("join", {}).items():
            state = data.get("state", {}).get("events", [])
            timeline = data.get("timeline", {}).get("events", [])
            if creating.is_set() and any(e["type"] == "m.room.create" and e["sender"] == "@alice:chatrix.test"
                                         for e in state + timeline):
                creating.clear()
                delayed[room] = []
                withheld.add(room)
            if room not in delayed:
                continue
            if any(e["type"] in ("m.room.encrypted", "m.room.message") for e in timeline):
                data.setdefault("state", {})["events"] = delayed.pop(room) + state
                continue
            for events in (state, timeline):
                delayed[room].extend(e for e in events if "state_key" in e and e["type"] != "m.room.create")
                events[:] = [e for e in events if e["type"] == "m.room.create"]
    return matrix_proxy(server, cleanup, intercept, edit_sync=edit_sync), withheld


def run(app, server, workshop, forced_private, until, withheld=None):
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
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-first-chat.png")
    fern = app.selected()
    assert set(api("joined_rooms")["joined_rooms"]) == rooms | {fern}
    check(fern, forced_private)
    def messages(room):
        return [e for e in api("rooms/" + quote(room, safe="") + "/messages?dir=b&limit=20")["chunk"]
                if e["type"] in ("m.room.message", "m.room.encrypted")]
    sent = until("one first message", lambda: messages(fern))
    assert len(sent) == 1 and sent[0]["type"] == ("m.room.encrypted" if forced_private else "m.room.message"), sent
    if not forced_private:
        assert sent[0]["content"]["body"] == "Snowdrop"
    app.xdo("type", "FernDraft")
    app.see("FernDraft", left=82)
    def copied_draft():
        app.xdo("key", "ctrl+a", "ctrl+c")
        return app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
    for key, expected in (("Up", "Snowdrop"), ("Down", "FernDraft")):
        app.xdo("key", "ctrl+alt+" + key)
        try:
            until("first message history: " + expected, lambda: copied_draft() == expected)
        finally:
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/history-" + key + ".png")
    assert len(messages(fern)) == 1
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Encrypted workshop")
    app.xdo("key", "Return")
    app.see("PickerDraft", left=440)
    before = set(api("joined_rooms")["joined_rooms"])
    bob_id, fern_id = "@bob:chatrix.test", "@fern:chatrix.test"
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "bob")
    app.press_button("People")
    app.button_bounds("Search user directory")
    app.xdo("key", "Up", "Return")
    app.button_bounds("Add " + bob_id)
    assert "Add " + fern_id not in controls()
    app.xdo("key", "Return")
    app.button_bounds("Remove " + bob_id)
    assert "Add " + bob_id not in controls()
    app.xdo("key", "Escape")
    app.button_bounds("Open Workshop DM")
    assert "Message " + fern_id not in controls()
    app.xdo("key", "Up", "Return")
    app.press_button("Add " + bob_id)
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    app.press_button("Add " + fern_id)
    app.button_bounds("Remove " + fern_id)
    app.xdo("key", "BackSpace")
    app.button_bounds("Remove " + bob_id)
    app.press_button("Add " + fern_id)
    app.press_button("Remove " + fern_id)
    app.xdo("type", "fern")
    app.button_bounds("Add " + fern_id)
    app.xdo("key", "Return")
    app.button_bounds("Remove " + fern_id)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/group-recipients.png")
    app.xdo("key", "Tab", "Tab")
    until("Start chat focused", lambda: "Start chat" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    app.button_bounds("Send group message")
    app.xdo("type", "Cancelled")
    app.xdo("key", "Escape")
    app.button_bounds("Remove " + bob_id)
    app.button_bounds("Remove " + fern_id)
    app.press_button("Start chat")
    app.button_bounds("Send group message")
    app.xdo("type", "Bluebell")
    app.see("Bluebell")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/group-first-message.png")
    assert set(api("joined_rooms")["joined_rooms"]) == before
    app.xdo("key", "Return")
    until("group selected", lambda: "Back to recipients" not in controls() and app.selected() not in before)
    group = app.selected()
    assert set(api("joined_rooms")["joined_rooms"]) == before | {group}
    state = check(group, forced_private)
    invites = {e["state_key"]: e["content"] for e in state
               if e["type"] == "m.room.member" and e["content"]["membership"] == "invite"}
    assert set(invites) == {bob_id, fern_id} and not any(i.get("is_direct") for i in invites.values())
    assert any(e["type"] == "m.room.history_visibility" and e["content"]["history_visibility"] == "invited" for e in state)
    assert any(e["type"] == "m.room.join_rules" and e["content"]["join_rule"] == "invite" for e in state)
    sent = until("one group message", lambda: messages(group))
    assert len(sent) == 1 and sent[0]["type"] == ("m.room.encrypted" if forced_private else "m.room.message")
    if withheld is not None:
        assert withheld == {fern, group}, withheld
        print("PASS: sync delivered only creation state for the new DM and group. Both first messages arrived encrypted exactly once.", flush=True)
    if not forced_private:
        assert sent[0]["content"]["body"] == "Bluebell"
    app.xdo("type", "GroupDraft")
    app.see("GroupDraft", left=82)
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", fern_id)
    app.press_button("People")
    app.button_bounds("Search user directory")
    app.xdo("key", "Up", "Return")
    app.press_button("Add " + fern_id)
    app.press_button("Start chat")
    app.see("FernDraft", left=82)
    assert app.selected() == fern
    assert set(api("joined_rooms")["joined_rooms"]) == before | {group}
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Encrypted workshop")
    app.xdo("key", "Return")
    app.see("PickerDraft", left=440)
    print("PASS: Ctrl+K > People > Start a group chat kept the query and allowed removing recipients. Only sending Bluebell invited Bob and Fern to one private room. The group and workshop drafts stayed separate.", flush=True)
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

    if forced_private:
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "@mint:chatrix.test")
        app.press_button("People")
        app.press_button("Search user directory")
        app.button_bounds("Message @mint:chatrix.test")
        app.xdo("key", "Up", "Return")
        app.press_button("Add @mint:chatrix.test")
        app.press_button("Start chat")
        app.button_bounds("Send message to @mint:chatrix.test")
        app.xdo("type", "/msg @bob:chatrix.test LaurelDraft")
        before = set(api("joined_rooms")["joined_rooms"])
        # Reject the selection write after Synapse creates the DM, before
        # Chatrix can queue the first message. The SDK draft store still works.
        selection = app.data / app.session()["store"] / "selection.json"
        backup = selection.with_suffix(".backup")
        selection.rename(backup)
        selection.mkdir()
        try:
            app.xdo("key", "Return")
            until("first message moved out of the picker", lambda: "Back to recipients" not in controls())
            app.see("LaurelDraft", left=440)
        finally:
            selection.rmdir()
            backup.rename(selection)
        mint, = set(api("joined_rooms")["joined_rooms"]) - before
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.button_bounds("Choose room emoji")
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "@mint:chatrix.test")
        until("Mint DM result", lambda: any(s.startswith("Open ") and "mint" in s.lower() for s in controls()))
        app.xdo("key", "Return")
        until("Mint composer ready", lambda: "Close room switcher" not in controls() and "Choose room emoji" in controls())
        app.see("LaurelDraft", left=440)
        assert app.selected() == mint
        assert not messages(mint)
        try:
            until("restored draft focused", lambda: copied_draft() == "/plain /msg @bob:chatrix.test LaurelDraft")
            app.xdo("key", "Return")
            assert len(until("sent the restored draft", lambda: messages(mint))) == 1
        finally:
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/mint-retry.png")
        assert set(api("joined_rooms")["joined_rooms"]) == before | {mint}
        print("PASS: after a failed selection write, the unsent first message survived restart in Mint's new DM. Enter sent one event without another invitation.", flush=True)

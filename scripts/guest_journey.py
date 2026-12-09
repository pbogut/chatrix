import json
import os
from pathlib import Path
from urllib.request import Request, urlopen


def denied(app, server):
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    app.see("disabled")
    assert not (app.data / "session.json").exists()
    assert not list(app.data.glob("device-*"))
    app.click("Matrix", 30)
    app.xdo("type", "alice")
    app.click("Password", 30)
    app.xdo("type", "chatrix-test-password")
    app.press_button("Sign in")
    app.see("Encrypted")
    assert app.session()["guest"] is False
    print("PASS: a homeserver denying guests left no session or device store; ordinary sign-in still worked.", flush=True)


def run(app, server, until, stop):
    artifacts = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    def api(path, data, token=None, method="POST"):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             data=None if data is None else json.dumps(data).encode(), headers=headers, method=method)) as response:
            return json.load(response)
    owner = api("login", {"type": "m.login.password", "identifier": {
        "type": "m.id.user", "user": "alice"}, "password": "chatrix-test-password"})["access_token"]
    room = api("createRoom", {"name": "GuestGarden", "topic": "GardenTopic", "preset": "public_chat", "visibility": "public",
        "initial_state": [
            {"type": "m.room.guest_access", "state_key": "", "content": {"guest_access": "can_join"}},
            {"type": "m.room.history_visibility", "state_key": "", "content": {"history_visibility": "world_readable"}},
        ]}, owner)["room_id"]
    root = api(f"rooms/{room}/send/m.room.message/guest-history",
        {"msgtype": "m.text", "body": "GuestMarigold"}, owner, "PUT")["event_id"]
    api(f"rooms/{room}/send/m.room.message/guest-reply",
        {"msgtype": "m.text", "body": "GuestClover", "m.relates_to": {
            "rel_type": "m.thread", "event_id": root, "is_falling_back": True,
            "m.in_reply_to": {"event_id": root}}}, owner, "PUT")
    api(f"rooms/{room}/send/org.matrix.msc3381.poll.start/guest-poll", {
        "org.matrix.msc3381.poll.start": {
            "question": {"org.matrix.msc1767.text": "GuestPrimrose"},
            "kind": "org.matrix.msc3381.poll.disclosed", "max_selections": 1,
            "answers": [{"id": "yes", "org.matrix.msc1767.text": "Yes"},
                        {"id": "no", "org.matrix.msc1767.text": "No"}]},
        "org.matrix.msc1767.text": "GuestPrimrose"}, owner, "PUT")
    knock_room = api("createRoom", {"name": "GuestKnockGarden", "preset": "private_chat",
        "visibility": "public", "initial_state": [
            {"type": "m.room.join_rules", "state_key": "", "content": {"join_rule": "knock"}},
        ]}, owner)["room_id"]
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    session_file = app.data / "session.json"
    until("saved guest session", session_file.exists)
    original = json.loads(session_file.read_text())
    assert original["guest"] is True
    app.press_button("Account menu")
    app.press_button("Welcome home")
    for action in ("Send a Direct Message", "Create a Group Chat", "Create space"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    print("PASS: guest chat and space creation opened registration; cancellation retained the same guest.", flush=True)
    app.press_button("Explore Public Rooms")
    app.press_button("Create with this name")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + room)
    app.press_button("Open Matrix link")
    app.see("GuestGarden", left=70, right=438)
    app.see("GardenTopic", left=70, right=438)
    app.see("without", left=70, right=438)
    app.press_button("Continue and join")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.button_bounds("Continue and join")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    members = api(f"rooms/{room}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    app.press_button("Cancel")
    app.press_button("Explore Public Rooms")
    print("PASS: the unjoined room preview showed its name, topic and public-history notice. Joining opened registration; cancellation preserved the link and guest session without joining.", flush=True)
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/!missing:chatrix.test")
    app.press_button("Open Matrix link")
    app.press_button("Retry room preview")
    app.press_button("Cancel")
    app.press_button("Explore Public Rooms")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    print("PASS: an unavailable room preview offered retry. Cancelling during retry returned to the directory with the guest session intact.", flush=True)
    app.press_button("Search public rooms")
    for action in ("Request to join", "GuestKnockGarden"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        app.button_bounds("Search public rooms")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    members = api(f"rooms/{knock_room}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    print("PASS: both guest request-to-join controls opened registration. Cancellation preserved the directory and guest session without publishing membership.", flush=True)
    app.press_button("GuestGarden")
    app.see("GuestMarigold")
    until("guest selected public room", lambda: app.selected() == room)
    app.button_bounds("Sign in to send messages")
    controls = json.loads(app.accessible_controls())
    assert "Send message" not in controls and "Attach a file" not in controls, controls
    for action, continuation in (("Sign in to send messages", "Continue to sign in"),
                                 ("Create account to chat", "Continue to create an account")):
        app.press_button(action)
        app.button_bounds(continuation)
        app.press_button("Cancel")
        app.see("GuestMarigold")
    print("PASS: the guest composer offered sign-in and registration instead of unavailable sending controls; both cancellations restored the timeline.", flush=True)
    assert "Guest access not allowed" not in " ".join(row["text"] for row in app.words())
    app.run("import", "-window", app.window, str(artifacts / "guest-history.png"))
    message = app.see("GuestMarigold", left=330)
    app.xdo("mousemove", "--window", app.window, int(message["left"]) + 20,
            int(message["top"]) + int(message["height"]) // 2, "click", 3)
    for action in ("Reply", "Thread", "React", "Forward", "Report"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        app.button_bounds("Copy link")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Copy link")
    until("guest message permalink copied", lambda: root in app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
    app.click("GuestPrimrose", left=330)
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.see("GuestPrimrose")
    print("PASS: guest message actions opened registration without sending; cancellation kept the message menu and copying its permalink still worked.", flush=True)
    assert "Dismiss sections announcement" not in json.loads(app.accessible_controls())
    app.open_room_people()
    app.click("alice", left=app.member_text_x())
    for action in ("Message", "Verify identity", "Ignore user", "Room moderation"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        app.button_bounds("Close profile")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Close profile")
    app.press_button("Close")
    print("PASS: guest directory creation and account-only profile actions opened registration; cancellation kept the profile, room and session.", flush=True)
    threads = until("room threads button", lambda: next((name for name in json.loads(app.accessible_controls())
        if name == "Threads" or name.startswith("Threads: ")), None))
    app.press_button(threads)
    app.button_bounds("Sign in to view threads")
    assert "Attach a file to thread" not in json.loads(app.accessible_controls())
    for action, continuation in (("Sign in to view threads", "Continue to sign in"),
                                 ("Create account to view threads", "Continue to create an account")):
        app.press_button(action)
        app.button_bounds(continuation)
        app.press_button("Cancel")
        app.button_bounds("Sign in to view threads")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    app.run("import", "-window", app.window, str(artifacts / "guest-thread.png"))
    app.press_button("Close")
    assert "Guest access not allowed" not in " ".join(row["text"] for row in app.words())
    print("PASS: the guest Threads panel offered authentication without a forbidden thread-list request. Both cancellations retained the room and guest session.", flush=True)
    print("PASS: a guest found a public room through the directory and read its history.", flush=True)
    app.button_bounds("Quick settings")
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    app.button_bounds("End guest session")
    app.run("import", "-window", app.window, str(artifacts / "guest-session.png"))
    stop(app.app)
    app.start()
    app.button_bounds("Quick settings")
    app.see("GuestMarigold")
    assert app.selected() == room
    assert "Guest access not allowed" not in " ".join(row["text"] for row in app.words())
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    restored = json.loads(session_file.read_text())
    assert restored["session"] == original["session"]
    app.press_button("Back to chat")
    app.press_button("Account menu")
    controls = json.loads(app.accessible_controls())
    assert "Sign in" in controls and "Create account" in controls, controls
    assert not any(name in controls for name in ("Link new device", "Security & Privacy", "My profile")), controls
    app.run("import", "-window", app.window, str(artifacts / "guest-menu.png"))
    app.press_button("Sign in")
    app.button_bounds("Continue to sign in")
    app.press_button("Cancel")
    app.see("GuestMarigold")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Account menu")
    app.press_button("Sign in")
    app.press_button("Continue to sign in")
    app.button_bounds("Sign in")
    assert not session_file.exists()
    print("PASS: the guest account menu offered authentication instead of device and security actions. Cancel retained the guest and room; Continue ended the guest session.", flush=True)
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    app.press_button("Account menu")
    app.press_button("Create account")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    assert json.loads(session_file.read_text())["guest"] is True
    app.press_button("Account menu")
    app.press_button("Create account")
    app.press_button("Continue to create an account")
    app.button_bounds("Back to sign in")
    assert not session_file.exists()
    app.press_button("Back to sign in")
    app.button_bounds("Sign in")
    print("PASS: Create account retained the guest on cancellation and opened registration after confirmation.", flush=True)
    stop(app.app)
    (app.config / "config.json").write_text(json.dumps({"disable_guests": True}))
    app.start()
    app.button_bounds("Sign in")
    assert "Continue as guest" not in json.loads(app.accessible_controls())
    print("PASS: deployment disable_guests removes guest entry after restart.", flush=True)
    app.sign_in("alice")
    assert app.session()["guest"] is False
    assert app.session()["session"]["user_id"] == "@alice:chatrix.test"
    app.button_bounds("Send message")
    app.button_bounds("Attach a file")
    print("PASS: ordinary sign-in after the guest flow stored Alice's authenticated session.", flush=True)

import json
import os
from pathlib import Path
from urllib.request import Request, urlopen


def run(app, server, until, stop):
    def api(path, data, token=None, method="POST"):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             data=json.dumps(data).encode(), headers=headers, method=method)) as response:
            return json.load(response)
    owner = api("login", {"type": "m.login.password", "identifier": {
        "type": "m.id.user", "user": "alice"}, "password": "chatrix-test-password"})["access_token"]
    room = api("createRoom", {"name": "GuestGarden", "preset": "public_chat", "visibility": "public",
        "initial_state": [
            {"type": "m.room.guest_access", "state_key": "", "content": {"guest_access": "can_join"}},
            {"type": "m.room.history_visibility", "state_key": "", "content": {"history_visibility": "world_readable"}},
        ]}, owner)["room_id"]
    api(f"rooms/{room}/send/m.room.message/guest-history",
        {"msgtype": "m.text", "body": "GuestMarigold"}, owner, "PUT")
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    session_file = app.data / "session.json"
    until("saved guest session", session_file.exists)
    original = json.loads(session_file.read_text())
    assert original["guest"] is True
    app.press_button("Account menu")
    app.press_button("Welcome home")
    app.press_button("Explore Public Rooms")
    app.press_button("Search public rooms")
    app.press_button("GuestGarden")
    app.see("GuestMarigold")
    until("guest selected public room", lambda: app.selected() == room)
    print("PASS: a guest found a public room through the directory and read its history.", flush=True)
    app.button_bounds("Quick settings")
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    app.button_bounds("End guest session")
    artifacts = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    app.run("import", "-window", app.window, str(artifacts / "guest-session.png"))
    stop(app.app)
    app.start()
    app.button_bounds("Quick settings")
    app.see("GuestMarigold")
    assert app.selected() == room
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    restored = json.loads(session_file.read_text())
    assert restored["session"] == original["session"]
    app.press_button("End guest session")
    app.button_bounds("Sign in")
    assert not session_file.exists()
    print("PASS: guest entry saved a session, restored it after restart and ended it through the account screen.", flush=True)
    stop(app.app)
    (app.config / "config.json").write_text(json.dumps({"disable_guests": True}))
    app.start()
    app.button_bounds("Sign in")
    assert "Continue as guest" not in json.loads(app.accessible_controls())
    print("PASS: deployment disable_guests removes guest entry after restart.", flush=True)

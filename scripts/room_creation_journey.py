import json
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

    app.click("Manage", left=70, right=438)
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
    app.click("All", right=70)
    app.click("Encrypted", left=70, right=438)
    until("returned to workshop", lambda: app.selected() == workshop)
    print(f"PASS: Home created a private group and a direct invitation with encryption {'required' if forced_private else 'disabled'}. The directory created an unencrypted public room under the same discovery policy.", flush=True)

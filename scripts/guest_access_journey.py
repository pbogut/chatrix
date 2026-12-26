"""Check access in the existing Lab space and its encrypted child, Marigold."""
import json
import os
import subprocess
from urllib.error import HTTPError
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

from session_record_journey import account_data
from sidebar_journey import checkbox


PREVIEW = "Preview space"
GUESTS = "Enable guest access"
HISTORY = "m.room.history_visibility"
ACCESS = "m.room.guest_access"
RULES = "m.room.join_rules"
POWERS = "m.room.power_levels"


def run(alice, bob, server, room, lab, until):
    owner = alice.session()["session"]
    peer = bob.session()["session"]

    def api(path, body=None, user=owner, method=None):
        headers = {"Content-Type": "application/json"}
        if user:
            headers["Authorization"] = "Bearer " + user["access_token"]
        data = None if body is None else json.dumps(body).encode()
        with urlopen(Request(server + "/_matrix/client/v3/" + path, data, headers, method=method), timeout=10) as response:
            return json.load(response)

    guest = api("register?kind=guest", {}, None)

    def denied(path, body=None):
        try:
            api(path, body, guest)
        except HTTPError as error:
            assert error.code == 403, (path, error.code)
        else:
            raise AssertionError("Synapse allowed a guest to access " + path)

    def rooms(rid):
        return "rooms/" + quote(rid, safe="")

    def state(rid):
        return {(e["type"], e["state_key"]): e for e in api(rooms(rid) + "/state")}

    def put(rid, key, content):
        return api(rooms(rid) + "/state/" + key, content, method="PUT")["event_id"]

    def policies():
        return {(rid, kind): e["event_id"] for rid in (room, lab)
                for (kind, key), e in state(rid).items() if not key and kind in (HISTORY, ACCESS, RULES)}

    def writes():
        # Synapse may deduplicate identical state even if the client issued a PUT.
        log = subprocess.check_output(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                                      text=True, stderr=subprocess.STDOUT)
        requests = [unquote(line) for line in log.splitlines() if 'Processed request:' in line and '"PUT ' in line]
        return {key: sum("/state/" + key in line for line in requests) for key in (HISTORY, ACCESS, RULES)}

    def toggle(rid, name, on, key, expected):
        before = policies()
        if on:
            x, y, width, height = alice.checkbox_bounds(name)
            assert 0 < y < y + height <= 740, (name, y, height)
            alice.xdo("mousemove", "--window", alice.window, x + width // 2, y + height // 2, "click", 1)
        else:
            alice.press_checkbox(name)
        checkbox(alice, until, name, on)
        assert api(rooms(rid) + "/state/" + key) == expected
        after = policies()
        assert {k for k in before if before[k] != after[k]} == {(rid, key)}

    def collapsed():
        alice.button_bounds("Show advanced")
        assert not alice.accessible_controls("--checked", GUESTS).strip()

    def open_room(device):
        device.press_button("Open room settings")
        device.press_button("Security & Privacy")
        until("joined history displayed as invited", lambda:
              "✓ Members since invited" in json.loads(device.accessible_controls("--status")))
        assert not device.accessible_controls("--checked", PREVIEW).strip()

    def permissions(rid):
        original = api(rooms(rid) + "/state/" + POWERS)
        events = {**original["events"], HISTORY: 0, ACCESS: 0, "m.room.topic": 0}
        put(rid, POWERS, {**original, "events": events})
        if rid == lab:
            bob.click("Lab", right=70)
            bob.space_menu("Space settings")
            bob.press_button("Security & Privacy")
        else:
            open_room(bob)
        bob.press_button("Show advanced")
        checkbox(bob, until, GUESTS, False)
        put(rid, POWERS, {**original, "events": {**events, ACCESS: 50}})
        checkbox(bob, until, GUESTS, False, enabled=False)
        assert not bob.accessible_controls("--press-checkbox", GUESTS).strip()
        if rid == lab:
            checkbox(bob, until, PREVIEW, True)
        else:
            bob.button_bounds("All members")
        put(rid, POWERS, original)
        if rid == lab:
            checkbox(bob, until, PREVIEW, True, enabled=False)
            assert not bob.accessible_controls("--press-checkbox", PREVIEW).strip()
        else:
            until("room history locked", lambda: "All members" not in json.loads(bob.accessible_controls()))
        checkbox(bob, until, GUESTS, False, enabled=False)

    def admission(rid):
        collapsed()
        before = policies()
        alice.press_button("Show advanced")
        checkbox(alice, until, GUESTS, False)
        alice.press_button("Hide advanced")
        collapsed()
        permissions(rid)
        assert policies() == before
        alice.press_button("Show advanced")
        toggle(rid, GUESTS, True, ACCESS, {"guest_access": "can_join"})
        checkbox(bob, until, GUESTS, True, enabled=False)
        screen = "space-access" if rid == lab else "joined-history"
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/{screen}.png")
        assert api(rooms(rid) + "/state/" + ACCESS, user=peer)["guest_access"] == "can_join"
        join = "join/" + quote(rid, safe="")
        assert api(join, {}, guest)["room_id"] == rid
        member = "m.room.member", guest["user_id"]
        joined = state(rid)[member]
        assert joined["content"]["membership"] == "join" and joined["content"]["kind"] == "guest"
        if rid == room:
            history = api(rooms(room) + "/messages?dir=b&limit=30", user=guest)["chunk"]
            visible = {e["event_id"] for e in history}
            assert joined["event_id"] in visible and policies()[room, ACCESS] not in visible
        api(rooms(rid) + "/leave", {}, guest)
        toggle(rid, GUESTS, False, ACCESS, {"guest_access": "forbidden"})
        checkbox(bob, until, GUESTS, False, enabled=False)
        denied(join, {})
        assert state(rid)[member]["content"]["membership"] == "leave"
        print(f"PASS: in {'Lab' if rid == lab else 'Marigold'}, Bob lost guest and history edits separately. Synapse admitted the guest, then returned 403 after leave and disable.", flush=True)

    settings = "im.vector.web.settings"
    private = {}
    for rid in (None, room, lab):
        data = account_data(server, owner, settings, room=rid)
        data["com.example.private"] = {"keep": rid or "account"}
        account_data(server, owner, settings, data, room=rid)
        private[rid] = data
    selection = alice.data / alice.session()["store"] / "selection.json"
    selected = json.loads(selection.read_text())
    assert selected["room"] == room and selected["space"] == lab
    history_id = put(room, HISTORY, {"history_visibility": "joined"})
    for rid in (room, lab):
        put(rid, ACCESS, {"guest_access": "forbidden"})

    # Bob has knocked but has not joined. Open a fresh preview for each policy.
    collapsed()
    initial = writes()
    checkbox(alice, until, PREVIEW, False)
    bob.press_button("Back to chat")
    bob.type_message("PreviewDraft")
    child = rooms(lab) + "/state/m.space.child/" + quote(room, safe="")
    for on in (True, False):
        toggle(lab, PREVIEW, on, HISTORY, {"history_visibility": "world_readable" if on else "shared"})
        if on:
            assert api(child, user=guest) == {"via": ["chatrix.test"]}
            api(rooms(lab) + "/send/m.room.message/preview", {"msgtype": "m.text", "body": "LabOrchid"}, method="PUT")
        else:
            denied(child)
            denied(rooms(lab) + "/messages?dir=b")
        bob.open_directory()
        bob.click("Name", left=70, right=438)
        bob.xdo("type", "https://matrix.to/#/" + lab + "?via=chatrix.test")
        bob.press_button("Open Matrix link")
        bob.see("LabOrchid" if on else "unavailable", left=440)
        if not on:
            assert not any(w["text"] == "LabOrchid" for w in bob.words())
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/space-preview-{on}.png")
        bob.press_button("Close room preview")
        bob.see("PreviewDraft", left=440)
        members = state(lab)
        assert members["m.room.member", peer["user_id"]]["content"]["membership"] == "knock"
        assert ("m.room.member", guest["user_id"]) not in members
    print("PASS: Bob read LabOrchid before joining Lab. Disabling Preview space blocked the next preview and Synapse denied the guest both history and the child link. Bob kept PreviewDraft.", flush=True)

    toggle(lab, PREVIEW, True, HISTORY, {"history_visibility": "world_readable"})
    api("join/" + quote(lab, safe=""), {}, peer)
    admission(lab)
    toggle(lab, GUESTS, True, ACCESS, {"guest_access": "can_join"})
    bob.press_button("Back to chat")
    bob.see("PreviewDraft", left=440)
    bob.click("Home", right=70)
    alice.press_button("Back to chat")
    alice.see("Unsaved", left=440)
    open_room(alice)
    assert "Show advanced" not in json.loads(alice.accessible_controls())
    alice.press_button("Anyone can join")
    alice.press_button("Make public")
    admission(room)

    saved = policies()
    assert saved[room, HISTORY] == history_id
    alice.press_button("Back to chat")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Unsaved", left=440)
    assert json.loads(selection.read_text()) == selected
    open_room(alice)
    collapsed()
    alice.press_button("Show advanced")
    checkbox(alice, until, GUESTS, False)
    assert policies() == saved
    alice.press_button("Invitation only")
    until("private child", lambda: "Who can join · invite" in json.loads(alice.accessible_controls("--status")))
    assert not alice.accessible_controls("--checked", GUESTS).strip()
    alice.press_button("Back to chat")
    alice.space_menu("Space settings")
    alice.press_button("Security & Privacy")
    collapsed()
    checkbox(alice, until, PREVIEW, True)
    alice.press_button("Show advanced")
    checkbox(alice, until, GUESTS, True)
    final = policies()
    assert {k for k in saved if saved[k] != final[k]} == {(room, RULES)}
    for rid, data in private.items():
        assert account_data(server, owner, settings, room=rid) == data
    counts = {key: n - initial[key] for key, n in writes().items()}
    assert counts == {HISTORY: 3, ACCESS: 5, RULES: 2}, counts
    print("PASS: restart kept joined, the Lab and Marigold selection, Unsaved and three private settings records. Only the explicit preview, guest and join choices sent PUTs:", counts, flush=True)

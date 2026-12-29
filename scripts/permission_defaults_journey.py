"""Compare power-level changes in three live windows on the same homeserver."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import runpy
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


MESSAGES = "Send messages"
SETTINGS = "Change settings"
PERMISSIONS = "Change permissions"
FLOWER = "org.example.flower"
CUSTOM = f"Send {FLOWER} events"
TOPIC = "Change topic"
BOB = mxid("bob")
OUTPUT = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])


def row(label, level, inherited=False):
    role = {0: "Member", 50: "Moderator", 100: "Administrator"}.get(level, "Custom")
    return f"{label} · {role} {level}" + (" (inherited)" if inherited else "")


def buttons(app):
    return json.loads(app.accessible_controls())


class DelayedSync:
    """Release one sync, then block the next until the assertions finish."""

    def __init__(self):
        self.marker = None

    def intercept(self, response=None):
        if self.marker is None:
            return
        if self.ready.is_set():
            self.next.set()
            assert self.resume.wait(45)
        # Bob pauses before forwarding a request. Alice pauses after Synapse
        # has already answered with the marker, before any later edits.
        elif response is None or any(
                event["type"] == "org.example.marker" and event["content"] == self.marker
                for room in response.get("rooms", {}).get("join", {}).values()
                for event in room.get("timeline", {}).get("events", [])):
            self.ready.set()
            assert self.release.wait(45)

    @contextmanager
    def hold(self, server, owner, lab, tag):
        def deliver():
            self.release.set()
            assert self.next.wait(10), "missing held sync"

        self.ready, self.release, self.next, self.resume = (Event() for _ in range(4))
        self.marker = {"tag": tag}
        try:
            matrix(server, owner, state(lab) + "org.example.marker", self.marker)
            assert self.ready.wait(10), "missing sync for space revision"
            yield deliver
        finally:
            self.marker = None
            self.release.set()
            self.resume.set()


def open_roles(app, space):
    if space:
        app.press_button("Lab")
        app.space_menu("Space settings")
    else:
        if "Open room settings" not in buttons(app):
            app.press_button("Room info")
        app.press_button("Open room settings")
    app.press_button("Roles & Permissions")
    app.button_bounds("Permission levels")


def review(app, label, old, new, inherited=False):
    app.press_button(row(label, old, inherited))
    if new in (0, 50, 100):
        app.press_button({0: "Member", 50: "Moderator", 100: "Administrator"}[new])
    else:
        app.check_focused_text(str(old))
        app.xdo("type", str(new))
        app.press_button("Use custom level")
    app.button_bounds("Confirm change")


def check_encryption(bob, server, owner, member, room, until, sync, writes, reads):
    """Keep the power event unchanged while another session enables encryption."""
    path = state(room) + POWER
    encryption = state(room) + "m.room.encryption"
    levels = matrix(server, owner, path)
    levels["users"][BOB] = 50
    levels["events"].update({POWER: 50, "m.room.message": 0})
    levels["events"].pop("m.room.encrypted", None)
    levels["events_default"] = 0
    saved = matrix(server, owner, path, levels)
    open_roles(bob, False)
    bob.press_button("Permission levels")
    bob.button_bounds(row("Send m.room.message events", 0))
    enable = row("Enable encryption", levels["events"]["m.room.encryption"])

    def texts():
        return json.loads(bob.accessible_controls("--text"))

    def composer_review(encrypted):
        review(bob, MESSAGES, 0, 50)
        includes = next(s for s in texts() if s.startswith("Includes:"))
        assert "m.room.message" not in includes and ("m.room.encrypted" in includes) == encrypted, includes

    before = len(writes)

    def rejected(error, event):
        bob.press_button("Confirm change")
        until(error, lambda: any(error in s for s in texts()) or len(writes) > before)
        assert len(writes) == before and "Confirm change" not in buttons(bob)
        assert matrix(server, member, path + "?format=event")["event_id"] == event["event_id"]

    assert enable in texts()
    composer_review(False)
    sync.clear()
    try:
        content = {"algorithm": "m.megolm.v1.aes-sha2"}
        matrix(server, owner, encryption, content)
        assert matrix(server, member, encryption) == content
        rejected("review the permission again", saved)
        start = len(reads)
        bob.press_button("Refresh")
        until("encrypted permissions", lambda: enable not in texts())
        # The rejected edit already learned about encryption from Synapse
        # and persisted it for the SDK's next send.
        assert reads[start:] == [POWER]
        start = len(reads)
        bob.press_button("Member roles")
        bob.press_button("Permission levels")
        composer_review(True)
        assert len(reads) == start, "ordinary reads should use local state"
        revoked = matrix(server, owner, path, {**levels, "events": {**levels["events"], POWER: 100}})
        rejected("cannot set this permission", revoked)
        assert matrix(server, member, encryption) == content
        matrix(server, owner, path, levels)
        bob.press_button("Refresh")
        composer_review(True)
        bob.press_button("Confirm change")
        bob.button_bounds(row(MESSAGES, 50))
        expected = {**levels, "events_default": 50}
        assert writes[before:] == [expected] and matrix(server, member, path) == expected
    finally:
        sync.set()
    bob.press_button("Back to chat")
    matrix(server, owner, path, {**expected, "users": {**levels["users"], BOB: 0}})
    until("encrypted composer blocked", lambda: "You do not have permission to post to this room" in texts())
    assert "Send message" not in buttons(bob)
    print("PASS: Held sync: encryption and revocation each blocked a stale review without a PUT. "
          "Refresh showed the encrypted composer. A new review saved only events_default.", flush=True)


def open_element_roles(page, room, space):
    if space:
        page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
        page.get_by_role("menuitem", name="Settings", exact=True).click()
    else:
        page.evaluate("id => location.hash = '/room/' + id", room)
        page.wait_for_function("() => document.querySelector('.mx_RoomHeader')?.innerText.includes('Garden')")
        page.get_by_role("button", name="Open room settings").click()
    page.get_by_role("tab", name="Roles & Permissions").click()
    expect(page.get_by_role("combobox", name=SETTINGS, exact=True)).to_be_visible()


def pair(page, app, name):
    element = OUTPUT / f"element-{name}.png"
    chatrix = OUTPUT / f"chatrix-{name}.png"
    page.screenshot(path=str(element), animations="disabled")
    app.xdo("mousemove", "--window", app.window, 560, 550, "click", "--repeat", 12, 5)
    app.run("import", "-window", app.window, str(chatrix))
    app.run("convert", str(element), str(chatrix), "+append", str(OUTPUT / f"pair-{name}.png"))


def check_writes(server, member, target, space, tag, *, topic, custom, message=True):
    """Use fresh transaction IDs. Verify accepted events and the saved state after each denial."""
    room = "rooms/" + quote(target, safe="")

    def write(event, content, allowed, state_event=True):
        path = room + ("/state/" + event if state_event else f"/send/{event}/{tag}-{event}")
        if state_event and not allowed:
            old = matrix(server, member, path + "?format=event")
        try:
            result = matrix(server, member, path, content)
        except HTTPError as error:
            assert not allowed and error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN", event
            if state_event:
                assert matrix(server, member, path + "?format=event")["event_id"] == old["event_id"]
            return
        assert allowed, (tag, event)
        saved = matrix(server, member, room + "/event/" + quote(result["event_id"], safe=""))
        assert saved["type"] == event and saved["sender"] == BOB and saved["content"] == content
        return result["event_id"]

    write("m.room.topic", {"topic": tag}, topic)
    write("m.room.avatar", {"org.example.tag": tag}, True)
    write(FLOWER, {"tag": tag}, custom)
    if not space:
        message_id = write("m.room.message", {"msgtype": "m.text", "body": tag}, message, False)
        write(FLOWER, {"tag": tag}, custom, False)
        if not message_id:
            message_id = matrix(server, member, state(target) + "m.room.avatar?format=event")["event_id"]
        write("m.reaction", {"m.relates_to": {
            "rel_type": "m.annotation", "key": tag, "event_id": message_id}}, True, False)


def run(alice, bob, server, root, until):
    sync, release = Event(), Event()
    reading, resume_read = Event(), Event()
    resume_read.set()
    sync.set()
    release.set()
    writes, reads = [], []
    alice_sync, bob_poll = DelayedSync(), DelayedSync()

    def intercept(path, body):
        if path.endswith("/sync"):
            bob_poll.intercept()
        if not body and path.rstrip("/").endswith(("/state/" + POWER, "/state/m.room.encryption")):
            reads.append(path.rstrip("/").split("/")[-1])
            if reads[-1] == POWER and not resume_read.is_set():
                reading.set()
                assert resume_read.wait(45)
                return 403, {"errcode": "M_FORBIDDEN", "error": "Old permission list"}
        if body and path.rstrip("/").endswith("/state/" + POWER):
            writes.append(json.loads(body))
            assert release.wait(45)

    def delay_sync(_):
        assert sync.wait(45)

    alice.login(server=matrix_proxy(server, alice.cleanup, lambda *_: None, edit_sync=alice_sync.intercept))
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    bob.cleanup.callback(sync.set)
    bob.cleanup.callback(release.set)
    bob.cleanup.callback(resume_read.set)
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11"}, owner)["room_id"]
    for target in (room, lab):
        rid = quote(target, safe="")
        post(server, "rooms/" + rid + "/invite", {"user_id": BOB}, owner)
        post(server, "join/" + rid, {}, member)
        path = state(target) + POWER
        levels = matrix(server, owner, path)
        levels["users"].update({mxid("ivy"): 25, mxid("elm"): -1})
        levels.update({"events_default": 0, "state_default": 0, "org.example.keep": {"tags": ["lime"]}})
        levels["events"].update({POWER: 50, "m.room.avatar": 0, "m.reaction": 0, FLOWER: 0})
        for key in ("m.room.topic", "m.room.message", "m.room.redaction"):
            levels["events"].pop(key, None)
        matrix(server, owner, path, levels)
    for app in (alice, bob):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Garden")
        app.press_button("Open Garden")
        app.button_bounds("Room info: Garden")

    def hold(app, tag):
        return (alice_sync if app is alice else bob_poll).hold(server, owner, lab, tag)

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        for kind, target in (("room", room), ("space", lab)):
            exercise(page, kind, target, alice, bob, server, until, sync, release, writes, hold)

    def after_restart(page):
        for space, target in ((False, room), (True, lab)):
            open_element_roles(page, target, space)
            open_roles(bob, space)
            assert "Add privileged members" not in buttons(bob)
            bob.press_button("Permission levels")
            expect(page.get_by_role("combobox", name=PERMISSIONS, exact=True)).to_be_disabled()
            custom = 25 if space else 37
            expect(page.get_by_role("spinbutton", name=CUSTOM, exact=True)).to_have_value(str(custom))
            for label, value in ((PERMISSIONS, 100), (SETTINGS, 50), ("Change description" if space else TOPIC, 0)):
                expect(page.get_by_role("combobox", name=label, exact=True)).to_have_value(str(value))
            expected = {row(PERMISSIONS, 100), row(CUSTOM, custom), row(SETTINGS, 50), row(TOPIC, 0)}
            if not space:
                expect(page.get_by_role("combobox", name=MESSAGES, exact=True)).to_have_value("50")
                expected.add(row(MESSAGES, 50))
            until("saved read-only rows", lambda: expected <= set(json.loads(bob.accessible_controls("--status"))))
            assert expected.isdisjoint(buttons(bob))
            reading.clear()
            resume_read.clear()
            try:
                bob.press_button("Refresh")
                assert reading.wait(10)
                bob.press_button("General")
                bob.button_bounds("Back to settings")
                bob.press_button("Roles & Permissions")
                until("Roles reopened", lambda: any(t == "Roles & Permissions" and active
                      for t, active, *_ in json.loads(bob.accessible_controls("--tabs"))))
            finally:
                resume_read.set()
            bob.button_bounds("Permission levels")
            assert "Member roles" not in buttons(bob)
            assert "M_FORBIDDEN" not in bob.accessible_controls("--status")
            check_writes(server, member, target, space, "Aster", topic=True, custom=False, message=False)
            page.get_by_role("button", name="Close dialog", exact=True).click()
            bob.press_button("Back to chat")
        print("PASS: Both devices restored the saved lists. Aster updated both topics but message and custom writes failed.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    try:
        device = capture(profile, OUTPUT, "--permission-defaults", on_room=compare)
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.button_bounds("Room info: Garden")
        assert bob.session()["session"]["device_id"] == member["device_id"]
        capture(profile, OUTPUT, "--permission-defaults", resume_device=device, on_room=after_restart)
        check_encryption(bob, server, owner, member, room, until, sync, writes, reads)
    except Exception:
        for app in (alice, bob):
            print(app.name, app.accessible_controls("--text"), flush=True)
            app.run("import", "-window", app.window, str(OUTPUT / f"{app.name}-failure.png"))
        raise


def exercise(page, kind, target, alice, bob, server, until, sync, release, writes, hold):
    space = kind == "space"
    path = state(target) + POWER
    member = bob.session()["session"]
    owner = alice.session()["session"]

    def status(text):
        until(text, lambda: any(text in s for s in json.loads(bob.accessible_controls("--status"))))

    def readonly(*expected):
        until(str(expected), lambda: set(expected) <= set(json.loads(bob.accessible_controls("--status"))))
        assert set(expected).isdisjoint(buttons(bob))

    def put(levels):
        result = matrix(server, owner, path, levels)
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                               arg=[target, result["event_id"]])

    def saved():
        return matrix(server, member, path)

    def change(label, key, old, new, inherited=False):
        before = saved()
        review(alice, label, old, new, inherited)
        assert saved() == before
        if key == "state_default":
            includes = [s for s in json.loads(alice.accessible_controls("--status")) if s.startswith("Includes:")]
            print("Topic on Synapse:", before["events"].get("m.room.topic", "inherited"), includes, flush=True)
        alice.press_button("Confirm change")
        alice.button_bounds(row(label, new))
        if key == "state_default":
            assert any(TOPIC in text for text in includes) == ("m.room.topic" not in before["events"])
        if key in before["events"] or inherited:
            before["events"][key] = new
        else:
            before[key] = new
        assert saved() == before

    def combo(label):
        return page.get_by_role("combobox", name=label, exact=True)

    def select(label, value):
        previous = saved()
        old_messages, old_state = previous["events_default"], previous["state_default"]
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
            if label == CUSTOM or value == 75:
                if value == 75:
                    combo(label).select_option(label="Custom level")
                field = page.get_by_role("spinbutton", name=label, exact=True)
                field.fill(str(value))
                field.press("Enter")
            else:
                combo(label).select_option(str(value))
        response = put.value
        assert response.ok, (response.status, response.json())
        alice.button_bounds(row(label, value))
        result = saved()
        assert result == response.request.post_data_json
        if label in (CUSTOM, PERMISSIONS):
            previous["events"][FLOWER if label == CUSTOM else POWER] = value
        else:
            previous["events_default" if label == MESSAGES else "state_default"] = value
        # Element populates some missing rows at their old levels during render.
        for key in result["events"].keys() - previous["events"].keys():
            previous["events"][key] = old_messages if key in ("m.room.redaction", "m.reaction") else old_state
        assert previous == result
        return result

    original = saved()
    check_writes(server, member, target, space, "Basil", topic=True, custom=True)
    open_element_roles(page, target, space)
    expect(combo(SETTINGS)).to_be_disabled()
    open_roles(alice, space)
    for who, level, preset in (("ivy", 25, "Member"), ("elm", -1, "Moderator")):
        alice.press_button(f"{who} · {mxid(who)} · Custom {level}")
        alice.press_button(preset)
        if 100 not in original["users"].values():
            alice.press_button("Continue")
        alice.press_button("Keep pending")
    alice.press_button("Permission levels")
    alice.button_bounds(row(TOPIC, 0, True))
    alice.button_bounds(row("Change picture", 0))
    if space:
        expect(combo(MESSAGES)).to_have_count(0)
        assert row(MESSAGES, 0) not in buttons(alice)
    else:
        bob.send("Birch")
        expect(page.locator(".mx_RoomView_body").get_by_text("Birch", exact=True).first).to_be_visible()
        bob.type_room_draft("Iris")
        bob.check_focused_text("Iris")
        change(MESSAGES, "events_default", 0, 50)
        expect(combo(MESSAGES)).to_have_value("50")
        expect(combo("Send reactions")).to_have_value("0")
        status("You do not have permission to post to this room")
        assert "Send message" not in buttons(bob)
        assert row("Send reactions", 0) in buttons(alice)
        assert row("Remove own messages", 50, True) in buttons(alice)
        limited = saved()
        put({**limited, "events": {**limited["events"], "m.room.message": 0}})
        alice.button_bounds(row("Send m.room.message events", 0))
        expect(combo("Send m.room.message events")).to_have_value("0")
        bob.press_button("Send message")
        expect(page.locator(".mx_RoomView_body").get_by_text("Iris", exact=True).first).to_be_visible()
        put(limited)
        status("You do not have permission to post to this room")
        expect(combo("Send m.room.message events")).to_have_count(0)
    change(SETTINGS, "state_default", 0, 50)
    expect(combo(SETTINGS)).to_have_value("50")
    expect(combo("Change description" if space else TOPIC)).to_have_value("50")
    check_writes(server, member, target, space, "Lilac", topic=False, custom=True, message=False)
    if space:
        bob.press_button("Lab")
        bob.space_menu("Space settings")
    else:
        bob.press_button("Room info")
        bob.press_button("Open room settings")
    status("Description: Basil" if space else "Room Topic: Basil")
    bob.press_button("Roles & Permissions")
    bob.button_bounds("Permission levels")
    assert "Add privileged members" not in buttons(bob)
    bob.press_button("Permission levels")
    change(CUSTOM, FLOWER, 0, 37)
    expect(page.get_by_role("spinbutton", name=CUSTOM, exact=True)).to_have_value("37")
    readonly(row(TOPIC, 50, True), row("Change picture", 0), row(CUSTOM, 37))
    check_writes(server, member, target, space, "Dahlia", topic=False, custom=False, message=False)
    combo(SETTINGS).scroll_into_view_if_needed()
    pair(page, bob, f"defaults-{kind}")
    print(f"PASS: Element followed Chatrix {kind} defaults and custom 37. Synapse enforced inheritance and explicit zero.", flush=True)
    restricted = saved()
    put({**restricted, "users": {**restricted["users"], BOB: 75}})
    expect(combo(SETTINGS)).to_be_enabled()
    bob.button_bounds(row(CUSTOM, 37))
    if not space:
        changed = select(MESSAGES, 0)
        assert changed["events"]["m.room.redaction"] == 50 and "m.room.message" not in changed["events"]
    changed = select(SETTINGS, 0)
    added = changed["events"].keys() - restricted["events"].keys()
    assert added == {"m.room.topic", "m.room.pinned_events", "m.room.redaction", "m.space.child",
                     "im.vector.modular.widgets", "org.matrix.msc3401.call", "org.matrix.msc3401.call.member"}, added
    print(f"Element {kind} added:", {k: changed["events"][k] for k in sorted(added)}, flush=True)
    assert changed["events"]["m.room.topic"] == 50
    alice.button_bounds(row(TOPIC, 50))
    changed = select(CUSTOM, 0)
    assert changed["events"][FLOWER] == 0 and changed["org.example.keep"] == original["org.example.keep"]
    changed = select(PERMISSIONS, 75)
    put({**changed, "users": {**changed["users"], BOB: 0}})
    expect(page.get_by_role("spinbutton", name=PERMISSIONS, exact=True)).to_be_disabled()
    readonly(row(SETTINGS, 0), row(TOPIC, 50), row(CUSTOM, 0), row(PERMISSIONS, 75))
    check_writes(server, member, target, space, "Clover", topic=False, custom=True)
    alice.press_button("Member roles")
    for who, value in (("ivy", 0), ("elm", 50)):
        alice.button_bounds(f"Review {mxid(who)} → {value}")
    alice.press_button("Permission levels")
    print(f"PASS: Chatrix followed Element's {kind} edits. Two unrelated member reviews survived.", flush=True)

    editor = {**original, "users": {**original["users"], BOB: 50}}
    put(editor)
    bob.button_bounds(row(TOPIC, 0, True))
    expect(combo(PERMISSIONS)).to_be_enabled()
    review(bob, TOPIC, 0, 50, True)
    equal = {**editor, "events": {**editor["events"], "m.room.topic": 0}}
    put(equal)
    bob.button_bounds(row(TOPIC, 0))
    assert "Confirm change" not in buttons(bob)
    put(editor)
    bob.button_bounds(row(TOPIC, 0, True))
    before = len(writes)

    def stale(newer, error):
        sync.clear()
        try:
            put(newer)
            bob.press_button("Confirm change")
            status(error)
            assert "Confirm change" not in buttons(bob)
            assert len(writes) == before and saved() == newer
            bob.press_button("Refresh")
        finally:
            sync.set()

    for label in (SETTINGS, TOPIC):
        review(bob, label, 0, 50, label == TOPIC)
        stale(equal, "review the permission again")
        bob.button_bounds(row(TOPIC, 0))
        put(editor)
        bob.button_bounds(row(TOPIC, 0, True))
    if not space:
        review(bob, MESSAGES, 0, 50)
        stale({**editor, "events": {**editor["events"], "m.room.message": 0}}, "review the permission again")
        bob.button_bounds(row("Send m.room.message events", 0))
        put(editor)
        until("removed explicit message rule", lambda: row("Send m.room.message events", 0) not in buttons(bob))
    review(bob, CUSTOM, 0, 37)
    stale({**editor, "events": {**editor["events"], FLOWER: 25}}, "review the permission again")
    bob.button_bounds(row(CUSTOM, 25))
    put(editor)
    bob.button_bounds(row(CUSTOM, 0))
    revoked = {**editor, "events": {**editor["events"], POWER: 100}}
    review(bob, CUSTOM, 0, 37)
    stale(revoked, "cannot set this permission")
    readonly(row(CUSTOM, 0), row(PERMISSIONS, 100))
    put(editor)
    bob.button_bounds(row(PERMISSIONS, 50))
    print(f"PASS: {kind} equal override closed review. Held sync: no PUT for stale defaults, topic, custom level or revoked grant.", flush=True)

    review(bob, CUSTOM, 0, 37)
    release.clear()
    sync.clear()
    try:
        bob.press_button("Confirm change")
        until("permission PUT", lambda: len(writes) > before)
        assert not json.loads(bob.accessible_controls("--tabs"))
        for label in ("Back to chat", "Back to General", "Cancel", "Confirm change"):
            assert bob.accessible_controls("--can-press", label).strip() == "false", label
        put(revoked)
        release.set()
        status("403 / M_FORBIDDEN")
        assert "Confirm change" not in buttons(bob) and saved() == revoked
        assert writes[before:] == [{**editor, "events": {**editor["events"], FLOWER: 37}}]
        bob.press_button("Refresh")
        readonly(row(PERMISSIONS, 100), row(CUSTOM, 0))
    finally:
        release.set()
        sync.set()
    change(PERMISSIONS, POWER, 100, 50)
    bob.button_bounds(row(PERMISSIONS, 50))
    review(bob, CUSTOM, 0, 37)
    newer = {**editor, "org.example.keep": {"tags": ["lime", "mint"]}}
    put(newer)
    bob.press_button("Confirm change")
    bob.button_bounds(row(CUSTOM, 37))
    assert saved() == {**newer, "events": {**newer["events"], FLOWER: 37}}
    print(f"PASS: {kind} 403 rolled back. Refresh saw revocation before sync. Retry kept the newer extension.", flush=True)

    alice.button_bounds(row(CUSTOM, 37))
    with hold(alice, kind + "-write") as deliver:
        change(TOPIC, "m.room.topic", 0, 0, True)
        deliver()
        change(SETTINGS, "state_default", 0, 50)
        alice.button_bounds(row(TOPIC, 0))
    bob.button_bounds(row(SETTINGS, 50))
    # A refresh without a PUT must also survive a stale cache read. Change
    # Bob's level so the member tab independently witnesses the same event.
    written = saved()
    refreshed = {**written, "users": {**written["users"], BOB: 51},
                 "events": {**written["events"], FLOWER: 25}}
    with hold(alice, kind + "-refresh") as deliver:
        put(refreshed)
        alice.press_button("Refresh")
        alice.button_bounds(row(CUSTOM, 25))
        deliver()
        alice.press_button("Member roles")
        alice.button_bounds(f"bob · {BOB} · Custom 51")
        for who, value in (("ivy", 0), ("elm", 50)):
            alice.button_bounds(f"Review {mxid(who)} → {value}")
        alice.press_button("Permission levels")
        alice.button_bounds(row(CUSTOM, 25))
        assert saved() == refreshed
        put(written)
    alice.button_bounds(row(CUSTOM, 37))
    print(f"PASS: {kind} consecutive edits and Refresh survived unrelated space revisions. Newer sync replaced them.", flush=True)
    # A poll that started before Refresh can already contain a newer
    # revocation. The next poll must not be needed to close this review.
    with hold(bob, kind + "-revoke") as deliver:
        if space:
            change(CUSTOM, FLOWER, 37, 25)
        else:
            change(MESSAGES, "events_default", 0, 50)
        bob.press_button("Member roles")
        bob.button_bounds("Permission levels")
        bob.press_button("Refresh")
        until("member refresh", lambda: bob.accessible_controls("--can-press", "Refresh").strip() == "true")
        bob.press_button("Permission levels")
        bob.button_bounds(row(CUSTOM, 25) if space else row(MESSAGES, 50))
        review(bob, SETTINGS, 50, 0)
        change(PERMISSIONS, POWER, 50, 100)
        deliver()
        readonly(row(PERMISSIONS, 100), row(SETTINGS, 50), row(TOPIC, 0))
        assert "Confirm change" not in buttons(bob)
    print(f"PASS: {kind} revocation on a poll started before Member roles Refresh closed Bob's review.", flush=True)
    expect(combo(SETTINGS)).to_be_disabled()
    expect(combo(PERMISSIONS)).to_have_value("100")
    assert "Confirm change" not in buttons(bob)
    combo(PERMISSIONS).scroll_into_view_if_needed()
    pair(page, bob, f"revoked-{kind}")
    bob.press_button("Member roles")
    bob.button_bounds("Permission levels")
    assert "Add privileged members" not in buttons(bob)
    bob.press_button("Permission levels")
    readonly(row(PERMISSIONS, 100))
    current = saved()
    try:
        matrix(server, member, path, {**current, "state_default": 0})
        raise AssertionError("former editor could still change power levels")
    except HTTPError as error:
        assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
    assert saved() == current
    put({**current, "users": original["users"]})
    check_writes(server, member, target, space, "Mint", topic=True, custom=False, message=False)
    bob.press_button("Back to General")
    bob.press_button("Roles & Permissions")
    bob.press_button("Permission levels")
    readonly(row(TOPIC, 0), row(CUSTOM, 25 if space else 37), row(PERMISSIONS, 100))
    alice.press_button("Member roles")
    alice.button_bounds(f"Review {mxid('ivy')} → 0")
    alice.press_button("Security & Privacy")
    alice.button_bounds("Back to General")
    alice.press_button("Roles & Permissions")
    alice.button_bounds("Permission levels")
    assert not any(label.startswith("Review @") for label in buttons(alice))
    print(f"PASS: {kind} 50 lost Change permissions at 100. Explicit topic 0 survived state_default 50.", flush=True)
    page.get_by_role("button", name="Close dialog", exact=True).click()
    for app in (alice, bob):
        app.press_button("Back to chat")

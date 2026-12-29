"""Compare pin and reaction permissions on two devices in the same room."""
import json
import runpy
from contextlib import contextmanager
from threading import Event
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from message_level_actions import chatrix_actions, element_actions
from permission_defaults_journey import (
    BOB, OUTPUT, buttons, open_element_roles, open_roles, pair, review, row,
)
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


PIN = "m.room.pinned_events"
REACT = "m.reaction"
LABEL = {PIN: "Pin messages", REACT: "Send reactions"}
ELEMENT = {PIN: "Manage pinned events", REACT: "Send reactions"}


def threshold(levels, key, value):
    return {**levels, "events": {**levels["events"], key: value}}


def power(levels, value):
    return {**levels, "users": {**levels["users"], BOB: value}}


def permissions(app):
    open_roles(app, False)
    app.press_button("Permission levels")
    app.button_bounds("Member roles")


def field(page, key, level):
    role = "combobox" if level in (0, 50, 100) else "spinbutton"
    control = page.get_by_role(role, name=ELEMENT[key], exact=True)
    expect(control).to_have_value(str(level))
    return control


def check(page, app, levels):
    for key, default in ((PIN, "state_default"), (REACT, "events_default")):
        value = levels["events"].get(key, levels[default])
        app.button_bounds(row(LABEL[key], value, key not in levels["events"]))
        expect(field(page, key, value)).to_be_enabled()


def capture_levels(page, app, levels, stage):
    app.click("Find", 26)
    for key, name, default in ((PIN, "pins", "state_default"), (REACT, "reactions", "events_default")):
        value = levels["events"].get(key, levels[default])
        app.xdo("type", key)
        app.button_bounds(row(LABEL[key], value, key not in levels["events"]))
        field(page, key, value).evaluate("el => el.scrollIntoView({block:'center'})")
        pair(page, app, f"{name}-{stage}")
        app.xdo("key", "ctrl+a", "BackSpace")
    check(page, app, levels)


def element_save(page, bob, saved, levels, key, value, *, demote=None):
    control = field(page, key, levels["events"][key])
    if demote:
        page.route(lambda url: "/state/" + POWER in url, demote, times=1)
    with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
        control.fill(str(value))
        control.press("Enter")
    response = put.value
    expected = threshold(levels, key, value)
    # Element 1.12.25 writes the other missing rows at their displayed defaults.
    for event in ("m.room.topic", "m.space.child", "im.vector.modular.widgets",
                  "org.matrix.msc3401.call", "org.matrix.msc3401.call.member"):
        expected["events"].setdefault(event, levels["state_default"])
    expected["events"].setdefault("m.room.redaction", levels["events_default"])
    assert response.request.post_data_json == expected, response.request.post_data_json
    if demote:
        assert response.status == 403 and response.json()["errcode"] == "M_FORBIDDEN"
        page.get_by_role("button", name="OK", exact=True).click()
        expect(field(page, key, levels["events"][key])).to_be_disabled()
        assert saved()["content"] == power(levels, 49)
        return
    assert response.ok, (response.status, response.json())
    result = saved()
    assert result["event_id"] == response.json()["event_id"] and result["sender"] == BOB
    assert result["content"] == expected
    check(page, bob, expected)
    return expected


class MemberProxy:
    def __init__(self, server, cleanup):
        self.sync, self.release = Event(), Event()
        self.reading = Event()
        self.hold_read = None
        self.sync.set()
        self.release.set()
        self.writes = []
        self.actions = []
        self.url = matrix_proxy(server, cleanup, self.intercept, edit_sync=self.delay_sync)
        cleanup.callback(self.sync.set)
        cleanup.callback(self.release.set)

    def intercept(self, path, body):
        if not body and self.hold_read and path.rstrip("/").endswith("/state/" + self.hold_read):
            self.reading.set()
            assert self.release.wait(45)
        if body and path.rstrip("/").endswith("/state/" + POWER):
            self.writes.append(json.loads(body))
            assert self.release.wait(45)
        if body and (path.rstrip("/").endswith("/state/" + PIN) or "/send/m.reaction/" in path):
            self.actions.append(json.loads(body))

    def delay_sync(self, _):
        assert self.sync.wait(45)

    @contextmanager
    def hold_get(self, key):
        self.reading.clear()
        self.release.clear()
        self.hold_read = key
        try:
            yield
        finally:
            self.hold_read = None
            self.release.set()


def run(alice, bob, server, root, until):
    alice.login()
    proxy = MemberProxy(server, bob.cleanup)
    bob.login(server=proxy.url)
    sync, release, writes = proxy.sync, proxy.release, proxy.writes
    owner, member = (app.session()["session"] for app in (alice, bob))
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11", "invite": [BOB]}, owner)["room_id"]
    post(server, "join/" + quote(room, safe=""), {}, member)
    path = state(room) + POWER

    def saved():
        return matrix(server, owner, path + "?format=event")

    def put(levels):
        return matrix(server, owner, path, levels)["event_id"]

    def rejected(page, levels, key, new):
        old = levels["events"][key]
        for in_flight in (False, True):
            review(bob, LABEL[key], old, new)
            sync.clear()
            try:
                if in_flight:
                    release.clear()
                    bob.press_button("Confirm change")
                    until("held Chatrix PUT", lambda: writes)
                revoked = put(power(levels, 49))
                expect(field(page, key, old)).to_be_disabled()
                if in_flight:
                    release.set()
                    error = "403 / M_FORBIDDEN"
                else:
                    bob.press_button("Confirm change")
                    error = "review the permission again"
                until(error, lambda: error in bob.accessible_controls("--status"))
                assert writes == ([threshold(levels, key, new)] if in_flight else [])
                assert "Confirm change" not in buttons(bob) and saved()["event_id"] == revoked
                bob.press_button("Refresh")
                label = row(LABEL[key], old)
                until("read-only " + label, lambda: label in json.loads(bob.accessible_controls("--status")))
                assert label not in buttons(bob)
            finally:
                release.set()
                sync.set()
            put(levels)
            check(page, bob, levels)
            assert "Confirm change" not in buttons(bob)

    initial = power(saved()["content"], 50)
    for key in LABEL:
        initial["events"].pop(key, None)
    initial["events"].update({POWER: 50, "org.example.flower": 42})
    initial.update(state_default=50, events_default=0)
    initial["org.example.keep"] = {"tags": ["lime"]}
    put(initial)
    for app in (alice, bob):
        assert app.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Garden")
        app.press_button("Open Garden")
        app.button_bounds("Room info: Garden")

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        open_element_roles(page, room, False)
        permissions(bob)
        check(page, bob, initial)
        current = {**initial, "state_default": 17}
        put(current)
        check(page, bob, current)
        current["events_default"] = 13
        first = put(current)
        check(page, bob, current)
        capture_levels(page, bob, current, "inherited")
        for key, old in ((PIN, 17), (REACT, 13)):
            review(bob, LABEL[key], old, 0, inherited=True)
            bob.press_button("Cancel")
            bob.press_button("Back to permissions")
            check(page, bob, current)
        assert not writes and saved()["event_id"] == first
        print(f"PASS: Element Desktop {version} and Chatrix followed 50/0, 17/0 and 17/13. "
              "Cancel kept both inherited.", flush=True)
        for key, old, new in ((PIN, 17, 19), (REACT, 13, 15)):
            review(bob, LABEL[key], old, new, inherited=True)
            bob.press_button("Confirm change")
            current = threshold(current, key, new)
            check(page, bob, current)
            assert writes.pop() == saved()["content"] == current and not writes
        current.update(state_default=50, events_default=0)
        put(current)
        bob.press_button("Back to chat")
        page.get_by_role("button", name="Close dialog", exact=True).click()
        open_element_roles(page, room, False)
        permissions(bob)
        check(page, bob, current)
        print("PASS: Chatrix wrote only the selected key. Both reopened at explicit 19/15 "
              "after the defaults returned to 50/0.", flush=True)

        def demote(route):
            assert route.request.method == "PUT"
            put(power(current, 49))
            route.continue_()

        for key, new in ((PIN, 37), (REACT, 35)):
            element_save(page, bob, saved, current, key, new, demote=demote)
            put(current)
            check(page, bob, current)
            previous = current
            current = element_save(page, bob, saved, current, key, new)
            print(f"PASS: Element rolled back {key} after 403. Retry saved {new}. Added defaults:",
                  sorted(current["events"].keys() - previous["events"].keys()), flush=True)
        for key, new in ((PIN, 39), (REACT, 38)):
            rejected(page, current, key, new)
            review(bob, LABEL[key], current["events"][key], new)
            current["org.example.keep"]["tags"].append(key)
            put(current)
            bob.press_button("Confirm change")
            current = threshold(current, key, new)
            check(page, bob, current)
            result = saved()
            assert result["sender"] == BOB and result["content"] == current
            assert len(writes) == 2 and writes[-1] == current
            writes.clear()
            print(f"PASS: Stale {key} review sent no PUT. In-flight save returned 403. "
                  f"Retry saved {new} once and kept the newer extension.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--message-levels", on_room=compare)
    final = saved()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def restored(page):
        open_element_roles(page, room, False)
        permissions(bob)
        current = final["content"]
        check(page, bob, current)
        capture_levels(page, bob, current, "restart")
        assert not writes and saved()["event_id"] == final["event_id"]
        print("PASS: Both devices restored explicit 39/38 without rewriting the event.", flush=True)
        for key, value in ((PIN, 50), (REACT, 0)):
            current = element_save(page, bob, saved, current, key, value)
        # Neither editor deletes keys. Remove one at a time as the owner.
        for key, default, value in ((PIN, "state_default", 17), (REACT, "events_default", 13)):
            del current["events"][key]
            put(current)
            check(page, bob, current)
            current[default] = value
            put(current)
            check(page, bob, current)
        assert saved()["content"] == current
        print("PASS: Element saved explicit 50/0. Owner removal restored independent inheritance "
              "at 17/13 in both editors.", flush=True)
        page.get_by_role("button", name="Close dialog", exact=True).click()
        bob.press_button("Back to chat")
        return element_actions(page, server, owner, room, current)

    other = capture(profile, OUTPUT, "--message-levels", resume_device=device, on_room=restored)
    permissions(alice)
    chatrix_actions(alice, bob, server, room, other, proxy, until)

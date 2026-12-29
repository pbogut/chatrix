"""Compare Publish addresses on Bob's Chatrix and Element devices."""
import json
import runpy
from threading import Event
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from invite_level_actions import start_drafts
from permission_defaults_journey import (
    BOB, OUTPUT, SETTINGS, buttons, open_element_roles, open_roles, pair, review, row,
)
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


LABEL = "Publish addresses"
ALIAS = "m.room.canonical_alias"
JOIN = "m.room.join_rules"


class AddressProxy:
    def __init__(self, server, cleanup):
        self.sync, self.release = Event(), Event()
        self.writes = []
        self.sync.set()
        self.release.set()
        self.url = matrix_proxy(server, cleanup, self.intercept, edit_sync=self.delay_sync)
        cleanup.callback(self.sync.set)
        cleanup.callback(self.release.set)

    def delay_sync(self, _):
        assert self.sync.wait(45)

    def intercept(self, path, body):
        if body and path.rstrip("/").endswith("/state/" + POWER):
            self.writes.append(json.loads(body))
            assert self.release.wait(45)


def run(alice, bob, server, root, until):
    alice.login()
    proxy = AddressProxy(server, bob.cleanup)
    bob.login(server=proxy.url)
    assert bob.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11", "invite": [BOB]}, owner)["room_id"]
    matrix(server, owner, state(lab) + JOIN, {"join_rule": "public"})
    matrix(server, owner, "directory/list/room/" + quote(lab, safe=""), {"visibility": "public"})
    targets = [(room, False), (lab, True)]
    saved = {}
    for target, space in targets:
        post(server, "join/" + quote(target, safe=""), {}, member)
        path = state(target) + POWER
        levels = matrix(server, owner, path)
        levels["events"].pop(ALIAS, None)
        levels["users"][BOB] = 50
        levels["events"].update({POWER: 50, JOIN: 75, "m.room.topic": 0, "org.example.flower": 42})
        levels.update({"state_default": 50, "org.example.keep": {"tags": ["lime"]}})
        matrix(server, owner, path, levels)
    bob.xdo("key", "ctrl+k")
    bob.button_bounds("Close room switcher")
    bob.xdo("type", "Garden")
    bob.press_button("Open Garden")
    bob.button_bounds("Room info: Garden")
    start_drafts(bob, server, owner, room)

    def compare(page, restart=False):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25" and page.evaluate("devicePixelRatio") == 1
        print(f"Element Desktop {version} and Chatrix: Publish addresses, restart={restart}", flush=True)
        for target, space in targets:
            saved[target] = editors(page, bob, target, space, server, owner, proxy, until, saved.get(target))

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    try:
        device = capture(profile, OUTPUT, "--address-level", on_room=compare)
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.button_bounds("Room info: Garden")
        assert bob.session()["session"]["device_id"] == member["device_id"]
        capture(profile, OUTPUT, "--address-level", resume_device=device, on_room=lambda page: compare(page, True))
        assert bob.selected() == room
        bob.type_message("", left=800)
        bob.check_focused_text("Willow")
        bob.type_message("")
        bob.check_focused_text("RoomDraft")
        print("PASS: Garden kept RoomDraft and its open thread kept Willow.", flush=True)
    except Exception:
        print(bob.accessible_controls("--text"), flush=True)
        bob.run("import", "-window", bob.window, str(OUTPUT / "bob-failure.png"))
        raise


def editors(page, bob, target, space, server, owner, proxy, until, restored):
    kind = "space" if space else "room"
    label = "Change main address for the " + kind
    path = state(target) + POWER
    writes = proxy.writes

    def saved():
        return matrix(server, owner, path + "?format=event")

    def put(content):
        return matrix(server, owner, path, content)["event_id"]

    def open_both():
        open_element_roles(page, target, space)
        open_roles(bob, space)
        bob.press_button("Permission levels")
        bob.button_bounds("Member roles")
        bob.click("Find", 26)
        bob.xdo("type", "Publish")

    def close_both():
        page.get_by_role("button", name="Close dialog", exact=True).click()
        bob.press_button("Back to chat")

    def check(content, capture=None):
        current = saved()
        assert current["content"] == content, (current["content"], content)
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                               arg=[target, current["event_id"]])
        default = content["state_default"]
        value = content["events"].get(ALIAS, default)
        expect(page.get_by_role("combobox", name=SETTINGS, exact=True)).to_have_value(str(default))
        expect(page.get_by_role("spinbutton", name="Send m.room.join_rules events", exact=True)).to_have_value("75")
        control = page.get_by_role("combobox" if value in (0, 50, 100) else "spinbutton", name=label, exact=True)
        expect(control).to_have_value(str(value))
        expect(control).to_be_enabled()
        bob.button_bounds(row(LABEL, value, ALIAS not in content["events"]))
        if capture:
            control.scroll_into_view_if_needed()
            pair(page, bob, f"address-level-{kind}-{capture}")
        return current

    def threshold(value):
        return {**levels, "events": {**levels["events"], ALIAS: value}}

    def change(value):
        nonlocal levels
        review(bob, LABEL, levels["events"].get(ALIAS, levels["state_default"]), value, ALIAS not in levels["events"])
        bob.press_button("Confirm change")
        bob.button_bounds(row(LABEL, value))
        levels = threshold(value)
        assert writes == [levels], writes
        writes.clear()
        assert check(levels)["sender"] == BOB

    open_both()
    if restored:
        levels = restored["content"]
        assert check(levels, "restart")["event_id"] == restored["event_id"] and not writes
        change(0)
        levels = {**levels, "events": levels["events"].copy()}
        del levels["events"][ALIAS]
        for default in (50, 0, 50):
            levels["state_default"] = default
            event = put(levels)
            assert check(levels)["event_id"] == event
        change(29)
        close_both()
        print(f"PASS: {kind} restored 41 on both devices. Explicit 0, owner reset, inherited 50/0/50, "
              "then Chatrix saved 29. Join rule threshold stayed 75.", flush=True)
        return saved()

    first = saved()
    levels = first["content"]
    assert ALIAS not in levels["events"]
    check(levels, "inherited")
    review(bob, LABEL, 50, 39, inherited=True)
    bob.press_button("Cancel")
    bob.press_button("Back to permissions")
    assert check(levels)["event_id"] == first["event_id"] and not writes
    change(50)
    for default in (0, 50):
        levels["state_default"] = default
        put(levels)
        check(levels)
    change(39)
    print(f"PASS: {kind} Cancel kept inherited 50. Explicit 50 survived default 0. Element followed 39.", flush=True)

    def demote():
        return put({**levels, "users": {**levels["users"], BOB: 49}})

    def intercept(route):
        nonlocal revoked
        assert route.request.method == "PUT"
        revoked = demote()
        route.continue_()

    def element_edit():
        control = page.get_by_role("spinbutton", name=label, exact=True)
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put_request:
            control.fill("37")
            control.press("Enter")
        return put_request.value

    revoked = None
    page.route(lambda url: "/state/" + POWER in url, intercept, times=1)
    failed = element_edit()
    assert failed.status == 403 and failed.json()["errcode"] == "M_FORBIDDEN"
    page.get_by_role("button", name="OK", exact=True).click()
    custom = page.get_by_role("spinbutton", name=label, exact=True)
    expect(custom).to_be_disabled()
    expect(custom).to_have_value("39")
    until("read-only 39", lambda: row(LABEL, 39) in json.loads(bob.accessible_controls("--status")))
    assert saved()["event_id"] == revoked
    put(levels)
    check(levels)
    response = element_edit()
    assert response.ok, response.json()
    expected = threshold(37)
    # Element 1.12.25 fills missing selectors when saving this edit.
    for key in ("m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                "org.matrix.msc3401.call", "org.matrix.msc3401.call.member", "m.reaction", "m.room.redaction"):
        expected["events"].setdefault(key, 0 if key in ("m.reaction", "m.room.redaction") else 50)
    assert response.request.post_data_json == expected, response.request.post_data_json
    current = check(expected)
    assert current["event_id"] == response.json()["event_id"] and current["sender"] == BOB
    print(f"PASS: {kind} Element rolled back after 403. Retry synced 37 to Chatrix. Added defaults:",
          sorted(expected["events"].keys() - levels["events"].keys()), flush=True)
    levels = expected

    review(bob, LABEL, 37, 41)
    proxy.sync.clear()
    proxy.release.clear()
    try:
        bob.press_button("Confirm change")
        until("held Chatrix power change", lambda: writes)
        revoked = demote()
        expect(custom).to_be_disabled()
        proxy.release.set()
        until("Synapse refused power change", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"))
        assert writes == [threshold(41)] and saved()["event_id"] == revoked
        writes.clear()
    finally:
        proxy.release.set()
        proxy.sync.set()
    until("read-only 37", lambda: row(LABEL, 37) in json.loads(bob.accessible_controls("--status")))
    assert "Confirm change" not in buttons(bob)
    put(levels)
    check(levels)
    change(41)
    result = saved()
    close_both()
    open_both()
    assert check(levels)["event_id"] == result["event_id"]
    close_both()
    print(f"PASS: {kind} Chatrix 403 kept 37. Fresh review saved 41 once. Both reopened at "
          f"{result['event_id']}, with join threshold 75, event 42 and nested tags intact.", flush=True)
    return result

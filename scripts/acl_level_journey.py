"""Compare Change server ACLs and check actual state writes in a disposable room."""
import json
import runpy
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import (
    BOB, OUTPUT, SETTINGS, buttons, open_element_roles, open_roles, pair, review, row,
)
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


LABEL = "Change server ACLs"
ACL = "m.room.server_acl"


def threshold(levels, value):
    return {**levels, "events": {**levels["events"], ACL: value}}


def power(levels, value):
    return {**levels, "users": {**levels["users"], BOB: value}}


def boundary(server, owner, member, room, levels, tag):
    """Only block reserved test names. Each attempt must change the ACL."""
    path = state(room) + ACL
    level = levels["events"].get(ACL, levels["state_default"])
    content = {"allow": ["*"], "allow_ip_literals": True, "deny": [f"{tag}.invalid"]}
    matrix(server, owner, state(room) + POWER, power(levels, level))
    result = matrix(server, member, path, content)
    saved = matrix(server, owner, path + "?format=event")
    assert saved["event_id"] == result["event_id"] and saved["sender"] == BOB
    assert saved["content"] == content and saved["state_key"] == "" and saved["type"] == ACL
    matrix(server, owner, state(room) + POWER, power(levels, level - 1))
    try:
        matrix(server, member, path, {**content, "deny": [f"below-{tag}.invalid"]})
    except HTTPError as error:
        assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
    else:
        raise AssertionError(f"Bob changed the ACL below {level}")
    current = matrix(server, owner, path + "?format=event")
    assert current["event_id"] == saved["event_id"] and current["content"] == content
    matrix(server, owner, state(room) + POWER, levels)
    print(f"PASS: {tag}: Synapse accepted Bob's ACL at {level}, returned 403 M_FORBIDDEN "
          f"at {level - 1} and kept {saved['event_id']}.", flush=True)


def permissions(app):
    open_roles(app, False)
    app.press_button("Permission levels")
    app.button_bounds("Member roles")
    app.click("Find", 26)
    app.xdo("type", "ACL")


def run(alice, bob, server, root, until):
    sync, release = Event(), Event()
    sync.set()
    release.set()
    writes = []

    def intercept(path, body):
        if body and path.rstrip("/").endswith("/state/" + POWER):
            writes.append(json.loads(body))
            assert release.wait(45)

    def delay_sync(_):
        assert sync.wait(45)

    alice.login()
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    bob.cleanup.callback(sync.set)
    bob.cleanup.callback(release.set)
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    lab_path = state(lab) + POWER
    space = power(matrix(server, owner, lab_path), 50)
    space["events"].update({ACL: 31, "m.room.topic": 50, POWER: 50})
    matrix(server, owner, lab_path, space)
    post(server, "rooms/" + quote(lab, safe="") + "/invite", {"user_id": BOB}, owner)
    post(server, "join/" + quote(lab, safe=""), {}, member)
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11", "invite": [BOB]}, owner)["room_id"]
    post(server, "join/" + quote(room, safe=""), {}, member)
    path = state(room) + POWER

    def saved():
        return matrix(server, member, path + "?format=event")

    initial = power(saved()["content"], 50)
    initial["events"].pop(ACL, None)
    initial["events"].update({POWER: 50, "org.example.flower": 42})
    initial.update({"state_default": 50, "org.example.keep": {"tags": ["lime"]}})
    first = matrix(server, owner, path, initial)
    for app in (alice, bob):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Garden")
        app.press_button("Open Garden")
        app.button_bounds("Room info: Garden")

    def element_edit(page, custom, level):
        # Wait for the final power event before Element constructs its replacement.
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                               arg=[room, saved()["event_id"]])
        expect(custom).to_be_enabled()
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
            custom.fill(str(level))
            custom.press("Enter")
        response = put.value
        assert response.ok, (response.status, response.json())
        result = saved()
        assert result["event_id"] == response.json()["event_id"] and result["sender"] == BOB
        assert result["content"] == response.request.post_data_json
        return result["content"]

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        open_element_roles(page, room, False)
        preset = page.get_by_role("combobox", name=LABEL, exact=True)
        custom = page.get_by_role("spinbutton", name=LABEL, exact=True)
        expect(preset).to_have_value("50")
        expect(preset).to_be_enabled()
        permissions(alice)
        review(alice, LABEL, 50, 0, inherited=True)
        alice.press_button("Cancel")
        alice.press_button("Back to permissions")
        alice.button_bounds(row(LABEL, 50, True))
        assert saved()["event_id"] == first["event_id"]
        preset.scroll_into_view_if_needed()
        pair(page, alice, "acl-inherited")
        print(f"PASS: Element Desktop {version} and Chatrix showed {LABEL} at 50. "
              "Cancel kept the inherited level.", flush=True)
        boundary(server, owner, member, room, initial, "inherited")
        review(alice, LABEL, 50, 50, inherited=True)
        alice.press_button("Confirm change")
        alice.button_bounds(row(LABEL, 50))
        equal = threshold(initial, 50)
        assert saved()["content"] == equal
        lowered = {**equal, "state_default": 0}
        matrix(server, owner, path, lowered)
        expect(page.get_by_role("combobox", name=SETTINGS, exact=True)).to_have_value("0")
        expect(preset).to_have_value("50")
        alice.button_bounds(row(LABEL, 50))
        boundary(server, owner, member, room, lowered, "explicit")
        review(alice, LABEL, 50, 39)
        alice.press_button("Confirm change")
        alice.button_bounds(row(LABEL, 39))
        expect(custom).to_have_value("39")
        explicit = threshold(lowered, 39)
        assert saved()["content"] == explicit
        boundary(server, owner, member, room, explicit, "chatrix")

        current = element_edit(page, custom, 37)
        alice.button_bounds(row(LABEL, 37))
        expected = threshold(explicit, 37)
        # Element saves missing state and message defaults along with this edit.
        for key in ("m.room.topic", "m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                    "org.matrix.msc3401.call", "org.matrix.msc3401.call.member", "m.reaction", "m.room.redaction"):
            expected["events"].setdefault(key, 0)
        assert current == expected, current
        print("PASS: Element saved 37 and added", sorted(current["events"].keys() - explicit["events"].keys()),
              flush=True)
        boundary(server, owner, member, room, current, "element")
        permissions(bob)
        proposed = threshold(current, 41)
        for in_flight in (False, True):
            review(bob, LABEL, 37, 41)
            sync.clear()
            try:
                if in_flight:
                    release.clear()
                    bob.press_button("Confirm change")
                    until("held Chatrix PUT", lambda: writes)
                revoked = matrix(server, owner, path, power(current, 49))
                expect(custom).to_be_disabled()
                if in_flight:
                    release.set()
                    error = "403 / M_FORBIDDEN"
                else:
                    bob.press_button("Confirm change")
                    error = "review the permission again"
                until(error, lambda: error in bob.accessible_controls("--status"))
                assert writes == ([proposed] if in_flight else [])
                assert "Confirm change" not in buttons(bob)
                assert saved()["event_id"] == revoked["event_id"]
                bob.press_button("Refresh")
                until("read-only ACL", lambda: row(LABEL, 37) in json.loads(bob.accessible_controls("--status")))
                assert row(LABEL, 37) not in buttons(bob)
            finally:
                release.set()
                sync.set()
            matrix(server, owner, path, current)
            expect(custom).to_be_enabled()
            bob.button_bounds(row(LABEL, 37))
        print("PASS: Demotion before confirmation sent no PUT with sync held. "
              "Demotion in flight returned 403 M_FORBIDDEN. Refresh showed read-only 37.", flush=True)

        review(bob, LABEL, 37, 41)
        newer = {**current, "org.example.keep": {"tags": ["lime", "mint"]}}
        matrix(server, owner, path, newer)
        bob.press_button("Confirm change")
        bob.button_bounds(row(LABEL, 41))
        expect(custom).to_have_value("41")
        assert writes == [proposed, threshold(newer, 41)] and saved()["content"] == writes[-1]
        print("PASS: A fresh review saved 41 once and preserved the newer extension.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--acl-level", on_room=compare)
    final = saved()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def restored(page):
        open_element_roles(page, room, False)
        custom = page.get_by_role("spinbutton", name=LABEL, exact=True)
        expect(custom).to_have_value("41")
        permissions(bob)
        bob.button_bounds(row(LABEL, 41))
        custom.scroll_into_view_if_needed()
        pair(page, bob, "acl-restart")
        assert saved()["event_id"] == final["event_id"] and len(writes) == 2
        boundary(server, owner, member, room, final["content"], "restart")
        reset = element_edit(page, custom, 0)
        assert reset == threshold(final["content"], 0)
        bob.button_bounds(row(LABEL, 0))
        # Neither selector removes the literal key. Simulate owner removal on Synapse.
        del reset["events"][ACL]
        matrix(server, owner, path, reset)
        bob.button_bounds(row(LABEL, 0, True))
        preset = page.get_by_role("combobox", name=LABEL, exact=True)
        expect(preset).to_have_value("0")
        matrix(server, owner, path, {**reset, "state_default": 50})
        expect(preset).to_have_value("50")
        bob.button_bounds(row(LABEL, 50, True))
        print("PASS: Both devices reopened at 41. Element saved explicit 0. Removing the key "
              "restored inheritance and both clients followed Change settings to 50.", flush=True)

        page.get_by_role("button", name="Close dialog", exact=True).click()
        bob.press_button("Back to chat")
        open_element_roles(page, lab, True)
        open_roles(bob, True)
        bob.press_button("Permission levels")
        bob.button_bounds(row(SETTINGS, 50))
        expect(page.get_by_role("combobox", name=SETTINGS, exact=True)).to_be_enabled()
        expect(preset).to_have_count(0)
        expect(custom).to_have_count(0)
        expect(page.get_by_text("Send m.room.server_acl events", exact=True)).to_have_count(0)
        labels = buttons(bob) + json.loads(bob.accessible_controls("--status"))
        assert not any(LABEL in label or ACL in label for label in labels)
        assert matrix(server, member, lab_path) == space
        print("PASS: Both clients omitted Change server ACLs in Lab despite explicit 31.", flush=True)

    capture(profile, OUTPUT, "--acl-level", resume_device=device, on_room=restored)

"""Compare the space child threshold on Bob's two desktop devices."""
import json
import runpy
from threading import Event
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from invite_level_actions import check_drafts, start_drafts
from message_levels_journey import power, threshold
from permission_defaults_journey import (
    BOB, OUTPUT, buttons, open_element_roles, open_roles, pair, review, row,
)
from role_order_journey import state
from room_loading_journey import matrix_proxy
from space_level_actions import CHILD, Links, exercise
from unban_permissions_journey import POWER, post


LABEL = "Manage space contents"
ELEMENT = "Manage rooms in this space"


def field(page, value):
    kind = "combobox" if value in (0, 50, 100) else "spinbutton"
    control = page.get_by_role(kind, name=ELEMENT, exact=True)
    expect(control).to_have_value(str(value))
    return control


def run(alice, bob, server, root, until):
    sync, release = Event(), Event()
    links = Links()
    bob.cleanup.callback(links.release.set)
    writes = []
    for gate in (sync, release):
        gate.set()
        bob.cleanup.callback(gate.set)

    def intercept(path, body):
        links.intercept(path, body)
        if body and path.rstrip("/").endswith("/state/" + POWER):
            writes.append(json.loads(body))
            assert release.wait(45)

    def delay_sync(_):
        assert sync.wait(45)

    alice.login()
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    assert bob.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11"}, owner)["room_id"]
    for target in (room, lab):
        rid = quote(target, safe="")
        post(server, "rooms/" + rid + "/invite", {"user_id": BOB}, owner)
        post(server, "join/" + rid, {}, member)
        levels = power(matrix(server, owner, state(target) + POWER), 50)
        levels["events"].pop(CHILD, None)
        levels["events"].update({POWER: 50, "org.example.flower": 42})
        levels.update({"state_default": 50, "org.example.keep": {"tags": ["lime"]}})
        if target == room:
            levels["events"][CHILD] = 31
        matrix(server, owner, state(target) + POWER, levels)
    path = state(lab) + POWER
    bob.xdo("key", "ctrl+k")
    bob.button_bounds("Close room switcher")
    bob.xdo("type", "Garden")
    bob.press_button("Open Garden")
    bob.button_bounds("Room info: Garden")
    start_drafts(bob, server, owner, room)

    def saved():
        return matrix(server, owner, path + "?format=event")

    def put(levels):
        return matrix(server, owner, path, levels)["event_id"]

    def open_both(page, space=True):
        open_element_roles(page, lab if space else room, space)
        open_roles(bob, space)
        bob.press_button("Permission levels")

    def close_both(page):
        page.get_by_role("button", name="Close dialog", exact=True).click()
        bob.press_button("Back to chat")

    def check(page, levels, locked=False):
        value = levels["events"].get(CHILD, levels["state_default"])
        label = row(LABEL, value, CHILD not in levels["events"])
        if locked:
            expect(field(page, value)).to_be_disabled()
            until("read-only level", lambda: label in json.loads(bob.accessible_controls("--status")))
            assert label not in buttons(bob) and "Confirm change" not in buttons(bob)
        else:
            expect(field(page, value)).to_be_enabled()
            bob.button_bounds(label)
        event = saved()
        assert event["content"] == levels, (event["content"], levels)
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents("m.room.power_levels", "").getId() === id""",
                               arg=[lab, event["event_id"]])
        return event["event_id"]

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25" and page.evaluate("devicePixelRatio") == 1
        open_both(page, False)
        bob.button_bounds(row("Change settings", 50))
        assert LABEL not in bob.accessible_controls("--text")
        expect(page.get_by_text(ELEMENT, exact=True)).to_have_count(0)
        close_both(page)
        open_both(page)
        initial = saved()["content"]
        check(page, initial)
        current = {**initial, "state_default": 17}
        before = put(current)
        check(page, current)
        review(bob, LABEL, 17, 19, inherited=True)
        bob.press_button("Cancel")
        bob.press_button("Back to permissions")
        assert check(page, current) == before and not writes
        print(f"PASS: Element Desktop {version} and Chatrix hid Garden's explicit 31. Lab inherited "
              "50 then 17. Cancel kept the event.", flush=True)

        for stage in ("live", "stale", "pending"):
            review(bob, LABEL, 17, 19, inherited=True)
            if stage != "live":
                sync.clear()
            try:
                if stage == "pending":
                    release.clear()
                    bob.press_button("Confirm change")
                    until("held power PUT", lambda: writes)
                revoked = power(current, 49)
                denied = put(revoked)
                if stage != "live":
                    if stage == "stale":
                        bob.press_button("Confirm change")
                        error = "review the permission again"
                    else:
                        release.set()
                        error = "403 / M_FORBIDDEN"
                    until(error, lambda: error in bob.accessible_controls("--status"))
                    bob.press_button("Refresh")
                assert check(page, revoked, locked=True) == denied
                assert writes == ([threshold(current, CHILD, 19)] if stage == "pending" else [])
                writes.clear()
            finally:
                release.set()
                sync.set()
            put(current)
            check(page, current)
            assert "Confirm change" not in buttons(bob)
        review(bob, LABEL, 17, 19, inherited=True)
        current["org.example.keep"]["tags"].append("mint")
        put(current)
        bob.press_button("Confirm change")
        current = threshold(current, CHILD, 19)
        check(page, current)
        assert writes == [current] and saved()["sender"] == BOB
        writes.clear()
        current["state_default"] = 50
        put(current)
        close_both(page)
        open_both(page)
        check(page, current)
        print("PASS: Live and delayed demotion stopped review. Synapse refused the pending PUT. "
              "Chatrix saved only 19 with newer tags. Both reopened at 19 with default 50.", flush=True)

        expected = threshold(current, CHILD, 37)
        # Element writes the implicit levels of other rows, even hidden ones.
        for key in ("m.room.topic", "m.room.pinned_events", "im.vector.modular.widgets",
                    "org.matrix.msc3401.call", "org.matrix.msc3401.call.member", "m.reaction", "m.room.redaction"):
            expected["events"].setdefault(key, 0 if key in ("m.reaction", "m.room.redaction") else 50)

        def revoke(route):
            put(power(current, 49))
            route.continue_()

        page.route(lambda url: "/state/" + POWER in url, revoke, times=1)
        for fail in (True, False):
            control = field(page, 19)
            with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put_request:
                control.fill("37")
                control.press("Enter")
            response = put_request.value
            assert response.request.post_data_json == expected, response.request.post_data_json
            if fail:
                assert response.status == 403 and response.json()["errcode"] == "M_FORBIDDEN"
                page.get_by_role("button", name="OK", exact=True).click()
                check(page, power(current, 49), locked=True)
                put(current)
                check(page, current)
            else:
                assert response.ok and check(page, expected) == response.json()["event_id"]
                assert saved()["sender"] == BOB
        print("PASS: Element rolled back to 19 after 403. Chatrix followed 37. Element added:",
              sorted(expected["events"].keys() - current["events"].keys()), flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--space-level", on_room=compare)
    final = saved()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def restored(page):
        open_both(page)
        levels = final["content"]
        assert check(page, levels) == final["event_id"] and not writes
        field(page, 37).scroll_into_view_if_needed()
        pair(page, bob, "space-level-restart")
        del levels["events"][CHILD]
        put(levels)
        check(page, levels)
        review(bob, LABEL, 50, 50, inherited=True)
        bob.press_button("Confirm change")
        levels = threshold(levels, CHILD, 50)
        check(page, levels)
        assert writes == [levels]
        writes.clear()
        levels = {**levels, "state_default": 17}
        put(levels)
        check(page, levels)
        review(bob, LABEL, 50, 37)
        bob.press_button("Confirm change")
        check(page, threshold(levels, CHILD, 37))
        assert writes == [threshold(levels, CHILD, 37)]
        close_both(page)
        print(f"PASS: Both restored 37. Element and Synapse retained {final['event_id']}. Owner reset restored inherited 50. "
              "Explicit 50 survived default 17. Chatrix re-applied 37.", flush=True)
        try:
            exercise(page, bob, server, owner, member, lab, links, sync, until)
            check_drafts(bob, room)
        except Exception:
            page.screenshot(path=str(OUTPUT / "element-space-failure.png"))
            print(bob.accessible_controls("--text"), flush=True)
            raise

    capture(profile, OUTPUT, "--space-level", resume_device=device, on_room=restored)

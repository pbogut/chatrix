"""Compare history and encryption rules in a public room on two Bob devices."""
import json
import runpy
from threading import Event
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from message_levels_journey import permissions, threshold
from permission_defaults_journey import BOB, OUTPUT, buttons, open_element_roles, pair, review, row
from privacy_level_actions import HISTORY, ENCRYPTION, chatrix_actions, element_actions
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


LABEL = {HISTORY: "Change history visibility", ENCRYPTION: "Enable encryption"}
ELEMENT = {**LABEL, ENCRYPTION: "Enable room encryption"}


def field(page, key, value):
    kind = "combobox" if value in (0, 50, 100) else "spinbutton"
    control = page.get_by_role(kind, name=ELEMENT[key], exact=True)
    expect(control).to_have_value(str(value))
    return control


def run(alice, bob, server, root, until):
    writes, release, sync = [], Event(), Event()
    release.set()
    sync.set()

    def intercept(path, body):
        key = path.rstrip("/").split("/state/")[-1]
        if body and key in (POWER, HISTORY, ENCRYPTION):
            writes.append((key, json.loads(body)))
            assert release.wait(45)

    def delay_sync(_):
        assert sync.wait(45)

    alice.login()
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    bob.cleanup.callback(release.set)
    bob.cleanup.callback(sync.set)
    owner, member = (app.session()["session"] for app in (alice, bob))
    room = post(server, "createRoom", {
        "name": "Garden", "room_version": "11", "preset": "public_chat",
    }, owner)["room_id"]
    post(server, "join/" + quote(room, safe=""), {}, member)

    def event(key=POWER):
        return matrix(server, member, state(room) + key + "?format=event")

    def put(levels):
        return matrix(server, owner, state(room) + POWER, levels)["event_id"]

    initial = event()["content"]
    for key in LABEL:
        initial["events"].pop(key, None)
    initial["users"][BOB] = 50
    initial["events"].update({POWER: 50, "org.example.flower": 42})
    initial.update({"state_default": 50, "events_default": 0, "org.example.keep": {"tags": ["lime"]}})
    put(initial)
    for app in (alice, bob):
        assert app.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Garden")
        app.press_button("Open Garden")
        app.button_bounds("Room info: Garden")
    bob.type_room_draft("IrisDraft")

    def check(page, levels, *, locked=False):
        saved = event()
        assert saved["content"] == levels, (saved["content"], levels)
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents("m.room.power_levels", "").getId() === id""",
                               arg=[room, saved["event_id"]])
        for key in LABEL:
            value = levels["events"].get(key, levels["state_default"])
            label = row(LABEL[key], value, key not in levels["events"])
            control = field(page, key, value)
            if locked:
                expect(control).to_be_disabled()
                until(label, lambda: label in json.loads(bob.accessible_controls("--status")))
                assert label not in buttons(bob) and "Confirm change" not in buttons(bob)
            else:
                expect(control).to_be_enabled()
                bob.button_bounds(label)
        return saved["event_id"]

    def open_editors(page, levels):
        open_element_roles(page, room, False)
        permissions(bob)
        return check(page, levels)

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25" and page.evaluate("devicePixelRatio") == 1
        open_editors(page, initial)
        current = {**initial, "state_default": 17}
        put(current)
        check(page, current)
        print(f"PASS: Element Desktop {version} and Chatrix inherited 50 then 17 for both rules.", flush=True)

        for key, new in ((HISTORY, 19), (ENCRYPTION, 21)):
            old = current["state_default"]
            revoked = threshold(current, POWER, 100)
            expected = threshold(current, key, new)
            for in_flight in (False, True):
                review(bob, LABEL[key], old, new, inherited=True)
                try:
                    if in_flight:
                        release.clear()
                        bob.press_button("Confirm change")
                        until("held power PUT", lambda: writes)
                    denied = put(revoked)
                finally:
                    release.set()
                if in_flight:
                    until("power refusal", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"))
                assert check(page, revoked, locked=True) == denied
                assert writes == ([(POWER, expected)] if in_flight else [])
                writes.clear()
                put(current)
                check(page, current)
                assert "Confirm change" not in buttons(bob)
            review(bob, LABEL[key], old, new, inherited=True)
            bob.press_button("Confirm change")
            bob.button_bounds(row(LABEL[key], new))
            check(page, expected)
            assert writes == [(POWER, expected)] and event()["sender"] == BOB
            writes.clear()
            current = {**expected, "state_default": 23 if key == HISTORY else 50}
            put(current)
            check(page, current)
            print(f"PASS: Revocation closed {key} review. Synapse refused the pending PUT. "
                  f"Retry saved only {new}. Both followed state_default {current['state_default']}.", flush=True)

        bob.press_button("Back to chat")
        page.get_by_role("button", name="Close dialog", exact=True).click()
        open_editors(page, current)
        for key, value in ((HISTORY, 47), (ENCRYPTION, 49)):
            expected = threshold(current, key, value)
            # Element writes the missing permission rows at their displayed defaults.
            for extra in ("m.room.topic", "m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                          "org.matrix.msc3401.call", "org.matrix.msc3401.call.member"):
                expected["events"].setdefault(extra, 50)
            for extra in ("m.room.redaction", "m.reaction"):
                expected["events"].setdefault(extra, 0)

            def revoke(route):
                put(threshold(current, POWER, 100))
                route.continue_()

            for fail in (True, False):
                control = field(page, key, current["events"][key])
                if fail:
                    page.route(lambda url: "/state/" + POWER in url, revoke, times=1)
                with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put_request:
                    control.fill(str(value))
                    control.press("Enter")
                response = put_request.value
                assert response.request.post_data_json == expected, (response.request.post_data_json, expected)
                if fail:
                    assert response.status == 403 and response.json()["errcode"] == "M_FORBIDDEN"
                    page.get_by_role("button", name="OK", exact=True).click()
                    check(page, threshold(current, POWER, 100), locked=True)
                    put(current)
                    check(page, current)
                else:
                    assert response.ok and check(page, expected) == response.json()["event_id"]
                    assert event()["sender"] == BOB
            current = expected
            print(f"PASS: Element recovered from 403 and saved {key} {value}. Chatrix followed.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--privacy-levels", on_room=compare)
    final = event()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def restored(page):
        levels = final["content"]
        assert open_editors(page, levels) == final["event_id"] and not writes
        bob.click("Find", 26)
        for key in LABEL:
            bob.xdo("type", key)
            value = levels["events"][key]
            bob.button_bounds(row(LABEL[key], value))
            field(page, key, value).evaluate("el => el.scrollIntoView({block:'center'})")
            pair(page, bob, "privacy-" + key)
            bob.xdo("key", "ctrl+a", "BackSpace")
        for key, default in ((HISTORY, 45), (ENCRYPTION, 50)):
            del levels["events"][key]
            levels["state_default"] = default
            put(levels)
            check(page, levels)
        assert not writes
        print("PASS: Both devices restored 47/49 with the same event ID. Owner removal "
              "restored inherited 45/49, then both inherited 50.", flush=True)
        page.get_by_role("button", name="Close dialog", exact=True).click()
        chatrix_actions(alice, bob, server, room, writes, release, sync, until)
        element_actions(page, alice, bob, server, member, writes, sync, until)

    capture(profile, OUTPUT, "--privacy-levels", resume_device=device, on_room=restored)

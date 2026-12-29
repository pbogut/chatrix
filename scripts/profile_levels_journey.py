"""Exercise the shared name and picture permissions in both desktop editors."""
import json
import runpy

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, OUTPUT, buttons, open_element_roles, open_roles, pair, review, row
from profile_levels_general import ProfileWrites, general
from role_order_journey import state
from unban_permissions_journey import POWER


NAME, AVATAR = "m.room.name", "m.room.avatar"
LABEL = {NAME: "Change name", AVATAR: "Change picture"}


def threshold(levels, key):
    events = levels["events"]
    return events.get(key, levels["state_default"]), key not in events


def change(app, levels, key, value):
    old, inherited = threshold(levels, key)
    review(app, LABEL[key], old, value, inherited)
    app.press_button("Confirm change")
    app.button_bounds(row(LABEL[key], value))
    return {**levels, "events": {**levels["events"], key: value}}


def run(alice, bob, server, workshop, root, until):
    alice.login()
    writes = ProfileWrites(bob, server)
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    targets = {"room": workshop, "space": lab}

    def event(target, key):
        return matrix(server, member, state(target) + key + "?format=event")

    for target in targets.values():
        levels = event(target, POWER)["content"]
        for key in LABEL:
            levels["events"].pop(key, None)
        levels.setdefault("users", {})[BOB] = 50
        levels["events"].update({POWER: 50, "org.example.flower": 42})
        levels.update({"state_default": 50, "org.example.keep": {"tags": ["lime"]}})
        matrix(server, owner, state(target) + POWER, levels)

    saved = {}

    def compare(page, restart=False):
        assert page.evaluate("window.mxPlatformPeg.get().getAppVersion()").lstrip("v") == "1.12.25"
        page.evaluate("id => location.hash = '/room/' + id", workshop)
        expect(page.locator(".mx_RoomHeader")).to_contain_text("Encrypted workshop")
        for kind, target in targets.items():
            space = kind == "space"
            first, second = (NAME, AVATAR) if space else (AVATAR, NAME)
            path = state(target) + POWER

            def combo(key):
                return page.get_by_role("combobox", name=f"Change {kind} {key.split('.')[-1]}", exact=True)

            def synced(result):
                page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
                    .currentState.getStateEvents("m.room.power_levels", "").getId() === id""",
                                       arg=[target, result["event_id"]])

            def check(expected):
                actual = event(target, POWER)
                assert actual["content"] == expected, (actual["content"], expected)
                synced(actual)
                for key in LABEL:
                    value, inherited = threshold(expected, key)
                    alice.button_bounds(row(LABEL[key], value, inherited))
                    expect(combo(key)).to_have_value(str(value))
                return actual["event_id"]

            def open_editors():
                if space:
                    open_element_roles(page, target, True)
                else:
                    page.get_by_role("button", name="Open room settings").click()
                    page.get_by_role("tab", name="Roles & Permissions").click()
                open_roles(alice, space)
                alice.press_button("Permission levels")

            def close_editors():
                page.get_by_role("button", name="Close dialog", exact=True).click()
                alice.press_button("Back to chat")

            open_editors()
            if restart:
                levels, previous = saved[target]
                assert check(levels) == previous
                alice.click("Find", 26)
                alice.xdo("type", "Change")
                combo(NAME).scroll_into_view_if_needed()
                combo(AVATAR).scroll_into_view_if_needed()
                pair(page, alice, f"profile-restart-{kind}")
                for key in LABEL:
                    expect(combo(key)).to_be_in_viewport()
                    _, y, _, height = alice.button_bounds(row(LABEL[key], levels["events"][key]))
                    assert 140 <= y <= 708 - height
                for key, default in ((first, 100), (second, 100), (None, 50)):
                    if key:
                        levels["events"].pop(key)
                    levels["state_default"] = default
                    matrix(server, owner, path, levels)
                    check(levels)
                print(f"PASS: {kind} restored both explicit values and the same event ID. "
                      f"{first} inherited 100 while {second} stayed at 50. Both followed reset to 50.", flush=True)

                def set_level(field, value):
                    nonlocal levels
                    levels = change(alice, levels, "m.room." + field, value)
                    actual = event(target, POWER)
                    assert actual["content"] == levels
                    synced(actual)

                general(page, kind, target, workshop if space else lab, bob, server, event, set_level, writes, until)
                close_editors()
                continue

            levels = event(target, POWER)["content"]
            assert LABEL.keys().isdisjoint(levels["events"])
            check(levels)
            open_roles(bob, space)
            bob.press_button("Permission levels")
            for key in (first, second):
                review(bob, LABEL[key], 50, 0, inherited=True)
                writes.sent.clear()
                with writes.hold(bob, POWER, "Confirm change"):
                    revoked = {**levels, "events": {**levels["events"], POWER: 100}}
                    denied = matrix(server, owner, path, revoked)
                until("permission refusal", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"))
                assert check(revoked) == denied["event_id"]
                expect(combo(key)).to_be_disabled()
                until("read-only rule", lambda: row(LABEL[key], 50, True) in json.loads(bob.accessible_controls("--status")))
                assert "Confirm change" not in buttons(bob)
                matrix(server, owner, path, levels)
                levels = change(bob, levels, key, 0)
                previous = check(levels)
                assert writes.sent == [(POWER, levels)] * 2
            bob.press_button("Back to chat")
            print(f"PASS: {kind} Synapse refused both in-flight power edits. Chatrix retried {first} "
                  f"then {second} at 0. Element followed both edits.", flush=True)

            def select(key):
                with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
                    combo(key).select_option("50")
                return put.value

            if not space:
                # Element omits the level-100 encryption rule in encrypted rooms.
                refused = select(first)
                assert refused.status == 403 and refused.json()["errcode"] == "M_FORBIDDEN"
                assert "m.room.encryption" not in refused.request.post_data_json["events"]
                page.get_by_role("button", name="OK", exact=True).click()
                # The open Element selector can retain the refused 50.
                shown = combo(first).input_value()
                assert shown in ("0", "50")
                assert event(target, POWER)["event_id"] == previous
                alice.button_bounds(row(LABEL[first], 0))
                page.get_by_role("button", name="Close dialog", exact=True).click()
                page.get_by_role("button", name="Open room settings").click()
                page.get_by_role("tab", name="Roles & Permissions").click()
                reopened = combo(first).input_value()
                assert reopened in ("0", "50")
                current = event(target, POWER)
                assert current["event_id"] == previous and current["content"] == levels
                levels["users"][BOB] = 100
                synced(matrix(server, owner, path, levels))
                expect(page.get_by_role("combobox", name=BOB, exact=True)).to_have_value("100")
                check(levels)
                assert levels["events"].pop("m.room.encryption") == 100
                print(f"PASS: Element's room PUT at 50 got 403. Selector after dismissal: {shown}, "
                      f"reopened: {reopened}. Synapse and Chatrix kept 0. Element showed 0 after promotion.", flush=True)
            for key in (first, second):
                response = select(key)
                assert response.ok, (response.status, response.json())
                levels["events"][key] = 50
                for extra in ("m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                              "org.matrix.msc3401.call", "org.matrix.msc3401.call.member"):
                    levels["events"].setdefault(extra, 50)
                for extra in ("m.room.redaction", "m.reaction"):
                    levels["events"].setdefault(extra, 0)
                assert response.request.post_data_json == levels, (response.request.post_data_json, levels)
                assert check(levels) == response.json()["event_id"]
            if not space:
                levels["events"]["m.room.encryption"] = 100
                levels["users"][BOB] = 50
                synced(matrix(server, owner, path, levels))
            levels = change(alice, levels, first, 0)
            previous = check(levels)
            saved[target] = levels, previous
            close_editors()
            open_editors()
            assert check(levels) == previous
            close_editors()
            print(f"PASS: {kind} Element set both rules to explicit 50. Both reopened with "
                  f"{first} 0 and {second} 50. Extension and custom event intact.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--profile-levels", on_room=compare)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.button_bounds("Room info: Encrypted workshop")
    assert alice.session()["session"]["device_id"] == owner["device_id"]
    capture(profile, OUTPUT, "--profile-levels", resume_device=device, on_room=lambda page: compare(page, True))

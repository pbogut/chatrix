"""Compare Notify everyone in two live clients against one power-level event."""
import json
import runpy
from threading import Event
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, OUTPUT, buttons, open_roles, pair, review, row
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


LABEL = "Notify everyone"
MENTION = "@room: Notify the whole room"


def threshold(levels, value):
    return {**levels, "notifications": {**levels["notifications"], "room": value}}


def power(levels, value):
    return {**levels, "users": {**levels["users"], BOB: value}}


def permissions(app):
    open_roles(app, False)
    app.press_button("Permission levels")
    app.button_bounds("Member roles")
    app.click("Find", 26)
    app.xdo("type", "Notify")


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
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11", "invite": [BOB]}, owner)["room_id"]
    post(server, "join/" + quote(room, safe=""), {}, member)
    path = state(room) + POWER

    def saved():
        return matrix(server, member, path + "?format=event")

    original = saved()["content"]
    original["users"][BOB] = 49
    original["events"].update({POWER: 50, "org.example.flower": 42})
    original.update({"state_default": 17, "notifications": {"org.example.other": 27},
                     "org.example.keep": {"tags": ["lime"]}})
    first = matrix(server, owner, path, original)
    for app in (alice, bob):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Garden")
        app.press_button("Open Garden")
        app.button_bounds("Room info: Garden")

    def element_roles(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        page.evaluate("id => location.hash = '/room/' + id", room)
        expect(page.locator(".mx_RoomHeader")).to_contain_text("Garden")
        page.get_by_role("button", name="Open room settings").click()
        page.get_by_role("tab", name="Roles & Permissions").click()
        expect(page.get_by_role("spinbutton", name="Change settings", exact=True)).to_have_value("17")
        return page.get_by_role("spinbutton", name=LABEL, exact=True)

    def element_picker(page):
        page.get_by_role("button", name="Close dialog", exact=True).click()
        composer = page.locator(".mx_RoomView_body .mx_MessageComposer [contenteditable=true]").first
        composer.click()
        page.keyboard.type("@roo")
        expect(composer).to_have_text("@roo")
        return page.get_by_text("Notify the whole room", exact=True)

    def clear_picker(page):
        page.keyboard.press("Control+a")
        page.keyboard.press("Backspace")

    def compare(page):
        element_roles(page)
        preset = page.get_by_role("combobox", name=LABEL, exact=True)
        expect(preset).to_have_value("50")
        expect(preset).to_be_disabled()
        suggestion = element_picker(page)
        permissions(alice)
        review(alice, LABEL, 50, 49, inherited=True)
        alice.press_button("Cancel")
        alice.press_button("Back to permissions")
        alice.button_bounds(row(LABEL, 50, True))
        result = saved()
        assert result["event_id"] == first["event_id"] and result["content"] == original
        expect(suggestion).to_be_hidden()
        clear_picker(page)
        custom = element_roles(page)
        expect(preset).to_have_value("50")
        bob.type_message("@roo")
        review(alice, LABEL, 50, 50, inherited=True)
        assert MENTION not in buttons(bob)
        alice.press_button("Confirm change")
        alice.button_bounds(row(LABEL, 50))
        assert saved()["content"] == threshold(original, 50)
        review(alice, LABEL, 50, 49)
        alice.press_button("Confirm change")
        alice.button_bounds(row(LABEL, 49))
        expect(custom).to_have_value("49")
        bob.button_bounds(MENTION)
        assert saved()["content"] == threshold(original, 49)
        custom.scroll_into_view_if_needed()
        pair(page, alice, "notify-level")
        expect(element_picker(page)).to_be_visible()
        clear_picker(page)
        custom = element_roles(page)
        expect(custom).to_have_value("49")
        expect(custom).to_be_disabled()
        print("PASS: Cancel kept inherited 50. Chatrix saved explicit 50 then 49. "
              "Bob at 49 gained @room in both clients.", flush=True)

        editor = power(threshold(original, 49), 50)
        matrix(server, owner, path, editor)
        expect(custom).to_be_enabled()

        def element_edit(value):
            with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
                custom.fill(str(value))
                custom.press("Enter")
            return put.value

        response = element_edit(37)
        assert response.ok, (response.status, response.json())
        alice.button_bounds(row(LABEL, 37))
        # Element 1.12.25 includes missing event defaults from the Roles tab.
        events = {**editor["events"]}
        for key in ("m.room.topic", "m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                    "org.matrix.msc3401.call", "org.matrix.msc3401.call.member"):
            events.setdefault(key, 17)
        for key in ("m.reaction", "m.room.redaction"):
            events.setdefault(key, 0)
        expected = threshold({**editor, "events": events}, 37)
        result = saved()
        assert result["event_id"] == response.json()["event_id"] and result["sender"] == BOB
        assert result["content"] == response.request.post_data_json == expected, result["content"]
        print("PASS: Chatrix followed Element's 37. Element added defaults for",
              sorted(events.keys() - editor["events"].keys()), flush=True)

        def demote(route):
            assert route.request.method == "PUT"
            matrix(server, owner, path, power(expected, 36))
            route.continue_()

        page.route(lambda url: "/state/" + POWER in url, demote, times=1)
        refused = element_edit(41)
        assert refused.request.post_data_json == threshold(expected, 41)
        assert refused.status == 403 and refused.json()["errcode"] == "M_FORBIDDEN"
        page.get_by_role("button", name="OK", exact=True).click()
        expect(custom).to_be_disabled()
        expect(custom).to_have_value("37")
        until("no mention below 37", lambda: MENTION not in buttons(bob))
        assert saved()["content"] == power(expected, 36)
        matrix(server, owner, path, expected)
        bob.button_bounds(MENTION)
        expect(custom).to_be_enabled()
        retry = element_edit(41)
        assert retry.ok and retry.request.post_data_json == threshold(expected, 41)
        alice.button_bounds(row(LABEL, 41))
        assert saved()["content"] == threshold(expected, 41)
        print("PASS: Synapse refused Element's 41 after demotion to 36. Bob lost @room, "
              "then regained it at 50 and saved 41.", flush=True)

        bob.xdo("key", "ctrl+a", "BackSpace")
        permissions(bob)
        current = threshold(expected, 41)
        revoked = power(current, 36)
        proposed = threshold(current, 43)
        for in_flight in (False, True):
            review(bob, LABEL, 41, 43)
            sync.clear()
            try:
                if in_flight:
                    release.clear()
                    bob.press_button("Confirm change")
                    until("held Chatrix PUT", lambda: writes)
                change = matrix(server, owner, path, revoked)
                expect(custom).to_be_disabled()
                if in_flight:
                    release.set()
                    error = "403 / M_FORBIDDEN"
                else:
                    bob.press_button("Confirm change")
                    error = "review the permission again"
                until(error, lambda: error in bob.accessible_controls("--status"))
                assert "Confirm change" not in buttons(bob)
                assert writes == ([proposed] if in_flight else [])
                result = saved()
                assert result["event_id"] == change["event_id"] and result["content"] == revoked
                bob.press_button("Refresh")
                until("read-only 41 before sync", lambda: row(LABEL, 41) in
                      json.loads(bob.accessible_controls("--status")))
                assert row(LABEL, 41) not in buttons(bob)
            finally:
                release.set()
                sync.set()
            matrix(server, owner, path, current)
            expect(custom).to_be_enabled()
            bob.button_bounds(row(LABEL, 41))
            assert "Confirm change" not in buttons(bob)
        print("PASS: With sync held, demotion blocked confirmation without a PUT. "
              "Demotion during PUT gave 403 M_FORBIDDEN. Refresh showed read-only 41.", flush=True)

        review(bob, LABEL, 41, 43)
        newer = {**current, "notifications": {**current["notifications"], "org.example.other": 28},
                 "org.example.keep": {"tags": ["lime", "mint"]}}
        matrix(server, owner, path, newer)
        bob.press_button("Confirm change")
        bob.button_bounds(row(LABEL, 43))
        expect(custom).to_have_value("43")
        result = saved()
        assert result["sender"] == BOB and result["content"] == threshold(newer, 43)
        assert writes == [proposed, result["content"]]
        print("PASS: Retry saved 43 once, keeping the newer sibling and nested extension.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--notify-level", on_room=compare)
    final = saved()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def restored(page):
        custom = element_roles(page)
        expect(custom).to_have_value("43")
        permissions(bob)
        bob.button_bounds(row(LABEL, 43))
        custom.scroll_into_view_if_needed()
        pair(page, bob, "notify-restart")
        expect(element_picker(page)).to_be_visible()
        bob.press_button("Back to chat")
        bob.type_message("@roo")
        bob.button_bounds(MENTION)
        result = saved()
        assert result["event_id"] == final["event_id"] and result["content"] == final["content"]
        assert len(writes) == 2
        print("PASS: Both devices restored 43 and offered @room after restart. The power event ID stayed unchanged.", flush=True)

    capture(profile, OUTPUT, "--notify-level", resume_device=device, on_room=restored)

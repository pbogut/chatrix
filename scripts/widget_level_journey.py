"""Compare Modify widgets and the resulting Extensions actions on one Synapse."""
import json
import runpy
from threading import Event
from urllib.parse import quote, unquote

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, OUTPUT, buttons, open_roles, pair, review, row
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


LABEL = "Modify widgets"
WIDGET = "im.vector.modular.widgets"


def threshold(levels, value):
    return {**levels, "events": {**levels["events"], WIDGET: value}}


def permissions(app):
    open_roles(app, False)
    app.press_button("Permission levels")
    app.button_bounds("Member roles")
    app.click("Find", 26)
    app.xdo("type", "Modify")


def run(alice, bob, server, root, until):
    sync = Event()
    sync.set()
    writes = []

    def intercept(path, body):
        if body and "/state/" in path:
            writes.append((unquote(path.split("/state/")[1]).rstrip("/"), json.loads(body)))

    def delay_sync(_):
        assert sync.wait(45)

    alice.login(server=matrix_proxy(server, alice.cleanup, intercept))
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    bob.cleanup.callback(sync.set)
    owner, member = (app.session()["session"] for app in (alice, bob))
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11", "invite": [BOB]}, owner)["room_id"]
    post(server, "join/" + quote(room, safe=""), {}, member)
    path = state(room) + POWER

    def saved():
        return matrix(server, member, path + "?format=event")

    original = saved()["content"]
    original["events"].pop(WIDGET, None)
    original["events"].update({POWER: 50, "org.example.flower": 42, "io.element.widgets.layout": 75})
    original.update({"state_default": 17, "org.example.keep": {"tags": ["lime"]}})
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

    def compare(page):
        custom = element_roles(page)
        expect(custom).to_have_value("17")
        expect(custom).to_be_disabled()
        permissions(alice)
        review(alice, LABEL, 17, 0, inherited=True)
        alice.press_button("Cancel")
        alice.press_button("Back to permissions")
        alice.button_bounds(row(LABEL, 17, True))
        custom.scroll_into_view_if_needed()
        pair(page, alice, "widget-inherited")
        assert saved()["event_id"] == first["event_id"] and not writes
        review(alice, LABEL, 17, 19, inherited=True)
        alice.press_button("Confirm change")
        alice.button_bounds(row(LABEL, 19))
        expect(custom).to_have_value("19")
        explicit = threshold(original, 19)
        assert saved()["content"] == explicit and writes == [(POWER, explicit)]
        print("PASS: Inherited 17, read-only for Bob. Cancel kept the event ID. Alice saved only Modify widgets at 19.", flush=True)

        editor = {**explicit, "users": {**explicit["users"], BOB: 50}}
        matrix(server, owner, path, editor)
        expect(custom).to_be_enabled()
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
            custom.fill("37")
            custom.press("Enter")
        response = put.value
        assert response.ok, (response.status, response.json())
        alice.button_bounds(row(LABEL, 37))
        expected = threshold(editor, 37)
        for key in ("m.room.topic", "m.room.pinned_events", "m.space.child",
                    "org.matrix.msc3401.call", "org.matrix.msc3401.call.member"):
            expected["events"].setdefault(key, 17)
        for key in ("m.reaction", "m.room.redaction"):
            expected["events"].setdefault(key, 0)
        result = saved()
        assert result["event_id"] == response.json()["event_id"] and result["sender"] == BOB
        assert result["content"] == response.request.post_data_json == expected, result["content"]
        print("PASS: Element saved 37 on Enter and added", sorted(expected["events"].keys() - editor["events"].keys()), flush=True)

        permissions(bob)
        review(bob, LABEL, 37, 39)
        sync.clear()
        try:
            newer = threshold({**expected, "org.example.keep": {"tags": ["lime", "mint"]}}, 38)
            changed = matrix(server, owner, path, newer)
            expect(custom).to_have_value("38")
            bob.press_button("Confirm change")
            until("stale review", lambda: "review the permission again" in bob.accessible_controls("--status"))
            assert "Confirm change" not in buttons(bob)
            assert saved()["event_id"] == changed["event_id"] and writes == [(POWER, explicit)]
        finally:
            sync.set()
        review(bob, LABEL, 38, 39)
        bob.press_button("Confirm change")
        bob.button_bounds(row(LABEL, 39))
        expect(custom).to_have_value("39")
        final = threshold(newer, 39)
        assert saved()["content"] == final and writes == [(POWER, explicit), (POWER, final)]
        print("PASS: With sync held, a stale 37 to 39 review sent no PUT. Fresh review saved 39 once and kept the newer extension.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--widget-level", on_room=compare)
    final = saved()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def restored(page):
        custom = element_roles(page)
        expect(custom).to_have_value("39")
        permissions(bob)
        bob.button_bounds(row(LABEL, 39))
        custom.scroll_into_view_if_needed()
        pair(page, bob, "widget-restart")
        assert saved()["event_id"] == final["event_id"] and len(writes) == 2
        print("PASS: Both devices restored explicit 39 in Garden without changing the power event.", flush=True)

    capture(profile, OUTPUT, "--widget-level", resume_device=device, on_room=restored)

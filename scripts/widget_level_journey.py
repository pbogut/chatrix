"""Compare Modify widgets and the resulting Extensions actions on one Synapse."""
import json
import runpy
from threading import Event
from urllib.parse import quote, unquote, urlsplit

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, OUTPUT, buttons, open_roles, pair, review, row
from role_order_journey import state
from room_loading_journey import matrix_proxy
from session_record_journey import account_data
from unban_permissions_journey import POWER, post
from widget_level_manager import chatrix_manager, element_manager


LABEL = "Modify widgets"
WIDGET = "im.vector.modular.widgets"
FERN = {"name": "Fern", "type": "m.custom", "url": "https://widgets.example/fern", "data": {"keep": [1]}}


def threshold(levels, value):
    return {**levels, "events": {**levels["events"], WIDGET: value}}


def permissions(app):
    open_roles(app, False)
    app.press_button("Permission levels")
    app.button_bounds("Member roles")
    app.click("Find", 26)
    app.xdo("type", "Modify")


def extensions(app):
    app.button_bounds("Room info: Garden")
    if "Add extensions" in buttons(app):
        return
    if "Extensions" not in buttons(app):
        app.press_button("Room info: Garden")
    app.press_button("Extensions")
    app.button_bounds("Pin Fern fern")


def element_extensions(page):
    card = page.locator(".mx_ExtensionsCard")
    if not card.is_visible():
        entry = page.get_by_text("Extensions", exact=True).first
        if not entry.is_visible():
            page.get_by_role("button", name="Room info", exact=True).first.click()
        entry.click()
    expect(card.get_by_text("Fern", exact=True)).to_be_visible()
    return card


def record_element(page):
    writes = []

    def request(req):
        path = urlsplit(req.url).path
        if req.method == "PUT" and "/state/" in path:
            writes.append((unquote(path.split("/state/")[1]).rstrip("/"), req.post_data_json))

    page.on("request", request)
    return writes


def run(alice, bob, server, root, until):
    sync, held = Event(), Event()
    sync.set()
    writes = []

    def intercept(path, body):
        if body and "/state/" in path:
            writes.append((unquote(path.split("/state/")[1]).rstrip("/"), json.loads(body)))

    def delay_sync(_):
        if not sync.is_set():
            held.set()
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
    fern = matrix(server, owner, state(room) + WIDGET + "/fern", FERN)

    def widgets():
        events = matrix(server, member, state(room).rstrip("/"))
        return {e["state_key"]: (e["event_id"], e["content"]) for e in events if e["type"] == WIDGET}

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
        element = record_element(page)
        custom = element_roles(page)
        expect(custom).to_have_value("17")
        expect(custom).to_be_disabled()
        extensions(bob)
        assert "Extension options: Fern fern" not in buttons(bob)
        approvals = "im.vector.setting.allowed_widgets"
        previous = account_data(server, member, approvals, room=room)
        bob.press_button("Pin Fern fern")
        bob.button_bounds("Pinned widget: Fern")
        settings = account_data(server, member, "im.vector.web.settings", room=room)
        assert settings["Widgets.layout"]["widgets"]["fern"]["container"] == "top"
        bob.press_button("Unpin Fern fern")
        bob.press_button("Open Fern fern")
        settings = account_data(server, member, "im.vector.web.settings", room=room)
        assert settings["Widgets.layout"]["widgets"]["fern"]["container"] == "right"
        bob.press_button("Load widget: Fern")
        bob.button_bounds("Continue")
        bob.press_button("Cancel")
        bob.press_button("Back to Extensions")
        assert account_data(server, member, approvals, room=room) == previous
        assert widgets() == {"fern": (fern["event_id"], FERN)}
        print("PASS: At level 0 Bob pinned and unpinned Fern and cancelled its load prompt without room management controls.", flush=True)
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
        assert element == [(POWER, expected)], element
        assert result["event_id"] == response.json()["event_id"] and result["sender"] == BOB
        assert result["content"] == response.request.post_data_json == expected, result["content"]
        print("PASS: Element saved 37 on Enter and added", sorted(expected["events"].keys() - editor["events"].keys()), flush=True)

        bob.press_button("Back to room info")
        permissions(bob)
        review(bob, LABEL, 37, 39)
        held.clear()
        sync.clear()
        try:
            newer = threshold({**expected, "org.example.keep": {"tags": ["lime", "mint"]}}, 38)
            changed = matrix(server, owner, path, newer)
            expect(custom).to_have_value("38")
            assert held.wait(10)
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
        assert element == [(POWER, expected)]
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
        element = record_element(page)
        custom = element_roles(page)
        expect(custom).to_have_value("39")
        permissions(bob)
        bob.button_bounds(row(LABEL, 39))
        custom.scroll_into_view_if_needed()
        pair(page, bob, "widget-restart")
        assert saved()["event_id"] == final["event_id"] and len(writes) == 2
        print("PASS: Both devices restored explicit 39 in Garden without changing the power event.", flush=True)
        page.get_by_role("button", name="Close dialog", exact=True).click()
        card = element_extensions(page)
        options = card.locator(".mx_ExtensionsCard_app_options")
        expect(options).to_have_count(1)
        bob.press_button("Back to chat")
        extensions(bob)
        writes.clear()
        initial = widgets()
        allowed = final["content"]
        expected = []

        def removal():
            bob.press_button("Extension options: Fern fern")
            bob.press_button("Remove for everyone")
            bob.button_bounds("Delete widget")

        def change(old, new):
            review(alice, LABEL, old, new)
            alice.press_button("Confirm change")
            alice.button_bounds(row(LABEL, new))
            expected.append((POWER, threshold(allowed, new)))
            assert writes == expected, writes
            assert saved()["content"] == threshold(allowed, new)
            page.wait_for_function("""([room, type, value]) => window.mxMatrixClientPeg.get().getRoom(room)
                .currentState.getStateEvents("m.room.power_levels", "").getContent().events[type] === value""",
                arg=[room, WIDGET, new])

        removal()
        change(39, 51)
        until("lost widget controls", lambda: "Extension options: Fern fern" not in buttons(bob))
        assert "Delete widget" not in buttons(bob)
        bob.button_bounds("Pin Fern fern")
        assert "Set layout for everyone" not in buttons(bob)
        expect(options).to_have_count(1)
        print("PASS: Element kept Options on the open Fern row after revocation.", flush=True)
        composer = page.locator(".mx_RoomView_body .mx_MessageComposer [contenteditable=true]").first
        composer.click()
        page.keyboard.type("/addwidget https://widgets.example/elm")
        page.keyboard.press("Enter")
        expect(page.get_by_text("You cannot modify widgets in this room.", exact=True)).to_be_visible()
        page.get_by_role("button", name="OK", exact=True).click()
        assert not element and widgets() == initial
        change(51, 39)
        removal()
        held.clear()
        sync.clear()
        try:
            change(39, 51)
            assert held.wait(10)
            bob.press_button("Delete widget")
            bob.see("role", left=800)
            assert not {"Delete widget", "Extension options: Fern fern"}.intersection(buttons(bob))
            bob.send("/addwidget https://widgets.example/ash")
            bob.see("role", left=440, right=800)
            assert writes == expected
            assert widgets() == initial
        finally:
            sync.set()
        until("revoked while sync held", lambda: "Extension options: Fern fern" not in buttons(bob))
        print("PASS: Live revocation cancelled Delete. Held sync blocked Chatrix removal and add before PUT. Element rejected /addwidget.", flush=True)
        change(51, 39)
        bob.button_bounds("Extension options: Fern fern")
        bob.press_button("Send message")
        until("Chatrix add", lambda: len(widgets()) == 2)
        ash, = widgets().keys() - initial.keys()
        added = widgets()[ash][1]
        assert added == {"type": "m.custom", "name": "Custom", "url": "https://widgets.example/ash", "data": {}}
        expected.append((WIDGET + "/" + ash, added))
        assert writes == expected
        expect(card.get_by_text("Custom", exact=True)).to_be_visible()
        composer.click()
        page.keyboard.press("Control+a")
        page.keyboard.press("Backspace")
        page.keyboard.type("/addwidget https://widgets.example/elm")
        expect(composer).to_have_text("/addwidget https://widgets.example/elm")
        with page.expect_response(lambda r: r.request.method == "PUT" and WIDGET in r.url, timeout=8000) as put:
            page.keyboard.press("Enter")
        assert put.value.ok, put.value.status
        elm, = widgets().keys() - {ash, "fern"}
        bob.button_bounds("Pin Custom " + elm)
        expect(card.get_by_text("Custom", exact=True)).to_have_count(2)
        assert element == [(WIDGET + "/" + elm, {**added, "url": "https://widgets.example/elm"})], element
        assert widgets()[elm][1] == element[0][1]
        removal()
        bob.press_button("Delete widget")
        expect(card.get_by_text("Fern", exact=True)).to_have_count(0)
        assert widgets()["fern"][1] == {}
        expected.append((WIDGET + "/fern", {}))
        assert writes == expected
        print("PASS: Restoring 39 let both members add once. Fresh Chatrix review removed only Fern.", flush=True)

        # Both managers address the same state key. Only the fixture page and
        # registration are local; each desktop client sends its own state PUT.
        key = WIDGET + "/garden"
        seed = {**FERN, "name": "Fig"}
        previous = matrix(server, owner, state(room) + key, seed)
        expect(card.get_by_text("Fig", exact=True)).to_be_visible()
        rose = {**seed, "name": "Rose", "data": {"revision": 2}}
        frame = element_manager(page, card, room, rose)
        change(39, 51)
        with page.expect_response(lambda r: r.request.method == "PUT" and key in r.url) as put:
            frame.get_by_text("Update").click()
        assert put.value.status == 403 and put.value.json()["errcode"] == "M_FORBIDDEN"
        expect(frame.get_by_text("Denied")).to_be_visible()
        assert widgets()["garden"] == (previous["event_id"], seed)
        change(51, 39)
        frame.get_by_text("Update").click()
        expect(frame.get_by_text("Saved")).to_be_visible()
        frame.get_by_text("Close", exact=True).click()
        assert element[1:] == [(key, rose), (key, rose)]
        assert widgets()["garden"][1] == rose
        bob.button_bounds("Extension options: Rose garden")
        print("PASS: At 51 Element's manager update got 403 M_FORBIDDEN. At 39 it replaced Fig with Rose once.", flush=True)

        mint, ready, update, close = chatrix_manager(bob, server, member, room, until)
        managed = {**rose, "name": "Sage", "url": mint["url"]}
        matrix(server, owner, state(room) + key, managed)
        expect(card.get_by_text("Sage", exact=True)).to_be_visible()
        bob.press_button("Extension options: Sage garden")
        bob.press_button("Edit")
        bob.press_button("Connect to manager")
        assert ready.wait(15)
        before = widgets()
        held.clear()
        sync.clear()
        try:
            change(39, 51)
            assert held.wait(10)
            update("Denied")
            assert widgets() == before and writes == expected
        finally:
            sync.set()
        until("management hidden", lambda: "Extension options: Sage garden" not in buttons(bob))
        change(51, 39)
        update("Saved")
        bob.button_bounds("Extension options: Mint garden")
        expect(card.get_by_text("Mint", exact=True)).to_be_visible()
        expected.append((key, mint))
        assert writes == expected
        after = widgets()
        assert after["garden"][0] != before["garden"][0]
        assert after == {**before, "garden": (after["garden"][0], mint)}
        print("PASS: With sync held, Chatrix's connected manager denied can_send_event and set_widget without a PUT. Retry saved Mint once.", flush=True)

        held.clear()
        sync.clear()
        try:
            replacement = {**mint, "data": {"revision": 4, "keep": ["mint"]}}
            newer = matrix(server, owner, state(room) + key, replacement)
            assert held.wait(10)
            update("Stale")
            after["garden"] = (newer["event_id"], replacement)
            assert widgets() == after and writes == expected
        finally:
            sync.set()
        close()
        print("PASS: A second manager update could not overwrite a newer Mint event while sync was held.", flush=True)

        mint_options = card.locator(".mx_ExtensionsCard_Button").filter(has_text="Mint").locator(".mx_ExtensionsCard_app_options")
        def element_removal():
            expect(card.get_by_text("Mint", exact=True)).to_be_visible()
            if not mint_options.count():
                print("Element's open Mint row lacked Options after restoration. Reopening Extensions.", flush=True)
                pair(page, bob, "widget-restored")
                page.get_by_role("button", name="Room info", exact=True).first.click()
                expect(card).to_be_hidden()
                page.get_by_text("Extensions", exact=True).first.click()
            mint_options.click(timeout=5000)
            page.get_by_role("menuitem", name="Remove for everyone").click()
            return page.get_by_role("button", name="Delete widget", exact=True)

        delete = element_removal()
        expect(delete).to_be_visible()
        change(39, 51)
        expect(delete).to_be_visible()
        with page.expect_response(lambda r: r.request.method == "PUT" and key in r.url) as put:
            delete.click()
        assert put.value.status == 403 and put.value.json()["errcode"] == "M_FORBIDDEN"
        assert widgets() == after
        change(51, 39)
        with page.expect_response(lambda r: r.request.method == "PUT" and key in r.url) as put:
            element_removal().click()
        assert put.value.ok and element[3:] == [(key, {}), (key, {})]
        assert widgets() == {**after, "garden": (put.value.json()["event_id"], {})}
        until("Mint removed in Chatrix", lambda: "Pin Mint garden" not in buttons(bob))
        assert saved()["content"] == allowed and writes == expected
        print("PASS: Element kept Delete open at 51. Synapse refused it with 403. Retry at 39 cleared just Mint once.", flush=True)

    def check(page):
        try:
            restored(page)
        except Exception:
            page.screenshot(path=str(OUTPUT / "element-widget-failure.png"))
            bob.run("import", "-window", bob.window, str(OUTPUT / "chatrix-widget-failure.png"))
            raise

    capture(profile, OUTPUT, "--widget-level", resume_device=device, on_room=check)

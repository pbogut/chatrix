"""Compare Upgrade the room on Bob's Chatrix and Element Desktop devices."""
import json
import runpy
from threading import Event
from urllib.parse import quote, unquote

from playwright.sync_api import expect

from devtools_journey import matrix
from invite_level_actions import start_drafts
from message_levels_journey import permissions, threshold
from permission_defaults_journey import (
    BOB, OUTPUT, buttons, open_element_roles, open_roles, pair, review, row,
)
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post
from upgrade_level_actions import JOIN, LABEL, RULE, run as advanced


ELEMENT = "Upgrade the room"


class Proxy:
    def __init__(self, server, cleanup):
        self.writes, self.upgrades = [], []
        self.sync, self.release = Event(), Event()
        for gate in self.sync, self.release:
            gate.set()
            cleanup.callback(gate.set)
        self.recommendation = None
        self.url = matrix_proxy(server, cleanup, self.intercept, edit_sync=self.delay,
                                edit_capabilities=self.capabilities)

    def capabilities(self, data):
        if self.recommendation:
            data["capabilities"]["m.room_versions"]["default"] = self.recommendation

    def delay(self, _):
        assert self.sync.wait(45)

    def intercept(self, path, body):
        if body and path.rstrip("/").endswith("/state/" + POWER):
            self.writes.append(json.loads(body))
            assert self.release.wait(45)
        if path.endswith("/upgrade"):
            self.upgrades.append((unquote(path.split("/")[-2]), json.loads(body)["new_version"]))


def select(bob, name):
    bob.xdo("key", "ctrl+k")
    bob.button_bounds("Close room switcher")
    bob.xdo("type", name)
    bob.press_button("Open " + name)
    bob.button_bounds("Room info: " + name)


def run(alice, bob, server, root, until):
    alice.login()
    proxy = Proxy(server, bob.cleanup)
    bob.login(server=proxy.url)
    assert bob.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    matrix(server, owner, state(lab) + JOIN, {"join_rule": "public"})
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11", "invite": [BOB]}, owner)["room_id"]
    for target in lab, room:
        post(server, "join/" + quote(target, safe=""), {}, member)
        levels = matrix(server, owner, state(target) + POWER)
        levels["users"][BOB] = 50
        levels["events"].update({POWER: 50, JOIN: 50, "org.example.flower": 42})
        levels.update({"state_default": 50, "org.example.keep": {"tags": ["lime"]}})
        if target == room:
            levels["events"].pop(RULE, None)
        else:
            levels["events"][RULE] = 37
        matrix(server, owner, state(target) + POWER, levels)
    select(bob, "Garden")
    start_drafts(bob, server, owner, room)

    def saved():
        return matrix(server, owner, state(room) + POWER + "?format=event")

    def put(content):
        return matrix(server, owner, state(room) + POWER, content)["event_id"]

    def open_both(page):
        open_element_roles(page, room, False)
        permissions(bob)
        bob.click("Find", 26)
        bob.xdo("type", "Upgrade")

    def close_both(page):
        page.get_by_role("button", name="Close dialog", exact=True).click()
        bob.press_button("Back to chat")

    def check(page, levels, locked=False):
        current = saved()
        assert current["content"] == levels, (current["content"], levels)
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents("m.room.power_levels", "").getId() === id""",
                               arg=[room, current["event_id"]])
        value = levels["events"].get(RULE, levels["state_default"])
        label = row(LABEL, value, RULE not in levels["events"])
        control = page.get_by_role("combobox" if value in (0, 50, 100) else "spinbutton", name=ELEMENT, exact=True)
        expect(control).to_have_value(str(value))
        if locked:
            expect(control).to_be_disabled()
            until(label, lambda: label in json.loads(bob.accessible_controls("--status")))
            assert label not in buttons(bob) and "Confirm change" not in buttons(bob)
        else:
            expect(control).to_be_enabled()
            bob.button_bounds(label)
        return current["event_id"]

    final = {}

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25" and page.evaluate("devicePixelRatio") == 1
        open_element_roles(page, lab, True)
        open_roles(bob, True)
        bob.press_button("Permission levels")
        bob.button_bounds(row("Change permissions", 50))
        expect(page.get_by_label(ELEMENT, exact=True)).to_have_count(0)
        for text in (bob.accessible_controls("--text"), page.locator(".mx_Dialog").inner_text()):
            assert RULE not in text and LABEL not in text and ELEMENT not in text
        close_both(page)
        print(f"PASS: Element Desktop {version} and Chatrix omitted Lab's explicit tombstone 37.", flush=True)

        open_both(page)
        levels = saved()["content"]
        first = check(page, levels)
        assert RULE not in levels["events"]
        review(bob, LABEL, 50, 37, inherited=True)
        bob.press_button("Cancel")
        bob.press_button("Back to permissions")
        assert check(page, levels) == first and not proxy.writes

        def change(value):
            nonlocal levels
            review(bob, LABEL, levels["events"].get(RULE, levels["state_default"]), value,
                   inherited=RULE not in levels["events"])
            bob.press_button("Confirm change")
            bob.button_bounds(row(LABEL, value))
            levels = threshold(levels, RULE, value)
            check(page, levels)
            assert proxy.writes == [levels] and saved()["sender"] == BOB
            proxy.writes.clear()

        change(50)
        for default in (0, 50):
            levels["state_default"] = default
            put(levels)
            check(page, levels)
        print("PASS: Cancel kept inherited 50. Both kept Chatrix's explicit 50 through default 0.", flush=True)
        review(bob, LABEL, 50, 39)
        proxy.sync.clear()
        try:
            higher = threshold(levels, RULE, 51)
            denied = put(higher)
            bob.press_button("Confirm change")
            until("stale edit", lambda: "review the permission again" in bob.accessible_controls("--status"))
            assert not proxy.writes and saved()["event_id"] == denied
        finally:
            proxy.sync.set()
        check(page, higher, locked=True)
        put(levels)
        check(page, levels)
        print("PASS: Threshold 51 alone locked both editors. Stale confirmation sent no PUT.", flush=True)
        revoked = threshold(levels, POWER, 100)
        for pending in False, True:
            review(bob, LABEL, 50, 39)
            try:
                if pending:
                    proxy.release.clear()
                    bob.press_button("Confirm change")
                    until("held power PUT", lambda: proxy.writes)
                denied = put(revoked)
            finally:
                proxy.release.set()
            if pending:
                until("power refusal", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"))
            assert check(page, revoked, locked=True) == denied
            assert proxy.writes == ([threshold(levels, RULE, 39)] if pending else [])
            proxy.writes.clear()
            put(levels)
            check(page, levels)
            assert "Confirm change" not in buttons(bob)
        change(39)
        print("PASS: Revocation closed review. Synapse refused the held save. Fresh review saved 39 once.", flush=True)

        def revoke(route):
            put(threshold(levels, POWER, 100))
            route.continue_()

        expected = threshold(levels, RULE, 43)
        # Element materializes missing permission rows when it saves.
        for key in ("m.room.topic", "m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                    "org.matrix.msc3401.call", "org.matrix.msc3401.call.member", "m.reaction", "m.room.redaction"):
            expected["events"].setdefault(key, 0 if key in ("m.reaction", "m.room.redaction") else 50)
        for fail in True, False:
            if fail:
                page.route(lambda url: "/state/" + POWER in url, revoke, times=1)
            control = page.get_by_role("spinbutton", name=ELEMENT, exact=True)
            with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put_request:
                control.fill("43")
                control.press("Enter")
            response = put_request.value
            assert response.request.post_data_json == expected, (response.request.post_data_json, expected)
            if fail:
                assert response.status == 403 and response.json()["errcode"] == "M_FORBIDDEN"
                page.get_by_role("button", name="OK", exact=True).click()
                check(page, threshold(levels, POWER, 100), locked=True)
                put(levels)
                check(page, levels)
            else:
                assert response.ok and check(page, expected) == response.json()["event_id"]
                assert saved()["sender"] == BOB
        close_both(page)
        open_both(page)
        final.update(content=expected, event_id=response.json()["event_id"])
        assert check(page, expected) == final["event_id"]
        print("PASS: Element rolled back after 403. Both reopened at 43. Element added",
              sorted(expected["events"].keys() - levels["events"].keys()), flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    device = capture(profile, OUTPUT, "--upgrade-level", on_room=compare)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Garden")
    assert bob.session()["session"]["device_id"] == member["device_id"]

    def drafts():
        assert bob.selected() == room
        bob.type_message("", left=800)
        bob.check_focused_text("Willow")
        bob.type_message("")
        bob.check_focused_text("RoomDraft")

    def restored(page):
        open_both(page)
        levels = final["content"]
        assert check(page, levels) == final["event_id"] and not proxy.writes
        page.get_by_role("spinbutton", name=ELEMENT, exact=True).evaluate("el => el.scrollIntoView({block:'center'})")
        pair(page, bob, "upgrade-level-restart")
        del levels["events"][RULE]
        for default in (50, 0, 50):
            levels["state_default"] = default
            event = put(levels)
            assert check(page, levels) == event
        assert not proxy.writes
        close_both(page)
        drafts()
        print(f"PASS: Both restored {final['event_id']}. Owner reset restored inheritance 50/0/50."
              " RoomDraft and Willow survived.", flush=True)
        try:
            advanced(page, bob, server, owner, member, proxy, until, select)
            drafts()
            print("PASS: RoomDraft and Willow survived Advanced and the replacement visit.", flush=True)
        except Exception:
            page.screenshot(path=str(OUTPUT / "element-upgrade-failure.png"))
            raise

    capture(profile, OUTPUT, "--upgrade-level", resume_device=device, on_room=restored)

"""Compare the Banned users action with Synapse in the workshop and Lab."""
import json
import os
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from devtools_journey import matrix
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy


TARGET = mxid("charlie")
MEMBER = "m.room.member/" + quote(TARGET, safe="")
POWER = "m.room.power_levels"
LABELS = {"kick": "Remove users", "ban": "Ban users"}


def seed(room, space, api, token):
    for target in (room, space):
        path = state(target) + POWER
        levels = api("GET", path, token=token)
        levels.setdefault("users", {})[mxid("bob")] = 50
        levels["events"].update({POWER: 50, "org.example.flower": 42})
        levels.update({"kick": 50, "ban": 50, "org.example.keep": {"tags": ["lime"]}})
        api("PUT", path, levels, token)
        api("POST", "rooms/" + quote(target, safe="") + "/ban",
            {"user_id": TARGET, "reason": "Borage"}, token)


def post(server, path, body, session=None):
    headers = {"Content-Type": "application/json"}
    if session:
        headers["Authorization"] = "Bearer " + session["access_token"]
    with urlopen(Request(server + "/_matrix/client/v3/" + path, json.dumps(body).encode(), headers),
                 timeout=15) as response:
        return json.load(response)


def element(page, server, session, shot):
    from playwright.sync_api import expect

    alice = post(server, "login", {"type": "m.login.password", "user": "alice", "password": "chatrix-test-password"})
    workshop = os.environ["CHATRIX_TEST_ROOM"]
    lab = page.evaluate("window.mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Lab').roomId")
    page.get_by_role("button", name="Open room settings").click()
    for kind, target in (("room", workshop), ("space", lab)):
        if kind == "space":
            page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
            page.get_by_role("menuitem", name="Settings", exact=True).click()
        page.get_by_role("tab", name="Roles & Permissions").click()
        path = state(target) + POWER
        original = matrix(server, alice, path)
        banned = page.get_by_role("group", name="Banned users", exact=True)
        unban = banned.get_by_role("button", name="Unban", exact=True)
        expect(banned).to_contain_text(TARGET)
        expect(banned).to_contain_text("Reason: Borage")
        expect(banned.locator("span[title]")).to_have_attribute("title", "Banned by alice")

        def synced(event):
            page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
                .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                                   arg=[target, event["event_id"]])

        def select(label, value):
            field = page.get_by_role("combobox", name=label, exact=True)
            with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
                field.select_option(value)
            return put.value

        if kind == "room":
            # Element drops the encryption rule in encrypted rooms. At 50
            # the moderator cannot remove that level-100 rule.
            rejected = select(LABELS["kick"], "0")
            assert rejected.status == 403 and rejected.json()["errcode"] == "M_FORBIDDEN"
            assert original["events"]["m.room.encryption"] == 100
            assert "m.room.encryption" not in rejected.request.post_data_json["events"]
            page.get_by_role("button", name="OK", exact=True).click()
            expect(page.get_by_role("combobox", name=LABELS["kick"], exact=True)).to_have_value("50")
            assert matrix(server, alice, path) == original
            synced(matrix(server, alice, path, {**original, "users": {**original["users"], mxid("bob"): 100}}))
            expect(page.get_by_role("combobox", name=mxid("bob"), exact=True)).to_have_value("100")
        for key, label in LABELS.items():
            for value in ("0", "50"):
                put = select(label, value)
                assert put.ok, (put.status, put.json(), put.request.post_data_json)
                synced(put.json())
                assert matrix(server, alice, path)[key] == int(value)
                expect(page.get_by_role("combobox", name=label, exact=True)).to_have_value(value)
        print(f"PASS: Element {kind} changed both thresholds from 50 to 0 and back.", flush=True)

        def set_levels(kick, ban, power):
            synced(matrix(server, alice, path, {**original, "kick": kick, "ban": ban,
                                               "users": {**original["users"], TARGET: power}}))

        set_levels(50, 75, 0)
        expect(unban).to_have_count(0)
        expect(page.get_by_role("spinbutton", name="Ban users", exact=True)).to_be_disabled()
        try:
            post(server, "rooms/" + quote(target, safe="") + "/unban", {"user_id": TARGET}, session)
            raise AssertionError("Synapse allowed a kick-only unban")
        except HTTPError as error:
            assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
        assert matrix(server, alice, state(target) + MEMBER)["membership"] == "ban"
        print(f"PASS: Element {kind} hid Unban at kick=50 ban=75. Synapse returned 403.", flush=True)
        for kick, power in ((75, 0), (50, 50), (50, 75), (25, 49)):
            set_levels(kick, 50, power)
            expect(unban).to_be_visible()
            if kick == 75:
                expect(page.get_by_role("spinbutton", name="Remove users", exact=True)).to_be_disabled()
                unban.scroll_into_view_if_needed()
                shot(f"ban-only-{kind}")
            with page.expect_response(lambda r: r.request.method == "POST" and "/unban" in r.url) as result:
                unban.click()
            status = result.value.status
            print(f"Element {kind}: kick={kick} ban=50 viewer=50 target={power} POST /unban {status}", flush=True)
            if kick > 50 or power >= 50:
                assert status == 403 and result.value.json()["errcode"] == "M_FORBIDDEN"
                expect(page.get_by_text("Failed to unban", exact=True)).to_be_visible()
                page.keyboard.press("Escape")
                assert matrix(server, session, state(target) + MEMBER)["membership"] == "ban"
            else:
                assert status == 200 and matrix(server, session, state(target) + MEMBER)["membership"] == "leave"
                expect(banned).to_be_hidden()
        page.get_by_role("button", name="Close dialog", exact=True).click()
        matrix(server, alice, path, original)
        post(server, "rooms/" + quote(target, safe="") + "/ban", {"user_id": TARGET, "reason": "Borage"}, alice)
    post(server, "logout", {}, alice)


def chatrix(alice, bob, server, workshop, until):
    sync = Event()
    sync.set()
    release = Event()
    release.set()
    missing_power = Event()
    unbans = []
    writes = []

    def intercept(path, body):
        if path.endswith("/unban"):
            unbans.append(json.loads(body)["user_id"])
            assert release.wait(45)
        if not body and missing_power.is_set() and path.rstrip("/").endswith("/state/" + POWER):
            return 404, {"errcode": "M_NOT_FOUND", "error": "Test lookup unavailable"}
        if body and path.rstrip("/").endswith("/state/" + POWER):
            writes.append(json.loads(body))
            assert release.wait(45)

    def delay_sync(_):
        assert sync.wait(45)

    alice.login()
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync))
    bob.cleanup.callback(sync.set)
    bob.cleanup.callback(release.set)
    owner, viewer = (app.session()["session"] for app in (alice, bob))
    lab, = [room for room in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(room) + "m.room.create").get("type") == "m.space"]

    def edit(app, key, old, new):
        app.press_button(title(key, old))
        if new == 75:
            app.check_focused_text(str(old))
            app.xdo("type", "75")
            app.press_button("Use custom level")
        else:
            app.press_button("Moderator" if new == 50 else "Member")
        app.button_bounds("Confirm change")

    def change(app, key, old, new):
        peer = bob if app == alice else alice
        initial = matrix(server, viewer, path)
        edit(app, key, old, new)
        assert matrix(server, owner, path) == initial
        app.press_button("Confirm change")
        app.button_bounds(title(key, new))
        if peer == bob and new > 50:
            until("read-only threshold", lambda: title(key, new) in json.loads(peer.accessible_controls("--status")))
            assert title(key, new) not in json.loads(peer.accessible_controls())
        else:
            peer.button_bounds(title(key, new))
        assert matrix(server, viewer, path) == {**initial, key: new}

    def title(key, level):
        return LABELS[key] + " · " + {0: "Member", 50: "Moderator", 75: "Custom"}[level] + f" {level}"

    def status(text):
        until(text, lambda: any(text in row for row in json.loads(bob.accessible_controls("--status"))))

    def review():
        bob.press_button("Unban")
        bob.button_bounds("Confirm unban")

    def blocked(text):
        status(text)
        assert {"Unban", "Confirm unban"}.isdisjoint(json.loads(bob.accessible_controls()))
        assert matrix(server, owner, member)["membership"] == "ban"

    def revoke(levels, text, screenshot=None):
        review()
        matrix(server, owner, path, levels)
        blocked(text)
        if screenshot:
            capture(screenshot)
        matrix(server, owner, path, initial)
        bob.button_bounds("Unban")

    def capture(name):
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-{name}-{kind}.png")

    for kind, target in (("room", workshop), ("space", lab)):
        path = state(target) + POWER
        member = state(target) + MEMBER
        room = "rooms/" + quote(target, safe="")
        initial = matrix(server, viewer, path)
        assert initial["events"]["org.example.flower"] == 42 and initial["org.example.keep"] == {"tags": ["lime"]}
        for app in (alice, bob):
            if kind == "room":
                app.press_button("Room info")
                app.press_button("Open room settings")
            else:
                app.press_button("Lab")
                app.space_menu("Space settings")
            app.press_button("Roles & Permissions")
            app.press_button("Permission levels")
            app.button_bounds("Member roles")
            app.click("Find", 26)
            app.xdo("type", "users")
        for key in LABELS:
            change(bob, key, 50, 0)
            change(bob, key, 0, 50)
            change(alice, key, 50, 75)
            change(alice, key, 75, 50)
        assert matrix(server, owner, path) == initial
        print(f"PASS: Chatrix {kind} edited kick and ban at 0, 50 and 75. Both windows followed, and unrelated fields survived.", flush=True)

        edit(bob, "ban", 50, 0)
        bob.press_button("Cancel")
        bob.press_button("Back to permissions")
        assert matrix(server, owner, path) == initial
        edit(bob, "kick", 50, 0)
        sync.clear()
        try:
            newer = {**initial, "kick": 75}
            before = len(writes)
            matrix(server, owner, path, newer)
            bob.press_button("Confirm change")
            status("review the permission again")
            assert len(writes) == before and matrix(server, viewer, path) == newer
        finally:
            sync.set()
        status(title("kick", 75))
        matrix(server, owner, path, initial)
        bob.button_bounds(title("kick", 50))
        print(f"PASS: {kind} Cancel kept ban=50. Rust stopped a stale kick edit before PUT with sync held.", flush=True)

        edit(bob, "ban", 50, 0)
        # Revoke after the power check but before Synapse receives the PUT.
        sync.clear()
        release.clear()
        try:
            restricted = {**initial, "events": {**initial["events"], POWER: 100}}
            bob.press_button("Confirm change")
            until("ban edit in flight", lambda: len(writes) > before)
            matrix(server, owner, path, restricted)
            release.set()
            status("403 / M_FORBIDDEN")
            assert writes[before:] == [{**initial, "ban": 0}]
            assert matrix(server, viewer, path) == restricted
        finally:
            release.set()
            sync.set()
        status(title("ban", 50))
        assert "Confirm change" not in json.loads(bob.accessible_controls())
        matrix(server, owner, path, initial)
        bob.button_bounds(title("ban", 50))
        print(f"PASS: Synapse rejected a {kind} ban threshold change in flight. Bob saw the error and the saved value.", flush=True)

        bob.press_button("Member roles")
        own = f"bob · {mxid('bob')} · Moderator 50"
        pending = f"Review {mxid('bob')} → 0"
        bob.press_button(own)
        bob.press_button("Member")
        if 100 not in initial["users"].values():
            bob.press_button("Continue")
        bob.press_button("Keep pending")
        bob.button_bounds(pending)
        bob.press_button("Banned users")
        status("Banned by " + mxid("alice"))
        status("Borage")
        bob.press_button("Back to roles")
        bob.button_bounds(pending)
        bob.press_button("Banned users")
        revoke({**initial, "kick": 75, "events": {**initial["events"], POWER: 75}}, "Unban requires both")
        bob.press_button("Back to roles")
        bob.button_bounds(own)
        assert pending not in json.loads(bob.accessible_controls())
        bob.press_button("Banned users")
        print(f"PASS: {kind} Back to roles kept the review until power was lost and restored inside Banned users.", flush=True)
        before = len(unbans)
        review()
        bob.press_button("Cancel")
        original_ban = matrix(server, owner, member + "?format=event")
        assert original_ban["content"]["membership"] == "ban"
        # A failed GET must never fall back to Bob's cached permissions.
        review()
        missing_power.set()
        try:
            bob.press_button("Confirm unban")
            status("power levels unavailable")
        finally:
            missing_power.clear()
        revoke({**initial, "kick": 75}, "Unban requires both", "ban-only")
        revoke({**initial, "ban": 75}, "Unban requires both")
        for power in (50, 75):
            revoke({**initial, "users": {**initial["users"], TARGET: power}}, "Your power level must be higher")
        assert len(unbans) == before
        assert matrix(server, viewer, member + "?format=event")["event_id"] == original_ban["event_id"]
        print(f"PASS: {kind} lost confirmation for either missing permission and equal or higher targets. Restoring access required review.", flush=True)

        review()
        sync.clear()
        try:
            matrix(server, owner, path, {**initial, "kick": 75})
            bob.press_button("Confirm unban")
            status("does not permit that action")
            assert len(unbans) == before and matrix(server, viewer, member)["membership"] == "ban"
        finally:
            sync.set()
        blocked("Unban requires both")
        matrix(server, owner, path, initial)

        review()
        post(server, room + "/unban", {"user_id": TARGET}, owner)
        post(server, room + "/ban", {"user_id": TARGET, "reason": "Mint"}, owner)
        status("Mint")
        bob.button_bounds("Unban")
        assert "Confirm unban" not in json.loads(bob.accessible_controls())
        original_ban = matrix(server, owner, member + "?format=event")
        for replace in (True, False):
            review()
            sync.clear()
            try:
                post(server, room + "/unban", {"user_id": TARGET}, owner)
                if replace:
                    post(server, room + "/ban", {"user_id": TARGET, "reason": "Mint"}, owner)
                changed = matrix(server, owner, member + "?format=event")
                assert changed["event_id"] != original_ban["event_id"]
                if replace:
                    assert changed["content"] == original_ban["content"]
                else:
                    assert changed["content"]["membership"] == "leave"
                bob.press_button("Confirm unban")
                status("membership changed")
                assert len(unbans) == before
                assert matrix(server, viewer, member + "?format=event")["event_id"] == changed["event_id"]
            finally:
                sync.set()
        status("No banned users")
        print(f"PASS: {kind} sent no unban for stale powers, an identical replacement ban or a lifted ban before sync.", flush=True)

        post(server, room + "/ban", {"user_id": TARGET, "reason": "Clover"}, owner)
        status("Clover")
        review()
        # This revocation comes after Rust's last check. Forward the real
        # request and let Synapse decide it.
        release.clear()
        try:
            bob.press_button("Confirm unban")
            until("unban in flight", lambda: len(unbans) > before)
            matrix(server, owner, path, {**initial, "ban": 75})
        finally:
            release.set()
        status("403 / M_FORBIDDEN")
        blocked("Unban requires both")
        assert unbans[before:] == [TARGET]
        allowed = {**initial, "kick": 25, "users": {**initial["users"], TARGET: 49}}
        matrix(server, owner, path, allowed)
        review()
        capture("confirm-unban")
        bob.press_button("Confirm unban")
        status("No banned users")
        assert unbans[before:] == [TARGET, TARGET]
        assert matrix(server, owner, member)["membership"] == "leave"
        assert matrix(server, viewer, path) == allowed
        print(f"PASS: Synapse kept the {kind} ban after revocation in flight. One fresh confirmation lifted it.", flush=True)

        if kind == "space":
            bob.press_button("Back to roles")
            bob.press_button("Permission levels")
            edit(bob, "ban", 50, 0)
            before = len(writes)
            sync.clear()
            try:
                post(server, room + "/kick", {"user_id": mxid("bob")}, owner)
                bob.press_button("Confirm change")
                status("membership changed")
                assert len(writes) == before and matrix(server, owner, path) == allowed
            finally:
                sync.set()
            status("You are no longer in this room.")
            assert {"Confirm change", "Member roles", "Permission levels", "Refresh"}.isdisjoint(
                json.loads(bob.accessible_controls()))
            print("PASS: Rust stopped a removed moderator's permission edit before PUT despite delayed sync.", flush=True)
        for app in (alice, bob):
            app.press_button("Back to chat")

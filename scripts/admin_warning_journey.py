"""Review one role at a time in two disposable v12 targets. Alice can always restore Bob."""
import json
import os
from threading import Event
from urllib.parse import quote

from devtools_journey import matrix
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import post


POWER = "m.room.power_levels"
PRESETS = {0: "Member", 50: "Moderator", 100: "Administrator"}
ALICE, FERN, BOB, CHARLIE, IVY, ELM, ASH = map(mxid, ("alice", "fern", "bob", "charlie", "ivy", "elm", "ash"))


def seed(room, space, api, login, alice, bob):
    token = alice["access_token"]
    fern, charlie = login("fern"), login("charlie")
    for target in (room, space):
        for guest in [fern, charlie] + ([bob] if target == space else []):
            path = quote(target, safe="")
            api("POST", "rooms/" + path + "/invite", {"user_id": guest["user_id"]}, token)
            api("POST", "join/" + path, {}, guest["access_token"])
        path = state(target) + POWER
        levels = api("GET", path, token=token)
        assert not levels.get("users")
        levels.update(users_default=5, users={BOB: 100, CHARLIE: 50, IVY: 50, ELM: 0, ASH: 125})
        levels["events"].update({POWER: 100, "org.example.flower": 42})
        levels["org.example.keep"] = {"tags": ["lime"]}
        api("PUT", path, levels, token)
    for guest in (fern, charlie):
        api("POST", "logout", {}, guest["access_token"])


def changed(levels, user, level):
    return {**levels, "users": {**levels["users"], user: level}}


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
        initial = matrix(server, alice, path)

        def synced(event):
            page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
                .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                                   arg=[target, event["event_id"]])

        def submit():
            with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
                apply.click()
            return put.value

        above = page.get_by_role("group", name="Privileged Users", exact=True)
        below = page.get_by_role("group", name="Muted Users", exact=True)
        apply = above.get_by_role("button", name="Apply", exact=True)
        muted_apply = below.get_by_role("button", name="Apply", exact=True)
        bob = above.get_by_label(BOB)
        expect(above.locator(".mx_PowerSelector label")).to_have_text([CHARLIE, IVY, BOB, ASH])
        expect(above.get_by_label(ASH)).to_be_disabled()
        expect(apply).to_be_disabled()
        above.get_by_label(CHARLIE).select_option("0")
        expect(apply).to_be_enabled()
        below.get_by_label(ELM).select_option("50")
        expect(muted_apply).to_be_enabled()
        above.get_by_label(IVY).select_option("0")
        expect(above.get_by_label(CHARLIE)).to_have_value("50")
        expect(above.get_by_label(IVY)).to_have_value("0")
        bob.select_option("50")
        warning = page.get_by_text("Warning", exact=True)
        expect(warning).to_be_visible()
        shot(f"warning-{kind}")
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(bob).to_have_value("100")
        expect(above.get_by_label(IVY)).to_have_value("50")
        expect(apply).to_be_disabled()
        expect(muted_apply).to_be_enabled()
        assert matrix(server, alice, path) == initial
        bob.select_option(label="Custom level")
        bob.fill("73")
        bob.press("Enter")
        expect(warning).to_be_visible()
        page.get_by_role("button", name="Continue", exact=True).click()
        expect(bob).to_have_value("73")
        expect(apply).to_be_enabled()
        assert matrix(server, alice, path) == initial
        put = submit()
        assert put.ok, put.json()
        synced(put.json())
        saved = matrix(server, session, path)
        assert saved["users"] == changed(initial, BOB, 73)["users"] and saved["users_default"] == 5
        assert saved["org.example.keep"] == initial["org.example.keep"]
        print(f"PASS: Element {kind} replaced the pending privileged edit, kept Muted, cancelled at 100 and "
              f"applied 73 only after Continue. Extra event thresholds: {sorted(saved['events'].keys() - initial['events'].keys())}", flush=True)
        # With no exact 100, the warning also applies to editing another
        # member and to a self-demotion that stays above 100.
        high = changed(initial, BOB, 125)
        synced(matrix(server, alice, path, high))
        expect(bob).to_have_value("125")
        above.get_by_label(CHARLIE).select_option("0")
        expect(warning).to_be_visible()
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(above.get_by_label(CHARLIE)).to_have_value("50")
        bob.fill("117")
        bob.press("Enter")
        expect(warning).to_be_visible()
        page.get_by_role("button", name="Continue", exact=True).click()
        assert matrix(server, alice, path) == high
        put = submit()
        assert put.ok, put.json()
        synced(put.json())
        assert matrix(server, alice, path)["users"] == changed(high, BOB, 117)["users"]
        print(f"PASS: Element {kind} warned on Charlie's edit and on 125 to 117, even with no 100 to start.", flush=True)
        synced(matrix(server, alice, path, initial))
        expect(bob).to_have_value("100")
        above.get_by_label(CHARLIE).select_option("0")
        synced(matrix(server, alice, path, changed(initial, CHARLIE, 25)))
        expect(above.get_by_label(CHARLIE)).to_have_value("0")
        put = submit()
        assert put.ok, put.json()
        synced(put.json())
        assert matrix(server, alice, path)["users"] == changed(initial, CHARLIE, 0)["users"]
        bob.select_option("50")
        page.get_by_role("button", name="Continue", exact=True).click()
        denied = {**initial, "events": {**initial["events"], POWER: 101}}
        synced(matrix(server, alice, path, denied))
        expect(bob).to_be_disabled()
        expect(apply).to_be_enabled()
        put = submit()
        assert put.status == 403 and put.json()["errcode"] == "M_FORBIDDEN"
        expect(page.get_by_text("Error changing power level", exact=True)).to_be_visible()
        page.get_by_role("button", name="OK", exact=True).click()
        assert matrix(server, alice, path) == denied
        print(f"PASS: Element {kind} overwrote Charlie's intervening 25. Revocation disabled Bob's selector but Apply sent a PUT and Synapse returned 403.", flush=True)
        page.get_by_role("button", name="Close dialog", exact=True).click()
        matrix(server, alice, path, initial)
    post(server, "logout", {}, alice)


def chatrix(alice, bob, server, workshop, until):
    sync = Event()
    sync.set()
    release = Event()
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
    owner, viewer = (app.session()["session"] for app in (alice, bob))
    lab, = [room for room in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(room) + "m.room.create").get("type") == "m.space"]

    def buttons(app=bob):
        return json.loads(app.accessible_controls())

    def status(text, app=bob):
        until(text, lambda: any(text in row for row in json.loads(app.accessible_controls("--status"))))

    def row(user, level):
        title = "Creator" if level is None else PRESETS.get(level, "Custom")
        return f"{user[1:].split(':')[0]} · {user} · {title}" + ("" if level is None else f" {level}")

    def choose(user, old, new, app=bob):
        app.press_button(row(user, old))
        if new in PRESETS:
            app.press_button(PRESETS[new])
        else:
            app.check_focused_text(str(old))
            app.xdo("key", "ctrl+a", "type", str(new))
            app.press_button("Use custom level")

    def capture(name):
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-{name}-{kind}.png")

    def stale(newer, error):
        bob.button_bounds("Apply")
        before = len(writes)
        sync.clear()
        try:
            matrix(server, owner, path, newer)
            bob.press_button("Apply")
            status(error)
            assert "Apply" not in buttons()
            assert len(writes) == before and matrix(server, viewer, path) == newer
        finally:
            sync.set()

    def exercise():
        for app in (alice, bob):
            if kind == "room":
                app.press_button("Room info")
                app.press_button("Open room settings")
            else:
                app.press_button("Lab")
                app.space_menu("Space settings")
            app.press_button("Roles & Permissions")
            for user in (ALICE, FERN):
                status(row(user, None), app)
                assert row(user, None) not in buttons(app)
            app.press_button("Show privileged members")
        status(row(ASH, 125))
        assert row(ASH, 125) not in buttons()
        choose(CHARLIE, 50, 50)
        bob.button_bounds(row(CHARLIE, 50))
        assert "Apply" not in buttons()
        choose(CHARLIE, 50, 0)
        bob.press_button("Keep pending")
        bob.button_bounds(row(CHARLIE, 50) + " → 0")
        bob.press_button("Show muted members")
        choose(ELM, 0, 50)
        bob.press_button("Keep pending")
        bob.press_button("Show privileged members")
        choose(IVY, 50, 0)
        bob.press_button("Keep pending")
        bob.button_bounds(row(IVY, 50) + " → 0")
        assert row(CHARLIE, 50) in buttons() and f"Review {CHARLIE} → 0" not in buttons()
        choose(BOB, 100, 50)
        status("explicit Administrator level of 100")
        assert "Apply" not in buttons()
        capture("warning")
        bob.press_button("Cancel")
        bob.button_bounds(row(BOB, 100))
        assert row(IVY, 50) in buttons() and f"Review {IVY} → 0" not in buttons()
        bob.press_button("Show muted members")
        bob.press_button(f"Review {ELM} → 50")
        bob.press_button("Cancel")
        bob.button_bounds(row(ELM, 0))
        bob.press_button("Show privileged members")
        choose(BOB, 100, 73)
        bob.press_button("Continue")
        status(f"Change {BOB} from 100 to Custom (73)?")
        bob.press_button("Cancel")
        bob.button_bounds(row(BOB, 100))
        assert not writes and matrix(server, owner, path) == initial
        print(f"PASS: Chatrix {kind} replaced just the privileged edit. Both cancellations restored the original without a PUT.", flush=True)

        choose(BOB, 100, 73)
        bob.press_button("Continue")
        bob.press_button("Keep pending")
        bob.press_button(f"Review {BOB} → 73")
        bob.button_bounds("Apply")
        assert not writes and matrix(server, owner, path) == initial
        capture("review")
        bob.focus_button("Apply")
        bob.xdo("key", "Return")
        status(row(BOB, 73))
        alice.button_bounds(row(BOB, 73))
        saved = changed(initial, BOB, 73)
        assert writes == [saved] and matrix(server, owner, path) == saved
        assert "Add privileged members" not in buttons()
        # With no 100, even a change to someone else needs consent. A
        # creator can set an exact value above 100 or restore an explicit 100.
        choose(ASH, 125, 137, alice)
        alice.press_button("Continue")
        alice.press_button("Apply")
        alice.button_bounds(row(ASH, 137))
        saved = changed(saved, ASH, 137)
        assert matrix(server, viewer, path) == saved
        choose(BOB, 73, 100, alice)
        alice.press_button("Apply")
        bob.button_bounds(row(BOB, 100))
        assert matrix(server, viewer, path) == changed(initial, ASH, 137)
        matrix(server, owner, path, initial)
        status(row(ASH, 125))
        print(f"PASS: {kind} Apply wrote only Bob's 73. Alice reviewed 125 to 137 without a 100 and restored Bob. Both creators stayed immutable.", flush=True)

        high = changed(initial, BOB, 125)
        matrix(server, owner, path, high)
        bob.button_bounds(row(BOB, 125))
        choose(CHARLIE, 50, 0)
        bob.button_bounds("Continue")
        bob.press_button("Cancel")
        choose(BOB, 125, 117)
        bob.press_button("Continue")
        assert matrix(server, owner, path) == high
        bob.press_button("Apply")
        bob.button_bounds(row(BOB, 117))
        assert writes == [changed(initial, BOB, 73), changed(high, BOB, 117)]
        assert matrix(server, owner, path) == changed(high, BOB, 117)
        writes.clear()
        matrix(server, owner, path, initial)
        bob.button_bounds(row(BOB, 100))
        print(f"PASS: Chatrix {kind} warned on Charlie's edit and saved exactly 117 after Continue and Apply.", flush=True)

        # A second explicit 100 arriving during Warning cancels that review.
        # Removing it before Apply must require a warning even with sync held.
        choose(BOB, 100, 50)
        bob.button_bounds("Continue")
        two_admins = changed(initial, IVY, 100)
        matrix(server, owner, path, two_admins)
        status(row(IVY, 100))
        assert {"Continue", "Apply"}.isdisjoint(buttons())
        choose(BOB, 100, 50)
        stale(initial, "review the member's role again")
        bob.button_bounds(row(IVY, 50))
        choose(CHARLIE, 50, 75)
        stale(changed(initial, CHARLIE, 25), "review the member's role again")
        bob.button_bounds(row(CHARLIE, 25))
        matrix(server, owner, path, initial)
        bob.button_bounds(row(CHARLIE, 50))
        print(f"PASS: {kind} Warning closed on a second 100. With sync held, Rust rejected removal of the other 100 and a stale target without PUT.", flush=True)

        denied = {**initial, "events": {**initial["events"], POWER: 101}}
        bob.press_button("Show muted members")
        choose(ELM, 0, 50)
        bob.press_button("Keep pending")
        bob.press_button("Show privileged members")
        choose(BOB, 100, 50)
        bob.press_button("Continue")
        bob.button_bounds("Apply")
        matrix(server, owner, path, denied)
        status(row(BOB, 100))
        assert {"Apply", "Continue", "Keep pending"}.isdisjoint(buttons())
        matrix(server, owner, path, initial)
        bob.button_bounds(row(BOB, 100))
        bob.press_button("Show muted members")
        bob.button_bounds(row(ELM, 0))
        assert f"Review {ELM} → 50" not in buttons()
        bob.press_button("Show privileged members")
        choose(BOB, 100, 50)
        bob.press_button("Continue")
        stale(denied, "your role does not permit")
        status(row(BOB, 100))
        matrix(server, owner, path, initial)
        bob.button_bounds(row(BOB, 100))
        print(f"PASS: {kind} permission loss closed active and pending reviews. Rust also rejected Apply before sync.", flush=True)

        # Revoke after the final GET, while the actual PUT is in flight.
        choose(BOB, 100, 50)
        bob.press_button("Continue")
        release.clear()
        sync.clear()
        try:
            bob.press_button("Apply")
            until("role PUT in flight", lambda: len(writes) == 1)
            assert writes[-1] == changed(initial, BOB, 50)
            matrix(server, owner, path, denied)
            release.set()
            status("403 / M_FORBIDDEN")
            assert "Apply" not in buttons() and matrix(server, viewer, path) == denied
        finally:
            release.set()
            sync.set()
        status(row(BOB, 100))
        matrix(server, owner, path, initial)
        bob.button_bounds(row(BOB, 100))
        print(f"PASS: Synapse rejected the in-flight {kind} demotion after revocation and kept 100.", flush=True)

        # An unrelated update should survive the fresh read at Apply.
        choose(CHARLIE, 50, 0)
        bob.button_bounds("Apply")
        newer = {**changed(initial, IVY, 33), "org.example.keep": {"tags": ["violet"]}}
        sync.clear()
        try:
            matrix(server, owner, path, newer)
            bob.press_button("Apply")
            bob.button_bounds(row(IVY, 33))
            expected = changed(newer, CHARLIE, 0)
            assert writes[-1] == expected and matrix(server, viewer, path) == expected
        finally:
            sync.set()
        bob.press_button("Show muted members")
        bob.button_bounds(row(CHARLIE, 0))
        assert len(writes) == 2
        print(f"PASS: {kind} Member wrote explicit 0 at default 5. Ivy's 33 and the new extension survived.", flush=True)

        # Matrix has no conditional PUT. Document what happens if a second
        # edit wins the gap after the read without revoking Bob's permission.
        choose(CHARLIE, 0, 50)
        release.clear()
        try:
            bob.press_button("Apply")
            until("role PUT in flight", lambda: len(writes) == 3)
            concurrent = changed(expected, IVY, 25)
            matrix(server, owner, path, concurrent)
            assert matrix(server, viewer, path) == concurrent
        finally:
            release.set()
        bob.button_bounds(row(ELM, 0))
        assert matrix(server, owner, path) == changed(expected, CHARLIE, 50)
        print(f"LIMIT: {kind} Synapse accepted the already-sent PUT and replaced Ivy's concurrent 25 with 33.", flush=True)

    for kind, target in (("room", workshop), ("space", lab)):
        path = state(target) + POWER
        initial = matrix(server, owner, path)
        assert initial["users_default"] == 5 and initial["org.example.keep"] == {"tags": ["lime"]}
        writes.clear()
        try:
            exercise()
            for app in (alice, bob):
                app.press_button("Back to chat")
        except Exception:
            print("Alice:", alice.accessible_controls("--text"), "Bob:", bob.accessible_controls("--text"), flush=True)
            capture("failure")
            raise

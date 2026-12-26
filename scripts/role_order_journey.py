"""Compare role overrides on the same v12 workshop and v11 Lab space."""
import json
import os
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def mxid(name):
    return f"@{name}:chatrix.test"


def state(target):
    return "rooms/" + quote(target, safe="") + "/state/"


def seed(room, space, api, login, alice, bob):
    token = alice["access_token"]
    charlie, fern = login("charlie"), login("fern")
    for target, guests in [(room, [charlie, fern]), (space, [bob, charlie])]:
        for guest in guests:
            path = quote(target, safe="")
            api("POST", "rooms/" + path + "/invite", {"user_id": guest["user_id"]}, token)
            api("POST", "join/" + path, {}, guest["access_token"])
        profile = state(target) + "m.room.member/" + quote(mxid("charlie"), safe="")
        member = api("GET", profile, token=token)
        api("PUT", profile, {**member, "displayname": "Sage"}, charlie["access_token"])
        path = state(target) + "m.room.power_levels"
        levels = api("GET", path, token=token)
        assert levels.get("users", {}) == ({} if target == room else {mxid("alice"): 100})
        levels.setdefault("users", {}).update({
            mxid("charlie"): 0, mxid("amber"): 5, mxid("-ash"): 25, mxid("_ivy"): 25,
            mxid("basil"): 75, mxid("Yarrow"): -2, mxid("elm"): -2,
        })
        levels["users_default"] = 0
        levels["events"].update({"m.room.topic": 5, "org.example.flower": 42})
        levels["org.example.keep"] = {"colors": ["red", "green"]}
        api("PUT", path, levels, token)
    for guest in (charlie, fern):
        api("POST", "logout", {}, guest["access_token"])


PRIVILEGED = ["_ivy", "-ash", "basil"]
MUTED = ["elm", "Yarrow"]


def element(page, shot):
    from playwright.sync_api import expect

    page.get_by_role("button", name="Open room settings").click()
    for kind in ("room", "space"):
        if kind == "space":
            page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
            page.get_by_role("menuitem", name="Settings", exact=True).click()
        page.get_by_role("tab", name="Roles & Permissions").click()
        above = page.get_by_role("group", name="Privileged Users", exact=True)
        below = page.get_by_role("group", name="Muted Users", exact=True)
        default = page.get_by_role("combobox", name="Default role", exact=True)
        high = PRIVILEGED + (["alice"] if kind == "space" else [])
        expect(above.locator(".mx_PowerSelector label")).to_have_text(list(map(mxid, ["amber", *high])))
        expect(below.locator(".mx_PowerSelector label")).to_have_text(list(map(mxid, MUTED)))
        default.select_option(label="Custom level")
        level = page.get_by_role("spinbutton", name="Default role", exact=True)
        level.fill("5")
        level.press("Enter")
        expect(above.locator(".mx_PowerSelector label")).to_have_text(list(map(mxid, high)))
        expect(below.locator(".mx_PowerSelector label")).to_have_text(list(map(mxid, [*MUTED, "charlie"])))
        expect(below.get_by_label(mxid("charlie")).locator("option:checked")).to_have_text("Default")
        expect(default).to_have_value("5")
        above.scroll_into_view_if_needed()
        shot(f"roles-{kind}")
        below.scroll_into_view_if_needed()
        shot(f"muted-{kind}")
        default.select_option(label="Restricted")
        expect(default).to_have_value("0")
        expect(below.locator(".mx_PowerSelector label")).to_have_text(list(map(mxid, MUTED)))
        page.get_by_role("button", name="Close dialog", exact=True).click()
        expect(default).to_be_hidden()
        print(f"PASS: Element {kind} sorted overrides at 0 and 5, moved Charlie to Muted and reset with Restricted.", flush=True)


def chatrix(alice, bob, server, workshop, until):
    sync = Event()
    sync.set()

    def delay_sync(_):
        assert sync.wait(45)

    url = matrix_proxy(server, alice.cleanup, lambda path, body: None, edit_sync=delay_sync)
    alice.cleanup.callback(sync.set)
    alice.login(server=url)
    bob.login()
    try:
        exercise(alice, bob, server, workshop, until, sync)
    except Exception:
        for app in (alice, bob):
            print(app.name, app.accessible_controls("--text"), flush=True)
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/role-{app.name}-failure.png")
        raise


def exercise(alice, bob, server, workshop, until, sync):
    owner, reader = (app.session()["session"] for app in (alice, bob))

    def buttons(app):
        return json.loads(app.accessible_controls())

    def rows(app):
        return [s for s in json.loads(app.accessible_controls("--text")) if " · @" in s and ":chatrix.test · " in s]

    def check(app, expected):
        until(f"{app.name} role order {expected}", lambda: [
            row.split(" · ")[1] for row in rows(app)] == list(map(mxid, expected)), 10)

    def capture(app, name):
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-{name}.png")

    def stale_confirmation(path, newer):
        alice.button_bounds("Confirm change")
        sync.clear()
        try:
            matrix(server, owner, path, newer)
            alice.press_button("Confirm change")
            alice.see("review")
            assert matrix(server, reader, path) == newer
        finally:
            sync.set()

    def open_room(app):
        app.press_button("Room info")
        app.press_button("Open room settings")
        app.press_button("Roles & Permissions")
        app.button_bounds("Show privileged members")

    def permissions(app):
        app.press_button("Permission levels")
        app.button_bounds("Member roles")
        app.click("Find", 26)
        app.xdo("type", "Default role")

    def change_default(target):
        path = state(target) + "m.room.power_levels"
        initial = matrix(server, reader, path)
        assert initial["users_default"] == 0 and mxid("bob") not in initial["users"]
        assert initial["users"][mxid("charlie")] == 0 and initial["events"]["org.example.flower"] == 42
        assert initial["org.example.keep"] == {"colors": ["red", "green"]}
        topic = state(target) + "m.room.topic"
        try:
            matrix(server, reader, topic, {"topic": "Denied"})
            raise AssertionError("Bob could already change the topic at zero")
        except HTTPError as e:
            assert e.code == 403
        permissions(alice)
        alice.press_button("Default role · Member 0")
        alice.check_focused_text("0")
        alice.xdo("type", "5")
        alice.check_focused_text("5")
        alice.press_button("Use custom level")
        alice.button_bounds("Confirm change")
        assert matrix(server, reader, path) == initial
        alice.press_button("Confirm change")
        alice.button_bounds("Default role · Member 5")
        updated = {**initial, "users_default": 5}
        assert matrix(server, reader, path) == updated
        matrix(server, reader, topic, {"topic": "Clover"})
        assert matrix(server, owner, topic)["topic"] == "Clover"
        return updated

    def check_default(app):
        app.press_button("Show all members")
        until("inherited and assigned roles", lambda: {
            f"bob · {mxid('bob')} · Custom 5 (inherited)",
            f"Sage · {mxid('charlie')} · Member 0",
            f"amber · {mxid('amber')} · Custom 5",
        } <= set(rows(app)))
        assert "Add privileged members" not in buttons(app)
        permissions(app)
        until("read-only default", lambda: "Default role · Member 5" in json.loads(app.accessible_controls("--status")))
        assert "Default role · Member 5" not in buttons(app)

    for app in (alice, bob):
        open_room(app)
        creators = [f"{name} · {mxid(name)} · Creator" for name in ("alice", "fern")]
        assert set(creators) <= set(rows(app)) and set(creators).isdisjoint(buttons(app))
        app.press_button("Show privileged members")
        check(app, ["amber", *PRIVILEGED])
        app.press_button("Show muted members")
        check(app, MUTED)
    assert "Add privileged members" not in buttons(bob)
    print("PASS: Chatrix ordered both lists for the creator and a reader. Both v12 creators stayed read-only in All.", flush=True)
    room_levels = change_default(workshop)
    check(bob, [*MUTED, "charlie"])
    capture(bob, "muted-room")
    bob.press_button("Show privileged members")
    check(bob, PRIVILEGED)
    capture(bob, "roles-room")
    check_default(bob)
    print("PASS: the default changed to 5 on Synapse. Bob's open lists followed Charlie's zero and Amber's five.", flush=True)

    path = state(workshop) + "m.room.power_levels"
    alice.press_button("Member roles")
    alice.press_button("Show muted members")
    check(alice, [*MUTED, "charlie"])
    alice.click("Find", 26)
    alice.xdo("type", "sAGe")
    check(alice, ["charlie"])
    alice.press_button("Show privileged members")
    check(alice, [])
    updated = {**room_levels, "users": {**room_levels["users"], mxid("charlie"): 25, mxid("dawn"): 25}}
    matrix(server, owner, path, updated)
    check(alice, ["charlie"])
    alice.click("Find", 26)
    alice.xdo("key", "ctrl+a", "type", "CHATRIX.TEST")
    check(alice, ["_ivy", "-ash", "charlie", "dawn", "basil"])
    alice.press_button(f"Sage · {mxid('charlie')} · Custom 25")
    alice.press_button("Member")
    alice.press_button("Continue")
    alice.press_button("Apply")
    check(alice, ["_ivy", "-ash", "dawn", "basil"])
    assert matrix(server, reader, path) == {**room_levels, "users": {**room_levels["users"], mxid("dawn"): 25}}
    matrix(server, owner, path, room_levels)
    check(alice, PRIVILEGED)
    print("PASS: a name filter followed Sage's live promotion. Searching by ID kept the tie order. Member wrote explicit zero at default 5.", flush=True)

    alice.press_button("Add privileged members")
    alice.xdo("type", "chatrix.test")
    alice.button_bounds("bob · " + mxid("bob"))
    assert not any(mxid(name) in s for s in buttons(alice) for name in ("alice", "fern"))
    alice.press_button("bob · " + mxid("bob"))
    alice.press_button("Moderator")
    alice.press_button("Apply role")
    muted = {**room_levels, "users": {**room_levels["users"], mxid("bob"): -1}}
    stale_confirmation(path, muted)
    alice.button_bounds("Remove " + mxid("bob") + " from selection")
    until("Bob's reviewed level changed", lambda: alice.accessible_controls("--can-press", "Apply role").strip() == "false")
    alice.press_button("Back to members")
    alice.press_button("Show muted members")
    check(alice, [*MUTED, "bob", "charlie"])
    assert matrix(server, reader, path) == muted
    print("PASS: neither creator could be selected. Rust rejected the stale promotion with sync held. On release the mute disabled Apply and kept Bob selected.", flush=True)

    assigned = {**room_levels, "users": {**room_levels["users"], mxid("charlie"): 5}}
    matrix(server, owner, path, assigned)
    check(alice, MUTED)
    alice.press_button("Add privileged members")
    alice.xdo("type", "charlie")
    alice.press_button("Sage · " + mxid("charlie"))
    alice.press_button("Moderator")
    alice.press_button("Apply role")
    stale_confirmation(path, {**assigned, "users_default": 10})
    alice.press_button("Back to members")
    check(alice, [*MUTED, "amber", "charlie"])
    print("PASS: raising the default to 10 protected Charlie's explicit 5 from an earlier grant before sync.", flush=True)

    limited = {**room_levels, "users": {**room_levels["users"], mxid("bob"): 10},
               "events": {**room_levels["events"], "m.room.power_levels": 10}}
    matrix(server, owner, path, limited)
    bob.press_button("Default role · Member 5")
    assert {"Moderator", "Administrator"}.isdisjoint(buttons(bob))
    bob.press_button("Restricted")
    bob.button_bounds("Confirm change")
    matrix(server, owner, path, room_levels)
    until("revoked edit closed confirmation", lambda: "Default role · Member 5" in json.loads(bob.accessible_controls("--status")))
    assert "Confirm change" not in buttons(bob) and matrix(server, reader, path) == room_levels
    matrix(server, owner, path, {**limited, "users_default": 50})
    until("default exceeds Bob's level", lambda: "Default role · Moderator 50" in json.loads(bob.accessible_controls("--status")))
    assert "Default role · Moderator 50" not in buttons(bob)
    matrix(server, owner, path, room_levels)
    until("restored default", lambda: "Default role · Member 5" in json.loads(bob.accessible_controls("--status")))
    print("PASS: Bob could only choose levels up to 10. Revocation cancelled his review, and a default of 50 stayed read-only.", flush=True)

    for app in (alice, bob):
        app.press_button("Back to chat")
        app.press_button("Lab")
        app.button_bounds("Open space menu")
    selection = alice.data / alice.session()["store"] / "selection.json"
    lab = until("Lab selected", lambda: (s := json.loads(selection.read_text())["space"]).startswith("!") and s)
    alice.space_menu("Space settings")
    alice.press_button("Roles & Permissions")
    alice.press_button("Show privileged members")
    check(alice, ["amber", *PRIVILEGED, "alice"])
    space_levels = change_default(lab)
    space_path = state(lab) + "m.room.power_levels"
    alice.press_button("Default role · Member 5")
    alice.press_button("Restricted")
    stale_confirmation(space_path, {**space_levels, "users_default": 50})
    alice.button_bounds("Default role · Moderator 50")
    matrix(server, owner, space_path, space_levels)
    alice.button_bounds("Default role · Member 5")
    alice.press_button("Member roles")
    check(alice, [*PRIVILEGED, "alice"])
    capture(alice, "roles-space")
    bob.space_menu("Space settings")
    bob.press_button("Roles & Permissions")
    bob.press_button("Show muted members")
    check(bob, [*MUTED, "charlie"])
    capture(bob, "muted-space")
    check_default(bob)
    assert matrix(server, reader, path) == room_levels
    assert matrix(server, reader, space_path) == space_levels
    print("PASS: Lab's explicit admin sorted last. Bob inherited 5 and gained topic access in both targets. Both events retained all unrelated fields.", flush=True)

"""Compare grants to two members called Sage on the same pair of v12 targets."""
import json
import os
import subprocess
from threading import Event
from urllib.parse import quote

from admin_warning_journey import BOB, CHARLIE, ELM, IVY, POWER, changed
from devtools_journey import matrix
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import post


MINT = mxid("mint")


def seed(room, space, api, login, alice, bob):
    token = alice["access_token"]
    guests = [login(name) for name in ("charlie", "mint", "fern", "iris", "reed", "rose", "rue")]
    names = {CHARLIE: "Sage", MINT: "Sage", mxid("reed"): CHARLIE[1:], mxid("rose"): "absent:chatrix.test"}
    for target in (room, space):
        for guest in guests + ([bob] if target == space else []):
            user, key = guest["user_id"], guest["access_token"]
            path = quote(target, safe="")
            api("POST", "rooms/" + path + "/invite", {"user_id": user}, token)
            api("POST", "join/" + path, {}, key)
            if user in names:
                profile = state(target) + "m.room.member/" + quote(user, safe="")
                member = api("GET", profile, token=key)
                api("PUT", profile, {**member, "displayname": names[user]}, key)
        path = state(target) + POWER
        levels = api("GET", path, token=token)
        levels.update(users_default=5, users={BOB: 100, CHARLIE: -2, IVY: 50, ELM: 0})
        levels["events"].update({POWER: 100, "org.example.flower": 42})
        levels["org.example.keep"] = {"tags": ["lime"]}
        api("PUT", path, levels, token)
    for guest in guests:
        api("POST", "logout", {}, guest["access_token"])


def grant(levels):
    return changed(changed(levels, CHARLIE, 37), MINT, 37)


def element(page, server, session, shot):
    from playwright.sync_api import expect

    assert subprocess.check_output(["fc-match", "-f", "%{family}", "Noto Sans"], text=True) == "Noto Sans"
    workshop = os.environ["CHATRIX_TEST_ROOM"]
    lab = page.evaluate("window.mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Lab').roomId")
    page.get_by_role("button", name="Open room settings").click()
    for kind, target in (("room", workshop), ("space", lab)):
        if kind == "space":
            page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
            page.get_by_role("menuitem", name="Settings", exact=True).click()
        page.get_by_role("tab", name="Roles & Permissions").click()
        path = state(target) + POWER
        initial = matrix(server, session, path)
        group = page.get_by_role("group", name="Add privileged users", exact=True)
        search = group.get_by_role("textbox")
        level = group.get_by_role("spinbutton", name="Power level")
        apply = group.get_by_role("button", name="Apply")

        def result(user):
            return group.locator(".mx_AutocompleteInput_suggestion").filter(has_text=user)

        remove = group.locator(".mx_AutocompleteInput_editor_selection_remove_button")

        expect(level).to_have_value("5")
        expect(apply).to_be_disabled()
        search.click()
        expect(group.locator(".mx_AutocompleteInput_matches")).to_have_count(0)
        search.press_sequentially("sAGe")
        for user in (CHARLIE, MINT):
            expect(result(user)).to_have_text("Sage" + user)
        expect(group.locator(".mx_AutocompleteInput_suggestion")).to_have_count(2)
        print(f"Element {kind} suggestion: {result(MINT).bounding_box()}", flush=True)
        shot(f"privileged-{kind}")
        search.press("ArrowDown")
        search.press("Enter")
        expect(apply).to_be_disabled()
        result(MINT).click()
        expect(search).to_be_focused()
        expect(search).to_have_value("")
        mint_button = remove.element_handle()
        search.press_sequentially("@charlie")
        expect(result(MINT)).to_have_count(0)
        result(CHARLIE).click()
        search.press("Backspace")
        expect(remove).to_have_count(1)
        assert mint_button.is_visible()
        remove.click()
        expect(apply).to_be_disabled()
        for user in (MINT, CHARLIE):
            search.press_sequentially("Sage")
            result(user).click()
        for value in ("101", "37"):
            level.fill(value)
            level.press("Enter")
            assert matrix(server, session, path) == initial
            with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
                apply.click()
            if value == "101":
                assert put.value.status == 403
                page.get_by_role("button", name="OK", exact=True).click()
                expect(level).to_have_value(value)
                expect(remove).to_have_count(2)
        assert put.value.ok
        expect(level).to_have_value("5")
        expect(apply).to_be_disabled()
        expect(group.locator(".mx_AutocompleteInput_editor_selection")).to_have_count(0)
        saved = matrix(server, session, path)
        assert saved["users"] == grant(initial)["users"] and saved["org.example.keep"] == initial["org.example.keep"]
        shot(f"privileged-reset-{kind}")
        page.get_by_role("button", name="Close dialog", exact=True).click()
        matrix(server, session, path, initial)
        print(f"PASS: Element {kind} kept both Sage picks and 101 after 403. Applying 37 reset the picker to 5.", flush=True)


def chatrix(alice, bob, server, workshop, until):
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
    owner, reader = (app.session()["session"] for app in (alice, bob))
    lab, = [room for room in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(room) + "m.room.create").get("type") == "m.space"]

    def buttons():
        return json.loads(bob.accessible_controls())

    def status(text):
        until(text, lambda: any(text in s for s in json.loads(bob.accessible_controls("--status"))), 12)

    def enabled(action, expected):
        until(action, lambda: bob.accessible_controls("--can-press", action).strip() == json.dumps(expected), 10)

    def capture(name):
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-{name}-{kind}.png")

    def click(name):
        x, y, w, h = bob.button_bounds(name)
        assert 0 <= y < 740 and x + w <= 1120
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)

    def result(user):
        return "Sage · " + user

    def remove(user):
        return "Remove " + user + " from selection"

    def review():
        bob.press_button("Apply role")
        status(f"Change {MINT} from 5, {CHARLIE} from -2 to Custom (37)?")
        bob.button_bounds("Confirm change")

    def check_picks():
        status("2 selected")
        assert {remove(MINT), remove(CHARLIE)} <= set(buttons())

    def check_input(value):
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"", env=bob.env, check=True)
        bob.check_focused_text(value)

    def power(value):
        bob.focus_button("Apply role")
        bob.xdo("key", "shift+Tab")
        check_input(value)

    def exercise():
        if kind == "room":
            bob.press_button("Room info")
            bob.press_button("Open room settings")
        else:
            bob.press_button("Lab")
            bob.space_menu("Space settings")
        bob.press_button("Roles & Permissions")
        for row, choice in [(f"ivy · {IVY} · Moderator 50", "Member"), (f"elm · {ELM} · Member 0", "Moderator")]:
            bob.press_button(row)
            bob.press_button(choice)
            bob.press_button("Keep pending")
        bob.press_button("Add privileged members")
        status("0 selected")
        enabled("Apply role", False)
        bob.xdo("type", "chatrix.test")
        status("1 of 5:")
        bob.xdo("key", "ctrl+a")
        bob.xdo("type", mxid("absent"))
        status("No matching members")
        bob.xdo("key", "Return")
        enabled("Apply role", False)
        bob.xdo("key", "ctrl+a")
        bob.xdo("type", "sAGe")
        status("1 of 2: " + result(CHARLIE))
        print(f"Chatrix {kind} suggestion: {bob.button_bounds(result(MINT))}", flush=True)
        capture("privileged")
        bob.xdo("key", "Up")
        status("2 of 2: " + result(MINT))
        bob.xdo("key", "Escape")
        until("suggestions hidden", lambda: result(MINT) not in buttons())
        bob.xdo("key", "Down", "Down", "Return")
        bob.button_bounds(remove(MINT))
        bob.xdo("type", CHARLIE)
        status("1 of 1: " + result(CHARLIE))
        assert result(MINT) not in buttons() and remove(MINT) in buttons()
        click(result(CHARLIE))
        check_picks()
        bob.xdo("type", "mint")
        status("1 of 1: " + result(MINT))
        assert bob.accessible_controls("--pressed", result(MINT)).strip() == "true"
        click(remove(CHARLIE))
        status("1 selected")
        assert remove(MINT) in buttons() and result(MINT) in buttons()
        bob.xdo("key", "Return")
        status("0 selected")
        enabled("Apply role", False)
        for user in (MINT, CHARLIE):
            bob.xdo("type", "Sage")
            bob.press_button(result(user))
            bob.button_bounds(remove(user))
        bob.xdo("key", "BackSpace")
        status("1 selected")
        assert remove(MINT) in buttons() and remove(CHARLIE) not in buttons()
        bob.xdo("type", CHARLIE)
        bob.xdo("key", "Return")
        check_picks()
        bob.xdo("type", "iris")
        status("1 of 1: iris · " + mxid("iris"))
        power("5")
        bob.xdo("type", "101")
        bob.press_button("Apply role")
        status("within your permissions")
        power("101")
        bob.xdo("type", "37")
        review()
        bob.press_button("Cancel")
        check_picks()
        check_input("iris")
        power("37")
        assert not writes and matrix(server, owner, path) == initial
        print(f"PASS: Chatrix {kind} identified both Sage rows, toggled and removed hidden picks and kept 37 on Cancel.", flush=True)

        # Charlie is still eligible at 0, but Bob reviewed -2. Neither pick
        # should change until the reviewed levels are current again.
        sync.clear()
        for value, error in [(0, "review the member's role again"), (25, "already has a privileged role")]:
            review()
            newer = changed(initial, CHARLIE, value)
            matrix(server, owner, path, newer)
            bob.press_button("Confirm change")
            status(error)
            check_picks()
            assert not writes and matrix(server, reader, path) == newer
        review()
        reduced = {**changed(initial, BOB, 37), "events": {**initial["events"], POWER: 37}}
        matrix(server, owner, path, reduced)
        bob.press_button("Confirm change")
        status("your power level changed")
        check_picks()
        assert not writes and matrix(server, reader, path) == reduced
        review()
        newer = {**initial, "org.example.keep": {"tags": ["violet"]}}
        matrix(server, owner, path, newer)
        release.clear()
        bob.focus_button("Confirm change")
        bob.xdo("key", "Return")
        until("one PUT pending", lambda: len(writes) == 1)
        enabled("Confirm change", False)
        assert matrix(server, reader, path) == newer
        release.set()
        status("0 selected")
        enabled("Apply role", False)
        assert "iris · " + mxid("iris") not in buttons()
        assert writes == [grant(newer)] and matrix(server, owner, path) == grant(newer)
        sync.set()
        capture("privileged-reset")
        bob.xdo("type", "Sage")
        status("No matching members")
        bob.focus_button("Member")
        bob.xdo("key", "Tab", "Tab", "Tab")
        check_input("5")
        bob.press_button("Back to members")
        bob.button_bounds(f"Sage · {MINT} · Custom 37")
        for user, old, value, title in ((IVY, 50, 0, "Member"), (ELM, 0, 50, "Moderator")):
            bob.press_button(f"Review {user} → {value}")
            status(f"Change {user} from {old} to {title} ({value})?")
            bob.press_button("Keep pending")
        assert writes == [grant(newer)]
        print(f"PASS: {kind} rejected a stale level and a promotion before PUT. One confirmed grant kept the newer extension and both pending edits. Reset to 5.", flush=True)

        matrix(server, owner, path, initial)
        bob.button_bounds(f"Sage · {CHARLIE} · Custom -2")
        bob.press_button("Add privileged members")
        for user in (MINT, CHARLIE):
            bob.xdo("type", "Sage")
            bob.press_button(result(user))
            bob.button_bounds(remove(user))
        bob.xdo("type", "iris")
        status("1 of 1: iris · " + mxid("iris"))
        power("5")
        bob.xdo("type", "37")
        denied = {**initial, "events": {**initial["events"], POWER: 101}}
        # A live change cancels the review. Return focus to the search field
        # if it is still editable, otherwise to Back.
        for levels, editable in [(changed(initial, CHARLIE, 25), True), (denied, False)]:
            review()
            bob.focus_button("Confirm change")
            matrix(server, owner, path, levels)
            enabled("Apply role", False)
            check_picks()
            if editable:
                check_input("iris")
            else:
                assert "Back to General" in json.loads(bob.accessible_controls("--focused"))
            matrix(server, owner, path, initial)
            enabled("Apply role", True)
        sync.clear()
        review()
        matrix(server, owner, path, denied)
        bob.press_button("Confirm change")
        status("your role does not permit")
        check_picks()
        assert len(writes) == 1 and matrix(server, reader, path) == denied
        matrix(server, owner, path, initial)
        review()
        release.clear()
        bob.press_button("Confirm change")
        until("second PUT pending", lambda: len(writes) == 2)
        matrix(server, owner, path, denied)
        release.set()
        status("403 / M_FORBIDDEN")
        check_picks()
        check_input("iris")
        power("37")
        assert writes[1] == grant(initial) and matrix(server, reader, path) == denied
        sync.set()
        status("no longer have permission")
        enabled("Apply role", False)
        check_picks()
        capture("privileged-rejected")
        matrix(server, owner, path, initial)
        enabled("Apply role", True)
        review()
        sync.clear()
        post(server, "rooms/" + quote(target, safe="") + "/kick", {"user_id": CHARLIE}, owner)
        bob.press_button("Confirm change")
        status("review membership for " + CHARLIE)
        check_picks()
        assert len(writes) == 2 and matrix(server, reader, path) == initial
        sync.set()
        enabled("Apply role", False)
        bob.press_button(remove(CHARLIE))
        enabled("Apply role", True)
        power("37")
        print(f"PASS: {kind} denied grants before and during PUT. Picks and 37 survived 403. Removing Charlie on Synapse blocked the whole grant before sync.", flush=True)

    for kind, target in (("room", workshop), ("space", lab)):
        path = state(target) + POWER
        initial = matrix(server, owner, path)
        writes.clear()
        try:
            exercise()
        except Exception:
            capture("privileged-failure")
            print(bob.accessible_controls("--text"), bob.accessible_controls("--focused"), flush=True)
            raise
        finally:
            release.set()
            sync.set()
        bob.press_button("Back to chat")

"""Compare General leave warnings and the exact joined room IDs on Synapse."""
import json
import os
from threading import Event
from urllib.parse import quote

from devtools_journey import matrix
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import post


POWER = "m.room.power_levels"
ALICE, BOB = mxid("alice"), mxid("bob")
ROOMS = {"Encrypted workshop": ("not public", "only administrator"),
         "Outside space": ("only person",), "Twin": ("not public",), "Maple": ("only moderator",)}
WARNINGS = ("only person", "not public", "only administrator", "only moderator", "only admin of this space",
            "only admin of some", "re-invited")


def seed(api, tokens, lab):
    def create(name, levels, space=False):
        room = api("POST", "createRoom", {
            "name": name, "room_version": "11", "invite": [BOB],
            "creation_content": {"type": "m.space"} if space else {},
            "preset": "private_chat" if name == "Twin" else "public_chat",
            "power_level_content_override": {"users": levels},
        }, tokens[0])["room_id"]
        api("POST", "join/" + quote(room, safe=""), {}, tokens[1])
        return room

    tied = {ALICE: 100, BOB: 100}
    garden = create("Garden", tied, True)
    twin = create("Twin", tied)
    maple = create("Maple", {ALICE: 100})
    levels = api("GET", state(maple) + POWER, token=tokens[0])
    api("PUT", state(maple) + POWER, {**levels, "users": {ALICE: 50}}, tokens[0])
    for parent, child in ((garden, lab), (garden, twin), (lab, maple)):
        api("PUT", state(parent) + "m.space.child/" + quote(child, safe=""), {"via": ["chatrix.test"]}, tokens[0])


def targets(server, session):
    return {matrix(server, session, state(room) + "m.room.name")["name"]: room
            for room in matrix(server, session, "joined_rooms")["joined_rooms"]}


def check(client, name, text, expected):
    found = {warning for warning in WARNINGS if warning in text}
    assert found == set(expected), (name, found, text)
    print(client, name, sorted(found), flush=True)


def element(page, server, session, shot):
    from playwright.sync_api import expect

    ids = targets(server, session)
    joined = lambda: set(matrix(server, session, "joined_rooms")["joined_rooms"])
    before = joined()
    for name, warnings in ROOMS.items():
        page.evaluate("id => location.hash = '/room/' + id", ids[name])
        expect(page.locator(".mx_RoomHeader")).to_contain_text(name)
        page.get_by_role("button", name="Open room settings").click()
        settings = page.locator(".mx_RoomSettingsDialog")
        settings.get_by_role("button", name="Leave room", exact=True).click()
        review = page.locator(".mx_QuestionDialog")
        check("Element", name, review.inner_text(), warnings)
        shot("leave-" + name)
        review.get_by_role("button", name="Cancel", exact=True).click()
        expect(review).to_be_hidden()
        assert joined() == before
        if name == "Maple":
            settings.get_by_role("button", name="Leave room", exact=True).click()
            review.get_by_role("button", name="Leave", exact=True).click()
            page.wait_for_function("id => window.mxMatrixClientPeg.get().getRoom(id)?.getMyMembership() !== 'join'",
                                   arg=ids[name])
            assert joined() == before - {ids[name]}
            expect(review).to_be_hidden()
            if settings.is_visible():
                settings.focus()
                page.keyboard.press("Escape")
            expect(settings).to_be_hidden()
            post(server, "join/" + quote(ids[name], safe=""), {}, session)
            page.wait_for_function("id => window.mxMatrixClientPeg.get().getRoom(id)?.getMyMembership() === 'join'",
                                   arg=ids[name])
        elif settings.is_visible():
            page.keyboard.press("Escape")
        expect(settings).to_be_hidden()
    print("PASS: Element cancelled four General reviews, then left only Maple. Restored Maple.", flush=True)

    for name in ("Lab", "Garden"):
        page.keyboard.press("Control+k")
        picker = page.locator(".mx_SpotlightDialog")
        picker.get_by_role("textbox").fill(name)
        picker.locator(".mx_SpotlightDialog_option").filter(has_text=name).first.locator(
            ".mx_SpotlightDialog_option--menu").click()
        page.get_by_role("menuitem", name="Settings", exact=True).click()
        settings = page.locator(".mx_SpaceSettingsDialog")
        settings.get_by_role("button", name="Leave Space", exact=True).click()
        review = page.locator(".mx_LeaveSpaceDialog")
        check("Element", name, review.inner_text(), ("re-invited", "only admin of this space") if name == "Lab" else ())
        shot("leave-" + name)
        if name == "Lab":
            review.get_by_role("button", name="Cancel", exact=True).click()
            expect(review).to_be_hidden()
            page.keyboard.press("Escape")
            expect(settings).to_be_hidden()
            assert joined() == before
            continue
        review.get_by_text("Leave some rooms", exact=True).click()
        for child in ("Twin", "Maple", "Twin"):
            review.locator(f'li[aria-label="{child}"] input').press("Space")
            count = review.locator("input[type=checkbox]:checked").count()
            check("Element", f"{child} ({count})", review.inner_text(),
                  ("only admin of some",) if review.locator('li[aria-label="Maple"] input:checked').count() else ())
        expect(review.locator('li[aria-label="Maple"] input')).to_be_checked()
        expect(review.locator('li[aria-label="Twin"] input')).not_to_be_checked()
        expect(review).to_contain_text("only admin of some")
        shot("leave-selected")
        review.get_by_role("button", name="Leave space", exact=True).click()
        page.wait_for_function("ids => ids.every(id => window.mxMatrixClientPeg.get().getRoom(id)?.getMyMembership() !== 'join')",
                               arg=[ids["Garden"], ids["Maple"]])
        assert joined() == before - {ids["Garden"], ids["Maple"]}
        for target in ("Garden", "Maple"):
            post(server, "join/" + quote(ids[target], safe=""), {}, session)
        assert joined() == before
        print("PASS: Element left Garden and nested Maple. Lab, Twin and the workshop stayed joined.", flush=True)


def chatrix(app, server, until, cleanup):
    holding, release, refuse = Event(), Event(), Event()
    offline = Event()
    leaves, sends = [], []

    def intercept(path, body):
        if path.endswith("/sync") and offline.is_set():
            return {"errcode": "M_UNKNOWN", "error": "Sync unavailable"}
        if "/send/m.room.message/" in path:
            word = json.loads(body).get("body")
            sends.append(word)
            if word == "Sprout":
                holding.set()
                assert release.wait(45)
        if path.endswith("/leave"):
            leaves.append(path)
            if refuse.is_set():
                return 403, {"errcode": "M_FORBIDDEN", "error": "Test refusal"}

    proxy = matrix_proxy(server, cleanup, intercept)
    cleanup.callback(release.set)
    app.login(server=proxy)
    app.press_button("Close")
    session = app.session()["session"]
    ids = targets(server, session)
    joined = lambda: set(matrix(server, session, "joined_rooms")["joined_rooms"])
    before = joined()
    selection = app.data / app.session()["store"] / "selection.json"
    statuses = lambda: json.loads(app.accessible_controls("--status"))

    def open_room(name):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", name)
        app.press_button("Open " + name)
        until(name, lambda: app.selected() == ids[name])
        app.button_bounds("Room info: " + name)

    previous = None

    def review(space=False):
        nonlocal previous
        previous = json.loads(selection.read_text())
        if space:
            app.space_menu("Space settings")
            app.button_bounds("Change space picture")
        else:
            app.press_button("Open room settings")
            app.button_bounds("Room addresses")
        app.xdo("mousemove", "--window", app.window, 560, 580, "click", "--repeat", 14, 5)
        app.press_button("Leave space" if space else "Leave room")
        app.button_bounds("Confirm leave")

    def compare(name, expected):
        check("Chatrix", name, " ".join(statuses()), expected)
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-{name}.png")

    def cancel():
        app.press_button("Cancel")
        app.press_button("Back to chat")
        app.button_bounds("Open room settings")
        assert json.loads(selection.read_text()) == previous and joined() == before and not leaves

    for name, warnings in ROOMS.items():
        if app.selected() != ids[name]:
            open_room(name)
        app.type_room_draft("FernDraft")
        review()
        compare(name, warnings)
        cancel()
        app.see("FernDraft", left=440)
    print("PASS: General cancelled all four room reviews and kept FernDraft in each.", flush=True)

    # Change another member's power after opening the review.
    open_room("Encrypted workshop")
    review()
    path = state(ids["Encrypted workshop"]) + POWER
    levels = matrix(server, session, path)
    matrix(server, session, path, {**levels, "users": {**levels.get("users", {}), BOB: 50}})
    app.press_button("Confirm leave")
    until("stale power review", lambda: any("changed" in s for s in statuses()))
    cancel()
    app.see("FernDraft", left=440)
    app.press_button("Garden")
    until("Garden selected", lambda: json.loads(selection.read_text())["space"] == ids["Garden"])
    app.press_button("Expand spaces")
    app.press_button("Expand Garden")
    app.press_button("Lab")
    until("Lab selected", lambda: json.loads(selection.read_text())["space"] == ids["Lab"])
    app.press_button("Collapse spaces")
    review(True)
    compare("Lab", ("re-invited", "only admin of this space"))
    cancel()
    app.see("FernDraft", left=440)
    app.press_button("Garden")
    until("Garden reselected", lambda: json.loads(selection.read_text())["space"] == ids["Garden"])

    def choose():
        review(True)
        compare("Garden", ())
        app.press_button("Choose rooms")
        app.press_button("Twin")
        app.button_bounds("✓ Twin")
        compare("Twin selected", ())
        app.press_button("Maple")
        app.button_bounds("✓ Maple")
        compare("Maple selected", ("only admin of some",))
        app.press_button("✓ Twin")
        app.button_bounds("Twin")

    choose()
    cancel()
    app.see("FernDraft", left=440)
    print("PASS: cancelled Lab and Garden with the workshop draft and both selections unchanged.", flush=True)
    choose()
    bob = post(server, "login", {"type": "m.login.password", "user": "bob", "password": "chatrix-test-password"})
    maple = ids["Maple"]
    post(server, "rooms/" + quote(maple, safe="") + "/leave", {}, bob)
    app.press_button("Confirm leave")
    until("changed child membership", lambda: any("changed" in s for s in statuses()))
    cancel()
    post(server, "join/" + quote(maple, safe=""), {}, bob)
    print("PASS: a role change and Bob leaving a checked child each stopped confirmation before any leave.", flush=True)

    app.press_button("Maple")
    until("Maple selected", lambda: app.selected() == maple)
    app.type_message("")
    app.xdo("key", "ctrl+a", "type", "Sprout")
    app.xdo("key", "Return")
    assert holding.wait(10)
    app.press_button("Encrypted workshop")
    app.see("FernDraft", left=440)
    review(True)
    app.press_button("All")
    app.press_button("Confirm leave")
    until("blocked batch", lambda: any("Unsent messages in Maple" in s for s in statuses()), 5)
    cancel()
    release.set()
    path = "rooms/" + quote(maple, safe="") + "/messages?dir=b"
    until("Sprout delivered once", lambda: sum(e["content"].get("body") == "Sprout"
          for e in matrix(server, bob, path)["chunk"]) == 1)
    choose()
    refuse.set()
    app.press_button("Confirm leave")
    until("child refusal", lambda: any("could not leave Maple" in s for s in statuses()))
    assert len(leaves) == 1 and joined() == before
    print("PASS: refusing the Maple leave stopped the batch before Garden. Both remained joined.", flush=True)
    refuse.clear()
    leaves.clear()
    app.press_button("Confirm leave")
    until("only Garden and nested Maple left", lambda: joined() == before - {ids["Garden"], maple})
    until("left space deselected", lambda: not json.loads(selection.read_text())["space"])
    assert len(leaves) == 2 and app.selected() == ids["Encrypted workshop"]
    app.see("FernDraft", left=440)
    print("PASS: held Sprout blocked the full batch. After delivery Chatrix left Garden and Maple only.", flush=True)
    open_room("Outside space")
    offline.set()
    until("queue paused", lambda: "Offline" in statuses(), timeout=50)
    app.type_message("")
    app.xdo("key", "ctrl+a", "type", "Clover")
    app.xdo("key", "Return")
    app.see("Clover", left=440)
    review()
    app.press_button("Confirm leave")
    until("paused queue refused leave", lambda: any("Unsent messages in Outside space" in s for s in statuses()), 5)
    assert len(leaves) == 2 and "Clover" not in sends and joined() == before - {ids["Garden"], maple}
    app.press_button("Cancel")
    app.press_button("Back to chat")
    offline.clear()
    path = "rooms/" + quote(ids["Outside space"], safe="") + "/messages?dir=b"
    until("queued Clover delivered", lambda: any(e["content"].get("body") == "Clover"
          for e in matrix(server, session, path)["chunk"]))
    assert sends.count("Clover") == 1
    print("PASS: the paused queue blocked leave. Reconnecting sent Clover once.", flush=True)
    review()
    app.press_button("Confirm leave")
    until("confirmed room leave", lambda: joined() == before - {ids["Garden"], maple, ids["Outside space"]})
    print("PASS: Confirm leave from General removed only Outside space.", flush=True)

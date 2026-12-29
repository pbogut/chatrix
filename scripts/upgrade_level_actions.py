"""Use separate Synapse rooms for Advanced upgrades and stale reviews."""
import json
from urllib.error import HTTPError
from urllib.parse import quote, unquote

from playwright.sync_api import expect

from devtools_journey import matrix
from message_levels_journey import permissions, threshold
from permission_defaults_journey import BOB, OUTPUT, buttons, review, row
from role_order_journey import state
from unban_permissions_journey import POWER, post


RULE = "m.room.tombstone"
JOIN = "m.room.join_rules"
LABEL = "Upgrade room"


def unchanged(server, owner, room):
    try:
        matrix(server, owner, state(room) + RULE)
    except HTTPError as error:
        assert error.code == 404 and json.load(error)["errcode"] == "M_NOT_FOUND"
    else:
        raise AssertionError(f"unexpected replacement in {room}")


def replacement(server, member, room, target):
    tombstone = matrix(server, member, state(room) + RULE + "?format=event")
    new = tombstone["content"]["replacement_room"]
    assert new != room and tombstone["sender"] == member["user_id"]
    create = matrix(server, member, state(new) + "m.room.create")
    assert create["room_version"] == target
    previous = create["predecessor"]
    assert previous["room_id"] == room
    if "event_id" in previous:
        assert previous["event_id"] == tombstone["event_id"]
    print(f"PASS: {room} {tombstone['event_id']} -> {new} v{target}, predecessor {previous}", flush=True)
    return new


def element(page, server, owner, member, create, target):
    upgrade = page.get_by_role("button", name="Upgrade this room to the recommended room version", exact=True)
    confirm = page.get_by_role("button", name="Upgrade this room to version " + target, exact=True)
    requests = []

    def observe(request):
        if request.method == "POST" and request.url.endswith("/upgrade"):
            requests.append((unquote(request.url.split("/")[-2]), request.post_data_json["new_version"]))

    page.on("request", observe)
    for name, level in (("Orchard", 51), ("Juniper", 50)):
        room, _ = create(name, level=level)
        page.wait_for_function("room => window.mxMatrixClientPeg.get().getRoom(room)?.getMyMembership() === 'join'",
                               arg=room)
        page.evaluate("id => location.hash = '/room/' + id", room)
        page.wait_for_function("name => document.querySelector('.mx_RoomHeader')?.innerText.includes(name)", arg=name)
        page.get_by_role("button", name="Open room settings").click()
        page.get_by_role("tab", name="Advanced", exact=True).click()
        upgrade.click()
        expect(confirm).to_be_visible()
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(confirm).to_be_hidden()
        assert not requests
        unchanged(server, owner, room)
        upgrade.click()
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/upgrade")) as response:
            confirm.click()
        result = response.value
        assert requests == [(room, target)]
        requests.clear()
        if level == 51:
            assert result.status == 403 and result.json()["errcode"] == "M_FORBIDDEN", result.json()
            expect(page.get_by_text("Failed to upgrade room", exact=True)).to_be_visible()
            page.screenshot(path=str(OUTPUT / "element-upgrade-denied.png"))
            unchanged(server, owner, room)
            page.get_by_role("button", name="OK", exact=True).click()
            # Element 1.12.25 leaves a spinner over settings after dismissing the 403.
            page.reload()
            page.locator(".mx_LeftPanel").wait_for()
        else:
            assert result.ok, result.json()
            assert replacement(server, member, room, target) == result.json()["replacement_room"]
    page.remove_listener("request", observe)
    print("PASS: Element cancelled without a POST, showed the 50/51 denial and upgraded at 50/50.", flush=True)


def run(page, bob, server, owner, member, proxy, until, select):
    versions = matrix(server, owner, "capabilities")["capabilities"]["m.room_versions"]
    old = next(v for v, stability in versions["available"].items()
               if stability == "unstable" and v.startswith("org.matrix.msc3757."))
    target = versions["default"]
    confirm = "Confirm upgrade to " + target
    print(f"Advanced: {old} -> {target}", flush=True)

    def create(name, version=old, level=50, join=50):
        room = post(server, "createRoom", {
            "name": name, "room_version": version, "preset": "public_chat",
            "initial_state": [{"type": "m.room.history_visibility", "state_key": "",
                               "content": {"history_visibility": "world_readable"}}],
        }, owner)["room_id"]
        post(server, "join/" + quote(room, safe=""), {}, member)
        levels = matrix(server, owner, state(room) + POWER)
        levels["users"][BOB] = 50
        levels["events"].update({POWER: 50, JOIN: join, RULE: level})
        matrix(server, owner, state(room) + POWER, levels)
        return room, levels

    def open_settings(name, tab="Advanced"):
        select(bob, name)
        if "Open room settings" not in buttons(bob):
            bob.press_button("Room info")
        bob.press_button("Open room settings")
        bob.press_button(tab)
        if tab == "Advanced":
            bob.button_bounds("Copy ID")
            bob.see("Recommended")

    def error(text):
        until(text, lambda: text in bob.accessible_controls("--status") or proxy.upgrades)
        assert not proxy.upgrades, proxy.upgrades

    def access_loaded():
        until("public access", lambda: "Who can join · public" in json.loads(bob.accessible_controls("--status")))

    element(page, server, owner, member, create, target)

    room, _ = create("Clover")
    open_settings("Clover")
    bob.press_button("Upgrade")
    bob.button_bounds(confirm)
    proxy.sync.clear()
    try:
        result = post(server, "rooms/" + quote(room, safe="") + "/upgrade", {"new_version": target}, owner)
        assert replacement(server, owner, room, target) == result["replacement_room"]
        current = matrix(server, member, state(room) + POWER)
        assert current["users"][BOB] == current["events"][RULE] == 50
        bob.press_button(confirm)
        error("cannot be upgraded")
        bob.press_button("Refresh information")
        bob.button_bounds("Open replacement")
        assert confirm not in buttons(bob) and "Upgrade" not in buttons(bob)
    finally:
        proxy.sync.set()
    bob.press_button("Back to chat")
    print("PASS: Refresh found Alice's replacement before sync. No second POST.", flush=True)

    room, levels = create("Aster", "6")
    open_settings("Aster", "Security & Privacy")
    access = "Space members (upgrade required)"
    for key in JOIN, RULE:
        bob.press_button(access)
        bob.button_bounds("Confirm upgrade to 9")
        proxy.sync.clear()
        try:
            matrix(server, owner, state(room) + POWER, threshold(levels, key, 51))
            bob.press_button("Confirm upgrade to 9")
            error("cannot change the join rule" if key == JOIN else "cannot be upgraded")
        finally:
            proxy.sync.set()
        until("revoked Access review", lambda: "Confirm upgrade to 9" not in buttons(bob))
        bob.press_button("Back to Security & Privacy")
        access_loaded()
        assert access not in buttons(bob)
        matrix(server, owner, state(room) + POWER, levels)
        bob.button_bounds(access)
    unchanged(server, owner, room)
    bob.press_button("Back to chat")
    print("PASS: Security required both join rules and tombstone. Either 51 blocked v6 -> v9.", flush=True)

    room, levels = create("Iris", level=51)
    open_settings("Iris")
    assert "Upgrade" not in buttons(bob)
    unchanged(server, owner, room)
    path = state(room) + POWER
    granted = threshold(levels, RULE, 50)
    inherited = {**levels, "events": levels["events"].copy()}
    del inherited["events"][RULE]
    assert inherited["state_default"] == 50
    matrix(server, owner, path, inherited)
    bob.press_button("Upgrade")
    bob.press_button("Cancel")
    bob.button_bounds("Upgrade")
    unchanged(server, owner, room)
    assert not proxy.upgrades
    bob.press_button("Back to chat")
    permissions(bob)
    review(bob, LABEL, 50, 50, inherited=True)
    bob.press_button("Confirm change")
    bob.button_bounds(row(LABEL, 50))
    assert matrix(server, owner, path) == granted and proxy.writes == [granted]
    bob.press_button("Advanced")
    for delayed in False, True:
        bob.press_button("Upgrade")
        bob.button_bounds(confirm)
        if delayed:
            proxy.sync.clear()
        try:
            matrix(server, owner, path, levels)
            if delayed:
                bob.press_button(confirm)
                error("cannot be upgraded")
            until("revoked Advanced review", lambda: {confirm, "Upgrade"}.isdisjoint(buttons(bob)))
            unchanged(server, owner, room)
        finally:
            proxy.sync.set()
        matrix(server, owner, path, granted)
        if delayed:
            bob.press_button("Refresh information")
        bob.button_bounds("Upgrade")
    print("PASS: Chatrix withheld Upgrade at 50/51. Cancel and both revocations sent no POST.", flush=True)
    bob.press_button("Upgrade")
    bob.button_bounds(confirm)
    proxy.recommendation = "10" if target != "10" else "11"
    bob.press_button(confirm)
    error("select Refresh information")
    bob.press_button("Refresh information")
    bob.press_button("Upgrade")
    bob.button_bounds("Confirm upgrade to " + proxy.recommendation)
    proxy.recommendation = None
    bob.press_button("Refresh information")
    bob.press_button("Upgrade")
    bob.press_button(confirm)
    bob.button_bounds("Open replacement")
    assert proxy.upgrades == [(room, target)]
    new = replacement(server, member, room, target)
    bob.press_button("Open replacement")
    until("opened Iris successor", lambda: bob.selected() == new)
    print("PASS: A changed recommendation blocked submission. Refresh restored the target; 50/50 upgraded once.", flush=True)

    # Unlike Access, Advanced doesn't need permission to change join rules.
    proxy.upgrades.clear()
    room, levels = create("Poppy", join=51)
    open_settings("Poppy", "Security & Privacy")
    access_loaded()
    assert "Invitation only" not in buttons(bob)
    bob.press_button("Advanced")
    bob.press_button("Upgrade")
    assert matrix(server, owner, state(room) + POWER) == levels
    bob.press_button(confirm)
    bob.button_bounds("Open replacement")
    assert proxy.upgrades == [(room, target)]
    replacement(server, member, room, target)
    bob.press_button("Back to chat")
    print("PASS: Advanced upgraded Poppy with join rules at 51 and tombstone at 50.", flush=True)

    proxy.upgrades.clear()
    room, levels = create("Laurel")
    open_settings("Laurel")
    bob.press_button("Upgrade")
    bob.button_bounds(confirm)
    proxy.sync.clear()
    try:
        post(server, "rooms/" + quote(room, safe="") + "/kick", {"user_id": BOB}, owner)
        assert matrix(server, owner, state(room) + "m.room.member/" + quote(BOB, safe=""))["membership"] == "leave"
        assert matrix(server, owner, state(room) + POWER) == levels
        bob.press_button(confirm)
        error("membership changed")
        unchanged(server, owner, room)
    finally:
        proxy.sync.set()
    until("membership loss", lambda: "no longer in this room" in bob.accessible_controls("--status"))
    assert {confirm, "Upgrade"}.isdisjoint(buttons(bob)) and not proxy.upgrades
    bob.press_button("Back to chat")
    select(bob, "Garden")
    print("PASS: Membership loss blocked upgrade before sync despite unchanged power 50.", flush=True)

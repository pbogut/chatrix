"""Use the address threshold saved in Roles & Permissions on the same two devices."""
import json
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote, unquote

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, buttons
from role_order_journey import state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER


ALIAS = "m.room.canonical_alias"
JOIN = "m.room.join_rules"


class AddressProxy:
    def __init__(self, server, cleanup):
        self.sync, self.release = Event(), Event()
        self.writes, self.canonical, self.lookups = [], [], []
        self.hold = None
        self.sync.set()
        self.release.set()
        self.url = matrix_proxy(server, cleanup, self.intercept, edit_sync=self.delay_sync)
        cleanup.callback(self.sync.set)
        cleanup.callback(self.release.set)

    def delay_sync(self, _):
        assert self.sync.wait(45)

    def intercept(self, path, body):
        if body and path.rstrip("/").endswith("/state/" + POWER):
            self.writes.append(json.loads(body))
            assert self.release.wait(45)
        elif body and path.rstrip("/").endswith("/state/" + ALIAS):
            self.canonical.append(json.loads(body))
        elif not body and "/directory/room/" in path:
            alias = unquote(path.split("/directory/room/")[1])
            self.lookups.append(alias)
            if self.hold == (alias, self.lookups.count(alias)):
                assert self.release.wait(45)


def snapshot(server, owner, target):
    """Keep event IDs so a change followed by a rollback also fails."""
    events = matrix(server, owner, state(target).rstrip("/"))
    return {(e["type"], e["state_key"]): e["event_id"] for e in events
            if e["type"] in (JOIN, "m.room.member", "m.room.topic", ALIAS)}


def seed(server, owner, target, space):
    alias = "#cedar:chatrix.test" if space else "#iris:chatrix.test"
    matrix(server, owner, "directory/room/" + quote(alias, safe=""), {"room_id": target})
    matrix(server, owner, state(target) + ALIAS, {"alias": alias})
    return alias, snapshot(server, owner, target)


def element_addresses(page, space):
    if space:
        page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
        page.get_by_role("menuitem", name="Settings", exact=True).click()
        page.get_by_role("tab", name="Security & Privacy").click()
    else:
        page.get_by_role("button", name="Open room settings").click()
    return page.locator("select#canonicalAlias")


def denied(server, member, path, value):
    try:
        matrix(server, member, path, value)
    except HTTPError as error:
        assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
    else:
        raise AssertionError(f"Unexpected write to {path}")


def addresses(page, bob, target, space, server, owner, proxy, until, fixture):
    kind = "space" if space else "room"
    member = bob.session()["session"]
    path = state(target)
    rid = quote(target, safe="")
    original, initial = fixture
    name = "willow" if space else "birch"
    other = f"#{name}:chatrix.test"
    local = [original]
    writes = proxy.canonical

    def get(key):
        return matrix(server, owner, path + key)

    levels = get(POWER)
    assert levels["events"][ALIAS] == 29 and levels["events"][JOIN] == 75
    assert get(JOIN)["join_rule"] == ("public" if space else "invite")
    assert get("m.room.member/" + quote(BOB, safe=""))["membership"] == "join"
    assert snapshot(server, owner, target) == initial and not writes

    def sync(key, event):
        page.wait_for_function("""([room, key, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents(key, '')?.getId() === id""", arg=[target, key, event])

    def power(user, threshold=29):
        levels["users"][BOB] = user
        levels["events"][ALIAS] = threshold
        sync(POWER, matrix(server, owner, path + POWER, levels)["event_id"])

    def stored(content, previous=None):
        event = get(ALIAS + "?format=event")
        assert event["content"] == content and event["state_key"] == "", event
        if previous:
            assert event["event_id"] == previous
        else:
            assert event["sender"] == BOB
        assert snapshot(server, owner, target) == {**initial, (ALIAS, ""): event["event_id"]}
        assert get(POWER) == levels and not proxy.writes
        assert sorted(matrix(server, owner, f"rooms/{rid}/aliases")["aliases"]) == sorted(local)
        for alias in local:
            assert matrix(server, owner, "directory/room/" + quote(alias, safe=""))["room_id"] == target
        listing = matrix(server, owner, "directory/list/room/" + rid)
        assert listing["visibility"] == ("public" if space else "private")
        sync(ALIAS, event["event_id"])
        return event["event_id"]

    def status(text):
        until(text, lambda: text in json.loads(bob.accessible_controls("--status")))

    def read_only():
        until("publishing disabled", lambda: "Add alternative" not in buttons(bob))
        assert not any(b.startswith(("Clear main", "Set as main", "Unlist alternative", "Confirm unlisting"))
                       for b in buttons(bob))

    power(29)
    denied(server, member, path + JOIN, {"join_rule": "invite" if space else "public"})
    if space:
        bob.space_menu("Space settings")
        bob.press_button("Security & Privacy")
    else:
        bob.press_button("Open room settings")
    bob.press_button("Room addresses")
    bob.button_bounds("Add alternative")
    status("Main address: " + original)
    power(28)
    read_only()
    main = element_addresses(page, space)
    expect(main).to_have_value(original)
    expect(main).to_be_disabled()
    published = page.get_by_role("group", name="Published Addresses")
    field = published.get_by_role("textbox")
    add = published.get_by_role("button", name="Add", exact=True)
    expect(published).to_be_visible()
    expect(field).to_have_count(0)
    expect(add).to_have_count(0)
    page.get_by_role("button", name="Close dialog", exact=True).click()
    bob.press_button("Show local addresses")
    bob.click("Enter", 27)
    bob.xdo("type", name)
    bob.press_button("Create local address")
    bob.button_bounds("Delete local address: " + other)
    bob.press_button("Hide local addresses")
    local.append(other)
    denied(server, member, path + ALIAS, {"alias": other})
    alternative = {"alias": original, "alt_aliases": [other]}
    denied(server, member, path + ALIAS, alternative)
    stored({"alias": original}, initial[ALIAS, ""])
    assert not writes
    print(f"PASS: {kind} 29 could not change join rules. At 28 both clients locked publishing. "
          f"Synapse refused main and alternative PUTs but allowed local {other}.", flush=True)

    power(29)
    bob.button_bounds("Add alternative")
    main = element_addresses(page, space)
    expect(main).to_be_enabled()
    with page.expect_response(lambda r: "/directory/room/" in r.url and name in r.url) as lookup:
        field.fill(other[1:])
    assert lookup.value.ok and lookup.value.json()["room_id"] == target
    changed = {"alias": other, "alt_aliases": [other]}
    for content in (alternative, changed):
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + ALIAS in r.url) as put:
            if content == alternative:
                add.click()
            else:
                main.select_option(other)
        assert put.value.ok and put.value.request.post_data_json == content
        assert stored(content) == put.value.json()["event_id"]
        print(f"Element {kind} saved {content}", flush=True)
        expect(main).to_be_enabled()
    page.get_by_role("button", name="Close dialog", exact=True).click()
    bob.press_button("Refresh addresses")
    status("Main address: " + other)
    status(other + " · alternative")
    print(f"PASS: {kind} Element published {other} as alternative and main at 29. Chatrix refreshed both.", flush=True)

    def revoke_during_lookup(action, lookups, current):
        # Add alternative resolves once for validation and again in Rust.
        # Hold the last lookup so stale UI permissions cannot prevent the attempt.
        previous = stored(current)
        expected = proxy.lookups.count(original) + lookups
        proxy.hold = (original, expected)
        proxy.sync.clear()
        proxy.release.clear()
        try:
            bob.press_button(action)
            until("held alias resolution", lambda: proxy.lookups.count(original) == expected)
            power(29, 30)
            proxy.release.set()
            status("Your role cannot change published addresses.")
            assert not writes
            stored(current, previous)
        finally:
            proxy.hold = None
            proxy.release.set()
            proxy.sync.set()
        read_only()
        power(29)
        bob.button_bounds("Add alternative")
        bob.press_button(action)

    revoke_during_lookup("Set as main: " + original, 1, changed)
    status("Main address: " + original)
    assert writes == [alternative]
    writes.clear()
    stored(alternative)
    bob.click("Alternative", 27)
    bob.xdo("type", original[1:])
    revoke_during_lookup("Add alternative", 2, alternative)
    status(original + " · alternative")
    both = {"alias": original, "alt_aliases": [other, original]}
    assert writes == [both]
    writes.clear()
    final = stored(both)
    bob.press_button("Back to chat")
    main = element_addresses(page, space)
    expect(main).to_have_value(original)
    for alias in local:
        expect(published.get_by_text(alias, exact=True).filter(visible=True)).to_have_count(1)
    page.get_by_role("button", name="Close dialog", exact=True).click()
    print(f"PASS: {kind} raising 29 to 30 during both final lookups stopped both PUTs. "
          f"Each retry at 29 wrote once. Element reopened {original} and both alternatives, event {final}. "
          "Local destinations, membership, join rule and listing unchanged.", flush=True)

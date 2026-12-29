"""Use Lab's child threshold without changing the open Garden chat."""
import json
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote, unquote

from playwright.sync_api import expect

from devtools_journey import matrix
from message_levels_journey import power, threshold
from permission_defaults_journey import BOB, buttons
from role_order_journey import state
from unban_permissions_journey import POWER, post


CHILD = "m.space.child"
PARENT = "m.space.parent"
VIA = {"via": ["chatrix.test"]}


class Links:
    def __init__(self):
        self.writes = []
        self.hold = None
        self.hold_room = None
        self.ready = Event()
        self.release = Event()

    def intercept(self, path, body):
        key = unquote(path).split("/state/")[-1].split("/")[0]
        if body and key in (CHILD, PARENT):
            self.writes.append((key, json.loads(body)))
        if not body and key == self.hold and (
                not self.hold_room or f"/rooms/{self.hold_room}/" in unquote(path)):
            self.ready.set()
            assert self.release.wait(45)


def element_actions(page, lab, child, verify):
    page.wait_for_function("""([lab, child]) => {
        const client = window.mxMatrixClientPeg.get();
        return client.getRoom(child)?.name === "Iris" &&
            client.getRoom(lab).getMember(client.getUserId()).powerLevel === 37;
    }""", arg=[lab, child])
    rail = page.get_by_role("treeitem", name="Lab", exact=True)
    rail.get_by_role("button", name="Lab").click(button="right")
    page.get_by_role("menuitem", name="Manage & explore rooms").click()
    header = page.locator(".mx_SpaceHierarchy_listHeader_buttons")
    header.get_by_role("button", name="Add", exact=True).click()
    page.get_by_text("Add existing room", exact=True).click()
    dialog = page.locator(".mx_Dialog")
    dialog.get_by_role("checkbox", name="Iris").check()
    dialog.get_by_role("button", name="Add", exact=True).click()
    expect(dialog).to_be_hidden()
    verify({**VIA, "suggested": False})
    for action, expected in [("Mark as suggested", {**VIA, "suggested": True}), ("Remove", {})]:
        tile = page.locator(".mx_SpaceHierarchy_roomTile_name").get_by_text("Iris", exact=True)
        tile.click()
        header.get_by_role("button", name=action, exact=True).click()
        verify(expected)
        if expected:
            expect(page.get_by_role("checkbox", name="Iris")).not_to_be_checked()
    print("PASS: At 37 Element added Iris, marked it suggested and removed it.", flush=True)


def exercise(page, bob, server, owner, member, lab, links, sync, until):
    child = post(server, "createRoom", {"name": "Iris", "preset": "public_chat"}, owner)["room_id"]
    post(server, "join/" + quote(child, safe=""), {}, member)
    forward = state(lab) + CHILD + "/" + quote(child, safe="")
    reverse = state(child) + PARENT + "/" + quote(lab, safe="")
    current = power(matrix(server, owner, state(lab) + POWER), 37)
    assert current["events"][CHILD] == 37
    child_levels = power(matrix(server, owner, state(child) + POWER), 50)

    def put(path, content):
        return matrix(server, owner, path, content)["event_id"]

    def event(path):
        try:
            return matrix(server, owner, path + "?format=event")
        except HTTPError as error:
            assert error.code == 404 and json.load(error)["errcode"] == "M_NOT_FOUND"
            return None

    def verify(path, content):
        result = until(path, lambda: e if (e := event(path)) and e["content"] == content else None)
        assert result["sender"] == BOB and result["state_key"] == (child if path == forward else lab)
        print(f"PASS: {result['type']} {result['event_id']} = {content}", flush=True)
        return result["event_id"]

    def manage():
        # Garden is available for addition only in the editable list.
        until("child management", lambda: "Garden" in buttons(bob)
              and "Saving…" not in bob.accessible_controls("--status"))

    put(state(child) + POWER, threshold(child_levels, PARENT, 51))
    put(state(lab) + POWER, current)
    element_actions(page, lab, child, lambda content: verify(forward, content))
    assert event(reverse) is None
    bob.space_menu("Space home")
    manage()
    bob.press_button("Iris")
    bob.press_button("Suggested: off")
    bob.click("Sort", left=70, right=438)
    bob.xdo("type", "Z")
    bob.press_button("Add to space")
    added = {**VIA, "suggested": True, "order": "Z"}
    verify(forward, added)
    bob.button_bounds("Iris · Suggested")
    assert event(reverse) is None and links.writes == [(CHILD, added)]
    links.writes.clear()

    extra = {**added, "org.example.keep": {"tags": ["fern"]}, "suggested": False}
    original = put(forward, extra)
    bob.press_button("Iris")
    bob.press_button("Remove from space")
    bob.button_bounds("Confirm removal")
    put(state(lab) + POWER, threshold(current, CHILD, 38))
    until("lost permission", lambda: "Confirm removal" not in buttons(bob))
    assert "Garden" not in buttons(bob)
    try:
        matrix(server, member, forward, {})
        raise AssertionError("Synapse accepted a removal below 38")
    except HTTPError as error:
        assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
    put(state(lab) + POWER, current)
    manage()
    assert "Confirm removal" not in buttons(bob) and event(forward)["event_id"] == original
    print("PASS: Raising 37 to 38 cancelled removal. Restoring 37 required a fresh review.", flush=True)

    def rejected(error):
        until(error, lambda: error in bob.accessible_controls("--text") or links.writes)
        assert not links.writes, links.writes

    bob.press_button("Iris")
    bob.press_button("Remove from space")
    bob.button_bounds("Confirm removal")
    sync.clear()
    try:
        extra["order"] = "B"
        changed = put(forward, extra)
        bob.press_button("Confirm removal")
        rejected("space child changed")
        assert event(forward)["event_id"] == changed
    finally:
        sync.set()
    manage()
    bob.press_button("Iris")
    bob.press_button("Remove from space")
    bob.button_bounds("Confirm removal")
    links.hold = POWER
    sync.clear()
    try:
        bob.press_button("Confirm removal")
        assert links.ready.wait(10)
        extra["org.example.keep"]["tags"].append("mint")
        changed = put(forward, extra)
        links.release.set()
        rejected("space link changed")
        assert event(forward)["event_id"] == changed
    finally:
        links.hold = None
        links.release.set()
        sync.set()
    manage()
    bob.press_button("Iris")
    bob.press_button("Suggested: off")
    links.ready.clear()
    links.release.clear()
    links.hold = CHILD
    sync.clear()
    try:
        bob.press_button("Save changes")
        assert links.ready.wait(10)
        put(state(lab) + POWER, threshold(current, CHILD, 38))
        links.release.set()
        rejected("your role cannot change")
        assert event(forward)["event_id"] == changed
    finally:
        links.hold = None
        links.release.set()
        sync.set()
    until("child editing disabled", lambda: "Save changes" not in buttons(bob))
    put(state(lab) + POWER, current)
    manage()
    print("PASS: Delayed sync and a held power GET kept both replacements. Revocation during the link GET sent no PUT.", flush=True)

    put(state(child) + POWER, threshold(child_levels, PARENT, 50))
    bob.press_button("Iris")
    bob.press_button("Suggested: off")
    edited = {**extra, "suggested": True}
    links.ready.clear()
    links.release.clear()
    links.hold_room = child
    links.hold = POWER
    try:
        bob.press_button("Save changes")
        assert links.ready.wait(10)
        verify(forward, edited)
        sibling = post(server, "createRoom", {"name": "Juniper"}, owner)["room_id"]
        put(state(lab) + CHILD + "/" + quote(sibling, safe=""), {**VIA, "order": "A"})
        replacement = put(forward, {**edited, "suggested": False, "order": ""})
        links.release.set()
        until("partial save", lambda: "updating its parent failed" in bob.accessible_controls("--status"))
        assert links.writes == [(CHILD, edited)] and event(reverse) is None
        assert event(forward)["event_id"] == replacement
    finally:
        links.hold = links.hold_room = None
        links.release.set()
    manage()
    # Bob knows Juniper by ID only. Explicit "" sorts before "A", absent order after it.
    assert bob.button_bounds("Iris")[1] < bob.button_bounds(sibling)[1]
    bob.press_button("Iris")
    bob.button_bounds("Suggested: off")
    bob.press_button("Save changes")
    parent = verify(reverse, VIA)
    assert event(forward)["event_id"] == replacement
    assert links.writes == [(CHILD, edited), (PARENT, VIA)]
    links.writes.clear()
    manage()
    assert bob.button_bounds("Iris")[1] < bob.button_bounds(sibling)[1]
    print("PASS: A replacement during Iris authorization stopped the backlink. Retry wrote only the parent and kept Iris before Juniper.", flush=True)
    bob.press_button("Iris")
    bob.press_button("Remove from space")
    bob.button_bounds("Confirm removal")
    sync.clear()
    try:
        put(state(child) + POWER, threshold(child_levels, PARENT, 51))
        bob.press_button("Confirm removal")
        verify(forward, {})
        manage()
        assert links.writes == [(CHILD, {})] and event(reverse)["event_id"] == parent
        links.writes.clear()
    finally:
        sync.set()
    print("PASS: Child level 50 created the reverse link. At 51 removal left that event intact.", flush=True)

    bob.press_button("Iris")
    bob.button_bounds("Add to space")
    links.ready.clear()
    links.release.clear()
    links.hold = POWER
    sync.clear()
    try:
        bob.press_button("Add to space")
        assert links.ready.wait(10)
        post(server, "rooms/" + quote(child, safe="") + "/kick", {"user_id": BOB}, owner)
        links.release.set()
        rejected("membership changed")
        assert event(forward)["content"] == {}
    finally:
        links.hold = None
        links.release.set()
        sync.set()
    manage()
    until("Iris unavailable", lambda: "Iris" not in buttons(bob))
    post(server, "join/" + quote(child, safe=""), {}, member)
    print("PASS: Losing child membership during the Lab power GET blocked the add.", flush=True)

    bob.press_button("Iris")
    bob.button_bounds("Add to space")
    sync.clear()
    try:
        post(server, "rooms/" + quote(lab, safe="") + "/kick", {"user_id": BOB}, owner)
        bob.press_button("Add to space")
        rejected("membership changed")
        assert event(forward)["content"] == {} and event(reverse)["event_id"] == parent
    finally:
        sync.set()
    until("Lab removed", lambda: "Lab" not in buttons(bob))
    print("PASS: Losing membership before sync blocked Add to space without a PUT.", flush=True)

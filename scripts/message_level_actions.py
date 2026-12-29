"""Use the room and thread as a member at the pin and reaction thresholds."""
import json
from urllib.error import HTTPError
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, OUTPUT, buttons, review, row
from role_order_journey import state
from unban_permissions_journey import POWER


def element_actions(page, server, owner, room, levels):
    """Use the inherited levels after the owner has removed both keys."""
    path = "rooms/" + quote(room, safe="") + "/"

    def at(level):
        content = {**levels, "users": {**levels["users"], BOB: level}}
        event = matrix(server, owner, state(room) + POWER, content)
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                               arg=[room, event["event_id"]])

    at(17)
    target = matrix(server, owner, path + "send/m.room.message/aster",
                    {"msgtype": "m.text", "body": "Aster"})["event_id"]
    tile = page.locator(f'.mx_EventTile[data-event-id="{target}"]')
    for action, expected in (("Pin", [target]), ("Unpin", [])):
        tile.locator(".mx_EventTile_line").hover()
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/m.room.pinned_events" in r.url) as put:
            tile.locator(".mx_MessageActionBar").get_by_role("button", name=action, exact=True).click()
        assert put.value.ok, put.value.status
        saved = matrix(server, owner, state(room) + "m.room.pinned_events?format=event")
        assert saved["event_id"] == put.value.json()["event_id"] and saved["sender"] == BOB
        assert saved["content"]["pinned"] == expected

    at(13)
    relation = {"rel_type": "m.annotation", "event_id": target, "key": "🌻"}
    matrix(server, owner, path + "send/m.reaction/sunflower", {"m.relates_to": relation})
    sunflower = tile.get_by_role("button").filter(has_text="🌻")
    expect(sunflower).to_contain_text("1")
    with page.expect_response(lambda r: r.request.method == "PUT" and "/send/m.reaction/" in r.url) as put:
        sunflower.click()
    assert put.value.ok, put.value.status
    event = matrix(server, owner, path + "event/" + quote(put.value.json()["event_id"], safe=""))
    assert event["sender"] == BOB and event["content"]["m.relates_to"] == relation
    expect(sunflower).to_contain_text("2")
    print(f"PASS: Element pinned and unpinned Aster at inherited 17 and added 🌻 at 13 to {target}.", flush=True)
    return target


def chatrix_actions(alice, bob, server, room, other, proxy, until):
    sync, actions = proxy.sync, proxy.actions
    owner = alice.session()["session"]
    path = "rooms/" + quote(room, safe="") + "/"
    pin_path = state(room) + "m.room.pinned_events"
    keep = {"pinned": [other], "org.example.keep": {"tags": ["lime"]}}
    first = matrix(server, owner, pin_path, keep)["event_id"]
    extra = matrix(server, owner, path + "send/m.room.message/extra",
                   {"msgtype": "m.text", "body": "Cedar"})["event_id"]
    root = matrix(server, owner, path + "send/m.room.message/root",
                  {"msgtype": "m.text", "body": "Mulberry"})["event_id"]
    reply = matrix(server, owner, path + "send/m.room.message/reply", {
        "msgtype": "m.text", "body": "Orchard",
        "m.relates_to": {"rel_type": "m.thread", "event_id": root, "is_falling_back": True,
                         "m.in_reply_to": {"event_id": root}},
    })["event_id"]
    levels = matrix(server, owner, state(room) + POWER)
    levels["users"][BOB] = 39
    matrix(server, owner, state(room) + POWER, levels)

    def change(label, old, new, inherited=False):
        review(alice, label, old, new, inherited)
        alice.press_button("Confirm change")
        alice.button_bounds(row(label, new))
        levels["events"]["m.reaction" if label == "Send reactions" else "m.room.pinned_events"] = new
        assert matrix(server, owner, state(room) + POWER) == levels

    def pins():
        return matrix(server, owner, pin_path + "?format=event")

    def badge():
        return bob.accessible_controls("--status-bounds", "Pinned message", "800", "1120").strip()

    def denied(url, body):
        try:
            matrix(server, bob.session()["session"], url, body)
        except HTTPError as error:
            assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
        else:
            raise AssertionError("Synapse allowed a write below 40")

    def menu(action, thread=True):
        left, right, word = (800, 1120, "Orchard") if thread else (440, 800, "Mulberry")
        box = bob.see(word, left=left, right=right)
        bob.xdo("mousemove", "--window", bob.window, int(box["left"]) + int(box["width"]) // 2,
                int(box["top"]) + int(box["height"]) // 2,
                "click", 3, "mousemove", "--window", bob.window, 1, 1)
        try:
            bob.button_bounds("Report", left, right)
            bob.press_button(action)
            bob.button_bounds("React with thumbs up" if action == "React" else "Confirm " + action, left, right)
        except AssertionError:
            bob.run("import", "-window", bob.window, str(OUTPUT / "message-level-menu.png"))
            print(word, box, buttons(bob), flush=True)
            raise

    change("Pin messages", 17, 39, True)
    change("Send reactions", 13, 39, True)
    bob.type_message("RoomDraft")
    bob.open_room_threads()
    bob.click("Mulberry", left=800)
    bob.see("Orchard", left=800)
    bob.type_message("Willow", left=800)
    bob.see("Willow", left=800)
    menu("Pin", thread=False)
    change("Pin messages", 39, 40)
    until("revoked room pin closed", lambda: "Confirm Pin" not in buttons(bob), 8)
    denied(pin_path, {**keep, "pinned": [other, root]})
    assert pins()["event_id"] == first and not actions
    change("Pin messages", 40, 39)
    menu("Pin")
    bob.press_button("Confirm Pin")
    pinned = {**keep, "pinned": [other, reply]}
    until("pinned only the reply", lambda: pins()["content"] == pinned)
    assert pins()["sender"] == BOB and pins()["event_id"] != first
    until("pin badge on Orchard", badge)
    menu("Unpin")
    sync.clear()
    try:
        with proxy.hold_get("m.room.pinned_events"):
            bob.press_button("Confirm Unpin")
            assert proxy.reading.wait(10)
            change("Pin messages", 39, 40)
        bob.see("cannot", left=800)
        assert actions == [pinned] and pins()["content"] == pinned
    finally:
        sync.set()
    until("revoked unpin closed", lambda:
          {"Confirm Unpin", "Cancel thread Unpin", "Cancel thread pin change"}.isdisjoint(buttons(bob)))
    change("Pin messages", 40, 39)
    menu("Unpin")
    with proxy.hold_get(POWER):
        bob.press_button("Confirm Unpin")
        assert proxy.reading.wait(10)
        keep["org.example.keep"] = {"tags": ["lime", "mint"]}
        changed = matrix(server, owner, pin_path, {**keep, "pinned": [other, extra, reply]})
        keep["pinned"] = [other, extra]
    bob.see("changed", left=800)
    assert pins()["event_id"] == changed["event_id"] and len(actions) == 1
    bob.press_button("Cancel thread pin change")
    until("closed stale unpin", lambda: "Confirm Unpin" not in buttons(bob))
    menu("Unpin")
    bob.press_button("Confirm Unpin")
    until("restored original pins", lambda: pins()["content"] == keep)
    until("removed Orchard's badge", lambda: not badge())
    assert pins()["sender"] == BOB and actions == [pinned, keep]
    print(f"PASS: At 39 Bob pinned and unpinned only Orchard {reply}. Threshold 40 blocked "
          "the open room pin and a thread unpin with sync held.", flush=True)

    menu("React")
    change("Send reactions", 39, 40)
    until("revoked reaction closed", lambda: "React with thumbs up" not in buttons(bob))
    relation = {"rel_type": "m.annotation", "event_id": reply, "key": "👍"}
    denied(path + "send/m.reaction/denied", {"m.relates_to": relation})
    assert len(actions) == 2
    change("Send reactions", 40, 39)
    menu("React")
    sync.clear()
    try:
        change("Send reactions", 39, 40)
        bob.press_button("React with thumbs up")
        bob.see("cannot", left=800)
        assert len(actions) == 2, actions
    finally:
        sync.set()
    until("stale picker closed", lambda: "React with thumbs up" not in buttons(bob))
    change("Send reactions", 40, 39)
    menu("React")
    bob.press_button("React with thumbs up")
    bob.button_bounds("Remove 👍 reaction, 1", 800, 1120)

    def reactions():
        events = matrix(server, owner, path + "messages?dir=b&limit=100")["chunk"]
        return [e["content"]["m.relates_to"] for e in events if e["type"] == "m.reaction"
                and e["sender"] == BOB and e["content"]["m.relates_to"]["key"] == "👍"]

    until("one reaction on Orchard", lambda: reactions() == [relation])
    assert len(actions) == 3 and actions[-1]["m.relates_to"] == relation
    bob.see("RoomDraft", left=440, right=800)
    bob.see("Willow", left=800)
    print("PASS: Revoking at 40 closed the picker. At 39 one 👍 reached Orchard. "
          "RoomDraft and Willow stayed in their composers.", flush=True)

"""Use Security & Privacy at the history and encryption thresholds."""
import json
from urllib.error import HTTPError
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from message_levels_journey import threshold
from permission_defaults_journey import BOB, buttons, row
from role_order_journey import state
from unban_permissions_journey import POWER, post


HISTORY, ENCRYPTION = "m.room.history_visibility", "m.room.encryption"
PUBLIC = {"history_visibility": "world_readable"}
SHARED = {"history_visibility": "shared"}
MEGOLM = {"algorithm": "m.megolm.v1.aes-sha2"}


def unencrypted(server, owner, room):
    try:
        matrix(server, owner, state(room) + ENCRYPTION)
    except HTTPError as error:
        assert error.code == 404 and json.load(error)["errcode"] == "M_NOT_FOUND"
    else:
        raise AssertionError("Unexpected encryption state")


def readback(alice, server, owner, room, body, previous=None):
    alice.see(body, left=440)
    messages = matrix(server, owner, "rooms/" + quote(room, safe="") + "/messages?dir=b&limit=20")
    sent, = [e for e in messages["chunk"] if e["type"] in ("m.room.message", "m.room.encrypted")
             and e["event_id"] != previous]
    assert sent["sender"] == BOB and sent["type"] == "m.room.encrypted"
    assert sent["content"]["algorithm"] == MEGOLM["algorithm"] and sent["content"]["ciphertext"]
    assert body not in str(sent["content"])
    print(f"PASS: Alice read {body}. Synapse stored one Megolm event {sent['event_id']}.", flush=True)
    return sent["event_id"]


def element_actions(page, alice, bob, server, member, writes, sync, until):
    owner = alice.session()["session"]
    room = post(server, "createRoom", {
        "name": "Orchard", "room_version": "11", "preset": "public_chat",
    }, owner)["room_id"]
    post(server, "join/" + quote(room, safe=""), {}, member)
    path = state(room)
    levels = matrix(server, owner, path + POWER)
    levels["users"][BOB] = 50
    levels["events"].update({HISTORY: 50, ENCRYPTION: 50})
    matrix(server, owner, path + POWER, levels)
    for app in (alice, bob):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Orchard")
        app.press_button("Open Orchard")
        app.button_bounds("Room info: Orchard")
    if "Open room settings" not in buttons(bob):
        bob.press_button("Room info")
    bob.press_button("Open room settings")
    bob.press_button("Security & Privacy")
    bob.button_bounds("Enable encryption")
    page.evaluate("id => location.hash = '/room/' + id", room)
    expect(page.locator(".mx_RoomHeader")).to_contain_text("Orchard")
    page.get_by_role("button", name="Open room settings").click()
    page.get_by_role("tab", name="Security & Privacy").click()
    switch = page.get_by_role("switch", name="Encrypted", exact=True)

    def save(key, click, content):
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + key in r.url) as put:
            click()
        assert put.value.ok and put.value.request.post_data_json == content
        saved = matrix(server, owner, path + key + "?format=event")
        assert saved["event_id"] == put.value.json()["event_id"] and saved["sender"] == BOB
        assert saved["content"] == content and saved["state_key"] == ""

    for label, content in (("Anyone (history is public)", PUBLIC), ("Members (full history)", SHARED)):
        save(HISTORY, page.get_by_text(label, exact=True).click, content)
        bob.button_bounds("All members" if content == PUBLIC else "Anyone, including guests")
    for action in ("cancel public", "cancel final", "confirm"):
        switch.click()
        expect(page.get_by_text("Are you sure you want to add encryption to this public room?", exact=True)).to_be_visible()
        ok = page.get_by_role("button", name="OK", exact=True)
        if action != "cancel public":
            ok.click()
            expect(page.get_by_text("Enable encryption?", exact=True)).to_be_visible()
        if action == "confirm":
            bob.button_bounds("Anyone, including guests")
            sync.clear()
            try:
                save(ENCRYPTION, ok.click, MEGOLM)
                bob.press_button("Anyone, including guests")
                until("encrypted history guard", lambda: "review history visibility again" in bob.accessible_controls("--status"))
                bob.button_bounds("Members since invited")
                assert "Enable encryption" not in buttons(bob)
                assert not writes
                bob.press_button("Back to chat")
                bob.send("Willow")
                previous = readback(alice, server, owner, room, "Willow")
            finally:
                sync.set()
            if "Open room settings" not in buttons(bob):
                bob.press_button("Room info")
            bob.press_button("Open room settings")
            bob.press_button("Security & Privacy")
            bob.button_bounds("Members since invited")
            assert "Enable encryption" not in buttons(bob)
            print("PASS: Before sync, Chatrix blocked public history and encrypted Willow.", flush=True)
        else:
            page.get_by_role("button", name="Cancel", exact=True).click()
            expect(switch).not_to_be_checked()
            unencrypted(server, owner, room)
    expect(switch).to_be_checked()
    expect(switch).to_be_disabled()
    assert matrix(server, owner, path + POWER) == levels and matrix(server, owner, path + HISTORY) == SHARED
    print("PASS: At explicit 50 Element saved world_readable then shared, cancelled both prompts "
          "with encryption absent, then enabled Megolm in Orchard.", flush=True)
    page.get_by_role("button", name="Close dialog", exact=True).click()
    page.locator(".mx_MessageComposer [contenteditable=true]").first.fill("Clover")
    page.locator(".mx_MessageComposer_sendMessage").click()
    readback(alice, server, owner, room, "Clover", previous)


def chatrix_actions(alice, bob, server, room, writes, release, sync, until):
    owner, member = (app.session()["session"] for app in (alice, bob))
    path = state(room)
    levels = matrix(server, owner, path + POWER)
    assert levels["state_default"] == levels["users"][BOB] == 50
    assert {HISTORY, ENCRYPTION}.isdisjoint(levels["events"])
    join = matrix(server, owner, path + "m.room.join_rules?format=event")
    assert join["content"] == {"join_rule": "public"}
    original = matrix(server, owner, path + HISTORY + "?format=event")
    assert original["content"] == SHARED
    bob.press_button("Security & Privacy")
    public = "Anyone, including guests"
    enable = "Enable encryption"

    def available():
        bob.button_bounds(public)
        bob.button_bounds(enable)

    def revoke(key):
        matrix(server, owner, path + POWER, threshold(levels, key, 51))

    def restore():
        matrix(server, owner, path + POWER, levels)
        available()

    def unchanged():
        unencrypted(server, owner, room)
        assert matrix(server, owner, path + HISTORY + "?format=event")["event_id"] == original["event_id"]
        assert matrix(server, owner, path + "m.room.join_rules?format=event")["event_id"] == join["event_id"]

    available()
    for key, content, blocked, other in ((HISTORY, PUBLIC, public, enable), (ENCRYPTION, MEGOLM, enable, public)):
        revoke(key)
        until("only " + blocked + " locked", lambda: blocked not in buttons(bob) and other in buttons(bob))
        try:
            matrix(server, member, path + key, content)
        except HTTPError as error:
            assert error.code == 403 and json.load(error)["errcode"] == "M_FORBIDDEN"
        else:
            raise AssertionError("Synapse accepted " + key + " below threshold")
        unchanged()
        restore()
    print("PASS: At 51 each action independently disappeared for Bob at 50. Both direct PUTs got 403.", flush=True)

    def prompt(final):
        bob.press_button(enable)
        bob.button_bounds("Continue")
        if final:
            bob.press_button("Continue")
            bob.button_bounds("Confirm encryption")

    for final in (False, True):
        prompt(final)
        bob.press_button("Cancel")
        available()
        unchanged()
        assert not writes
    print("PASS: Cancel at Continue and at Confirm encryption sent no state PUT. Both left encryption absent.", flush=True)
    for final in (False, True):
        prompt(final)
        revoke(ENCRYPTION)
        try:
            until("lost encryption review", lambda: public in buttons(bob), 8)
        except AssertionError:
            print("After revocation:", buttons(bob), flush=True)
            raise
        assert enable not in buttons(bob)
        restore()
        unchanged()
        assert not writes
    print("PASS: Revocation dismissed each public-room prompt. Restoring power required a new review.", flush=True)

    matrix(server, owner, path + "m.room.join_rules", {"join_rule": "invite"})
    bob.button_bounds("Members since invited")
    bob.press_button(enable)
    bob.button_bounds("Confirm encryption")
    matrix(server, owner, path + "m.room.join_rules", {"join_rule": "public"})
    available()
    join = matrix(server, owner, path + "m.room.join_rules?format=event")
    assert join["content"] == {"join_rule": "public"} and not writes
    unchanged()
    print("PASS: Making Garden public dismissed the private confirmation.", flush=True)

    def stale(key, content, button, error):
        sync.clear()
        try:
            matrix(server, owner, path + key, content)
            bob.press_button(button)
            until(error, lambda: error in bob.accessible_controls("--status") or writes)
            assert not writes
            unencrypted(server, owner, room)
            assert matrix(server, owner, path + HISTORY + "?format=event")["event_id"] == original["event_id"]
        finally:
            sync.set()

    rules = "m.room.join_rules"
    stale(rules, {"join_rule": "invite"}, public, "review history visibility again")
    bob.button_bounds("Members since invited")
    stale(rules, {"join_rule": "public"}, "Members since invited", "unavailable in this public room")
    available()
    matrix(server, owner, path + rules, {"join_rule": "invite"})
    bob.button_bounds("Members since invited")
    bob.press_button(enable)
    bob.button_bounds("Confirm encryption")
    stale(rules, {"join_rule": "public"}, "Confirm encryption", "review encryption again")
    available()
    join = matrix(server, owner, path + rules + "?format=event")
    assert join["content"] == {"join_rule": "public"}
    stale(POWER, threshold(levels, HISTORY, 51), public, "cannot change history visibility")
    until("history locked", lambda: public not in buttons(bob))
    restore()
    prompt(True)
    stale(POWER, threshold(levels, ENCRYPTION, 51), "Confirm encryption", "cannot enable encryption")
    until("encryption locked", lambda: enable not in buttons(bob))
    restore()
    print("PASS: With sync held, three join changes and both revocations stopped stale actions before PUT.", flush=True)

    def refused(key, button, content):
        release.clear()
        try:
            bob.press_button(button)
            until("held " + key, lambda: writes)
            revoke(key)
        finally:
            release.set()
        until("state refusal", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"), 10)
        assert writes == [(key, content)]
        writes.clear()
        unchanged()
        restore()
        print(f"PASS: Synapse refused the pending {key} PUT. The form recovered.", flush=True)

    def saved(key, content):
        result = matrix(server, owner, path + key + "?format=event")
        assert result["sender"] == BOB and result["state_key"] == "" and result["content"] == content
        assert writes == [(key, content)]
        writes.clear()
        return result

    refused(HISTORY, public, PUBLIC)
    bob.press_button(public)
    bob.button_bounds("All members")
    saved(HISTORY, PUBLIC)
    bob.press_button("All members")
    available()
    original = saved(HISTORY, SHARED)
    unchanged()
    prompt(True)
    refused(ENCRYPTION, "Confirm encryption", MEGOLM)
    before = matrix(server, owner, path + POWER + "?format=event")
    prompt(True)
    bob.press_button("Confirm encryption")
    bob.button_bounds("Members since invited")
    assert enable not in buttons(bob) and public not in buttons(bob)
    saved(ENCRYPTION, MEGOLM)
    for previous in (original, join, before):
        assert matrix(server, owner, path + previous["type"] + "?format=event")["event_id"] == previous["event_id"]
    bob.press_button("Roles & Permissions")
    bob.press_button("Permission levels")
    bob.button_bounds(row("Change history visibility", 50, True))
    assert "Enable encryption ·" not in bob.accessible_controls("--text")
    bob.press_button("Back to chat")
    bob.type_room_draft("")
    bob.check_focused_text("IrisDraft")
    bob.xdo("key", "Return")
    readback(alice, server, owner, room, "IrisDraft")
    print("PASS: At inherited 50 Bob saved world_readable then shared and enabled Megolm. "
          "The encryption permission disappeared and the draft survived.", flush=True)

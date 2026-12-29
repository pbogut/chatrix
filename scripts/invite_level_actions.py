"""Use the invitation threshold saved by the two-device permission journey."""
import json
from threading import Event
from urllib.parse import quote, unquote

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, buttons
from role_order_journey import mxid, state
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER, post


class InviteProxy:
    def __init__(self, server, cleanup):
        self.sync, self.release = Event(), Event()
        self.profile = Event()
        self.writes, self.posts = [], []
        self.sync.set()
        self.release.set()
        self.url = matrix_proxy(server, cleanup, self.intercept, edit_sync=self.delay_sync)
        cleanup.callback(self.sync.set)
        cleanup.callback(self.release.set)

    def intercept(self, path, body):
        if body and path.endswith(("/invite", "/kick")):
            self.posts.append((path.rsplit("/", 1)[1], json.loads(body)["user_id"]))
        if body and path.rstrip("/").endswith("/state/" + POWER):
            self.writes.append(json.loads(body))
            assert self.release.wait(45)
        if unquote(path).endswith("/profile/" + mxid("charlie")):
            self.profile.set()
            assert self.release.wait(45)

    def delay_sync(self, _):
        assert self.sync.wait(45)

    def revoke_during_lookup(self, bob, threshold, until):
        bob.button_bounds("Send invitation")
        self.sync.clear()
        self.profile.clear()
        self.release.clear()
        try:
            bob.press_button("Send invitation")
            assert self.profile.wait(10), "missing Charlie profile lookup"
            bob.button_bounds("Sending…")
            threshold(30)
            self.release.set()
            until("invitation finished", lambda: "Send invitation" in buttons(bob))
            assert not self.posts, self.posts
        finally:
            self.release.set()
            self.sync.set()
        until("invitation disabled", lambda: "Send invitation" not in buttons(bob))
        threshold(29)


def start_drafts(bob, server, owner, room):
    send = "rooms/" + quote(room, safe="") + "/send/m.room.message/"
    root = matrix(server, owner, send + "root", {"msgtype": "m.text", "body": "Mulberry"})["event_id"]
    matrix(server, owner, send + "reply", {
        "msgtype": "m.text", "body": "Orchard",
        "m.relates_to": {"rel_type": "m.thread", "event_id": root, "is_falling_back": True,
                         "m.in_reply_to": {"event_id": root}},
    })
    bob.type_message("RoomDraft")
    bob.open_room_threads()
    bob.click("Mulberry", left=800)
    bob.see("Orchard", left=800)
    bob.type_message("Willow", left=800)
    bob.check_focused_text("Willow")


def check_drafts(bob, room):
    assert bob.selected() == room
    if "Thread options" not in buttons(bob):
        bob.click_room_action("Threads")
        bob.click("Mulberry", left=800)
    bob.see("Orchard", left=800)
    bob.type_message("", left=800)
    bob.check_focused_text("Willow")
    bob.type_message("")
    bob.check_focused_text("RoomDraft")
    print("PASS: Garden kept RoomDraft and its Mulberry thread kept Willow after restart.", flush=True)


def element_invite(page, space, user):
    later = page.get_by_role("button", name="Later", exact=True)
    if later.is_visible():
        later.click()
    if space:
        page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
        page.get_by_role("menuitem", name="Invite", exact=True).click()
    else:
        page.locator(".mx_RoomHeader").get_by_role("button", name="People", exact=True).click()
        page.locator(".mx_RightPanel").get_by_role("button", name="Invite", exact=True).click()
    dialog = page.locator(".mx_Dialog")
    address = dialog.locator(".mx_InviteDialog_addressBar input")
    address.fill(user)
    address.press("Enter")
    invite = dialog.get_by_role("button", name="Invite", exact=True)
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/invite")) as sent:
        invite.click()
        expect(address).to_be_hidden()
        if dialog.is_visible():
            invite.click()
    assert sent.value.ok and sent.value.request.post_data_json["user_id"] == user
    expect(dialog).to_be_hidden()


def invitations(page, bob, target, space, server, owner, proxy, until):
    sync, posts = proxy.sync, proxy.posts
    name = "Lab" if space else "Garden"
    path = state(target) + POWER
    saved = matrix(server, owner, path)
    assert saved["invite"] == 29 and saved["kick"] == 75
    levels = {**saved, "users": {**saved["users"], BOB: 29}}

    def threshold(value):
        result = matrix(server, owner, path, {**levels, "invite": value})
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents('m.room.power_levels', '').getId() === id""",
                               arg=[target, result["event_id"]])

    def member(user):
        return matrix(server, owner, state(target) + "m.room.member/" + quote(user, safe="") + "?format=event")

    def invited(user):
        event = member(user)
        assert event["sender"] == BOB and event["state_key"] == user and event["content"]["membership"] == "invite"
        return event["event_id"]

    threshold(29)
    fern, charlie = mxid("fern"), mxid("charlie")
    if space:
        bob.space_menu("Invite to Lab")
        left, right = 70, 438
    else:
        bob.press_button("2 members")
        bob.press_button("Invite")
        left, right = 800, 1120
    x, y, _, _ = bob.button_bounds("Find people", left, right)
    bob.xdo("mousemove", "--window", bob.window, x + 24, y - 22, "click", 1, "type", charlie)
    bob.button_bounds("Send invitation")
    sync.clear()
    try:
        threshold(30)
        bob.press_button("Send invitation")
        bob.see("cannot", left=left, right=right)
        assert not posts
    finally:
        sync.set()
    until("Send invitation removed", lambda: "Send invitation" not in buttons(bob))
    threshold(29)
    proxy.revoke_during_lookup(bob, threshold, until)
    bob.press_button("Send invitation")
    bob.see("sent", left=left, right=right)
    chatrix_id = invited(charlie)
    assert posts == [("invite", charlie)]
    posts.clear()
    x, y, w, h = bob.button_bounds("Close", left, right)
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    element_invite(page, space, fern)
    element_id = invited(fern)
    print(f"PASS: {name}: at 29 Element invited Fern {element_id}, Chatrix invited Charlie {chatrix_id}. "
          "Raising invite to 30 before Send or during profile lookup blocked the POST before sync.", flush=True)
    if not space:
        approvals(page, bob, server, owner, target, member, invited, threshold, sync, posts, until)
    assert matrix(server, owner, path) == levels
    matrix(server, owner, path, saved)


def approvals(page, bob, server, owner, room, member, invited, threshold, sync, posts, until):
    matrix(server, owner, state(room) + "m.room.join_rules", {"join_rule": "knock"})
    mint, ivy = mxid("mint"), mxid("ivy")
    for user in (mint, ivy):
        session = post(server, "login", {
            "type": "m.login.password", "user": user, "password": "chatrix-test-password"})
        post(server, "knock/" + quote(room, safe=""), {"reason": "Garden visit"}, session)
        assert member(user)["content"]["membership"] == "knock"
    original = member(ivy)["event_id"]
    page.get_by_role("button", name="Open room settings").click()
    page.get_by_role("tab", name="People", exact=True).click()
    rows = page.locator(".mx_PeopleRoomSettingsTab_knock")
    first = rows.filter(has_text=mint)
    expect(first.get_by_role("button", name="Deny")).to_be_disabled()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/invite")) as sent:
        first.get_by_role("button", name="Approve").click()
    assert sent.value.ok and sent.value.request.post_data_json["user_id"] == mint
    element_id = invited(mint)
    expect(first).to_have_count(0)
    bob.press_button("Back to room info")
    bob.press_button("Open room settings")
    bob.press_button("People")

    def enabled(action, expected):
        until(f"{action} enabled={expected}",
              lambda: bob.accessible_controls("--can-press", action + ivy).strip() == json.dumps(expected))

    enabled("Approve ", True)
    enabled("Deny ", False)
    approve = rows.filter(has_text=ivy).get_by_role("button", name="Approve")
    sync.clear()
    try:
        threshold(30)
        expect(approve).to_be_disabled()
        bob.press_button("Approve " + ivy)
        until("stale approval rejected", lambda: "does not permit that action" in bob.accessible_controls("--status"))
        assert not posts and member(ivy)["event_id"] == original
    finally:
        sync.set()
    enabled("Approve ", False)
    threshold(29)
    expect(approve).to_be_enabled()
    enabled("Approve ", True)
    enabled("Deny ", False)
    bob.press_button("Approve " + ivy)
    expect(rows).to_have_count(0)
    until("empty People", lambda: "No requests" in bob.accessible_controls("--status"))
    assert posts == [("invite", ivy)]
    posts.clear()
    chatrix_id = invited(ivy)
    page.get_by_role("button", name="Close dialog", exact=True).click()
    bob.press_button("Back to chat")
    print(f"PASS: People at 29 with kick 75: Element approved Mint {element_id}, Chatrix approved Ivy "
          f"{chatrix_id}. At 30 the stale approval sent no POST and kept knock {original}.", flush=True)

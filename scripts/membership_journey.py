"""Verify timeline notices for the same membership history in two clients."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data


CONTROLS = [
    ("Show join/leave messages (invites/removes/bans unaffected)", "Restore default join/leave visibility"),
    ("Show display name changes", "Restore default name change visibility"),
    ("Show profile picture changes", "Restore default picture change visibility"),
]


def element(page):
    from playwright.sync_api import expect

    dialog = page.locator(".mx_UserSettingsDialog")
    def preferences():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog.get_by_text("Preferences", exact=True).first.click()

    history = page.locator(".mx_RoomView_body")
    expect(history).to_contain_text("changed their profile picture")
    preferences()
    for label, _ in CONTROLS:
        control = dialog.get_by_role("switch", name=label)
        expect(control).to_be_checked()
        dialog.get_by_text(label, exact=True).click()
        expect(control).not_to_be_checked()
    page.keyboard.press("Escape")
    expect(history).not_to_contain_text("changed their profile picture")
    expect(history).to_contain_text("Parsley")
    expect(history).to_contain_text("changed their profile picture", timeout=150000)
    preferences()
    for label, _ in CONTROLS:
        expect(dialog.get_by_role("switch", name=label)).to_be_checked()
    print("PASS: Element restored the profile notice and showed all three switches on after the independent resets in Chatrix.", flush=True)


def chatrix(alice, until, open_element, server):
    alice.click("Close", left=800)
    alice.click("DM", left=70, right=438)
    alice.see("Parsley", left=440)
    alice.type_message("MemberDraft", left=440)
    session = alice.session()["session"]
    event = "im.vector.web.settings"
    saved = account_data(server, session, event)
    account_data(server, session, event, {**saved, "other":{"keep":True}})

    def check(joins, names, pictures, peer=None, moderation=True):
        def matches():
            if peer:
                assert peer.poll() in (None, 0), "Element exited before resetting the preferences"
            words = {r["text"].lower().strip(".,:") for r in alice.words(region=(440, 1119)) if int(r["top"]) > 80}
            return ("parsley" in words and (not moderation or {"invited", "removed"} <= words)
                    and ("joined" in words) == joins and ("left" in words) == joins
                    and ("display" in words) == names and ("picture" in words) == pictures)
        until(f"membership notices: joins={joins}, names={names}, pictures={pictures}", matches, timeout=90)

    check(True, True, True)
    peer = open_element("--membership-events", CHATRIX_TEST_ROOM=alice.selected())
    check(False, False, False, peer)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("MemberDraft", left=440)
    check(False, False, False, peer)
    for i, (_, reset) in enumerate(CONTROLS):
        alice.open_settings()
        alice.press_button("Preferences")
        alice.press_button(reset)
        until("individual preference was reset", lambda: reset not in json.loads(alice.accessible_controls()))
        alice.press_button("Back to chat")
        check(True, i >= 1, i >= 2, peer)
    assert peer.wait(timeout=45) == 0
    settings = account_data(server, session, event)
    assert settings["other"] == {"keep":True}
    assert {"hideJoinLeaves", "hideDisplaynameChanges", "hideAvatarChanges"}.isdisjoint(settings)
    print("PASS: after restart, joins, leaves and profile notices stayed hidden while invitations and kicks remained visible. Each reset restored only its own notices.", flush=True)

    room = quote(alice.selected(), safe="")
    user = quote(session["user_id"], safe="")
    shared = f"rooms/{room}/state/{event}/"
    personal = f"user/{user}/rooms/{room}/account_data/{event}"
    def put(path, content):
        req = Request(server + "/_matrix/client/v3/" + path, method="PUT", data=json.dumps(content).encode(),
                      headers={"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"})
        with urlopen(req, timeout=10):
            pass

    put(shared, {"hideAvatarChanges": True, "hideJoinLeaves": True})
    check(False, True, False, moderation=False)
    account_data(server, session, event, {**settings, "hideJoinLeaves": False})
    check(True, True, False, moderation=False)
    put(personal, {"hideAvatarChanges": False, "hideJoinLeaves": True, "other":{"keep":True}})
    check(False, True, True, moderation=False)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("MemberDraft", left=440)
    check(False, True, True, moderation=False)
    put(personal, {"other":{"keep":True}})
    check(True, True, False, moderation=False)
    print("PASS: room account data overrode account settings, which overrode shared room state. Restart kept the effective timeline and removing the personal values restored the two lower levels.", flush=True)

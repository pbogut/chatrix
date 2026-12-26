"""Verify timeline notices for the same membership history in two clients."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data
from timeline_visibility_journey import open_dm, room_overrides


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


def chatrix(alice, until, open_element, server, new_desktop):
    alice.click("Close", left=800)
    alice.click("DM", left=70, right=438)
    alice.see("Parsley", left=440)
    alice.type_message("MemberDraft", left=440)
    session = alice.session()["session"]
    event = "im.vector.web.settings"

    def check(joins, names, pictures, peer=None, moderation=True, app=alice):
        def matches():
            if peer:
                assert peer.poll() in (None, 0), "Element exited before resetting the preferences"
            words = {r["text"].lower().strip(".,:") for r in app.words(region=(440, 1119)) if int(r["top"]) > 80}
            return ("parsley" in words and (not moderation or {"invited", "removed"} <= words)
                    and ("joined" in words) == joins and ("left" in words) == joins
                    and ("display" in words) == names and ("picture" in words) == pictures)
        until(f"membership notices: joins={joins}, names={names}, pictures={pictures}", matches, timeout=90)

    def search_context(visible):
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "Welcome")
        alice.press_button("Messages")
        # Current profiles are on by default. Bob renamed himself after Welcome.
        alice.button_bounds("Search all rooms")
        if "No matches in loaded messages" in json.loads(alice.accessible_controls("--status")):
            alice.press_button("Search earlier messages")
        until("Welcome match", lambda: "1 match" in json.loads(alice.accessible_controls("--status")))
        controls = json.loads(alice.accessible_controls())
        assert "Show message from Coriander: Welcome @alice:chatrix.test" in controls, controls
        assert ("Show context: Coriander joined the room" in controls) == visible, controls
        assert "Show context: alice removed Coriander" in controls, controls
        # After restart, Search earlier messages can have taken focus.
        alice.xdo("mousemove", "--window", alice.window, 540, 98, "click", 1)
        alice.xdo("key", "ctrl+a", "type", "Parsley")
        alice.button_bounds("Show message from Coriander: Parsley")
        controls = json.loads(alice.accessible_controls())
        assert ("Show context: Coriander · Changed their profile picture" in controls) == visible, controls
        if visible:
            alice.xdo("key", "Down", "Home")
            until("picture notice focused", lambda: "Show context: Coriander · Changed their profile picture"
                  in json.loads(alice.accessible_controls("--focused")))
            alice.xdo("key", "Return")
        else:
            alice.xdo("key", "Escape")
        alice.see("MemberDraft", left=440)
        if visible:
            picture = alice.see("picture", left=440, right=1119)
            y = int(picture["top"]) + int(picture["height"]) // 2
            assert alice.color_area((38, 40, 45), f"40x4+930+{y}") == 160, picture

    check(True, True, True)
    search_context(True)
    peer = open_element("--membership-events", CHATRIX_TEST_ROOM=alice.selected())
    check(False, False, False, peer)
    search_context(False)
    # Element writes initial defaults during startup. Seed the unrelated field
    # after its three switches have synced, before Chatrix resets them.
    saved = account_data(server, session, event)
    assert all(saved[key] is True for key in ("hideJoinLeaves", "hideDisplaynameChanges", "hideAvatarChanges"))
    account_data(server, session, event, {**saved, "other":{"keep":True}})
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
    search_context(True)
    print("PASS: search kept the removal beside Welcome. Element's settings hid the join and the picture change next to Parsley. Reset restored both and Enter opened the picture change without losing the draft.", flush=True)
    settings = account_data(server, session, event)
    assert settings["other"] == {"keep":True}
    assert {"hideJoinLeaves", "hideDisplaynameChanges", "hideAvatarChanges"}.isdisjoint(settings)
    print("PASS: after restart, joins, leaves and profile notices stayed hidden while invitations and kicks remained visible. Each reset restored only its own notices.", flush=True)

    legacy = {**settings, "hideAvatarDisplaynameChanges": True}
    account_data(server, session, event, legacy)
    check(True, False, False)
    for index, key in [(1, "hideDisplaynameChanges"), (2, "hideAvatarChanges")]:
        title, reset = CONTROLS[index]
        alice.open_settings()
        alice.press_button("Preferences")
        alice.button_bounds(title + ": off")
        assert reset not in json.loads(alice.accessible_controls())
        alice.press_button(title + ": off")
        alice.button_bounds(reset)
        alice.press_button("Back to chat")
        check(True, index == 1, index == 2)
        current = account_data(server, session, event)
        assert current[key] is False and current["hideAvatarDisplaynameChanges"] is True
        alice.open_settings()
        alice.press_button("Preferences")
        alice.press_button(reset)
        alice.button_bounds(title + ": off")
        alice.press_button("Back to chat")
        check(True, False, False)
        current = account_data(server, session, event)
        assert key not in current and current["hideAvatarDisplaynameChanges"] is True
    account_data(server, session, event, settings)
    check(True, True, True)
    print("PASS: the legacy account switch hid both profile notices. Each newer switch overrode it independently. Reset preserved the legacy flag and removing it restored both notices.", flush=True)

    room = quote(alice.selected(), safe="")
    user = quote(session["user_id"], safe="")
    shared = f"rooms/{room}/state/{event}/"
    personal = f"user/{user}/rooms/{room}/account_data/{event}"
    def room_data(path, content=None, session=session):
        req = Request(server + "/_matrix/client/v3/" + path, method="GET" if content is None else "PUT",
                      data=None if content is None else json.dumps(content).encode(),
                      headers={"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"})
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    def open_timeline_settings():
        alice.press_button("Open room settings")
        alice.press_button("Timeline visibility")

    def global_context(query):
        alice.xdo("key", "ctrl+a", "type", query)
        alice.xdo("key", "Return")
        until(query + " in Workshop DM", lambda: any(label.startswith("Show message from ")
              and " in Workshop DM: " + query in label for label in json.loads(alice.accessible_controls())))
        return [s for s in json.loads(alice.accessible_controls()) if s.startswith("Show context in Workshop DM: ")]

    alice.press_button("Search this room")
    alice.press_button("Search all rooms")
    welcome = global_context("Welcome")
    assert any(" joined the room" in s for s in welcome) and any(" removed " in s for s in welcome), welcome
    parsley = global_context("Parsley")
    picture = next((s for s in parsley if s.endswith(" · Changed their profile picture")), None)
    assert picture, parsley
    room_data(personal, {"hideAvatarChanges":True})
    until("picture hidden beside Parsley", lambda: picture not in json.loads(alice.accessible_controls()))
    assert "1 match" in json.loads(alice.accessible_controls("--status"))
    room_data(personal, {})
    alice.button_bounds(picture)
    alice.press_button("Close")
    alice.see("MemberDraft", left=440)
    print("PASS: all-room search showed the join and removal beside Welcome. A room override hid the picture change beside Parsley and reset restored it without another search.", flush=True)

    def select(app, path, key, button, expected, session=session):
        app.press_button(button)
        until(button, lambda: room_data(path, session=session).get(key) is expected)

    room_data(shared, {"hideJoinLeaves": True, "other":{"keep":"shared"}})
    open_timeline_settings()
    try:
        alice.press_button("Edit shared room defaults")
    except AssertionError:
        print(alice.accessible_controls(), " ".join(w["text"] for w in alice.words()), flush=True)
        raise
    select(alice, shared, "hideAvatarChanges", "Hide: Profile picture changes", True)
    alice.press_button("Back to chat")
    assert room_data(shared)["other"] == {"keep":"shared"}
    check(False, True, False, moderation=False)
    account_data(server, session, event, {**settings, "hideJoinLeaves": False})
    check(True, True, False, moderation=False)
    room_data(personal, {"other":{"keep":True}})
    open_timeline_settings()
    select(alice, personal, "hideAvatarChanges", "Show: Profile picture changes", False)
    select(alice, personal, "hideJoinLeaves", "Hide: Joins and leaves", True)
    alice.press_button("Back to chat")
    check(False, True, True, moderation=False)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("MemberDraft", left=440)
    check(False, True, True, moderation=False)
    open_timeline_settings()
    select(alice, personal, "hideJoinLeaves", "Inherit: Joins and leaves", None)
    select(alice, personal, "hideAvatarChanges", "Inherit: Profile picture changes", None)
    alice.press_button("Back to chat")
    check(True, True, False, moderation=False)
    assert room_data(personal) == {"other":{"keep":True}}
    print("PASS: room account data overrode account settings, which overrode shared room state. Restart kept the effective timeline and removing the personal values restored the two lower levels.", flush=True)

    def local_edit(scope, operation):
        if scope == "room":
            open_timeline_settings()
            alice.press_button("Edit overrides for this room on this device")
        else:
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button("Device timeline overrides")
        alice.press_button(operation + ": Profile picture changes")
        alice.press_button("Back to chat")

    local_edit("room", "Show")
    check(True, True, True, moderation=False)
    laptop = new_desktop("laptop")
    open_dm(laptop)
    check(True, True, False, moderation=False, app=laptop)
    local_edit("device", "Hide")
    check(True, True, False, moderation=False)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("MemberDraft", left=440)
    check(True, True, False, moderation=False)
    local_edit("device", "Inherit")
    check(True, True, True, moderation=False)
    local_edit("room", "Inherit")
    check(True, True, False, moderation=False)
    assert room_data(personal) == {"other":{"keep":True}}
    print("PASS: this device's room setting showed the picture notice while Alice's second device followed the shared room default. The device-wide override survived restart and each reset restored the next level.", flush=True)

    def names(shown, synced):
        check(True, shown, False, moderation=False)
        check(True, synced, False, moderation=False, app=laptop)

    room_overrides(alice, server, until, "Display name changes", "hideDisplaynameChanges", names)
    alice.see("MemberDraft", left=440)

    bob = new_desktop("bob")
    bob.login()
    bob.type_message("WorkshopDraft", left=440)
    original = bob.selected()
    row = bob.see("DM", left=70, right=438)
    bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    bob.click("settings", buttons=True, left=70, right=438)
    bob.press_button("Timeline visibility")
    until("member can edit personal values", lambda: "Show: Profile picture changes" in json.loads(bob.accessible_controls()))
    assert "Edit shared room defaults" not in json.loads(bob.accessible_controls())
    bob_session = bob.session()["session"]
    bob_path = f'user/{quote(bob_session["user_id"], safe="")}/rooms/{room}/account_data/{event}'
    room_data(bob_path, {"other":{"keep":"bob"}}, session=bob_session)
    bob.press_button("Edit overrides for this room on this device")
    bob.press_button("Edit my room overrides")
    select(bob, bob_path, "hideAvatarChanges", "Show: Profile picture changes", False, bob_session)
    shared_before = room_data(shared)
    levels_path = f"rooms/{room}/state/m.room.power_levels/"
    levels = room_data(levels_path)
    allowed = {**levels, "events":{**levels.get("events", {}), event:0}}
    room_data(levels_path, allowed)
    bob.press_button("Edit shared room defaults")
    bob.button_bounds("Edit my room overrides")
    assert "Show: Read receipts" not in json.loads(bob.accessible_controls())
    room_data(levels_path, levels)
    bob.button_bounds("Show: Read receipts")
    assert "Edit my room overrides" not in json.loads(bob.accessible_controls())
    assert "Edit shared room defaults" not in json.loads(bob.accessible_controls())
    room_data(levels_path, allowed)
    # Restoring permission must not redirect a personal edit to everyone.
    editors = until("shared editing available again", lambda: {"Edit shared room defaults", "Edit my room overrides"}
                    .intersection(json.loads(bob.accessible_controls())))
    assert editors == {"Edit shared room defaults"}, editors
    select(bob, bob_path, "hideDisplaynameChanges", "Hide: Display name changes", True, bob_session)
    room_data(levels_path, levels)
    bob.press_button("Back to chat")
    bob.see("WorkshopDraft", left=440)
    assert bob.selected() == original and room_data(shared) == shared_before
    assert room_data(bob_path, session=bob_session) == {
        "other":{"keep":"bob"}, "hideAvatarChanges":False, "hideDisplaynameChanges":True}
    print("PASS: Bob returned to personal DM settings without leaving the workshop. Losing and regaining shared permission kept the next edit private and preserved his draft.", flush=True)

    room_data(f"rooms/{room}/send/m.room.message/ban-context", {"msgtype":"m.text", "body":"Borage"})
    target = "@briar:chatrix.test"
    room_data(f"rooms/{room}/state/m.room.member/" + quote(target, safe=""), {"membership":"ban"})
    alice.press_button("Reveal banned user")
    alice.button_bounds("Hide banned user: " + target)
    alice.xdo("key", "ctrl+k")
    alice.button_bounds("Close room switcher")
    alice.xdo("type", "Borage")
    alice.press_button("Messages")
    alice.button_bounds("Show context: alice · Banned a user")
    assert "briar" not in alice.accessible_controls("--text").lower()
    assert not any("briar" in w["text"].lower() for w in alice.words(region=(440, 1119), enlarged=True))
    # As in the earlier search after restart, focus the query before sending keys.
    alice.xdo("mousemove", "--window", alice.window, 540, 98, "click", 1)
    alice.xdo("key", "Escape")
    alice.see("MemberDraft", left=440)
    print("PASS: searching Borage concealed the banned member in both the preview and accessibility tree after a timeline reveal.", flush=True)

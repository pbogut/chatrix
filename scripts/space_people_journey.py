"""Compare direct messages from members of a nested space in both room lists."""
import json
import os
import shutil
import subprocess
from urllib.parse import quote, unquote, urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def element(page):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    if later.is_visible():
        later.click()
    lab = page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab", exact=True)
    lab.click(button="right")
    expect(page.get_by_role("menuitem", name="Settings", exact=True)).to_be_visible()
    expect(page.get_by_role("menuitem", name="Leave space", exact=True)).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab", exact=True).click()
    dm = page.get_by_test_id("room-name").filter(has_text="Workshop DM")
    expect(dm).to_be_visible()
    cove = page.get_by_role("treeitem", name="Cove", exact=True).get_by_role("button", name="Cove", exact=True)
    cove.click(button="right")
    page.get_by_role("menuitem", name="Invite", exact=True).click()
    expect(page.locator(".mx_SpacePublicShare")).to_be_visible()
    expect(page.locator(".mx_SpacePublicShare")).to_contain_text("link")
    page.keyboard.press("Escape")
    menu = page.get_by_role("button", name="Open space menu")
    def people():
        menu.click()
        page.get_by_role("menuitem", name="Preferences").click()
        return page.locator(".mx_SpacePreferencesDialog").get_by_role("checkbox", name="People")
    toggle = people()
    expect(toggle).to_be_checked()
    toggle.uncheck()
    page.keyboard.press("Escape")
    # Element rebuilds its filtered list when the space is reopened.
    page.get_by_role("button", name="Home", exact=True).first.click()
    page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab", exact=True).click()
    expect(dm).to_have_count(0)
    expect(people()).to_be_checked(timeout=90000)
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Home", exact=True).first.click()
    page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab", exact=True).click()
    expect(dm).to_be_visible()
    print("PASS: Element included a subspace member's DM, hid it through Lab preferences, then restored it after Chatrix reset the override.", flush=True)


def chatrix(alice, until, open_element):
    def visible_dm():
        return any(name == "Workshop DM" or name.startswith("Workshop DM,")
                   for name in json.loads(alice.accessible_controls()))
    def preferences():
        alice.press_button("Open space menu")
        alice.press_button("Space preferences")
    alice.type_message("SpaceDraft", left=440)
    selection = alice.data / alice.session()["store"] / "selection.json"
    original = json.loads(selection.read_text())
    x, y, w, h = alice.button_bounds("Lab")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
    alice.button_bounds("Space settings")
    assert "Leave Lab" not in json.loads(alice.accessible_controls())
    for key, name in (("Down", "Invite to Lab"), ("Down", "Manage and explore rooms"), ("Down", "Space preferences"),
                      ("Down", "Space settings"), ("Down", "Create room in Lab"), ("Down", "Space home"),
                      ("Up", "Create room in Lab"), ("Home", "Space home"), ("End", "Create room in Lab"), ("Up", "Space settings")):
        alice.xdo("key", key)
        until("space menu focus " + name, lambda: name in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Return")
    alice.button_bounds("Visibility")
    alice.button_bounds("Choose picture")
    alice.press_button("Back to chat")
    x, y, w, h = alice.button_bounds("Lab")
    assert json.loads(selection.read_text()) == original
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
    alice.press_button("Space preferences")
    alice.button_bounds("Show space members' DMs: on")
    assert json.loads(selection.read_text()) == original
    layout = alice.config / "layout.json"
    for mod, old, new in (("rooms", "Back to space rooms", "Personal back to space rooms"),
                          ("spaces", "Space preferences", "Personal space preferences")):
        personal = alice.config / ("mods/personal-" + mod)
        shutil.copytree(alice.config / ("shipped/mods/" + mod), personal)
        main = personal / "main.js"
        main.write_text(main.read_text().replace('"' + old + '"', '"' + new + '"'))
        before = layout.read_text()
        after = before.replace('"mod":"' + mod + '"', '"mod":"personal-' + mod + '"')
        assert before != after
        layout.write_text(after)
    alice.button_bounds("Personal back to space rooms")
    alice.button_bounds("Show space members' DMs: on")
    alice.press_button("Personal back to space rooms")
    for key in ("shift+F10", "Menu"):
        until("focus Lab", lambda: alice.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
        alice.xdo("key", key)
        until("space Home focused", lambda: "Space home" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Down", "Down", "Down")
        until("space choice focused", lambda: "Personal space preferences" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Escape")
        until("Escape restores Lab", lambda: "Lab" in json.loads(alice.accessible_controls("--focused")))
    assert json.loads(selection.read_text()) == original
    alice.see("SpaceDraft", left=440)
    print("PASS: Lab's context preferences opened without selecting Lab and survived a personal room-list reload. The personal rail's Shift+F10 and Menu focused the choice; Escape restored the avatar and kept the chat and draft.", flush=True)
    for action in ("Space home", "Manage and explore rooms"):
        until("focus Lab for contents", lambda: alice.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
        alice.xdo("key", "shift+F10")
        alice.press_button(action)
        alice.button_bounds("Back to rooms")
        alice.button_bounds("Encrypted workshop")
        assert alice.selected() == original["room"]
        alice.see("SpaceDraft", left=440)
        alice.press_button("Back to rooms")
    print("PASS: Home and Manage and explore selected Lab's contents through the personal rail and list, keeping the open chat and draft.", flush=True)
    lab_id = json.loads(selection.read_text())["space"]
    alice.press_button("Home")
    until("Home selected before inviting to Lab", lambda: json.loads(selection.read_text())["space"] == "home-space")
    invite_selection = json.loads(selection.read_text())
    session = alice.session()["session"]
    def invited():
        path = "/_matrix/client/v3/rooms/" + quote(lab_id, safe="") + "/members?membership=invite"
        with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + path,
                             headers={"Authorization":"Bearer " + session["access_token"]})) as result:
            return {event["state_key"] for event in json.load(result)["chunk"]}
    def close_invite():
        x, y, w, h = alice.button_bounds("Close", 70, 438)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
        alice.button_bounds("Jump to room")
    for send in (False, True):
        until("focus Lab for invitation", lambda: alice.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
        alice.xdo("key", "shift+F10")
        alice.press_button("Invite to Lab")
        if not send:
            alice.click("Name", left=70, right=438)
            alice.xdo("type", "@bob:chatrix.test")
        if send:
            alice.press_button("Send invitation")
            until("space invitation reached Bob", lambda: "@bob:chatrix.test" in invited())
        close_invite()
        assert ("@bob:chatrix.test" in invited()) == send
        assert json.loads(selection.read_text()) == invite_selection and alice.selected() == original["room"]
    alice.see("SpaceDraft", left=440)
    print("PASS: the personal rail opened Lab's invitation form. Closing sent nothing; Send invitation invited Bob without changing the group, chat or draft.", flush=True)
    alice.click("Lab", right=68)
    until("subspace member's DM in Lab", visible_dm)
    peer = open_element("--space-people")
    def hidden():
        assert peer.poll() is None
        return not visible_dm()
    until("Element disabled People in Lab", hidden, timeout=100)
    alice.press_button("Home")
    until("DM stays on Home", visible_dm)
    alice.click("Lab", right=68)
    alice.click("Bay", left=74, right=438)
    until("Bay inherits People independently", visible_dm)
    alice.press_button("Expand Lab")
    x, y, w, h = alice.button_bounds("Bay")
    bay_selection = json.loads(selection.read_text())
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
    alice.button_bounds("Leave Bay")
    assert "Space settings" not in json.loads(alice.accessible_controls())
    assert "Invite to Bay" not in json.loads(alice.accessible_controls())
    assert "Create room in Bay" not in json.loads(alice.accessible_controls())
    alice.xdo("key", "End")
    until("Leave Bay focused", lambda: "Leave Bay" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "space")
    alice.button_bounds("Confirm leave")
    alice.press_button("Cancel")
    until("cancelled leave restores Bay rooms", visible_dm)
    assert json.loads(selection.read_text()) == bay_selection, (bay_selection, json.loads(selection.read_text()))
    alice.see("SpaceDraft", left=440)
    print("PASS: Lab's owner opened Settings from its avatar. Bay's ordinary member saw Leave instead; cancelling preserved membership, selection and the draft.", flush=True)
    until("focus Bay for exploration", lambda: alice.accessible_controls("--focus-if-present", "Bay").strip() == "focused")
    alice.xdo("key", "shift+F10")
    alice.press_button("Explore rooms")
    alice.button_bounds("Back to rooms")
    alice.press_button("Outside space")
    until("explored Bay's joined child", lambda: alice.selected() != original["room"])
    alice.xdo("key", "alt+Left")
    until("returned to the original chat", lambda: alice.selected() == original["room"])
    alice.see("SpaceDraft", left=440)
    print("PASS: an ordinary member explored Bay's child room and returned through navigation history to the saved chat and draft.", flush=True)
    preferences()
    alice.press_button("Show space members' DMs: on")
    until("ordinary member changed Bay preferences", lambda: "Show space members' DMs: off" in json.loads(alice.accessible_controls()))
    alice.press_button("Personal back to space rooms")
    until("DM hidden in Bay", lambda: not visible_dm())
    alice.click("Lab", right=68)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("SpaceDraft", left=440)
    until("focus restored Lab", lambda: alice.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
    alice.xdo("key", "shift+F10")
    until("space Home focused after restart", lambda: "Space home" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Down", "Down", "Down")
    until("space preference focused after restart", lambda: "Personal space preferences" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Return")
    alice.button_bounds("Show space members' DMs: off")
    assert "Show space members' DMs: off" in json.loads(alice.accessible_controls())
    alice.press_button("Use default space People setting")
    alice.press_button("Personal back to space rooms")
    until("reset includes Bay's member despite Bay's separate override", visible_dm)
    assert peer.wait(timeout=90) == 0
    session = alice.session()["session"]
    selection = alice.data / alice.session()["store"] / "selection.json"
    space = json.loads(selection.read_text())["space"]
    path = "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/rooms/" + quote(space, safe="") + "/account_data/im.vector.web.settings"
    with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + path, headers={"Authorization":"Bearer " + session["access_token"]})) as result:
        assert json.load(result) == {"other":{"keep":True}}
    print("PASS: People is private to the account in each space. The reset kept other room settings and the open draft.", flush=True)
    public_selection = json.loads(selection.read_text())
    for restart in (False, True):
        if restart:
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
        until("focus public Cove", lambda: alice.accessible_controls("--focus-if-present", "Cove").strip() == "focused")
        alice.xdo("key", "shift+F10")
        alice.button_bounds("Leave Cove")
        alice.xdo("key", "Down")
        until("public-space Invite focused", lambda: "Invite to Cove" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Return")
        alice.press_button("Copy link")
        alice.button_bounds("Link copied")
        link = alice.run("xclip", "-selection", "clipboard", "-o").stdout
        target = unquote(urlsplit(link).fragment.partition("?")[0]).removeprefix("/")
        assert target.startswith("!") and "/" not in target, link
        path = "/_matrix/client/v3/rooms/" + quote(target, safe="") + "/state/m.room.name"
        with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + path,
                             headers={"Authorization":"Bearer " + session["access_token"]})) as result:
            assert json.load(result)["name"] == "Cove"
        screenshot = alice.config.parent / "space-share-code.png"
        alice.run("import", "-window", alice.window, str(screenshot))
        code = subprocess.run(["zbarimg", "-q", "--raw", str(screenshot)], capture_output=True, text=True)
        assert code.stdout.strip() == link
        alice.xdo("key", "Escape")
        alice.see("SpaceDraft", left=440)
        assert json.loads(selection.read_text()) == public_selection
    print("PASS: a public-space member without invite permission opened Invite, copied Cove's room-only link and decoded its QR code. Restart kept the action working and the original selection and draft intact.", flush=True)
    def api(path):
        with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + "/_matrix/client/v3/" + path,
                             headers={"Authorization":"Bearer " + session["access_token"]})) as result:
            return json.load(result)
    def create_form():
        until("focus Lab for creation", lambda: alice.accessible_controls("--focus-if-present", "Lab").strip() == "focused")
        alice.xdo("key", "shift+F10")
        alice.press_button("Create room in Lab")
        alice.button_bounds("Cancel room creation")
    before_rooms = set(api("joined_rooms")["joined_rooms"])
    create_form()
    alice.press_button("Cancel room creation")
    alice.button_bounds("Jump to room")
    assert set(api("joined_rooms")["joined_rooms"]) == before_rooms
    assert json.loads(selection.read_text()) == public_selection
    # A personal list first tries a space where this member cannot add children.
    # Retrying must link the already-created room to Lab, not create it again.
    main = alice.config / "mods/personal-rooms/main.js"
    source = main.read_text()
    link = 'await setSpaceChild(parent.id, this.createdSpaceRoom, false, "");'
    assert link in source
    source = source.replace(link, 'if (!this.deniedSpaceLink) { this.deniedSpaceLink = true; '
        + 'await setSpaceChild(' + json.dumps(bay_selection["space"]) + ', this.createdSpaceRoom, false, ""); }\n'
        + link).replace('"Create room"', '"Create test room"')
    main.write_text(source)
    create_form()
    alice.button_bounds("Create test room")
    alice.click("name", left=70, right=438)
    alice.xdo("type", "Primrose")
    alice.button_bounds("Encryption: on")
    alice.press_button("Create test room")
    alice.button_bounds("Add created room to space")
    new_room = alice.selected()
    assert new_room != original["room"]
    alice.see("Retry", left=70, right=438)
    child_path = "rooms/" + quote(lab_id, safe="") + "/state/m.space.child/" + quote(new_room, safe="")
    try:
        api(child_path)
        raise AssertionError("failed link unexpectedly added the room")
    except HTTPError as error:
        assert error.code == 404
    alice.press_button("Add created room to space")
    until("created room linked to Lab", lambda: json.loads(selection.read_text())["space"] == lab_id)
    alice.button_bounds("Open space menu")
    assert api(child_path)["via"]
    room_path = "rooms/" + quote(new_room, safe="") + "/state/"
    assert api(room_path + "m.space.parent/" + quote(lab_id, safe=""))["via"]
    assert api(room_path + "m.room.encryption")["algorithm"] == "m.megolm.v1.aes-sha2"
    assert api(room_path + "m.room.join_rules")["join_rule"] == "invite"
    assert set(api("joined_rooms")["joined_rooms"]) == before_rooms | {new_room}
    alice.press_button("Encrypted workshop")
    until("original room after child creation", lambda: alice.selected() == original["room"])
    alice.see("SpaceDraft", left=440)
    assert alice.selected() == original["room"]
    print("PASS: cancelling room creation changed no membership. A personal list created one encrypted private room, retained its ID after a forbidden child link, and retried into Lab with both hierarchy links. The original draft survived.", flush=True)

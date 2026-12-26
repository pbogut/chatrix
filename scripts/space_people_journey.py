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
    page.keyboard.press("Control+k")
    picker = page.locator(".mx_SpotlightDialog")
    picker.get_by_role("textbox").fill("Lab")
    result = picker.locator(".mx_SpotlightDialog_option").filter(has_text="Lab")
    expect(result.locator(".mx_SpotlightDialog_option--notifications")).to_have_count(0)
    expect(result.locator(".mx_SpotlightDialog_option--menu")).to_be_visible()
    assert result.locator(".mx_SpotlightDialog_option--menu").bounding_box()["x"] == 856
    result.locator(".mx_SpotlightDialog_option--menu").click()
    manage = page.get_by_role("menuitem", name="Manage & explore rooms")
    expect(manage).to_be_visible()
    subspace = page.get_by_role("menuitem", name="Space", exact=True)
    expect(subspace).to_contain_text("Beta", ignore_case=True)
    print("Element space menu:", manage.bounding_box(), subspace.bounding_box(), flush=True)
    expect(page.get_by_role("menuitem", name="Settings", exact=True)).to_be_visible()
    page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + "/element-picker-space.png")
    page.keyboard.press("Escape")
    expect(picker).to_be_visible()
    page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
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
        expect(page.get_by_role("menuitem")).to_have_text(["Space home", "Invite", "Preferences", "Space settings"])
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
    def picker_options(name):
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", name)
        x, y, w, h = alice.button_bounds("Open space " + name)
        assert [x, y, w, h] == [240, 244, 640, 36]
        assert alice.button_bounds("Space options: " + name) == [x+w-24, y+8, 20, 20]
        assert "Notification options: " + name not in json.loads(alice.accessible_controls())
        alice.xdo("mousemove", "--window", alice.window, x+w-14, y+18, "click", 1)
        until("focused Space home", lambda: "Space home" in json.loads(alice.accessible_controls("--focused")))
    picker_options("Lab")
    manage = alice.button_bounds("Manage & explore rooms")
    subspace = alice.button_bounds("Create space in Lab")
    assert manage == [853, 400, 236, 38] and subspace == [853, 584, 236, 38], (manage, subspace)
    x, y, w, h = subspace
    assert 800 < alice.color_area((122, 172, 244), f"50x{h}+{x+w-66}+{y}") < 950
    print("Chatrix space menu:", manage, subspace, flush=True)
    alice.button_bounds("Space settings")
    assert "Leave Lab" not in json.loads(alice.accessible_controls())
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-picker-space.png")
    alice.xdo("key", "End")
    until("last owner option", lambda: "Create space in Lab" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Up", "Return")
    alice.press_button("Cancel room creation")
    alice.button_bounds("Jump to room")
    picker_options("Lab")
    alice.press_button("Create space in Lab")
    alice.button_bounds("Save space")
    alice.xdo("type", "Primrose")
    alice.see("Primrose", left=70, right=438)
    picker_options("Lab")
    alice.press_button("Space preferences")
    alice.button_bounds("Show space members' DMs: on")
    alice.click("SpaceDraft", left=440)
    picker_options("Lab")
    alice.press_button("Create space in Lab")
    alice.button_bounds("Save space")
    alice.xdo("key", "End", "type", " Garden")
    alice.see("Garden", left=70, right=438)
    alice.see("Primrose", left=70, right=438)
    alice.press_button("Cancel space creation")
    alice.button_bounds("Jump to room")
    picker_options("Bay")
    alice.button_bounds("Explore rooms")
    assert not {"Create room in Bay", "Create space in Bay", "Space settings", "Invite to Bay"}.intersection(json.loads(alice.accessible_controls()))
    alice.xdo("key", "End", "Return")
    alice.button_bounds("Confirm leave")
    alice.press_button("Cancel")
    alice.see("SpaceDraft", left=440)
    assert json.loads(selection.read_text()) == original
    print("PASS: Ctrl+K offered Lab creation and preferences, and only exploration and leave review in Bay. Cancelling preserved the chat, group and draft.", flush=True)
    x, y, w, h = alice.button_bounds("Lab")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
    alice.button_bounds("Space settings")
    assert "Leave Lab" not in json.loads(alice.accessible_controls())
    for key, name in (("Down", "Invite to Lab"), ("Down", "Manage and explore rooms"), ("Down", "Space preferences"),
                      ("Down", "Space settings"), ("Down", "Create room in Lab"), ("Down", "Create space in Lab"), ("Down", "Space home"),
                      ("Up", "Create space in Lab"), ("Home", "Space home"), ("End", "Create space in Lab"),
                      ("Up", "Create room in Lab"), ("Up", "Space settings")):
        alice.xdo("key", key)
        until("space menu focus " + name, lambda: name in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Return")
    alice.button_bounds("Security & Privacy")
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
        alice.focus_button("Lab")
        alice.xdo("key", key)
        until("space Home focused", lambda: "Space home" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Down", "Down", "Down")
        until("space choice focused", lambda: "Personal space preferences" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Escape")
        until("Escape restores Lab", lambda: "Lab" in json.loads(alice.accessible_controls("--focused")))
    assert json.loads(selection.read_text()) == original
    alice.see("SpaceDraft", left=440)
    print("PASS: Lab's context preferences opened without selecting Lab and survived a personal room-list reload. The personal rail's Shift+F10 and Menu focused the choice; Escape restored the avatar and kept the chat and draft.", flush=True)
    for action in ("Space home", "Manage and explore rooms", "Manage & explore rooms"):
        if action == "Manage & explore rooms":
            picker_options("Lab")
            alice.xdo("key", "Down", "Down", "Return")
        else:
            alice.focus_button("Lab")
            alice.xdo("key", "shift+F10")
            alice.press_button(action)
        alice.button_bounds("Back to rooms")
        alice.button_bounds("Encrypted workshop")
        assert alice.selected() == original["room"]
        alice.see("SpaceDraft", left=440)
        alice.press_button("Back to rooms")
        alice.button_bounds("Open space menu")
    print("PASS: Home and Manage and explore selected Lab's contents through the personal rail and list, keeping the open chat and draft.", flush=True)
    lab_id = json.loads(selection.read_text())["space"]
    alice.focus_button("Open space menu")
    alice.xdo("key", "Return")
    until("space header menu focused", lambda: "Space home" in json.loads(alice.accessible_controls("--focused")))
    for key, target in [("Up", "Space settings"), ("Home", "Space home"), ("Down", "Invite to Lab"),
                        ("Down", "Space preferences"), ("End", "Space settings"), ("Down", "Space home")]:
        alice.xdo("key", key)
        until("header focus " + target, lambda: target in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Return")
    alice.press_button("Back to rooms")
    alice.space_menu("Invite to Lab")
    alice.button_bounds("Find people")
    x, y, w, h = alice.button_bounds("Close", 70, 438)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.button_bounds("Open space menu")
    assert alice.selected() == original["room"]
    alice.see("SpaceDraft", left=440)
    print("PASS: the space header menu wrapped through Lab's four actions. Space home and Invite kept the selected room and draft.", flush=True)
    if "Dismiss sections announcement" in json.loads(alice.accessible_controls()):
        alice.press_button("Dismiss sections announcement")
    alice.press_button("New conversation")
    alice.press_button("New room")
    alice.button_bounds("Cancel room creation")
    alice.see("Lab", left=74, right=438)
    alice.press_button("Cancel room creation")
    alice.button_bounds("Open space menu")
    alice.see("SpaceDraft", left=440)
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
        picker_options("Lab")
        alice.press_button("Invite to Lab")
        alice.button_bounds("Find people")
        if not send:
            alice.xdo("type", "@bob:chatrix.test")
            alice.button_bounds("Send invitation")
        if send:
            alice.press_button("Send invitation")
            until("space invitation reached Bob", lambda: "@bob:chatrix.test" in invited())
        close_invite()
        assert ("@bob:chatrix.test" in invited()) == send
        assert json.loads(selection.read_text()) == invite_selection and alice.selected() == original["room"]
    alice.see("SpaceDraft", left=440)
    print("PASS: Ctrl+K focused Lab's invitation form in the personal room list. Closing sent nothing. Reopening kept Bob's ID and Send invitation kept the group, chat and draft.", flush=True)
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
    alice.press_button("Expand Lab")
    alice.press_button("Bay")
    until("Bay inherits People independently", visible_dm)
    alice.press_button("Open space menu")
    alice.button_bounds("Space preferences")
    assert not {"Invite to Bay", "Space settings", "Leave Bay"}.intersection(json.loads(alice.accessible_controls()))
    alice.xdo("key", "End")
    until("Bay's last choice is Preferences", lambda: "Space preferences" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Escape")
    until("Escape restores the space menu button", lambda: "Open space menu" in json.loads(alice.accessible_controls("--focused")))
    alice.press_button("New conversation")
    alice.button_bounds("Start chat")
    assert "New room" not in json.loads(alice.accessible_controls())
    alice.xdo("key", "Escape")
    until("closed Bay's compose menu", lambda: "Start chat" not in json.loads(alice.accessible_controls()))
    print("PASS: the personal room list offered New room in Lab and hid it in Bay where Alice cannot add children.", flush=True)
    x, y, w, h = alice.button_bounds("Bay")
    bay_selection = json.loads(selection.read_text())
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
    alice.button_bounds("Leave Bay")
    assert "Space settings" not in json.loads(alice.accessible_controls())
    assert "Invite to Bay" not in json.loads(alice.accessible_controls())
    assert "Create room in Bay" not in json.loads(alice.accessible_controls())
    assert "Create space in Bay" not in json.loads(alice.accessible_controls())
    alice.xdo("key", "End")
    until("Leave Bay focused", lambda: "Leave Bay" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "space")
    alice.button_bounds("Confirm leave")
    alice.press_button("Cancel")
    until("cancelled leave restores Bay rooms", visible_dm)
    assert json.loads(selection.read_text()) == bay_selection, (bay_selection, json.loads(selection.read_text()))
    alice.see("SpaceDraft", left=440)
    print("PASS: Lab's owner opened Settings from its avatar. Bay's ordinary member saw Leave instead; cancelling preserved membership, selection and the draft.", flush=True)
    alice.focus_button("Bay")
    alice.xdo("key", "shift+F10")
    alice.press_button("Explore rooms")
    alice.button_bounds("Back to rooms")
    assert "Space settings" not in json.loads(alice.accessible_controls())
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
    alice.focus_button("Lab")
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
    alice.enable_device_tools()
    key = "Spaces.showPeopleInSpace"
    alice.press_button("Quick settings")
    alice.press_button("Developer tools")
    alice.press_button("Settings explorer")
    alice.press_button(key)
    alice.button_bounds("Back to settings list")
    assert not any(b.startswith("Edit ") for b in json.loads(alice.accessible_controls()))
    alice.press_button("Close")
    picker_options("Lab")
    x, y, w, h = alice.button_bounds("View timeline for Lab")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.button_bounds("Room info: Lab")
    def edit_people(value, expected):
        scope = "Your account in this room"
        alice.edit_setting(key, scope, value, "true", editors=(scope,), expected_room=expected)
    edit_people(False, "false")
    until("explorer hid nested DM in Lab", lambda: not visible_dm())
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.button_bounds("Room info: Lab")
    assert not visible_dm()
    edit_people(None, "true")
    until("explorer reset revealed nested DM", visible_dm)
    with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + path,
                         headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})) as result:
        assert json.load(result) == {"other":{"keep":True}}
    alice.press_button("Encrypted workshop")
    alice.see("SpaceDraft", left=440)
    print("PASS: a regular room locked People. Lab's timeline offered only the personal editor. Its override hid the nested DM across restart and null restored it without losing the workshop draft or other space settings.", flush=True)
    public_selection = until("workshop selection saved", lambda:
        (saved := json.loads(selection.read_text()))["room"] == original["room"] and saved)
    for restart in (False, True):
        if restart:
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.button_bounds("Cove")
            picker_options("Cove")
        else:
            alice.focus_button("Cove")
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
        current = json.loads(selection.read_text())
        assert current == public_selection, (restart, current, public_selection)
    print("PASS: a public-space member without invite permission opened Invite, copied Cove's room-only link and decoded its QR code. Restart kept the action working and the original selection and draft intact.", flush=True)
    alice.press_button("Cove")
    until("Cove selected", lambda: json.loads(selection.read_text())["space"] == target)
    preferences()
    alice.press_button("Show space members' DMs: on")
    alice.button_bounds("Show space members' DMs: off")
    alice.press_button("Personal back to space rooms")
    alice.button_bounds("Start chat")
    assert "New room" not in json.loads(alice.accessible_controls())
    alice.press_button("Start chat")
    alice.button_bounds("Find or message")
    alice.press_button("Back to rooms")
    alice.press_button("Filter by People")
    until("empty People filter", lambda: "You don’t have direct chats with anyone yet" in json.loads(alice.accessible_controls("--status")))
    alice.press_button("Filter by People")
    preferences()
    alice.press_button("Use default space People setting")
    alice.press_button("Personal back to space rooms")
    until("Cove shows DM again", visible_dm)
    print("PASS: the personal room list offered only Start chat in empty Cove. People explained the empty list and resetting the space preference brought back the DM.", flush=True)
    alice.space_menu("Invite to Cove")
    alice.press_button("Copy link")
    alice.button_bounds("Link copied")
    assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == link
    alice.xdo("key", "Escape")
    alice.press_button("Lab")
    until("back in Lab", lambda: json.loads(selection.read_text()) == public_selection)
    alice.see("SpaceDraft", left=440)
    def api(path, body=None, method=None, token=None):
        with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + "/_matrix/client/v3/" + path,
                             json.dumps(body).encode() if body is not None else None,
                             headers={"Authorization":"Bearer " + (token or session["access_token"]),
                                      "Content-Type":"application/json"}, method=method)) as result:
            return json.load(result)
    def create_form():
        alice.focus_button("Lab")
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
    before_spaces = set(api("joined_rooms")["joined_rooms"])
    def subspace_form():
        alice.focus_button("Lab")
        alice.xdo("key", "shift+F10")
        try:
            alice.press_button("Create space in Lab")
        except AssertionError:
            print("Subspace menu controls:", alice.accessible_controls(), flush=True)
            print("Subspace menu focus:", alice.accessible_controls("--focused"), flush=True)
            alice.run("import", "-window", alice.window, str(alice.config.parent / "subspace-menu-failure.png"))
            raise
        alice.button_bounds("Save space")
    subspace_form()
    alice.button_bounds("Subspace access: space members")
    alice.press_button("Cancel space creation")
    alice.button_bounds("Open space menu")
    assert set(api("joined_rooms")["joined_rooms"]) == before_spaces
    bob_token = api("login", {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                            "password":"chatrix-test-password"})["access_token"]
    api("join/" + quote(lab_id, safe=""), {}, token=bob_token)
    for name, members_can_join in (("Meadow", True), ("Grove", False)):
        subspace_form()
        if not members_can_join:
            alice.press_button("Subspace access: space members")
            alice.button_bounds("Subspace access: invite only")
        alice.click("name", left=70, right=438)
        alice.xdo("type", name)
        alice.press_button("Save space")
        def created():
            added = set(api("joined_rooms")["joined_rooms"]) - before_spaces
            return next(iter(added), None)
        subspace = until("created subspace " + name, created)
        path = "rooms/" + quote(subspace, safe="") + "/state/"
        child = "rooms/" + quote(lab_id, safe="") + "/state/m.space.child/" + quote(subspace, safe="")
        until("subspace selected", lambda: json.loads(selection.read_text())["space"] == subspace)
        alice.button_bounds("Open space menu")
        assert api(path + "m.room.create")["type"] == "m.space"
        assert api(child)["via"] and api(path + "m.space.parent/" + quote(lab_id, safe=""))["via"]
        rule = api(path + "m.room.join_rules")
        if members_can_join:
            assert rule == {"join_rule":"restricted", "allow":[{"type":"m.room_membership", "room_id":lab_id}]}
            api("join/" + quote(subspace, safe=""), {}, token=bob_token)
        else:
            assert rule["join_rule"] == "invite"
            try:
                api("join/" + quote(subspace, safe=""), {}, token=bob_token)
                raise AssertionError("parent membership bypassed invite-only access")
            except HTTPError as error:
                assert error.code == 403
        before_spaces.add(subspace)
        alice.see("SpaceDraft", left=440)
    api("logout", {}, token=bob_token)
    alice.focus_button("Lab")
    alice.xdo("key", "shift+F10")
    alice.press_button("Space settings")
    alice.press_button("Security & Privacy")
    alice.press_button("Anyone can join")
    alice.see("public")
    assert api("rooms/" + quote(lab_id, safe="") + "/state/m.room.join_rules")["join_rule"] == "public"
    alice.press_button("Back to chat")
    alice.button_bounds("Open space menu")
    subspace_form()
    alice.button_bounds("Space visibility: public")
    assert "Subspace access: space members" not in json.loads(alice.accessible_controls())
    alice.press_button("Cancel space creation")
    assert set(api("joined_rooms")["joined_rooms"]) == before_spaces
    print("PASS: subspace cancellation created nothing. Meadow allows Lab members to join without an invitation; Grove rejects them until invited. Both hierarchy links exist, public parents default to public access, and the original draft stays open.", flush=True)

"""Compare direct messages from members of a nested space in both room lists."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def element(page):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    if later.is_visible():
        later.click()
    page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab", exact=True).click()
    dm = page.get_by_test_id("room-name").filter(has_text="Workshop DM")
    expect(dm).to_be_visible()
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
        return any(word["text"] == "DM" for word in alice.words(region=(74, 438)))
    def preferences():
        alice.press_button("Open space menu")
        alice.press_button("Space preferences")
    alice.type_message("SpaceDraft", left=440)
    alice.click("Lab", right=68)
    until("subspace member's DM in Lab", visible_dm)
    peer = open_element("--space-people")
    def hidden():
        assert peer.poll() is None
        return not visible_dm()
    until("Element disabled People in Lab", hidden, timeout=100)
    alice.click("Home", right=68)
    until("DM stays on Home", visible_dm)
    alice.click("Lab", right=68)
    alice.click("Bay", left=74, right=438)
    until("Bay inherits People independently", visible_dm)
    preferences()
    alice.press_button("Show space members' DMs: on")
    until("ordinary member changed Bay preferences", lambda: "Show space members' DMs: off" in json.loads(alice.accessible_controls()))
    alice.press_button("Back to space rooms")
    until("DM hidden in Bay", lambda: not visible_dm())
    alice.click("Lab", right=68)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("SpaceDraft", left=440)
    preferences()
    assert "Show space members' DMs: off" in json.loads(alice.accessible_controls())
    alice.press_button("Use default space People setting")
    alice.press_button("Back to space rooms")
    until("reset includes Bay's member despite Bay's separate override", visible_dm)
    assert peer.wait(timeout=90) == 0
    session = alice.session()["session"]
    selection = alice.data / alice.session()["store"] / "selection.json"
    space = json.loads(selection.read_text())["space"]
    path = "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/rooms/" + quote(space, safe="") + "/account_data/im.vector.web.settings"
    with urlopen(Request(os.environ["CHATRIX_TEST_SERVER"] + path, headers={"Authorization":"Bearer " + session["access_token"]})) as result:
        assert json.load(result) == {"other":{"keep":True}}
    print("PASS: People is private to the account in each space. The reset kept other room settings and the open draft.", flush=True)

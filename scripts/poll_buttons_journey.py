"""Check poll-button visibility at the device, account and deployment levels."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


KEY = "MessageComposerInput.showPollsButton"


def element(page):
    from playwright.sync_api import expect
    composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
    composer.fill("/devtools")
    composer.press("Enter")
    page.get_by_text("Settings explorer", exact=True).click()
    page.locator(".mx_DevTools_SettingsExplorer input").fill(KEY)
    page.locator(".mx_DevTools_SettingsExplorer_edit").click()
    fields = page.locator(".mx_DevTools_content textarea")
    fields.nth(0).fill(json.dumps({"account":False}))
    fields.nth(1).fill(json.dumps({"account":False}))
    with page.expect_response(lambda r: r.request.method == "PUT" and
                              r.url.endswith("/account_data/im.vector.web.settings")) as saved:
        page.get_by_role("button", name="Save setting values").click()
    assert saved.value.ok
    page.keyboard.press("Escape")
    page.locator(".mx_MessageComposer_buttonMenu").click()
    menu = page.locator(".mx_MessageComposer_Menu")
    expect(menu.get_by_text("Voice Message", exact=True)).to_be_visible()
    poll = menu.get_by_text("Poll", exact=True)
    expect(poll).to_have_count(0)
    Path(os.environ["CHATRIX_POLL_MENU_READY"]).touch()
    expect(poll).to_be_visible(timeout=120000)
    poll.click()
    expect(page.get_by_role("dialog").last).to_contain_text("poll", ignore_case=True)
    print("PASS: Element's open composer menu gained Poll after Chatrix changed the account setting. Selecting it opened the poll editor.", flush=True)


def chatrix(app, server, until, open_element, root):
    app.click("DM", left=70, right=438)
    app.type_message("Sorrel")
    def api(path, data=None):
        req = Request(server + "/_matrix/client/v3/" + path,
                      data=None if data is None else json.dumps(data).encode(), method="GET" if data is None else "PUT",
                      headers={"Authorization":"Bearer " + app.session()["session"]["access_token"], "Content-Type":"application/json"})
        with urlopen(req) as response:
            return json.load(response)
    send = "rooms/" + quote(app.selected(), safe="") + "/send/m.room.message/"
    tree = api(send + "root", {"msgtype":"m.text", "body":"Beech"})["event_id"]
    api(send + "reply", {"msgtype":"m.text", "body":"Branch", "m.relates_to":{"rel_type":"m.thread",
        "event_id":tree, "is_falling_back":True, "m.in_reply_to":{"event_id":tree}}})
    app.press_button("Room info")
    app.click("Threads", left=800)
    app.click("Beech", left=800)
    app.type_message("Thyme", left=800)
    def shown(expected):
        def check():
            buttons = json.loads(app.accessible_controls())
            return "Send message" in buttons and "Choose thread emoji" in buttons and all(
                (key in buttons) == expected for key in ("Create poll", "Create thread poll"))
        until(f"both composers show poll button: {expected}", check)
    def change(button):
        app.xdo("key", "ctrl+comma")
        app.press_button("Preferences")
        app.press_button(button)
        app.press_button("Back to chat")
    shown(True)
    path = "user/%40alice%3Achatrix.test/account_data/im.vector.web.settings"
    try:
        prefs = api(path)
    except HTTPError as e:
        if e.code != 404: raise
        prefs = {}
    api(path, {**prefs, "org.example.keep":{"key":"pear"}})
    ready = root / "element-poll-menu-open"
    peer = open_element("--poll-buttons", CHATRIX_POLL_MENU_READY=str(ready))
    until("Element changed its account setting", lambda: ready.exists() or peer.poll() is not None, timeout=90)
    assert ready.exists()
    shown(False)
    change("Show polls button on this device: off")
    shown(True)
    assert api(path)[KEY] is False
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    (app.config / "config.json").write_text(json.dumps({"setting_defaults":{KEY:False}}))
    app.start()
    shown(True)
    change("Use account polls button")
    shown(False)
    change("Show polls button for this account: off")
    shown(True)
    assert peer.wait(timeout=40) == 0
    change("Restore default polls button")
    shown(False)
    final = api(path)
    assert KEY not in final and final["org.example.keep"] == {"key":"pear"}
    app.see("Thyme", left=800)
    app.see("Sorrel", left=440, right=800)
    print("PASS: a device override restored both Poll buttons without changing Element. Restart kept it; resetting the account override inherited the disabled deployment default and preserved both drafts.", flush=True)

"""Check inline mention pictures in a room and its thread against Element's account setting."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data

LABEL = "Show avatars in user, room and event mentions"
KEY = "Pill.shouldHidePillAvatar"


def element(page):
    from playwright.sync_api import expect
    dialog = page.locator(".mx_UserSettingsDialog")
    def preferences():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog.get_by_text("Preferences", exact=True).first.click()
    preferences()
    switch = dialog.get_by_role("switch", name=LABEL)
    expect(switch).to_be_checked()
    dialog.get_by_text(LABEL, exact=True).click()
    expect(switch).not_to_be_checked()
    page.keyboard.press("Escape")
    expect(page.get_by_text("Sweetpea", exact=True).first).to_be_visible(timeout=180000)
    preferences()
    expect(switch).to_be_checked()
    print("PASS: after the Chatrix account reset, Element showed mention avatars enabled on returning to Preferences.", flush=True)


def run(app, server, until, open_element):
    workshop = app.selected()
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    room = app.selected()
    session = app.session()["session"]
    def request(method, path, body, token=None):
        headers = {"Content-Type":"application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = Request(server + "/_matrix/client/v3/" + path, method=method, headers=headers, data=json.dumps(body).encode())
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    token = request("POST", "login", {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                                      "password":"chatrix-test-password"})["access_token"]
    def message(word, html, thread=None):
        content = {"msgtype":"m.text", "body":word, "format":"org.matrix.custom.html", "formatted_body":html}
        if thread:
            content["m.relates_to"] = {"rel_type":"m.thread", "event_id":thread, "is_falling_back":True, "m.in_reply_to":{"event_id":thread}}
        return request("PUT", "rooms/" + quote(room, safe="") + "/send/m.room.message/" + word, content, token)["event_id"]
    def permalink(target):
        return "https://matrix.to/#/" + quote(target, safe=":")
    root = message("Orchid", 'Orchid <a href="https://matrix.to/#/@bob:chatrix.test">Bob</a>')
    message("Juniper", f'Juniper <a href="{permalink(workshop)}">Workshop</a>', root)

    def picture(word, color, left):
        row = app.see(word, left=left)
        x, y = int(row["left"]) + int(row["width"]), int(row["top"])
        return app.color_area(color, f"30x26+{x}+{y-4}")
    blue, pink = (42, 191, 206), (237, 74, 163)
    until("user picture beside Orchid", lambda: picture("Orchid", blue, 440) > 100)
    app.press_button("Room info")
    app.press_button("Threads")
    app.click("Orchid", left=800)
    until("room picture beside Juniper in the reply", lambda: picture("Juniper", pink, 800) > 100)
    peer = open_element("--mention-images", CHATRIX_TEST_ROOM=room)
    settings = "im.vector.web.settings"
    until("Element disabled mention avatars", lambda: account_data(server, session, settings).get(KEY) is True, timeout=120)
    until("room and thread followed Element", lambda: picture("Orchid", blue, 440) == 0 and picture("Juniper", pink, 800) == 0)
    def change(button):
        app.xdo("key", "ctrl+comma")
        app.press_button("Preferences")
        app.press_button(button)
        app.press_button("Back to chat")
    change("Show mention avatars on this device: off")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("device override in restored room and thread", lambda: picture("Juniper", pink, 800) > 100 and picture("Orchid", blue, 440) > 100)
    assert account_data(server, session, settings)[KEY] is True
    change("Use account mention avatars")
    until("inherited hidden thread picture", lambda: picture("Juniper", pink, 800) == 0)
    change("Restore default mention avatars")
    until("default shows the thread picture", lambda: picture("Juniper", pink, 800) > 100)
    assert KEY not in account_data(server, session, settings)
    message("Sweetpea", "Sweetpea")
    assert peer.wait(timeout=60) == 0
    print("PASS: the room user link showed Bob's blue avatar and the thread room link showed the pink workshop avatar. Both followed Element's account change and the device override across restart.", flush=True)

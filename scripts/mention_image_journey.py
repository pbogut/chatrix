"""Check inline mention pictures in a room and its thread against Element's account setting."""
import json
import os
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
    page.keyboard.press("Escape")
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    tile = page.locator(".mx_RoomView_body .mx_EventTile").filter(has_text="Alder")
    tile.locator(".mx_EventTile_line").hover()
    tile.get_by_role("button", name="Options", exact=True).click()
    page.get_by_text("Forward", exact=True).last.click()
    forward = page.locator(".mx_ForwardDialog")
    entry = forward.locator(".mx_ForwardList_entry").filter(has_text="Workshop DM")
    if artifacts := os.environ.get("CHATRIX_TEST_ARTIFACTS"):
        page.screenshot(path=artifacts + "/element-forward-mentions.png")
    entry.locator(".mx_ForwardList_sendButton").click()
    expect(entry.locator(".mx_ForwardList_sent")).to_be_visible()


def run(app, server, until, open_element):
    workshop = app.selected()
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    app.button_bounds("Developer mode: on")
    app.press_button("Close")
    room = app.selected()
    session = app.session()["session"]
    def request(method, path, body, token=None):
        headers = {"Content-Type":"application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = Request(server + "/_matrix/client/v3/" + path, method=method, headers=headers,
                      data=None if body is None else json.dumps(body).encode())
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
    def explorer(scope, value, expected):
        app.press_button("Quick settings")
        app.press_button("Developer tools")
        app.press_button("Settings explorer")
        app.press_button("Pill.shouldShowPillAvatar")
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
        until("mention-avatar explorer value", lambda: "Value: " + str(expected).lower() in json.loads(app.accessible_controls("--status")))
        app.press_button("Close")
    explorer("Device", "true", True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("device override in restored room and thread", lambda: picture("Juniper", pink, 800) > 100 and picture("Orchid", blue, 440) > 100)
    assert account_data(server, session, settings)[KEY] is True
    change("Use account mention avatars")
    until("inherited hidden thread picture", lambda: picture("Juniper", pink, 800) == 0)
    explorer("Account", "null", True)
    until("default shows the thread picture", lambda: picture("Juniper", pink, 800) > 100)
    assert KEY not in account_data(server, session, settings)
    # The source mentions include the forwarding account and an unrelated
    # user. The copy should derive its notifications from the body alone.
    prefix = "rooms/" + quote(room, safe="")
    def tagged(word):
        body = {"msgtype":"m.text", "body":word + " Bob Alice @room", "format":"org.matrix.custom.html",
                "formatted_body":word + ' <a href="https://matrix.to/#/@bob:chatrix.test">Bob</a>'
                ' <a href="https://matrix.to/#/@alice:chatrix.test">Alice</a> @room'
                 ' <code><a href="https://matrix.to/#/@code:chatrix.test">Code</a></code>'
                 ' <span data-mx-maths="x"><a href="https://matrix.to/#/@math:chatrix.test">Math</a></span>'
                 ' @plain:chatrix.test',
                "m.mentions":{"user_ids":["@alice:chatrix.test", "@extra:chatrix.test"]}}
        request("PUT", prefix + "/send/m.room.message/" + word, body, token)
    def copy(word):
        history = request("GET", prefix + "/messages?dir=b&limit=15", None, token)
        return next((e["content"] for e in history["chunk"] if e["sender"] == session["user_id"]
                     and e["content"].get("body", "").startswith(word)), None)
    tagged("Alder")
    message("Sweetpea", "Sweetpea")
    assert peer.wait(timeout=60) == 0
    reference = until("Element's forwarded mention", lambda: copy("Alder"))
    print("Element forwarded mentions:", reference.get("m.mentions"), flush=True)
    assert reference["m.mentions"] == {"user_ids":["@bob:chatrix.test"], "room":True}
    print("PASS: the room user link showed Bob's blue avatar and the thread room link showed the pink workshop avatar. Both followed Element's account change and the device override across restart.", flush=True)

    app.press_button("Close")
    until("thread closed", lambda: "Thread options" not in json.loads(app.accessible_controls()))
    def open_forward(word):
        row = app.see(word, left=440)
        app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        app.press_button("Forward")
        app.button_bounds("Send: Workshop DM")
    tagged("Briar")
    open_forward("Briar")
    preview = "450x48+360+176"
    until("Bob's mention picture in Forward", lambda: app.color_area(blue, preview) > 100)
    if artifacts := os.environ.get("CHATRIX_TEST_ARTIFACTS"):
        app.run("import", "-window", app.window, artifacts + "/chatrix-forward-mentions.png")
    app.press_button("Send: Workshop DM")
    app.button_bounds("Queued: Workshop DM")
    app.xdo("key", "Escape")
    forwarded = until("Chatrix's forwarded mention", lambda: copy("Briar"))
    assert forwarded["m.mentions"] == reference["m.mentions"] and "m.relates_to" not in forwarded, forwarded
    print("PASS: both forwards notified Bob and the room, excluding Alice, plain IDs, code, math and unrelated source metadata.", flush=True)
    latest = request("GET", "rooms/" + quote(workshop, safe="") + "/messages?dir=b&limit=1", None, token)["chunk"][0]
    def event_link(target_room, event):
        href = permalink(target_room) + "/" + quote(event, safe="")
        return f'<a href="{href}">{href}</a>'
    local = event_link(room, root)
    remote = event_link(workshop, latest["event_id"])
    unknown = event_link(room, "$not-loaded")
    message("Fennel", "Fennel " + local)
    message("Clover", "Clover " + remote)
    message("Myrtle", "Myrtle " + unknown)
    icon = (113, 132, 148)
    until("sender on same-room event", lambda: picture("Fennel", blue, 440) > 100)
    until("target room on cross-room event", lambda: picture("Clover", pink, 440) > 100)
    until("unresolved event link icon", lambda: picture("Myrtle", icon, 440) > 8)
    change("Show mention avatars on this device: on")
    until("resolved event avatars hidden", lambda: picture("Fennel", blue, 440) == 0 and picture("Clover", pink, 440) == 0)
    assert picture("Myrtle", icon, 440) > 8
    open_forward("Clover")
    assert app.color_area(pink, preview) == 0
    app.xdo("key", "Escape")
    until("Forward closed", lambda: "Close Forward" not in json.loads(app.accessible_controls()))
    app.type_message("PetalDraft")
    label = app.see("Clover", left=440)
    app.xdo("mousemove", "--window", app.window, int(label["left"]) + int(label["width"]) + 24,
            int(label["top"]) + int(label["height"]) // 2, "click", 1)
    until("event link opened workshop with pictures hidden", lambda: app.selected() == workshop)
    app.xdo("key", "alt+Left")
    app.see("PetalDraft", left=440)
    change("Use account mention avatars")
    print("PASS: resolved event links showed the sender or target room. Disabling pictures kept the unresolved link icon. The cross-room link still opened and Back restored the DM draft.", flush=True)

    link = '<a href="https://matrix.to/#/@bob:chatrix.test">Bob</a>'
    message("Yarrow", 'Yarrow <span data-mx-spoiler="Plant">' + link + '</span>')
    message("Lupin", "Lupin <code>" + link + "</code>")
    message("Lotus", "Lotus " + local.replace(f">{permalink(room)}", ">Custom"))
    assert picture("Yarrow", blue, 440) == 0
    assert picture("Lupin", blue, 440) == 0
    assert picture("Lotus", blue, 440) == 0
    app.press_button("Reveal spoiler: Plant")
    until("revealed mention picture", lambda: picture("Yarrow", blue, 440) > 100)
    open_forward("Yarrow")
    assert app.color_area(blue, preview) == 0
    app.xdo("key", "Escape")
    app.press_button("Hide spoiler: Plant")
    print("PASS: Forward showed Bob's picture, respected the device override on Clover and kept Yarrow's revealed picture concealed.", flush=True)
    until("concealed picture removed", lambda: picture("Yarrow", blue, 440) == 0)
    print("PASS: code and a custom-labelled event link kept their text without a picture. Revealing and concealing a spoiler added and removed Bob's inline picture.", flush=True)

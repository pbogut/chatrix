"""Exercise jump on send in a historical room timeline, the live room, and a thread."""
import json
import os
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

from session_record_journey import account_data

KEY = "scrollToBottomOnMessageSent"

def remote_sender(server, room, user):
    base = server + "/_matrix/client/v3/"
    def api(path, body, method, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(base + path, json.dumps(body).encode(), headers, method=method), timeout=10) as response:
            return json.load(response)
    token = api("login", {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":user},
                          "password":"chatrix-test-password"}, "POST")["access_token"]
    def send(word, content=None):
        return api("rooms/" + quote(room, safe="") + "/send/m.room.message/" + word,
                   content or {"msgtype":"m.text", "body":word}, "PUT", token)["event_id"]
    return send


def element(page):
    from playwright.sync_api import expect
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Preferences", exact=True).first.click()
    label = "Jump to the bottom of the timeline when you send a message"
    toggle = dialog.get_by_role("switch", name=label)
    expect(toggle).to_be_checked()
    dialog.get_by_text(label, exact=True).click()
    expect(toggle).not_to_be_checked()
    expect(toggle).to_be_checked(timeout=150000)
    print("PASS: Element's open Preferences restored jump on send after the account reset in Chatrix.", flush=True)
    page.keyboard.press("Escape")
    panel = page.locator(".mx_RoomView_messagePanel")
    panel.hover()
    page.mouse.wheel(0, -600)
    down = page.locator(".mx_JumpToBottomButton_scrollDown")
    badge = page.locator(".mx_JumpToBottomButton_badge")
    expect(down).to_be_visible()
    expect(badge).to_have_count(0)
    server, room = os.environ["CHATRIX_TEST_SERVER"], os.environ["CHATRIX_TEST_ROOM"]
    peer = remote_sender(server, room, "bob")
    peer("ElementMoss")
    expect(badge).to_have_text("1")
    remote_sender(server, room, "alice")("ElementIvy")
    peer("ElementRose")
    expect(badge).to_have_text("2")
    assert down.bounding_box()["height"] == 38
    down.click()
    expect(down).to_have_count(0)
    print("PASS: Element's 38 px jump control counted Bob's two new messages, skipped Alice's own and disappeared on return to live.", flush=True)


def chatrix(app, server, until, open_element):
    app.type_message("Sorrel", left=440)
    workshop = app.selected()
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    room = until("DM selection saved", lambda: (selected := app.selected()) != workshop and selected)
    session = app.session()["session"]
    def request(path, data=None, method=None):
        req = Request(server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/" + path,
                      headers={"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                      method=method or ("PUT" if data is not None else "GET"),
                      data=json.dumps(data).encode() if data is not None else None)
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    def post(key, body, relation=None):
        content = {"msgtype":"m.text", "body":body}
        if relation:
            content["m.relates_to"] = {"rel_type":"m.thread", "event_id":relation, "m.in_reply_to":{"event_id":relation}, "is_falling_back":True}
        return request("send/m.room.message/" + key, content)["event_id"]
    def preferences():
        app.xdo("key", "ctrl+comma")
        app.press_button("Preferences")
    def change(button):
        preferences()
        app.press_button(button)
        app.press_button("Back to chat")
    def explorer(expected, scope=None, value=None):
        app.send("/devtools")
        app.press_button("Settings explorer")
        app.press_button(KEY)
        assert not any(name in json.loads(app.accessible_controls()) for name in
                       ("Edit Shared room", "Edit Your account in this room", "Edit Room on this device"))
        if scope:
            app.press_button("Edit " + scope)
            app.click("JSON", dy=34)
            app.xdo("key", "ctrl+a", "type", value)
            app.press_button("Save setting value")
        until("explorer jump-on-send value", lambda: {
            "Value: " + str(expected).lower(), "Value in this room: " + str(expected).lower()
        }.issubset(set(json.loads(app.accessible_controls("--status")))))
        app.press_button("Close")
    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.button_bounds("Room info: Workshop DM")
        app.button_bounds("Choose room emoji")
    root = post("root", "Arboretum")
    peer_send = remote_sender(server, room, "bob")
    def badge(count):
        label = f"{count} new message" + ("s" if count != 1 else "")
        try:
            until(label + " in jump badge", lambda: label in json.loads(app.accessible_controls("--status")))
        except AssertionError:
            print("Status:", app.accessible_controls("--status"), "buttons:", app.accessible_controls(),
                  "visible:", [r["text"] for r in app.words(region=(440, 1120))], flush=True)
            raise
    reply = post("reply", "Sundial", root)
    for i in range(70):
        post(str(i), f"Seedling {i}")
    event = "im.vector.web.settings"
    peer = open_element("--send-scroll", CHATRIX_TEST_ROOM=room)
    until("Element disabled jump on send", lambda: account_data(server, session, event).get(KEY) is False, timeout=90)
    # Element can write initial defaults before it sees existing account data.
    settings = account_data(server, session, event)
    account_data(server, session, event, {**settings, "org.example.keep":{"orchid":True}})
    restart()
    app.send("/goto https://matrix.to/#/" + quote(room, safe="") + "/" + quote(reply, safe=""))
    until("linked thread reply in historical context", lambda:
          "Return to live" in json.loads(app.accessible_controls()), timeout=90)
    position = int(app.see("Sundial", left=440)["top"])
    peer_send("HistoricalPeer")
    badge(1)
    def sent(body):
        return next((e["content"] for e in request("messages?dir=b&limit=5")["chunk"]
                     if e["content"].get("body") == body), None)
    def visible_message(body, left):
        bounds = app.button_bounds("Send" if left == 800 else "Send message", left, 1120)
        bottom = bounds[1] - 4
        until(body + " visible above the composer", lambda: any(
            r["text"] == body and 65 < int(r["top"]) < bottom for r in app.words(enlarged=True, region=(left, 1120))))
    app.send("Fern")
    try:
        assert "m.relates_to" not in until("room send while reading old thread reply", lambda: sent("Fern"))
    except AssertionError:
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/historical-send.png")
        print("Composer:", app.button_bounds("Send message"), "focus:", app.accessible_controls("--focused"),
              "latest:", [e["content"].get("body") for e in request("messages?dir=b&limit=5")["chunk"]], flush=True)
        raise
    assert abs(int(app.see("Sundial", left=440)["top"]) - position) < 3
    app.button_bounds("Return to live")
    badge(1)
    change("Restore default jump on send")
    assert peer.wait(timeout=30) == 0
    settings = account_data(server, session, event)
    assert KEY not in settings and settings["org.example.keep"] == {"orchid":True}
    app.send("Rhododendron")
    assert "m.relates_to" not in until("ordinary room send after reset", lambda: sent("Rhododendron"))
    visible_message("Rhododendron", 440)
    branches = "Maple Willow Hazel Apple Linden Beech Larch Laurel Fir Pine Aspen Holly Cypress Cedar Elm Birch Pear Yew Acacia Spruce".split()
    for i, branch in enumerate(branches):
        # Alternate speakers to keep the middle page away from both ends
        # when the client groups consecutive replies.
        if i % 2:
            post("branch" + str(i), branch, root)
        else:
            peer_send(branch, {"msgtype":"m.text", "body":branch, "m.relates_to":{"rel_type":"m.thread",
                      "event_id":root, "m.in_reply_to":{"event_id":root}, "is_falling_back":True}})
    app.type_message("RoomDraft", left=440)
    app.press_button("Room info")
    app.click("Threads", left=800)
    app.click("Arboretum", left=800)
    def scroll_to_root():
        app.xdo("mousemove", "--window", app.window, 960, 400, "click", "--repeat", 28, 4)
        return int(app.see("Sundial", left=800)["top"])
    def thread_send(text):
        app.type_message(text, left=800)
        app.xdo("key", "Return")
        relation = until("thread message " + text, lambda: sent(text))["m.relates_to"]
        assert relation["rel_type"] == "m.thread" and relation["event_id"] == root
    latest = app.see("Spruce", left=800)
    app.xdo("mousemove", "--window", app.window, int(latest["left"]) + 4, int(latest["top"]) + 4)
    x, y, w, h = app.button_bounds("Options", 800, 1120)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", "--repeat", 3, 4)
    until("wheel over toolbar scrolled the thread", lambda: not any(
        word["text"] == "Spruce" for word in app.words(region=(800, 1120))))
    assert "Close thread selection menu" not in json.loads(app.accessible_controls())
    print("PASS: the wheel over Options scrolled the thread without opening the covered reply.", flush=True)
    scroll_to_root()
    thread_send("Azalea")
    visible_message("Azalea", 800)
    change("Jump to bottom when sending: on")
    top = scroll_to_root()
    thread_send("Verbena")
    assert abs(int(app.see("Sundial", left=800)["top"]) - top) < 3
    app.see("RoomDraft", left=440, right=800)
    def click_control(name):
        x, y, w, h = json.loads(app.accessible_controls("--bounds", name))
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    click_control("Thread options")
    app.button_bounds("View in room")
    app.xdo("key", "Escape")
    until("thread options dismissed", lambda: "View in room" not in json.loads(app.accessible_controls()))
    app.xdo("key", "ctrl+End")
    visible_message("Verbena", 800)
    app.xdo("key", "ctrl+Home")
    top = int(app.see("Sundial", left=800)["top"])
    def thread_names():
        return {word["text"] for word in app.words(region=(800, 1120))}
    before = thread_names()
    app.xdo("key", "Next")
    until("Page Down moved the thread", lambda: "Sundial" not in (names := thread_names())
          and len((names - before).intersection(branches)) >= 2 and "Verbena" not in names)
    app.xdo("key", "Prior")
    assert abs(int(app.see("Sundial", left=800)["top"]) - top) < 3
    app.see("RoomDraft", left=440, right=800)
    app.xdo("mousemove", "--window", app.window, 960, 400, "click", "--repeat", 3, 5,
            "mousemove", "--window", app.window, 1, 1)
    until("previous thread toolbar hidden", lambda: "Options" not in json.loads(app.accessible_controls()))
    app.xdo("mousemove", "--window", app.window, 858, 77)
    x, y, w, h = app.button_bounds("Options", 800, 1120)
    assert 72 <= y <= 92, (x, y, w, h)
    app.focus_button("Options")
    app.xdo("mousemove", "--window", app.window, 1, 1, "key", "Home")
    until("React focused in clipped thread row", lambda: "React" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "End", "Return")
    left, top, width, height = app.button_bounds("Forward", 800, 1120)
    assert abs(left + width - (x + w - 16)) <= 2 and abs(top - y - h) <= 2, (left, top, width, height, x, y)
    assert "View in room" not in json.loads(app.accessible_controls())
    until("first option focused", lambda: "Forward" in json.loads(app.accessible_controls("--focused")))
    for key, label in [("Up", "Remove"), ("Down", "Forward"), ("End", "Remove"), ("Home", "Forward")]:
        app.xdo("key", key)
        until(key + " focused " + label, lambda: label in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Escape")
    until("Options focus restored", lambda: "Options" in json.loads(app.accessible_controls("--focused")))
    assert "Forward" not in json.loads(app.accessible_controls())
    print(f"PASS: the first visible thread row kept Options at y={y}. Home reached React and End then Enter opened the reply menu.", flush=True)
    app.press_button("Close")
    events = {}
    def scroll_up_from(end):
        names = "Cedar Oak Poppy Alder Larch Almond Aspen Tulip Birch Lilac Ash Coral Olive Linden Spruce Poplar Violet Iris Rowan Fuchsia Pine Lime Basil Mint Rose Juniper".split()
        for i, name in enumerate(names):
            events[name] = post(end + str(i), name)
        post(end, end)
        app.see(end, left=440)
        if end == "Acacia":
            # The live window can contain just twenty items. Load a page so
            # that scrolling up reveals continuations, not the date divider.
            app.press_button("Load earlier messages")
            app.type_message("", left=440)
            app.xdo("key", "ctrl+End")
            visible_message(end, 440)
        # A wheel step can still be in flight when the first screenshot is taken.
        # Send another step only if the previous one left the live edge visible.
        def scroll():
            app.xdo("mousemove", "--window", app.window, 650, 400, "click", "--repeat", 1 if end == "Acacia" else 4, 4,
                    "mousemove", "--window", app.window, 1, 1)
        scroll()
        previous = None
        def settled_anchor():
            nonlocal previous
            rows = app.words(enlarged=True, region=(440, 1120))
            if any(r["text"] == end for r in rows):
                previous = None
                scroll()
                return
            anchor = next(((r["text"], int(r["top"])) for r in rows
                           if r["text"] in names and 150 < int(r["top"]) < 550), None)
            if anchor == previous:
                return anchor
            previous = anchor
        return until("stable scroll position above " + end, settled_anchor)
    anchor, top = scroll_up_from("Acacia")
    _, y, _, h = app.button_bounds("Load earlier messages")
    edge = y + h
    until("previous toolbar hidden", lambda: "Options" not in json.loads(app.accessible_controls()))
    candidates = [r for r in app.words(enlarged=True, region=(440, 1120)) if r["text"] in events]
    row = next((r for r in candidates if edge <= int(r["top"]) < edge + 35), None)
    assert row, (edge, [(r["text"], r["top"]) for r in candidates])
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 5)
    options = app.button_bounds("Options", 440, 1120)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/top-message.png")
    assert edge <= options[1] <= edge + 18, (options, edge)
    app.xdo("mousemove", "--window", app.window, options[0] + 14, options[1] + 14, "click", 1)
    app.button_bounds("Forward")
    assert "Copy link" not in json.loads(app.accessible_controls())
    app.xdo("key", "Down", "Return")
    until("sharing hovered message", lambda: app.accessible_controls("--checked", "Link to selected message").strip() == "true")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/share-message.png")
    app.press_button("Copy link")
    app.button_bounds("Link copied")
    app.xdo("key", "Escape")
    until("share closed", lambda: not app.accessible_controls("--checked", "Link to selected message").strip())
    until("permalink for the hovered event", lambda: events[row["text"]] in unquote(
        app.run("xclip", "-selection", "clipboard", "-o").stdout))
    after_share = int(app.see(anchor, left=440)["top"])
    assert abs(after_share - top) < 3, (anchor, top, after_share)
    print(f"PASS: Options on {row['text']} opened at y={options[1]} inside the list starting at y={edge} and copied its permalink.", flush=True)
    app.press_button("Send message")
    assert "m.relates_to" not in until("live room send", lambda: sent("RoomDraft"))
    assert abs(int(app.see(anchor, left=440)["top"]) - top) < 3
    jump = "Scroll to most recent messages"
    x, y, w, h = until("jump button above the room composer", lambda: json.loads(app.accessible_controls("--bounds", jump).strip() or "null"))
    assert w == 38 and h == 38
    assert not any("new message" in label for label in json.loads(app.accessible_controls("--status")))
    event_id = peer_send("LivePeer")
    badge(1)
    peer_send("EditedPeer", {"body":"* Edited", "msgtype":"m.text", "m.new_content":{"msgtype":"m.text","body":"Edited"},
                             "m.relates_to":{"rel_type":"m.replace","event_id":event_id}})
    post("other-device", "MyOtherDevice")
    peer_send("LivePeerAgain")
    badge(2)
    app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", 1)
    visible_message("RoomDraft", 440)
    until("jump button hidden at live end", lambda: jump not in json.loads(app.accessible_controls()))
    assert not any("new message" in label for label in json.loads(app.accessible_controls("--status")))
    app.xdo("type", "AfterJump")
    app.xdo("key", "Return")
    assert "m.relates_to" not in until("typed into the room composer after jumping", lambda: sent("AfterJump"))
    print("PASS: scrolling up exposed the jump button. Clicking it showed the last room send, hid the button and returned typing to the room composer.", flush=True)
    explorer(True, "Device", "true")
    assert account_data(server, session, event)[KEY] is False
    config = app.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment.setdefault("setting_defaults", {})[KEY] = False
    config.write_text(json.dumps(deployment))
    restart()
    app.see("Send", left=440)
    explorer(True)
    scroll_up_from("Magnolia")
    app.send("Camellia")
    until("device override room send", lambda: sent("Camellia"))
    visible_message("Camellia", 440)
    change("Use account jump on send")
    explorer(False, "Account", "null")
    anchor, top = scroll_up_from("Wisteria")
    app.send("Crocus")
    until("deployment fallback room send", lambda: sent("Crocus"))
    assert abs(int(app.see(anchor, left=440)["top"]) - top) < 3
    final = account_data(server, session, event)
    assert KEY not in final and final["org.example.keep"] == {"orchid":True}
    app.send("/goto https://matrix.to/#/" + quote(room, safe="") + "/" + quote(reply, safe=""))
    visible_message("Sundial", 440)
    app.button_bounds("Return to live")
    click_control("Room info")
    app.button_bounds("Return to live")
    app.xdo("key", "ctrl+End")
    visible_message("Crocus", 440)
    assert "Return to live" not in json.loads(app.accessible_controls())
    # Returning to live subscribes to a fresh timeline. Its initial sync
    # batch can fit entirely above the composer at this window height.
    app.press_button("Load earlier messages")
    app.xdo("key", "ctrl+End")
    visible_message("Crocus", 440)
    app.type_message("PageDraft", left=440)
    app.see("PageDraft", left=440, right=800)
    top = int(app.see("Crocus", left=440, right=800)["top"])
    app.xdo("key", "Prior")
    try:
        until("Page Up from the room composer", lambda:
              "Crocus" not in {word["text"] for word in app.words(region=(440, 800))})
    except AssertionError:
        print("Room after Page Up:", [(r["text"], r["top"]) for r in app.words(region=(440, 800))], flush=True)
        raise
    app.xdo("key", "Next")
    assert abs(int(app.see("Crocus", left=440, right=800)["top"]) - top) < 3
    app.xdo("type", "Intact")
    app.see("PageDraftIntact", left=440, right=800)
    print("PASS: Page Down advanced the thread by several replies. Page Up restored Sundial at the same height. Paging from the room composer returned to Crocus and kept its draft focused.", flush=True)
    print("PASS: Ctrl+End and Ctrl+Home scrolled the focused thread to Verbena and Sundial. Ctrl+End returned the historical room view to its live message.", flush=True)
    app.xdo("key", "ctrl+a", "BackSpace")
    app.send("/goto https://matrix.to/#/" + quote(room, safe="") + "/" + quote(reply, safe=""))
    app.see("Sundial", left=440, right=800)
    marker = post("read-marker", "Sagebrush")
    for i in range(65):
        post("after-marker" + str(i), "Seed " + str(i))
    newest = post("newest", "Dogwood")
    request("read_markers", {"m.fully_read": marker}, method="POST")
    app.send("/goto https://matrix.to/#/" + quote(room, safe="") + "/" + quote(newest, safe=""))
    app.see("Dogwood", left=440, right=800)
    assert "Sagebrush" not in {word["text"] for word in app.words(region=(440, 800))}
    app.type_message("MarkerDraft", left=440)
    app.xdo("key", "shift+Prior")
    app.see("Sagebrush", left=440, right=800)
    _, y, _, h = json.loads(app.accessible_controls("--bounds", "Load earlier messages"))
    top = y + h
    bottom = int(app.see("Return", left=440, right=800)["top"]) - 5
    target_y = top + (bottom - top) / 3
    def aligned_marker():
        return next((int(r["top"]) for r in app.words(region=(440, 800))
                     if r["text"].casefold() == "sagebrush" and -5 <= int(r["top"]) - target_y <= 35), None)
    try:
        marker_y = until(f"Sagebrush near one-third of the timeline (y={target_y:.0f})", aligned_marker)
    except AssertionError:
        print("Timeline text and y coordinates:", [(r["text"], r["top"]) for r in app.words(region=(440, 800))], flush=True)
        raise
    app.xdo("type", "Intact")
    app.see("MarkerDraftIntact", left=440, right=800)
    print(f"PASS: Shift+Page Up from Dogwood opened Sagebrush over 65 messages back. Its text was at y={marker_y} in the {top}–{bottom} timeline; typing stayed in the room draft.", flush=True)
    app.xdo("key", "Escape")
    visible_message("Dogwood", 440)
    marker_url = server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/rooms/" + quote(room, safe="") + "/account_data/m.fully_read"
    def fully_read():
        with urlopen(Request(marker_url, headers={"Authorization":"Bearer " + session["access_token"]}), timeout=10) as response:
            return json.load(response)["event_id"]
    until("dismissed marker reached the read receipt", lambda: fully_read() == newest)
    app.see("MarkerDraftIntact", left=440, right=800)
    print("PASS: Escape brought the room back to live Dogwood, advanced m.fully_read and preserved the draft.", flush=True)
    app.all_rooms()
    app.press_button("Encrypted workshop")
    app.see("Sorrel", left=440)
    print("PASS: sending Fern after restart kept the old thread reply at the same height. After resetting the preference, sending Rhododendron jumped to it. Both were room messages and the workshop draft survived.", flush=True)
    print("PASS: in the thread panel, sending Azalea jumped to the new reply. With jump disabled, Verbena reached the same thread while Sundial stayed at its previous height and the room draft stayed open.", flush=True)
    print(f"PASS: a manual scroll in the live room survived a send. A device override survived restart and jumped to Camellia. Clearing both overrides kept {anchor} in view using the deployment default.", flush=True)

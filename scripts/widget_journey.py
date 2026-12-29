"""Publish custom widget state from the composer and read it in Element."""
import json
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def element(page, server, session):
    import os
    import time
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    cards = page.locator(".mx_ExtensionsCard")
    def open_extensions():
        if cards.is_visible():
            return
        entry = page.get_by_text("Extensions", exact=True).first
        if not entry.is_visible():
            page.get_by_role("button", name="Room info", exact=True).first.click()
        entry.click()
    open_extensions()
    expect(cards.get_by_text("Custom", exact=True)).to_have_count(2)
    pin = cards.locator(".mx_ExtensionsCard_app_pinToggle").first
    pin.click()
    expect(cards.locator(".mx_ExtensionsCard_Button_pinned")).to_have_count(1)
    room = quote(os.environ["CHATRIX_TEST_ROOM"], safe="")
    data = server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/rooms/" + room + "/account_data/im.vector.web.settings"
    for _ in range(450):
        with urlopen(Request(data, headers={"Authorization":"Bearer " + session["access_token"]})) as response:
            places = json.load(response)["Widgets.layout"]["widgets"]
        if all(w["container"] == "right" for w in places.values()):
            break
        time.sleep(.2)
    else:
        raise AssertionError("Chatrix did not unpin the widget")
    page.reload()
    page.get_by_role("button", name="Room info", exact=True).first.wait_for()
    open_extensions()
    expect(cards.get_by_text("Custom", exact=True)).to_have_count(2)
    expect(cards.locator(".mx_ExtensionsCard_Button_pinned")).to_have_count(0)
    print("PASS: Element listed both Chatrix widgets, pinned one for Bob and reopened with neither pinned after his unpin from Chatrix.", flush=True)


def check_chat_width(app, laptop, server, until):
    """Run after resizing the room list in --layout. People is closed on app, open on laptop."""
    room = quote(app.selected(), safe="")
    state = server + "/_matrix/client/v3/rooms/" + room + "/state/"
    headers = {"Authorization":"Bearer " + app.session()["session"]["access_token"], "Content-Type":"application/json"}
    for path, content in (
        ("im.vector.modular.widgets/fern", {"type":"m.custom", "name":"Fern", "url":"https://widgets.example/fern"}),
        ("io.element.widgets.layout/", {"widgets":{"fern":{"container":"center"}}}),
    ):
        with urlopen(Request(state + path, json.dumps(content).encode(), headers, method="PUT")):
            pass

    def divider(device, label):
        bounds = device.accessible_controls("--splitter-bounds", label).strip()
        return json.loads(bounds)[0] if bounds else None
    app.xdo("windowsize", "--sync", app.window, 1256, 740)
    laptop.xdo("windowsize", "--sync", laptop.window, 1216, 740)
    laptop.press_button("Show chat")
    chat = "Resize chat beside widget"
    until("420 px chat beside the widget", lambda: divider(app, chat) == 1256 - 420)
    until("chat limited to half the other device's room view", lambda: divider(laptop, chat) == 1216 - 388)
    app.xdo("mousemove", "--window", app.window, 838, 360, "mousedown", 1,
            "mousemove_relative", "--", 60, 0, "sleep", "0.15", "mouseup", 1)
    until("drag narrowed widget chat by 60 px", lambda: divider(app, chat) == 1256 - 360)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("restored 360 px chat beside widget", lambda: divider(app, chat) == 1120 - 360)
    assert divider(laptop, chat) == 1216 - 388
    app.press_button("Room info")
    app.button_bounds("Extensions")
    app.press_button("Close")
    app.button_bounds("Show chat")
    assert divider(app, chat) is None
    app.xdo("key", "ctrl+period")
    app.button_bounds("Extensions")
    app.press_button("Chat")
    until("Chat restored its own width", lambda: divider(app, chat) == 1120 - 360)
    app.press_button("Minimise")
    app.button_bounds("Choose room emoji")
    until("Chat toggle hidden with the widget", lambda: "Chat" not in json.loads(app.accessible_controls()))
    app.open_room_people()
    until("normal details retained 320 px", lambda: divider(app, "Resize members") == 800)
    app.click("Close", left=800)
    app.see("AshTree", left=335)
    print("PASS: a maximised widget gave chat 420 px or half the available width. Dragging to 360 px survived restart. People kept its 320 px width, the second device kept its chat width and the draft survived.", flush=True)


def check_chat_messages(app, until):
    app.button_bounds("Choose room emoji")
    app.send("Juniper Willow Acorn Maple")
    app.see("Juniper", left=780)
    app.send("Cedar")
    app.see("Cedar", left=780)
    name = "alice (@alice:chatrix.test)"
    for width, start in ((1120, 780), (640, 361)):
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.xdo("mousemove", "--window", app.window, 140, 320)
        until("Chat header resized", lambda: app.button_bounds("Close")[0] == width - 44)
        x, y, _, _ = app.button_bounds(name)
        assert x == start + 45
        assert app.button_bounds("View sender profile: alice") == [start + 6, y + 12, 30, 30]
        app.xdo("mousemove", "--window", app.window, x + 24, y + 33)
        app.button_bounds("Reply")
        assert app.button_bounds(name)[1] == y, "showing a clock rewrapped the hovered message"
        app.xdo("mousemove", "--window", app.window, 140, 320)
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    until("Chat expanded again", lambda: app.button_bounds("Close")[0] == 1076)
    print("PASS: the Chat sender and avatar used 45 px and 6 px insets at both widths. Hovering Juniper kept the message in place.", flush=True)


def run(app, server, until, open_element, other_device):
    room = app.selected()
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"]}
    def widgets():
        with urlopen(Request(server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state", headers=headers)) as response:
            return {e["state_key"]: e["content"] for e in json.load(response)
                    if e["type"] == "im.vector.modular.widgets" and e["content"].get("url")}
    def command(device, text):
        x, y, _, h = json.loads(device.accessible_controls("--bounds", "Send message"))
        device.xdo("mousemove", "--window", device.window, x - 40, y + h // 2, "click", 1, "key", "ctrl+a")
        device.xdo("type", text)
        device.press_button("Send message")
    app.click("Close", left=800)
    command(app, "/addwidget file:///tmp/local-widget")
    app.see("HTTPS", left=440)
    assert not widgets()
    url = "https://widgets.example/garden"
    command(app, "/addwidget " + url)
    until("first widget published", lambda: len(widgets()) == 1)
    command(app, '/addwidget <iframe title="Planting" src="https://widgets.example/plant?a=1&amp;b=2"></iframe>')
    until("iframe published as a second widget", lambda: len(widgets()) == 2)
    saved = widgets()
    assert {v["url"] for v in saved.values()} == {url, "https://widgets.example/plant?a=1&b=2"}
    assert all(v["type"] == "m.custom" and v["name"] == "Custom" and v["data"] == {} for v in saved.values())
    until("widget addition in the timeline", lambda: "Custom widget added by alice" in json.loads(app.accessible_controls("--status")))
    app.type_message("Widgetdraft")
    peer = open_element("--widgets")
    bob = other_device()
    bob.sign_in()
    command(bob, "/addwidget " + url)
    bob.see("role", left=440)
    assert widgets() == saved
    # The rejected command wraps to two lines beside Extensions. Clear it so
    # the same percentage has the same available timeline height on both sides.
    x, y, _, h = bob.button_bounds("Send message")
    bob.xdo("mousemove", "--window", bob.window, x - 40, y + h // 2, "click", 1, "key", "ctrl+a", "BackSpace")
    for device in (bob, app):
        device.press_button("Room info: Encrypted workshop")
        device.press_button("Extensions")
        device.see("Custom", left=800)
    assert not any(name.startswith("Extension options: Custom ") for name in json.loads(bob.accessible_controls()))
    assert "Set layout for everyone" not in json.loads(bob.accessible_controls())
    def unpin_button():
        return next((name for name in json.loads(bob.accessible_controls()) if name.startswith("Unpin Custom ")), None)
    unpin = until("Element pin reached Bob's other window", unpin_button)
    selected = unpin.removeprefix("Unpin Custom ")
    other = next(id for id in saved if id != selected)
    assert bob.accessible_controls("--can-press", "Open Custom " + selected).strip() == "false"
    bob.press_button("Open Custom " + other)
    until("unpinned widget card offers Load widget", lambda: "Load widget: Custom" in json.loads(bob.accessible_controls()))
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    until("restored widget card offers Load widget", lambda: "Load widget: Custom" in json.loads(bob.accessible_controls()))
    bob.press_button("Back to Extensions")
    bob.see("Custom", left=440, right=800)
    assert not any(name.startswith("Pinned widget:") for name in json.loads(app.accessible_controls()))
    dismiss = "Dismiss sections announcement"
    if dismiss in json.loads(bob.accessible_controls()):
        bob.press_button(dismiss)
        until("uncovered pinned title bar", lambda: dismiss not in json.loads(bob.accessible_controls()))
    for label, x in (("Maximise", 696), ("Minimise", 728), ("Widget options: Custom", 760)):
        assert bob.button_bounds(label, 440, 800) == [x, 83, 24, 24], label
    bob.xdo("mousemove", "--window", bob.window, 740, 95, "click", 1)
    def put(path, content, auth):
        with urlopen(Request(server + path, json.dumps(content).encode(), {**auth, "Content-Type":"application/json"}, method="PUT")) as response:
            return json.load(response)
    member = bob.session()["session"]
    member_headers = {"Authorization":"Bearer " + member["access_token"]}
    prefs = "/_matrix/client/v3/user/" + quote(member["user_id"], safe="") + "/rooms/" + quote(room, safe="") + "/account_data/im.vector.web.settings"
    def settings():
        with urlopen(Request(server + prefs, headers=member_headers)) as response:
            return json.load(response)
    try:
        until("the server received Chatrix's unpin", lambda: settings()["Widgets.layout"]["widgets"][selected]["container"] == "right")
    except AssertionError:
        print("Room settings:", settings(), "Chatrix:", [w["text"] for w in bob.words()], flush=True)
        raise
    assert peer.wait(timeout=120) == 0
    app.enable_device_tools()
    from session_record_journey import account_data
    def account_settings():
        return account_data(server, app.session()["session"], "im.vector.web.settings")
    original = account_settings()
    personal = "Your account in this room"
    def place(key, scope, value, global_value, effective, invalid=None, word=None):
        app.edit_setting(key, scope, value, global_value, (personal, "Account"), invalid, word, effective)
    def pinned(expected):
        until("Custom pin " + str(expected), lambda:
              ("Pinned widget: Custom" in json.loads(app.accessible_controls())) == expected)
    legacy = "Widgets.pinned"
    layout = "Widgets.layout"
    pins = {selected:True}
    place(legacy, "Account", pins, pins, pins, {selected:1}, "boolean")
    pinned(True)
    session = app.session()["session"]
    event = "im.vector.web.settings"
    original_room = account_data(server, session, event, room=room)
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    app.press_button(legacy)
    def displayed(prefix, value):
        return any(json.loads(line.removeprefix(prefix)) == value
                   for line in json.loads(app.accessible_controls("--status")) if line.startswith(prefix))
    until("pin inherited from account", lambda: displayed("Value in this room: ", pins))
    account_data(server, session, event, {**original_room, legacy:{selected:False}}, room=room)
    until("room turned off the pin", lambda: displayed("Value in this room: ", {selected:False}))
    app.press_button("Edit " + personal)
    app.button_bounds("Save setting value")
    app.xdo("key", "ctrl+a", "type", "{}")
    account_data(server, session, event, {**original, legacy:{other:True}})
    until("account pin changed while editing the room", lambda: any(line.startswith("Account: ") and other in line
          for line in json.loads(app.accessible_controls("--status"))))
    app.press_button("Save setting value")
    until("saved empty room pin map", lambda: displayed("Value in this room: ", {}))
    assert account_data(server, session, event, room=room) == {**original_room, legacy:{}}
    account_data(server, session, event, {**original, legacy:pins})
    until("original account pin restored", lambda: displayed("Value: ", pins))
    assert displayed("Value in this room: ", {})
    app.press_button("Close")
    pinned(False)
    print("PASS: the explorer followed remote room and account pins while preserving the typed empty map. Saving it kept the widget unpinned when the account pin returned.", flush=True)
    place(legacy, personal, None, pins, pins)
    pinned(True)
    right = {"widgets":{selected:{"container":"right", "extra":"Iris"}}}
    top = {"widgets":{selected:{"container":"top", "width":100}}}
    place(layout, "Account", right, right, right, {"widgets":{"fern":{"container":"left"}}}, "unknown")
    pinned(False)
    place(layout, personal, top, right, top)
    pinned(True)
    assert account_settings() == {**original, legacy:pins, layout:right}
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds("Pinned widget: Custom")
    place(layout, personal, None, right, right)
    pinned(False)
    place(layout, "Account", None, {}, {})
    pinned(True)
    place(legacy, "Account", None, {}, {})
    pinned(False)
    assert account_settings() == original
    app.see("Widgetdraft", left=440)
    app.button_bounds("Extension options: Custom " + selected)
    print("PASS: an empty room map overrode the account pin. Layout beat the legacy pin, the personal placement survived restart, and independent resets restored each fallback and the draft.", flush=True)
    content = settings()
    content["garden"] = "Dahlia"
    content["Widgets.layout"]["widgets"][selected]["notes"] = "Rose"
    put(prefs, content, member_headers)
    shared = "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state/io.element.widgets.layout/"
    layouts = {"widgets":{selected:{"container":"top", "index":1}, other:{"container":"top", "index":0}}}
    layouts["garden"] = "Room layout"
    for placement in layouts["widgets"].values():
        placement["label"] = "Shared"
    shared_id = put(shared, layouts, headers)["event_id"]
    bob.press_button("Unpin Custom " + selected)
    def overrides():
        current = settings()
        return current if current["Widgets.layout"].get("overrides") == shared_id else None
    current = until("personal placement overrides the new shared layout", overrides)
    placement = current["Widgets.layout"]["widgets"][selected]
    assert placement["container"] == "right" and placement["notes"] == "Rose" and current["garden"] == "Dahlia"
    bob.click("Close", left=800)
    def expanded_card():
        bounds = bob.accessible_controls("--bounds", "Pinned widget: Custom").strip()
        if bounds and bob.button_bounds("Widget options: Custom")[0] > 1000:
            x, y, w, h = json.loads(bounds)
            return x + w // 2, y + h // 2
    x, y = until("pinned card filled the space left by Extensions", expanded_card)
    bob.xdo("mousemove", "--window", bob.window, x, y, "click", 1)
    bob.button_bounds("Add extensions", 800, 1120)
    assert "Unpin Custom " + other in json.loads(bob.accessible_controls())
    print("PASS: a new shared layout superseded Bob's unpin. His next unpin referenced the new layout and kept the other widget pinned, the nested field and the unrelated setting.", flush=True)
    target = next(i for i, widget in saved.items() if widget["url"] == url)
    options = "Extension options: Custom " + target
    x, y, w, h = app.button_bounds(options, 800, 1120)
    assert (x, w, h) == (1038, 24, 40) and y in (173, 213), (x, y, w, h)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    assert app.button_bounds("Revoke permissions") == [x - 207, y + 16, 198, 44]
    app.xdo("key", "Tab")
    until("Tab dismissed Options", lambda: "Remove for everyone" not in json.loads(app.accessible_controls()))
    until("Tab returned focus to Options", lambda: options in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    mx, my, mw, mh = app.button_bounds("Remove for everyone")
    app.xdo("mousemove", "--window", app.window, mx + mw // 2, my + mh // 2, "click", 1)
    app.button_bounds("Cancel removal")
    app.xdo("key", "Escape")
    until("Escape cancelled removal", lambda: "Delete widget" not in json.loads(app.accessible_controls()))
    assert widgets() == saved
    until("Escape returned focus to Options", lambda: options in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    app.button_bounds("Remove for everyone")
    app.xdo("key", "End", "Return")
    app.button_bounds("Delete widget")
    # Replace the definition while its removal question is on screen.
    path = "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state/im.vector.modular.widgets/" + quote(target, safe="")
    changed = {**saved[target], "name":"Rose"}
    with urlopen(Request(server + path, json.dumps(changed).encode(), {**headers, "Content-Type":"application/json"}, method="PUT")):
        pass
    app.see("Rose", left=800)
    assert "Delete widget" not in json.loads(app.accessible_controls())
    bob.see("Rose", left=800)
    app.press_button("Extension options: Rose " + target)
    app.press_button("Remove for everyone")
    app.press_button("Delete widget")
    del saved[target]
    until("only the chosen definition was removed", lambda: widgets() == saved)
    until("peer's open card updated", lambda: "Rose" not in [w["text"] for w in bob.words(region=(800,1120))])
    notices = {"alice has updated the room layout", "Rose widget modified by alice", "Rose widget removed by alice"}
    until("historical widget names on the peer", lambda: notices <= set(json.loads(bob.accessible_controls("--status"))))
    print("PASS: the timeline named the creator, shared layout change and both Rose events after removal.", flush=True)
    print("PASS: Extensions showed both widgets to the member without removal controls. Cancelling preserved the definition. Replacing it cancelled a stale confirmation. Removing the replacement kept the other widget.", flush=True)
    remaining = next(iter(saved))
    png = subprocess.check_output(["convert", "-size", "80x80", "xc:#36a26b", "png:-"])
    with urlopen(Request(server + "/_matrix/media/v3/upload", png, {**headers, "Content-Type":"image/png"})) as response:
        avatar = json.load(response)["content_uri"]
    for label in ("Maple", "Alder", "Birch"):
        definition = {**saved[remaining], "name":label}
        if label == "Birch":
            definition["avatar_url"] = avatar
        put(path.rsplit("/", 1)[0] + "/" + label, definition, headers)
        saved[label] = definition
    def avatar_box(label):
        x, y, _, h = app.button_bounds("Open " + label + " Birch", 800, 1120)
        assert h == 40
        return f"24x24+{x + 12}+{y + 8}"
    birch = avatar_box("Birch")
    until("Birch's Matrix avatar", lambda: app.color_area((54, 162, 107), birch) > 395)
    content = settings()
    content["Widgets.pinned"] = {"Maple":True, selected:True}
    content["Widgets.layout"]["widgets"]["Alder"] = {"container":"top", "index":-1}
    put(prefs, content, member_headers)
    def card_x(device, name):
        bounds = device.accessible_controls("--bounds", "Pinned widget: " + name).strip()
        return json.loads(bounds)[0] if bounds else None
    until("legacy Maple and indexed Alder above the chat", lambda: card_x(bob, "Maple") is not None and card_x(bob, "Alder") is not None)
    assert card_x(bob, "Alder") < card_x(bob, "Maple")
    app.press_button("Pin Maple Maple")
    until("Maple pinned above chat", lambda: "Pinned widget: Maple" in json.loads(app.accessible_controls()))
    app.press_button("Pin Alder Alder")
    until("Alder pinned above chat", lambda: "Pinned widget: Alder" in json.loads(app.accessible_controls()))
    until("pin limit disables Birch", lambda: app.accessible_controls("--can-press", "Pin Birch Birch: unpin another widget first").strip() == "false")
    app.press_button("Unpin Maple Maple")
    until("Birch can be pinned", lambda: app.accessible_controls("--can-press", "Pin Birch Birch").strip() == "true")
    app.press_button("Pin Birch Birch")
    until("Birch pinned above chat", lambda: "Pinned widget: Birch" in json.loads(app.accessible_controls()))
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    config = app.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment["default_widget_container_height"] = 216
    config.write_text(json.dumps(deployment))
    app.start()
    until("pinned cards restored", lambda: {"Pinned widget: Custom", "Pinned widget: Birch", "Pinned widget: Alder"} <= set(json.loads(app.accessible_controls())))
    assert "Pinned widget: Maple" not in json.loads(app.accessible_controls())
    app.see("Widgetdraft", left=440)
    print("PASS: with three widgets pinned, the fourth Pin was disabled. Unpinning Maple made room for Birch, and the same three titles appeared above chat after restart.", flush=True)
    def order():
        positions = {name: card_x(app, name) for name in ("Alder", "Birch", "Custom")}
        if None not in positions.values():
            return sorted(positions, key=positions.get)
    first, middle, last = until("three visible pinned cards", order)
    menu = "Widget options: " + middle
    app.focus_button(menu)
    app.xdo("key", "Return")
    until("pinned menu focused Load widget", lambda: "Load widget" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Down", "Down")
    until("Down focused Move right", lambda: "Move right" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    until("middle widget moved to the right", lambda: order() == [first, last, middle])
    app.press_button("Widget options: " + middle)
    assert "Move right" not in json.loads(app.accessible_controls())
    app.press_button("Move left")
    until("middle widget returned", lambda: order() == [first, middle, last])
    app.press_button("Widget options: " + middle)
    app.press_button("Move left")
    until("middle widget moved to the left", lambda: order() == [middle, first, last])
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    assert until("reordered cards reappeared", order) == [middle, first, last]
    app.focus_button(menu)
    app.xdo("key", "Return")
    until("leftmost widget menu opened", lambda: "Move right" in json.loads(app.accessible_controls()))
    assert "Move left" not in json.loads(app.accessible_controls())
    assert card_x(bob, "Alder") < card_x(bob, "Maple")
    app.see("Widgetdraft", left=440)
    print("PASS: moving the middle card right and left changed its on-screen position. The new first card survived restart and offered only Move right. Bob's personal order and the room draft survived.", flush=True)
    app.xdo("key", "End", "Down")
    until("pinned menu wrapped", lambda: "Load widget" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Escape")
    until("pinned menu restored keyboard focus", lambda: menu in json.loads(app.accessible_controls("--focused")))
    def divider(device, number):
        bounds = device.accessible_controls("--splitter-bounds", "Resize pinned widgets " + str(number)).strip()
        return json.loads(bounds) if bounds else None
    x, y, w, h = divider(app, 1)
    second_x = divider(app, 2)[0]
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "mousedown", 1,
            "mousemove_relative", "--", 28, 0, "sleep", "0.2", "mouseup", 1)
    until("first divider moved without moving the second", lambda: abs(divider(app, 1)[0] - x - 28) < 3 and abs(divider(app, 2)[0] - second_x) < 2)
    app.xdo("key", "Left")
    until("arrow key resized focused divider", lambda: x + 3 < divider(app, 1)[0] < x + 24)
    def shares(device):
        start = card_x(device, middle)
        end_x, _, end_w, _ = json.loads(device.accessible_controls("--bounds", "Widget options: " + last))
        available = end_x + end_w - start - 12
        return [(divider(device, i)[0] - start - (i - 1) * 6) / available for i in (1, 2)]
    expected = shares(app)
    laptop = other_device("laptop")
    laptop.sign_in("alice")
    until("another Alice session rendered the pinned cards", lambda: card_x(laptop, middle) is not None)
    assert divider(laptop, 2)[0] > second_x + 60
    actual = shares(laptop)
    assert all(abs(a - b) < .02 for a, b in zip(expected, actual)), (expected, actual)
    print("PASS: dragging the first divider widened one widget and left the third in place. Left resized the focused divider. Alice's second session restored both proportions in its wider chat.", flush=True)
    def drawer_height(device):
        x, y, w, h = divider(device, 1)
        return h + 8
    assert drawer_height(app) == 216 and drawer_height(laptop) == 280, (drawer_height(app), drawer_height(laptop))
    x, y, w, h = json.loads(app.accessible_controls("--splitter-bounds", "Resize pinned widget height"))
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "mousedown", 1,
            "mousemove_relative", "--", 0, 40, "sleep", "0.2", "mouseup", 1)
    until("lower divider increased drawer height", lambda: abs(drawer_height(app) - 256) < 2)
    app.xdo("key", "Up")
    until("Up reduced the saved height on both sessions", lambda: all(abs(drawer_height(d) - 240) < 2 for d in (app, laptop)))
    assert all(abs(a - b) < .02 for a, b in zip(expected, shares(app)))
    laptop.xdo("windowsize", "--sync", laptop.window, 1120, 620)
    until("shorter window scaled the saved height", lambda: 160 < drawer_height(laptop) < 235)
    laptop.xdo("windowsize", "--sync", laptop.window, 1120, 740)
    until("original height restored at original window size", lambda: abs(drawer_height(laptop) - 240) < 2)
    print("PASS: the pinned strip started at the configured 216 px and at 280 px on another device. Dragging and pressing Up set a shared personal height; the shorter window scaled it and restored it at the original size.", flush=True)
    app.press_button("Set layout for everyone")
    def published():
        with urlopen(Request(server + shared + "?format=event", headers=member_headers)) as response:
            event = json.load(response)
        return event if event["event_id"] != shared_id else None
    event = until("new room layout on the homeserver", published)
    placements = event["content"]["widgets"]
    assert event["content"]["garden"] == "Room layout" and placements[remaining]["label"] == "Shared"
    assert set(placements) == set(saved) and placements["Maple"]["container"] == "right"
    names = [saved[id]["name"] for id, place in sorted(placements.items(), key=lambda p:p[1].get("index", 3)) if place["container"] == "top"]
    assert names == [middle, first, last], names
    until("the published arrangement replaced Bob's personal order", lambda: card_x(bob, "Birch") is not None and card_x(bob, "Maple") is None)
    assert card_x(bob, middle) < card_x(bob, first) < card_x(bob, last)
    assert all(abs(a - b) < .02 for a, b in zip(expected, shares(bob)))
    until("both clients displayed the published height", lambda: abs(drawer_height(bob) - drawer_height(app)) < 3)
    bob.press_button("Unpin Birch Birch")
    until("Bob's change references the published layout", lambda: settings()["Widgets.layout"]["overrides"] == event["event_id"])
    until("Birch disappeared only for Bob", lambda: card_x(bob, "Birch") is None)
    assert card_x(app, "Birch") is not None
    app.see("Widgetdraft", left=440)
    print("PASS: Set layout for everyone published Alice's card order and widths to Bob and kept the room's extra fields. Bob had no publish button. His next unpin referenced the new event and left Alice's cards and draft in place.", flush=True)
    app.press_button("Widget options: Birch")
    app.press_button("Maximise")
    def centred(device):
        controls = json.loads(device.accessible_controls())
        return "Unmaximise" in controls and not any(b.startswith("Pinned widget:") for b in controls)
    until("centre placement reached both sessions", lambda: centred(app) and centred(laptop))
    app.see("Birch", left=440, right=800)
    for label in ("Chat", "Room info", "Threads", "Search this room"):
        x, y, w, h = app.button_bounds(label, 440, 780)
        assert x + w <= 780 and (y, w, h) == (16, 32, 32), (label, x, y, w, h)
    assert app.button_bounds("Close", 780, 1120) == [1076, 17, 28, 28]
    x, y, _, h = app.button_bounds("Choose room emoji")
    assert (x, h) == (1016, 26)
    assert app.button_bounds("More message options")[0] == 1048
    assert app.button_bounds("Send message") == [1080, 696, 32, 32]
    app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1, "key", "ctrl+a", "ctrl+c")
    until("complete draft in the right-hand composer",
          lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == "Widgetdraft")
    app.xdo("key", "Right")
    assert "Unmaximise" not in json.loads(bob.accessible_controls()) and card_x(bob, "Alder") is not None
    app.xdo("mousemove", "--window", app.window, 1090, 31, "click", 1)
    app.button_bounds("Show chat")
    assert "Send message" not in json.loads(app.accessible_controls())
    check_chat_messages(laptop, until)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("restored centre placement", lambda: centred(app))
    app.button_bounds("Show chat")
    app.xdo("key", "ctrl+period")
    app.button_bounds("Choose room emoji")
    app.see("Widgetdraft", left=780)
    app.xdo("key", "ctrl+period")
    app.button_bounds("Show chat")
    app.press_button("Chat")
    app.button_bounds("Choose room emoji")
    print("PASS: closing Chat hid only this device's timeline beside Birch. Restart kept it closed. Ctrl+. and Chat restored the draft.", flush=True)
    x, y, w, h = app.button_bounds("Unmaximise")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    until("Birch alone returned above chat", lambda: [b for b in json.loads(app.accessible_controls())
          if b.startswith("Pinned widget:")] == ["Pinned widget: Birch"])
    x, y, _, _ = app.button_bounds("Pinned widget: Birch")
    until("Birch title's 20 px picture", lambda: app.color_area((54, 162, 107), f"20x20+{x + 9}+{y}") > 275)
    assert "Chat" not in json.loads(app.accessible_controls())
    app.xdo("key", "ctrl+period")
    app.button_bounds("Extensions")
    app.xdo("key", "ctrl+period")
    until("closed Room info after unmaximising", lambda: "Extensions" not in json.loads(app.accessible_controls()))
    app.press_button("Maximise")
    until("title bar restored centre placement", lambda: centred(app))
    app.press_button("Minimise")
    until("no widget in centre or above chat", lambda: not any(
        b == "Unmaximise" or b.startswith("Pinned widget:") for b in json.loads(app.accessible_controls())))
    app.see("Widgetdraft", left=440)
    app.press_button("Room info: Encrypted workshop")
    app.press_button("Extensions")
    assert all("Pin " + saved[id]["name"] + " " + id in json.loads(app.accessible_controls()) for id in saved)
    print("PASS: maximising Birch moved it to the centre and the draft to the right. Alice's other session and restart restored that layout. Unmaximise pinned only Birch; Minimise returned all four widgets to Extensions. Bob kept his pins.", flush=True)
    app.press_button("Open Birch Birch")
    app.press_button("Maximise Birch")
    until("maximised the open Extensions widget", lambda: centred(app))
    options = "Widget options: Birch"
    app.focus_button(options)
    app.xdo("key", "Return")
    until("maximised menu focused Load widget", lambda: "Load widget" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "End", "Return")
    app.button_bounds("Delete widget")
    app.xdo("key", "Escape")
    until("Escape returned focus to maximised widget", lambda:
          options in json.loads(app.accessible_controls("--focused")))
    assert "Delete widget" not in json.loads(app.accessible_controls()) and widgets() == saved
    app.press_button("Minimise")
    until("Birch left the centre after cancellation", lambda: not centred(app))
    app.press_button("Room info: Encrypted workshop")
    app.press_button("Extensions")
    app.press_button("Open Birch Birch")
    app.press_button("Pin Birch")
    app.button_bounds("Unpin Birch Birch")
    app.press_button("Widget options: Birch")
    app.press_button("Remove for everyone")
    app.press_button("Cancel removal")
    until("cancelled pinned widget removal", lambda: "Delete widget" not in json.loads(app.accessible_controls()))
    assert widgets() == saved
    app.press_button("Unpin Birch Birch")
    app.press_button("Open Birch Birch")
    saved["Birch"].update(name="  Holly  ", type="calendar", avatar_url="https://widgets.example/avatar.jpg")
    put(path.rsplit("/", 1)[0] + "/Birch", saved["Birch"], headers)
    until("replaced definition closed its card", lambda: "Open Holly Birch" in json.loads(app.accessible_controls()))
    holly = avatar_box("Holly")
    until("Holly's calendar fallback", lambda: app.color_area((255, 91, 85), holly) > 100)
    assert not app.color_area((54, 162, 107), holly)
    print("PASS: Birch showed a 24 px Matrix avatar. Holly's non-Matrix URL fell back to the calendar icon after replacement.", flush=True)
    app.see("Widgetdraft", left=440)
    print("PASS: Bob reopened the same widget after restart and could not open his pinned widget a second time. Alice pinned and maximised from its card. Replacing the widget returned her to Extensions with the room draft intact.", flush=True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    config = app.config / "config.json"
    settings = json.loads(config.read_text()) if config.exists() else {}
    settings.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    config.write_text(json.dumps(settings))
    app.start()
    app.see("Encrypted")
    until("restored info card", lambda: "Files" in json.loads(app.accessible_controls()))
    buttons = json.loads(app.accessible_controls())
    assert "Extensions" not in buttons and not any(name.startswith("Pinned widget:") for name in buttons)
    app.press_button("Quick settings")
    app.press_button("Developer tools")
    app.press_button("Settings explorer")
    for key in (legacy, layout):
        app.press_button(key)
        app.button_bounds("Back to settings list")
        assert not any(name.startswith("Edit ") for name in json.loads(app.accessible_controls()))
        app.press_button("Back to settings list")
    app.press_button("Close")
    print("PASS: disabling widgets locked both placement editors.", flush=True)
    command(app, "/addwidget " + url)
    app.see("disabled", left=440)
    assert widgets() == saved
    print("PASS: a URL and an iframe created distinct widget state. An unsupported URL, a member without permission and a deployment with widgets disabled could not add another widget.", flush=True)

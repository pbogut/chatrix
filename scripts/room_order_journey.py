"""Compare the three device-local room orders using the same seeded activity."""
import json
import os
import re
import subprocess
from pathlib import Path

TREES = ["Maple", "Willow", "Larch"]
RECENT = [*TREES, "Pine", "Yew", "Oak"]
UNREAD = ["Willow", "Maple", "Larch", "Yew", "Pine", "Oak"]
ALPHABETIC = ["Larch", "Maple", "Oak", "Pine", "Willow", "Yew"]
LARCH_OPEN = ["Larch", "Maple", "Willow", "Pine", "Yew", "Oak"]


def element_long_list(page, shot):
    from playwright.sync_api import expect

    page.get_by_role("treeitem", name="Home").get_by_role("button", name="Home", exact=True).click()
    page.get_by_role("button", name="Room Options", exact=True).press("Enter")
    page.get_by_role("menuitemradio", name="A-Z", exact=True).press("Enter")
    rows = page.locator(".mx_RoomListItemView").get_by_test_id("room-name")
    expect(rows.filter(has_text="Grove 00")).to_be_in_viewport()
    notice = page.get_by_role("button", name="Unread messages", exact=True)
    expect(notice).to_be_visible()
    shot("unread")
    bounds = notice.bounding_box()
    assert bounds["y"] == 688 and bounds["height"] == 36, bounds
    print("Element unread button:", bounds, flush=True)
    before = page.url
    notice.press("Enter")
    first = rows.filter(has_text="Grove 14")
    expect(first).to_be_in_viewport()
    shot("first-unread")
    bounds = first.bounding_box()
    assert abs(bounds["y"] + bounds["height"] / 2 - 457) < 2, bounds
    expect(notice).to_be_visible()
    notice.press("Enter")
    expect(rows.filter(has_text="Workshop DM")).to_be_in_viewport()
    expect(notice).to_be_hidden()
    assert page.url == before
    print("PASS: Element scrolled to the DM mention and kept the current view.", flush=True)
    people = page.get_by_test_id("primary-filters").get_by_role("option", name="People")
    people.click()
    expect(people).to_have_attribute("aria-selected", "true")
    expect(rows.filter(has_text="Grove 23")).to_have_count(0)
    expect(first).to_be_in_viewport()
    shot("people")
    people.click()
    expect(people).to_have_attribute("aria-selected", "false")
    expect(rows.filter(has_text="Grove 00")).to_be_in_viewport()
    shot("filter-reset")
    page.keyboard.press("Control+k")
    spotlight = page.locator(".mx_SpotlightDialog")
    expect(spotlight.get_by_role("textbox")).to_be_focused()
    page.keyboard.type("Grove 13")
    spotlight.locator(".mx_SpotlightDialog_option").filter(has_text="Grove 13").first.wait_for()
    page.keyboard.press("Enter")
    expect(page.locator(".mx_RoomHeader")).to_contain_text("Grove 13")
    active = rows.filter(has_text="Grove 13")
    shot("switcher-target")
    people.click()
    expect(active).to_have_count(0)
    expect(first).to_be_in_viewport()
    shot("people-with-active-room-hidden")
    people.click()
    expect(active).to_be_in_viewport()
    shot("filter-target")
    box = active.bounding_box()
    assert abs(box["y"] + box["height"] / 2 - 200) < 2, box
    print("PASS: clearing People in Element revealed the top of Home, then the open Grove 13 at the top of the list.", flush=True)
    page.locator(".mx_MessageComposer [contenteditable=true]").first.fill("Cedar")
    page.locator(".mx_MessageComposer_sendMessage").first.click()
    tile = page.locator(".mx_RoomView_body .mx_EventTile").filter(has_text="Cedar")
    tile.locator(".mx_EventTile_line").hover()
    tile.get_by_role("button", name="Options", exact=True).click()
    page.get_by_text("Forward", exact=True).last.click()
    dialog = page.locator(".mx_ForwardDialog")
    dialog.locator("input").fill("Grove")
    more = dialog.get_by_role("button", name="and 4 others...", exact=True)
    expect(more).to_be_visible()
    entries = dialog.locator(".mx_ForwardList_entry")
    expect(entries).to_have_count(20)
    more.hover()
    shot("forward-more")
    print("Element Forward overflow:", more.bounding_box(), flush=True)
    more.click()
    expect(entries).to_have_count(24)
    expect(more).to_be_hidden()
    print("PASS: Element showed 20 Grove rooms and expanded the remaining four.", flush=True)


def long_list(app, server, until):
    import time
    from urllib.parse import quote
    from urllib.request import Request, urlopen

    def buttons():
        return json.loads(app.accessible_controls())

    def notice():
        x, y, w, h = app.button_bounds("Unread messages")
        assert abs(x + w / 2 - 254) <= 1 and abs(w - 180) <= 2 and h == 36 and y + h == 724, (x, y, w, h)
        return x + w // 2, y + h // 2

    def capture(name):
        app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / name))

    # Match Element's Home. The open workshop belongs to Lab, so the list
    # should start at the top rather than following it into All rooms.
    app.press_button("Home")
    app.press_button("Room Options")
    app.press_button("A-Z")
    app.button_bounds("Grove 00")
    original = app.selected()
    app.type_message("AcaciaDraft")
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Grove")
    until("multiple visible Grove results", lambda: len([s for s in buttons() if s.startswith("Open Grove ")]) >= 5)
    result = [s for s in buttons() if s.startswith("Open Grove ")][4]
    before = x, y, w, h = app.button_bounds(result)
    app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2)
    name = result.removeprefix("Open ")
    x, y, w, h = app.button_bounds("More Options: " + name)
    app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", 1)
    app.button_bounds("Settings for " + name)
    assert app.button_bounds(result) == before
    app.xdo("key", "Escape")
    until("result menu dismissed", lambda: "Settings for " + name not in buttons())
    assert app.button_bounds(result) == before
    app.xdo("key", "Down")
    until("arrow navigation resumed scrolling", lambda: result not in buttons() or app.button_bounds(result) != before)
    app.xdo("key", "Escape")
    until("picker dismissed", lambda: "Close room switcher" not in buttons())
    print("PASS: opening More Options on the fifth Grove result kept the row under its trigger.", flush=True)
    app.press_button("Filter by Rooms")
    until("Rooms filter applied", lambda: app.accessible_controls("--pressed", "Filter by Rooms").strip() == "true")
    app.button_bounds("Grove 00")
    assert "Unread messages" not in buttons()
    app.press_button("Filter by Rooms")
    notice()
    capture("unread.png")
    app.focus_button("Unread messages")
    app.xdo("key", "Return")
    first = "Grove 14, 1 mentions"
    x, y, w, h = app.button_bounds(first)
    capture("first-unread.png")
    assert abs(y + h / 2 - 457) < 2, (x, y, w, h)
    assert "Unread messages" in buttons() and app.selected() == original
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 3)
    app.press_button("Mark Grove 14 as read")
    app.button_bounds("Grove 14")
    app.press_button("Unread messages")
    dm = "Workshop DM, 1 mentions"
    app.button_bounds(dm)
    until("toast dismissed on reaching the DM", lambda: "Unread messages" not in buttons())
    assert app.selected() == original
    app.see("AcaciaDraft", left=440)
    print("PASS: Return skipped the manual mark and centred Grove 14 as in Element. After marking it read, the next jump revealed the DM mention without opening it.", flush=True)

    session = app.session()["session"]
    headers = {"Authorization": "Bearer " + session["access_token"], "Content-Type":"application/json"}
    user = server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="")
    with urlopen(Request(user + "/account_data/m.direct", headers=headers)) as response:
        room = json.load(response)["@bob:chatrix.test"][0]
    with urlopen(Request(user + "/rooms/" + quote(room, safe="") + "/tags/m.lowpriority",
                         b"{}", headers, method="PUT")) as response:
        assert response.status == 200
    # Adding section headings changes the virtual row count. Find the DM
    # through People regardless of the previous scroll offset.
    app.press_button("Filter by People")
    app.press_button("Collapse Low priority")
    heading = "Expand Low priority, mentions, 1 unread"
    app.button_bounds(heading)
    app.press_button("Filter by People")
    app.type_message("", left=440)
    app.xdo("key", "shift+F6")
    app.xdo("key", "Home")
    app.button_bounds("Grove 00")
    notice()
    app.press_button("Filter by People")
    app.button_bounds(heading)
    assert "Unread messages" not in buttons()
    app.press_button("Filter by People")
    x, y = notice()
    app.xdo("mousemove", "--window", app.window, x, y, "click", 1)
    app.button_bounds(heading)
    until("no unread below the visible header", lambda: "Unread messages" not in buttons())
    capture("collapsed.png")
    assert dm not in buttons() and app.selected() == original
    app.see("AcaciaDraft", left=440)
    print("PASS: filtering hid the toast when Low priority was visible. Clearing People restored it and pressing it revealed the collapsed heading without expanding it.", flush=True)

    app.press_button("New conversation")
    app.press_button("New section")
    app.click("name", left=70, right=438)
    app.xdo("type", "Alder")
    started = time.monotonic()
    app.press_button("Create section")
    app.button_bounds("Collapse Alder")
    close = "Dismiss room list notification"
    app.button_bounds(close)
    assert "Section created" in json.loads(app.accessible_controls("--status"))
    assert "Unread messages" not in buttons()
    capture("created.png")
    until("unread activity returned after the confirmation", lambda: "Unread messages" in buttons(), timeout=22)
    elapsed = time.monotonic() - started
    assert 14.5 < elapsed < 20 and close not in buttons(), elapsed
    x, y, w, h = app.button_bounds("Grove 00")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
    app.press_button("More Options: Grove 00")
    x, y, w, h = app.button_bounds("Favourite Grove 00")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    app.button_bounds("Collapse Favourites")
    x, y, w, h = app.button_bounds(close)
    assert "Chat moved" in json.loads(app.accessible_controls("--status"))
    assert "Unread messages" not in buttons()
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    notice()
    x, y, w, h = app.button_bounds("Grove 00")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
    app.press_button("More Options: Grove 00")
    app.button_bounds("Unfavourite Grove 00")
    assert json.loads(app.accessible_controls("--pressed", "Unfavourite Grove 00"))
    app.xdo("mousemove", "--window", app.window, 560, 100, "click", 1)
    until("favourites menu closed", lambda: "Unfavourite Grove 00" not in buttons())
    assert app.selected() == original
    app.see("AcaciaDraft", left=440)
    print(f"PASS: creating Alder scrolled to its heading. Unread messages returned after {elapsed:.1f}s and after clicking Close on Chat moved. The draft stayed open.", flush=True)

    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Grove 13")
    app.xdo("key", "Return")
    app.button_bounds("Room info: Grove 13")
    app.type_message("GroveDraft")
    app.press_button("Filter by People")
    app.button_bounds("Grove 14")
    until("People hid the selected room", lambda: "Grove 13" not in buttons())
    app.press_button("Filter by People")
    x, y, w, h = app.button_bounds("Grove 13")
    capture("filter-target.png")
    assert abs(y + h / 2 - 200) < 2, (x, y, w, h)
    app.see("GroveDraft", left=440)
    print("PASS: clearing People restored the selected room at the top, including the heading offsets. Its draft stayed in place.", flush=True)
    app.click("Lab", right=68)
    app.button_bounds("Encrypted workshop", 68, 440)
    app.press_button("Home")
    assert app.button_bounds("Grove 13") == [x, y, w, h]
    app.see("GroveDraft", left=440)
    print("PASS: returning from Lab to Home revealed Grove 13 at the same position.", flush=True)

    source = app.selected()
    url = server + "/_matrix/client/v3/rooms/" + quote(source, safe="")
    with urlopen(Request(url + "/send/m.room.message/cypress",
                         json.dumps({"msgtype":"m.text", "body":"Cypress"}).encode(), headers, method="PUT")) as response:
        original = json.load(response)["event_id"]
    row = app.see("Cypress", left=440)
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    app.press_button("Forward")
    app.button_bounds("Close Forward")
    app.button_bounds("Send: Grove 13")
    app.xdo("type", "Grove")
    app.xdo("key", "Tab")
    until("tab reached the highlighted room", lambda: "Open room: Grove 13" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Tab")
    until("tab reached its Send button", lambda: "Send: Grove 13" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Tab")
    until("tab stayed in Forward", lambda: "Close Forward" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Tab")
    app.xdo("key", "Up")
    more = "and 4 others..."
    x, y, w, h = app.button_bounds(more)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
    capture("forward-more.png")
    assert x == 300 and abs(y - 622.5) <= 2 and (w, h) == (502, 44), (x, y, w, h)
    app.xdo("key", "Return")
    until("expanded four hidden rooms", lambda: more not in buttons())
    assert not any(b.startswith("Queued:") for b in buttons())
    app.xdo("key", "Down", "Down", "Down")
    until("wrapped to the last of 24 destinations", lambda: "Send: Grove 13" not in buttons()
          and any(b.startswith("Send: Grove ") for b in buttons()))
    capture("forward-last.png")
    app.xdo("key", "Down")
    app.button_bounds("Send: Grove 13")
    app.xdo("key", "ctrl+a", "type", "MissingGrove")
    app.see("matching", left=280, right=820)
    app.xdo("key", "Return", "ctrl+a", "type", "@bob:chatrix.test")
    app.button_bounds("Send: Workshop DM")
    app.button_bounds("Send: Grove 14")
    app.xdo("key", "ctrl+a", "type", "Grove 13")
    # "G" already matches Grove 13. Wait for the final query to leave
    # exactly one destination before changing the room order.
    until("only the original Grove 13 matches", lambda:
          [b for b in buttons() if b.startswith("Send: ")] == ["Send: Grove 13"])
    capture("forward-original.png")
    # A newer room with the same name must not take over the keyboard target.
    with urlopen(Request(server + "/_matrix/client/v3/createRoom",
                         json.dumps({"name":"Grove 13"}).encode(), headers)) as response:
        duplicate = json.load(response)["room_id"]
    app.button_bounds(f"Send: Grove 13 ({duplicate})")
    app.button_bounds(f"Send: Grove 13 ({source})")
    capture("forward-reordered.png")
    app.xdo("key", "Return", "Return")
    queued = f"Queued: Grove 13 ({source})"
    try:
        until("copy queued for Grove 13", lambda: any(b.startswith("Queued: Grove 13") for b in buttons()))
        assert queued in buttons(), buttons()
    finally:
        capture("forward-duplicate.png")
    app.button_bounds(f"Send: Grove 13 ({duplicate})")
    app.xdo("key", "Escape")
    until("Escape closed Forward", lambda: queued not in buttons())
    def copies():
        with urlopen(Request(url + "/messages?dir=b&limit=10", headers=headers)) as response:
            return [e["event_id"] for e in json.load(response)["chunk"] if e["content"].get("body") == "Cypress"]
    events = until("forward delivered", lambda: ids if len(ids := copies()) > 1 else None)
    assert len(events) == 2 and original in events and app.selected() == source, events
    app.xdo("type", "Again")
    app.see("GroveDraftAgain", left=440)
    print("PASS: Up and Down wrapped across 24 Forward results. A Matrix ID found both DMs, Enter twice queued just one copy and Escape returned typing to GroveDraft.", flush=True)
    def original_row():
        rows = [w for w in app.words(region=(440, 1120), enlarged=True) if w["text"] == "Cypress"]
        return min(rows, key=lambda w: int(w["top"])) if len(rows) == 2 else None
    row = until("original Cypress above the copy", original_row)
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    app.press_button("Forward")
    app.button_bounds("Close Forward")
    app.xdo("type", "Grove")
    app.xdo("key", "Up")
    x, y, w, h = app.button_bounds("and 5 others...")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    until("pointer expanded five hidden rooms", lambda: "and 5 others..." not in buttons())
    app.xdo("key", "ctrl+a", "type", "Grove 13")
    app.button_bounds(f"Send: Grove 13 ({source})")
    print("PASS: Forward showed the first 20 results. Enter expanded four more and a pointer click expanded five after reopening.", flush=True)
    with urlopen(Request(url + "/redact/" + quote(original, safe="") + "/remove", b"{}", headers, method="PUT")) as response:
        assert json.load(response)["event_id"]
    until("redaction closed Forward", lambda: "Close Forward" not in buttons())
    assert copies() == [next(event for event in events if event != original)]
    app.see("GroveDraftAgain", left=440)
    print("PASS: redacting the original closed Forward without touching the copy or the draft.", flush=True)


def element(page):
    from playwright.sync_api import expect

    page.get_by_role("treeitem", name="Home").get_by_role("button", name="Home", exact=True).click()
    # The first Element sync can replace the seeded flat list with defaults.
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Preferences", exact=True).first.click()
    sections = dialog.get_by_role("switch", name="Show sections")
    if sections.is_checked():
        dialog.get_by_text("Show sections", exact=True).click()
    expect(sections).not_to_be_checked()
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="Collapse all sections")).to_have_count(0)
    rows = page.locator(".mx_RoomListItemView").get_by_test_id("room-name")
    def check(expected):
        expect(rows.filter(has_text="Larch")).to_be_visible()
        expect(rows.filter(has_text="Maple")).to_be_visible()
        expect(rows.filter(has_text="Willow")).to_be_visible()
        expect(rows.filter(has_text=re.compile("^(" + "|".join(RECENT) + ")$"))).to_have_text(expected)

    check(RECENT)
    for choice, order in [("Unread first", UNREAD), ("A-Z", ALPHABETIC), ("Latest activity", RECENT)]:
        # A session notification can cover the header on a fresh Element login.
        page.get_by_role("button", name="Room Options", exact=True).press("Enter")
        page.get_by_role("menuitemradio", name=choice, exact=True).press("Enter")
        check(order)
    print("PASS: Element sorted six rooms by activity, unread state and name, including muted and low-priority rooms.", flush=True)
    page.get_by_role("button", name="Room Options", exact=True).press("Enter")
    page.get_by_role("menuitemradio", name="A-Z", exact=True).press("Enter")
    check(ALPHABETIC)
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    rows.filter(has_text="Larch").click()
    expect(page.locator(".mx_RoomHeader")).to_contain_text("Larch")
    page.get_by_role("button", name="Room Options", exact=True).press("Enter")
    page.get_by_role("menuitemradio", name="Latest activity", exact=True).press("Enter")
    check(LARCH_OPEN)
    print("PASS: Element kept Larch first while it was open and sorted the other rooms by activity.", flush=True)


def chatrix(alice, until, new_device):
    def check(desktop, expected):
        def order():
            rows = []
            for label in json.loads(desktop.accessible_controls()):
                name = label.split(",")[0]
                if name in RECENT:
                    bounds = desktop.accessible_controls("--bounds", label, "68", "440").strip()
                    if bounds:
                        rows.append((json.loads(bounds)[1], name))
            return [name for _, name in sorted(rows)]
        try:
            until(f"{desktop.name}: {expected}", lambda: order() == expected)
        except AssertionError:
            desktop.run("import", "-window", desktop.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "room-order.png"))
            raise AssertionError(f"{desktop.name} displayed {order()}, expected {expected}")

    def sort(title):
        alice.press_button("Room Options")
        alice.press_button(title)

    check(alice, RECENT)
    alice.type_message("WorkshopDraft", left=440)
    sort("Unread first")
    check(alice, UNREAD)
    sort("A-Z")
    check(alice, ALPHABETIC)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("WorkshopDraft", left=440)
    check(alice, ALPHABETIC)
    laptop = new_device()
    laptop.login("alice")
    check(laptop, RECENT)
    alice.press_button("Larch")
    alice.button_bounds("Room info: Larch")
    alice.type_message("LarchDraft", left=440)
    alice.xdo("key", "alt+Down")
    alice.see("Maple", left=440)
    alice.xdo("key", "alt+Up")
    alice.see("LarchDraft", left=440)
    sort("Latest activity")
    check(alice, LARCH_OPEN)
    print("PASS: all three orders matched Element. A-Z survived restart and affected Alt+Down; a second device kept Latest activity.", flush=True)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Developer mode on this device: off")
    alice.button_bounds("Use account developer mode")
    alice.press_button("Back to chat")
    alice.edit_device_only("RoomList.preferredSorting", "Alphabetic", "Alphabetic", invalid="A-Z")
    check(alice, ALPHABETIC)
    check(laptop, RECENT)
    alice.edit_device_only("RoomList.preferredSorting", None, "Recency")
    check(alice, LARCH_OPEN)
    alice.see("LarchDraft", left=440)
    print("PASS: the explorer rejected A-Z, applied Alphabetic on one device and restored Recency on null. Larch kept its draft.", flush=True)
    alice.press_button("Maple")
    alice.button_bounds("Room info: Maple")
    check(alice, RECENT)
    maple_y = alice.button_bounds("Maple")[1]
    laptop.press_button("Larch")
    laptop.button_bounds("Room info: Larch")
    larch_y = laptop.button_bounds("Larch")[1]
    laptop.send("Beech")
    laptop.see("Beech", left=440)
    check(alice, LARCH_OPEN)
    assert alice.button_bounds("Maple")[1] == maple_y
    check(laptop, RECENT)
    assert laptop.button_bounds("Larch")[1] == larch_y
    alice.press_button("Outside space")
    alice.button_bounds("Room info: Outside space")
    until("Maple returned to its normal position", lambda: alice.button_bounds("Maple")[1] > maple_y)
    alice.press_button("Larch")
    alice.see("Beech", left=440)
    alice.see("LarchDraft", left=440)
    print("PASS: a new message kept Maple in place on Alice's first device and Larch on her laptop. Leaving Maple released its slot and moved Larch to the top.", flush=True)


def element_sections(page, server, session):
    from playwright.sync_api import expect
    from urllib.parse import quote, unquote
    from urllib.request import Request, urlopen
    from visual_journey import check_element_mention

    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    expect(page.get_by_text("Introducing Sections", exact=True)).to_be_visible(timeout=30000)
    page.get_by_role("button", name="Ok", exact=True).click()
    page.get_by_role("treeitem", name="Home").get_by_role("button", name="Home", exact=True).click()
    header = page.get_by_role("button", name=re.compile("Favourites", re.I)).first
    expect(header).to_have_attribute("aria-expanded", "true")
    willow = page.locator(".mx_RoomListItemView").filter(has=page.get_by_test_id("room-name").filter(has_text="Willow"))
    expect(willow).to_be_visible()
    assert header.bounding_box()["height"] == 40
    assert willow.bounding_box()["y"] == header.bounding_box()["y"] + 40
    badge = willow.get_by_test_id("notification-decoration")
    expect(badge).to_have_text("")
    assert badge.bounding_box()["width"] == badge.bounding_box()["height"] == 20
    header.press("ArrowLeft")
    expect(page.get_by_test_id("room-name").filter(has_text="Willow")).to_have_count(0)
    expect(header.get_by_test_id("notification-decoration")).to_have_text("1")
    header.press("ArrowRight")
    expect(willow).to_be_visible()
    header.press("ArrowRight")
    expect(willow).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(header).to_be_focused()
    page.get_by_role("button", name="Collapse all sections").press("Enter")
    chats = page.get_by_role("button", name="Toggle Chats section").first
    expect(chats).to_have_attribute("aria-expanded", "false")
    check_element_mention(chats, invitation=True)
    page.get_by_role("button", name="Expand all sections").press("Enter")
    expect(chats.get_by_test_id("notification-decoration")).to_have_count(0)
    def settings():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog = page.locator(".mx_UserSettingsDialog")
        dialog.get_by_text("Preferences", exact=True).first.click()
        return dialog
    dialog = settings()
    expect(dialog.get_by_role("switch", name="Show sections")).to_be_checked()
    dialog.get_by_text("Show sections", exact=True).click()
    expect(dialog.get_by_role("switch", name="Show sections")).not_to_be_checked()
    page.keyboard.press("Escape")
    expect(header).to_have_count(0)
    expect(page.get_by_test_id("room-name").filter(has_text="Willow")).to_be_visible()
    expect(header).to_have_attribute("aria-expanded", "true", timeout=90000)
    expect(settings().get_by_role("switch", name="Show sections")).to_be_checked()
    print("PASS: Element received the restored account choice and grouped the tagged rooms again.", flush=True)
    page.keyboard.press("Escape")
    maple = page.locator(".mx_RoomListItemView").filter(has=page.get_by_test_id("room-name").filter(has_text="Maple"))
    maple.hover()
    maple.get_by_role("button", name="More Options").click()
    page.get_by_role("menuitem", name="Move to", exact=True).hover()
    page.get_by_role("menuitem", name="New section").click()
    dialog = page.get_by_role("dialog", name="Create a section")
    dialog.get_by_role("textbox", name="Section name").fill("Orchard")
    dialog.get_by_role("button", name="Create section").click()
    expect(page.get_by_role("button", name=re.compile("Toggle Orchard section"))).to_be_visible()
    expect(page.get_by_text("Chat moved", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("Toggle Grove section"))).to_be_visible(timeout=90000)
    expect(page.get_by_role("button", name=re.compile("Toggle Discarded section"))).to_have_count(0)
    print("PASS: Element displayed the empty Grove section created in Chatrix.", flush=True)
    renamed = page.get_by_role("button", name=re.compile("Toggle Copse section"))
    expect(renamed).to_be_visible(timeout=90000)
    expect(renamed).to_have_count(0, timeout=60000)
    expect(maple).to_be_visible()
    print("PASS: Element showed the renamed Copse heading and kept Maple in the room list after Chatrix removed the section.", flush=True)
    larch = page.get_by_role("row", name="Open room Larch")
    heading = larch.locator('xpath=preceding::*[@role="row" and @aria-level="1"][1]')
    # Element can render Larch in both sections between the two tag updates.
    expect(heading).to_have_text(["Grove"], timeout=60000)
    expect(larch).to_have_count(1)
    headers = page.locator('[aria-level="1"][role="row"]')
    expect(headers.filter(has_text="Chats").first).to_be_visible()
    names = headers.all_text_contents()
    assert next(i for i, name in enumerate(names) if "Chats" in name) < next(i for i, name in enumerate(names) if "Grove" in name), names
    previous_url = page.url
    larch.click()
    page.wait_for_url(lambda url: url != previous_url and "#/room/" in url)
    room_id = unquote(page.url.split("#/room/")[1].split("/")[0])
    request = Request(server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") +
                      "/rooms/" + quote(room_id, safe="") + "/tags", headers={"Authorization":"Bearer " + session["access_token"]})
    with urlopen(request, timeout=15) as result:
        tags = json.load(result)["tags"]
    assert tags["u.botany"] == {"order":0.41} and "m.lowpriority" not in tags, tags
    print("PASS: Element placed Larch under Grove. Its unrelated u.botany tag kept its order.", flush=True)


def section_keys(alice, server, until):
    from session_record_journey import account_data
    session = alice.session()["session"]
    def settings():
        return account_data(server, session, "im.vector.web.settings")
    def buttons():
        return json.loads(alice.accessible_controls())
    def moving(label):
        try:
            until(label, lambda: label in json.loads(alice.accessible_controls("--status")), timeout=6)
        except AssertionError:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/key-drag.png")
            print(alice.accessible_controls("--focused"), alice.accessible_controls("--status"), buttons(), flush=True)
            raise
    alice.all_rooms()
    workshop = alice.selected()
    alice.type_message("SectionDraft", left=440)
    alice.press_button("New conversation")
    alice.press_button("New section")
    alice.click("name", left=70, right=438)
    alice.xdo("type", "Grove")
    alice.press_button("Create section")
    dismiss = "Dismiss room list notification"
    alice.press_button(dismiss)
    alice.button_bounds("Collapse Grove")
    tag = next(iter(settings()["RoomList.CustomSectionData"]))
    order = "RoomList.OrderedCustomSections"
    assert settings()[order] == [tag, "chats"]
    alice.focus_button("Collapse Grove")
    alice.xdo("key", "space")
    moving("Moving Grove. Use Up or Down.")
    assert "Encrypted workshop" not in buttons()
    alice.xdo("key", "Down")
    moving("Move Grove after Chats")
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/moving-section.png")
    alice.xdo("key", "Escape")
    alice.button_bounds("Encrypted workshop")
    assert settings()[order] == [tag, "chats"]
    assert "Collapse Grove" in json.loads(alice.accessible_controls("--focused"))
    alice.xdo("key", "space", "Down", "space")
    until("Chats precedes Grove on the account", lambda: settings()[order] == ["chats", tag])
    alice.button_bounds("Collapse Grove")
    print("PASS: Space folded the headings. Escape restored their order and focus. Space, Down, Space moved Grove after Chats.", flush=True)
    alice.press_button("Collapse Grove")
    alice.focus_button("Outside space")
    alice.xdo("key", "space", "Down")
    moving("Move Outside space to Grove")
    alice.xdo("key", "Escape")
    alice.button_bounds("Outside space")
    assert "Outside space" in json.loads(alice.accessible_controls("--focused"))
    assert dismiss not in buttons()
    alice.xdo("key", "space", "Down", "space")
    until("Outside space moved into the collapsed heading", lambda: "Outside space" not in buttons())
    until("focus on the heading containing the moved room", lambda: "Expand Grove" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Return")
    alice.button_bounds("Outside space")
    alice.press_button(dismiss)
    assert alice.selected() == workshop
    alice.see("SectionDraft", left=440)
    print("PASS: cancelling kept Outside space in Chats. Dropping moved it to collapsed Grove and kept the workshop draft.", flush=True)
    def pick_up(label, distance=9):
        x, y, w, h = alice.button_bounds(label, 68, 440)
        alice.xdo("mousemove", "--window", alice.window, x + 80, y + h // 2, "mousedown", 1,
                  "mousemove", "--window", alice.window, x + 80, y + h // 2 - distance)
    def over_chats():
        target = until("folded Chats", lambda: next((b for b in buttons() if b.startswith("Expand Chats")), None))
        x, y, w, h = alice.button_bounds(target)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2)
        try:
            until("highlight on Chats", lambda: alice.color_area((38, 40, 45), f"{w}x{h}+{x}+{y}") > 4000, timeout=5)
        finally:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/drag-section.png")
    pick_up("Collapse Grove", distance=4)
    alice.see("SectionDraft", left=440)
    assert "Outside space" in buttons() and "Encrypted workshop" in buttons()
    alice.xdo("mouseup", 1)
    alice.button_bounds("Expand Grove")
    pick_up("Expand Grove")
    over_chats()
    assert "Encrypted workshop" not in buttons()
    alice.xdo("key", "Escape")
    alice.button_bounds("Collapse Chats")
    alice.xdo("mouseup", 1)
    alice.button_bounds("Encrypted workshop")
    assert "Expand Grove" in buttons() and "Outside space" not in buttons()
    assert settings()[order] == ["chats", tag]
    pick_up("Expand Grove")
    over_chats()
    alice.xdo("mouseup", 1)
    until("Grove before Chats", lambda: settings()[order] == [tag, "chats"])
    alice.button_bounds("Encrypted workshop")
    assert "Expand Grove" in buttons()
    pick_up("Collapse Chats")
    until("Chats folded", lambda: "Encrypted workshop" not in buttons())
    alice.xdo("mousemove", "--window", alice.window, 560, 400, "mouseup", 1)
    alice.button_bounds("Encrypted workshop")
    assert "Expand Grove" in buttons() and settings()[order] == [tag, "chats"]
    alice.press_button("Expand Grove")
    pick_up("Outside space", distance=6)
    alice.xdo("key", "Escape", "mouseup", 1)
    alice.button_bounds("Room info: Encrypted workshop")
    assert alice.selected() == workshop
    alice.see("SectionDraft", left=440)
    print("PASS: 4 px of pointer motion clicked the heading. Escape cancelled a 6 px drag without opening the chat under the pointer.", flush=True)
    print("PASS: dragging Grove highlighted Chats. Escape and an outside drop restored the list. Dropping on Chats moved Grove and kept only Grove collapsed.", flush=True)


def chatrix_sections(alice, until, open_element, new_desktop):
    from session_record_journey import account_data
    from visual_journey import check_chatrix_mention
    def controls():
        return json.loads(alice.accessible_controls())
    def trees():
        return [row["text"] for row in sorted(alice.words(enlarged=True, region=(126, 435)), key=lambda r: int(r["top"]))
                if row["text"] in TREES]
    def prefs():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Preferences")

    alice.all_rooms()
    alice.type_message("SectionDraft", left=440)
    event = "im.vector.web.settings"
    server, session = os.environ["CHATRIX_TEST_SERVER"], alice.session()["session"]
    settings = account_data(server, session, event)
    settings["releaseAnnouncementData"] = {"previous": True}
    account_data(server, session, event, settings)
    ready = alice.config / "element-announcement-ready"
    viewer = open_element("--section-announcement", CHATRIX_ANNOUNCEMENT_READY=str(ready))
    until("Element's sections announcement", ready.exists, timeout=60)
    dismiss = "Dismiss sections announcement"
    alice.press_button("New conversation")
    until("plus focuses the announcement action", lambda: dismiss in json.loads(alice.accessible_controls("--focused")))
    assert "Start chat" not in controls()
    alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-announcement.png"))
    x, y, w, h = alice.button_bounds(dismiss)
    ax, ay, aw, ah = alice.button_bounds("New conversation")
    assert (w, h) == (62, 36) and x + w == ax + aw + 360 and y + h / 2 == ay + ah / 2, (x, y, w, h)
    assert alice.color_area((236, 237, 239), "368x124+439+36") > 35000
    alice.xdo("key", "Return")
    assert viewer.wait(timeout=45) == 0
    expected = {**settings, "releaseAnnouncementData": {"previous": True, "room_list_section": True}}
    assert account_data(server, session, event) == expected
    until("sections introduction dismissed", lambda: "Dismiss sections announcement" not in controls())
    # Give the regular Element session the unread announcement to exercise its Ok button too.
    account_data(server, session, event, settings)
    until("unseen introduction visible", lambda: "Dismiss sections announcement" in controls())
    try:
        until("grouped favourite, ordinary and low-priority rooms", lambda: trees() == ["Willow", "Maple", "Larch"])
    except AssertionError:
        alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "section-order.png"))
        raise AssertionError(f"room order: {trees()}; accessible buttons: {controls()}")
    favourite = alice.button_bounds("Collapse Favourites")
    willow = alice.button_bounds("Willow")
    chats = alice.button_bounds("Collapse Chats")
    assert favourite[3] == chats[3] == 36 and willow[3] == 52, (favourite, willow, chats)
    assert willow[1] - favourite[1] == 40 and chats[1] - willow[1] == 56, (favourite, willow, chats)
    def badge_area(label):
        x, y, w, h = alice.button_bounds(label)
        return alice.color_area((18, 154, 120), f"{w // 2}x{h}+{x + w // 2}+{y}")
    assert badge_area("Willow") > 265
    print("PASS: Willow's marked-unread badge was a solid 20 px counter. The first heading took 40 px and Willow took 52 px in both clients.", flush=True)
    alice.type_message("", left=440)
    alice.xdo("key", "shift+F6")
    def focus(key, name):
        alice.xdo("key", key)
        until("focused " + name, lambda: name in json.loads(alice.accessible_controls("--focused")))
    focus("Home", "Collapse Favourites")
    focus("Left", "Expand Favourites, 1 unread")
    until("hidden favourite", lambda: trees() == ["Maple", "Larch"])
    assert badge_area("Expand Favourites, 1 unread") > 120
    focus("Right", "Collapse Favourites")
    assert badge_area("Collapse Favourites") == 0
    focus("Right", "Willow")
    focus("Left", "Collapse Favourites")
    focus("Left", "Expand Favourites, 1 unread")
    alice.see("SectionDraft", left=440)
    alice.click("Lab", right=68)
    until("lone Chats section is flat", lambda: "Collapse Chats" not in controls())
    alice.all_rooms()
    alice.press_button("Expand Favourites, 1 unread")
    print("PASS: collapsing Favourites put Willow's unread count in the heading. Expanding it cleared the heading badge and restored Willow.", flush=True)
    assert alice.button_bounds("Collapse all sections")[2:] == [28, 28]
    alice.press_button("Collapse all sections")
    until("all rows collapsed", lambda: not trees())
    summary = alice.button_bounds("Expand Chats, invitation, mentions, 1 unread")
    check_chatrix_mention(alice, summary, inset=8)
    alice.press_button("Expand all sections")
    until("all rows restored", lambda: len(trees()) == 3)
    assert badge_area("Collapse Chats") == 0
    alice.button_bounds("Workshop DM, 1 mentions")
    peer = open_element()
    def flat_list():
        assert peer.poll() is None, "Element exited before disabling sections"
        return "Filter by Favourites" in controls()
    until("Element disabled room sections", flat_list, timeout=100)
    assert "Collapse all sections" not in controls()
    alice.press_button("New conversation")
    alice.button_bounds("Start chat")
    assert "New section" not in controls()
    alice.xdo("key", "Escape")
    until("closed compose menu", lambda: "Start chat" not in controls())
    assert "Dismiss sections announcement" not in controls()
    alice.press_button("Filter by Favourites")
    until("favourites filter with sections off", lambda: trees() == ["Willow"])
    assert "Filter by Low priority" not in controls()
    alice.focus_button("Expand filter list")
    alice.xdo("key", "Return")
    alice.press_button("Filter by Low priority")
    until("low priority filter", lambda: trees() == ["Larch"])
    alice.press_button("Collapse filter list")
    alice.button_bounds("Expand filter list")
    low = alice.button_bounds("Filter by Low priority")
    unread = alice.button_bounds("Filter by Unreads")
    assert low[0] < unread[0] and low[1] == unread[1], (low, unread)
    assert json.loads(alice.accessible_controls("--pressed", "Filter by Low priority"))
    assert not json.loads(alice.accessible_controls("--pressed", "Filter by Unreads"))
    assert "Filter by Favourites" not in controls()
    alice.press_button("Filter by Low priority")
    until("clearing promoted filter restored default order", lambda:
          "Filter by Low priority" not in controls() and len(trees()) == 3)
    print("PASS: Enter expanded the filters. Collapsing put active Low priority first. Clearing it restored the other filters and all three rooms.", flush=True)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("SectionDraft", left=440)
    until("restored flat list", lambda: "Filter by Favourites" in controls() and len(trees()) == 3)
    assert "Dismiss sections announcement" not in controls()
    print("PASS: Element's Ok hid the announcement in Chatrix across restart. Acknowledging it in Chatrix preserved the other announcement flag and section settings.", flush=True)
    prefs()
    alice.press_button("Restore default room sections")
    alice.press_button("Back to chat")
    until("account reset regrouped rooms", lambda: trees() == ["Willow", "Maple", "Larch"])
    alice.press_button("Collapse Orchard")
    until("Element moved Maple into Orchard", lambda: trees() == ["Willow", "Larch"])
    dismiss_toast = "Dismiss room list notification"
    assert dismiss_toast not in controls()
    def toast(label):
        until(label, lambda: label in json.loads(alice.accessible_controls("--status")))
        alice.button_bounds(dismiss_toast)
    alice.press_button("Expand Orchard")
    alice.see("SectionDraft", left=440)
    def new_section(name):
        alice.press_button("New conversation")
        alice.press_button("New section")
        alice.click("name", left=70, right=438)
        alice.xdo("type", name)
    new_section("Discarded")
    alice.press_button("Cancel section")
    assert dismiss_toast not in controls()
    new_section("Grove")
    alice.press_button("Create section")
    toast("Section created")
    alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "section-created.png"))
    alice.focus_button(dismiss_toast)
    alice.xdo("key", "Return")
    until("dismissed section confirmation", lambda: dismiss_toast not in controls())
    alice.press_button("Collapse Grove")
    alice.click("Lab", right=68)
    until("empty Home section hidden in Lab", lambda: "Expand Grove" not in controls() and "Collapse Grove" not in controls())
    alice.all_rooms()
    alice.press_button("Expand Grove")
    alice.press_button("Edit section Orchard")
    until("section editor opened", lambda: "Save section name" in controls())
    alice.click("Orchard", left=70, right=438)
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "Copse")
    alice.see("Copse", left=70, right=438)
    alice.press_button("Save section name")
    alice.see("Copse", left=70, right=438)
    alice.press_button("Collapse Copse")
    until("renamed section kept Maple", lambda: trees() == ["Willow", "Larch"])
    alice.press_button("Expand Copse")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"setting_defaults":{"RoomList.showSections":False}}))
    alice.start()
    until("deployment default flattened sections", lambda: "Filter by Favourites" in controls())
    prefs()
    alice.press_button("Show sections: off")
    alice.press_button("Back to chat")
    until("account choice above deployment", lambda: "Collapse Favourites" in controls())
    alice.press_button("Collapse Copse")
    until("restored Copse contains Maple after restart", lambda: trees() == ["Willow", "Larch"])
    alice.press_button("Expand Copse")
    assert "Collapse Grove" in controls() and "Collapse Discarded" not in controls()
    alice.see("SectionDraft", left=440)
    alice.press_button("Edit section Copse")
    alice.press_button("Remove section")
    alice.press_button("Cancel section")
    alice.press_button("Edit section Copse")
    alice.press_button("Remove section")
    alice.press_button("Confirm removal")
    until("removing section kept Maple", lambda: "Edit section Copse" not in controls() and "Maple" in trees())
    alice.press_button("Room Options")
    alice.press_button("Reorder sections")
    alice.press_button("Move Grove down")
    until("Grove follows Chats", lambda: "Move Grove up" in controls() and "Move Grove down" not in controls())
    alice.press_button("Move Grove up")
    until("Grove precedes Chats again", lambda: "Move Grove down" in controls() and "Move Grove up" not in controls())
    alice.press_button("Done reordering sections")
    def header_center(name):
        bounds = alice.accessible_controls("--bounds", "Collapse " + name).strip()
        if bounds:
            x, y, w, h = json.loads(bounds)
            return (x + w // 2, y + h // 2)
    gx, gy = until("Grove drag source", lambda: header_center("Grove"))
    tx, ty = until("Chats drop target", lambda: header_center("Chats"))
    assert gy < ty
    alice.xdo("mousemove", "--window", alice.window, gx, gy, "mousedown", 1,
              "mousemove", "--window", alice.window, gx, gy + 8)
    folded = until("Chats folded while dragging Grove", lambda: next((b for b in controls() if b.startswith("Expand Chats")), None))
    tx, ty, tw, th = alice.button_bounds(folded)
    alice.xdo("mousemove", "--window", alice.window, tx + tw // 2, ty + th // 2, "mouseup", 1)
    def grove_follows_chats():
        grove, chats = header_center("Grove"), header_center("Chats")
        return grove and chats and grove[1] > chats[1]
    until("dragged Grove below Chats without collapsing it", grove_follows_chats)
    def larch_bounds():
        label = until("visible Larch row", lambda: next((b for b in controls() if b.split(",")[0] == "Larch"), None))
        return alice.button_bounds(label, 68, 440)
    def larch_menu():
        x, y, w, h = larch_bounds()
        alice.xdo("mousemove", "--window", alice.window, x + 80, y + h // 2, "click", 3)
        until("Larch menu opened", lambda: "Close menu for Larch" in controls())
    def move_menu():
        larch_menu()
        alice.press_button("Move Larch to section")
    move_menu()
    x, y, w, h = alice.button_bounds("Move to Grove")
    assert "Close menu for Larch" in controls() and "Collapse Chats" in controls()
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    toast("Chat moved")
    alice.press_button(dismiss_toast)
    alice.press_button("Collapse Grove")
    until("Larch moved out of Low priority into Grove", lambda: "Larch" not in trees() and "Collapse Low priority" not in controls())
    alice.press_button("Expand Grove")
    assert peer.wait(timeout=45) == 0
    move_menu()
    alice.button_bounds("Remove from Grove")
    assert json.loads(alice.accessible_controls("--pressed", "Remove from Grove"))
    alice.press_button("Remove from Grove")
    alice.press_button("Collapse Chats")
    until("toggling Grove moved Larch back to Chats", lambda: trees() == ["Willow"])
    def expand_chats():
        alice.press_button(until("collapsed Chats heading", lambda: next((b for b in controls() if b.split(",")[0] == "Expand Chats"), None)))
    expand_chats()
    move_menu()
    alice.press_button("New section for Larch")
    alice.click("name", left=70, right=438)
    alice.xdo("type", "Alder")
    alice.press_button("Cancel section")
    alice.press_button("New section for Larch")
    alice.click("name", left=70, right=438)
    alice.xdo("type", "Hazel")
    alice.press_button("Create section")
    toast("Chat moved")
    assert "Section created" not in json.loads(alice.accessible_controls("--status"))
    alice.press_button(dismiss_toast)
    alice.press_button("Collapse Hazel")
    until("new section contains Larch", lambda: trees() == ["Willow", "Maple"])
    assert "Edit section Alder" not in controls()
    alice.press_button("Expand Hazel")
    larch_menu()
    alice.press_button("Remove Larch from Hazel")
    until("Larch menu closed after removal", lambda: "Close menu for Larch" not in controls())
    toast("Chat moved")
    alice.press_button(dismiss_toast)
    alice.press_button("Collapse Chats")
    until("Larch and Maple are in Chats", lambda:
          {b.split(",")[0] for b in controls()}.intersection(TREES) == {"Willow"})
    expand_chats()
    alice.see("SectionDraft", left=440)
    print("PASS: Larch moved to the new Hazel section without opening its chat. Removing it returned it to Chats and kept the workshop draft.", flush=True)
    def room_action(name):
        larch_menu()
        alice.press_button(name)
        until("Larch menu closed", lambda: "Close menu for Larch" not in controls())
    room_action("Copy link to Larch")
    from urllib.parse import quote, unquote, urlsplit
    from urllib.request import Request, urlopen
    link = alice.run("xclip", "-selection", "clipboard", "-o").stdout
    room_id = unquote(urlsplit(link).fragment.split("?", 1)[0]).removeprefix("/")
    assert room_id.startswith("!") and room_id != alice.selected(), link
    def room_data(path):
        url = server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/rooms/" + quote(room_id, safe="") + "/" + path
        with urlopen(Request(url, headers={"Authorization":"Bearer " + session["access_token"]}), timeout=10) as response:
            return json.load(response)
    def drag_larch(heading, moved=True):
        x, y, w, h = larch_bounds()
        tx, ty, tw, th = alice.button_bounds(heading)
        alice.xdo("mousemove", "--window", alice.window, x + 80, y + h // 2, "mousedown", 1,
                  "mousemove", "--window", alice.window, x + 80, y + h // 2 - 9,
                  "mousemove", "--window", alice.window, tx + tw // 2, ty + th // 2, "mouseup", 1)
        if moved:
            toast("Chat moved")
            alice.press_button(dismiss_toast)
        else:
            alice.see("SectionDraft", left=440)
            assert dismiss_toast not in controls(), heading
            assert room_data("tags")["tags"] == {"u.botany":{"order":0.41}}
        assert alice.selected() != room_id
    drag_larch("Collapse Chats", moved=False)
    drag_larch("Maple", moved=False)
    alice.press_button("Collapse Grove")
    drag_larch("Expand Grove")
    until("Larch hidden in collapsed Grove", lambda: "Larch" not in trees())
    tags = room_data("tags")["tags"]
    assert tags["u.botany"] == {"order":0.41} and any(tag.startswith("element.io.section.") for tag in tags)
    alice.xdo("key", "ctrl+k")
    alice.button_bounds("Close room switcher")
    alice.xdo("type", "Larch")
    for label, priority in (("Favourite Larch", "m.favourite"), ("Set low priority for Larch", "m.lowpriority"),
                            ("Restore priority for Larch", None)):
        alice.press_button("More Options: Larch")
        alice.press_button(label)
        until("picker priority saved", lambda: label not in controls())
        assert room_data("tags")["tags"] == (tags | {priority:{}} if priority else tags)
    alice.xdo("key", "Escape")
    until("Larch returned to collapsed Grove", lambda: "Close room switcher" not in controls() and "Larch" not in trees())
    print("PASS: Favourite and Low Priority in Ctrl+K preserved Grove membership and the unrelated ordered tag. Clearing priority returned Larch to Grove.", flush=True)
    alice.press_button("Expand Grove")
    until("Grove shows Larch", lambda: "Larch" in trees())
    drag_larch("Collapse Favourites")
    assert room_data("tags")["tags"] == {"u.botany":{"order":0.41}, "m.favourite":{}}
    until("Larch joined Willow in Favourites", lambda: set(trees()[:2]) == {"Willow", "Larch"})
    drag_larch("Collapse Chats")
    assert room_data("tags")["tags"] == {"u.botany":{"order":0.41}}
    alice.see("SectionDraft", left=440)
    print("PASS: dragging Larch to collapsed Grove, Favourites and Chats preserved the unrelated tag and open draft.", flush=True)
    room_action("Favourite Larch")
    assert room_data("tags")["tags"] == {"u.botany":{"order":0.41}, "m.favourite":{}}
    room_action("Set low priority for Larch")
    assert room_data("tags")["tags"] == {"u.botany":{"order":0.41}, "m.lowpriority":{}}
    # With Hazel and Grove still present, Low priority extends below the fold.
    alice.press_button(dismiss_toast)
    alice.xdo("mousemove", "--window", alice.window, 230, 680, "click", "--repeat", 3, 5)
    until("Larch fully in view", lambda: larch_bounds()[1] + 44 <= 740)
    room_action("Restore priority for Larch")
    assert room_data("tags")["tags"] == {"u.botany":{"order":0.41}}
    larch_menu()
    if "Mark Larch as read" in controls():
        alice.press_button("Mark Larch as read")
        until("Larch menu closed", lambda: "Close menu for Larch" not in controls())
        larch_menu()
    alice.press_button("Mark Larch as unread")
    until("Larch menu closed", lambda: "Close menu for Larch" not in controls())
    assert room_data("account_data/m.marked_unread")["unread"]
    # Leave the row so the action buttons give way to the counter.
    alice.type_message("", left=440)
    until("Mark as unread drew a counter", lambda: badge_area("Larch") > 265)
    room_action("Mark Larch as read")
    assert not room_data("account_data/m.marked_unread")["unread"]
    alice.type_message("", left=440)
    until("Mark as read cleared the counter", lambda: badge_area("Larch") == 0)
    alice.see("SectionDraft", left=440)
    print("PASS: the room menu copied Larch's link, switched its tags and marked it unread then read. Synapse kept the unrelated botany tag and the workshop stayed open.", flush=True)
    alice.press_button("Filter by People")
    until("only direct chats", lambda: "Collapse Chats" not in controls() and "Willow" not in controls())
    dm = until("DM row", lambda: next((b for b in controls() if b.split(",")[0] == "Workshop DM"), None))
    x, y, w, h = alice.button_bounds(dm, 68, 440)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
    until("direct chat menu", lambda: "Close menu for Workshop DM" in controls())
    assert {"Copy link to Workshop DM", "Invite to Workshop DM"}.isdisjoint(controls())
    mark = next(b for b in controls() if b.startswith("Mark Workshop DM as "))
    mx, my, _, mh = alice.button_bounds(mark)
    assert (mx, my, mh) == (x + w // 2 + 8, y + h // 2 + 18, 40), (mx, my, mh)
    assert alice.button_bounds(dm, 68, 440) == [x, y, w, h]
    nx, ny, nw, nh = alice.button_bounds("Notifications for Workshop DM")
    alice.xdo("mousemove", "--window", alice.window, nx + nw // 2, ny + nh // 2, "click", 1)
    assert alice.button_bounds("Match default settings")[:2] == [mx, my]
    alice.press_button("Back to room menu")
    alice.button_bounds("Close menu for Workshop DM")
    alice.xdo("key", "Escape")
    until("Escape restored the DM row", lambda: dm in json.loads(alice.accessible_controls("--focused")))
    alice.see("SectionDraft", left=440)
    print("PASS: right-click opened the DM menu at the pointer without moving the row. Notifications and Back kept that position. Escape returned focus to the DM and kept the workshop draft.", flush=True)
    alice.press_button("Filter by People")
    print("PASS: renaming kept Maple in its section across restart. Cancelling removal kept the heading, confirming removed it, and the draft survived.", flush=True)
    prefs()
    alice.press_button("Show sections on this device: on")
    alice.button_bounds("Use account room sections")
    alice.press_button("Back to chat")
    until("only the device switched to filters", lambda: "Filter by Favourites" in controls())
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("SectionDraft", left=440)
    alice.button_bounds("Filter by Favourites")
    assert "Collapse Grove" not in controls()
    laptop = new_desktop()
    laptop.sign_in("alice")
    laptop.all_rooms()
    laptop.button_bounds("Collapse Grove")
    assert "Filter by Favourites" not in json.loads(laptop.accessible_controls())
    assert account_data(server, session, event)["RoomList.showSections"] is True
    prefs()
    alice.button_bounds("Show sections: on")
    alice.button_bounds("Show sections on this device: off")
    alice.press_button("Use account room sections")
    alice.press_button("Back to chat")
    alice.button_bounds("Collapse Grove")
    alice.button_bounds("Collapse Hazel")
    alice.see("SectionDraft", left=440)
    print("PASS: a device opt-out showed filters across restart while another device kept Grove. Reset restored both custom headings and the workshop draft.", flush=True)
    prefs()
    alice.press_button("Restore default room sections")
    alice.press_button("Back to chat")
    until("reset inherited deployment choice", lambda: "Filter by Favourites" in controls())
    assert "RoomList.showSections" not in account_data(server, session, event)
    laptop.button_bounds("Collapse Grove")
    print("PASS: section headers, filters and bulk collapse matched the account preference across restart and kept the draft.", flush=True)
    key = "releaseAnnouncementData"
    alice.enable_device_tools()
    def announcements(scope, value, expected):
        alice.edit_setting(key, scope, value, json.dumps(expected, separators=(",", ":"), sort_keys=True))
    local = {"garden":True, "room_list_section":False}
    before = account_data(server, alice.session()["session"], event)
    announcements("Device", local, local)
    alice.button_bounds(dismiss)
    assert dismiss not in json.loads(laptop.accessible_controls())
    alice.xdo("windowsize", "--sync", alice.window, 640, 740)
    until("narrow list closed", lambda: dismiss not in controls())
    alice.press_button("Home")
    x, y, w, h = alice.button_bounds(dismiss)
    assert x >= 0 and y > 112 and x + w <= 640 and y + h <= 740, (x, y, w, h)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    until("introduction closed on this device", lambda: dismiss not in controls())
    alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
    alice.all_rooms()
    alice.see("SectionDraft", left=440)
    print("PASS: the announcement sat beside New conversation at 1120 px and below it at 640 px. Enter and a pointer click both dismissed it.", flush=True)
    assert account_data(server, alice.session()["session"], event) == before
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"setting_defaults":{
        "RoomList.showSections":False, key:{"room_list_section":True}}}))
    alice.start()
    alice.see("SectionDraft", left=440)
    assert dismiss not in controls()
    announcements("Account", {}, {**local, "room_list_section":True})
    laptop.button_bounds(dismiss)
    assert dismiss not in controls()
    print("PASS: the device override reopened Introducing Sections. Ok changed only the local map and survived restart. An empty account map reopened the introduction only on the laptop.", flush=True)
    announcements("Device", None, {})
    alice.button_bounds(dismiss)
    announcements("Account", None, {"room_list_section":True})
    alice.button_bounds("Filter by Favourites")
    assert dismiss not in controls()
    laptop.button_bounds(dismiss)
    assert account_data(server, alice.session()["session"], event) == {k:v for k,v in before.items() if k != key}
    alice.see("SectionDraft", left=440)
    print("PASS: resetting the device restored the account announcement. Account reset restored the deployment dismissal and preserved section settings and the draft.", flush=True)

    data_key = "RoomList.CustomSectionData"
    order_key = "RoomList.OrderedCustomSections"
    tag = "element.io.section.elm"
    data = {tag: {"tag":tag, "name":"Elm", "custom":{"keep":7}}}
    order = [tag, "chats"]
    def replace(key, value, expected, invalid=None, error_word=None, scope="Account"):
        alice.edit_setting(key, scope, value, expected, ("Device", "Account"), invalid, error_word)
    def saved():
        return account_data(server, alice.session()["session"], event)
    alice.edit_setting("RoomList.showSections", "Device", True, "true")
    alice.button_bounds("Collapse Grove")
    before = saved()
    replace(data_key, data, data, {tag:{"tag":"other", "name":"Beech"}}, "matching")
    assert saved() == {**before, data_key:data}
    assert "Collapse Elm" not in controls()
    replace(order_key, order, order, [tag, tag], "duplicate")
    alice.button_bounds("Collapse Elm")
    laptop.button_bounds("Collapse Elm")
    assert "Collapse Grove" not in controls()
    assert saved() == {**before, data_key:data, order_key:order}
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.button_bounds("Collapse Elm")
    alice.see("SectionDraft", left=440)
    print("PASS: mismatched and duplicate tags were rejected. A new definition appeared on both devices only after the account order included it. Restart kept Elm and the draft.", flush=True)
    local_data = {tag:{"name":"Birch", "tag":tag}}
    synced = saved()
    replace(data_key, local_data, local_data, scope="Device")
    alice.button_bounds("Collapse Birch")
    replace(order_key, ["chats", tag], ["chats", tag], ["m.favourite"], "custom", scope="Device")
    def above(first, second):
        return alice.button_bounds("Collapse " + first)[1] < alice.button_bounds("Collapse " + second)[1]
    until("Chats above Birch", lambda: above("Chats", "Birch"))
    alice.press_button("Room Options")
    alice.press_button("Reorder sections")
    alice.press_button("Move Birch up")
    alice.press_button("Done reordering sections")
    until("Birch above Chats", lambda: above("Birch", "Chats"))
    alice.press_button("Edit section Birch")
    alice.button_bounds("Save section name")
    alice.click("Birch", left=70, right=438)
    alice.xdo("key", "ctrl+a", "type", "Ash")
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        alice.press_button("Save section name")
        alice.button_bounds("Collapse Ash")
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0, alice.app.returncode
    alice.start()
    until("offline rename and section order after restart", lambda: above("Ash", "Chats"))
    laptop.button_bounds("Collapse Elm")
    assert saved() == synced
    replace(data_key, None, data, scope="Device")
    alice.button_bounds("Collapse Elm")
    replace(order_key, None, order, scope="Device")
    assert saved() == synced
    print("PASS: local edits moved Birch and renamed it offline without changing Elm on the laptop. Both overrides survived restart and reset independently.", flush=True)
    replace(order_key, None, [])
    until("order reset hid Elm", lambda: "Collapse Elm" not in controls())
    assert saved()[data_key] == data and order_key not in saved()
    replace(order_key, [tag], [tag])
    alice.button_bounds("Collapse Elm")
    replace(data_key, None, {})
    until("data reset hid Elm", lambda: "Collapse Elm" not in controls())
    assert saved()[order_key] == [tag] and data_key not in saved()
    replace(order_key, None, [])
    assert saved() == {k:v for k,v in before.items() if k not in (data_key, order_key)}
    alice.see("SectionDraft", left=440)
    print("PASS: resetting the account order kept the nested definition. Resetting definitions kept the order. Both preserved unrelated account data.", flush=True)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    (alice.config / "config.json").write_text(json.dumps({"setting_defaults":{
        data_key:local_data, order_key:order, key:{"room_list_section":True}}}))
    alice.start()
    alice.button_bounds("Collapse Birch")
    replace(data_key, data, data)
    alice.button_bounds("Collapse Elm")
    replace(order_key, [], [])
    assert "Collapse Elm" not in controls()
    replace(order_key, None, order)
    alice.button_bounds("Collapse Elm")
    replace(data_key, None, local_data)
    alice.button_bounds("Collapse Birch")
    alice.see("SectionDraft", left=440)
    print("PASS: account replacements hid the deployment section. Resetting the order and data separately restored its position and name.", flush=True)

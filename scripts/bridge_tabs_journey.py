"""Compare the Bridges tab in Workshop DM on both desktops."""
import json
import os
import shutil
from pathlib import Path
from urllib.parse import quote

from devtools_journey import matrix
from poll_journey import focused
from room_tabs_journey import CHATRIX_SIZES, ROOM, SPACE, rectangles


TABS = ROOM.copy()
TABS.insert(TABS.index("Polls"), "Bridges")
LONG = "Garden " + "Rosemary" * 10 + " Orchard"
HELP = "https://matrix.org/bridges/"
CHANNEL = "https://irc.example.org/join?room=%23atrium"
ORCHARD = "https://irc.example.org/join?room=%23orchard"
WORKSPACE = "http://grove.example.org/about#network"
ALICE, BOB = "@alice:chatrix.test", "@bob:chatrix.test"


def populate(server, session, dm):
    avatar = matrix(server, session, "rooms/" + quote(os.environ["CHATRIX_TEST_ROOM"], safe="") + "/state/m.room.avatar")
    state = "rooms/" + quote(dm, safe="") + "/state/uk.half-shot.bridge/"
    matrix(server, session, state + "a", {
        "protocol": {"id": "IRC", "avatar_url": avatar["url"]}, "creator": BOB,
        "channel": {"id": "Atrium", "external_url": CHANNEL},
        "network": {"id": "Grove", "external_url": WORKSPACE},
    })
    matrix(server, session, state + "b", {
        "protocol": {"id": "Restricted"}, "bridgebot": BOB,
        "channel": {"id": "Maple", "external_url": "file:///tmp/maple"},
        "network": {"id": "Pine", "external_url": "javascript:void(0)"},
    })
    matrix(server, session, state + "c", {
        "protocol": {"id": "Archive " + LONG}, "bridgebot": BOB, "creator": ALICE,
        "channel": {"id": "orchard", "displayname": LONG, "external_url": ORCHARD},
    })


def element(page, server, session, shot):
    from playwright.sync_api import expect

    version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
    assert version.lstrip("v") == "1.12.25", version
    dm = page.evaluate("mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Workshop DM').roomId")
    page.evaluate("id => location.hash = '/room/' + id", dm)
    page.get_by_role("button", name="Open room settings").click()
    dialog = page.locator(".mx_RoomSettingsDialog")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    expect(tabs).to_have_text(TABS)
    tab = tabs.nth(TABS.index("Bridges"))
    panel = dialog.locator(".mx_TabbedView_tabPanelContent")
    tiles = panel.locator(".mx_RoomSettingsDialog_BridgeList_listItem")
    for populated in (False, True):
        if populated:
            populate(server, session, dm)
            page.wait_for_function("""id => mxMatrixClientPeg.get().getRoom(id).currentState
                .getStateEvents("uk.half-shot.bridge").length === 3""", arg=dm)
        for width, x, y, *_ in CHATRIX_SIZES:
            page.set_viewport_size({"width": width, "height": 740})
            tabs.first.click()
            page.mouse.move(1, 1)
            expect(tabs.first).to_have_attribute("aria-selected", "true")
            expect(panel.get_by_role("textbox", name="Room Name")).to_be_visible()
            tabs.first.press("End")
            expect(tabs.last).to_be_focused()
            page.keyboard.press("ArrowUp")
            expect(tabs.nth(TABS.index("Polls"))).to_be_focused()
            page.keyboard.press("ArrowUp")
            expect(tab).to_be_focused()
            expect(tabs.first).to_have_attribute("aria-selected", "true")
            page.keyboard.press("Enter")
            expect(tab).to_be_focused()
            expect(tab).to_have_attribute("aria-selected", "true")
            expect(panel.get_by_role("link", name="Learn more.")).to_have_attribute("href", HELP)
            box = tab.bounding_box()
            assert box == dict(x=x, y=y+200, width=220, height=40), box
            if not populated:
                expect(panel).to_contain_text("isn't bridging")
                expect(tiles).to_have_count(0)
                print("Element", version, width, 740, "empty", box, "panel", panel.bounding_box(), flush=True)
                shot(f"empty-{width}")
            else:
                irc = tiles.filter(has_text="Atrium")
                expect(irc.get_by_text("Atrium", exact=True)).to_have_attribute("href", CHANNEL)
                expect(irc.get_by_text("Grove", exact=True)).to_have_attribute("href", WORKSPACE)
                # Element allows file: in its scheme list. Inspect without opening it.
                expect(panel.get_by_text("Maple", exact=True)).to_have_attribute("href", "file:///tmp/maple")
                expect(panel.get_by_text("Pine", exact=True)).to_be_visible()
                expect(panel.get_by_role("link", name="Pine")).to_have_count(0)
                for role, user in (("managed by", ALICE), ("provisioned by", BOB)):
                    pill = irc.get_by_role("listitem").filter(has_text=role).locator("span.mx_UserPill")
                    pill.hover()
                    expect(page.get_by_role("tooltip")).to_contain_text(user)
                    pill.click()
                    expect(tab).to_have_attribute("aria-selected", "true")
                    page.mouse.move(1, 1)
                    expect(page.get_by_role("tooltip")).to_have_count(0)
                print("Element", width, 740, "IRC", irc.bounding_box(), flush=True)
                shot(f"cards-{width}")
                page.set_viewport_size({"width": width, "height": 480})
                long_link = panel.get_by_role("link", name=LONG)
                long_link.scroll_into_view_if_needed()
                expect(long_link).to_be_in_viewport()
                expect(tab).to_be_in_viewport()
                expect(tab).to_have_attribute("aria-selected", "true")
                print("Element", width, 480, "Bridges", tab.bounding_box(), "long link", long_link.bounding_box(), flush=True)
                shot(f"long-{width}")


def run(app, server, until):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    assert app.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    app.login()
    app.press_button("Close")
    workshop = app.selected()
    assert workshop == os.environ["CHATRIX_TEST_ROOM"]
    app.type_message("WorkshopDraft")
    session = app.session()["session"]
    rooms = {matrix(server, session, "rooms/" + quote(rid, safe="") + "/state/m.room.name")["name"]: rid
             for rid in matrix(server, session, "joined_rooms")["joined_rooms"]}
    dm, lab = rooms["Workshop DM"], rooms["Lab"]
    assert dm != workshop

    def key(stroke, target):
        app.xdo("key", stroke)
        focused(app, until, target)

    def click(name, button=1):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", button)

    def tabs(active):
        boxes = rectangles(x, y, TABS, 40 if width < 640 else 220)
        expected = [[name, name == active, *box] for name, box in zip(TABS, boxes)]
        until(f"{active} selected at {width}", lambda: json.loads(app.accessible_controls("--tabs")) == expected, 6)
        assert app.selected() == workshop
        return boxes[TABS.index(active)]

    def visible(name, height=740, window_width=None):
        _, _, top, x, size = next(s for s in CHATRIX_SIZES if s[0] == (window_width or width))

        def inside():
            box = app.button_bounds(name)
            return box[0::2] == [x, size] and top <= box[1] < box[1]+box[3] <= height-32 and box

        return until(f"{name} in the panel", inside, 6)

    def page_down():
        key("Tab", "Back to General")
        app.xdo("key", "Next")
        until("Page Down scrolled the cards", lambda: app.button_bounds("Back to General")[1] < y)

    def pair(name):
        app.xdo("mousemove", "--window", app.window, 1, 1)
        image = f"{name}-{width}.png"
        app.run("import", "-window", app.window, output / ("chatrix-" + image))
        app.run("convert", output / ("element-" + image), output / ("chatrix-" + image),
                "+append", output / ("pair-" + image))

    def reflow(row, link):
        target = "Channel: " + LONG
        opened = Path(app.env["CHATRIX_OPENED_URL"])

        def painted(w, h, stage):
            box = visible(target, h, w)
            x, _, size, _ = box
            focused(app, until, target)
            # AT-SPI also reports clipped buttons. Check the focus fill at both edges.
            for edge in (box[1]+2, box[1]+box[3]-3):
                assert app.color_area((38, 40, 45), f"{size}x1+{x}+{edge}") > size-20, box
            app.run("import", "-window", app.window, output / f"reflow-{stage}.png")
            print("Chatrix", w, h, stage, "painted Orchard", box, flush=True)
            return box

        first = matrix(server, session, state + "a")
        first["channel"]["displayname"] = "Atrium " + LONG * 3
        matrix(server, session, state + "a", first)
        grown = app.button_bounds("Channel: " + first["channel"]["displayname"])
        assert grown[3] > row[3], grown
        print("Chatrix Atrium height", row[3], "to", grown[3], flush=True)
        assert painted(1120, 480, "wrap") == link
        second = matrix(server, session, state + "b")
        before = app.button_bounds("Creator: " + BOB)[1]
        second["protocol"]["avatar_url"] = first["protocol"]["avatar_url"]
        matrix(server, session, state + "b", second)
        until("avatar shifted the preceding card", lambda: app.button_bounds("Creator: " + BOB)[1] < before)
        assert painted(1120, 480, "avatar") == link
        app.xdo("windowsize", "--sync", app.window, 1120, 400)
        painted(1120, 400, "short")
        app.xdo("windowsize", "--sync", app.window, 640, 400)
        assert painted(640, 400, "narrow")[3] > link[3]
        app.xdo("key", "Return")
        until("Enter opened Orchard", lambda: opened.exists() and opened.read_text().splitlines() == [ORCHARD])

        app.xdo("key", "Prior")
        until("Page Up moved Orchard out of view", lambda: app.button_bounds(target)[1] > 368)
        away = app.button_bounds(target)
        name_path = "rooms/" + quote(dm, safe="") + "/state/m.room.name"
        for name in ("Fern", "Workshop DM"):
            matrix(server, session, name_path, {"name": name})
            until("room name synced", lambda: "Room Settings - " + name in json.loads(app.accessible_controls("--text")))
            focused(app, until, target)
            assert app.button_bounds(target) == away
        print("Chatrix Page Up kept Orchard at", away, "across room renames", flush=True)
        # A change in the number of earlier rows must respect Page Up too.
        origin = app.button_bounds("Back to General")
        network = first.pop("network")
        matrix(server, session, state + "a", first)
        until("Grove removed", lambda: "Network: Grove" not in json.loads(app.accessible_controls()))
        focused(app, until, target)
        assert app.button_bounds("Back to General") == origin
        assert 368 < app.button_bounds(target)[1] < away[1]
        first["network"] = network
        matrix(server, session, state + "a", first)
        app.button_bounds("Network: Grove")
        assert app.button_bounds(target) == away
        key("shift+Tab", "Manager: " + BOB)
        key("Tab", target)
        painted(640, 400, "tab")
        app.xdo("windowsize", "--sync", app.window, 1120, 480)
        painted(1120, 480, "wide")
        # Resize again without waiting for the link to settle at each step.
        for w, h in ((960, 460), (800, 440), (720, 420), (640, 400)):
            app.xdo("windowsize", "--sync", app.window, w, h)
        painted(640, 400, "continuous")
        last = matrix(server, session, state + "c")
        last["channel"]["external_url"] = CHANNEL
        matrix(server, session, state + "c", last)
        focused(app, until, "Back to General")
        app.xdo("windowsize", "--sync", app.window, 1120, 480)
        tabs("Bridges")
        assert app.button_bounds("Back to General")[:2] == [left, y]
        key("Return", "Back to settings")
        tabs("General")
        assert opened.read_text().splitlines() == [ORCHARD]
        print("PASS: Enter opened only", ORCHARD, "and returned to General after retargeting.", flush=True)
        populate(server, session, dm)
        click("Bridges")
        tabs("Bridges")
        app.button_bounds("Channel: Atrium")
        page_down()

    click("Lab", 3)
    app.press_button("Space settings")
    app.button_bounds("Change space picture")
    assert [t[0] for t in json.loads(app.accessible_controls("--tabs"))] == SPACE
    app.press_button("Back to chat")
    # Check rejected targets before requesting the DM. Only a rejected call
    # continues to the next target.
    header = app.config / "mods/bridge-header"
    shutil.copytree(app.config / "shipped/mods/header", header)
    script = header / "main.js"
    direct = f'''{{
      for (const id of ["!absent:chatrix.test", "{lab}"]) {{
        try {{ return openRoomSettings(id, "bridges"); }} catch (_) {{}}
      }}
      openRoomSettings("{dm}", "bridges");
    }}'''
    script.write_text(script.read_text().replace('t("Open room settings")', '"DM bridges"')
                      .replace("openRoomSettings(room.id)", direct))
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"header"', '"mod":"bridge-header"'))
    app.xdo("windowsize", "--sync", app.window, 1120, 360)
    app.press_button("DM bridges")
    focused(app, until, "Back to General")
    key("shift+Tab", "Bridges")
    rect = app.button_bounds("Bridges")
    assert 140 <= rect[1] and rect[1]+rect[3] <= 328, rect
    print("Chatrix direct entry at 1120 × 360", rect, flush=True)
    key("Tab", "Back to General")
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.button_bounds("Channel: Atrium")
    assert "Room Settings - Workshop DM" in json.loads(app.accessible_controls("--text"))
    key("Return", "Back to settings")
    app.click("Name", 28)
    app.check_focused_text("Workshop DM")
    app.xdo("type", "Linden")
    app.button_bounds("Save changes")
    state = "rooms/" + quote(dm, safe="") + "/state/uk.half-shot.bridge/"
    for k in "abc":
        matrix(server, session, state + k, {})
    for populated in (False, True):
        if populated:
            populate(server, session, dm)
        for width, x, y, left, usable in CHATRIX_SIZES:
            app.xdo("windowsize", "--sync", app.window, width, 740)
            tabs("General")
            app.focus_button("General")
            key("End", "Advanced")
            key("Up", "Polls")
            key("Up", "Bridges")
            tabs("General")
            key("Return", "Bridges")
            tab = tabs("Bridges")
            help_box = visible("About Matrix bridges")
            key("Tab", "Back to General")
            key("shift+Tab", "Bridges")
            if not populated:
                until("empty panel", lambda: "No bridges advertise" in app.accessible_controls("--status"))
                print("Chatrix", width, 740, "empty", tab, "help", help_box, flush=True)
                pair("empty")
                key("Tab", "Back to General")
                key("Return", "Back to settings")
                continue
            row = visible("Channel: Atrium")
            for name in ("Network: Grove", "Manager: " + ALICE, "Creator: " + BOB):
                visible(name)
            assert {"Network: Pine", "Channel: Maple"}.isdisjoint(json.loads(app.accessible_controls()))
            print("Chatrix", width, 740, "Atrium", row, flush=True)
            pair("cards")
            app.xdo("windowsize", "--sync", app.window, width, 480)
            tabs("Bridges")
            if width == 1120:
                # Return straight from General with exactly the same panel size.
                click("General")
                tabs("General")
                click("Bridges")
                tabs("Bridges")
                app.button_bounds("Channel: Atrium")
            page_down()
            app.xdo("key", "Prior")
            until("Page Up restored the top", lambda: app.button_bounds("Back to General")[1] == y)
            for name in ("Back to chat", "About Matrix bridges", "Channel: Atrium", "Network: Grove",
                         "Manager: " + ALICE, "Creator: " + BOB, "Manager: " + BOB, "Channel: " + LONG):
                key("Tab", name)
            link = visible("Channel: " + LONG, 480)
            assert link[3] > row[3] and tabs("Bridges") == tab
            print("Chatrix", width, 480, "Bridges", tab, "long link", link, flush=True)
            pair("long")
            if width == 1120:
                reflow(row, link)
            app.xdo("mousemove", "--window", app.window, left+80, 380, "click", "--repeat", 15, 4)
            until("wheel restored the top", lambda: app.button_bounds("Back to General")[1] == y)
            app.xdo("click", "--repeat", 5, 5)
            until("leaving Bridges scrolled down", lambda: app.button_bounds("Back to General")[1] < y)
            click("Notifications")
            tabs("Notifications")
            assert app.button_bounds("Back to General")[1] == y
            app.button_bounds("Notification sound")
            click("Bridges")
            tabs("Bridges")
            assert app.button_bounds("Back to General")[1] == y
            click("General")
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.click("Name", 28)
    app.check_focused_text("Linden")
    app.focus_button("Bridges")
    key("space", "Bridges")
    app.xdo("key", "Escape")
    app.see("WorkshopDraft", left=440)
    for role, user in (("Creator", BOB), ("Manager", ALICE)):
        app.press_button("DM bridges")
        app.press_button(role + ": " + user)
        app.press_button("Copy Matrix ID")
        app.button_bounds("Matrix ID copied")
        assert app.run("xclip", "-selection", "clipboard", "-o").stdout == user
        app.press_button("Close profile")
        assert app.selected() == workshop
    app.see("WorkshopDraft", left=440)
    print("PASS: direct DM Bridges rejected a space and missing room. Manager and Creator opened the expected profiles. "
          "Tab changes kept Linden and Escape restored WorkshopDraft.", flush=True)

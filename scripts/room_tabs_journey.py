"""Compare the room and space settings tab lists in the two desktop clients."""
import json
import os
import shutil
from pathlib import Path
from urllib.parse import quote

from conditional_tabs_journey import HIDDEN
from devtools_journey import matrix


GENERAL, SECURITY, ROLES = "General", "Security & Privacy", "Roles & Permissions"
ROOM = [GENERAL, "Voice & Video", SECURITY, ROLES, "Notifications", "Polls", "Advanced"]
SPACE = [GENERAL, SECURITY, ROLES, "Advanced"]
# Viewport, tab list origin, panel origin, usable Chatrix panel width.
SIZES = [(1120, 62, 140, 342, 638), (640, 44, 135, 324, 258)]


def rectangles(x, y, names, size=220):
    return [[x, y + 40*i, size, 40] for i in range(len(names))]


def element(page, shot):
    from playwright.sync_api import expect

    for kind, names in (("room", ROOM), ("space", SPACE)):
        if kind == "room":
            page.get_by_role("button", name="Open room settings").click()
        else:
            page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
            page.get_by_role("menuitem", name="Settings", exact=True).click()
        dialog = page.locator(f".mx_{kind.title()}SettingsDialog")
        tabs = dialog.get_by_role("tablist").get_by_role("tab")
        expect(tabs).to_have_text(names)
        first, security = tabs.first, tabs.nth(names.index(SECURITY))
        for width, x, y, left, _ in SIZES:
            page.set_viewport_size({"width": width, "height": 740})
            expect(first).to_have_attribute("aria-selected", "true")
            page.mouse.move(1, 1)
            shot(f"{kind}-general-{width}")
            boxes = [row.bounding_box() for row in tabs.all()]
            panel = dialog.locator(".mx_TabbedView_tabPanelContent")
            print("Element", kind, width, boxes, panel.bounding_box(), flush=True)
            assert [[b[k] for k in ("x", "y", "width", "height")] for b in boxes] == rectangles(x, y, names), boxes
            assert panel.bounding_box() == {"x": left, "y": y, "width": 748 if width == 1120 else 304, "height": 558}
            first.focus()
            page.keyboard.press("End")
            expect(tabs.last).to_be_focused()
            page.keyboard.press("ArrowDown")
            expect(first).to_be_focused()
            for _ in range(names.index(SECURITY)):
                page.keyboard.press("ArrowDown")
            expect(security).to_be_focused()
            expect(first).to_have_attribute("aria-selected", "true")
            page.keyboard.press("Enter")
            expect(security).to_have_attribute("aria-selected", "true")
            expect(dialog.get_by_text("Anyone", exact=True)).to_be_visible()
            expect(security).to_be_focused()
            shot(f"{kind}-security-{width}")
            assert [row.bounding_box() for row in tabs.all()] == boxes
            assert panel.bounding_box()["x"] == left
            page.keyboard.press("Home")
            expect(first).to_be_focused()
            expect(security).to_have_attribute("aria-selected", "true")
            page.keyboard.press("Space")
            expect(first).to_have_attribute("aria-selected", "true")
            expect(first if kind == "room" else dialog.get_by_role("textbox", name="Name", exact=True)).to_be_focused()
            security.click()
            expect(security).to_have_attribute("aria-selected", "true")
            first.click()
            expect(first).to_have_attribute("aria-selected", "true")
        # At 640 the focused tab's tooltip consumes Escape before the dialog.
        page.mouse.move(1, 1)
        dialog.focus()
        expect(page.get_by_role("tooltip")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        page.set_viewport_size({"width": 1120, "height": 740})


def run(app, room, until):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])

    def key(key, focus):
        app.xdo("key", key)
        until(f"{key} focused {focus}", lambda: focus in json.loads(app.accessible_controls("--focused")), 5)

    def click(label, button=1):
        x, y, w, h = app.button_bounds(label)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", button)

    def check(active):
        rects = rectangles(x, y, names, 40 if width < 640 else 220)
        expected = [[name, name == active, *rect] for name, rect in zip(names, rects)]
        try:
            until(f"{kind} {active} at {width}", lambda: json.loads(app.accessible_controls("--tabs")) == expected, 6)
        except AssertionError:
            shot("failure")
            print("Actual tabs:", app.accessible_controls("--tabs"), flush=True)
            raise
        return expected

    def shot(page):
        app.xdo("mousemove", "--window", app.window, 1, 1)
        app.run("import", "-window", app.window, str(output / f"chatrix-{kind}-{page}-{width}.png"))

    app.login()
    app.press_button("Close")
    app.type_message("WorkshopDraft")
    selection = app.data / app.session()["store"] / "selection.json"
    original = json.loads(selection.read_text())["space"]
    server = os.environ["CHATRIX_TEST_SERVER"]
    session = app.session()["session"]
    lab, = [rid for rid in matrix(server, session, "joined_rooms")["joined_rooms"]
            if matrix(server, session, "rooms/" + quote(rid, safe="") + "/state/m.room.create").get("type") == "m.space"]
    levels = matrix(server, session, "rooms/" + quote(room, safe="") + "/state/m.room.power_levels")
    events = levels["events"]
    calls = events.get("org.matrix.msc3401.call.member") == events.get("m.room.message", levels.get("users_default", 0))
    for kind, names, target in (("room", ROOM, room), ("space", SPACE, lab)):
        if kind == "room":
            app.press_button("Open room settings")
            app.button_bounds("Room addresses")
        else:
            click("Lab", 3)
            app.press_button("Space settings")
            app.button_bounds("Change space picture")
            app.check_focused_text("Lab")
            app.xdo("type", "Linden")
            app.button_bounds("Save changes")
        # Chatrix switches to icons below the narrowest Element comparison.
        for width, x, y, left, usable in [*SIZES, (600, 44, 135, 116, 426)]:
            app.xdo("windowsize", "--sync", app.window, width, 740)
            tabs = check(GENERAL)
            # The ID spans the form. Choose picture shares a row with the avatar.
            content = json.loads(app.accessible_controls("--paragraph-bounds", target))
            picture = app.button_bounds("Choose picture")
            print("Chatrix", kind, width, tabs, "content", content, "picture", picture, flush=True)
            assert content[0::2] == [left, usable], content
            assert picture[0] == left + 72 + 12 and 0 < picture[2] <= left + usable - picture[0], picture
            shot("general")
            app.focus_button("Back to settings")
            key("shift+Tab", GENERAL)
            for stroke, label in [("End", "Advanced"), ("Down", GENERAL), ("Up", "Advanced"), ("Home", GENERAL)]:
                key(stroke, label)
            for name in names[1:names.index(SECURITY)+1]:
                key("Down", name)
            check(GENERAL)
            key("Return", SECURITY)
            check(SECURITY)
            assert app.button_bounds("Anyone can join")[0::2] == [left, usable]
            if kind == "room":
                app.button_bounds("Learn about history sharing")
            else:
                app.checkbox_bounds("Preview space")
            shot("security")
            key("Tab", "Back to General")
            key("shift+Tab", SECURITY)
            key("Home", GENERAL)
            if kind == "room":
                key("space", GENERAL)
            else:
                app.xdo("key", "space")
                app.check_focused_text("Linden")
            check(GENERAL)
            if kind == "room":
                # With the picture actions on one row, shorten the window to force overflow.
                app.xdo("windowsize", "--sync", app.window, width, 560)
                top = app.button_bounds("Room addresses")[1]
                app.xdo("mousemove", "--window", app.window, left+100, 430, "click", "--repeat", 14, 5)
                until("General scrolled", lambda: app.button_bounds("Room addresses")[1] < top)
                _, leave_y, _, leave_h = app.button_bounds("Leave room")
                assert y <= leave_y and leave_y + leave_h <= 560 - 32
                check(GENERAL)
            click(SECURITY)
            check(SECURITY)
            click(GENERAL)
            check(GENERAL)
            if kind == "room":
                assert app.button_bounds("Room addresses")[1] == top
                app.xdo("windowsize", "--sync", app.window, width, 740)
            else:
                app.button_bounds("Save changes")
        for name, action in [(ROLES, "Permission levels"), ("Advanced", "Copy ID"),
                             ("Voice & Video", "Element Call: " + ("enabled" if calls else "disabled")),
                             ("Notifications", "Notification sound"), ("Polls", "Past polls")]:
            if name in names:
                click(SECURITY)
                check(SECURITY)
                click(name)
                app.button_bounds(action)
                app.press_button("Back to General")
                check(GENERAL)
        app.xdo("windowsize", "--sync", app.window, 1120, 740)
        width, x, y, left, usable = SIZES[0]
        check(GENERAL)
        if kind == "space":
            app.click("Name", 28)
            app.check_focused_text("Linden")
            app.press_button("Cancel")
            app.click("Name", 28)
            app.check_focused_text("Lab")
        app.focus_button(SECURITY)
        app.xdo("key", "Escape")
        app.button_bounds("Send message")
        assert app.selected() == room and json.loads(selection.read_text())["space"] == original
        app.see("WorkshopDraft", left=440)
        print(f"PASS: {kind} tabs, focus and activation at 1120, 640 and 600. Back restored General. Escape kept the workshop draft.", flush=True)

    # A personal header can open another room's settings without switching chats.
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Workshop DM")
    app.press_button("Open Workshop DM")
    app.button_bounds("Room info: Workshop DM")
    app.type_message("IrisDraft")
    dm = app.selected()
    app.xdo("key", "alt+Left")
    app.see("WorkshopDraft", left=440)
    header = app.config / "mods/personal-header"
    shutil.copytree(app.config / "shipped/mods/header", header)
    script = header / "main.js"
    script.write_text(script.read_text().replace('t("Open room settings")', '"DM security"')
                      .replace("openRoomSettings(room.id)", f'openRoomSettings("{dm}", "security")'))
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"header"', '"mod":"personal-header"'))
    app.press_button("DM security")
    kind, names = "room", ROOM
    check(SECURITY)
    app.button_bounds("Enable encryption")
    key("shift+Tab", SECURITY)
    key("Tab", "Back to General")
    key("Return", "Back to settings")
    check(GENERAL)
    app.press_button("Advanced")
    app.press_button("Copy ID")
    assert dm != room
    until("copied the DM's ID", lambda: app.run("xclip", "-selection", "clipboard", "-o").stdout == dm)
    app.press_button("Back to General")
    app.press_button("Back to settings")
    app.button_bounds("My profile")
    account_tabs = json.loads(app.accessible_controls("--tabs"))
    assert [n for n, active, *_ in account_tabs if active] == ["Account"]
    assert "Labs" in [n for n, *_ in account_tabs]
    app.press_button("Back to chat")
    app.see("WorkshopDraft", left=440)
    assert app.selected() == room
    app.xdo("key", "alt+Right")
    app.see("IrisDraft", left=440)
    assert app.selected() == dm and '"personal-header"' in layout.read_text()
    print("PASS: direct Security & Privacy from a personal header used the DM's encryption state and ID. Both drafts survived.", flush=True)

    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    (app.config / "config.json").write_text(json.dumps({
        "features": {**HIDDEN["features"], "feature_ask_to_join": True, "feature_bridge_state": "enable"},
        "element_call": {"disable": True}, "setting_defaults": {"UIFeature.advancedSettings": False},
    }))
    app.start()
    app.see("IrisDraft", left=440)
    app.open_settings()
    # A deployment can enable Bridges even when neither beta makes Labs visible.
    account_tabs = json.loads(app.accessible_controls("--tabs"))
    assert [n for n, active, *_ in account_tabs if active] == ["Account"]
    assert "Labs" not in [n for n, *_ in account_tabs]
    app.press_button("Room settings")
    names = [GENERAL, SECURITY, ROLES, "Notifications", "Bridges", "Polls"]
    check(GENERAL)
    app.press_button("Bridges")
    app.button_bounds("About Matrix bridges")
    app.press_button("Back to General")
    app.press_button(SECURITY)
    check(SECURITY)
    session = app.session()["session"]
    rule = "rooms/" + quote(dm, safe="") + "/state/m.room.join_rules"
    saved = matrix(server, session, rule)
    matrix(server, session, rule, {"join_rule": "knock"})
    names.insert(1, "People")
    check(SECURITY)
    app.press_button("People")
    until("People opened the knock list", lambda: "No pending requests" in json.loads(app.accessible_controls("--status")))
    app.press_button("Back to General")
    check(GENERAL)
    app.focus_button("People")
    matrix(server, session, rule, saved)
    names.remove("People")
    check(GENERAL)
    until("focus returned to General", lambda: GENERAL in json.loads(app.accessible_controls("--focused")))
    key("Down", SECURITY)
    key("Return", SECURITY)
    check(SECURITY)
    app.xdo("key", "Escape")
    app.see("IrisDraft", left=440)
    assert app.selected() == dm
    print("PASS: disabling calls and Advanced left Bridges before Polls. Removing focused People restored General.", flush=True)

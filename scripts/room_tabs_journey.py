"""Compare the room and space settings tab lists in the two desktop clients."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote

from conditional_tabs_journey import HIDDEN
from devtools_journey import matrix


GENERAL, SECURITY, ROLES = "General", "Security & Privacy", "Roles & Permissions"
ROOM = [GENERAL, "Voice & Video", SECURITY, ROLES, "Notifications", "Polls", "Advanced"]
SPACE = [GENERAL, SECURITY, ROLES, "Advanced"]
# Viewport, tab list origin, panel origin, usable Chatrix panel width.
SIZES = [(1120, 62, 140, 342, 638), (640, 44, 135, 324, 258)]
CHATRIX_SIZES = [*SIZES, (600, 44, 135, 116, 426)]
SAVED, PREVIEW = "ed4aa3", "10e8f0"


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
        for width, x, y, left, _ in [*SIZES, (600, 44, 135, 324, None)]:
            page.set_viewport_size({"width": width, "height": 740})
            expect(first).to_have_attribute("aria-selected", "true")
            page.mouse.move(1, 1)
            shot(f"{kind}-general-{width}")
            boxes = [row.bounding_box() for row in tabs.all()]
            panel = dialog.locator(".mx_TabbedView_tabPanelContent")
            print("Element", kind, width, boxes, panel.bounding_box(), flush=True)
            assert [[b[k] for k in ("x", "y", "width", "height")] for b in boxes] == rectangles(x, y, names), boxes
            assert panel.bounding_box() == {"x": left, "y": y, "width": 748 if width == 1120 else width - 336, "height": 558}
            first.focus()
            page.keyboard.press("End")
            expect(tabs.last).to_be_focused()
            page.keyboard.press("Enter")
            expect(tabs.last).to_have_attribute("aria-selected", "true")
            expect(tabs.last).to_be_focused()
            identifier = dialog.get_by_text("Internal room ID", exact=True)
            version = dialog.get_by_text("Room version", exact=True)
            expect(identifier).to_be_visible()
            assert [row.bounding_box() for row in tabs.all()] == boxes
            for height, suffix in [(740, ""), (560, "-short")]:
                page.set_viewport_size({"width": width, "height": height})
                version.scroll_into_view_if_needed()
                expect(tabs.last).to_be_in_viewport()
                assert panel.bounding_box()["x"] == left
                print("Element Advanced", kind, width, height, tabs.last.bounding_box(), panel.bounding_box(),
                      identifier.bounding_box(), version.bounding_box(), flush=True)
                shot(f"{kind}-advanced{suffix}-{width}")
            page.set_viewport_size({"width": width, "height": 740})
            page.keyboard.press("ArrowDown")
            expect(first).to_be_focused()
            expect(tabs.last).to_have_attribute("aria-selected", "true")
            first.click()
            first.focus()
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
            roles = tabs.nth(names.index(ROLES))
            page.keyboard.press("ArrowDown")
            expect(roles).to_be_focused()
            expect(security).to_have_attribute("aria-selected", "true")
            page.keyboard.press("Enter")
            expect(roles).to_have_attribute("aria-selected", "true")
            expect(roles).to_be_focused()
            default = dialog.get_by_role("combobox", name="Default role", exact=True)
            expect(default).to_be_visible()
            shot(f"{kind}-roles-{width}")
            default.scroll_into_view_if_needed()
            shot(f"{kind}-permissions-{width}")
            assert [row.bounding_box() for row in tabs.all()] == boxes
            assert panel.bounding_box()["x"] == left
            page.set_viewport_size({"width": width, "height": 560})
            default.scroll_into_view_if_needed()
            expect(roles).to_be_in_viewport()
            expect(roles).to_have_attribute("aria-selected", "true")
            shot(f"{kind}-permissions-short-{width}")
            print("Element short", kind, width, roles.bounding_box(), panel.bounding_box(), flush=True)
            page.set_viewport_size({"width": width, "height": 740})
            page.keyboard.press("Home")
            expect(first).to_be_focused()
            expect(roles).to_have_attribute("aria-selected", "true")
            page.keyboard.press("Space")
            expect(first).to_have_attribute("aria-selected", "true")
            expect(first if kind == "room" else dialog.get_by_role("textbox", name="Name", exact=True)).to_be_focused()
            security.click()
            expect(security).to_have_attribute("aria-selected", "true")
            roles.click()
            expect(roles).to_have_attribute("aria-selected", "true")
            first.click()
            expect(first).to_have_attribute("aria-selected", "true")
        # At narrow widths the focused tab's tooltip consumes Escape first.
        page.mouse.move(1, 1)
        dialog.focus()
        expect(page.get_by_role("tooltip")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        page.set_viewport_size({"width": 1120, "height": 740})


def run(app, room, until):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    sample = app.data.parent / "picture.png"
    app.run("convert", "-size", "72x72", "xc:#" + PREVIEW, sample)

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
        path = output / f"chatrix-{kind}-{page}-{width}.png"
        app.run("import", "-window", app.window, path)
        return path

    def pair(page):
        image = shot(page)
        reference = output / f"element-{kind}-{page}-{width}.png"
        app.run("convert", reference, image, "+append", output / f"pair-{kind}-{page}-{width}.png")

    def painted_bounds(page, color):
        # Include the partially blended edge of the scaled Synapse swatch.
        bounds = app.run("convert", shot(page), "-alpha", "off", "-fuzz", "10%", "-fill", "black",
                         "+opaque", "#" + color, "-trim", "-format", "%X %Y %w %h", "info:")
        box = list(map(int, bounds.stdout.split()))
        return box if box[2] > 1 else None

    def visible(box, height=740):
        bx, by, bw, bh = box
        assert left <= bx and 0 < bw <= left + usable - bx, box
        assert y <= by and 0 < bh <= height - 32 - by, box

    def advanced():
        app.focus_button(GENERAL)
        key("End", "Advanced")
        check(GENERAL)
        key("Return", "Advanced")
        check("Advanced")
        visible(app.button_bounds("Copy ID"))
        identifier = json.loads(app.accessible_controls("--paragraph-bounds", "Internal ID: " + target))
        assert identifier[0::2] == [left, usable], identifier
        visible(identifier)
        pair("advanced")
        key("Tab", "Back to General")
        key("shift+Tab", "Advanced")
        key("Tab", "Back to General")
        key("Tab", "Back to chat")
        key("Tab", "Refresh information")
        app.xdo("key", "Return")
        app.button_bounds("Copy ID")
        app.xdo("windowsize", "--sync", app.window, width, 560)
        check("Advanced")
        app.focus_button("Refresh information")
        key("Tab", "Copy ID")
        visible(app.button_bounds("Copy ID"), 560)
        print("Chatrix Advanced", kind, width, identifier, app.button_bounds("Copy ID"), flush=True)
        pair("advanced-short")
        app.xdo("key", "space")
        until("copied settings target", lambda: app.run("xclip", "-selection", "clipboard", "-o").stdout == target)
        click(SECURITY)
        check(SECURITY)
        click("Advanced")
        check("Advanced")
        key("Tab", "Back to General")
        key("Return", "Back to settings")
        check(GENERAL)
        app.xdo("windowsize", "--sync", app.window, width, 740)

    def roles():
        app.xdo("windowsize", "--sync", app.window, width, 740)
        key("Down", ROLES)
        check(SECURITY)
        key("Return", ROLES)
        check(ROLES)
        for label in ("Back to General", "Back to chat", "Permission levels", "Banned users",
                      "Add privileged members", "Refresh", "Show muted members"):
            visible(app.button_bounds(label))
        if kind == "room":
            member = app.button_bounds("bob · @bob:chatrix.test · Member 0")
            visible(member)
            assert member[2] == usable and (member[3] > 40) == (width == 640), member
        pair("roles")
        key("Tab", "Back to General")
        key("shift+Tab", ROLES)
        key("Tab", "Back to General")
        key("Tab", "Back to chat")
        key("Tab", "Permission levels")
        app.xdo("key", "space")
        visible(app.button_bounds("Member roles"))
        check(ROLES)
        click("Member roles")
        visible(app.button_bounds("Permission levels"))
        click("Permission levels")
        check(ROLES)
        visible(app.button_bounds("Member roles"))
        change = next(label for label in json.loads(app.accessible_controls()) if label.startswith("Change permissions ·"))
        threshold = app.button_bounds(change)
        assert threshold[2] == usable and (threshold[3] > 40) == (width == 640), threshold
        print(kind, width, change, threshold, flush=True)
        pair("permissions")
        app.xdo("windowsize", "--sync", app.window, width, 560)
        app.focus_button("Back to General")
        app.xdo("key", "Page_Down")
        until("permission list scrolled", lambda: app.button_bounds("Back to General")[1] < y)
        check(ROLES)
        key("Tab", "Back to chat")
        visible(app.button_bounds("Back to chat"), 560)
        key("Tab", "Member roles")
        key("Tab", "Refresh")
        app.xdo("key", "Tab", "Tab")
        first = next(label for label in json.loads(app.accessible_controls()) if label.startswith("Ban users ·"))
        until("first permission focused", lambda: first in json.loads(app.accessible_controls("--focused")))
        visible(app.button_bounds(first), 560)
        app.xdo("mousemove", "--window", app.window, left+100, 430, "click", "--repeat", 20, 5)
        default = "Default role · Member 0"
        visible(app.button_bounds(default), 560)
        check(ROLES)
        pair("permissions-short")
        click(default)
        app.check_focused_text("0")
        assert not json.loads(app.accessible_controls("--tabs"))
        click("Moderator")
        app.button_bounds("Confirm change")
        click("Cancel")
        click("Back to permissions")
        check(ROLES)
        click(SECURITY)
        check(SECURITY)
        click(ROLES)
        check(ROLES)
        visible(app.button_bounds("Permission levels"), 560)
        key("Tab", "Back to General")
        key("Return", "Back to settings")
        check(GENERAL)
        app.xdo("windowsize", "--sync", app.window, width, 740)
        print(f"PASS: {kind} roles and permissions at {width}, scrolled and cancelled Default role at 560 px tall.", flush=True)

    def picture_row(page, color=None):
        if color:
            avatar = until(f"{kind} {page} picture", lambda: painted_bounds(page, color))
        else:
            label = "Room picture placeholder: E" if kind == "room" else "Space picture placeholder: L"
            try:
                avatar = json.loads(until(label, lambda: app.accessible_controls("--image-bounds", label).strip()))
            finally:
                shot(page)
        choose = app.button_bounds("Choose picture")
        remove = app.button_bounds("Remove picture") if color else None
        print("Chatrix", kind, width, page, "avatar", avatar, "choose", choose, "remove", remove, flush=True)
        visible(avatar)
        visible(choose)
        assert avatar[0] == left and avatar[2:] == [72, 72], avatar
        assert choose[0] == left + 72 + 12, choose
        if kind == "space":
            assert app.button_bounds("Change space picture") == avatar
        if remove:
            visible(remove)
            if width == 640:
                assert remove[0] == choose[0] and remove[1] >= choose[1] + choose[3], remove
            else:
                assert remove[1] == choose[1] and remove[0] >= choose[0] + choose[2], remove
            app.focus_button("Choose picture")
            key("Tab", "Remove picture")
        else:
            assert "Remove picture" not in json.loads(app.accessible_controls())

    assert app.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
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
        # Chatrix switches to icons below 640 px.
        for width, x, y, left, usable in CHATRIX_SIZES:
            app.xdo("windowsize", "--sync", app.window, width, 740)
            tabs = check(GENERAL)
            picture_row("general", SAVED if kind == "room" else None)
            # The ID spans the form.
            content = json.loads(app.accessible_controls("--paragraph-bounds", target))
            print("Chatrix", kind, width, tabs, "content", content, flush=True)
            assert content[0::2] == [left, usable], content
            click("Choose picture")
            app.pick_file(sample)
            picture_row("preview", PREVIEW)
            click("Remove picture")
            picture_row("placeholder")
            if kind == "room":
                app.press_button("Cancel")
                app.button_bounds("Remove picture")
            app.focus_button("Back to settings")
            key("shift+Tab", GENERAL)
            for stroke, label in [("End", "Advanced"), ("Down", GENERAL), ("Up", "Advanced"), ("Home", GENERAL)]:
                key(stroke, label)
            for name in names[1:names.index(SECURITY)+1]:
                key("Down", name)
            check(GENERAL)
            key("Return", SECURITY)
            check(SECURITY)
            shot("security")
            assert app.button_bounds("Anyone can join")[0::2] == [left, usable]
            if kind == "room":
                app.button_bounds("Learn about history sharing")
            else:
                app.checkbox_bounds("Preview space")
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
                # Shorten the window to force vertical overflow at every width.
                app.xdo("windowsize", "--sync", app.window, width, 560)
                top = app.button_bounds("Room addresses")[1]
                app.xdo("mousemove", "--window", app.window, left+100, 430, "click", "--repeat", 14, 5)
                until("General scrolled", lambda: app.button_bounds("Room addresses")[1] < top)
                shot("scrolled")
                _, leave_y, _, leave_h = app.button_bounds("Leave room")
                assert y <= leave_y and leave_y + leave_h <= 560 - 32
                check(GENERAL)
            click(SECURITY)
            check(SECURITY)
            try:
                roles()
                advanced()
            except Exception:
                shot("roles-failure")
                print("Focus:", app.accessible_controls("--focused"), app.accessible_controls("--text"), flush=True)
                raise
            click(SECURITY)
            check(SECURITY)
            click(GENERAL)
            check(GENERAL)
            if kind == "room":
                assert app.button_bounds("Room addresses")[1] == top
                app.xdo("windowsize", "--sync", app.window, width, 740)
            else:
                app.button_bounds("Save changes")
        for name, action in [("Advanced", "Copy ID"),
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
            # Lab started with a placeholder. Sync the workshop's saved swatch
            # into the open space dialog and measure the image inside its button.
            avatar = matrix(server, session, "rooms/" + quote(room, safe="") + "/state/m.room.avatar")
            matrix(server, session, "rooms/" + quote(lab, safe="") + "/state/m.room.avatar", avatar)
            for width, x, y, left, usable in reversed(CHATRIX_SIZES):
                app.xdo("windowsize", "--sync", app.window, width, 740)
                check(GENERAL)
                picture_row("saved", SAVED)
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
    key("Down", ROLES)
    key("space", ROLES)
    check(ROLES)
    click("Permission levels")
    app.button_bounds("Member roles")
    assert any(label.startswith("Enable encryption ·") for label in json.loads(app.accessible_controls()))
    click(SECURITY)
    check(SECURITY)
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
    script.write_text(script.read_text().replace("DM security", "DM advanced").replace(
        f'openRoomSettings("{dm}", "security")', f'openRoomSettings("{dm}", "advanced")'))
    app.press_button("DM advanced")
    check("Advanced")
    subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=room.encode(), env=app.env, check=True)
    app.press_button("Copy ID")
    until("direct Advanced copied the DM's ID", lambda: app.run("xclip", "-selection", "clipboard", "-o").stdout == dm)
    app.focus_button("Back to General")
    key("shift+Tab", "Advanced")
    key("Home", GENERAL)
    key("space", GENERAL)
    check(GENERAL)
    click("Advanced")
    check("Advanced")
    app.focus_button("Copy ID")
    app.xdo("key", "Escape")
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
    names = [GENERAL, SECURITY, ROLES, "Notifications", "Bridges", "Polls"]
    app.press_button("DM advanced")
    check(GENERAL)
    app.press_button("Back to chat")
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
    app.focus_button(SECURITY)
    key("Up", "People")
    check(SECURITY)
    key("Return", "People")
    check("People")
    until("People opened the knock list", lambda: "No requests" in json.loads(app.accessible_controls("--status")))
    key("Tab", "Back to General")
    key("shift+Tab", "People")
    key("Down", SECURITY)
    key("space", SECURITY)
    check(SECURITY)
    click("People")
    check("People")
    key("Tab", "Back to General")
    key("Return", "Back to settings")
    check(GENERAL)
    key("shift+Tab", GENERAL)
    key("Down", "People")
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
    print("PASS: People kept the DM tabs beside requests. Enter, Space, clicks and Back restored focus. Removing focused People restored General.", flush=True)

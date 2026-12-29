"""Compare room and account notification tabs in real desktop windows."""
import json
import os
import re
import shutil
from pathlib import Path
from threading import Event
from urllib.parse import quote, unquote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy
from room_tabs_journey import CHATRIX_SIZES, ROOM, rectangles


MASTER = "pushrules/global/override/.m.rule.master"
REJECTION = {"errcode": "M_FORBIDDEN", "error": "Notification write refused"}
EDITORS = ("legacy", "grouped")
TAB_BOUNDS = {1120: [62, 260, 220, 40], 640: [44, 255, 40, 40]}
MODES = ("Default", "All messages", "Mentions & keywords", "Mute")


def element_room(page, shot):
    from playwright.sync_api import expect

    version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
    assert version.lstrip("v") == "1.12.25", version
    room = os.environ["CHATRIX_TEST_ROOM"]
    page.evaluate("id => location.hash = '/room/' + id", room)
    page.get_by_role("button", name="Open room settings").click()
    dialog = page.locator(".mx_RoomSettingsDialog")
    tabs = dialog.get_by_role("tablist").get_by_role("tab")
    expect(tabs).to_have_text(ROOM)
    tab = dialog.get_by_role("tab", name="Notifications", exact=True)
    panel = dialog.locator(".mx_TabbedView_tabPanelContent")
    for width, x, y, *_ in CHATRIX_SIZES:
        page.set_viewport_size({"width": width, "height": 740})
        tabs.first.focus()
        for _ in range(ROOM.index("Notifications")):
            page.keyboard.press("ArrowDown")
        expect(tab).to_be_focused()
        expect(tabs.first).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Enter")
        expect(tab).to_have_attribute("aria-selected", "true")
        expect(tab).to_be_focused()
        expect(dialog.get_by_role("radio")).to_have_count(4)
        expect(dialog.get_by_role("radio").first).to_be_checked()
        for height in (740, 560):
            page.set_viewport_size({"width": width, "height": height})
            page.mouse.move(1, 1)
            shot(f"room-notifications-{width}-{height}")
            box = tab.bounding_box()
            print("Element", version, width, height, "Notifications", box, "panel", panel.bounding_box(), flush=True)
            assert [box["width"], box["height"]] == [220, 40]
            if height == 740 and width >= 640:
                assert [box["x"], box["y"]] == [x, y + 40 * ROOM.index("Notifications")]
            dialog.locator(".mx_NotificationSound_browse").scroll_into_view_if_needed()
            assert tab.bounding_box() == box
        tabs.first.click()
        expect(tabs.first).to_have_attribute("aria-selected", "true")
    # A notify-only rule has no sound tweak and matches none of the presets.
    page.evaluate("id => window.mxMatrixClientPeg.get().addPushRule('global', 'room', id, {actions:['notify']})", room)
    page.wait_for_function("id => window.mxMatrixClientPeg.get().getRoomPushRule('global', id)?.enabled", arg=room)
    tab.click()
    expect(dialog.locator("#roomNotificationSetting-all_messages")).not_to_be_checked()
    expect(dialog.locator("input[name=roomNotificationSetting]:checked")).to_have_count(0)
    shot("room-custom-rule")
    page.evaluate("id => window.mxMatrixClientPeg.get().deletePushRule('global', 'room', id)", room)
    page.mouse.move(1, 1)
    dialog.focus()
    expect(page.get_by_role("tooltip")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    page.set_viewport_size({"width": 1120, "height": 740})


def element(page, shot):
    from playwright.sync_api import expect

    element_room(page, shot)
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    appearance = tabs.filter(has_text="Appearance")
    notifications = tabs.filter(has_text="Notifications")
    master = dialog.get_by_role("switch", name="Enable notifications for this account")
    write = "**/" + MASTER + "/enabled"

    def switch_during(url, action):
        held = []
        page.route(url, lambda route: held.append(route), times=1)
        with page.expect_request(url):
            action()
        expect(notifications).to_have_attribute("aria-selected", "true")
        appearance.press("Space")
        expect(appearance).to_have_attribute("aria-selected", "true")
        with page.expect_response(url) as result:
            held.pop().continue_()
        assert result.value.ok
        expect(appearance).to_have_attribute("aria-selected", "true")
        notifications.click()
        return result.value

    for mode in EDITORS:
        page.evaluate("value => window.mxSettingsStore.setValue('feature_notification_settings2', null, 'device', value)",
                      mode == "grouped")
        for width, bounds in TAB_BOUNDS.items():
            page.set_viewport_size({"width": width, "height": 740})
            appearance.click()
            appearance.press("ArrowDown")
            expect(notifications).to_be_focused()
            expect(appearance).to_have_attribute("aria-selected", "true")
            loaded = switch_during(re.compile(r"/pushrules/?(?:\?.*)?$"), lambda: page.keyboard.press("Enter"))
            expect(notifications).to_have_attribute("aria-selected", "true")
            expect(notifications).to_have_css("width", f"{bounds[2]}px")
            box = notifications.bounding_box()
            assert [box[k] for k in ("x", "y", "width", "height")] == bounds, box
            expect(dialog.locator(".mx_NotificationSettings2")).to_have_count(int(mode == "grouped"))
            if mode == "grouped":
                proceed = dialog.get_by_text("Proceed", exact=True)
                # Synapse 1.166 lacks the legacy mention rules that Element
                # still tries to enable. 1.99 supports the full write path.
                if not any(r["rule_id"] == ".m.rule.contains_display_name" for r in loaded.json()["global"]["override"]):
                    with page.expect_response("**/.m.rule.contains_display_name/enabled") as missing:
                        proceed.click()
                    assert missing.value.status == 404
                    expect(master).to_be_disabled()
                    appearance.click()
                    notifications.click()
                    expect(proceed).to_be_visible()
                    expect(master).to_be_disabled()
                    shot(f"notifications-{mode}-{width}")
                    print(f"PASS: Element grouped at {width}, Proceed got 404 for the display name rule. "
                          "The account switch stayed disabled on reopen.", flush=True)
                    continue
                expect(proceed.or_(master.and_(dialog.locator(":enabled"))).first).to_be_visible()
                if proceed.is_visible():
                    proceed.click()
            expect(master).to_be_enabled()
            expect(master).to_be_checked()
            page.mouse.move(1, 1)
            shot(f"notifications-{mode}-{width}")
            page.route(write, lambda route: route.fulfill(status=403, json=REJECTION), times=1)
            with page.expect_response(write) as refused:
                master.press("Space")
            assert refused.value.status == 403
            if mode == "legacy":
                error = page.get_by_text("Error saving notification preferences", exact=True)
                expect(error).to_be_visible()
                page.keyboard.press("Escape")
                expect(error).to_be_hidden()
            else:
                expect(master).not_to_be_checked()
            appearance.press("Space")
            expect(appearance).to_have_attribute("aria-selected", "true")
            notifications.click()
            expect(master).to_be_checked()
            for enabled in (False, True):
                saved = switch_during(write, lambda: master.press("Space"))
                assert saved.request.post_data_json["enabled"] is not enabled
                expect(master).to_be_enabled()
                expect(master).to_be_checked(checked=enabled)
            print(f"PASS: Element {mode} at {width}, Notifications {notifications.bounding_box()}, "
                  "switched during load and save, reopened after refusal, mute and restore.", flush=True)


def run(app, server, until, cleanup):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    started, release = Event(), Event()
    pending, reject = None, False
    writes = []

    def intercept(path, body):
        if path.endswith(MASTER + "/enabled"):
            writes.append(json.loads(body)["enabled"])
        if pending and unquote(path.rstrip("/")).endswith(pending):
            started.set()
            assert release.wait(30)
            if reject:
                return 403, REJECTION

    def hold(path, refuse=False):
        nonlocal pending, reject
        started.clear()
        release.clear()
        pending, reject = path, refuse

    def finish(control="Sessions"):
        nonlocal pending
        pending = None
        release.set()
        until("finished request", lambda: enabled(control))

    def enabled(name):
        return app.accessible_controls("--can-press", name).strip() == "true"

    def key(combination, name):
        app.xdo("key", combination)
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")), 6)

    def check(active="Notifications"):
        tabs = json.loads(app.accessible_controls("--tabs"))
        assert [name for name, selected, *_ in tabs if selected] == [active], tabs
        assert [(name, bounds) for name, _, *bounds in tabs] == positions, tabs

    def click(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    def reopen():
        click("Appearance")
        app.button_bounds("Light")
        check("Appearance")
        click("Notifications")
        app.button_bounds("Back to settings")
        check()

    def locked(back, action):
        assert started.wait(5)
        until("busy indicator", lambda: "Working…" in json.loads(app.accessible_controls("--status")))
        for name in ("Appearance", back, "Back to chat", action):
            assert app.accessible_controls("--can-press", name).strip() == "false", name
        app.xdo("key", "Return")
        click("Appearance")
        check()

    def refused():
        return any(REJECTION["error"] in s for s in json.loads(app.accessible_controls("--text")))

    def finish_on_sidebar():
        # Sidebar exposes both errors and the busy state to AT-SPI.
        click("Sidebar")
        check("Sidebar")
        assert "Working…" in json.loads(app.accessible_controls("--status"))
        finish()
        check("Sidebar")
        assert not refused()

    def account_writes():
        writes.clear()
        for refuse in (True, False):
            hold(MASTER + "/enabled", refuse)
            key("Tab", "Back to chat")
            key("Tab", on)
            app.xdo("key", "space")
            locked("Back to settings", on)
            finish()
            if refuse:
                until("rejected account write", refused)
                assert enabled(on)
            else:
                app.button_bounds(off)
            assert matrix(server, session, MASTER)["enabled"] is not refuse
            reopen()
            app.button_bounds(on if refuse else off)
            assert not refused()
        app.press_button(off)
        app.button_bounds(on)
        assert writes == [True, True, False] and not matrix(server, session, MASTER)["enabled"], writes
        print(f"PASS: {mode} at {width}, pending saves locked controls and both exits. "
              "Synapse kept delivery after rejection, muted on retry and restored delivery.", flush=True)

    def nested():
        grouped = mode == "grouped"
        for name, control in ([("Default notification level", "Mentions and keywords only"), ("Reset notification rules", "Confirm reset")]
                              if grouped else [("Message rules", "Noisy"), ("Mentions and events", "Off")]):
            app.press_button(name)
            app.button_bounds(control)
            check()
            key("shift+Tab", "Notifications")
            key("Tab", "Back to notifications")
            key("Return", "Back to settings")
            assert app.button_bounds(on)[1] == y
        hold("/pushers", refuse=True)
        app.press_button("Email and push targets")
        assert started.wait(5)
        check()
        finish_on_sidebar()
        click("Notifications")
        app.press_button("Email and push targets")
        app.button_bounds("Back to notifications")
        until("email targets loaded", lambda: enabled("Refresh"))
        app.press_button("Back to notifications")
        keywords = "Activity and mentions" if grouped else "Keywords"
        app.press_button(keywords)
        app.button_bounds("Add keyword")
        check()
        app.click("New", 28)
        app.xdo("type", "Sorrel")
        hold("/content/Sorrel", refuse=True)
        app.press_button("Add keyword")
        locked("Back to notifications", "Add keyword")
        finish()
        until("rejected keyword", refused)
        key("Tab", "Back to notifications")
        app.xdo("mousemove", "--window", app.window, 1, 1)
        app.run("import", "-window", app.window, str(output / f"chatrix-refused-{mode}-{width}.png"))
        reopen()
        app.press_button(keywords)
        assert not refused()
        app.click("New", 28)
        app.xdo("type", "Mint")
        app.press_button("Add keyword")
        app.button_bounds("Remove")
        assert matrix(server, session, "pushrules/global/content/Mint")["pattern"] == "Mint"
        reopen()
        app.press_button(keywords)
        app.press_button("Remove")
        until("removed keyword", lambda: "Remove" not in json.loads(app.accessible_controls()))
        app.press_button("Back to notifications")
        print(f"PASS: {mode} at {width}, nested pages retained tabs, late target error stayed off Sidebar. "
              "Switching tabs cleared the rejected keyword. Mint survived reopen.", flush=True)

    def room_link():
        def override():
            return next((r for r in matrix(server, session, "pushrules/")["global"]["room"]
                         if r["rule_id"] == app.selected()), None)

        key("Return", "Account")
        app.press_button("Room settings")
        app.button_bounds("Roles & Permissions")
        app.press_button("Notifications")
        until("room notifications loaded", lambda: enabled("Account notification settings"))
        room_tabs = json.loads(app.accessible_controls("--tabs"))
        assert [n for n, active, *_ in room_tabs if active] == ["Notifications"], room_tabs
        if not override():
            app.press_button("Mentions & keywords")
        rule = until("room override", override)
        assert not rule["actions"]
        app.press_button("Account notification settings")
        app.button_bounds(on)
        check()
        key("shift+Tab", "Notifications")
        key("Tab", "Back to room notifications")
        key("Return", "Account notification settings")
        assert json.loads(app.accessible_controls("--tabs")) == room_tabs
        assert json.loads(app.accessible_controls("--pressed", "Mentions & keywords"))
        key("Return", "Back to room notifications")
        app.button_bounds(on)
        reopen()
        app.button_bounds(on)
        assert override() == rule
        print(f"PASS: {mode} at {width}, the room link returned focus and kept the mentions rule. "
              "Changing tabs cleared the room return link.", flush=True)

    def selection(label):
        until(label, lambda: "Current setting: " + label in json.loads(app.accessible_controls("--status")))
        pressed = json.loads(app.accessible_controls("--switches"))
        assert [name for name in MODES if pressed[name]["pressed"]] == ([label] if label in MODES else []), pressed

    def room_navigation():
        app.press_button("Open room settings")
        app.button_bounds("Room addresses")
        app.click("Name", 28)
        app.xdo("key", "ctrl+a")
        app.xdo("type", "Linden")
        app.button_bounds("Save changes")
        for width, x, y, left, usable in CHATRIX_SIZES:
            def tabs(active):
                boxes = rectangles(x, y, ROOM, 40 if width < 640 else 220)
                expected = [[name, name == active, *box] for name, box in zip(ROOM, boxes)]
                until(f"room {active} at {width}", lambda: json.loads(app.accessible_controls("--tabs")) == expected, 6)
                return boxes[ROOM.index(active)]

            app.xdo("windowsize", "--sync", app.window, width, 740)
            tabs("General")
            app.focus_button("General")
            for name in ROOM[1:ROOM.index("Notifications")+1]:
                key("Down", name)
            tabs("General")
            key("Return", "Notifications")
            box = tabs("Notifications")
            selection("Default")
            key("Tab", "Back to General")
            key("shift+Tab", "Notifications")
            top = app.button_bounds("Back to General")[1]
            assert top == y
            for name in (*MODES, "Account notification settings", "Notification sound", "Refresh"):
                rect = app.button_bounds(name)
                assert rect[0::2] == [left, usable] and y <= rect[1] <= 740 - 32 - rect[3], (name, rect)
            for height in (740, 560, 480):
                app.xdo("windowsize", "--sync", app.window, width, height)
                if height < 740:
                    app.xdo("mousemove", "--window", app.window, left + 80, 400, "click", "--repeat", 10, 5)
                if height == 480:
                    until("scrolled room rules", lambda: app.button_bounds("Back to General")[1] < top)
                tabs("Notifications")
                refresh = app.button_bounds("Refresh")
                assert refresh[1] + refresh[3] <= height - 32, refresh
                app.xdo("mousemove", "--window", app.window, 1, 1)
                app.run("import", "-window", app.window, str(output / f"chatrix-room-notifications-{width}-{height}.png"))
                print("Chatrix", width, height, "Notifications", box, "Refresh", refresh, flush=True)
            click("General")
            tabs("General")
            click("Notifications")
            tabs("Notifications")
            selection("Default")
            assert app.button_bounds("Back to General")[1] == top
            app.focus_button("Notifications")
            for name in ("Back to General", "Back to chat", *MODES, "Account notification settings", "Notification sound", "Refresh"):
                key("Tab", name)
                _, by, _, bh = app.button_bounds(name)
                assert y <= by <= 480 - 32 - bh, (name, by, bh)
            key("shift+Tab", "Notification sound")
            key("Return", "Back to notifications")
            app.button_bounds("Browse audio files")
            tabs("Notifications")
            key("Return", "Notification sound")
            app.focus_button("Notifications")
            key("Home", "General")
            key("space", "General")
            tabs("General")
        app.xdo("windowsize", "--sync", app.window, 1120, 740)
        click("Notifications")
        selection("Default")
        room = app.selected()
        path = "pushrules/global/room/" + quote(room, safe="")
        hold("/pushrules", refuse=True)
        app.press_button("Refresh")
        assert started.wait(5)
        click("General")
        app.button_bounds("Back to settings")
        click("Notifications")
        app.button_bounds("Back to General")
        finish("Refresh")
        selection("Default")
        assert not refused()
        hold("/pushrules", refuse=True)
        app.press_button("Refresh")
        assert started.wait(5)
        matrix(server, session, path, {"actions": ["notify"]})
        selection("Custom rule")
        finish("Refresh")
        assert not refused()
        click("General")
        app.button_bounds("Back to settings")
        click("Notifications")
        selection("Custom rule")
        app.press_button("Refresh")
        until("manual refresh", lambda: enabled("Refresh"))
        selection("Custom rule")
        # A failed All messages request must not let a second activation
        # replace a sound tweak that arrived from another device.
        hold("/room/" + room, refuse=True)
        app.press_button("All messages")
        assert started.wait(5)
        finish("Refresh")
        until("failed All messages", refused)
        custom = ["notify", {"set_tweak": "sound", "value": "ring"}]
        matrix(server, session, path, {"actions": custom})
        selection("All messages")
        app.press_button("All messages")
        app.press_button("Refresh")
        until("refreshed sound tweak", lambda: enabled("Refresh"))
        assert matrix(server, session, path)["actions"] == custom
        matrix(server, session, path, {"actions": ["notify"]})
        selection("Custom rule")
        for refuse in (True, False):
            hold("/room/" + room, refuse)
            click("Mentions & keywords")
            assert started.wait(5)
            for name in ("General", "Back to General", "Back to chat", *MODES, "Account notification settings", "Notification sound"):
                assert not enabled(name), name
            click("General")
            app.xdo("key", "Escape")
            assert "Back to General" in json.loads(app.accessible_controls())
            finish("Refresh")
            if refuse:
                until("room error", refused)
                selection("Custom rule")
                assert matrix(server, session, path)["actions"] == ["notify"]
        selection("Mentions & keywords")
        assert not refused() and not matrix(server, session, path)["actions"]
        # Fail the second half of Mute. Sync can select the newly installed
        # override while the previous room rule still needs removal.
        hold("/room/" + room, refuse=True)
        app.press_button("Mute")
        assert started.wait(5)
        finish("Refresh")
        until("failed mute cleanup", refused)
        selection("Mute")
        assert not matrix(server, session, path)["actions"]
        click("General")
        app.button_bounds("Back to settings")
        click("Notifications")
        selection("Mute")
        assert not refused()
        app.press_button("Mute")
        until("retry removed room rule", lambda: all(r["rule_id"] != room for r in matrix(server, session, "pushrules/")["global"]["room"]))
        until("mute saved", lambda: enabled("Refresh"))
        assert not refused()
        app.press_button("Mentions & keywords")
        selection("Mentions & keywords")
        until("mentions saved", lambda: enabled("Refresh"))
        hold("/pushrules", refuse=True)
        app.press_button("Account notification settings")
        assert started.wait(5)
        key("Return", "Account notification settings")
        assert enabled("General")
        key("Return", "Back to room notifications")
        finish()
        app.button_bounds("Notifications for this account: on")
        assert not refused()
        app.press_button("Back to room notifications")
        selection("Mentions & keywords")
        app.press_button("Back to General")
        app.button_bounds("Back to settings")
        app.click("Name", 28)
        app.check_focused_text("Linden")
        app.press_button("Cancel")
        app.press_button("Back to chat")
        app.button_bounds("Open room settings")
        print("PASS: fixed room tabs, focus, sound, abandoned refresh, synced custom rule, rejected write and retry.", flush=True)

    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
    session = app.session()["session"]
    try:
        room_navigation()
    except AssertionError:
        print("Room:", app.accessible_controls("--tabs"), app.accessible_controls("--text"),
              app.accessible_controls("--focused"), flush=True)
        app.run("import", "-window", app.window, str(output / "chatrix-room-failure.png"))
        raise
    on, off = ["Notifications for this account: " + state for state in ("on", "off")]
    for mode in EDITORS:
        if mode == "grouped":
            app.open_settings()
            app.press_button("Labs")
            app.press_button("New notification settings: off")
            app.button_bounds("New notification settings: on")
            app.press_button("Back to chat")
        for width, bounds in TAB_BOUNDS.items():
            app.xdo("windowsize", "--sync", app.window, width, 740)
            app.open_settings()
            positions = [(name, bounds) for name, _, *bounds in json.loads(app.accessible_controls("--tabs"))]
            assert len(positions) == 11 and all(box[2:] == bounds[2:] for _, box in positions), positions
            assert positions[3] == ("Notifications", bounds), positions
            key("Down", "Sessions")
            key("Down", "Appearance")
            key("Down", "Notifications")
            check("Account")
            hold("/pushrules", refuse=True)
            key("Return", "Back to settings")
            assert started.wait(5)
            check()
            assert "Working…" in json.loads(app.accessible_controls("--status"))
            key("shift+Tab", "Notifications")
            key("Up", "Appearance")
            check()
            key("space", "Back to settings")
            check("Appearance")
            assert not enabled("Notifications")
            finish_on_sidebar()
            click("Notifications")
            app.button_bounds("Default notification level" if mode == "grouped" else "Message rules")
            until("loaded rules", lambda: enabled("Refresh"))
            if mode == "grouped" and on not in json.loads(app.accessible_controls()):
                app.press_button("Default notification level")
                app.press_button("Proceed")
                app.button_bounds("People: on")
                app.press_button("Back to notifications")
            x, y, w, h = app.button_bounds(on)
            assert w == (638 if width == 1120 else 466) and x + w <= width, (x, y, w, h)
            check()
            app.xdo("mousemove", "--window", app.window, 1, 1)
            app.run("import", "-window", app.window, str(output / f"chatrix-notifications-{mode}-{width}.png"))
            app.xdo("mousemove", "--window", app.window, x + 20, 480, "click", "--repeat", 10, 5)
            assert app.button_bounds(on)[1] < y
            check()
            reopen()
            assert app.button_bounds(on) == [x, y, w, h]
            print(f"PASS: Chatrix {mode} at {width}, Notifications {positions[3]}, account switch {[x,y,w,h]}. "
                  "Space left a pending load. Its error stayed off Sidebar. Reopening reset scroll.", flush=True)
            account_writes()
            nested()
            room_link()
            app.press_button("Back to chat")

    # A personal header can target a different room while the workshop stays open.
    app.button_bounds("Open room settings")
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.press_button("Close")
    workshop = app.selected()
    app.type_message("FernDraft")
    app.see("FernDraft", left=440)
    x, y, w, h = app.button_bounds("Lab")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 3)
    app.press_button("Space settings")
    app.button_bounds("Change space picture")
    assert "Notifications" not in json.loads(app.accessible_controls())
    app.press_button("Back to chat")
    dm, = [rid for rid in matrix(server, session, "joined_rooms")["joined_rooms"]
           if matrix(server, session, "rooms/" + quote(rid, safe="") + "/state/m.room.name")["name"] == "Workshop DM"]
    header = app.config / "mods/notification-header"
    shutil.copytree(app.config / "shipped/mods/header", header)
    script = header / "main.js"
    script.write_text(script.read_text().replace('t("Open room settings")', '"DM notifications"')
                      .replace("openRoomSettings(room.id)", f'openRoomSettings("{dm}", "notifications")'))
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"header"', '"mod":"notification-header"'))
    app.press_button("DM notifications")
    selection("Default")
    key("shift+Tab", "Notifications")
    key("Tab", "Back to General")
    app.press_button("Account notification settings")
    app.button_bounds(on)
    key("Return", "Account notification settings")
    assert "Room Settings - Workshop DM" in json.loads(app.accessible_controls("--text"))
    app.press_button("All messages")
    selection("All messages")
    app.press_button("Back to chat")
    app.see("FernDraft", left=440)
    assert app.selected() == workshop
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    (app.config / "config.json").write_text(json.dumps({
        "element_call": {"disable": True}, "setting_defaults": {"UIFeature.advancedSettings": False},
    }))
    app.start()
    app.see("FernDraft", left=440)
    app.press_button("DM notifications")
    selection("All messages")
    tabs = json.loads(app.accessible_controls("--tabs"))
    assert [name for name, *_ in tabs] == [n for n in ROOM if n not in ("Voice & Video", "Advanced")], tabs
    assert [name for name, selected, *_ in tabs if selected] == ["Notifications"], tabs
    rules = {r["rule_id"]: r["actions"] for r in matrix(server, session, "pushrules/")["global"]["room"]}
    assert rules[workshop] == [] and {"set_tweak": "sound", "value": "default"} in rules[dm], rules
    assert app.selected() == workshop
    print("PASS: space omitted Notifications. Direct DM link and account return kept the workshop draft. "
          "Restart restored both rules with calls and Advanced disabled.", flush=True)

"""Compare the two account notification editors in real desktop windows."""
import json
import os
import re
from pathlib import Path
from threading import Event

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


MASTER = "pushrules/global/override/.m.rule.master"
REJECTION = {"errcode": "M_FORBIDDEN", "error": "Notification write refused"}
EDITORS = ("legacy", "grouped")
TAB_BOUNDS = {1120: [62, 260, 220, 40], 640: [44, 255, 40, 40]}


def element(page, shot):
    from playwright.sync_api import expect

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
        if pending and path.rstrip("/").endswith(pending):
            started.set()
            assert release.wait(30)
            if reject:
                return 403, REJECTION

    def hold(path, refuse=False):
        nonlocal pending, reject
        started.clear()
        release.clear()
        pending, reject = path, refuse

    def finish():
        nonlocal pending
        pending = None
        release.set()
        until("finished request", lambda: enabled("Sessions"))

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
        assert not json.loads(app.accessible_controls("--tabs"))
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
        assert not json.loads(app.accessible_controls("--tabs"))
        key("Return", "Back to room notifications")
        app.button_bounds(on)
        reopen()
        app.button_bounds(on)
        assert override() == rule
        print(f"PASS: {mode} at {width}, the room link returned focus and kept the mentions rule. "
              "Changing tabs cleared the room return link.", flush=True)

    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
    session = app.session()["session"]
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

"""Compare Security & Privacy in Element Desktop and the app-owned Chatrix frame."""
import json
import os
import select
from pathlib import Path
from threading import Event

from room_loading_journey import matrix_proxy
from session_record_journey import account_data


SECURITY = "Security & Privacy"
BACK = "Back to " + SECURITY
MANAGER = "Enable the integration manager: "
PROVISIONING = "im.vector.setting.integration_provisioning"
BOUNDS = {1120: [62, 420, 220, 40], 640: [44, 415, 40, 40]}


def element(page, shot):
    from playwright.sync_api import expect

    dialog = page.locator(".mx_UserSettingsDialog:visible")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    security = tabs.filter(has_text=SECURITY)
    manager = dialog.locator(".mx_SetIntegrationManager")
    toggle = dialog.get_by_role("switch", name="Enable the integration manager", exact=True)
    address = dialog.get_by_role("textbox", name="Enter a new identity server")
    search = page.locator(".mx_ManageEventIndexDialog")

    def switch_during(url, action, reject=False):
        held = []
        page.route(url, lambda route: held.append(route), times=1)
        with page.expect_request(url):
            action()
        expect(security).to_have_attribute("aria-selected", "true")
        if reject:
            expect(toggle).not_to_be_checked()
        tabs.nth(2).click()
        expect(tabs.nth(2)).to_have_attribute("aria-selected", "true")
        with page.expect_response(url) as result:
            if reject:
                held.pop().fulfill(status=403, json={"errcode":"M_FORBIDDEN", "error":"Security request refused"})
            else:
                held.pop().continue_()
        assert result.value.status == (403 if reject else 200)
        expect(tabs.nth(2)).to_have_attribute("aria-selected", "true")
        security.click()
        expect(toggle).to_be_checked()

    for width, (x, y, w, h) in BOUNDS.items():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        page.set_viewport_size({"width":width, "height":740})
        tabs.nth(6).click()
        tabs.nth(6).press("ArrowDown")
        page.keyboard.press("ArrowDown")  # Element includes Voice & Video.
        expect(security).to_be_focused()
        expect(tabs.nth(6)).to_have_attribute("aria-selected", "true")
        switch_during("**/account/3pid*", lambda: page.keyboard.press("Enter"))
        expect(security).to_have_attribute("aria-selected", "true")
        expect(manager).to_be_in_viewport()
        expect(toggle).to_be_checked()
        expect(security).to_have_css("width", f"{w}px")
        box = security.bounding_box()
        assert [box[k] for k in ("x", "y", "width", "height")] == [x, y + 40, w, h], box
        start = manager.bounding_box()
        shot(f"security-tabs-{width}")
        address.fill("fern.test")
        dialog.get_by_text("Ignored users", exact=True).scroll_into_view_if_needed()
        assert manager.bounding_box()["y"] < start["y"] and security.bounding_box() == box
        dialog.get_by_role("button", name="Learn more", exact=True).click()
        details = page.locator(".mx_AnalyticsLearnMoreDialog")
        expect(details).to_be_visible()
        details.get_by_role("button", name="OK", exact=True).click()
        expect(details).to_be_hidden()
        expect(security).to_have_attribute("aria-selected", "true")
        expect(dialog.get_by_role("switch", name="Send analytics data")).not_to_be_checked()
        tabs.nth(2).press("Space")
        expect(manager).to_have_count(0)
        security.click()
        expect(manager).to_be_in_viewport()
        assert manager.bounding_box() == start
        expect(address).to_have_value("")
        if width == 1120:
            switch_during("**/account_data/" + PROVISIONING + "*",
                          dialog.get_by_text("Enable the integration manager", exact=True).click, reject=True)
            print("PASS: Element switched during a save. Reopening after 403 showed provisioning on.", flush=True)

        # Element replaces the settings dialog with ManageEventIndexDialog.
        dialog.get_by_role("button", name="Manage", exact=True).click()
        interval = search.get_by_role("spinbutton")
        expect(interval).to_have_value("3000" if width == 1120 else "725")
        interval.fill("725" if width == 1120 else "825")
        shot(f"security-search-{width}")
        search.get_by_role("button", name="Done", exact=True).click()
        expect(search).to_be_hidden()
        expect(dialog).to_be_hidden()
        print(f"PASS: Element at {width}, Security {box}, integrations {start}. "
              "Switched during address lookup, cleared an address draft. OK returned to Security, Done closed settings.", flush=True)


def run(app, server, until, cleanup):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    started, release = Event(), Event()
    pending = None
    saves = []

    def intercept(path, body):
        if body and path.endswith(PROVISIONING):
            saves.append(json.loads(body)["enabled"])
        if pending and path.endswith(pending) and (body or pending == "/dehydrated_device"):
            started.set()
            assert release.wait(25)
            return 403, {"errcode":"M_FORBIDDEN", "error":"Security request refused"}

    def hold(path):
        nonlocal pending
        started.clear()
        release.clear()
        pending = path

    def finish():
        nonlocal pending
        pending = None
        release.set()

    def controls(*args):
        return json.loads(app.accessible_controls(*args))

    def focus(name):
        try:
            until(f"focus on {name}", lambda: name in controls("--focused"), 6)
        except AssertionError as error:
            raise AssertionError(f"{error}; focused: {controls('--focused')}") from error

    def key(combination, name):
        app.xdo("key", combination)
        focus(name)

    def check(active=SECURITY):
        tabs = controls("--tabs")
        assert [name for name, selected, *_ in tabs if selected] == [active], tabs
        assert len(tabs) == 11 and tabs[7][2:] == bounds, tabs
        assert all(box == [bounds[0], bounds[1] + (i-7)*40, *bounds[2:]]
                   for i, (_, _, *box) in enumerate(tabs)), tabs

    def click(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    def field_above(button, offset=24):
        x, y, w, _ = app.button_bounds(button)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y - offset, "click", 1)

    def reopen():
        click("Appearance")
        check("Appearance")
        click(SECURITY)
        focus("Back to settings")
        check()
        assert app.button_bounds(MANAGER + "on") == top

    def delayed_read():
        hold("/dehydrated_device")
        click(SECURITY)
        assert started.wait(6)
        until("backup read pending", lambda: "Working…" in controls("--status"))
        key("shift+Tab", SECURITY)
        key("Up", "Sidebar")
        check()
        key("space", "Back to settings")
        check("Sidebar")
        click("Sessions")
        check("Sessions")
        finish()
        app.button_bounds("Device details for Chatrix")
        check("Sessions")
        assert "Security request refused" not in app.accessible_controls("--text")
        click(SECURITY)
        focus("Back to settings")
        check()

    def refused_save():
        hold(PROVISIONING)
        key("Tab", "Back to chat")
        key("Tab", MANAGER + "on")
        app.xdo("key", "space")
        assert started.wait(6)
        for name in ("Appearance", "Back to settings", "Back to chat", "Discovery", MANAGER + "on"):
            assert app.accessible_controls("--can-press", name).strip() == "false", name
        app.xdo("key", "Return")
        click("Appearance")
        check()
        finish()
        until("refused write", lambda: "Security request refused" in app.accessible_controls("--status"))
        assert saves == [False] and not account_data(server, session, PROVISIONING)
        reopen()
        assert "Security request refused" not in app.accessible_controls("--status")
        print("PASS: Switched during a held backup read. A pending write locked tabs and both exits. "
              "Repeated Enter sent one request. The rejected change did not reach Synapse.", flush=True)

    def subpages():
        for action in ("Learn more about analytics", "Moderation and safety", "Discovery"):
            app.press_button(action)
            focus(BACK)
            check()
            key("shift+Tab", SECURITY)
            key("Tab", BACK)
            key("Return", "Back to settings")
            assert app.button_bounds(MANAGER + "on") == top
            app.press_button(action)
            focus(BACK)
            if action == "Discovery":
                field_above("Check server")
                app.xdo("type", "http://invalid.test")
                app.check_focused_text("http://invalid.test")
                app.press_button("Check server")
                until("invalid directory address rejected", lambda: "HTTPS" in app.accessible_controls("--status"))
            reopen()
            assert "HTTPS" not in app.accessible_controls("--status")
        app.press_button("Discovery")
        focus(BACK)
        field_above("Check server")
        app.xdo("type", "Fern")
        app.check_focused_text("Fern")
        click("Preferences")
        app.press_button("Moderation and safety")
        focus("Back to Preferences")
        check("Preferences")
        key("Return", "Back to settings")
        check("Preferences")
        click(SECURITY)
        check()
        app.press_button("Moderation and safety")
        focus(BACK)
        check()
        click("Preferences")
        app.button_bounds("Set timezone")
        click(SECURITY)
        check()
        print(f"PASS: At {width} px analytics, Discovery and safety kept Security selected. "
              "Switching cleared the directory draft and error. Preferences kept its own safety return.", flush=True)

    def manager_link():
        app.press_button(MANAGER + "on")
        app.button_bounds(MANAGER + "off")
        app.press_button("Back to chat")
        app.press_button("Back to room info")
        app.press_button("Extensions")
        app.press_button("Add extensions")
        app.button_bounds("Settings")
        assert not controls("--tabs")
        app.press_button("Settings")
        focus("Back to settings")
        check()
        assert account_data(server, session, PROVISIONING)["enabled"] is False
        app.press_button(MANAGER + "off")
        app.button_bounds(MANAGER + "on")
        assert saves == [False, False, True] and account_data(server, session, PROVISIONING)["enabled"]
        app.press_button("Back to chat")
        app.click("Close", left=800)
        app.open_settings()
        click(SECURITY)
        focus("Back to settings")
        key("shift+Tab", SECURITY)
        key("Down", "Encryption")
        check()
        app.xdo("key", "Return")
        app.button_bounds("Copy fingerprint")
        assert "Moderation and safety" not in controls()
        app.press_button("Back to settings")
        app.button_bounds("My profile")
        click(SECURITY)
        focus("Back to settings")
        check()
        print("PASS: Disabled integrations opened the Security tab without changing permission. "
              "Enabling it saved the account choice. Down and Enter opened Encryption.", flush=True)

    def search():
        app.press_button("Manage message search")
        focus("Done")
        check()
        key("shift+Tab", SECURITY)
        key("Tab", "Done")
        app.see("usage")
        field_above("Save download interval", 50)
        app.check_focused_text("3000" if width == 1120 else "725")
        app.xdo("type", "invalid")
        app.press_button("Save download interval")
        until("invalid interval", lambda: "whole number" in app.accessible_controls("--status"))
        reopen()
        app.press_button("Manage message search")
        focus("Done")
        assert "whole number" not in app.accessible_controls("--status")
        app.see("usage")
        field_above("Save download interval", 50)
        app.check_focused_text("3000" if width == 1120 else "725")
        app.xdo("type", "725" if width == 1120 else "825")
        app.press_button("Save download interval")
        app.button_bounds("Use default download interval")
        app.press_button("Remove encrypted index")
        focus("Cancel")
        assert not controls("--tabs")
        key("Return", "Done")
        check()
        field_above("Save download interval", 50)
        app.check_focused_text("725" if width == 1120 else "825")
        app.run("import", "-window", app.window, str(output / f"chatrix-security-search-{width}.png"))
        app.press_button("Done")
        focus("Back to settings")
        check()
        print(f"PASS: At {width} px Manage message search discarded a rejected interval. "
              "Cancel returned from isolated removal to Done with the saved interval.", flush=True)

    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
    session = app.session()["session"]
    app.type_room_draft("IrisDraft")
    room = app.selected()
    # The consent banner covers the corner used to check the login theme.
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    (app.config / "config.json").write_text(json.dumps({"posthog": {"project_api_key":"fixture", "api_host":server}}))
    app.start()
    app.press_button("Learn more about analytics")
    app.button_bounds("Enable analytics")
    assert not controls("--tabs")
    app.press_button("Close")
    for width, bounds in BOUNDS.items():
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.press_button("Account menu")
        app.press_button(SECURITY)
        focus("Back to settings")
        check()
        assert "Accept all room invites (1)" in controls()
        top = app.button_bounds(MANAGER + "on")
        x, y, w, h = top
        assert w == (638 if width == 1120 else 466) and x + w <= width, top
        app.run("import", "-window", app.window, str(output / f"chatrix-security-tabs-{width}.png"))
        app.xdo("mousemove", "--window", app.window, x + 20, 480, "click", "--repeat", 10, 5)
        assert app.button_bounds(MANAGER + "on")[1] < y
        check()
        click("Sidebar")
        check("Sidebar")
        delayed_read()
        click("Sidebar")
        key("shift+Tab", "Sidebar")
        key("Down", SECURITY)
        check("Sidebar")
        key("Return", "Back to settings")
        check()
        assert app.button_bounds(MANAGER + "on") == top
        print(f"PASS: Chatrix at {width}, Security {bounds}, integration button {top}. "
              "The tab stayed fixed while scrolling. Enter reopened the page at the top.", flush=True)
        if width == 1120:
            refused_save()
        subpages()
        if width == 1120:
            manager_link()
            app.press_button("Enable encrypted index")
            focus("Cancel")
            assert not controls("--tabs")
            key("Return", "Back to settings")
            assert "Manage message search" not in controls()
            app.press_button("Enable encrypted index")
            app.apply_and_restart("Apply and restart")
            app.see("IrisDraft")
            app.open_settings()
            click(SECURITY)
        search()
        key("Return", "Account")
        check("Account")
        app.press_button("Back to chat")
        app.button_bounds("Send message")
        assert app.selected() == room
    assert "pseudonymousAnalyticsOptIn" not in account_data(server, session, "im.vector.analytics")
    # Ctrl+/ retains the original caret while the settings frame covers chat.
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.type_room_draft("")
    app.xdo("key", "ctrl+End", "type", "Rose")
    app.xdo("key", "ctrl+slash")
    focus("Back to settings")
    click(SECURITY)
    app.press_button("Moderation and safety")
    key("shift+Tab", SECURITY)
    app.xdo("key", "Escape")
    app.button_bounds("Send message")
    app.xdo("type", "bud")
    app.check_focused_text("IrisDraftRosebud")
    # Apply and restart launched a new process. Wait for its data lock to
    # close, which can happen after the window disappears.
    process = os.pidfd_open(int(app.xdo("getwindowpid", app.window).stdout))
    cleanup.callback(os.close, process)
    app.xdo("key", "alt+F4")
    assert select.select([process], [], [], 15)[0]
    (app.config / "config.json").write_text(json.dumps({"setting_defaults": {
        "UIFeature.widgets":False, "UIFeature.advancedSettings":False, "UIFeature.thirdPartyId":False}}))
    app.start()
    app.see("IrisDraftRosebud")
    app.open_settings()
    app.press_button(SECURITY)
    app.button_bounds("Manage message search")
    assert {MANAGER + "on", MANAGER + "off", "Learn more about analytics", "Send analytics data: off",
            "Record session application details: off", "Discovery",
            "Accept all room invites (1)", "Reject all room invites (1)"}.isdisjoint(controls())
    app.press_button("Back to chat")
    assert app.selected() == room
    print("PASS: The original room and draft kept keyboard input. Restart with widgets, discovery, "
          "advanced controls and analytics disabled hid those controls and kept search.", flush=True)

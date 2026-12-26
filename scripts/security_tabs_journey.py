"""Compare Security & Privacy in Element Desktop and the app-owned Chatrix frame."""
import json
import os
import select
import subprocess
from pathlib import Path
from threading import Event

from room_loading_journey import matrix_proxy
from integration_provisioning_journey import MANAGER
from session_record_journey import ANALYTICS, RECORD, account_data


SECURITY = "Security & Privacy"
BACK = "Back to " + SECURITY
PROVISIONING = "im.vector.setting.integration_provisioning"
BOUNDS = {1120: [62, 420, 220, 40], 640: [44, 415, 40, 40]}
HEADINGS = ("Manage integrations", "Encryption", "Message search", "Privacy", "How to find you",
            "Identity server", "Analytics", "Sessions", "Advanced", "Ignored users", "Bulk options")
EXPLAINER = ("Integration managers receive configuration data, and can modify widgets, "
             "send room invites, and set power levels on your behalf.")


def track(image, x, y, checked):
    """Measure the track separately from its clickable label."""
    data = subprocess.check_output(["magick", image, "-crop", f"40x26+{x-2}+{y-3}", "-depth", "8", "rgb:-"])
    pixels = list(zip(data[::3], data[1::3], data[2::3]))
    left, right = pixels[13*40+10], pixels[13*40+28]
    color, thumb = (left, right) if checked else (right, left)
    assert color != thumb, (image, x, y, color, thumb)
    # When off, only the one-pixel border and the grey thumb are painted.
    target, tolerance = (color, 16) if checked else (thumb, 12)
    ink = [i for i, pixel in enumerate(pixels) if max(abs(a - b) for a, b in zip(pixel, target)) <= tolerance]
    xs, ys = [i % 40 for i in ink], [i // 40 for i in ink]
    box = [x - 2 + min(xs), y - 3 + min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1]
    assert box[2:] == ([36, 20] if checked else [16, 16]), (image, box, color)
    return box, bytes(color).hex(), bytes(thumb).hex()


def element(page, shot):
    from playwright.sync_api import expect

    dialog = page.locator(".mx_UserSettingsDialog:visible")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    security = tabs.filter(has_text=SECURITY)
    manager = dialog.locator(".mx_SetIntegrationManager")
    toggle = dialog.get_by_role("switch", name=MANAGER, exact=True)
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
        for theme in ("Light", "Dark"):
            tabs.nth(2).click()
            dialog.get_by_text(theme, exact=True).click()
            expect(dialog.get_by_role("radio", name=theme, exact=True)).to_be_checked()
            security.click()
            expect(toggle).to_be_checked()
            page.mouse.move(0, 0)
            shot(f"security-tabs-{theme}-{width}")
            boxes = {name: dialog.get_by_role("heading", name=name, exact=True).bounding_box()
                     for name in HEADINGS if name != "Identity server"}
            boxes["Identity server"] = dialog.get_by_text("Identity server", exact=True).bounding_box()
            boxes[EXPLAINER] = dialog.get_by_text(EXPLAINER, exact=True).bounding_box()
            boxes[MANAGER] = toggle.bounding_box()
            boxes["Manage"] = dialog.get_by_role("button", name="Manage", exact=True).bounding_box()
            expect(dialog.get_by_role("switch", name=ANALYTICS)).not_to_be_checked()
            recording = dialog.get_by_role("switch", name="Record the client name")
            expect(recording).not_to_be_checked()
            boxes[ANALYTICS] = dialog.get_by_role("switch", name=ANALYTICS).bounding_box()
            boxes[RECORD] = recording.bounding_box()
            recording.scroll_into_view_if_needed()
            shot(f"security-privacy-{theme}-{width}")
            boxes["scrolled"] = recording.bounding_box()
            output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
            (output / f"element-security-{theme}-{width}.json").write_text(json.dumps(boxes))
            tabs.nth(2).click()
            security.click()
            expect(manager).to_be_in_viewport()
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
    refused = []

    def intercept(path, body):
        if body and path.endswith(PROVISIONING):
            saves.append(json.loads(body)["enabled"])
        if pending and path.endswith(pending) and (body or pending == "/dehydrated_device"):
            if body:
                refused.append(pending)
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
        assert app.switch_bounds(MANAGER, True) == top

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

    def refused_save(control, event):
        before = account_data(server, session, event)
        hold(event)
        if control == MANAGER:
            key("Tab", "Back to chat")
            key("Tab", MANAGER)
            app.xdo("key", "space")
        else:
            app.click_settings_button(control)
        assert started.wait(6)
        for name in ("Appearance", "Back to settings", "Back to chat", "Discovery"):
            assert app.accessible_controls("--can-press", name).strip() == "false", name
        switches = controls("--switches")
        for name in (MANAGER, ANALYTICS, RECORD):
            state = switches[name]
            assert not state["action"] and not state["enabled"] and state["pressed"] == (name == MANAGER), state
        app.xdo("key", "Return")
        click("Appearance")
        check()
        finish()
        until("refused write", lambda: "Security request refused" in app.accessible_controls("--status"))
        assert refused == [event] and account_data(server, session, event) == before
        refused.clear()
        app.switch_bounds(control, control == MANAGER)
        reopen()
        assert "Security request refused" not in app.accessible_controls("--status")
        print(f"PASS: Saving {control} locked the switches, tabs and both exits. "
              "Repeated Enter left the rejected setting unchanged on Synapse.", flush=True)

    def subpages():
        for action in ("Learn more about analytics", "Moderation and safety", "Discovery"):
            app.press_button(action)
            focus(BACK)
            check()
            key("shift+Tab", SECURITY)
            key("Tab", BACK)
            key("Return", "Back to settings")
            assert app.switch_bounds(MANAGER, True) == top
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
        x, y, _, h = app.switch_bounds(MANAGER, True)
        app.xdo("mousemove", "--window", app.window, x + 68, y + h // 2, "click", 1)
        app.switch_bounds(MANAGER, False)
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
        app.switch_bounds(MANAGER, False)
        app.focus_button(MANAGER)
        app.xdo("key", "Return")
        app.switch_bounds(MANAGER, True)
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

    def compare():
        for theme in ("Light", "Dark"):
            click("Appearance")
            app.press_button(theme)
            app.button_bounds("✓ " + theme)
            click(SECURITY)
            focus("Back to settings")
            app.xdo("mousemove", "--window", app.window, 1, 1)
            until("index summary", lambda: "to store " in app.accessible_controls("--text"))
            image = output / f"chatrix-security-tabs-{theme}-{width}.png"
            app.run("import", "-window", app.window, str(image))
            headings = {name: json.loads(app.accessible_controls("--heading-bounds", name)) for name in HEADINGS}
            assert list(headings.values()) == sorted(headings.values(), key=lambda box: box[1]), headings
            boxes = {**headings, EXPLAINER:json.loads(app.accessible_controls("--paragraph-bounds", EXPLAINER)),
                     "Manage":app.button_bounds("Manage message search")}
            reference = json.loads((output / f"element-security-{theme}-{width}.json").read_text())
            switches = controls("--switches")
            for name in (MANAGER, ANALYTICS, RECORD):
                boxes[name] = switches[name]["bounds"]
            (output / f"chatrix-security-{theme}-{width}.json").write_text(json.dumps(boxes))
            for name, (x, y, w, h) in boxes.items():
                expected = reference[name]
                if name in switches:
                    # Chatrix exposes the whole row. The track is inset one pixel from the top.
                    assert w == reference[EXPLAINER]["width"] and h == (44 if name == RECORD else 22), (name, w, h)
                    assert x == expected["x"] and abs(y + 1 - expected["y"]) <= 2, (name, boxes[name], expected)
                    continue
                assert x == expected["x"] and abs(y - expected["y"]) <= 2, (name, boxes[name], expected)
                assert abs(h - expected["height"]) <= 1, (name, boxes[name], expected)
                if name in (EXPLAINER, "Manage"):
                    assert abs(w - expected["width"]) <= 1, (name, w, expected)
            x, y, _, _ = app.switch_bounds(MANAGER, True)
            painted = track(image, x, y + 1, True)
            expected = reference[MANAGER]
            original = track(output / f"element-security-tabs-{theme}-{width}.png",
                             round(expected["x"]), round(expected["y"]), True)
            assert painted[1:] == original[1:] and abs(painted[0][1] - original[0][1]) <= 2, (painted, original)
            print("PASS:", theme, width, "integration track and thumb", painted, "Element", original, flush=True)
            for name in ("Back to chat", MANAGER, "Open Encryption", "Manage message search", "Remove encrypted index",
                         "Discovery", "Learn more about analytics", ANALYTICS, RECORD, "Accept all 1 invites"):
                key("Tab", name)
                if name != "Back to chat":
                    x, y, w, h = app.button_bounds(name)
                    assert headings["Manage integrations"][1] <= y and y + h <= 708, (name, x, y, w, h)
            key("shift+Tab", RECORD)
            privacy = output / f"chatrix-security-privacy-{theme}-{width}.png"
            app.run("import", "-window", app.window, str(privacy))
            expected = reference["scrolled"]
            original = track(output / f"element-security-privacy-{theme}-{width}.png",
                             round(expected["x"]), round(expected["y"]), False)
            for name in (ANALYTICS, RECORD):
                x, y, w, h = app.switch_bounds(name, False)
                painted = track(privacy, x, y + 1, False)
                assert painted[1:] == original[1:] and painted[0][0] == original[0][0], (painted, original)
            reopen()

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
        assert "Accept all 1 invites" in controls()
        top = app.switch_bounds(MANAGER, True)
        x, y, w, h = top
        assert w == (638 if width == 1120 else 480) and x + w <= width, top
        app.run("import", "-window", app.window, str(output / f"chatrix-security-tabs-{width}.png"))
        app.xdo("mousemove", "--window", app.window, x + 20, 480, "click", "--repeat", 10, 5)
        assert app.switch_bounds(MANAGER, True)[1] < y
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
        assert app.switch_bounds(MANAGER, True) == top
        print(f"PASS: Chatrix at {width}, Security {bounds}, integration switch {top}. "
              "The tab stayed fixed while scrolling. Enter reopened the page at the top.", flush=True)
        if width == 1120:
            refused_save(MANAGER, PROVISIONING)
            refused_save(ANALYTICS, "im.vector.analytics")
            refused_save(RECORD, "im.vector.web.settings")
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
        compare()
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
    assert {MANAGER, ANALYTICS, RECORD}.isdisjoint(controls("--switches"))
    for heading in ("Manage integrations", "Privacy", "How to find you", "Analytics", "Sessions", "Advanced"):
        assert not app.accessible_controls("--heading-bounds", heading).strip(), heading
    assert {"Learn more about analytics", "Discovery",
             "Accept all 1 invites", "Reject all 1 invites"}.isdisjoint(controls())
    app.press_button("Back to chat")
    assert app.selected() == room
    print("PASS: The original room and draft kept keyboard input. Restart with widgets, discovery, "
          "advanced controls and analytics disabled hid those controls and kept search.", flush=True)

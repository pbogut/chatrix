"""Compare Preferences navigation in the two desktop settings dialogs."""
import json
import os
import subprocess


def element(page, output):
    from playwright.sync_api import expect

    dialog = page.locator(".mx_UserSettingsDialog:visible")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    preferences, keyboard = tabs.nth(4), tabs.nth(5)
    delay = dialog.get_by_role("spinbutton", name="Autocomplete delay (ms)")
    zone = dialog.locator(".mx_dropdownUserTimezone")
    composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
    for width, size, value in [(1120, 220, "431"), (640, 40, "672")]:
        dialog.get_by_role("button", name="Close dialog", exact=True).click()
        expect(dialog).to_be_hidden()
        page.set_viewport_size({"width":width, "height":740})
        composer.press("Control+/")
        expect(keyboard).to_have_attribute("aria-selected", "true")
        expect(preferences).to_have_css("width", f"{size}px")
        expect(preferences).to_have_css("height", "40px")
        keyboard.press("ArrowUp")
        expect(preferences).to_be_focused()
        expect(keyboard).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Enter")
        expect(preferences).to_have_attribute("aria-selected", "true")
        expect(delay).to_have_value("200" if width == 1120 else "431")
        page.screenshot(path=output / f"element-preferences-tabs-{width}.png")
        position = preferences.bounding_box()
        delay.fill(value)
        expect(delay).to_be_in_viewport()
        assert preferences.bounding_box() == position
        tabs.nth(2).click()
        expect(delay).to_have_count(0)
        preferences.press("Space")
        expect(delay).to_have_value(value)
        zone.click()
        zone.get_by_role("combobox").fill("Honolulu")
        expect(zone.get_by_role("option", name="Pacific/Honolulu")).to_be_visible()
        page.screenshot(path=output / f"element-preferences-timezone-{width}.png")
        keyboard.click()
        expect(keyboard).to_have_attribute("aria-selected", "true")
        preferences.click()
        zone.click()
        expect(zone.get_by_role("combobox")).to_have_value("")
        zone.get_by_role("combobox").press("Escape")
        dialog.get_by_text("click here", exact=True).click()
        expect(keyboard).to_have_attribute("aria-selected", "true")
        print(f"PASS: Element kept the {size} px Preferences tab in place, saved {value} ms, "
              "cleared the timezone search on reentry and linked to Keyboard.", flush=True)


def chatrix(app, output, until, check_tabs, click_tab, focus_key, web_settings):
    device = app.data / app.session()["store"] / "appearance.json"
    save = "Save autocomplete delay"

    def field_above(button):
        x, y, w, _ = app.button_bounds(button)
        assert 165 <= y <= 708, (button, y)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y - 22, "click", 1)

    def focused(name):
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")))

    def status():
        return app.accessible_controls("--status")

    def save_timestamps():
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            app.press_button("Always show timestamps: off")
            until("pending Preferences save", lambda: "Working" in status())
            for name in ("Appearance", "Back to settings", "Back to chat", "View shortcuts", "Set timezone", save):
                assert app.accessible_controls("--can-press", name).strip() == "false", name
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        app.button_bounds("Always show timestamps: on")
        assert web_settings()["alwaysShowTimestamps"] is True

    for width, value in [(1120, "431"), (640, "672")]:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        focus_key("ctrl+slash", "Back to settings")
        focus_key("shift+Tab", "Keyboard")
        focus_key("Up", "Preferences")
        check_tabs("Keyboard", width)
        focus_key("Return", "Back to settings")
        check_tabs("Preferences", width)
        x, y, w, h = app.button_bounds("Set timezone")
        assert w == (638 if width == 1120 else 466) and x + w <= width, (x, y, w, h)
        app.run("import", "-window", app.window, str(output / f"chatrix-preferences-tabs-{width}.png"))
        focus_key("shift+Tab", "Preferences")
        for key, name in [("Home", "Account"), ("Up", "Help & About"), ("Down", "Account")]:
            focus_key(key, name)
        check_tabs("Preferences", width)

        field_above(save)
        app.check_focused_text("200" if width == 1120 else "431")
        app.xdo("type", value)
        app.press_button(save)
        until("saved device delay", lambda: json.loads(device.read_text()).get("autocompleteDelay") == int(value))
        field_above(save)
        app.xdo("key", "ctrl+a", "type", "invalid")
        app.press_button(save)
        until("invalid delay rejected", lambda: "nonnegative delay" in status())
        app.press_button("Set timezone")
        focused("Back to preferences")
        assert "nonnegative delay" not in status()
        focus_key("Return", "Back to settings")
        field_above(save)
        app.check_focused_text(value)
        app.xdo("type", "invalid")
        app.press_button(save)
        until("invalid delay rejected again", lambda: "nonnegative delay" in status())
        field_above(save)
        app.xdo("key", "ctrl+a", "type", "1234")
        click_tab("Appearance", width)
        assert "nonnegative delay" not in app.accessible_controls("--text")
        click_tab("Preferences", width)
        focused("Back to settings")
        assert "nonnegative delay" not in status()
        field_above(save)
        app.check_focused_text(value)
        app.press_button("Set timezone")
        focused("Back to preferences")
        check_tabs("Preferences", width)
        field_above("Use system timezone")
        app.xdo("type", "Honolulu")
        app.button_bounds("Pacific/Honolulu")
        assert "Show more timezones" not in json.loads(app.accessible_controls())
        app.run("import", "-window", app.window, str(output / f"chatrix-preferences-timezone-{width}.png"))
        click_tab("Keyboard", width)
        click_tab("Preferences", width)
        app.press_button("Set timezone")
        app.button_bounds("Show more timezones")
        top = app.button_bounds("Use system timezone")[1]
        app.xdo("mousemove", "--window", app.window, x + 20, 480, "click", "--repeat", 5, 5)
        assert app.button_bounds("Use system timezone")[1] < top
        check_tabs("Preferences", width)
        focus_key("shift+Tab", "Preferences")
        focus_key("Tab", "Back to preferences")
        focus_key("Return", "Back to settings")
        assert app.button_bounds("Set timezone")[1] == y
        app.press_button("Moderation and safety")
        focused("Back to Preferences")
        check_tabs("Preferences", width)
        focus_key("Return", "Back to settings")
        if width == 1120:
            save_timestamps()
        else:
            app.button_bounds("Always show timestamps: on")
            app.press_button("Restore default timestamp visibility")
            app.button_bounds("Always show timestamps: off")
            assert "alwaysShowTimestamps" not in web_settings()

        app.xdo("mousemove", "--window", app.window, x + 20, 480, "click", "--repeat", 10, 5)
        assert app.button_bounds("Set timezone")[1] < y
        check_tabs("Preferences", width)
        app.press_button("Device timeline overrides")
        app.button_bounds("Hide: Profile picture changes")
        focused("Back to Preferences")
        check_tabs("Preferences", width)
        app.run("import", "-window", app.window, str(output / f"chatrix-preferences-timeline-{width}.png"))
        focus_key("shift+Tab", "Preferences")
        focus_key("Down", "Keyboard")
        focus_key("space", "Back to settings")
        check_tabs("Keyboard", width)
        click_tab("Preferences", width)
        restored = app.button_bounds("Set timezone")
        assert restored == [x, y, w, h], (restored, [x, y, w, h])
        app.press_button("View shortcuts")
        focused("Back to settings")
        check_tabs("Keyboard", width)
        focus_key("Return", "Account")
        check_tabs("Account", width)
        app.press_button("Back to chat")
        app.button_bounds("Send message")
        print(f"PASS: Chatrix kept Preferences selected through scrolling, timezone, safety and device timeline pages "
              f"at {width} px. Reentry restored {value} ms and cleared the rejected draft and search.", flush=True)

"""Compare Labs and Ignored users in Element Desktop and Chatrix on the same Synapse."""
import json
import os
from pathlib import Path
from threading import Event


HIDDEN = {"features": {"feature_notification_settings2": False, "feature_video_rooms": "disable"}}
LOCKED = {"show_labs_settings": True, "features": {
    **HIDDEN["features"], "feature_bridge_state": "enable", "feature_mjolnir": False}}
LABS, IGNORED, HELP = "Labs", "Ignored users", "Help & About"
MJOLNIR = "New ways to ignore people"
BACK, CHAT = "Back to settings", "Back to chat"
SIZES = [(1120, 62, 140, 220, 342), (640, 44, 135, 40, 116)]


def element_dialog(page):
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    tabs.first.wait_for()
    return dialog, tabs


def element(page, shot):
    from playwright.sync_api import expect

    dialog, tabs = element_dialog(page)
    labs, ignored = tabs.filter(has_text=LABS), tabs.filter(has_text=IGNORED)
    control = dialog.get_by_role("switch", name=MJOLNIR)
    beta = dialog.locator(".mx_BetaCard").filter(has_text="Notification Settings")
    labs.click()
    defaults = page.evaluate("keys => keys.map(k => mxSettingsStore.getValue(k))", [
        "developerMode", "feature_notification_settings2", "feature_video_rooms",
        "feature_bridge_state", "feature_mjolnir"])
    # Element Desktop merges its release config, which opts into video rooms.
    # A deployment that omits that value uses the settings store's false default.
    video = page.evaluate("mxSettingsStore.getValueAt('config', 'feature_video_rooms', null, true, true)")
    assert defaults == [False, False, video is True, False, False], (defaults, video)
    print(f"Element initial settings: {defaults}, feature_video_rooms deployment: {video}", flush=True)
    expect(ignored).to_have_count(0)
    expect(control).to_have_count(0)
    beta.get_by_text("Join the beta", exact=True).click()
    expect(beta.get_by_text("Leave the beta")).to_be_visible()
    dialog.get_by_role("button", name="Close dialog").click()
    page.evaluate("mxSettingsStore.setValue('developerMode', null, 'device', true)")
    dialog, tabs = element_dialog(page)
    for width, x, y, size, left in SIZES:
        page.set_viewport_size({"width":width, "height":740})
        tabs.first.press("End")
        expect(tabs.last).to_be_focused()
        page.keyboard.press("ArrowUp")
        expect(labs).to_be_focused()
        expect(tabs.first).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Enter")
        expect(labs).to_have_attribute("aria-selected", "true")
        expect(labs).to_have_css("width", f"{size}px")
        expect(control).not_to_be_checked()
        control.click()
        expect(ignored).to_be_visible()
        assert tabs.all_text_contents()[-4:] == ["Encryption", LABS, IGNORED, HELP]
        assert tabs.count() == 13
        labs.press("ArrowDown")
        expect(ignored).to_be_focused()
        expect(labs).to_have_attribute("aria-selected", "true")
        shot(f"labs-{width}")
        page.keyboard.press("Space")
        expect(ignored).to_have_attribute("aria-selected", "true")
        panel = dialog.locator(".mx_TabbedView_tabPanelContent")
        address = panel.get_by_label("Room ID or address of ban list")
        expect(address).to_be_visible()
        bounds = panel.bounding_box()
        assert bounds["x"] == left and bounds["width"] == (748 if width == 1120 else 512), bounds
        shot(f"ignored-{width}")
        boxes = [tab.bounding_box() for tab in (labs, ignored)]
        for i, box in enumerate(boxes):
            assert [box[k] for k in ("x", "y", "width", "height")] == [x, y + 400 + i*40, size, 40], box
        address.fill("#unsaved:chatrix.test")
        labs.click()
        ignored.click()
        expect(address).to_have_value("")
        assert panel.evaluate("el => el.scrollTop") == 0
        labs.click()
        control.click()
        expect(ignored).to_have_count(0)
        assert tabs.count() == 12
        tabs.first.click()
        print(f"PASS: Element {width}, Labs and Ignored users {boxes}, panel {bounds}. "
              "Changing tabs cleared the draft. The toggle inserted and removed Ignored users.", flush=True)
    labs.click()
    control.click()
    expect(ignored).to_be_visible()
    ignored.click()
    page.evaluate("mxSettingsStore.setValue('feature_mjolnir', null, 'device', false)")
    expect(ignored).to_have_count(0)
    expect(tabs.and_(dialog.locator('[aria-selected="true"]'))).to_have_count(0)
    expect(dialog.locator(".mx_TabbedView_tabPanelContent")).to_have_count(0)
    print("Element removed the selected Ignored users tab and left the panel empty.", flush=True)
    labs.click()
    control.click()
    expect(ignored).to_be_visible()
    page.evaluate("mxSettingsStore.setValue('developerMode', null, 'device', false)")


def element_restart(page, config):
    from playwright.sync_api import expect

    dialog, tabs = element_dialog(page)
    for width, *_ in SIZES:
        page.set_viewport_size({"width":width, "height":740})
        if config == HIDDEN:
            assert tabs.all_text_contents()[-3:] == ["Encryption", IGNORED, HELP]
            tabs.filter(has_text=IGNORED).click()
            expect(dialog.get_by_label("Room ID or address of ban list")).to_have_value("")
        else:
            assert tabs.all_text_contents()[-3:] == ["Encryption", LABS, HELP]
            tabs.filter(has_text=LABS).click()
            for name, value in [(MJOLNIR, False), ("Show info about bridges in room settings", True),
                                ("New Notification Settings", True)]:
                switch = dialog.get_by_role("switch", name=name)
                expect(switch).to_be_checked(checked=value)
                if name == "New Notification Settings":
                    expect(switch).to_be_enabled()
                else:
                    expect(switch).to_be_disabled()
        print(f"PASS: Element {width} after restart: {tabs.all_text_contents()[-3:]}", flush=True)


def run(app, server, until, cleanup):
    from urllib.parse import quote
    from devtools_journey import matrix
    from room_loading_journey import matrix_proxy
    from session_record_journey import account_data

    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    started, release = Event(), Event()
    pending = None

    def intercept(path, body):
        if pending and pending in path:
            started.set()
            assert release.wait(25)
            return 403, {"errcode":"M_FORBIDDEN", "error":"Refused by fixture"}

    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
    session = app.session()["session"]
    event = "im.vector.web.settings"
    original = account_data(server, session, event)

    def developer(enabled):
        account_data(server, session, event, {**original, "developerMode":enabled})

    def focus(name):
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")), 6)

    def key(combo, name):
        app.xdo("key", combo)
        focus(name)

    def tabs(active, labs=True, ignored=False):
        names = ["Account", "Sessions", "Appearance", "Notifications", "Preferences", "Keyboard",
                 "Sidebar", "Security & Privacy", "Encryption"]
        if labs:
            names.append(LABS)
        if ignored:
            names.append(IGNORED)
        names.append(HELP)
        expected = [[name, name == active, x, y + 40*i, size, 40] for i, name in enumerate(names)]
        until(f"{active} selected at {width}, tabs {names}", lambda:
              json.loads(app.accessible_controls("--tabs")) == expected, 8)

    def click(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)

    def draft(button, text):
        x, y, w, h = app.button_bounds(button)
        app.xdo("mousemove", "--window", app.window, x + 24, y - 25, "click", 1)
        app.xdo("type", text)
        app.check_focused_text(text)

    def shot(name):
        app.xdo("mousemove", "--window", app.window, 1, 1)
        app.run("import", "-window", app.window, str(output / f"chatrix-{name}-{width}.png"))

    app.open_settings()
    app.press_button(LABS)
    app.button_bounds("New notification settings: off")
    assert not any(name.startswith((MJOLNIR, "Bridge information")) for name in json.loads(app.accessible_controls()))
    app.press_button("New notification settings: off")
    app.button_bounds("New notification settings: on")
    developer(True)
    app.button_bounds(MJOLNIR + ": off")
    for width, x, y, size, left in SIZES:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.press_button(BACK)
        tabs("Account")
        key("End", HELP)
        key("Up", LABS)
        tabs("Account")
        key("Return", BACK)
        tabs(LABS)
        beta = app.button_bounds("New notification settings: on")
        assert beta[0] == left and beta[2] == (638 if width == 1120 else 466), beta
        app.press_button(MJOLNIR + ": off")
        tabs(LABS, ignored=True)
        app.button_bounds("Reset moderation feature")
        shot("labs")
        app.focus_button(BACK)
        key("shift+Tab", LABS)
        key("Down", IGNORED)
        tabs(LABS, ignored=True)
        key("space", BACK)
        tabs(IGNORED, ignored=True)
        top = app.button_bounds("Personal ban list")
        assert top[0] == left and top[2] == beta[2], top
        shot("ignored")
        draft("Subscribe", "UnsavedList")
        app.press_button("Personal ban list")
        focus("Back to lists")
        draft("Ignore", "UnsavedPattern")
        app.focus_button("Back to lists")
        key("shift+Tab", IGNORED)
        key("Down", HELP)
        key("Down", "Account")
        key("Home", "Account")
        tabs(IGNORED, ignored=True)
        click(LABS)
        click(IGNORED)
        assert app.button_bounds("Personal ban list") == top
        draft("Subscribe", "Fresh")
        app.press_button("Personal ban list")
        draft("Ignore", "Fresh")
        app.press_button("Back to lists")
        app.press_button(BACK)
        tabs("Account", ignored=True)
        click(LABS)
        app.press_button("Reset moderation feature")
        tabs(LABS)
        print(f"PASS: Chatrix {width}, Labs {app.button_bounds(LABS)}, beta {beta}, personal list {top}. "
              "Arrows, Enter, Space, Back and reentry cleared both drafts.", flush=True)

    def enabled(name, expected):
        assert app.accessible_controls("--can-press", name).strip() == json.dumps(expected), name

    app.press_button(MJOLNIR + ": off")
    tabs(LABS, ignored=True)
    pending = "/pushrules"
    app.press_button("Notifications")
    assert started.wait(8)
    for tab, action in [(LABS, MJOLNIR + ": on"), (IGNORED, "Subscribe")]:
        click(tab)
        tabs(tab, ignored=True)
        for name in (BACK, CHAT, "Appearance"):
            enabled(name, True)
        enabled("Sessions", False)
        enabled(action, False)
    release.set()
    until("completed rules read", lambda: app.accessible_controls("--can-press", "Subscribe").strip() == "true")
    tabs(IGNORED, ignored=True)
    assert "Refused" not in app.accessible_controls("--status")
    started.clear()
    release.clear()
    pending = "/join/"
    draft("Subscribe", "!rejected:chatrix.test")
    app.press_button("Subscribe")
    assert started.wait(8)
    for name in (LABS, BACK, CHAT, "Subscribe", "Personal ban list"):
        enabled(name, False)
    click(LABS)
    tabs(IGNORED, ignored=True)
    release.set()
    pending = None
    until("failed subscription", lambda: "Refused" in app.accessible_controls("--status"))
    click(LABS)
    assert "Refused" not in app.accessible_controls("--status")
    print("PASS: a pending read allowed both tabs and Back, disabled writes and left no late error. "
          "A pending subscription locked navigation. Leaving cleared the refusal.", flush=True)

    # Keep both sides of the transition scrollable. A short overview would
    # clamp the old offset to zero even if navigation forgot to reset it.
    room = os.environ["CHATRIX_TEST_ROOM"]
    for i in range(30):
        matrix(server, session, "rooms/" + quote(room, safe="") + f"/state/m.policy.rule.server/test{i}",
               {"entity":f"host{i}.invalid", "reason":"Test", "recommendation":"m.ban"})
    settings = {**original, "developerMode":True}
    other = [f"!list{i}:chatrix.test" for i in range(8)]
    click(IGNORED)
    for width, x, y, size, left in SIZES:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        tabs(IGNORED, ignored=True)
        top = app.button_bounds("Personal ban list")
        account_data(server, session, event, {**settings, "mjolnirRooms":[room]})
        app.press_button("View rules")
        close = app.button_bounds("Close")
        app.xdo("mousemove", "--window", app.window, left + 40, 480, "click", "--repeat", 6, 5)
        assert app.button_bounds("Close")[1] < close[1]
        tabs(IGNORED, ignored=True)
        account_data(server, session, event, {**settings, "mjolnirRooms":other})
        # The scroll request from sync runs after GPUI lays out the overview.
        until(f"subscriptions restored to {top}", lambda: app.button_bounds("Personal ban list") == top, 6)
        tabs(IGNORED, ignored=True)
        app.xdo("mousemove", "--window", app.window, left + 40, 480, "click", "--repeat", 6, 5)
        assert app.button_bounds("Personal ban list")[1] < top[1]
        click(LABS)
        click(IGNORED)
        assert app.button_bounds("Personal ban list") == top
        account_data(server, session, event, settings)
        until("subscriptions cleared", lambda: "View rules" not in app.accessible_controls())
        print(f"PASS: Chatrix {width}, removing a scrolled list remotely and switching tabs "
              "both restored the top of Ignored users.", flush=True)
    click(LABS)
    app.focus_button("Bridge information: off")
    developer(False)
    until("hidden experimental settings", lambda: MJOLNIR not in app.accessible_controls())
    focus(BACK)
    tabs(LABS, ignored=True)
    app.press_button(CHAT)

    # A personal rail can request either page even when the deployment hides it.
    mod = app.config / "mods/entry"
    mod.mkdir(parents=True)
    (mod / "main.js").write_text("""
        import { View } from "gpui-kit";
        import { v_flex, Button } from "gpui-base";
        import { openSettings } from "chatrix";
        export default class Entry extends View {
          render() {
            return v_flex().children(["labs", "mjolnir"].map(id =>
              Button.new(id).accessibility_label("Open " + id).on_click(() => openSettings(id)).child(id)));
          }
        }""")
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"spaces"', '"mod":"entry"'))

    def restart(config):
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        (app.config / "config.json").write_text(json.dumps(config))
        app.start()
        app.button_bounds("Open labs")
        assert app.session()["session"]["device_id"] == session["device_id"]

    restart(HIDDEN)
    for width, x, y, size, left in SIZES:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.press_button("Open labs")
        tabs("Account", labs=False, ignored=True)
        focus("Account")
        key("End", HELP)
        developer(True)
        tabs("Account", ignored=True)
        focus(HELP)
        key("Up", IGNORED)
        key("Up", LABS)
        developer(False)
        tabs("Account", labs=False, ignored=True)
        focus("Account")
        key("End", HELP)
        key("Up", IGNORED)
        key("Up", "Encryption")
        app.press_button(CHAT)
        app.press_button("Open mjolnir")
        tabs(IGNORED, labs=False, ignored=True)
        focus(BACK)
        developer(True)
        tabs(IGNORED, ignored=True)
        click(LABS)
        app.button_bounds("New notification settings: on")
        developer(False)
        tabs("Account", labs=False, ignored=True)
        focus("Account")
        app.press_button(CHAT)
    restart(LOCKED)
    for width, x, y, size, left in SIZES:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.press_button("Open mjolnir")
        tabs("Account")
        focus("Account")
        app.press_button(CHAT)
        app.press_button("Open labs")
        tabs(LABS)
        focus(BACK)
        app.button_bounds("New notification settings: on")
        assert not any(name.startswith((MJOLNIR, "Bridge information", "Reset moderation feature"))
                       for name in json.loads(app.accessible_controls()))
        app.press_button(CHAT)
    print("PASS: direct links, hidden tabs, developer mode changes, Help focus and deployment locks "
          "at both widths after restart. The notification device choice survived.", flush=True)

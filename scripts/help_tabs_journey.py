"""Compare Help & About in disposable Element and Chatrix desktop sessions."""
import json
import os
import subprocess
from pathlib import Path
from threading import Event

from update_feed_fixture import ReleaseFeed


HELP = "Help & About"
BACK = "Back to settings"
CHECK = "Check for updates"
REVEAL = "Reveal access token"
COPY = "Copy token to clipboard"
CACHE = "Clear timeline cache and reload"
# Window width, tab x, first tab y, tab width, content x.
SIZES = [(1120, 62, 140, 220, 342), (640, 44, 135, 40, 116)]


def element(page, shot):
    from playwright.sync_api import expect

    dialog = page.locator(".mx_UserSettingsDialog")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    account, help_tab = tabs.first, tabs.last
    panel = dialog.locator(".mx_TabbedView_tabPanelContent")
    disclosure = dialog.locator(".mx_HelpUserSettingsTab_accessTokenDetails")
    for width, x, y, size, left in SIZES:
        page.set_viewport_size({"width":width, "height":740})
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        expect(account).to_have_attribute("aria-selected", "true")
        expect(help_tab).to_have_text(HELP)
        account.press("End")
        expect(help_tab).to_be_focused()
        expect(account).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Enter")
        expect(help_tab).to_have_attribute("aria-selected", "true")
        expect(disclosure).to_be_visible()
        assert not disclosure.evaluate("el => el.parentElement.open")
        expect(help_tab).to_have_css("width", f"{size}px")
        box = help_tab.bounding_box()
        assert tabs.count() == 12
        assert [box[k] for k in ("x", "y", "width", "height")] == [x, y + 440, size, 40], box
        content = panel.bounding_box()
        assert content["x"] == left, content
        shot(f"help-tabs-{width}")
        disclosure.scroll_into_view_if_needed()
        assert panel.evaluate("el => el.scrollTop") > 0
        assert help_tab.bounding_box() == box
        help_tab.press("ArrowDown")
        expect(account).to_be_focused()
        expect(help_tab).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Space")
        expect(account).to_have_attribute("aria-selected", "true")
        help_tab.click()
        expect(disclosure).to_be_visible()
        assert panel.evaluate("el => el.scrollTop") == 0
        assert not disclosure.evaluate("el => el.parentElement.open")
        dialog.get_by_role("button", name="Close dialog", exact=True).click()
        expect(dialog).to_be_hidden()
        print(f"PASS: Element {width}, Help {box}, scroll panel {content}. "
              "End, Enter, Down, Space and click returned to the top.", flush=True)


def run(desktop, root, server, until, cleanup):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    feed = ReleaseFeed(cleanup, server, "v0.0.0")
    config = root / "alice" / "config"
    config.mkdir(parents=True)
    (config / "config.json").write_text(json.dumps({
        "update_feed_url": feed.url, "bug_report_endpoint_url": "local",
        "terms_and_conditions_links": [{"text":f"Terms {i}", "url":server + f"/terms/{i}"} for i in range(5)],
    }))
    app = desktop()
    app.login()
    until("automatic update check", lambda: feed.requests == ["v0.0.0"])

    def key(combo, name):
        app.xdo("key", combo)
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")), 6)

    def click(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    def selected(name):
        tabs = json.loads(app.accessible_controls("--tabs"))
        assert [label for label, active, *_ in tabs if active] == [name], tabs
        assert len(tabs) == 11 and tabs[-1][0] == HELP
        assert all(tab[2:] == [x, y + 40*i, size, 40] for i, tab in enumerate(tabs)), tabs

    def concealed():
        app.button_bounds(REVEAL)
        assert COPY not in json.loads(app.accessible_controls())
        selected(HELP)

    for width, x, y, size, left in SIZES:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        app.press_button("Quick settings")
        app.press_button("All settings")
        app.button_bounds(HELP)
        key("End", HELP)
        selected("Account")
        key("Return", BACK)
        top = app.button_bounds(CHECK)
        assert top[0] == left and top[2] == (638 if width == 1120 else 466), top
        concealed()
        app.xdo("mousemove", "--window", app.window, 1, 1)
        app.run("import", "-window", app.window, str(output / f"chatrix-help-tabs-{width}.png"))
        app.xdo("mousemove", "--window", app.window, left + 40, 480, "click", "--repeat", 10, 5)
        assert app.button_bounds(CHECK)[1] < top[1]
        selected(HELP)
        key("shift+Tab", HELP)
        key("Down", "Account")
        selected(HELP)
        key("space", "Account")
        selected("Account")
        click(HELP)
        assert app.button_bounds(CHECK) == top
        selected(HELP)
        key("Return", "Back to chat")
        selected("Account")
        app.xdo("key", "Return")
        app.button_bounds("Quick settings")
        key("ctrl+slash", BACK)
        key("shift+Tab", "Keyboard")
        key("End", HELP)
        key("space", BACK)
        assert app.button_bounds(CHECK) == top
        selected(HELP)
        print(f"PASS: Chatrix {width}, Help {app.button_bounds(HELP)}, update button {top}. "
              "All settings, Back, Ctrl+/, keyboard and pointer switches reset scroll.", flush=True)
        feed.rejected.clear()
        feed.tag, feed.hold = None, Event()
        try:
            count = len(feed.requests)
            app.press_button(CHECK)
            until("pending manual check", lambda: len(feed.requests) == count + 1, 5)
            app.button_bounds("Checking for updates…")
            click("Sidebar")
            selected("Sidebar")
            click(HELP)
            assert app.button_bounds(CHECK) == top
        finally:
            feed.hold.set()
            feed.hold = None
        assert feed.rejected.wait(5)
        # Wait for the new page to render again before Check clears any error.
        app.press_button("Copy versions")
        until("copy notice", lambda: "Versions copied" in app.accessible_controls("--status"))
        assert "Update check failed" not in app.accessible_controls("--status")
        feed.tag = "v99.0.0"
        app.press_button(CHECK)
        app.button_bounds("View release 99.0.0")
        selected(HELP)
        assert "Update check failed" not in app.accessible_controls("--status")
        click("Appearance")
        selected("Appearance")
        click(HELP)
        assert app.button_bounds(CHECK) == top
        assert "View release 99.0.0" not in json.loads(app.accessible_controls())
        assert "Versions copied" not in app.accessible_controls("--status")
        app.press_button("Back to chat")
        app.button_bounds("Quick settings")
        print(f"PASS: {width}, switched during an update check. Its late 503 stayed off the new "
              "page. Leaving cleared the new release link and copy notice.", flush=True)

    # About reads local data. Queue it behind a pending session list request
    # from the previous dialog to exercise the shared account request lock.
    app.open_settings()
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        app.press_button("Sessions")
        until("pending sessions", lambda: "Working…" in json.loads(app.accessible_controls("--status")))
        click("Account")
        app.press_button("Back to chat")
        app.open_settings()
        click(HELP)
        until("pending Help details", lambda: "Working…" in json.loads(app.accessible_controls("--status")), 5)
        selected(HELP)
        for name in (BACK, "Back to chat", "Sidebar"):
            assert app.accessible_controls("--can-press", name).strip() == "true", name
        assert app.accessible_controls("--can-press", "Sessions").strip() == "false"
        click("Sidebar")
        selected("Sidebar")
        assert "Working…" in json.loads(app.accessible_controls("--status"))
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    until("Help read completed", lambda: app.accessible_controls("--can-press", HELP).strip() == "true")
    selected("Sidebar")
    assert CHECK not in json.loads(app.accessible_controls())
    print("PASS: Help allowed both Back actions and Sidebar during a pending account read. "
          "Sessions waited for the reply, which left Sidebar selected.", flush=True)

    # No screenshots, OCR, text dumps or clipboard reads beyond this point.
    click(HELP)
    concealed()
    for action, back in [("Sidebar", HELP), (CACHE, "Cancel"), ("Debug logs", "Back to Help")]:
        app.press_button(REVEAL)
        app.button_bounds(COPY)
        app.press_button(action)
        app.button_bounds(back)
        if action == "Sidebar":
            selected(action)
        else:
            assert not json.loads(app.accessible_controls("--tabs"))
            assert back in json.loads(app.accessible_controls("--focused"))
        app.press_button(back)
        concealed()
        assert BACK in json.loads(app.accessible_controls("--focused"))
    app.press_button(REVEAL)
    app.button_bounds(COPY)
    app.press_button("Back to chat")
    app.open_settings()
    click(HELP)
    concealed()
    print("PASS: tab switch, cache cancellation, Back to Help and closing settings all concealed "
          "the disclosure. Only the Help page showed the settings tabs during review.", flush=True)

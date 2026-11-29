"""Capture the installed Element Desktop against the disposable Synapse fixture."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright


def capture(root, output):
    server = os.environ["CHATRIX_TEST_SERVER"]
    assert server.startswith("http://127.0.0.1:")
    login = Request(server + "/_matrix/client/v3/login", json.dumps({
        "type": "m.login.password", "identifier": {"type": "m.id.user", "user": "alice"},
        "password": "chatrix-test-password", "initial_device_display_name": "Element reference",
    }).encode(), {"Content-Type": "application/json"})
    with urlopen(login, timeout=15) as response:
        session = json.load(response)
    profile = root / "profile"
    config = root / "config.json"
    config.write_text(json.dumps({
        "default_server_config": {"m.homeserver": {"base_url": server, "server_name": "chatrix.test"}},
        "force_verification": False, "default_theme": "dark", "disable_guests": True,
        "show_labs_settings": True, "setting_defaults": {"analyticsOptIn": False},
    }))
    env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / "config"),
               XDG_DATA_HOME=str(root / "data"), XDG_CACHE_HOME=str(root / "cache"))
    env.pop("WAYLAND_DISPLAY", None)
    with (output / "element.log").open("w") as log:
        # The disposable X session has no keyring. Element would otherwise wait
        # for its native first-launch storage consent dialog before loading a page.
        proc = subprocess.Popen(["element-desktop", f"--config={config}", "--storage-mode=force-plaintext",
                                 f"--profile-dir={profile}", "--user-data-dir=" + str(profile),
                                 "--remote-debugging-port=0", "--ozone-platform=x11", "--force-device-scale-factor=1"],
                                env=env, stdout=log, stderr=log)
        try:
            with sync_playwright() as playwright:
                portfile = profile / "DevToolsActivePort"
                for _ in range(200):
                    if portfile.exists(): break
                    assert proc.poll() is None, "Element exited; see element.log"
                    time.sleep(0.1)
                port, socket = portfile.read_text().splitlines()[:2]
                browser = playwright.chromium.connect_over_cdp(f"ws://127.0.0.1:{port}{socket}", timeout=20000)
                context = browser.contexts[0]
                page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=30000)
                page.wait_for_url("vector://**", timeout=30000)
                page.set_viewport_size({"width": 1120, "height": 740})
                # Same session keys as Element's own Playwright login fixture.
                page.evaluate("values => { for (const [k,v] of Object.entries(values)) localStorage.setItem(k,v) }", {
                    "mx_hs_url": server, "mx_user_id": session["user_id"], "mx_device_id": session["device_id"],
                    "mx_access_token": session["access_token"], "mx_has_access_token": "true",
                    "mx_has_pickle_key": "false", "mx_is_guest": "false", "mx_local_settings": json.dumps({
                        "language": "en", "theme": "dark", "use_system_theme": False,
                        "useSystemFont": True, "systemFont": "Noto Sans",
                    }),
                })
                page.reload()
                try:
                    page.locator(".mx_LeftPanel").wait_for(timeout=45000)
                    def shot(name):
                        later = page.get_by_role("button", name="Later", exact=True)
                        if later.is_visible():
                            later.click()
                        if page.get_by_text("Introducing Sections", exact=True).is_visible():
                            page.get_by_role("button", name="Ok", exact=True).evaluate_all(
                                "buttons => buttons.forEach(button => button.click())")
                        page.evaluate("document.fonts.ready.then(() => true)")
                        page.screenshot(path=str(output / f"element-{name}.png"), animations="disabled")
                        print(f"Captured Element {name}", flush=True)
                    page.evaluate("location.hash = '/home'")
                    page.locator(".mx_HomePage").wait_for()
                    shot("home")
                    page.evaluate("id => location.hash = '/room/' + id", os.environ["CHATRIX_TEST_ROOM"])
                    page.get_by_role("button", name="Room info", exact=True).first.wait_for()
                    shot("room")
                    page.get_by_role("button", name="Room info", exact=True).first.click()
                    panel = page.locator(".mx_RightPanel")
                    panel.get_by_role("menuitem", name="People").wait_for()
                    shot("details")
                    panel.get_by_role("menuitem", name="People").click()
                    panel.get_by_text("bob", exact=True).first.click()
                    panel.get_by_text("@bob:chatrix.test", exact=True).first.wait_for()
                    shot("profile")
                    page.get_by_role("button", name="User menu").first.click()
                    page.get_by_role("menuitem", name="All settings", exact=True).click()
                    page.locator(".mx_UserSettingsDialog").wait_for()
                    shot("settings")
                except Exception:
                    page.screenshot(path=str(output / "element-failure.png"))
                    print(page.locator("body").inner_text()[:2500])
                    raise
        finally:
            proc.terminate()
            proc.wait(timeout=20)


if __name__ == "__main__":
    assert shutil.which("element-desktop")
    output = Path(os.environ.get("CHATRIX_TEST_ARTIFACTS") or tempfile.mkdtemp(prefix="element-reference-"))
    output.mkdir(parents=True, exist_ok=True)
    print("Reference output:", output, flush=True)
    with tempfile.TemporaryDirectory(prefix="element-fixture-") as tmp:
        capture(Path(tmp), output)

"""Change Element's account provisioning preference from both clients."""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from session_record_journey import account_data


def discovered_login(member, server):
    class Discovery(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/.well-known/matrix/client":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"m.homeserver":{"base_url":server}, "m.integrations":{"managers":[
                {"ui_url":"https://unused.example"}, {"api_url":"https://fern.example/manager"},
                {"api_url":"https://later.example"},
            ]}}).encode())
    with ThreadingHTTPServer(("127.0.0.1", 0), Discovery) as discovery:
        thread = Thread(target=discovery.serve_forever, daemon=True)
        thread.start()
        try:
            member.login(server=f"http://127.0.0.1:{discovery.server_port}")
        finally:
            discovery.shutdown()
            thread.join()


def element(page, session):
    from playwright.sync_api import expect

    requests = []
    def manager(route):
        path = urlsplit(route.request.url).path
        requests.append(path)
        if path == "/register":
            route.fulfill(json={"scalar_token":"garden"})
        elif path == "/account":
            route.fulfill(json={"user_id":session["user_id"]})
        else:
            query = parse_qs(urlsplit(route.request.url).query)
            assert query["room_id"] == [os.environ["CHATRIX_TEST_ROOM"]]
            route.fulfill(content_type="text/html", body="<p>Garden integrations</p>")
    page.context.route("https://manager.example/**", manager)
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Security & Privacy", exact=True).first.click()
    expect(dialog.get_by_text("(manager.example)", exact=True).first).to_be_visible()
    toggle = dialog.get_by_role("switch", name="Enable the integration manager", exact=True)
    expect(toggle).to_be_checked()
    dialog.get_by_text("Enable the integration manager", exact=True).click()
    expect(toggle).not_to_be_checked()
    page.keyboard.press("Escape")
    info = page.get_by_text("Extensions", exact=True).first
    if not info.is_visible():
        page.get_by_role("button", name="Room info", exact=True).first.click()
    info.click()
    add = page.locator(".mx_ExtensionsCard").get_by_role("button", name="Add extensions", exact=True)
    add.click()
    disabled = page.locator(".mx_IntegrationsDisabledDialog")
    expect(disabled).to_be_visible()
    disabled.get_by_role("button", name="OK", exact=True).click()
    assert not requests, requests
    Path(os.environ["CHATRIX_DISABLED_CHECK"]).touch()
    for _ in range(300):
        if account_data(os.environ["CHATRIX_TEST_SERVER"], session, EVENT).get("enabled") is True:
            break
        time.sleep(.2)
    else:
        raise AssertionError("Chatrix did not enable the manager")
    add.click()
    expect(page.frame_locator("iframe[title='Integration manager']").get_by_text("Garden integrations")).to_be_visible(timeout=30000)
    assert "/register" in requests and "/account" in requests and "/ui" in requests
    print("PASS: Element's disabled dialog made no manager request. After Chatrix enabled provisioning, Element registered, checked the account and displayed the room's integration manager.", flush=True)


EVENT = "im.vector.setting.integration_provisioning"


def run(member, server, until, open_element, other_device):
    session = member.session()["session"]
    x, y, _, h = json.loads(member.accessible_controls("--bounds", "Send message"))
    member.xdo("mousemove", "--window", member.window, x - 40, y + h // 2, "click", 1, "type", "Dahlia")
    def privacy():
        member.xdo("key", "ctrl+comma")
        member.press_button("Security & Privacy")
    def restart():
        member.xdo("key", "alt+F4")
        assert member.app.wait(timeout=15) == 0
        member.start()
        member.see("Dahlia", left=440)
    def sees_host(device, host):
        # Tesseract sometimes drops thin full stops in the settings font.
        until(f"{device.name}: {host}", lambda: any(
            word["text"].lower().replace(".", "") == host.replace(".", "")
            for word in device.words(enlarged=True)))
    privacy()
    on = "Enable the integration manager: on"
    off = "Enable the integration manager: off"
    assert on in json.loads(member.accessible_controls())
    sees_host(member, "fern.example")
    def manager(key, ui, api):
        return {"id":key, "content":{"type":"m.integration_manager", "url":ui, "data":{"api_url":api}}}
    account_widgets = {
        "first":manager("Zebra", "https://willow.example", "https://willow.example"),
        "second":manager("apple", "https://manager.example/ui", "https://manager.example"),
        "empty":{"content":{"type":"m.integration_manager"}},
    }
    account_data(server, session, "m.widgets", account_widgets)
    sees_host(member, "manager.example")
    checked = member.data / "disabled-check"
    peer = open_element("--integration-provisioning", CHATRIX_DISABLED_CHECK=str(checked))
    def disabled():
        assert peer.poll() is None, "Element stopped before checking the disabled manager"
        return checked.exists()
    until("Element disabled the manager", disabled, timeout=90)
    until("Element opt-out reached Chatrix", lambda: off in json.loads(member.accessible_controls()))
    account_data(server, session, EVENT, {"enabled":False, "garden":{"preserve":True}})
    restart()
    privacy()
    sees_host(member, "manager.example")
    member.press_button(off)
    until("Chatrix enabled provisioning", lambda: account_data(server, session, EVENT) == {"enabled":True, "garden":{"preserve":True}})
    assert peer.wait(timeout=55) == 0
    account_data(server, session, "m.widgets", {})
    sees_host(member, "fern.example")
    member.press_button("Back to chat")
    member.see("Dahlia", left=440)
    config = member.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    config.write_text(json.dumps(deployment))
    restart()
    privacy()
    assert {on, off}.isdisjoint(json.loads(member.accessible_controls()))
    print("PASS: Chatrix restored Element's opt-out across restart, enabled the manager without replacing another account field and hid the control when widgets were disabled.", flush=True)
    other = other_device()
    other.sign_in()
    def inspect():
        other.xdo("key", "ctrl+comma")
        other.press_button("Security & Privacy")
    inspect()
    sees_host(other, "scalar.vector.im")
    for api_url, ui_url, expected in [
        ("https://api.example/api", "https://orchard.example/ui", "orchard.example"),
        (None, None, "configured"),
    ]:
        (other.config / "config.json").write_text(json.dumps({"integrations_rest_url":api_url, "integrations_ui_url":ui_url}))
        other.xdo("key", "alt+F4")
        assert other.app.wait(timeout=15) == 0
        other.start()
        other.see("Encrypted")
        inspect()
        sees_host(other, expected)
        if api_url:
            sees_host(other, "api.example")
    print("PASS: account widget IDs selected the same manager in Element and Chatrix. Removing the account entries restored homeserver discovery after its endpoint went offline. A different device displayed the deployment default, configured UI and API hosts, and explicit no-manager state.", flush=True)

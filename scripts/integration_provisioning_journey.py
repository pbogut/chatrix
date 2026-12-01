"""Change Element's account provisioning preference from both clients."""
import json
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from session_record_journey import account_data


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


def run(member, server, until, open_element):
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
    privacy()
    on = "Enable the integration manager: on"
    off = "Enable the integration manager: off"
    assert on in json.loads(member.accessible_controls())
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
    member.press_button(off)
    until("Chatrix enabled provisioning", lambda: account_data(server, session, EVENT) == {"enabled":True, "garden":{"preserve":True}})
    assert peer.wait(timeout=55) == 0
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

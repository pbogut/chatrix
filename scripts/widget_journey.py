"""Publish custom widget state from the composer and read it in Element."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def element(page):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    page.get_by_role("button", name="Room info", exact=True).first.click()
    page.get_by_text("Extensions", exact=True).first.click()
    cards = page.locator(".mx_ExtensionsCard")
    expect(cards.get_by_text("Custom", exact=True)).to_have_count(2)
    print("PASS: Element listed both Chatrix widgets under Room info > Extensions for another member.", flush=True)


def run(app, server, until, open_element, other_device):
    room = app.selected()
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"]}
    def widgets():
        with urlopen(Request(server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state", headers=headers)) as response:
            return {e["state_key"]: e["content"] for e in json.load(response)
                    if e["type"] == "im.vector.modular.widgets" and e["content"].get("url")}
    def command(device, text):
        x, y, _, h = json.loads(device.accessible_controls("--bounds", "Send message"))
        device.xdo("mousemove", "--window", device.window, x - 40, y + h // 2, "click", 1, "key", "ctrl+a")
        device.xdo("type", text)
        device.press_button("Send message")
    app.click("Close", left=800)
    command(app, "/addwidget file:///tmp/local-widget")
    app.see("HTTPS", left=440)
    assert not widgets()
    url = "https://widgets.example/garden"
    command(app, "/addwidget " + url)
    until("first widget published", lambda: len(widgets()) == 1)
    command(app, '/addwidget <iframe title="Planting" src="https://widgets.example/plant?a=1&amp;b=2"></iframe>')
    until("iframe published as a second widget", lambda: len(widgets()) == 2)
    saved = widgets()
    assert {v["url"] for v in saved.values()} == {url, "https://widgets.example/plant?a=1&b=2"}
    assert all(v["type"] == "m.custom" and v["name"] == "Custom" and v["data"] == {} for v in saved.values())
    peer = open_element("--widgets")
    bob = other_device()
    bob.sign_in()
    command(bob, "/addwidget " + url)
    bob.see("role", left=440)
    assert widgets() == saved
    assert peer.wait(timeout=120) == 0
    command(app, "/addwidget")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    config = app.config / "config.json"
    settings = json.loads(config.read_text()) if config.exists() else {}
    settings.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    config.write_text(json.dumps(settings))
    app.start()
    app.see("Encrypted")
    command(app, "/addwidget " + url)
    app.see("disabled", left=440)
    assert widgets() == saved
    print("PASS: a URL and an iframe created distinct widget state. An unsupported URL, a member without permission and a deployment with widgets disabled left both definitions intact.", flush=True)

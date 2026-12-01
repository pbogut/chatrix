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
    for device in (bob, app):
        device.press_button("Room info: Encrypted workshop")
        device.press_button("Extensions")
        device.see("Custom", left=800)
    assert not any(name.startswith("Remove Custom ") for name in json.loads(bob.accessible_controls()))
    target = next(i for i, widget in saved.items() if widget["url"] == url)
    remove = "Remove Custom " + target
    app.press_button(remove)
    app.press_button("Cancel removal")
    assert widgets() == saved
    app.press_button(remove)
    # Replace the definition while its removal question is on screen.
    path = "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state/im.vector.modular.widgets/" + quote(target, safe="")
    changed = {**saved[target], "name":"Rose"}
    with urlopen(Request(server + path, json.dumps(changed).encode(), {**headers, "Content-Type":"application/json"}, method="PUT")):
        pass
    app.see("Rose", left=800)
    assert "Confirm removal" not in json.loads(app.accessible_controls())
    bob.see("Rose", left=800)
    app.press_button("Remove Rose " + target)
    app.press_button("Confirm removal")
    del saved[target]
    until("only the chosen definition was removed", lambda: widgets() == saved)
    until("peer's open card updated", lambda: "Rose" not in [w["text"] for w in bob.words(region=(800,1120))])
    print("PASS: Extensions showed both widgets to the member without removal controls. Cancelling preserved the definition. Replacing it cancelled a stale confirmation. Removing the replacement kept the other widget.", flush=True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    config = app.config / "config.json"
    settings = json.loads(config.read_text()) if config.exists() else {}
    settings.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    config.write_text(json.dumps(settings))
    app.start()
    app.see("Encrypted")
    until("restored info card", lambda: "Files" in json.loads(app.accessible_controls()))
    assert "Extensions" not in json.loads(app.accessible_controls())
    command(app, "/addwidget " + url)
    app.see("disabled", left=440)
    assert widgets() == saved
    print("PASS: a URL and an iframe created distinct widget state. An unsupported URL, a member without permission and a deployment with widgets disabled could not add another widget.", flush=True)

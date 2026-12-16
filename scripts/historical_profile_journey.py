"""Compare the sender's old room profile, their thread profile and membership notices."""
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data

LABEL = "Show current profile picture and name for users in message history"
KEY = "useOnlyCurrentProfiles"


def element(page):
    from playwright.sync_api import expect
    dialog = page.locator(".mx_UserSettingsDialog")
    def preferences():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog.get_by_text("Preferences", exact=True).first.click()
    message = page.locator(".mx_EventTile").filter(has=page.get_by_text("Marigold", exact=True)).first
    sender = message.locator(".mx_DisambiguatedProfile").first
    expect(sender).to_have_text("Fern")
    Path(os.environ["CHATRIX_PROFILE_READY"]).touch()
    expect(sender).to_have_text("Sorrel", timeout=60000)
    preferences()
    toggle = dialog.get_by_role("switch", name=LABEL)
    expect(toggle).to_be_checked()
    dialog.get_by_text(LABEL, exact=True).click()
    expect(toggle).not_to_be_checked()
    page.keyboard.press("Escape")
    # EventTile reads the sender setting when it rebuilds its view model.
    page.evaluate("location.hash = '/home'")
    page.locator(".mx_HomePage").wait_for()
    page.evaluate("id => location.hash = '/room/' + id", os.environ["CHATRIX_TEST_ROOM"])
    expect(sender).to_have_text("Fern")
    preferences()
    Path(os.environ["CHATRIX_PROFILE_READY"] + "-historical").touch()
    expect(toggle).to_be_checked(timeout=180000)
    page.keyboard.press("Escape")
    page.evaluate("location.hash = '/home'")
    page.locator(".mx_HomePage").wait_for()
    page.evaluate("id => location.hash = '/room/' + id", os.environ["CHATRIX_TEST_ROOM"])
    expect(sender).to_have_text("Sorrel")
    print("PASS: Element changed Marigold from Sorrel to Fern and restored Sorrel after the Chatrix account reset.", flush=True)


def run(app, server, until, open_element):
    app.click("DM", left=70, right=438)
    session = app.session()["session"]
    blue, pink = (42, 191, 206), (237, 74, 163)
    def room_profile(name, color, message="Marigold"):
        body = app.see(message, left=440, right=800)
        x, y = int(body["left"]), int(body["top"])
        # Modern uses the full gutter until opening the thread narrows the room.
        left, top = (x - 57, y - 38) if x >= 522 else (x - 41, y - 25)
        return app.color_area(color, f"32x32+{left}+{top}") > 300 and any(
            r["text"].strip(".,:") == name and y - 32 < int(r["top"]) < y
            for r in app.words(region=(440, 798)))
    until("initial room name and picture", lambda: room_profile("Fern", blue))
    def find_dm(name):
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", name)
        until("only the DM matches " + name, lambda:
              "Open Workshop DM" in (labels := json.loads(app.accessible_controls()))
              and "Open Encrypted workshop" not in labels)
        app.xdo("key", "Escape")
        until("picker closed", lambda: "Close room switcher" not in json.loads(app.accessible_controls()))
    find_dm("fErN")
    app.enable_device_tools()
    app.press_button("Room info")
    app.press_button("Threads")
    app.click("Alder", left=800)
    app.see("Thyme", left=800)
    app.type_message("HistoryDraft", left=440, right=790)
    ready = app.config / "profile-ready"
    peer = open_element("--historical-profiles", CHATRIX_TEST_ROOM=app.selected(), CHATRIX_PROFILE_READY=str(ready))
    until("Element saw Fern before the rename", ready.exists, timeout=120)
    def api(method, path, body=None, token=None):
        req = Request(server + "/_matrix/client/v3/" + path, method=method,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type":"application/json", **({"Authorization":"Bearer " + token} if token else {})})
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    bob = api("POST", "login", {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                                "password":"chatrix-test-password"})["access_token"]
    member = "rooms/" + quote(app.selected(), safe="") + "/state/m.room.member/%40bob%3Achatrix.test"
    image = api("GET", "rooms/" + quote(os.environ["CHATRIX_TEST_ROOM"], safe="") + "/state/m.room.avatar/", token=bob)["url"]
    api("PUT", member, {**api("GET", member, token=bob), "displayname":"Sorrel", "avatar_url":image}, bob)
    settings = "im.vector.web.settings"
    until("Element account setting", lambda: account_data(server, session, settings).get(KEY) is False, timeout=120)
    until("profile when the event was sent", lambda: room_profile("Fern", blue))
    find_dm("sOrReL")
    print("PASS: Ctrl+K found Workshop DM by Fern, then by Sorrel after the rename while historical messages still showed Fern.", flush=True)
    app.see("Sorrel", left=800)
    x, y, w, h = app.button_bounds("View sender profile: Sorrel", 800, 1120)
    until("current thread picture", lambda: app.color_area(pink, f"{w}x{h}+{x}+{y}") > 600)
    def change(label):
        app.xdo("key", "ctrl+comma")
        app.press_button("Preferences")
        app.press_button(label)
        app.press_button("Back to chat")
    def explorer(scope, value, expected):
        app.press_button("Quick settings")
        app.press_button("Developer tools")
        app.press_button("Settings explorer")
        app.press_button(KEY)
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
        until("historical-profile explorer value", lambda: "Value: " + str(expected).lower() in json.loads(app.accessible_controls("--status")))
        app.press_button("Close")
    explorer("Device", "true", True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("device kept current profile after restart", lambda: room_profile("Sorrel", pink))
    notice = app.see("display", left=440, right=800)
    assert app.color_area(blue, f"24x22+518+{int(notice['top'])-4}") > 50
    assert account_data(server, session, settings)[KEY] is False
    app.see("HistoryDraft", left=440)
    change("Use account current profiles")
    until("room inherited historical profiles", lambda: room_profile("Fern", blue))
    until("Element reopened the historical message", lambda: Path(str(ready) + "-historical").exists())
    explorer("Account", "null", True)
    until("restored default", lambda: room_profile("Sorrel", pink))
    assert KEY not in account_data(server, session, settings)
    assert peer.wait(timeout=60) == 0
    print("PASS: the room alternated between Fern's blue picture and Sorrel's pink one. The thread kept Sorrel and the earlier membership event kept its blue picture. Restart preserved the device override and draft.", flush=True)
    room = quote(app.selected(), safe="")
    events = api("GET", f"rooms/{room}/messages?dir=b&limit=100", token=bob)["chunk"]
    target = next(e["event_id"] for e in events if e["content"].get("body") == "Saffron")
    app.run(app.app.args[0], f"https://matrix.to/#/{room}/" + quote(target, safe=""))
    app.see("live", left=440)
    until("distant event with current profiles", lambda: room_profile("Sorrel", pink, "Saffron"))
    change("Show current profiles on this device: on")
    until("member profile from the event context", lambda: room_profile("Juniper", blue, "Saffron"))
    app.see("HistoryDraft", left=440)
    print("PASS: opening Saffron by permalink showed Sorrel in pink. Historical profiles showed Juniper in blue, with both membership changes outside the loaded range.", flush=True)

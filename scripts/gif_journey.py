"""Compare GIF playback in a room and thread with Element's autoplay setting."""
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

from session_record_journey import account_data


def element(page):
    from playwright.sync_api import expect
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Preferences", exact=True).first.click()
    switch = dialog.get_by_role("switch", name="Autoplay GIFs", exact=True)
    expect(switch).not_to_be_checked()
    dialog.get_by_text("Autoplay GIFs", exact=True).click()
    expect(switch).to_be_checked()
    expect(switch).not_to_be_checked(timeout=180000)
    print("PASS: Element's open Preferences saw the GIF autoplay reset from Chatrix.", flush=True)


def colors_in(window, colors, crop):
    raw = subprocess.check_output(["import", "-window", window.window, "-crop", crop,
                                  "-resize", "25%", "-depth", "8", "rgb:-"], env=window.env)
    # Synapse may encode the still thumbnail as JPEG.
    def matches(color):
        r, g, b = bytes.fromhex(color[1:])
        return sum(abs(x-r) < 6 and abs(y-g) < 6 and abs(z-b) < 6
                   for x, y, z in zip(raw[::3], raw[1::3], raw[2::3])) > 25
    return {color for color in colors if matches(color)}


def check_playback(app, until, playing, colors, crop):
    try:
        # The homeserver chooses which frame to use for its still thumbnail.
        frame = until("GIF visible in " + crop, lambda: colors_in(app, colors, crop))
        assert len(frame) == 1
        if playing:
            until("frame changed in " + crop, lambda: bool(colors_in(app, colors, crop) - frame))
        else:
            end = time.monotonic() + 1.4
            while time.monotonic() < end:
                assert colors_in(app, colors, crop) == frame, (colors, crop)
            return frame
    except AssertionError:
        app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "gif-failure.png"))
        raise


def run(app, server, until, open_element):
    app.click("DM", left=70, right=438)
    room, session = app.selected(), app.session()["session"]
    token = {"Authorization": "Bearer " + session["access_token"]}
    def post(path, payload, mime, method):
        req = Request(server + path, payload, {**token, "Content-Type": mime}, method=method)
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    def image(transaction, colors, root=None):
        gif = subprocess.check_output(["magick", "-delay", "45", "-size", "56x56",
                                      "xc:" + colors[0], "xc:" + colors[1], "-loop", "0", "gif:-"])
        uri = post("/_matrix/media/v3/upload", gif, "image/gif", "POST")["content_uri"]
        event = {"msgtype":"m.image", "body":transaction, "url":uri,
                 "info":{"mimetype":"image/gif", "w":56, "h":56, "size":len(gif)}}
        if root:
            event["m.relates_to"] = {"rel_type":"m.thread", "event_id":root, "is_falling_back":True,
                                      "m.in_reply_to":{"event_id":root}}
        return post("/_matrix/client/v3/rooms/" + quote(room, safe="") + "/send/m.room.message/" + transaction,
                    json.dumps(event).encode(), "application/json", "PUT")["event_id"]
    room_colors = ["#324dea", "#f14279"]
    thread_colors = ["#dc9f21", "#3ed179"]
    root = image("Iris", room_colors)
    reply = image("Clover", thread_colors, root)
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    app.button_bounds("Developer mode: on")
    app.press_button("Close")
    app.type_message("IrisDraft", left=440)
    app.press_button("Room info")
    app.press_button("Threads")
    app.click("Iris", left=800)
    app.xdo("mousemove", "--window", app.window, 25, 30)
    # Short threads sit just above the composer. Include the whole reply image.
    regions = [(room_colors, "350x570+440+65"), (thread_colors, "300x570+810+100")]
    def playback(playing, checks=regions):
        for colors, crop in checks:
            check_playback(app, until, playing, colors, crop)
    def choose(label):
        app.open_settings()
        app.press_button("Preferences")
        app.press_button(label)
        app.press_button("Back to chat")
    def explorer(scope, value, expected):
        assert account_data(server, session, "im.vector.web.settings").get("developerMode") is True
        app.press_button("Quick settings")
        app.press_button("Developer tools")
        app.press_button("Settings explorer")
        app.press_button("autoplayGifs")
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
        until("GIF explorer value", lambda: "Value: " + str(expected).lower() in json.loads(app.accessible_controls("--status")))
        app.press_button("Close")
    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.see("IrisDraft", left=440)
    playback(False)
    control = "Open image: Clover"
    x, y, w, h = json.loads(app.accessible_controls("--bounds", control))
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
    playback(True, regions[1:])
    playback(False, regions[:1])
    app.xdo("mousemove", "--window", app.window, 25, 30)
    playback(False, regions[1:])
    until("focus reply image", lambda: app.accessible_controls("--focus-if-present", control).strip() == "focused")
    until("accessible image owns focus", lambda: control in json.loads(app.accessible_controls("--focused")))
    playback(True, regions[1:])
    app.xdo("key", "Tab")
    until("Tab left the reply image", lambda: control not in json.loads(app.accessible_controls("--focused")))
    playback(False, regions[1:])
    app.xdo("key", "shift+Tab")
    until("tab returned to reply image", lambda: control in json.loads(app.accessible_controls("--focused")))
    playback(True, regions[1:])
    app.xdo("key", "Tab")
    print("PASS: hovering or tabbing to Clover played its two frames with autoplay off. Moving away or tabbing out restored the still.", flush=True)
    event = "im.vector.web.settings"
    prefs = account_data(server, session, event)
    account_data(server, session, event, {**prefs, "org.example.keep":{"iris":True}})
    peer = open_element("--gif-autoplay", CHATRIX_TEST_ROOM=room)
    until("account opted into GIF playback", lambda: account_data(server, session, event).get("autoplayGifs") is True, timeout=90)
    playback(True)
    app.press_button("Open image: Clover")
    app.press_button("Rotate right")
    crop = "350x350+385+220"
    first = until("rotated thread GIF in viewer", lambda: colors_in(app, thread_colors, crop))
    until("rotated GIF continued playing", lambda: bool(colors_in(app, thread_colors, crop) - first))
    app.xdo("key", "Escape")
    app.see("IrisDraft", left=440)
    print("PASS: the rotated GIF from the thread kept playing in the viewer. Escape restored the room draft.", flush=True)
    explorer("Device", "false", False)
    restart()
    playback(False)
    assert account_data(server, session, event)["autoplayGifs"] is True
    choose("Use account GIF autoplay")
    playback(True)
    explorer("Account", "null", False)
    playback(False)
    assert peer.wait(timeout=30) == 0
    prefs = account_data(server, session, event)
    assert "autoplayGifs" not in prefs and prefs["org.example.keep"] == {"iris":True}
    print("PASS: both timelines showed still previews by default and played both colors after Element opted in. The explorer's device opt-out survived restart with IrisDraft. Resetting the account in the explorer restored both clients' defaults.", flush=True)
    app.type_message("CloverDraft", left=800)
    for caption, event_id in [("Iris", root), ("Clover", reply)]:
        # The root can appear in both panels. Open it by pointer in the room.
        if caption == "Iris":
            app.xdo("mousemove", "--window", app.window, 25, 30)
            # The room uses a 56 px image. Its still thumbnail may be either GIF frame.
            bounds = app.see(caption, left=440, right=800)
            app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 15, int(bounds["top"]) - 20, "click", 1)
        else:
            app.press_button("Open image: Clover")
        app.press_button("Image options")
        app.press_button("Copy link")
        until(caption + " message permalink", lambda: event_id in unquote(app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout))
    app.see("CloverDraft", left=800)
    print("PASS: Image options opened each originating message menu. Both copied links contained the original event ID and the thread draft survived.", flush=True)
    app.press_button("Open image: Clover")
    app.see("alice")
    app.press_button("View image in room")
    # The centered viewer title also reads "Clover". Wait for the room first.
    app.button_bounds("Room info")
    def highlighted():
        caption = app.see("Clover", left=440, right=800)
        crop = f"275x{caption['height']}+480+{caption['top']}"
        return any(app.color_area(color, crop) > 400 for color in [(225,230,236), (38,40,45)])
    until("timestamp highlighted Clover in the room", highlighted)
    app.see("IrisDraft", left=440)
    print("PASS: the thread image named its sender. Its timestamp opened and highlighted Clover in the main timeline beside the saved draft.", flush=True)

"""Pair the two desktop lightboxes on the same four Synapse events."""
import json
import os
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


OUTPUT = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
SIZES = {"Elm": (200, 120), "Ash": (120, 200), "Oak": (1600, 900), "Fir": (900, 1600)}
TOOLS = ["Zoom out", "Zoom in", "Rotate left", "Rotate right", "Download image", "Image options", "Close image"]
SENDER = "View sender profile: bob"


def bounds(path, color="#b75d29"):
    # Trim everything except the painted pixels. A border also handles clipped images.
    geometry = subprocess.check_output(["magick", path, "-alpha", "off", "-fill", "black",
                                        "+opaque", color, "-bordercolor", "black", "-border", "1",
                                        "-format", "%@", "info:"])
    w, h, x, y = map(int, re.fullmatch(rb"(\d+)x(\d+)\+(\d+)\+(\d+)", geometry).groups())
    return x - 1, y - 1, w, h


def near(actual, expected, tolerance=2):
    return all(abs(a - b) <= tolerance for a, b in zip(actual, expected, strict=True))


def marker(path):
    x, y, w, h = bounds(path, "#20bf60")
    return x + w // 2, y + h // 2


def gestures(path, capture, pointer, activate, name):
    original = bounds(path)
    x, y = marker(path)
    w, _ = SIZES[name]
    activate("Zoom in")
    capture("step", lambda box: abs(box[2] - original[2] - w / 10) <= 2)
    activate("Zoom out")
    capture("out", lambda box: near(box, original))
    pointer(x, y, "click", 4)
    wheel = capture("wheel", lambda box: abs(box[2] - original[2] - w * 0.30) <= 2)
    assert near(marker(wheel), (x, y))
    # Give Electron a frame to enter drag mode and another before releasing.
    pointer(x, y, "mousedown", 1, "sleep", "0.08", "mousemove_relative", "--", 85, -35, "sleep", "0.08", "mouseup", 1)
    left = bounds(wheel)[0]
    dragged = capture("drag", lambda box: box[0] > left + 80)
    assert near(marker(dragged), (x + 85, y - 35))
    pointer(x + 85, y - 35, "click", 1)
    capture("reset", lambda box: near(box, original))
    pointer(x, y, "click", 1)
    enlarged = capture("click", lambda box: abs(box[2] - (w * 2 if name == "Elm" else w)) <= 2)
    assert near(marker(enlarged), (x, y))
    pointer(x, y, "click", 1)
    capture("fit", lambda box: near(box, original))
    if name == "Elm":
        pointer(560, 401, "click", 1)
        capture("enlarged", lambda box: near(box[2:], (400, 240)))
    activate("Rotate right")
    turned = capture("right", lambda box: near(box[2:], (120, 200) if name == "Elm" else (1064, 598)))
    center_y = original[1] + original[3] // 2
    _, _, rw, rh = bounds(turned)
    assert near(marker(turned), (560 + rw / 10, center_y - rh / 10))
    activate("Rotate left")
    upright = capture("upright", lambda box: near(box, original))
    assert near(marker(upright), (x, y))


def measure(client, name, theme, resize, screenshot, pointer, activate, toolbar):
    def capture(step, check):
        path = OUTPUT / f"{client}-{theme}-{name}-{step}.png"
        deadline = time.monotonic() + 8
        while True:
            screenshot(path)
            box = bounds(path)
            if check(box):
                print(path.name, box, marker(path), flush=True)
                return path
            assert time.monotonic() < deadline, (path, box)
            time.sleep(0.1)

    for width in (1120, 640):
        resize(width)
        path = capture(width, lambda box: box[2] > 50 and abs(2 * box[0] + box[2] - width) <= 2
                       and (name not in ("Elm", "Ash") or near(box[2:], SIZES[name])))
        if name == "Elm":
            boxes = toolbar(width)
            print(client, theme, width, "tools:", boxes, flush=True)
            assert len(boxes) == 7
            for i, box in enumerate(boxes):
                assert near(box, [width - 312 + 44*i, 15, 32, 32], 1), box
        if width == 1120 and name in ("Elm", "Fir") and theme == "dark":
            gestures(path, capture, pointer, activate, name)
        if width == 1120 and name == "Ash" and theme == "dark":
            pointer(560, 401, "click", 1)
            capture("enlarged", lambda box: near(box[2:], (240, 400)))
    resize(1120)


def compare():
    for theme in ("dark", "light"):
        for name in SIZES:
            for width in (1120, 640):
                suffix = f"{theme}-{name}-{width}.png"
                pair = [OUTPUT / f"{client}-{suffix}" for client in ("element", "chatrix")]
                subprocess.run(["magick", *pair, "+append", OUTPUT / ("pair-" + suffix)], check=True)
                reference, actual = map(bounds, pair)
                assert near(actual, reference), (suffix, reference, actual)
                assert near(marker(pair[0]), marker(pair[1])), suffix
                corners = subprocess.check_output(["magick", *pair, "-crop", "1x1+0+0", "-depth", "8", "rgb:-"])
                assert corners[:3] == corners[3:], (suffix, corners)
    print("PASS: 16 fitted pictures and their markers matched within 2 px.", flush=True)


def chatrix(app, server, until, open_element):
    app.click("Close", left=800)
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    room = app.selected()
    headers = {}
    route = "/_matrix/client/v3/rooms/" + quote(room, safe="")

    def request(path, data, mime="application/json", method="PUT"):
        req = Request(server + path, data, {**headers, "Content-Type": mime}, method=method)
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    def toolbar(width):
        if width == 1120:
            for label in [SENDER, "View image in room", *TOOLS]:
                until("focus " + label, lambda: label in json.loads(app.accessible_controls("--focused")), 5)
                app.xdo("key", "Tab")
            until("Tab wrapped to the sender", lambda: SENDER in json.loads(app.accessible_controls("--focused")), 5)
            app.xdo("key", "shift+Tab")
            until("Shift+Tab wrapped to Close", lambda: "Close image" in json.loads(app.accessible_controls("--focused")), 5)
        return [app.button_bounds(t) for t in TOOLS]

    login = {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": "bob"},
             "password": "chatrix-test-password"}
    bob = request("/_matrix/client/v3/login", json.dumps(login).encode(), method="POST")
    headers["Authorization"] = "Bearer " + bob["access_token"]
    app.type_message("ViewerDraft", left=440)
    events = {}
    for name, (w, h) in SIZES.items():
        png = subprocess.check_output(["magick", "-size", f"{w}x{h}", "xc:#b75d29", "-fill", "#20bf60",
                                       "-draw", f"rectangle {w*2//5-10},{h*2//5-10} {w*2//5+9},{h*2//5+9}", "png:-"])
        uri = request("/_matrix/media/v3/upload", png, "image/png", "POST")["content_uri"]
        event = {"msgtype": "m.image", "body": name, "url": uri,
                 "info": {"w": w, "h": h, "mimetype": "image/png", "size": len(png)}}
        events[name] = request(route + "/send/m.room.message/" + name, json.dumps(event).encode())["event_id"]
        for theme in ("dark", "light"):
            source = "Open image: " + name
            app.focus_button(source)
            app.xdo("key", "Return")
            app.button_bounds("Close image")
            measure("chatrix", name, theme,
                    lambda width: app.xdo("windowsize", app.window, width, 740),
                    lambda path: app.run("import", "-window", app.window, str(path)),
                    lambda *args: app.xdo("mousemove", "--window", app.window, *args), app.press_button, toolbar)
            if theme == "light":
                # The caption is not a button. It must not strand Escape outside the viewer.
                until("wide viewer", lambda: app.button_bounds("Close image")[0] == 1072)
                app.xdo("mousemove", "--window", app.window, 568, 31, "click", 1)
                app.button_bounds("Close image")
            app.xdo("key", "Escape")
            until("Escape restored " + source, lambda: source in json.loads(app.accessible_controls("--focused")))
            app.press_button("Quick settings")
            app.press_button("Theme: " + theme.capitalize())
            app.press_button("Light" if theme == "dark" else "Dark")
            until("theme switch", lambda: app.corner() == ("ffffff" if theme == "dark" else "101317"))
    app.see("ViewerDraft")
    app.press_button("Open image: Fir")
    app.button_bounds(SENDER)
    app.xdo("key", "Return")
    app.button_bounds("Send message to bob")
    app.press_button("Copy Matrix ID")
    until("sender Matrix ID", lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == bob["user_id"])
    app.press_button("Close profile")
    app.see("ViewerDraft")
    print("PASS: Enter on the viewer avatar opened the sender's profile and kept ViewerDraft.", flush=True)
    peer = open_element("--image-viewer", CHATRIX_TEST_ROOM=room, VIEWER_EVENTS=json.dumps(events))
    assert peer.wait(timeout=150) == 0
    app.press_button("Open image: Fir")
    app.button_bounds("Image options")
    request(route + "/redact/" + quote(events["Fir"], safe="") + "/remove", b"{}")
    app.button_bounds("Room info: Workshop DM")
    assert not set(["Open image: Fir", *TOOLS]).intersection(json.loads(app.accessible_controls()))
    app.see("ViewerDraft")
    print("PASS: live redaction closed Fir and withdrew the source and viewer actions.", flush=True)
    compare()


def element(page):
    from playwright.sync_api import expect
    composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
    composer.fill("ViewerDraft")
    viewer = page.locator(".mx_ImageView")
    window = subprocess.check_output(["xdotool", "search", "--onlyvisible", "--class", "^Element$"],
                                     text=True).splitlines()[-1]
    subprocess.run(["xdotool", "windowsize", "--sync", window, "1120", "740"], check=True)
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))

    def toolbar(width):
        buttons = viewer.locator(".mx_ImageView_button")
        labels = buttons.evaluate_all("els=>els.map(e=>e.ariaLabel)")
        assert labels == ["Zoom out", "Zoom in", "Rotate Left", "Rotate Right", "Download", "Options", "Close"], labels
        if width == 1120:
            avatar = viewer.locator(".mx_BaseAvatar")
            for control in [avatar, viewer.locator(".mx_MessageTimestamp"), *buttons.all(), avatar]:
                expect(control).to_be_focused()
                page.keyboard.press("Tab")
        return buttons.evaluate_all("""els => els.map(e => {
            const {x,y,width,height} = e.getBoundingClientRect(); return [x,y,width,height];
        })""")
    for theme in ("dark", "light"):
        if theme == "light":
            page.get_by_role("button", name="Quick settings", exact=True).click()
            picker = page.locator(".mx_QuickThemeSwitcher")
            picker.get_by_text("Dark", exact=True).click()
            picker.get_by_role("option", name="Light", exact=True).click()
            expect(picker).to_be_hidden()
        for name, event in json.loads(os.environ["VIEWER_EVENTS"]).items():
            tile = page.locator(f'.mx_EventTile[data-event-id="{event}"]')
            tile.scroll_into_view_if_needed()
            tile.locator(".mx_ImageBody_image").click()
            viewer.wait_for()
            page.wait_for_function("() => document.querySelector('.mx_ImageView_image').naturalWidth > 0")
            measure("element", name, theme,
                    lambda width: page.set_viewport_size({"width": width, "height": 740}),
                    lambda path: page.screenshot(path=path, animations="disabled"),
                    lambda *args: subprocess.run(["xdotool", "mousemove", "--window", window, *map(str, args)], check=True),
                    lambda label: viewer.get_by_role("button", name=label).click(), toolbar)
            page.keyboard.press("Escape")
            expect(viewer).to_be_hidden()
            expect(composer).to_contain_text("ViewerDraft")
            expect(tile.locator("a").filter(has=page.locator(".mx_ImageBody_image"))).to_be_focused()

"""Pair Message Actions on the same grouped DM messages and thread replies."""
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import quote

from recent_emoji_journey import peer_login
from send_scroll_journey import remote_sender
from room_rows_journey import APPEARANCES, element_window

OUTPUT = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
ROOM = ("Maple", "Birch", "Willow", "Cedar")
THREAD = ("Garden", "Tulip", "Orchid", "Rose")
WRAPPED = ("Juniper grows near the gate where the garden path turns toward the pond. "
           "Follow the trail past the roses to Sunflower")
EXTRA = ("initial-1120", "wrap-1120", "wrap-640", "large", "hidden", "selected")


def actions(word):
    labels = ["React", "Reply"]
    if word in ROOM:
        labels.append("Reply in thread")
    if word in ROOM[:2] + THREAD[:2]:
        labels.append("Edit")
    return labels + ["Pin", "Options"]


def check_bar(client, name, word, items, width):
    assert [item[0] for item in items] == actions(word), (name, items)
    boxes = [item[1:] for item in items]
    x, y = boxes[0][:2]
    assert boxes == [[x+i*36, y, 28, 28] for i in range(len(items))], (name, boxes)
    assert boxes[-1][0] == width - (152 if word in ROOM else 52), (name, boxes)
    path = OUTPUT / f"{client}-{name}.png"
    ink = measure(path, boxes)
    sizes = {"React": (18, 18), "Reply": (16, 14), "Reply in thread": (18, 16),
             "Edit": (17, 17), "Pin": (14, 18), "Options": (14, 4)}
    for (label, *_), (left, top, w, h) in zip(items, ink):
        assert abs(2*left+w-28) <= 2 and abs(2*top+h-28) <= 2, (name, label, ink)
        assert max(abs(a-b) for a, b in zip(sizes[label], (w, h))) <= 1, (name, label, ink)


def measure(path, boxes):
    """Measure ink separately from the clickable bounds, ignoring faint antialiasing."""
    data = subprocess.check_output(["magick", path, "-alpha", "off", "-depth", "8", "rgb:-"])
    stride = len(data) // 740

    def pixel(x, y):
        i = y * stride + x * 3
        return data[i:i+3]

    # The bottom border should touch the highlighted line without covering it.
    x, y = boxes[0][:2]
    dark = "-dark-" in path.name
    border = bytes.fromhex("323539" if dark else "cdd3da")
    highlight = bytes.fromhex("1d1f24" if dark else "f0f2f5")
    assert pixel(x+14, y+31) == border and pixel(x+14, y+32) == highlight, path
    assert pixel(x-15, y+31) != highlight, path
    if path.stem.endswith("-Birch"):
        row = [i for i in range(stride // 3) if pixel(i, y+43) == highlight]
        print(path.stem, "highlight left and right edges", min(row), max(row)+1, flush=True)
        if "-compact-" in path.name:
            compact_group(path, pixel, stride // 3, y+32, highlight, dark)
    result = []
    for x, y, w, h in boxes:
        assert w == h == 28
        bg = pixel(x+3, y+14)
        ink = [(i, j) for i in range(2, 26) for j in range(2, 26)
               if abs(pixel(x+i, y+j)[1] - bg[1]) > 25]
        assert ink, (path, x, y)
        xs, ys = zip(*ink)
        result.append((min(xs), min(ys), max(xs)-min(xs)+1, max(ys)-min(ys)+1))
    print(path.name, boxes[0], result, flush=True)
    return result


def compact_group(path, pixel, width, top, highlight, dark):
    """Measure the painted group independently of OCR, the toolbar and the room list width."""
    divider = bytes.fromhex("26282d" if dark else "e1e6ec")
    edge = next(x+1 for x in range(435, 450) if pixel(x, 270) == divider) if width == 1120 else 82
    left = edge + 18
    body = left + 64

    def bounds(start, end, first, last, visible):
        points = [(x, y) for y in range(top+first, top+last) for x in range(start, end)
                  if visible(pixel(x, y))]
        assert points, (path, start, end, first, last)
        xs, ys = zip(*points)
        return min(xs), max(xs)+1, min(ys)-top, max(ys)+1-top

    ink = lambda p: abs(p[1] - highlight[1]) > 50
    line = bounds(edge, width, 0, 24, lambda p: p == highlight)
    birch = bounds(body-6, body+60, 0, 22, ink)
    maple = bounds(body-6, body+60, -23, 0, ink)
    sender = bounds(body-6, body+60, -48, -23, ink)
    clock = bounds(left, body-6, 0, 22, ink)
    photo = lambda p: p[1] - p[0] > 50 and p[2] - p[0] > 50
    avatar = bounds(edge, body, 22, 60, photo)
    receipt = bounds(width-90, width-20, 54, 100, photo)
    print(path.stem, "room", edge, "line", line, "Birch", birch, "Maple", maple,
          "sender", sender, "clock", clock, "avatar", avatar, "receipt", receipt, flush=True)
    assert line == (left, width-112, 0, 22) and abs(top-549) <= 2, (path, line, top)
    assert birch[0] == maple[0] == body+1 and abs(birch[1]-body-35) <= 1, (path, birch, maple)
    assert 21 <= birch[2]-maple[2] <= 24 and abs(sender[0]-body) <= 1, (path, sender, maple, birch)
    assert abs(sum(clock[:2]) - 2*(left+23)) <= 3, (path, clock)
    assert avatar[:2] == (left+8, left+38) and avatar[3]-avatar[2] == 30, (path, avatar)
    assert receipt[:2] == (width-61, width-47) and receipt[3]-receipt[2] == 14, (path, receipt)


def focus_ring(client, name, reply):
    _, x, y, w, h = reply
    image = OUTPUT / f"{client}-{name}-focus.png"
    pixels = subprocess.check_output(["magick", image, "-crop", f"{w+4}x{h+4}+{x-2}+{y-2}",
                                      "-depth", "8", "rgb:-"])
    color = bytes.fromhex("ffffff" if name.startswith("dark") else "e59700")
    assert pixels.count(color) >= 120, (name, pixels.count(color))


def element_bar(page, shot, word, name, width):
    from playwright.sync_api import expect
    page.mouse.move(1, 1)
    line = page.locator(".mx_EventTile_line").filter(has=page.get_by_text(word, exact=True))
    # Stay off the clock: its tooltip can obscure the next sender.
    line.hover(position={"x": 80, "y": 10})
    bar = line.locator(".mx_MessageActionBar")
    expect(bar).to_be_visible()
    rect = bar.bounding_box()
    assert rect["y"] + 36 == line.bounding_box()["y"] and rect["height"] == 36, rect
    if word == "Birch" and "-compact-" in name:
        print("Element", name, "line", line.bounding_box(), "content",
              line.locator(".mx_EventTile_content").bounding_box(), flush=True)
    items = bar.get_by_role("button").evaluate_all("""buttons => buttons.map(b => {
        const {x,y,width,height} = b.getBoundingClientRect();
        return [b.ariaLabel, Math.round(x), Math.round(y), width, height];
    })""")
    shot(name)
    check_bar("element", name, word, items, width)
    if word in (ROOM[-1], THREAD[-1]):
        react = bar.get_by_role("button", name="React")
        react.focus()
        page.keyboard.press("ArrowRight")
        expect(bar.get_by_role("button", name="Reply", exact=True)).to_be_focused()
        shot(name+"-focus")
        focus_ring("element", name, items[1])
        page.keyboard.press("End")
        options = bar.get_by_role("button", name="Options")
        expect(options).to_be_focused()
        if width == 640:
            options.click()
        else:
            page.keyboard.press("Enter")
        expect(page.locator(".mx_MessageContextMenu").get_by_text("Forward", exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator(".mx_MessageContextMenu")).to_be_hidden()
        page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))")
        print("Element Escape", name, page.evaluate("document.activeElement.ariaLabel || document.activeElement.tagName"), flush=True)
        if width == 1120 and name.startswith("dark-comfortable"):
            line.hover(position={"x": 12, "y": 10})
            bar.get_by_role("button", name="Reply", exact=True).click()
            preview = page.locator(".mx_ReplyPreview")
            expect(preview).to_contain_text(word)
            preview.locator(".mx_ReplyPreview_header_cancel").click()
            expect(preview).to_be_hidden()
            print("PASS: Element pointer Reply selected", word, flush=True)
        page.locator(".mx_MessageComposer [contenteditable=true]").last.focus()


def element(page, shot):
    from playwright.sync_api import expect
    version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
    print("Element Desktop version", version, flush=True)
    assert version.lstrip("v") == "1.12.25", version
    assert page.evaluate("devicePixelRatio") == 1
    for words in (ROOM, THREAD):
        if words == THREAD:
            page.get_by_role("button", name="Open thread", exact=True).filter(has_text="Rose").click()
        edge = "ThreadEdge" if words == THREAD else "RoomEdge"
        line = page.locator(".mx_EventTile_line").filter(has_text=edge)
        expect(line).to_be_visible()
        box = line.bounding_box()
        assert box["y"] < 64 < box["y"] + box["height"], box
        page.mouse.move(box["x"]+80, 145)
        options = line.get_by_role("button", name="Options", exact=True)
        expect(options).to_be_attached()
        print("Element", edge, box, "Options", options.bounding_box(), flush=True)
        shot(edge)
        if words == ROOM:
            # Element's divider moves four pixels on the return from 640. Keep
            # a pair with equal room widths too: one word is near the boundary.
            page.evaluate("mxSettingsStore.setValue('useCompactLayout', null, 'device', true)")
            element_wrap(page, shot, 1120, initial=True)
        for appearance in APPEARANCES if words == ROOM else reversed(APPEARANCES):
            theme, density = appearance.split("-")
            page.evaluate("v => mxSettingsStore.setValue('useCompactLayout', null, 'device', v)", density == "compact")
            page.evaluate("v => mxSettingsStore.setValue('theme', null, 'device', v)", theme)
            expect(page.locator("body")).to_have_class("cpd-theme-" + theme)
            for width in (1120, 640):
                element_window(page, width)
                for word in words:
                    element_bar(page, shot, word, f"{appearance}-{width}-{word}", width)
                if words == ROOM and appearance == "dark-compact":
                    element_wrap(page, shot, width)
        element_window(page, 1120)


def element_wrap(page, shot, width, initial=False):
    from playwright.sync_api import expect
    line = page.locator(".mx_EventTile_line").filter(has_text="Juniper")
    def setting(key, value):
        page.evaluate("([key,v]) => mxSettingsStore.setValue(key, null, 'device', v)", [key, value])
    def capture(name):
        line.hover(position={"x": 80, "y": 10})
        expect(line.locator(".mx_MessageActionBar")).to_be_visible()
        shot(name)
        box = line.bounding_box()
        content = line.locator(".mx_EventTile_content").bounding_box()
        print("Element", name, box, content, flush=True)
        assert content["x"] == box["x"]+64 and content["width"] == box["width"]-98, content
    capture("initial-1120" if initial else "wrap-" + str(width))
    if width == 1120:
        return
    setting("alwaysShowTimestamps", True)
    setting("fontSizeDelta", 6)
    expect(page.locator("html")).to_have_css("font-size", "22px")
    capture("large")
    setting("fontSizeDelta", 0)
    setting("showReadReceipts", False)
    expect(page.locator(".mx_RoomView_timeline_rr_enabled")).to_have_count(0)
    capture("hidden")
    setting("showReadReceipts", True)
    expect(page.locator(".mx_RoomView_timeline_rr_enabled")).to_be_visible()
    line.locator("a.mx_MessageTimestamp").click()
    page.mouse.move(1, 1)
    expect(page.locator(".mx_EventTile_selected").filter(has_text="Juniper")).to_be_visible()
    shot("selected")
    setting("alwaysShowTimestamps", False)


def wrap_ink(client, name):
    """Find Juniper's background and each line of ink without assuming a scroll offset."""
    path = OUTPUT / f"{client}-{name}.png"
    width = 1120 if name.endswith("-1120") else 640
    data = subprocess.check_output(["magick", path, "-alpha", "off", "-depth", "8", "rgb:-"])
    def pixel(x, y):
        i = (y*width+x)*3
        return data[i:i+3]
    card = bytes.fromhex("1d1f24")
    right = width - (32 if name == "hidden" else 112)
    rows = [y for y in range(100, 640) if pixel(right-15, y) == card and pixel(right-60, y) == card]
    top, bottom = min(rows), max(rows)+1
    left = next(x for x in range(440 if width == 1120 else 82, width) if pixel(x, top+10) == card)
    if name == "selected":
        assert left == 104 and pixel(100, top+10)[1] > 170, (path, left)
        left -= 4
    if name == "wrap-1120" and client == "element":
        assert left == 462, (path, left)
    else:
        assert left == (458 if width == 1120 else 100), (path, left)
    assert pixel(right-1, top+10) == card and pixel(right, top+10) != card, path
    lines = []
    for y in range(top, bottom):
        ink = [x for x in range(left+64, right) if pixel(x, y)[1] > 100]
        if ink:
            if not lines or y > lines[-1][3]+1:
                lines.append([min(ink), max(ink)+1, y, y])
            line = lines[-1]
            line[0], line[1], line[3] = min(line[0], min(ink)), max(line[1], max(ink)+1), y
    print(path.stem, "highlight", left, right, top, bottom, "ink", lines, flush=True)
    assert lines and all(abs(x-left-64) <= 3 and end <= right-33 for x, end, *_ in lines), path
    assert abs(bottom-top-len(lines)*(30.5 if name == "large" else 22)) <= 3, path
    return [end-left for _, end, *_ in lines]


def hover(app, until, word, width, line_height=22):
    app.xdo("mousemove", "--window", app.window, 1, 1)
    left = width - 315 if word in THREAD else 440 if width == 1120 else 82
    box = app.see(word, left=left, right=width)
    y = int(box["top"]) + int(box["height"]) // 2
    app.xdo("mousemove", "--window", app.window, int(box["left"])+4, y)
    items = until("toolbar on " + word, lambda: json.loads(
        app.accessible_controls("--toolbar-buttons", "Message Actions").strip() or "null"), 6)
    print(word, "text centre", y, "buttons", items, flush=True)
    # A synced reaction can add a footer between OCR and the first hover.
    offset = 32 + line_height // 2
    if not offset-4 <= y-items[0][2] <= offset+6:
        box = app.see(word, left=left, right=width)
        y = int(box["top"]) + int(box["height"]) // 2
        assert offset-4 <= y-items[0][2] <= offset+6, (word, y, items)
    return items


def chatrix_panel(app, until, words):
    edge = "ThreadEdge" if words == THREAD else "RoomEdge"
    app.see(words[-1], left=800 if words == THREAD else 440)
    app.xdo("mousemove", "--window", app.window, 880 if words == THREAD else 530, 145)
    options = app.button_bounds("Options")
    assert 76 <= options[1] <= 90, (edge, options)
    app.run("import", "-window", app.window, OUTPUT / f"chatrix-{edge}.png")
    print("Chatrix", edge, "Options", options, flush=True)
    if words == ROOM:
        for density in ("off", "on"):
            app.open_settings()
            app.press_button("Appearance")
            app.press_button("Compact layout: " + density)
            app.press_button("Back to chat")
            if density == "off":
                hover(app, until, "Juniper", 1120)
                app.run("import", "-window", app.window, OUTPUT / "chatrix-initial-1120.png")
    for appearance in APPEARANCES if words == ROOM else reversed(APPEARANCES):
        app.xdo("windowsize", "--sync", app.window, 1120, 740)
        if appearance != (APPEARANCES[0] if words == ROOM else APPEARANCES[-1]):
            app.open_settings()
            app.press_button("Appearance")
            if appearance == ("light-compact" if words == ROOM else "dark-compact"):
                app.click(appearance.split("-")[0].capitalize())
            else:
                app.press_button("Compact layout: " + ("off" if appearance.endswith("compact") else "on"))
            app.press_button("Back to chat")
        for width in (1120, 640):
            app.xdo("windowsize", "--sync", app.window, width, 740)
            if words == THREAD:
                # The old room frame also contains "garden" until the resize paints.
                until("thread at resized right edge", lambda: app.button_bounds("Thread options")[0] == width-84)
            for word in words:
                name = f"{appearance}-{width}-{word}"
                items = hover(app, until, word, width)
                bounds = json.loads(app.accessible_controls("--toolbar-bounds", "Message Actions"))
                assert bounds == [items[0][1]-4, items[0][2]-4, 36*len(items), 36], (name, bounds)
                app.run("import", "-window", app.window, OUTPUT / f"chatrix-{name}.png")
                check_bar("chatrix", name, word, items, width)
                if word == words[0] and width == 1120:
                    app.focus_button("React")
                    other = app.see(words[2], left=800 if words == THREAD else 440)
                    app.xdo("mousemove", "--window", app.window, int(other["left"])+5, int(other["top"])+4)
                    for _ in range(4):
                        app.xdo("key", "Tab")
                        focused = json.loads(app.accessible_controls("--focused"))
                        if "React" in focused:
                            break
                    assert "React" in focused, (name, focused)
                    grouped = app.button_bounds("React")
                    assert 21 <= grouped[1] - items[0][2] <= 29, (name, grouped, items)
                    print("PASS: Tab reached", words[1], grouped, flush=True)
                    app.focus_button("Room info")
                if word == words[-1]:
                    app.focus_button("React")
                    app.xdo("key", "Right")
                    until("Reply focused", lambda: "Reply" in json.loads(app.accessible_controls("--focused")))
                    app.run("import", "-window", app.window, OUTPUT / f"chatrix-{name}-focus.png")
                    focus_ring("chatrix", name, items[1])
                    app.focus_button("Room info")
            if words == ROOM and appearance == "dark-compact":
                chatrix_wrap(app, until, width)
    app.xdo("windowsize", "--sync", app.window, 1120, 740)


def chatrix_wrap(app, until, width):
    def settings(page, *controls):
        app.open_settings()
        app.press_button(page)
        for control in controls:
            app.press_button(control)
        app.press_button("Back to chat")
        app.xdo("mousemove", "--window", app.window, 1, 1)

    def capture(name):
        items = hover(app, until, "Juniper", width, 30 if name == "large" else 22)
        app.run("import", "-window", app.window, OUTPUT / f"chatrix-{name}.png")
        return items[0][2]+32

    top = capture("wrap-" + str(width))
    if width == 1120:
        return
    end = app.see("Sunflower", left=160)
    app.xdo("mousemove", "--window", app.window, 164, top+11, "mousedown", 1,
            "mousemove", "--window", app.window, int(end["left"])+int(end["width"])+1,
            int(end["top"])+5, "mouseup", 1, "click", 3)
    app.press_button("Copy")
    until("copied the entire wrapped body", lambda:
          app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == WRAPPED)
    settings("Preferences", "Always show timestamps on this device: off")
    settings("Appearance", "Text size: 16 px", "22")
    def clocks():
        return sum(s.startswith("Go to message:") for s in json.loads(app.accessible_controls("--text")))
    until("clocks on the wrapped message and both groups", lambda: clocks() >= 5)
    capture("large")
    cedar = app.see("Cedar", left=160)
    _, y, _, h = app.button_bounds("Read by bob")
    centre = int(cedar["top"]) + int(cedar["height"])//2
    assert abs(centre - (y+h//2) - 13) <= 2, (cedar, y, h)
    print("Enlarged Cedar text and receipt centres", centre, y+h//2, flush=True)
    settings("Appearance", "Text size: 22 px", "16 (default)")
    settings("Preferences", "Device timeline overrides", "Hide: Read receipts")
    until("hidden reader", lambda: "Read by bob" not in json.loads(app.accessible_controls()))
    capture("hidden")
    settings("Preferences", "Device timeline overrides", "Inherit: Read receipts")
    x, y, w, h = app.button_bounds("Read by bob")
    app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", 1)
    app.button_bounds("Close read receipts")
    app.xdo("key", "Escape")
    until("receipt regained focus", lambda: "Read by bob" in json.loads(app.accessible_controls("--focused")))
    app.xdo("mousemove", "--window", app.window, 123, top+11, "click", 1,
            "mousemove", "--window", app.window, 1, 1)
    app.focus_button("Room info")
    until("selected Juniper", lambda: app.color_area((236, 237, 239), "4x300+100+220") > 80)
    app.run("import", "-window", app.window, OUTPUT / "chatrix-selected.png")
    settings("Preferences", "Use account timestamp visibility")
    until("only the latest clock", lambda: clocks() == 1)
    print("PASS: copied Juniper across wraps, restored readers and focus, followed the clock and reset timestamps.", flush=True)


def interact(app, until, server, room, root, events):
    peer = peer_login(server)
    path = "rooms/" + quote(room, safe="")

    def click(rect):
        x, y, w, h = rect
        app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", 1)

    def focused(label):
        until("focus on " + label, lambda: label in json.loads(app.accessible_controls("--focused")), 6)

    app.type_message("RoomDraft", left=440, right=800)
    app.type_message("ThreadDraft", left=800)
    for word in ("Rose", "Cedar"):
        event = events[word]
        peer(path + "/send/m.reaction/" + word, {
            "m.relates_to":{"rel_type":"m.annotation", "event_id":event, "key":"👍"}})
        left, right = (800, 1120) if word in THREAD else (440, 800)
        app.button_bounds("React with 👍, 1", left, right)
        items = hover(app, until, word, 1120)
        click(items[-1][1:])
        focused("Forward")
        if word == "Cedar":
            peer(path + "/send/m.room.message/live-edit", {
                "msgtype":"m.text", "body":"* Cypress",
                "m.new_content":{"msgtype":"m.text", "body":"Cypress"},
                "m.relates_to":{"rel_type":"m.replace", "event_id":event}})
            app.see("Cypress", left=left, right=right)
            focused("Forward")
        app.xdo("mousemove", "--window", app.window, 1, 1, "key", "Escape")
        focused("Options")
        app.xdo("key", "Home", "Return")
        app.button_bounds("React with thumbs up")
        app.xdo("key", "Escape")
        focused("React")
        click(app.button_bounds("React", left, right))
        click(app.button_bounds("React with thumbs up"))
        app.button_bounds("Remove 👍 reaction, 2", left, right)
        def reactions():
            data = peer(path + "/relations/" + quote(event, safe="") + "/m.annotation/m.reaction", version="v1")
            return sorted(e["sender"] for e in data["chunk"] if e["content"]["m.relates_to"]["key"] == "👍")
        until("two reactions on " + word, lambda: reactions() == ["@alice:chatrix.test", "@bob:chatrix.test"])
        items = hover(app, until, "Cypress" if word == "Cedar" else word, 1120)
        click(items[1][1:])
        app.button_bounds("Confirm Reply", left, right)
        body = "Answer" + word
        app.xdo("type", body)
        app.xdo("key", "Return")
        def sent():
            return next((e["content"]["m.relates_to"] for e in peer(path + "/messages?dir=b&limit=15")["chunk"]
                         if e["content"].get("body", "").endswith(body)), None)
        relation = until("direct reply to " + word, sent)
        assert relation["m.in_reply_to"]["event_id"] == event, relation
        if word in THREAD:
            assert relation["rel_type"] == "m.thread" and relation["event_id"] == root
            assert not relation.get("is_falling_back")
        else:
            assert "rel_type" not in relation
        app.see("RoomDraft", left=440, right=800)
        app.see("ThreadDraft", left=800)
        print("PASS:", word, "two reactions, Options and React focus restored, reply", relation, flush=True)


def chatrix(app, server, until, open_element):
    workshop = app.selected()
    app.press_button("Close")
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    room = until("DM", lambda: (selected := app.selected()) != workshop and selected)
    alice = remote_sender(server, room, "alice")
    bob = remote_sender(server, room, "bob")
    bob("RoomEdge", {"msgtype":"m.text", "body":"RoomEdge\n" + "·\n"*35})
    root = bob("Plant")
    bob("Juniper", {"msgtype":"m.text", "body":WRAPPED})
    bob("ThreadEdge", {"msgtype":"m.text", "body":"ThreadEdge\n" + "·\n"*35,
                       "m.relates_to":{"rel_type":"m.thread", "event_id":root,
                                       "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    events = {}
    for words in (ROOM, THREAD):
        for word, send in zip(words, (alice, alice, bob, bob)):
            body = {"msgtype":"m.text", "body":word}
            if words == THREAD:
                body["m.relates_to"] = {"rel_type":"m.thread", "event_id":root,
                                        "is_falling_back":True, "m.in_reply_to":{"event_id":root}}
            events[word] = send(word, body)
    peer = open_element("--message-tools", CHATRIX_TEST_ROOM=room)
    for words in (ROOM, THREAD):
        if words == THREAD:
            app.press_button("Open thread: 5 replies, bob: Rose")
        chatrix_panel(app, until, words)
    assert peer.wait(timeout=180) == 0
    for name in EXTRA:
        expected = wrap_ink("element", name)
        actual = wrap_ink("chatrix", name)
        assert len(actual) == len(expected), (name, actual, expected)
        if name != "wrap-1120":  # compare ink endings only for equal room widths
            assert all(abs(a-b) <= 3 for a, b in zip(actual, expected)), (name, actual, expected)
    for words in (ROOM, THREAD):
        names = ["RoomEdge" if words == ROOM else "ThreadEdge"]
        if words == ROOM:
            names.extend(EXTRA)
        for appearance in APPEARANCES:
            for width in (1120, 640):
                names.extend(f"{appearance}-{width}-{word}" for word in (*words, words[-1]+"-focus"))
        for name in names:
            subprocess.run(["magick", OUTPUT / f"element-{name}.png", OUTPUT / f"chatrix-{name}.png",
                            "+append", OUTPUT / f"pair-{name}.png"], check=True)
    interact(app, until, server, room, root, events)

    # A full-width thread preview shares the last outgoing row with the sent check.
    app.press_button("Close")
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    app.open_settings()
    app.press_button("Appearance")
    app.press_button("Compact layout: off")
    app.press_button("Preferences")
    app.press_button("Device timeline overrides")
    app.press_button("Hide: Read receipts")
    app.press_button("Back to chat")
    latest = alice("Marigold")
    preview = "An unusually long reply that fills the entire thread preview"
    bob("Preview", {"msgtype":"m.text", "body":preview,
                    "m.relates_to":{"rel_type":"m.thread", "event_id":latest,
                                    "is_falling_back":True, "m.in_reply_to":{"event_id":latest}}})
    summary = app.button_bounds("Open thread: 1 reply, bob: " + preview)
    status = json.loads(app.accessible_controls("--status-bounds", "Your message was sent"))
    assert status[0] == 579 and status[2:] == [24, 24], status
    assert summary[0]+summary[2] == 608 and status[1]+status[3] <= summary[1], (status, summary)
    print("PASS: sent check above the thread preview with readers hidden", status, summary, flush=True)

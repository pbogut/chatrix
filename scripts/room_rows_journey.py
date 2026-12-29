"""Compare long unread rows without opening either conversation."""
import json
import re
import subprocess
from urllib.parse import quote


ROOM = "Garden illustrators planning the summer exhibition and reception"
DM = "Rosalind Greenhouse and the friends of the botanical garden"
SENDER = "Christopher Evergreen from the exhibition committee"
APPEARANCES = ("dark-comfortable", "dark-compact", "light-compact", "light-comfortable")


def element_window(page, width):
    page.set_viewport_size({"width": width, "height": 740})
    # ResizerViewModel ignores percentage rounding and setting writes during
    # UIStore's resize interval. The grip can already be visible then.
    page.wait_for_function("""width => window.mxUIStore.windowWidth === width &&
        !window.mxUIStore.isWindowBeingResized""", arg=width)


def element_panel(separator, label, percent, saved):
    from playwright.sync_api import expect
    # The 50 ms debounce changes the separator's own width after flex layout.
    expect(separator).to_have_attribute("data-separator-type", "bar" if percent == 0 else "border")
    panel, available, flex, stored = separator.evaluate("""s => {
        const panel = s.previousElementSibling.getBoundingClientRect();
        return [panel.width, innerWidth - panel.x - s.offsetWidth,
                Number(s.previousElementSibling.style.flexGrow),
                JSON.parse(localStorage.mx_local_settings)["RoomList.panelSize"]];
    }""")
    print("Element divider", label, panel, "of", available, "percent", flex, "saved", stored, flush=True)
    assert stored == saved, label
    if percent is None:
        # calculateAvailableGroupSize sums two rounded offsetWidths.
        # Two half pixels can round up together at the last window resize.
        assert min(abs(flex - 20000 / n) for n in (available, available + 1)) < .001
    else:
        assert abs(flex - percent) < .001, label
    assert abs(panel - available * flex / 100) < .02, label


def element_drag(page, separator, delta):
    box = separator.bounding_box()
    x = box["x"] + box["width"] / 2
    page.mouse.move(x, 350)
    page.mouse.down()
    page.mouse.move(x + delta, 350, steps=6)
    page.mouse.up()


def element_sizes(page, appearance):
    from playwright.sync_api import expect
    separator = page.locator(".mx_Separator").first
    element_window(page, 1120)
    if appearance != APPEARANCES[0]:
        separator.press("End")
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog = page.locator(".mx_UserSettingsDialog")
        dialog.get_by_text("Appearance", exact=True).first.click()
        if appearance == "light-compact":
            dialog.get_by_text("Light", exact=True).click()
            expect(dialog.get_by_role("radio", name="Light", exact=True)).to_be_checked()
        else:
            control = dialog.get_by_role("switch", name="Show compact text and messages")
            control.click()
            expect(control).to_be_checked(checked=appearance.endswith("compact"))
        page.keyboard.press("Escape")
    yield "default"
    if appearance == APPEARANCES[0]:
        # A fresh device has no panelSize. A click requests 100%, then
        # Element clamps to the maximum and rounds to a whole percentage.
        element_window(page, 640)
        element_panel(separator, "fresh", 0, None)
        separator.click()
        element_panel(separator, "fresh click", 66, 66)
        element_window(page, 1120)
    separator.press("ArrowLeft")
    separator.press("End")
    element_panel(separator, "manual maximum", 35, 35)
    separator.press("Home")
    element_panel(separator, "Home", 0, 35)
    separator.press("ArrowRight")
    # The rounded 19% would be below 200 px. Element keeps the previous
    # integer setting when the layout remains at the fractional limit.
    element_panel(separator, "manual minimum", None, 35)
    yield "minimum"
    if appearance.startswith("dark"):
        separator.press("End")
        element_panel(separator, "End", 35, 35)
    element_window(page, 640)
    element_panel(separator, "auto collapse", 0, 35)
    separator.click()
    element_panel(separator, appearance + " click", 36, 36)
    yield "reopened"
    if appearance.endswith("comfortable"):
        element_window(page, 1120)
        separator.press("End")
        element_drag(page, separator, -100)
        element_panel(separator, "intermediate", 25, 25)
        element_window(page, 640)
        element_panel(separator, "intermediate collapsed", 0, 25)
        separator.press("Enter")
        element_panel(separator, "Enter", 36, 36)
        separator.press("ArrowRight")
        element_panel(separator, "Right", 41, 41)
        separator.press("ArrowLeft")
        element_drag(page, separator, 67)
        element_panel(separator, "drag", 48, 48)
        separator.press("Enter")
        element_panel(separator, "temporary collapse", 0, 48)
        separator.click()
        element_panel(separator, "reopen drag", 48, 48)
        element_window(page, 1120)
        # Enter restores the expanded share at collapse, not the setting
        # that a grip click reads. Widening preserved pixels, reducing it.
        element_window(page, 640)
        element_panel(separator, "remembered drag", 0, 48)
        separator.press("Enter")
        element_panel(separator, "Enter after widening", 36, 36)
        element_window(page, 1120)
        separator.press("End")
        element_panel(separator, "wide End", 35, 35)
        if appearance.startswith("light"):
            element_drag(page, separator, -180)
            element_panel(separator, "wide minimum", None, 35)
        element_window(page, 769)
        expect(separator).to_have_attribute("data-separator-type", "border")
        element_window(page, 768)
        element_panel(separator, "breakpoint", 0, 35)
        separator.click()
        element_panel(separator, "breakpoint click", 35, 35)
        if appearance == APPEARANCES[-1]:
            separator.press("Home")
            element_panel(separator, "collapsed", 0, 35)
            lab = page.locator('.mx_SpaceButton[aria-label="Lab"]')
            lab.click()
            expect(lab).to_have_class(re.compile("mx_SpaceButton_active"))
            element_panel(separator, "Lab", 0, 35)


def chatrix_sizes(app, until, appearance):
    def sidebar_end():
        bounds = app.accessible_controls("--splitter-bounds", "Resize rooms").strip()
        if bounds:
            x, _, width, height = json.loads(bounds)
            assert height == 740
            return x + width

    def resize(width, end):
        app.xdo("windowsize", "--sync", app.window, width, 740)
        until(f"divider at {end} in {width} px window", lambda: sidebar_end() == end)

    def click(end):
        app.xdo("mousemove", "--window", app.window, 76, 360, "click", 1)
        until(f"grip reopened at {end}", lambda: sidebar_end() == end)

    def divider(*steps):
        until("divider", lambda: app.accessible_controls("--focus-splitter", "Resize rooms").strip() == "focused")
        until("divider focused", lambda: "Resize rooms" in json.loads(app.accessible_controls("--focused")))
        for key, end in steps:
            app.xdo("key", key)
            until(f"{key} moved the divider to {end}", lambda: sidebar_end() == end)
            assert "Resize rooms" in json.loads(app.accessible_controls("--focused"))

    if appearance != APPEARANCES[0]:
        app.xdo("windowsize", "--sync", app.window, 1120, 740)
        divider(("End", 440))
        app.open_settings()
        app.press_button("Appearance")
        if appearance == "light-compact":
            app.click("Light")
            until("light", lambda: app.corner() == "ffffff")
        else:
            app.press_button("Compact layout: " + ("off" if appearance.endswith("compact") else "on"))
        app.press_button("Back to chat")
    yield "default"
    if appearance == APPEARANCES[0]:
        resize(640, 82)
        click(440)
        resize(1120, 440)
        resize(640, 82)
        divider(("Return", 274))
        resize(1120, 440)
    divider(("Left", 387), ("End", 440))
    divider(("Home", 82), ("Right", 268))
    yield "minimum"
    if appearance.startswith("dark"):
        divider(("End", 440))
    resize(640, 82)
    click(274)
    yield "reopened"
    resize(1120, 440 if appearance.startswith("dark") else 268)
    if appearance.endswith("comfortable"):
        divider(("End", 440), ("Left", 387), ("Left", 334))
        resize(640, 82)
        divider(("Return", 274), ("Right", 303), ("Left", 274))
        app.xdo("mousemove", "--window", app.window, 271, 360, "mousedown", 1,
                "mousemove", "--window", app.window, 338, 360, "mouseup", 1)
        until("narrow drag to 48%", lambda: sidebar_end() == 343)
        divider(("Return", 82))
        click(343)
        resize(1120, 334)
        divider(("End", 440))
        if appearance.startswith("light"):
            divider(("Home", 82), ("Right", 268))
        wide = 268 if appearance.startswith("light") else 440
        resize(769, wide)
        resize(768, 82)
        click(313)
        resize(1120, wide)
        print("PASS:", appearance, "Enter, arrows, drag and grip at 640, 769/768 breakpoint and wide restore.", flush=True)


def seed(api, tokens, bob, outside, dm):
    for room, name in [(outside, ROOM), (dm, DM)]:
        path = "rooms/" + quote(room, safe="") + "/"
        api("PUT", path + "state/m.room.name", {"name": name}, tokens[0])
        if room == outside:
            api("POST", path + "invite", {"user_id": bob}, tokens[0])
            api("POST", "join/" + quote(room, safe=""), {}, tokens[1])
            member = path + "state/m.room.member/" + quote(bob, safe="")
            api("PUT", member, {**api("GET", member, token=tokens[1]), "displayname": SENDER}, tokens[1])
        for i in range(11):
            api("PUT", path + "send/m.room.message/row" + str(i),
                {"msgtype": "m.text", "body": "Meeting\non Tuesday to discuss the spring exhibition"}, tokens[1])


def measure(path, dm, state, dark):
    # Keep the entire hit target in the crop, including first/last item padding.
    _, dimensions, _, rgb = subprocess.check_output(
        ["convert", path, "-strip", "-depth", "8", "ppm:-"], stderr=subprocess.PIPE).split(b"\n", 3)
    w, h = map(int, dimensions.split())
    center = 22 if dm else 26
    assert h == center + 26, (path, h)

    def pixel(x, y):
        i = 3 * (y * w + x)
        return rgb[i:i + 3]

    accent = bytes.fromhex("129a78" if dark else "007a61")
    green = [(x, y) for y in range(center - 12, center + 12)
             for x in range(w - 76, w - 12) if pixel(x, y) == accent]
    if state == "focus":
        assert abs(pixel(60, 0)[2] - pixel(60, center)[2]) > 75, path
    if state != "idle":
        assert not green, path
        edge = w - 72
        for x in (edge + 12, edge + 40):
            assert sum(abs(pixel(i, j)[0] - pixel(60, j)[0]) > 75
                       for i in range(x - 9, x + 9) for j in range(center - 10, center + 10)) > 12, path
    else:
        counter = [(x, y) for x, y in green if x >= w - 46]
        assert len(counter) > 160, (path, len(counter))
        ys = [y for _, y in counter]
        assert abs(min(ys) - center + 10) <= 1 and max(ys) - min(ys) == 19, path
        edge = min(x for x, _ in counter)
        assert 42 <= w - edge <= 44, (path, w - edge)
        # Both numbers start with 1. The bottom of the 2 in 12 has a
        # horizontal stroke where the second 1 in 11 has a narrow stem.
        digits = [(x, y) for y in range(center - 6, center + 6) for x in range(w - 40, w - 24)
                  if abs(pixel(x, y)[1] - accent[1]) > 50]
        baseline = max(y for _, y in digits)
        assert any(x < w - 33 and y == baseline for x, y in digits), path
        stroke = sum(x >= w - 33 and y == baseline for x, y in digits)
        assert (stroke >= 4 if dm else 1 <= stroke <= 3), (path, stroke)
        if dm:
            edge -= 24
            assert sum(x < edge + 20 for x, _ in green) > 20, path
            assert not any(edge + 20 <= x < edge + 24 for x, _ in green), path

    def line(start, stop, span):
        ink = [(x, y) for y in range(start, stop) for x in range(61, edge - 2)
               if abs(pixel(x, y)[0] - pixel(60, y)[0]) > 50]
        right = max(x for x, y in ink)
        # The top of the r in Christopher can share the first dot's column.
        # Count three separate dots on the baseline of the rightmost one.
        baseline = max(y for x, y in ink if x == right)
        dots = [(x, y) for x, y in ink if x > right - span and
                (x > right - span + 1 or y >= baseline - 2)]
        columns = {x for x, _ in dots}
        assert sum(x - 1 not in columns for x in columns) == 3, (path, dots)
        assert max(y for _, y in dots) - min(y for _, y in dots) <= 2, (path, dots)
        gap = edge - right - 1
        assert 8 <= gap <= 23, (path, gap)
        return min(x for x, _ in ink), min(y for _, y in ink), max(y for _, y in ink), gap

    return line(center - 19, center + 1, 10), line(center + 1, center + 21, 8)


def compare(output):
    for appearance in APPEARANCES:
        for size in ("default", "minimum", "reopened"):
            for name in (ROOM, DM):
                for state in ("idle", "hover", "focus"):
                    key = f"{appearance}-{size}-{name[:3]}-{state}"
                    images = [output / f"{client}-{key}.png" for client in ("element", "chatrix")]
                    subprocess.run(["convert", *images, "+append", output / f"pair-{key}.png"],
                                   check=True, stderr=subprocess.PIPE)
                    reference, actual = [measure(path, name == DM, state, appearance.startswith("dark"))
                                         for path in images]
                    print(key, "name and preview (left, top, bottom, gap):", reference, actual, flush=True)
                    for expected, observed in zip(reference, actual):
                        # The last visible letter can change the descender and the remaining space.
                        assert all(abs(a - b) <= tolerance for a, b, tolerance in
                                   zip(expected, observed, (1, 2, 4, 8))), (key, expected, observed)
                    if state == "hover":
                        hovered = actual
                    if state == "focus":
                        assert actual == hovered, (key, hovered, actual)
                    if size == "default" and state == "idle":
                        # The DM must show words on both sides of the newline.
                        # In Garden the sender alone fills the available line.
                        crop = "218x18+62+26" if name == DM else "222x18+62+30"
                        line = subprocess.check_output(
                            ["convert", images[1], "-crop", crop, "+repage", "-colorspace", "gray",
                             "-resize", "400%", "-contrast-stretch", "2%x2%", "png:-"], stderr=subprocess.PIPE)
                        text = subprocess.check_output(["tesseract", "stdin", "stdout", "--psm", "7"], input=line).decode()
                        expected = "bob: Meeting on Tuesday" if name == DM else "Christopher Evergreen"
                        assert expected in text, (key, text)
    print("PASS: both themes and densities, default, minimum and reopened at 640. "
          "Names and previews ended in three dots clear of the badges and actions.", flush=True)


def element(page, output):
    from playwright.sync_api import expect
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    page.get_by_role("button", name="Room Options", exact=True).press("Enter")
    page.get_by_role("menuitemcheckbox", name="Show message previews").press("Enter")
    page.keyboard.press("Escape")
    assert page.evaluate("devicePixelRatio") == 1
    for appearance in APPEARANCES:
        for size in element_sizes(page, appearance):
            page.mouse.move(600, 400)
            for name in (ROOM, DM):
                row = page.locator(".mx_RoomListItemView").filter(has_text=name)
                title = row.get_by_test_id("room-name")
                expect(title).to_have_css("font-family", re.compile("Noto Sans"))
                suffix = "12 unread mentions" if name == DM else "11 unread messages"
                expect(row).to_have_accessible_name(f"Open room {name} with {suffix}.")
                expect(row).to_contain_text(("bob" if name == DM else SENDER) + ": Meeting on Tuesday")
                for text in (title, row.locator('[data-testid="room-name"] + div')):
                    expect(text).to_have_css("text-overflow", "ellipsis")
                    assert text.evaluate("e => e.scrollWidth > e.clientWidth")
                more = row.get_by_role("button", name="More Options")
                bell = row.get_by_role("button", name="Notification options")
                for state in ("idle", "hover", "focus"):
                    if state == "hover":
                        row.hover(position={"x": 32, "y": 24})
                    if state == "focus":
                        page.mouse.move(600, 400)
                        page.keyboard.press("Tab")
                        page.locator(".mx_Separator").first.focus()
                        row.focus()
                        expect(row).to_be_focused()
                    expect(more).to_be_visible(visible=state != "idle")
                    key = f"{appearance}-{size}-{name[:3]}-{state}"
                    box = row.bounding_box()
                    assert box["height"] == (48 if name == DM else 52), box
                    if size == "default":
                        assert 367 <= box["width"] <= 370, box
                    elif size == "minimum":
                        assert abs(box["width"] - 200) < .25, box
                    else:
                        assert abs(box["width"] - (640 - box["x"] - 1) * .36) < .02, box
                    if state == "idle":
                        decoration = row.get_by_test_id("notification-decoration")
                        expect(decoration).to_have_text("12" if name == DM else "11")
                        expect(decoration.locator("svg")).to_have_count(1 if name == DM else 0)
                        print("Element", key, box, decoration.bounding_box(), flush=True)
                    else:
                        for button, inset in ((more, 72), (bell, 44)):
                            b = button.bounding_box()
                            assert b["width"] == b["height"] == 24 and b["x"] == box["x"] + box["width"] - inset, b
                            assert b["y"] == box["y"] + (10 if name == DM else 14), b
                    # CDP changes the viewport for a clipped screenshot, losing :hover.
                    crop = "{:.0f}x{:.0f}+{:.0f}+{:.0f}".format(box["width"], box["height"], box["x"], box["y"])
                    subprocess.run(["convert", "png:-", "-crop", crop, "+repage", output / f"element-{key}.png"],
                                   input=page.screenshot(), check=True, stderr=subprocess.PIPE)
                    if state == "focus":
                        page.keyboard.press("Tab")
                        expect(more).to_be_focused()
                        page.keyboard.press("Tab")
                        expect(bell).to_be_focused()
                        if size == "minimum":
                            page.keyboard.press("Enter")
                            expect(page.get_by_role("menuitem", name="Mute room")).to_be_visible()
                            page.keyboard.press("Escape")
                        page.locator(".mx_Separator").first.focus()
                    if state == "hover" and size == "reopened":
                        more.click(position={"x": 21, "y": 3})
                        expect(page.get_by_role("menuitem", name="Mark as read")).to_be_visible()
                        page.keyboard.press("Escape")
                        page.locator(".mx_Separator").first.focus()
                        expect(page.locator(".mx_HomePage")).to_be_visible()
                page.mouse.move(600, 400)


def chatrix(app, output, until):
    assert app.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    app.click("Close", left=800)
    original = app.selected()
    app.type_message("OrchidDraft")
    app.click("Home", right=68)
    app.press_button("Room Options")
    app.press_button("Show message previews: off")
    labels = {ROOM: ROOM + ", 11 unread notifications", DM: DM + ", 12 unread notifications, including 1 mention"}

    def focused(label):
        until(label, lambda: label in json.loads(app.accessible_controls("--focused")))

    # AT-SPI can focus a row other than the current tab stop.
    x, y, w, h = app.button_bounds(labels[ROOM])
    app.focus_button(labels[ROOM])
    app.button_bounds("More Options: " + ROOM)
    assert app.button_bounds(labels[ROOM]) == [x, y, w, h]
    direct = output / "chatrix-direct-focus.png"
    app.run("import", "-window", app.window, "-crop", f"{w}x{h}+{x}+{y}", "+repage", str(direct))
    measure(direct, False, "focus", True)
    app.focus_button("Jump to room")

    for appearance in APPEARANCES:
        for size in chatrix_sizes(app, until, appearance):
            app.xdo("mousemove", "--window", app.window, 590, 400)
            for name, label in labels.items():
                more, bell = "More Options: " + name, "Notification options: " + name
                x, y, w, h = app.button_bounds(label)
                expected = {"minimum": 199, "default": 371, "reopened": 205}[size]
                print("Chatrix", appearance, size, name, x, y, w, h, flush=True)
                assert (x, y, w, h) == (68, 174 if name == DM else 222, expected, 48 if name == DM else 52)
                for state in ("idle", "hover", "focus"):
                    if state == "hover":
                        app.xdo("mousemove", "--window", app.window, x + 32, y + 24)
                    if state == "focus":
                        app.xdo("mousemove", "--window", app.window, 590, 400)
                        app.focus_button("Jump to room")
                        app.xdo("key", "F6")
                        focused(labels[DM])
                        if name == ROOM:
                            app.xdo("key", "Down")
                            focused(label)
                    if state != "idle":
                        top = y + (10 if name == DM else 14)
                        assert app.button_bounds(more) == [x + w - 72, top, 24, 24]
                        assert app.button_bounds(bell) == [x + w - 44, top, 24, 24]
                        assert app.button_bounds(label) == [x, y, w, h]
                    key = f"{appearance}-{size}-{name[:3]}-{state}"
                    app.run("import", "-window", app.window, "-crop", f"{w}x{h}+{x}+{y}", "+repage",
                            str(output / f"chatrix-{key}.png"))
                    if state == "focus":
                        app.xdo("key", "Tab")
                        focused(more)
                        app.xdo("key", "Tab")
                        focused(bell)
                        if size == "minimum":
                            app.xdo("key", "Return")
                            focused("Match default settings")
                            app.xdo("key", "Escape")
                            focused(label)
                    if state == "hover" and size == "reopened":
                        mx, my, _, _ = app.button_bounds(more)
                        app.xdo("mousemove", "--window", app.window, mx + 21, my + 3, "click", 1)
                        app.button_bounds("Mark " + name + " as read")
                        app.xdo("key", "Escape")
                        focused(label)
                app.xdo("mousemove", "--window", app.window, 590, 400)
                app.focus_button("Jump to room")
                assert app.selected() == original
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.type_message("")
    app.check_focused_text("OrchidDraft")
    compare(output)

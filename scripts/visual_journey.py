"""Capture the same three conversations and window sizes on both clients."""
import os
import json
import re
import subprocess
from urllib.parse import quote

from devtools_journey import matrix


WIDTHS = (1120, 640)
HEIGHT = 740
ROOM_TITLE_HEIGHT = 63  # The 64 px header has a 1 px bottom border.
LONG_NAME = "Encrypted workshop for botanical illustrators and gardeners planning the spring exhibition"
TOPIC = "Wildflowers"
ADD_PHOTO = "Add a photo so people know it's you."
MODERATION = ["Mute", "Remove messages", "Remove from room", "Ban from room"]
MODERATION_ROWS = [[817, y, 277, 40] for y in (676, 716, 756, 796, 861)]
EMPTY_CARDS = [
    ("Extensions", "Boost productivity with more tools, widgets and bots", (833, 377, 245, 51)),
    ("Pinned messages", "Pin important messages so that they can be easily discovered", (817, 367, 277, 51)),
    ("Threads", "Threads help keep your conversations on-topic and easy to track.", (817, 354.25, 287, 76.5)),
]


def check_encryption_card(reference, actual, theme, view, width):
    # Measure a solid scanline through the card padding above the room avatar.
    color = bytes((29, 31, 36) if theme == "dark" else (240, 242, 245))
    run = re.compile(b"(?:" + re.escape(color) + b")+")
    left = 440 if width == 1120 else 82
    def card_width(path):
        crop = f"{width-left}x175+{left}+65"
        data = subprocess.check_output(["convert", path, "-crop", crop, "-depth", "8", "rgb:-"])
        stride = 3 * (width - left)
        return max((len(match[0]) // 3 for i in range(0, len(data), stride)
                    for match in run.finditer(data[i:i+stride])), default=0)
    expected, measured = card_width(reference), card_width(actual)
    print(f"{theme} {width} {view} encryption card: Element {expected} px, Chatrix {measured} px", flush=True)
    assert expected > 300 and abs(measured - expected) <= 6, (reference, actual)


def check_sender_line(reference, actual, theme, width):
    # Compare offsets within the last event. The two timelines can scroll independently.
    left = 440 if width == 1120 else 82
    def measure(path):
        data = subprocess.check_output(["convert", path, "-depth", "8", "rgb:-"])
        def rows(start, end, color, minimum=1):
            return [y for y in range(540, 660)
                    if data[3*(width*y+start):3*(width*y+end)].count(bytes.fromhex(color)) >= minimum]
        picture = rows(left + 18, left + 66, "2abfce")
        name = rows(left + 80, left + 130, "fe84a2" if theme == "dark" else "9f0850")
        line = rows(left + 70, left + 380, "25271f" if theme == "dark" else "fff8e0", 80)
        receipt = rows(width - 100, width, "2abfce")
        assert picture and name and line and receipt, path
        assert picture[-1] < line[0], (path, picture, line)
        return len(line), line[0] - picture[0], name[0] - picture[0], receipt[0] - line[0]
    expected, measured = measure(reference), measure(actual)
    print(f"{theme} {width} DM line height and offsets: Element {expected}, Chatrix {measured}", flush=True)
    # Element's animated read marker can put the avatar on a fractional pixel.
    assert measured[:2] == (26, 29) and expected[0] == 26 and abs(expected[1] - 29) <= 1
    assert all(abs(a - b) <= 2 for a, b in zip(expected, measured))


def check_join_line(reference, actual, theme, width):
    left = (440 if width == 1120 else 82) + 82
    def measure(path):
        data = subprocess.check_output(["convert", path, "-depth", "8", "rgb:-"])
        def cyan(start, end):
            return [y for y in range(565, 660)
                    if bytes((42, 191, 206)) in data[3*(width*y+start):3*(width*y+end)]]
        picture, receipt = cyan(left, left + 18), cyan(width - 100, width)
        assert picture and receipt, path
        return len(picture), len(receipt), receipt[0] - picture[0]
    expected, measured = measure(reference), measure(actual)
    print(f"{theme} {width} join picture, receipt and offset: Element {expected}, Chatrix {measured}", flush=True)
    assert measured[:2] == expected[:2] == (12, 12)  # 14 px circles with antialiased edges
    assert abs(measured[2] - expected[2]) <= 1


def pair_panel(output, theme, view):
    # Element keeps the room list collapsed after the 640 px capture. Compare
    # the panels alone, which have the same right edge and width.
    panels = [output / f"{client}-{theme}-{view}.png" for client in ("element", "chatrix")]
    pair = output / f"pair-{theme}-{view}.png"
    subprocess.run(["convert", *panels, "-crop", "320x740+800+0", "+repage", "+append", pair], check=True)
    return pair


def pair_people(output, theme):
    pair = pair_panel(output, theme, "people")
    pixels = subprocess.check_output(["convert", pair, "-depth", "8", "rgb:-"])
    def borders(offset):
        # Header, Invite, member count, both member rows and the left edge.
        points = [(100, 63), (100, 88), (100, 176), (100, 232), (100, 288), (0, 300)]
        return [pixels[i:i+3].hex() for x, y in points for i in [3 * (640*y + x + offset)]]
    reference, actual = borders(0), borders(320)
    assert len(set(reference)) == 3 and reference == actual, (theme, reference, actual)
    print(f"PASS: {theme} People panel, Invite and member dividers matched Element: {actual[:2] + actual[3:4]}", flush=True)


def pair_info(output, theme):
    pair = pair_panel(output, theme, "info")
    pixels = subprocess.check_output(["convert", pair, "-depth", "8", "rgb:-"])
    def samples(offset):
        # Inside each badge, clear of the icon, text and rounded corners.
        points = [(110, 246), (61, 282), (100, 350), (100, 463), (100, 696)]
        return [pixels[i:i+3].hex() for x, y in points for i in [3 * (640*y + x + offset)]]
    reference, actual = samples(0), samples(320)
    assert len(set(reference)) == 3 and reference == actual, (theme, reference, actual)
    print(f"PASS: {theme} Room info matched Element's encryption and history badges and dividers: {actual[:3]}", flush=True)


def pair_files(output, theme):
    pair = pair_panel(output, theme, "files")
    pixels = subprocess.check_output(["convert", pair, "-depth", "8", "rgb:-"])
    def pixel(x, y):
        i = 3 * (640*y + x)
        return pixels[i:i+3]
    # Compare the centre of the green background and its fade towards the edges.
    points = [(243, 450), (290, 490), (170, 346), (86, 587), (86, 690)]
    delta = max(abs(a - b) for x, y in points for a, b in zip(pixel(x, y), pixel(x + 320, y)))
    assert delta <= 3, (theme, delta)
    def hint_left(offset):
        return next(x for x in range(10, 170) for y in range(414, 431)
                    if abs(pixel(offset + x, y)[0] - pixel(offset + 10, y)[0]) > 75)
    left = hint_left(0), hint_left(320)
    assert abs(left[0] - left[1]) <= 3, left
    print(f"PASS: {theme} empty Files background differed by at most {delta} per channel. Hint starts: {left}.", flush=True)


def check_element_mention(row, *, invitation=False):
    from playwright.sync_api import expect

    badge = row.get_by_test_id("notification-decoration")
    expect(badge).to_have_text("1")
    # A collapsed section can also have an invitation before the mention.
    icons = badge.locator("svg")
    expect(icons).to_have_count(2 if invitation else 1)
    icon = icons.last
    expect(icon).to_have_css("fill", "rgb(18, 154, 120)")
    mention = icon.bounding_box()
    counter = badge.get_by_text("1", exact=True).bounding_box()
    assert mention["width"] == mention["height"] == counter["width"] == counter["height"] == 20, (mention, counter)
    assert counter["x"] - mention["x"] == 24 and counter["y"] == mention["y"], (mention, counter)
    print("Element mention and unread counter:", mention, counter, flush=True)


def check_chatrix_mention(app, bounds, inset=20):
    x, y, w, h = bounds
    # The shipped SVG has a 2-unit inset in its 24-unit viewBox. At 20 px
    # the opaque strokes span 16 px, centred 24 px before the counter.
    crop = f"44x{h}+{x + w - inset - 44}+{y}"
    pixels = subprocess.check_output(["import", "-window", app.window, "-crop", crop, "-depth", "8", "rgb:-"], env=app.env)
    ink = [(i % 44, i // 44) for i, rgb in enumerate(zip(pixels[::3], pixels[1::3], pixels[2::3]))
           if rgb == (18, 154, 120)]
    icon = [(x, y) for x, y in ink if x < 20]
    counter = [(x, y) for x, y in ink if x >= 24]
    assert len(icon) >= 20 and len(counter) > 180, (crop, len(icon), len(counter))
    assert len(icon) + len(counter) == len(ink), f"paint in the 4 px gap: {crop}"
    xs, ys = zip(*icon)
    assert (min(xs), max(xs), max(ys) - min(ys) + 1) == (2, 17, 16), (crop, icon)
    print(f"PASS: {crop} matched Element's mention and 4 px gap. Accent pixels: icon {len(icon)}, counter {len(counter)}.", flush=True)


def populate_header(session):
    # Rename the workshop after the other captures so its state events don't move the timeline.
    state = "rooms/" + quote(os.environ["CHATRIX_TEST_ROOM"], safe="") + "/state/m.room."
    for field, text in (("topic", TOPIC), ("name", LONG_NAME)):
        matrix(os.environ["CHATRIX_TEST_SERVER"], session, state + field, {field: text})


def pair_header(output, theme, width, left, history_x):
    basename = f"{theme}-{width}-header.png"
    images = [output / (client + "-" + basename) for client in ("element", "chatrix")]
    pair = output / ("pair-" + basename)
    header_width = width - left
    subprocess.run(["convert", *images, "-crop", f"{header_width}x64+{left}+0", "+repage", "+append", pair], check=True)
    pixels = subprocess.check_output(["convert", pair, "-depth", "8", "gray:-"])

    def measure(offset, icon):
        # Element can reopen the sidebar a few pixels wider. Measure the name from the room picture.
        background = 18 if theme == "dark" else 255
        avatar_end = max(x for x in range(10, 70)
                         if abs(pixels[32 * 2 * header_width + offset + x] - background) > 60) + 1
        ink = [(x, y) for y in range(ROOM_TITLE_HEIGHT) for x in range(avatar_end + 1, icon)
               if abs(pixels[y * 2 * header_width + offset + x] - background) > 90]
        end = max(x for x, y in ink)
        # The ellipsis paints three dots along the baseline in the last 12 px.
        dots = {x for x, y in ink if x > end - 12}
        assert sum(x - 1 not in dots for x in dots) == 3, (pair, offset, dots)
        assert all(34 <= y <= 38 for x, y in ink if x in dots), (pair, offset)
        assert 6 <= icon - end <= 20, (pair, offset, icon, end)
        return min(x for x, y in ink) - avatar_end, min(y for x, y in ink), max(y for x, y in ink)

    # Element has two call buttons where Chatrix has Search, one extra 32 px button and 12 px gap.
    reference = measure(0, history_x - left - 44)
    actual = measure(header_width, history_x - left)
    assert all(abs(a - b) <= 1 for a, b in zip(reference, actual)), (pair, reference, actual)
    print(f"PASS: {theme} {width} truncated title gap, top, bottom: Element {reference}, Chatrix {actual}.", flush=True)


def capture_element(page, shot, session):
    from playwright.sync_api import expect

    # A session reminder can arrive between captures and cover the first room.
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    expect(page.locator("body")).to_have_css("--cpd-font-family-sans", re.compile("Noto Sans"))

    def resize(width):
        page.set_viewport_size({"width": width, "height": HEIGHT})
        page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        separator = page.locator(".mx_Separator").first
        collapsed = separator.get_attribute("data-separator-type") == "bar"
        if width == 1120 and collapsed:
            separator.click()
        if width == 640 and not collapsed:
            separator.dblclick()
        expect(separator).to_have_attribute("data-separator-type", "border" if width == 1120 else "bar")
        if width == 640:
            # Element updates the separator type before the panel finishes collapsing.
            page.wait_for_function("el => el.getBoundingClientRect().x === 69", arg=separator.element_handle())
            bounds = separator.bounding_box()
            assert bounds["x"] == 69 and bounds["width"] == 13, bounds

    def capture_sizes(theme, view):
        for width in WIDTHS:
            resize(width)
            if width == 1120:
                search = page.get_by_test_id("room-list-search")
                expect(search).to_have_css("min-height", "64px")
                expect(search.locator("kbd")).to_have_text("Ctrl K")
                expect(search.get_by_role("button")).to_have_count(1 if view == "room" else 2)
                compose = page.get_by_role("button", name="New conversation", exact=True)
                options = page.get_by_role("button", name="Room Options", exact=True)
                for control in (options, compose):
                    box = control.bounding_box()
                    assert box["height"] == box["width"] == 28 and box["y"] == 84, box
                assert compose.bounding_box()["x"] - options.bounding_box()["x"] == 36
                filters = page.get_by_test_id("primary-filters")
                assert filters.bounding_box()["y"] == 124, filters.bounding_box()
                if view == "room":
                    arrow = page.get_by_role("button", name="Open space menu").bounding_box()
                    assert arrow["width"] == arrow["height"] == 24 and arrow["y"] == 86, arrow
                expect(filters.get_by_role("button", name="Expand filter list")).to_have_css("width", "28px")
                expect(filters.get_by_role("option")).to_have_text(["Unreads", "People", "Rooms", "Mentions"])
                expect(filters.get_by_role("listbox")).to_have_css("gap", "8px")
                expect(filters).to_have_css("padding-bottom", "20px")
            if width == 1120 and view in ("home", "dm"):
                item = page.locator(".mx_RoomListItemView").filter(has_text="Workshop DM")
                expect(item).to_be_visible()
                if view == "dm" or theme == "light":
                    expect(item.get_by_test_id("notification-decoration")).to_have_count(0)
            if theme == "dark" and width == 1120 and view == "home":
                check_element_mention(item)
                item.hover()
                more = item.get_by_role("button", name="More Options")
                bell = item.get_by_role("button", name="Notification options")
                expect(more).to_be_visible()
                expect(bell).to_be_visible()
                expect(item.get_by_test_id("notification-decoration")).to_be_hidden()
                for button in (more, bell):
                    box = button.bounding_box()
                    assert box["height"] == box["width"] == 24, box
                assert bell.bounding_box()["x"] - more.bounding_box()["x"] == 28
                shot("room-actions")
                # The session reminder can also arrive during the screenshot.
                if not bell.is_visible():
                    item.hover()
                    expect(bell).to_be_visible()
                    shot("room-actions")
                bell.click()
                expect(page.get_by_role("menuitem")).to_have_text([
                    "Match default settings", "All messages", "Mentions and keywords", "Mute room",
                ])
                shot("room-notification-options")
                page.keyboard.press("Escape")
                item.hover()
                more.click()
                expect(page.get_by_role("menuitem", name="Mark as read")).to_be_visible()
                shot("room-more-options")
                page.keyboard.press("Escape")
                item.click(button="right", position={"x":90, "y":20})
                expect(page.get_by_role("menuitem", name="Mark as read")).to_be_visible()
                shot("room-context-menu")
                page.get_by_role("menuitem", name="Move to").hover()
                expect(page.get_by_role("menuitem", name="New section")).to_be_visible()
                shot("room-move-menu")
                page.keyboard.press("Escape")
                if page.get_by_role("menuitem", name="Leave room").is_visible():
                    page.keyboard.press("Escape")
                invitation = page.locator(".mx_RoomListItemView").filter(has_text="Workshop invitation")
                invitation.hover()
                expect(invitation.get_by_role("button", name="Notification options")).to_be_visible()
                invitation.get_by_role("button", name="More Options").click()
                expect(page.get_by_role("menuitem", name="Leave room")).to_be_visible()
                shot("invitation-options")
                page.keyboard.press("Escape")
                page.mouse.move(width - 1, HEIGHT - 1)
                expect(bell).to_be_hidden()
                def toggle_previews():
                    options.press("Enter")
                    page.get_by_role("menuitemcheckbox", name="Show message previews").press("Enter")
                    page.keyboard.press("Escape")
                toggle_previews()
                preview = item.get_by_text("bob: Welcome @alice:chatrix.test", exact=True)
                expect(preview).to_be_visible()
                for text, size in ((item.get_by_test_id("room-name"), 15), (preview, 13)):
                    expect(text).to_have_css("font-size", f"{size}px")
                    expect(text).to_have_css("line-height", f"{1.5 * size}px")
                shot("room-previews")
                toggle_previews()
                expect(preview).to_be_hidden()
            if view == "home":
                camera = page.get_by_role("button", name=ADD_PHOTO, exact=True).locator("svg")
                expect(camera).to_be_visible()
                assert camera.bounding_box()["width"] == camera.bounding_box()["height"] == 16
            if view == "dm":
                line = page.locator(".mx_EventTile_highlight").filter(has_text="Welcome").locator(".mx_EventTile_line").first
                expect(line).to_have_css("background-color", "rgb(37, 39, 31)" if theme == "dark" else "rgb(255, 248, 224)")
                sender = page.locator(".mx_EventTile_highlight .mx_DisambiguatedProfile_displayName").first
                expect(sender).to_have_text("bob")
                expect(sender).to_have_css("color", "rgb(254, 132, 162)" if theme == "dark" else "rgb(159, 8, 80)")
                link = line.locator("a").filter(has_text="@alice:chatrix.test")
                expect(link).to_have_css("color", "rgb(122, 172, 244)" if theme == "dark" else "rgb(6, 74, 177)")
                assert sender.bounding_box()["x"] - line.bounding_box()["x"] == 64
                assert sender.bounding_box()["x"] == page.locator(".mx_NewRoomIntro h2").bounding_box()["x"]
                expect(page.locator(".mx_RoomHeader").get_by_role("button", name="People", exact=True)).to_have_count(0)
            if view == "room":
                expect(page.locator(".mx_RoomHeader").get_by_role("button", name="People", exact=True)).to_contain_text("2")
                history = page.locator('.mx_RoomHeader [aria-label="New members see history"]')
                expect(history).to_be_visible()
                assert history.bounding_box()["width"] == history.bounding_box()["height"] == 16
                expect(history).to_have_css("color", "rgb(122, 172, 244)" if theme == "dark" else "rgb(6, 74, 177)")
            if view != "home":
                header = page.locator(".mx_RoomHeader")
                expect(header).to_have_css("padding-left", "18px")
                expect(header).to_have_css("padding-right", "12px")
                expect(header).to_have_css("gap", "12px")
                title = header.locator("button.mx_RoomHeader_infoWrapper").bounding_box()
                assert (title["y"], title["height"]) == (0, ROOM_TITLE_HEIGHT), title
                actions = [header.locator(f'button[aria-label="{name}"]').last for name in ("Threads", "Room info")]
                for action in actions:
                    box = action.bounding_box()
                    assert box["width"] == box["height"] == 32, box
                    expect(action.locator("svg").first).to_have_css("width", "24px")
                assert actions[1].bounding_box()["x"] - actions[0].bounding_box()["x"] == 44
                expect(page.locator(".mx_RoomView_body")).to_contain_text("alice invited bob")
                receipt = page.locator(".mx_ReadReceiptGroup_button").filter(has=page.locator(".mx_BaseAvatar")).last
                expect(receipt).to_be_visible()
                expect(receipt).to_have_accessible_name("bob")
                timestamp = page.locator(".mx_EventTile a.mx_MessageTimestamp").last
                expect(timestamp).to_have_text(re.compile(r"\d\d:\d\d"))
                expect(timestamp).to_have_css("font-size", "10px")
                expect(timestamp).to_have_attribute("href", re.compile(r".+"))
                composer = page.locator(".mx_MessageComposer_wrapper")
                expect(composer).to_have_css("padding-left", "42px")
                expect(composer).to_have_css("padding-right", "16px")
                expect(composer.locator(".mx_MessageComposer_actions")).to_have_css("gap", "6px")
                intro = page.locator(".mx_NewRoomIntro")
                expect(intro).to_have_css("margin-left", "64px")
                expect(intro).to_have_css("margin-bottom", "48px")
                expect(intro.locator("h2")).to_have_css("margin-top", "24px")
                expect(intro.locator("h2")).to_have_css("font-size", "24px")
                expect(intro.locator("h2")).to_have_css("line-height", "30px")
                description = intro.locator("p").first
                expect(description).to_have_css("color", "rgb(128, 137, 148)" if theme == "dark" else "rgb(101, 109, 119)")
                expect(description.locator("strong")).to_have_text("Workshop DM" if view == "dm" else "Encrypted workshop")
                if view == "room":
                    expect(intro.locator(".mx_NewRoomIntro_buttons")).to_have_css("margin-top", "28px")
            for selector in (".mx_ThreadsActivityCentreButton", ".mx_QuickSettingsButton"):
                button = page.locator(selector)
                expect(button).to_be_visible()
                box, icon = button.bounding_box(), button.locator("svg").bounding_box()
                assert (box["width"], box["height"]) == (32, 32)
                assert (icon["width"], icon["height"]) == (24, 24)
            add = page.locator(".mx_SpaceButton_new")
            icon = add.locator("svg").bounding_box()
            assert (icon["width"], icon["height"]) == (18, 18)
            home = page.locator('.mx_SpaceButton[aria-label="Home"]')
            icon = home.locator("svg").first.bounding_box()
            selection = home.locator(".mx_SpaceButton_selectionWrapper").bounding_box()
            assert (icon["width"], icon["height"]) == (18, 18)
            assert (selection["width"], selection["height"]) == (40, 40)
            assert (selection["x"], selection["y"]) == (14, 68), selection
            badge = home.get_by_role("button")
            expect(badge).to_have_text("2" if theme == "dark" and view == "home" else "1")
            expect(badge).to_have_css("background-color", "rgb(213, 25, 40)")
            box = badge.bounding_box()
            assert box == {"x":38, "y":64, "width":20, "height":20}, box
            number = badge.locator(".mx_NotificationBadge_count")
            expect(number).to_have_css("font-size", "10px")
            expect(number).to_have_css("line-height", "14px")
            expect(page.locator('.mx_SpaceButton[aria-label="Lab"]').get_by_role("button")).to_have_count(0)
            lab = page.locator('.mx_SpaceButton[aria-label="Lab"]')
            outline = lab.locator(".mx_SpaceButton_selectionWrapper").bounding_box()
            avatar = lab.locator(".mx_SpaceButton_avatarWrapper").bounding_box()
            assert (outline["width"], outline["height"]) == (40, 40)
            assert (avatar["width"], avatar["height"]) == (32, 32)
            assert (avatar["x"], avatar["y"]) == (18, 120), avatar
            page.mouse.move(width - 1, HEIGHT - 1)
            shot(f"{theme}-{width}-{view}")
            if view == "dm":
                page.keyboard.press("Control+k")
                spotlight.get_by_role("textbox").fill("Welcome")
                spotlight.locator("#mx_SpotlightDialog_button_searchMessages").click()
                hit = page.locator(".mx_RoomView_searchResultsPanel .mx_EventTile_searchHighlight").first
                expect(hit).to_have_text("Welcome")
                close = page.locator(".mx_RightPanel").get_by_role("button", name="Close", exact=True)
                if width == 640:
                    # The pinned release leaves only 238 px for results beside
                    # Room info and clips Welcome. Compare with the card closed.
                    shot(f"{theme}-{width}-search-with-info")
                    close.click()
                    expect(close).to_be_hidden()
                    expect(hit).to_be_visible()
                expect(hit).to_have_css("background-color", "rgb(18, 154, 120)" if theme == "dark" else "rgb(0, 122, 97)")
                summary = page.locator(".mx_RoomSearchAuxPanel").bounding_box()
                assert (summary["y"], summary["height"]) == (64, 84), summary
                print("Element search highlight:", theme, width, hit.bounding_box(),
                      hit.evaluate("el => getComputedStyle(el).backgroundColor"), flush=True)
                page.mouse.move(width - 1, HEIGHT - 1)
                shot(f"{theme}-{width}-search")
                page.locator(".mx_RoomSearchAuxPanel").get_by_role("button", name="Cancel").click()
                expect(hit).to_be_hidden()
                if close.is_visible():
                    close.click()
                    expect(close).to_be_hidden()
            if view == "room":
                receipt.click()
                popup = page.locator(".mx_ReadReceiptGroup_popup")
                person = popup.locator(".mx_ReadReceiptGroup_person")
                expect(person).to_contain_text("bob")
                trigger, box = receipt.bounding_box(), person.bounding_box()
                assert (box["width"], box["height"]) == (196, 46), box
                assert abs(box["x"] + 209 - trigger["x"] - trigger["width"]) <= 1, box
                assert abs(box["y"] + 63 - trigger["y"]) <= 1, box
                page.mouse.move(width - 8, 8)
                shot(f"{theme}-{width}-readers")
                page.keyboard.press("Escape")
                expect(popup).to_be_hidden()
                # The white focus ring covers the outer pixels of the picture.
                # Start the next comparison with both timelines at rest.
                composer.locator("[contenteditable=true]").first.focus()
        page.set_viewport_size({"width": WIDTHS[0], "height": HEIGHT})

    def set_theme(name):
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog = page.locator(".mx_UserSettingsDialog")
        dialog.get_by_text("Appearance", exact=True).first.click()
        dialog.get_by_text(name, exact=True).click()
        expect(dialog.get_by_role("radio", name=name, exact=True)).to_be_checked()
        page.keyboard.press("Escape")

    for theme in ("dark", "light"):
        if theme == "light":
            set_theme("Light")
        page.evaluate("location.hash = '/home'")
        page.locator(".mx_HomePage").get_by_text("Explore Public Rooms").wait_for()
        capture_sizes(theme, "home")
        if theme == "dark":
            page.locator(".mx_Separator").first.click()
            page.get_by_role("button", name="New conversation", exact=True).click()
            expect(page.get_by_role("menuitem")).to_have_text(["Start chat", "New room", "New section"])
            # Its hover tooltip can cover Expand filter list after Escape.
            page.mouse.move(600, 300)
            page.keyboard.press("Escape")
            filters = page.get_by_test_id("primary-filters")
            filters.get_by_role("button", name="Expand filter list").click()
            filters.get_by_role("option", name="Invites").click()
            filters.get_by_role("button", name="Collapse filter list").click()
            expect(filters.get_by_role("option").first).to_have_text("Invites")
            expect(filters.get_by_role("option").first).to_have_attribute("aria-selected", "true")
            filters.get_by_role("option", name="Invites").click()
            expect(filters.get_by_role("option").first).to_have_text("Unreads")
        page.keyboard.press("Control+k")
        spotlight = page.locator(".mx_SpotlightDialog")
        expect(spotlight.get_by_role("textbox")).to_be_focused()
        page.keyboard.type("Workshop DM")
        spotlight.locator(".mx_SpotlightDialog_option").filter(has_text="Workshop DM").first.wait_for()
        page.keyboard.press("Enter")
        expect(page.locator(".mx_RoomHeader")).to_contain_text("Workshop DM")
        page.locator(".mx_EventTile").filter(has_text="Welcome").first.wait_for()
        capture_sizes(theme, "dm")
        page.evaluate("id => location.hash = '/room/' + id", os.environ["CHATRIX_TEST_ROOM"])
        page.locator(".mx_RoomHeader").get_by_text("Encrypted workshop", exact=True).wait_for()
        page.get_by_text("Encryption enabled", exact=True).first.wait_for()
        capture_sizes(theme, "room")
        people = page.locator(".mx_RoomHeader").get_by_role("button", name="People", exact=True)
        people.click()
        members = page.locator(".mx_MemberTileView")
        expect(members).to_have_count(2)
        tile = members.first
        expect(tile).to_have_css("height", "56px")
        expect(tile.locator(".mx_MemberTileView_avatar")).to_have_css("width", "32px")
        expect(tile.locator(".mx_MemberTileView_name")).to_have_css("font-size", "15px")
        print("Element People row and name:", tile.bounding_box(), tile.locator(".mx_MemberTileView_name").bounding_box(), flush=True)
        shot(f"{theme}-people")
        members.last.click()
        profile = page.locator(".mx_UserInfo")
        expect(profile).to_contain_text("@bob:chatrix.test")
        photo = profile.locator(".mx_UserInfo_avatar .mx_BaseAvatar")
        expect(photo).to_have_css("width", "120px")
        expect(photo).to_have_css("height", "120px")
        assert abs(photo.bounding_box()["x"] - 895.5) <= 1 and photo.bounding_box()["y"] == 112, photo.bounding_box()
        power = profile.get_by_role("combobox", name="Power level")
        expect(power).to_have_value("0")
        box = power.bounding_box()
        assert [box[k] for k in ("x", "y", "width", "height")] == [818, 438.5, 275, 38.5], box
        print("Element profile power level:", power.bounding_box(), flush=True)
        labels = ["Send message", "Jump to read receipt", "Share profile", "Mention"]
        rows = [profile.get_by_role("button", name=name, exact=True).bounding_box() for name in labels]
        assert all((row["x"], row["width"], row["height"]) == (817, 277, 40) for row in rows), rows
        print("Element profile picture and actions:", photo.bounding_box(), rows, flush=True)
        page.mouse.move(640, 380)
        shot(f"{theme}-profile")
        controls = [profile.get_by_role("button", name=name, exact=True) for name in MODERATION + ["Ignore"]]
        admin = [list(control.bounding_box().values()) for control in controls]
        print("Element profile moderation:", admin, flush=True)
        assert admin == MODERATION_ROWS, admin
        controls[-1].scroll_into_view_if_needed()
        shot(f"{theme}-moderation")
        profile.locator(".mx_BaseCard_header").get_by_role("button", name="Close", exact=True).click()
        expect(profile).to_have_count(0)
        expect(members).to_have_count(0)
        page.locator(".mx_RoomHeader").get_by_role("button", name="Room info", exact=True).first.click()
        details = page.locator(".mx_RightPanel")
        files = details.get_by_role("menuitem", name="Files", exact=True)
        expect(files).to_be_visible()
        page.mouse.move(150, 300)
        assert files.bounding_box() == {"x":801, "y":600, "width":309, "height":40}, files.bounding_box()
        shot(f"{theme}-info")
        files.click()
        panel = page.locator(".mx_FilePanel")
        title = panel.get_by_text("No files visible in this room", exact=True)
        expect(title).to_be_visible()
        expect(panel.locator(".mx_BaseCard_header")).to_have_css("height", "64px")
        bounds = title.bounding_box()
        assert bounds["x"] == 841 and abs(bounds["y"] - 311) <= 1, bounds
        assert bounds["width"] == 199 and bounds["height"] == 51, bounds
        page.mouse.move(150, 300)
        shot(f"{theme}-files")
        panel.get_by_role("button", name="Close", exact=True).click()
        expect(panel).to_be_hidden()
        for name, title, expected in EMPTY_CARDS:
            page.locator(".mx_RoomHeader").get_by_role("button", name="Room info", exact=True).first.click()
            # The pin count is part of the accessible name in Element.
            details.get_by_role("menuitem", name=name, exact=name != "Pinned messages").click()
            empty = details.locator(".mx_EmptyState").get_by_text(title, exact=True)
            expect(empty).to_be_visible()
            box = empty.bounding_box()
            assert tuple(box[key] for key in ("x", "y", "width", "height")) == expected, (name, box)
            if name == "Extensions":
                add = details.get_by_role("button", name="Add extensions", exact=True)
                assert add.bounding_box() == {"x":817, "y":88, "width":277, "height":36}
            page.mouse.move(150, 300)
            shot(f"{theme}-{name.lower().replace(' ', '-')}")
            details.get_by_role("button", name="Close", exact=True).click()
            expect(empty).to_be_hidden()
    page.locator(".mx_Separator").first.click()
    page.evaluate("location.hash = '/home'")
    page.locator(".mx_HomePage").get_by_text("Explore Public Rooms").wait_for()
    lab = page.locator('.mx_SpaceButton[aria-label="Lab"]')
    lab.click()
    workshop = page.get_by_test_id("room-name").filter(has_text="Encrypted workshop")
    workshop.click(button="right")
    page.get_by_role("menuitem", name="Mark as unread").click()
    marked = lab.get_by_role("button")
    expect(marked).to_have_text("")
    expect(marked).to_have_css("background-color", "rgb(101, 109, 119)")
    assert marked.bounding_box() == {"x":38, "y":112, "width":20, "height":20}, marked.bounding_box()
    workshop.click(button="right")
    page.get_by_role("menuitem", name="Mark as read", exact=True).click()
    expect(marked).to_have_count(0)
    print("PASS: Element showed a solid grey rail counter for a manual unread mark and cleared it on Mark as read.", flush=True)
    filters = page.get_by_test_id("primary-filters")
    empty = page.get_by_test_id("empty-room-list")
    for name in ("Unreads", "Mentions", "Invites"):
        if name == "Invites":
            filters.get_by_role("button", name="Expand filter list").click()
        filters.get_by_role("option", name=name).click()
        button = empty.get_by_role("button", name="Show all chats" if name == "Unreads" else "See all activity")
        expect(button).to_be_visible()
        if name == "Mentions":
            shot("empty-mentions")
            box = button.bounding_box()
            print("Element empty Mentions:", box, flush=True)
            assert box["height"] == 48 and abs(box["y"] - 356) <= 1
        button.click()
        expect(workshop).to_be_visible()
    print("PASS: Element cleared empty Unreads, Mentions and Invites filters with the action below each notice.", flush=True)

    workshop.click()
    populate_header(session)
    header = page.locator(".mx_RoomHeader")
    title = header.locator(".mx_RoomHeader_infoWrapper")
    name = title.locator(".mx_RoomHeader_truncated")
    expect(name).to_have_text(LONG_NAME)
    expect(page.locator(".mx_NewRoomIntro")).to_contain_text(TOPIC)
    expect(header).not_to_contain_text(TOPIC)
    expect(name).to_have_css("font-size", "17px")
    expect(name).to_have_css("font-weight", "600")
    expect(name).to_have_css("-webkit-line-clamp", "1")
    expect(name).to_have_css("text-overflow", "ellipsis")
    for theme in ("light", "dark"):
        if theme == "dark":
            set_theme("Dark")
        for width in WIDTHS:
            resize(width)
            page.mouse.move(width - 1, HEIGHT - 1)
            shot(f"{theme}-{width}-header")
            box = name.bounding_box()
            history = title.locator(".mx_RoomHeader_icon").bounding_box()
            action = header.get_by_role("button", name="Video call", exact=True).bounding_box()
            assert (box["y"], box["height"]) == (18.75, 25.5), box
            assert name.evaluate("el => el.scrollHeight > el.clientHeight")
            assert history["x"] - box["x"] - box["width"] == 6, (box, history)
            assert action["x"] - history["x"] - history["width"] == 64, (history, action)
            assert title.bounding_box()["height"] == ROOM_TITLE_HEIGHT
            title.click(position={"x": 12, "y": 2})
            topic = page.locator(".mx_RoomSummaryCard_topic_container")
            expect(topic).to_contain_text(TOPIC)
            title.click(position={"x": 12, "y": ROOM_TITLE_HEIGHT - 3})
            expect(topic).to_be_hidden()
        page.set_viewport_size({"width": WIDTHS[0], "height": HEIGHT})


def capture_chatrix(app, output, until):
    def capture_sizes(theme, view, marker):
        for width in WIDTHS:
            app.xdo("windowsize", "--sync", app.window, width, HEIGHT)
            app.see(marker, left=440 if width == 1120 else 80)
            if width == 640:
                grip = json.loads(app.accessible_controls("--splitter-bounds", "Resize rooms"))
                assert grip == [68, 0, 14, HEIGHT], grip
                ink = (236,237,239) if theme == "dark" else (23,25,28)
                until("two vertical strokes on the room divider", lambda:
                      app.color_area(ink, "1x12+73+364") == app.color_area(ink, "1x12+76+364") == 12)
            if width == 1120:
                jump = app.button_bounds("Jump to room")
                assert jump[0] == 80 and abs(jump[1] - 14) <= 1 and jump[3] == 36, jump
                compose = app.button_bounds("New conversation")
                options = app.button_bounds("Room Options")
                assert compose == [395, 84, 28, 28] and options == [359, 84, 28, 28], (compose, options)
                more = app.button_bounds("Expand filter list")
                assert more[1:] == [125, 28, 28], more
                chips = [app.button_bounds("Filter by " + name) for name in ("Unreads", "People", "Rooms", "Mentions")]
                assert all(chip[1] + 1 == more[1] and chip[3] == 30 for chip in chips), (chips, more)
                assert all(abs(b[0] - a[0] - a[2] - 8) <= 1 for a, b in zip(chips, chips[1:])), chips
                assert "Filter by Invites" not in json.loads(app.accessible_controls())
                if view == "room":
                    assert app.button_bounds("Open space menu")[1:] == [86, 24, 24]
                    assert "Explore public rooms" not in json.loads(app.accessible_controls())
                    assert 345 <= jump[2] <= 348, jump
                else:
                    explore = app.button_bounds("Explore public rooms")
                    assert explore[0] - jump[0] - jump[2] == 8 and explore[1:] == [jump[1], 36, 36], (jump, explore)
            if view != "home":
                app.xdo("mousemove", "--window", app.window, width - 8, 8)
                left = 440 if width == 1120 else 82
                ink = (128,137,148) if theme == "dark" else (101,109,119)
                until("secondary text in the introduction", lambda:
                      app.word_ink("beginning" if view == "dm" else "start", ink, left, width))
                assert app.button_bounds("Open room settings") == [left + 18, 12, 40, 40]
                controls = [app.button_bounds(label) for label in ("Search this room", "Threads", "Room info")]
                assert all(rect[1:] == [16, 32, 32] for rect in controls), controls
                assert all(b[0] - a[0] == 44 for a, b in zip(controls, controls[1:])), controls
                if view == "room":
                    people = app.button_bounds("2 members")
                    assert people[0] - controls[-1][0] == 44 and people[1] == 16 and people[3] == 32, people
                    controls.append(people)
                assert controls[-1][0] + controls[-1][2] == width - 12, controls
                warning = "Messages in this room are not end-to-end encrypted"
                until("composer encryption status", lambda:
                      (warning in json.loads(app.accessible_controls("--status"))) == (view == "dm"))
                send = app.button_bounds("Send message")
                emoji = app.button_bounds("Choose room emoji")
                attach = app.button_bounds("Attach a file")
                more = app.button_bounds("More message options")
                assert more == [attach[0] + 32, *attach[1:]], (attach, more)
                assert send[0] < emoji[0] and attach[0] - emoji[0] == 32, (send, emoji, attach)
                assert emoji[1:] == attach[1:] and attach[2:] == [26, 26], (emoji, attach)
                assert abs(attach[1] + 13 - (HEIGHT - 42)) <= 2, attach
                def invitation():
                    words = app.words(enlarged=True, region=(440 if width == 1120 else 82, width))
                    for i, word in enumerate(words):
                        if word["text"].lower() != "invited" or not i or i+1 == len(words):
                            continue
                        sender = words[i-1]
                        if sender["text"].lower() == "alice" and words[i+1]["text"].lower() == "bob":
                            return any(abs(int(w["left"]) - int(sender["left"])) <= 3 and
                                       w["text"].lower() == "alice" and int(w["top"]) < int(sender["top"])
                                       for w in words)
                until("invitation names aligned with the creator", invitation)
                rx, ry, rw, rh = app.button_bounds("Read by bob")
                assert (rw, rh) == (24, 24) and width - rx - rw == 42, (rx, ry, rw, rh)
                until("Bob's implicit receipt on his latest event",
                      lambda: app.color_area((42,191,206), f"{rw}x{rh}+{rx}+{ry}") > 100)
                clock = until("latest event timestamp link", lambda: next((s for s in json.loads(app.accessible_controls())
                              if re.fullmatch(r"Go to message: \d{4}-\d\d-\d\d \d\d:\d\d", s)), None))
                cx, cy, cw, ch = app.button_bounds(clock)
                assert abs(cx + cw / 2 - (481 if width == 1120 else 123)) <= 1, (cx, cw)
                assert abs(cy + ch / 2 - ry - rh / 2) <= 6, (cy, ch, ry, rh)
            if view == "dm":
                x, y, w, h = app.button_bounds("View profile: bob")
                assert (w, h) == (52, 52) and abs(x - (522 if width == 1120 else 164)) <= 2, (x, y, w, h)
                sx, sy, sw, sh = app.button_bounds("bob (@bob:chatrix.test)")
                ink = (254, 132, 162) if theme == "dark" else (159, 8, 80)
                until("Element's sender color on Bob's name", lambda: app.color_area(ink, f"{sw}x{sh}+{sx}+{sy}") > 10)
                color = (37, 39, 31) if theme == "dark" else (255, 248, 224)
                message, area = None, None
                def highlighted():
                    # The timeline can settle after the first post-resize frame.
                    # Measure the current text position with its current pixels.
                    nonlocal message, area
                    message = app.see("Welcome", left=440 if width == 1120 else 80)
                    area = f"300x24+{message['left']}+{int(message['top']) - 3}"
                    return app.color_area(color, area) > 1200
                try:
                    until("received mention highlighted in the conversation", highlighted)
                except AssertionError:
                    app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-{width}-mention-failure.png"))
                    print("Mention bounds:", message, "highlight pixels:", app.color_area(color, area), flush=True)
                    raise
                ax, ay, aw, ah = app.button_bounds("View sender profile: bob")
                assert (aw, ah) == (30, 30) and x - ax == 56, (x, ax, aw, ah)
                assert sx == x and abs(int(message["left"]) - x) <= 2, (x, sx, message)
                ink = (122, 172, 244) if theme == "dark" else (6, 74, 177)
                area = f"150x22+{x+65}+{int(message['top'])-3}"
                if not app.text_ink(ink, area):
                    app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-{width}-link-failure.png"))
                    raise AssertionError((ink, area))
                # The last event's clock sits on the highlighted gutter.
                area = f"60x12+{x-62}+{message['top']}"
                background = app.color_area(color, area)
                assert 400 < background < 690, (area, background)
            if view == "room":
                hx, hy, hw, hh = json.loads(app.accessible_controls("--image-bounds", "New members see history"))
                assert (hw, hh) == (16, 16) and abs(hy + 8 - 32) <= 1, (hx, hy, hw, hh)
                ink = (122,172,244) if theme == "dark" else (6,74,177)
                until("visible history icon", lambda: app.text_ink(ink, f"16x16+{hx}+{hy}"))
                x, y, w, h = app.button_bounds("View room picture: Encrypted workshop")
                assert (w, h) == (52, 52)
                tx, ty, _, th = app.button_bounds("Add a topic")
                ix, iy, _, ih = app.button_bounds("Invite to Lab")
                assert ix == tx and abs(iy - ty - th - 28) <= 1 and ih == 40, (tx, ty, th, ix, iy, ih)
                photo_left = left + 75
                until("Bob's photo in the group header",
                      lambda: app.color_area((42,191,206), f"{width-photo_left}x60+{photo_left}+0") > 120)
            if view == "home":
                x, y, w, h = app.button_bounds(ADD_PHOTO)
                assert (w, h) == (52, 52)
                ink = (128,137,148) if theme == "dark" else (101,109,119)
                until("camera on the account avatar", lambda: app.color_area(ink, f"16x16+{x+37}+{y+37}") > 55)
            if width == 1120 and view in ("home", "dm"):
                unread = view == "home" and theme == "dark"
                before = app.button_bounds("Workshop DM, 1 mentions" if unread else "Workshop DM", 68, 440)
                x, y, w, h = before
                badge_area = f"52x{h}+{x + w - 68}+{y}"
                if unread:
                    dm = app.see("DM", left=70, right=410)
                    until("unread DM has the green notification counter",
                          lambda: app.color_area((18, 154, 120), badge_area) > 180)
                    check_chatrix_mention(app, before)
                    app.xdo("mousemove", "--window", app.window, int(dm["left"]), int(dm["top"]))
                    bx, by, bw, bh = app.button_bounds("Notification options: Workshop DM")
                    until("hover replaced both mention and count", lambda: app.color_area((18, 154, 120), badge_area) == 0)
                    app.run("import", "-window", app.window, str(output / "chatrix-room-actions.png"))
                    app.xdo("mousemove", "--window", app.window, bx + 2, by + 3, "click", 1)
                    for i, label in enumerate(["Match default settings", "All messages", "Mentions and keywords", "Mute room"]):
                        x, y, w, h = app.button_bounds(label)
                        assert (x, y, h) == (bx + 8, by + bh + 26 + 40 * i, 40), (label, x, y, w, h)
                    app.run("import", "-window", app.window, str(output / "chatrix-room-notification-options.png"))
                    app.xdo("mousemove", "--window", app.window, width - 8, 8, "click", 1)
                    until("outside click dismissed notification choices", lambda: "Mute room" not in json.loads(app.accessible_controls()))
                    until("leaving the row restored its count", lambda: app.color_area((18, 154, 120), badge_area) > 180)
                    app.xdo("mousemove", "--window", app.window, int(dm["left"]), int(dm["top"]))
                    mx, my, mw, mh = app.button_bounds("More Options: Workshop DM")
                    app.xdo("mousemove", "--window", app.window, mx + mw - 2, my + 2, "click", 1)
                    for offset, label in [(0, "Mark Workshop DM as read"), (40, "Favourite Workshop DM"),
                                          (80, "Set low priority for Workshop DM"), (121, "Move Workshop DM to section"),
                                          (162, "Leave Workshop DM")]:
                        x, y, w, h = app.button_bounds(label)
                        assert (x, y, h) == (mx + 8, my + mh + 26 + offset, 40), (label, x, y, w, h)
                    assert app.button_bounds("Workshop DM, 1 mentions") == before
                    assert not json.loads(app.accessible_controls("--pressed", "Favourite Workshop DM"))
                    app.run("import", "-window", app.window, str(output / "chatrix-room-more-options.png"))
                    app.xdo("mousemove", "--window", app.window, width - 8, 8, "click", 1)
                    until("leaving More Options restored the count", lambda: app.color_area((18, 154, 120), badge_area) > 180)
                    check_chatrix_mention(app, before)
                    print("PASS: More Options opened below the DM button. All five actions fit without moving the row. Outside dismissal restored its mention.", flush=True)
                    rx, ry = before[0] + 90, before[1] + 20
                    app.xdo("mousemove", "--window", app.window, rx, ry, "click", 3)
                    assert app.button_bounds("Mark Workshop DM as read")[:2] == [rx + 8, ry + 18]
                    assert app.button_bounds("Workshop DM, 1 mentions") == before
                    app.run("import", "-window", app.window, str(output / "chatrix-room-context-menu.png"))
                    dx, dy, dw, dh = app.button_bounds("Move Workshop DM to section")
                    app.xdo("mousemove", "--window", app.window, dx + dw // 2, dy + dh // 2)
                    nx, ny, nw, nh = app.button_bounds("New section for Workshop DM")
                    assert (nx, ny, nw, nh) == (dx + dw + 16, dy, 184, 40), (dx, dy, dw, dh, nx, ny, nw, nh)
                    assert app.button_bounds("Workshop DM, 1 mentions") == before
                    app.run("import", "-window", app.window, str(output / "chatrix-room-move-menu.png"))
                    ax, ay, aw, ah = app.button_bounds("Notifications for Workshop DM")
                    app.xdo("mousemove", "--window", app.window, ax + aw // 2, ay + ah // 2)
                    until("hovering another action closed only Move to", lambda:
                          "New section for Workshop DM" not in json.loads(app.accessible_controls()))
                    assert app.button_bounds("Move Workshop DM to section") == [dx, dy, dw, dh]
                    app.xdo("mousemove", "--window", app.window, dx + dw // 2, dy + dh // 2)
                    app.button_bounds("New section for Workshop DM")
                    app.xdo("mousemove", "--window", app.window, nx + nw // 2, ny + nh // 2, "click", 1)
                    app.button_bounds("Cancel section")
                    app.press_button("Cancel section")
                    app.button_bounds("New section for Workshop DM")
                    print("PASS: hovering Move to showed New section beside the DM menu. A real click opened the form and Cancel restored both menus.", flush=True)
                    app.xdo("key", "Escape")
                    until("Escape returned to Move to", lambda:
                          "Move Workshop DM to section" in json.loads(app.accessible_controls("--focused")))
                    app.xdo("key", "Escape")
                    until("dismissed context menu", lambda: "Close menu for Workshop DM" not in json.loads(app.accessible_controls()))
                    print("PASS: right-click opened the context menu at the pointer. The DM stayed in place.", flush=True)
                    invitation = "Workshop invitation"
                    x, y, w, h = app.button_bounds("Invitation to " + invitation)
                    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
                    mx, my, mw, mh = app.button_bounds("More Options: " + invitation)
                    assert app.button_bounds("Notification options: " + invitation) == [mx + 28, my, mw, mh]
                    app.xdo("mousemove", "--window", app.window, mx + mw // 2, my + mh // 2, "click", 1)
                    for offset, label in [(0, "Mark Workshop invitation as read"), (40, "Favourite Workshop invitation"),
                                          (80, "Set low priority for Workshop invitation"), (121, "Copy link to Workshop invitation"),
                                          (161, "Move Workshop invitation to section"), (202, "Leave Workshop invitation")]:
                        x, y, w, h = app.button_bounds(label)
                        assert (x, y, h) == (mx + 8, my + mh + 26 + offset, 40), (label, x, y, w, h)
                    app.run("import", "-window", app.window, str(output / "chatrix-invitation-options.png"))
                    app.xdo("mousemove", "--window", app.window, width - 8, 8, "click", 1)
                    until("invitation menu dismissed", lambda: "Leave Workshop invitation" not in json.loads(app.accessible_controls()))
                    print("PASS: the pending invitation had both shortcuts and six actions, including Copy room link.", flush=True)
                    app.press_button("Room Options")
                    app.press_button("Show message previews: off")
                    def preview_words():
                        return {r["text"]:r for r in app.words(enlarged=True, region=(68, 438))}
                    until("DM preview in the room list", lambda: {"bob:", "Welcome"} <= preview_words().keys())
                    app.run("import", "-window", app.window, str(output / "chatrix-room-previews.png"))
                    assert app.button_bounds("Workshop DM, 1 mentions") == before
                    words = preview_words()
                    assert 18 <= int(words["bob:"]["top"]) - int(words["DM"]["top"]) <= 23, words
                    assert abs(int(words["bob:"]["left"]) - 133) <= 2
                    print("PASS: both lists showed bob: Welcome below Workshop DM. Turning previews on kept the same row bounds.", flush=True)
                    app.press_button("Room Options")
                    app.press_button("Show message previews: on")
                    until("DM preview hidden", lambda: "Welcome" not in preview_words())
                else:
                    accent = (18, 154, 120) if theme == "dark" else (0, 122, 97)
                    assert app.color_area(accent, badge_area) == 0, "the read DM still has a mention or counter"
            assert app.button_bounds("Account menu") == [18, 12, 36, 36]
            rail_ink = (128,137,148) if theme == "dark" else (101,109,119)
            for label, top in (("Thread activity centre", 652), ("Quick settings", 696)):
                x, y, w, h = app.button_bounds(label)
                assert (x, y, w, h) == (18, top, 32, 32), (label, x, y, w, h)
                until("visible rail icon: " + label, lambda: app.color_area(rail_ink, f"{w}x{h}+{x}+{y}") > 60)
            x, y, w, h = app.button_bounds("Create space")
            assert (x, w, h) == (14, 40, 40), (x, y, w, h)
            add_top = y
            def add_ink():
                # The 1.5 px strokes are antialiased in linear colour space.
                # Count contrasting pixels rather than requiring opaque text colour.
                pixels = subprocess.check_output(["import", "-window", app.window, "-crop",
                    f"18x18+{x+11}+{y+11}", "-depth", "8", "rgb:-"], env=app.env)
                return sum(min(pixel) > 100 if theme == "dark" else max(pixel) < 180
                           for pixel in zip(pixels[::3], pixels[1::3], pixels[2::3]))
            try:
                until("visible Create space icon", lambda: add_ink() >= 20)
            except AssertionError:
                app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-{width}-add-failure.png"))
                print("Create space bounds:", (x, y, w, h), "ink pixels:", add_ink(), flush=True)
                raise
            x, y, w, h = app.button_bounds("Home")
            assert (x, y, w, h) == (12, 64, 44, 48), (x, y, w, h)
            until("visible Home icon", lambda: app.color_area(rail_ink, f"18x18+{x+13}+{y+15}") > 60)
            tile = (29,30,35) if theme == "dark" else (240,242,245)
            until("Home tile", lambda: app.color_area(tile, "32x32+18+72") > 600)
            count = 2 if theme == "dark" and view == "home" else 1
            label = f"Home: {count} notifications, mentions or invitations. Open first unread room"
            bx, by, bw, bh = app.button_bounds(label)
            assert (bx, by, bw, bh) == (38, 64, 20, 20), (bx, by, bw, bh)
            until("red Home notification badge", lambda: app.color_area((213,25,40), "16x16+40+66") > 120)
            assert not any(name.startswith("Lab:") for name in json.loads(app.accessible_controls())), "DM counted outside Home"
            lx, ly, lw, lh = app.button_bounds("Lab")
            assert (lx, ly, lw, lh) == (12, 112, 44, 48) and add_top == 164, (lx, ly, lw, lh, add_top)
            if view == "room":
                color = (236,237,239) if theme == "dark" else (23,25,28)
                until("selected space outline", lambda: app.color_area(color, f"40x40+{lx+2}+{ly+4}") > 180)
            basename = f"{theme}-{width}-{view}.png"
            path = output / ("chatrix-" + basename)
            app.run("import", "-window", app.window, str(path))
            reference = output / ("element-" + basename)
            for image in (path, reference):
                assert subprocess.check_output(["identify", "-format", "%wx%h", image]).decode() == f"{width}x{HEIGHT}"
            subprocess.run(["convert", reference, path, "+append", output / ("pair-" + basename)], check=True)
            if view != "home":
                check_encryption_card(reference, path, theme, view, width)
            if view == "dm":
                check_sender_line(reference, path, theme, width)
                app.xdo("key", "ctrl+k")
                app.button_bounds("Close room switcher")
                app.xdo("type", "Welcome")
                app.xdo("key", "Return")
                _, y, _, h = app.button_bounds("Show message from bob: Welcome @alice:chatrix.test")
                assert y + h == HEIGHT - 18, (width, y, h)
                _, join_y, _, join_h = app.button_bounds("Show context: bob joined the room")
                assert join_y + join_h == y and join_h == 20, (join_y, join_h, y)
                assert "Search earlier messages" not in json.loads(app.accessible_controls())
                app.see("results", left=left)
                assert app.button_bounds("Close", left, width) == [width - 44, 90, 32, 32]
                sx, sy, sw, sh = app.button_bounds("Search all rooms")
                assert abs(sy + sh / 2 - 106) <= 1 and sx + sw == width - 62, (sx, sy, sw, sh)
                color = bytes.fromhex("129a78" if theme == "dark" else "007a61")
                area = f"74x26+{left+122}+696"
                until("highlight painted", lambda: app.color_area(color, area) > 400)
                basename = f"{theme}-{width}-search.png"
                path = output / ("chatrix-" + basename)
                app.run("import", "-window", app.window, str(path))
                reference = output / ("element-" + basename)
                subprocess.run(["convert", reference, path, "+append", output / ("pair-" + basename)], check=True)
                for image in (reference, path):
                    # Element keeps Room info open at 1120, so its DM wraps.
                    beside_info = image == reference and width == 1120
                    x = 456 if beside_info else left + 12
                    right = 800 if beside_info else width
                    tile = subprocess.check_output(["convert", image, "-crop", f"40x40+{x}+86", "-depth", "8", "rgb:-"])
                    assert tile.count(bytes.fromhex("1d1f24" if theme == "dark" else "f0f2f5")) > 1300, image
                    close = subprocess.check_output(["convert", image, "-crop", f"32x32+{right-44}+90", "-depth", "8", "rgb:-"])
                    assert close.count(bytes.fromhex("fd3e3c" if theme == "dark" else "d51928")) >= 8, image
                    top = 652 if beside_info else 696
                    pixels = subprocess.check_output(["convert", image, "-crop", f"74x26+{left+122}+{top}", "-depth", "8", "rgb:-"])
                    assert pixels.count(color) > 400, (image, pixels.count(color))
                    gutter = subprocess.check_output(["convert", image, "-crop", f"48x26+{left+70}+{top}", "-depth", "8", "rgb:-"])
                    assert gutter.count(bytes.fromhex("25271f" if theme == "dark" else "fff8e0")) > 1200, image
                print(f"PASS: {theme} {width} Welcome kept the mention background beside the search highlight.", flush=True)
                app.xdo("key", "Escape")
                app.button_bounds("View sender profile: bob")
            if view == "room":
                check_join_line(reference, path, theme, width)
                join = app.button_bounds("View sender profile: bob")
                invite = app.button_bounds("View sender profile: alice")
                assert join[0] == invite[0] == left + 82 and join[2:] == invite[2:] == [14, 14], (join, invite)
                assert join[1] - invite[1] == 21, (join, invite)
                def clock_count():
                    return sum(s.startswith("Go to message: ") for s in json.loads(app.accessible_controls("--text")))
                until("only the latest clock before hover", lambda: clock_count() == 1)
                picture = app.button_bounds("View room picture: Encrypted workshop")
                title = app.see("Encryption", left=left)
                y = int(title["top"]) + int(title["height"]) // 2
                area = f"46x24+{left+18}+{y-12}"
                background = (16,19,23) if theme == "dark" else (255,255,255)
                blank = app.color_area(background, area)
                app.xdo("mousemove", "--window", app.window, int(title["left"]) + 10, y)
                until("hover shows the encryption event clock", lambda: clock_count() == 2)
                assert app.button_bounds("View room picture: Encrypted workshop") == picture
                until("clock beside the encryption title", lambda: app.color_area(background, area) < blank - 40)
                app.xdo("mousemove", "--window", app.window, width - 8, 8)
                until("leaving hides only the encryption clock", lambda: clock_count() == 1)
                assert app.color_area(background, area) == blank
                app.xdo("mousemove", "--window", app.window, rx + rw // 2, ry + rh // 2, "click", 1)
                reader = until("Bob's receipt time", lambda: next((s for s in json.loads(app.accessible_controls())
                               if s.startswith("View profile: bob, ")), None))
                assert app.button_bounds(reader) == [rx + rw - 209, ry - 63, 196, 46]
                assert app.button_bounds("Read by bob") == [rx, ry, rw, rh]
                app.xdo("mousemove", "--window", app.window, width - 8, 8)
                basename = f"{theme}-{width}-readers.png"
                path = output / ("chatrix-" + basename)
                app.run("import", "-window", app.window, str(path))
                subprocess.run(["convert", output / ("element-" + basename), path, "+append", output / ("pair-" + basename)], check=True)
                app.xdo("key", "Escape")
                until("focus back on Bob's receipt", lambda: "Read by bob" in json.loads(app.accessible_controls("--focused")))
                app.type_message("")
            if view == "dm" and width == 640:
                app.press_button("bob (@bob:chatrix.test)")
                app.button_bounds("Send message to bob")
                app.press_button("Close profile")
                app.press_button("View profile: bob")
                app.button_bounds("Send message to bob")
                app.press_button("Close profile")
                app.button_bounds("View profile: bob")
            if view == "room" and width == 640:
                app.press_button("View sender profile: bob")
                app.button_bounds("Send message to bob")
                app.press_button("Close profile")
                app.press_button("View room picture: Encrypted workshop")
                app.button_bounds("Download image")
                assert not {"Image options", "View image in room"}.intersection(json.loads(app.accessible_controls()))
                until("original room photo", lambda: app.color_area((237,74,163), "160x160+240+300") >= 4000)
                app.press_button("Zoom in")
                until("enlarged room photo", lambda: app.color_area((237,74,163), "160x160+240+300") > 4500)
                app.xdo("key", "Escape")
                app.button_bounds("View room picture: Encrypted workshop")
            if view != "home":
                name = "Workshop DM" if view == "dm" else "Encrypted workshop"
                for edge, opening in ((2, True), (ROOM_TITLE_HEIGHT - 3, False)):
                    # Room info shrinks the wide header and covers the right side of the narrow one.
                    x, y, w, h = app.button_bounds("Room info: " + name)
                    assert (y, h) == (0, ROOM_TITLE_HEIGHT) and w > 12, (name, x, y, w, h)
                    app.xdo("mousemove", "--window", app.window, x + 12, y + edge, "click", 1)
                    until(f"Room info {'opened' if opening else 'closed'} from {name} at y={edge}", lambda:
                          ("Search messages…" in json.loads(app.accessible_controls())) == opening)
                print(f"PASS: {theme} {width} {name} title matched Element at {h} px. Both edges toggled Room info.", flush=True)
        app.xdo("windowsize", "--sync", app.window, WIDTHS[0], HEIGHT)

    def set_theme(name):
        app.open_settings()
        app.press_button("Appearance")
        app.click(name)
        until(f"{name} theme applied", lambda: app.corner() == ("ffffff" if name == "Light" else "101317"))
        app.click("chat")

    app.click("Close", left=800)
    for theme in ("dark", "light"):
        if theme == "light":
            set_theme("Light")
        app.xdo("key", "ctrl+alt+h")
        capture_sizes(theme, "home", "Welcome")
        app.click("DM", left=68, right=440)
        capture_sizes(theme, "dm", "bob")
        app.click("Lab", right=68)
        app.click("Encrypted", left=68, right=440)
        capture_sizes(theme, "room", "Encryption")
        app.press_button("2 members")
        rows = [app.button_bounds("View member profile: " + name, 800, 1120) for name in ("alice", "bob")]
        assert all(x == 801 and w == 309 and h == 56 for x, _, w, h in rows), rows
        assert rows[0][1] in (176, 177), rows
        assert rows[1][1] - rows[0][1] == 56, rows
        until("Bob's photo in People", lambda: app.color_area((42, 191, 206), f"32x32+817+{rows[1][1]+12}") > 720)
        app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-people.png"))
        pair_people(output, theme)
        app.open_member("bob")
        photo = app.button_bounds("View profile picture: bob")
        assert photo[0] in (895, 896) and photo[1:] == [112, 120, 120], photo
        until("120 px profile picture", lambda: app.color_area((42, 191, 206), "120x120+895+112") > 11000)
        for label, x in (("Back to People", 817), ("Close profile", 1076)):
            bounds = app.button_bounds(label)
            assert bounds[0] == x and bounds[1] in (17, 18) and bounds[2:] == [28, 28], bounds
        labels = ["Send message to bob", "Jump to read receipt", "Share profile", "Mention"]
        power = app.button_bounds("Power level: Default")
        assert power == [817, 438, 277, 40], power
        print("Chatrix profile power level:", power, flush=True)
        rows = [app.button_bounds(label) for label in labels]
        assert rows == [[817, 491+40*i, 277, 40] for i in range(4)], rows
        app.xdo("mousemove", "--window", app.window, 640, 380)
        path = output / f"chatrix-{theme}-profile.png"
        app.run("import", "-window", app.window, str(path))
        subprocess.run(["convert", output / f"element-{theme}-profile.png", path, "+append",
                        output / f"pair-{theme}-profile.png"], check=True)
        admin = [app.button_bounds(label, 800, 1120) for label in MODERATION + ["Ignore user"]]
        print("Chatrix profile moderation:", admin, flush=True)
        assert admin == MODERATION_ROWS, admin
        app.focus_button("Send message to bob")
        app.xdo("key", "End")
        until("last profile action visible", lambda: app.button_bounds("Ignore user")[1] == 684)
        app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-moderation.png"))
        pair = pair_panel(output, theme, "moderation")
        pixels = subprocess.check_output(["convert", pair, "-depth", "8", "rgb:-"])
        critical = bytes.fromhex("fd3e3c" if theme == "dark" else "d51928")
        for offset in (0, 320):
            for _, top, _, _ in admin:
                ink = sum(pixels[3*(640*y+offset+17):3*(640*y+offset+294)].count(critical)
                          for y in range(top-177, top-137))
                assert ink > 45, (theme, offset, top, ink)
        app.press_button("Back to People")
        until("People restored", lambda: "Close profile" not in json.loads(app.accessible_controls()))
        print("Chatrix profile picture and actions:", photo, rows, flush=True)
        app.press_button("2 members")
        until("closed People", lambda: "View member profile: bob" not in json.loads(app.accessible_controls()))
        app.press_button("Room info")
        picture = app.button_bounds("View room picture: Encrypted workshop", 800, 1120)
        assert picture == [915, 84, 80, 80], picture
        search = app.button_bounds("Search messages…", 800, 1120)
        assert search[0] == 817 and search[1] in (13, 14) and search[2:] == [247, 36], search
        for action, top in (("Favourite", 367), ("Invite", 407), ("People", 480), ("Threads", 520),
                            ("Pinned messages", 560), ("Files", 600), ("Extensions", 640),
                            ("Polls", 753), ("Export chat", 793), ("Room settings", 833),
                            ("Report room", 906), ("Leave room", 946)):
            bounds = app.button_bounds(action, 800, 1120)
            assert bounds == [801, top, 309, 40], (action, bounds)
        print(f"PASS: {theme} Room info matched Element's picture, 40 px actions and section spacing.", flush=True)
        app.xdo("mousemove", "--window", app.window, 150, 300)
        app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-info.png"))
        pair_info(output, theme)
        app.click_room_action("Files")
        title = "No files visible in this room"
        bounds = until("empty Files", lambda: app.accessible_controls("--status-bounds", title, "800", "1120").strip())
        assert "Load earlier files" not in json.loads(app.accessible_controls())
        x, y, w, h = json.loads(bounds)
        assert abs(x + w / 2 - 940.5) <= 1 and abs(y - 311) <= 2 and h == 52, bounds
        print(f"PASS: {theme} empty Files title wrapped to two lines at {bounds}. Element used [841, 310.75, 199, 51].", flush=True)
        app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-files.png"))
        pair_files(output, theme)
        for name, title, expected in EMPTY_CARDS:
            app.press_button("Back to room info")
            app.click_room_action(name)
            bounds = until(title, lambda: app.accessible_controls("--status-bounds", title, "800", "1120").strip())
            box = json.loads(bounds)
            assert all(abs(a - b) <= 2 for a, b in zip(box, expected)), (name, box, expected)
            if name == "Extensions":
                assert app.button_bounds("Add extensions", 800, 1120) == [817, 88, 277, 36]
            view = name.lower().replace(" ", "-")
            app.xdo("mousemove", "--window", app.window, 150, 300)
            app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-{view}.png"))
            pair_panel(output, theme, view)
            print(f"PASS: {theme} empty {name} title at {box}. Element used {expected}.", flush=True)
        app.click("Close", left=800)
        until("closed details", lambda: "Back to room info" not in json.loads(app.accessible_controls()))
    print("Captured 12 pairs: Home, DM and encrypted room in both themes at 1120 and 640 px.", flush=True)
    app.click("Home", right=68)
    app.press_button("Filter by Mentions")
    app.xdo("mousemove", "--window", app.window, 437, 360, "mousedown", 1,
            "mousemove", "--window", app.window, 270, 360, "mouseup", 1)
    until("Mentions promoted after narrowing", lambda:
          (rect := app.accessible_controls("--bounds", "Filter by Mentions").strip()) and json.loads(rect)[0] == 80)
    assert json.loads(app.accessible_controls("--pressed", "Filter by Mentions"))
    assert "Filter by Rooms" not in json.loads(app.accessible_controls())
    x, y, w, h = app.button_bounds("See all activity")
    assert 68 < x < x + w < 270 and y + h < HEIGHT, (x, y, w, h)
    app.xdo("mousemove", "--window", app.window, 270, 360, "mousedown", 1,
            "mousemove", "--window", app.window, 437, 360, "mouseup", 1)
    until("default order after widening", lambda: app.button_bounds("Filter by Unreads")[0] == 80)
    app.press_button("Filter by Mentions")
    app.button_bounds("Outside space")
    print("PASS: narrowing the sidebar kept Mentions selected and moved it first. Widening restored the original order.", flush=True)
    app.press_button("Explore public rooms")
    app.button_bounds("Search public rooms")
    app.press_button("Back to rooms")
    app.press_button("Room Options")
    app.press_button("Filter rooms")
    app.button_bounds("Close room filter")
    app.xdo("type", "Outside")
    until("only Outside remains", lambda: "Outside space" in (labels := json.loads(app.accessible_controls()))
          and "Workshop DM" not in labels)
    app.xdo("type", "Missing")
    until("empty local filter", lambda: "No matching rooms" in json.loads(app.accessible_controls("--status")))
    assert "New room" not in json.loads(app.accessible_controls())
    app.press_button("Close room filter")
    app.button_bounds("Workshop DM")
    app.click("Search", left=80, right=360)
    app.button_bounds("Close room switcher")
    app.xdo("key", "Escape")
    until("closed room search", lambda: "Close room switcher" not in json.loads(app.accessible_controls()))
    app.click("Lab", right=68)
    app.click("Encrypted", left=68, right=440)
    app.button_bounds("Room info: Encrypted workshop")
    print("PASS: Search opened the switcher. Home's compass opened the directory. Filter rooms took focus and narrowed the list to Outside. Closing restored the DM.", flush=True)
    x, y, _, h = app.button_bounds("Send message")
    app.xdo("mousemove", "--window", app.window, x - 45, y + h // 2, "click", 1, "type", "HomeBadgeDraft")
    app.press_button("Home: 1 notifications, mentions or invitations. Open first unread room")
    app.button_bounds("Accept")
    app.button_bounds("Decline")
    app.press_button("Decline")
    app.press_button("Confirm decline")
    until("Home invitation badge clears", lambda: not any(
        name.startswith("Home:") for name in json.loads(app.accessible_controls())))
    app.press_button("Back to rooms")
    app.click("Lab", right=68)
    app.click("Encrypted", left=68, right=440)
    app.see("HomeBadgeDraft", left=440)
    print("PASS: Home aggregated the mention and invitation, dropped the read DM, opened the invitation from its badge and cleared after decline. The room draft survived.", flush=True)
    for name in ("Unreads", "Mentions", "Invites"):
        if name == "Invites":
            app.press_button("Expand filter list")
        app.press_button("Filter by " + name)
        action = "Show all chats" if name == "Unreads" else "See all activity"
        x, y, w, h = app.button_bounds(action)
        if name == "Mentions":
            app.run("import", "-window", app.window, str(output / "chatrix-empty-mentions.png"))
            print("Chatrix empty Mentions:", (x, y, w, h), flush=True)
            assert abs(x + w/2 - 254) <= 1 and abs(w - 245) <= 2
            assert h == 48 and abs(y - 356) <= 3
            fx, fy, fw, fh = app.button_bounds("Filter by Mentions")
            assert app.color_area((27,29,34), f"{fw}x{fh}+{fx}+{fy}") > 1000
        app.focus_button(action)
        app.xdo("key", "Return")
        app.button_bounds("Encrypted workshop")
        assert not json.loads(app.accessible_controls("--pressed", "Filter by " + name))
    app.see("HomeBadgeDraft", left=440)
    print("PASS: Return cleared each empty activity filter and restored the workshop without disturbing its draft.", flush=True)

    populate_header(app.session()["session"])
    label = "Room info: " + LONG_NAME
    app.button_bounds(label)
    assert int(app.see(TOPIC, left=440)["top"]) >= 64
    for theme in ("light", "dark"):
        if theme == "dark":
            set_theme("Dark")
        for width in WIDTHS:
            app.xdo("windowsize", "--sync", app.window, width, HEIGHT)
            app.xdo("mousemove", "--window", app.window, width - 1, HEIGHT - 1)
            left = 440 if width == 1120 else 82
            until("room title after resize", lambda: app.button_bounds(label)[0] == left + 70)
            x, y, w, h = app.button_bounds(label)
            assert (y, h) == (0, ROOM_TITLE_HEIGHT)
            history = json.loads(app.accessible_controls("--image-bounds", "New members see history"))
            assert history == [x + w - 52 - 16, 24, 16, 16], history
            for i, action in enumerate(("Search this room", "Threads", "Room info", "2 members")):
                assert app.button_bounds(action)[:2] == [x + w + 12 + i * 44, 16], action
            app.run("import", "-window", app.window, str(output / f"chatrix-{theme}-{width}-header.png"))
            pair_header(output, theme, width, left, history[0])
            # The extra space before Search belongs to the title button.
            app.xdo("mousemove", "--window", app.window, x + w - 2, 2, "click", 1)
            app.button_bounds("Collapse room topic", width - 320, width)
            app.see(TOPIC, left=width - 320, right=width)
            app.xdo("mousemove", "--window", app.window, x + 12, h - 3, "click", 1)
            until("closed Room info", lambda: "Collapse room topic" not in json.loads(app.accessible_controls()))
            app.type_message("")  # Clear the title focus highlight before the next capture.
            app.see("HomeBadgeDraft", left=left)
        app.xdo("windowsize", "--sync", app.window, WIDTHS[0], HEIGHT)

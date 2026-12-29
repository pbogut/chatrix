"""Compare Polls in the same DM in Element Desktop and Chatrix."""
import json
import os
import shutil
from pathlib import Path
from urllib.parse import quote

from devtools_journey import matrix
from poll_journey import focused
from room_tabs_journey import CHATRIX_SIZES, ROOM, rectangles


def element(page, server, session, shot):
    from playwright.sync_api import expect

    version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
    assert version.lstrip("v") == "1.12.25", version
    dm = page.evaluate("window.mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Workshop DM').roomId")
    kind, text = "org.matrix.msc3381.poll.", "org.matrix.msc1767.text"
    prefix = "rooms/" + quote(dm, safe="") + "/send/" + kind
    for question in ("Iris", "Lily", "Jasmine", "Poppy", "Rose", "Fern"):
        start = matrix(server, session, prefix + "start/" + question, {
            text: question, kind + "start": {
                "question": {text: question}, "kind": kind + "undisclosed", "max_selections": 1,
                "answers": [{"id": name, text: name} for name in ("Red", "Blue", "Green", "White", "Yellow")],
            },
        })
        if question != "Fern":
            ref = {"rel_type": "m.reference", "event_id": start["event_id"]}
            vote = matrix(server, session, prefix + "response/vote-" + question, {
                "m.relates_to": ref, kind + "response": {"answers": ["Blue"]},
            })
            end = matrix(server, session, prefix + "end/end-" + question, {
                "m.relates_to": ref, text: "Closed", kind + "end": {},
            })
            assert len({event["event_id"] for event in (start, vote, end)}) == 3
    page.evaluate("id => location.hash = '/room/' + id", dm)
    page.get_by_role("button", name="Open room settings").click()
    dialog = page.locator(".mx_RoomSettingsDialog")
    tabs = dialog.locator(".mx_TabbedView_tabLabels").get_by_role("tab")
    expect(tabs).to_have_text(ROOM)
    tab = tabs.nth(ROOM.index("Polls"))
    panel = dialog.locator(".mx_TabbedView_tabPanelContent")
    back = panel.locator(".mx_PollDetailHeader")
    for width, x, y, *_ in CHATRIX_SIZES:
        page.set_viewport_size({"width": width, "height": 740})
        tabs.first.press("End")
        page.keyboard.press("ArrowUp")
        expect(tab).to_be_focused()
        expect(tabs.first).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Enter")
        expect(tab).to_be_focused()
        expect(tab).to_have_attribute("aria-selected", "true")
        active = panel.locator(".mx_PollListItemEnded_content", has_text="Fern")
        expect(active).to_be_visible()
        box = tab.bounding_box()
        assert [box[k] for k in ("x", "y", "width", "height")] == [x, y + 200, 220, 40], box
        print("Element", version, width, 740, "Polls", box, "panel", panel.bounding_box(), flush=True)
        shot(f"active-{width}")
        active.press("Enter")
        expect(back).to_have_text("Active polls")
        assert tab.bounding_box() == box
        back.click()
        panel.get_by_text("Past polls", exact=True).click()
        iris = panel.locator(".mx_PollListItemEnded_content", has_text="Iris")
        expect(iris).to_contain_text("Blue")
        page.set_viewport_size({"width": width, "height": 480})
        iris.scroll_into_view_if_needed()
        expect(tab).to_be_in_viewport()
        short = tab.bounding_box()
        shot(f"past-{width}")
        iris.click()
        expect(back).to_have_text("Past polls")
        link = panel.locator(".mx_PollHistory_content a")
        link.scroll_into_view_if_needed()
        expect(link).to_be_in_viewport()
        expect(tab).to_have_attribute("aria-selected", "true")
        assert tab.bounding_box() == short
        print("Element", width, 480, "Polls", short, "panel", panel.bounding_box(), "link", link.bounding_box(), flush=True)
        shot(f"detail-{width}")
        back.press("Enter")
        expect(iris).to_be_visible()
        print("Element focus after Back:", page.evaluate("""() => {
            const el = document.activeElement;
            return [el.tagName, el.name, el.type === "radio" ? el.value : null];
        }"""), flush=True)
        tabs.first.click()


def run(app, server, until):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    assert app.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    app.login()
    app.press_button("Close")
    workshop = app.selected()
    assert workshop == os.environ["CHATRIX_TEST_ROOM"]
    app.type_message("WorkshopDraft")
    session = app.session()["session"]
    dm, = [rid for rid in matrix(server, session, "joined_rooms")["joined_rooms"]
           if matrix(server, session, "rooms/" + quote(rid, safe="") + "/state/m.room.name")["name"] == "Workshop DM"]
    assert dm != workshop
    header = app.config / "mods/poll-header"
    shutil.copytree(app.config / "shipped/mods/header", header)
    script = header / "main.js"
    script.write_text(script.read_text().replace('t("Open room settings")', '"DM polls"')
                      .replace("openRoomSettings(room.id)", f'openRoomSettings("{dm}", "polls")'))
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"header"', '"mod":"poll-header"'))
    app.press_button("DM polls")
    app.button_bounds("Fern")
    focused(app, until, "Back to General")
    assert "Room Settings - Workshop DM" in json.loads(app.accessible_controls("--text"))
    app.xdo("key", "Return")
    focused(app, until, "Back to settings")
    app.click("Name", 28)
    app.check_focused_text("Workshop DM")
    app.xdo("type", "Linden")
    app.button_bounds("Save changes")

    def key(keystroke, name):
        app.xdo("key", keystroke)
        focused(app, until, name)

    def click(name):
        x, y, w, h = app.button_bounds(name)
        app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "click", 1)

    def tabs(active):
        boxes = rectangles(x, y, ROOM, 40 if width < 640 else 220)
        expected = [[name, name == active, *box] for name, box in zip(ROOM, boxes)]
        until(f"{active} selected at {width}", lambda: json.loads(app.accessible_controls("--tabs")) == expected, 6)
        assert app.selected() == workshop
        return boxes[ROOM.index(active)]

    def visible(name, height):
        rect = app.button_bounds(name)
        assert left <= rect[0] and rect[0]+rect[2] <= left+usable, rect
        assert y <= rect[1] and rect[1]+rect[3] <= height-32, rect
        return rect

    def pair(name):
        app.xdo("mousemove", "--window", app.window, 1, 1)
        image = f"{name}-{width}.png"
        app.run("import", "-window", app.window, output / ("chatrix-" + image))
        app.run("convert", output / ("element-" + image), output / ("chatrix-" + image),
                "+append", output / ("pair-" + image))

    for width, x, y, left, usable in CHATRIX_SIZES:
        app.xdo("windowsize", "--sync", app.window, width, 740)
        tabs("General")
        app.focus_button("General")
        key("End", "Advanced")
        key("Up", "Polls")
        tabs("General")
        key("Return", "Polls")
        tab = tabs("Polls")
        row = visible("Fern", 740)
        assert row[0::2] == [left, usable]
        print("Chatrix", width, 740, "Polls", tab, "Fern", row, flush=True)
        pair("active")
        key("Tab", "Back to General")
        key("shift+Tab", "Polls")
        for label in ("Back to General", "Back to chat", "✓ Active polls", "Past polls", "Fern"):
            key("Tab", label)
        key("Return", "Back to polls")
        tabs("Polls")
        app.button_bounds("Yellow")
        key("space", "Fern")
        click("Past polls")
        app.button_bounds("Iris")
        app.xdo("windowsize", "--sync", app.window, width, 480)
        tabs("Polls")
        app.xdo("mousemove", "--window", app.window, left+80, 380, "click", "--repeat", 15, 5)
        until("Past polls scrolled", lambda: app.button_bounds("Back to General")[1] < y)
        iris = visible("Iris", 480)
        pair("past")
        click("Iris")
        focused(app, until, "Back to polls")
        assert visible("Back to polls", 480)[1] == y
        tabs("Polls")
        app.xdo("key", "Next")
        until("detail scrolled", lambda: app.button_bounds("Back to polls")[1] < y)
        key("Tab", "Back to chat")
        key("Tab", "View poll in timeline")
        link = visible("View poll in timeline", 480)
        assert tabs("Polls") == tab
        print("Chatrix", width, 480, "Polls", tab, "Iris", iris, "link", link, flush=True)
        pair("detail")
        key("shift+Tab", "Back to chat")
        key("shift+Tab", "Back to polls")
        key("Return", "Iris")
        until("Iris at its previous position", lambda: app.button_bounds("Iris") == iris)
        key("Return", "Back to polls")
        click("Roles & Permissions")
        tabs("Roles & Permissions")
        click("Polls")
        tabs("Polls")
        assert visible("Back to General", 480)[1] == y
        app.button_bounds("Fern")
        click("General")
        tabs("General")
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.click("Name", 28)
    app.check_focused_text("Linden")
    click("Polls")
    app.press_button("Fern")
    focused(app, until, "Back to polls")
    app.xdo("key", "Escape")
    app.see("WorkshopDraft", left=440)
    assert app.selected() == workshop
    print("PASS: direct DM Polls kept the workshop selected. Both lists restored focus after Back. "
          "The DM rename survived tab changes and Escape restored WorkshopDraft.", flush=True)

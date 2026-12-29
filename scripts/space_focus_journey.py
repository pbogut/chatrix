"""Focus when the space rail changes the narrow room list."""
import json
import re
import shutil
import subprocess


def append(app, draft, suffix):
    # Copy a fresh edit. The last clipboard owner may still have the same draft.
    subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"untouched", env=app.env, check=True)
    app.xdo("type", suffix)
    app.check_focused_text(draft + suffix)
    app.xdo("key", "End", *(["BackSpace"] * len(suffix)))


def personal_panels(app, layout):
    content = layout.read_text()
    for mod, file, label in (("spaces", "main.js", "Quick settings"),
                             ("rooms", "main.js", "Jump to room"),
                             ("composer", "share.js", "Send message")):
        folder = app.config / ("mods/personal-" + mod)
        shutil.copytree(app.config / ("shipped/mods/" + mod), folder)
        source = folder / file
        text = source.read_text()
        assert f'"{label}"' in text
        source.write_text(text.replace(f'"{label}"', f'"Personal {label}"'))
        content = re.sub(rf'"mod":\s*"{mod}"', f'"mod":"personal-{mod}"', content)
    layout.write_text(content)


def check_room_focus(app, until, sidebar_end, wide_end, narrow_end, personal=False):
    """Start in Outside space, with the wide list closed on the personal layout."""
    prefix = "Personal " if personal else ""
    app.button_bounds(prefix + "Quick settings")
    app.button_bounds(prefix + "Send message")
    outside = app.selected()

    def focused(label):
        try:
            until("focus on " + label, lambda: label in json.loads(app.accessible_controls("--focused")), timeout=8)
        except AssertionError:
            print("Actual focus:", app.accessible_controls("--focused"), flush=True)
            raise

    def resize(width, end):
        app.xdo("windowsize", "--sync", app.window, width, 740)
        until(f"room divider at {end}", lambda: sidebar_end() == end)
        if personal:
            # The saved wide collapse and narrow collapse both end at x=82.
            until(f"composer at {width}", lambda: width - 120 < app.button_bounds("More message options")[0] < width)

    def select(group, row, hidden, keyboard):
        if keyboard:
            app.focus_button(group)
            app.xdo("key", "Return")
        else:
            app.click(group, right=68)
        try:
            until("list for " + group, lambda: sidebar_end() == narrow_end
                  and row in (labels := json.loads(app.accessible_controls())) and hidden not in labels)
        except AssertionError:
            print("Divider:", sidebar_end(), "Focus:", app.accessible_controls("--focused"),
                  "Controls:", app.accessible_controls(), flush=True)
            raise
        app.button_bounds(prefix + "Jump to room")

    workshop, other = "Encrypted workshop", "Outside space"
    resize(640, 82)
    select("Lab", workshop, other, keyboard=personal)
    assert app.selected() == outside
    append(app, "BookmarkHere", "Lab")
    select("Home", other, workshop, keyboard=not personal)
    resize(1120, wide_end)
    append(app, "BookmarkHere", "Home")
    resize(640, 82)
    select("Home", other, workshop, keyboard=personal)
    select("Lab", workshop, other, keyboard=not personal)
    append(app, "BookmarkHere", "Again")
    app.focus_button(workshop)
    resize(1120, wide_end)
    if not personal:
        focused(workshop)
        resize(640, 82)
        append(app, "BookmarkHere", "Too")
        app.xdo("key", "ctrl+2")
        app.button_bounds(workshop, 68, narrow_end)
        app.focus_button(workshop)
        app.xdo("key", "Return")
    else:
        append(app, "BookmarkHere", "Too")
        resize(640, 82)
        select("Lab", workshop, other, keyboard=False)
        x, y, w, h = app.button_bounds(workshop, 68, narrow_end)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
    app.button_bounds("Room info: " + workshop)
    append(app, "AshTree", "s")
    resize(640, 82)
    select("Home", other, workshop, keyboard=not personal)
    app.focus_button(other)
    app.xdo("key", "Return")
    until("Outside reopened", lambda: app.selected() == outside and sidebar_end() == 82)
    append(app, "BookmarkHere", "Now")
    resize(1120, wide_end)
    print(f"PASS: {prefix}Lab and Home at 640, wide divider at {wide_end}. Typed BookmarkHereLab, "
          "BookmarkHereHome, BookmarkHereAgain, BookmarkHereToo, AshTrees and BookmarkHereNow without clicking a composer.", flush=True)
    if not personal:
        resize(640, 82)
        app.xdo("key", "ctrl+1")
        app.press_button("Room Options")
        app.press_button("Filter rooms")
        app.button_bounds("Close room filter")
        app.xdo("type", "Enc")
        app.xdo("key", "ctrl+2")
        app.button_bounds(workshop, 68, narrow_end)
        resize(1120, wide_end)
        append(app, "Enc", "rypted")
        app.press_button("Close room filter")
        focused("Jump to room")
        app.xdo("key", "F6")
        focused(workshop)
        app.xdo("key", "shift+F10")
        focused("Mark Encrypted workshop as unread")
        resize(640, 82)
        resize(1120, wide_end)
        focused("Mark Encrypted workshop as unread")
        app.xdo("key", "End")
        focused("Close menu for Encrypted workshop")
        app.xdo("key", "Escape")
        focused(workshop)
        app.xdo("key", "shift+F10")
        focused("Mark Encrypted workshop as unread")
        resize(640, 82)
        select("Lab", workshop, other, keyboard=False)
        assert "Close menu for Encrypted workshop" not in json.loads(app.accessible_controls())
        append(app, "BookmarkHere", "Clear")
        app.focus_button(workshop)
        app.xdo("key", "shift+F10")
        focused("Mark Encrypted workshop as unread")
        app.xdo("key", "ctrl+2", "End")
        focused("Close menu for Encrypted workshop")
        app.xdo("key", "ctrl+grave")
        focused("My profile")
        app.xdo("key", "ctrl+2", "Down")
        focused("Welcome home")
        app.xdo("key", "Escape")
        focused("Close menu for Encrypted workshop")
        app.xdo("key", "Escape")
        focused(workshop)
        resize(1120, wide_end)
        focused(workshop)
        print("PASS: widening restored the room menu. End reached Close and Escape returned to the row. "
              "Clicking Lab while collapsed dismissed the menu and typing produced BookmarkHereClear. "
              "Ctrl+2 and Escape from the account menu preserved the narrow room menu.", flush=True)
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", "Out")
        resize(640, 82)
        append(app, "Out", "side")
        app.xdo("key", "Escape")
        until("picker closed", lambda: "Close room switcher" not in json.loads(app.accessible_controls()))
        append(app, "BookmarkHere", "Back")
        app.xdo("key", "ctrl+grave")
        focused("My profile")
        resize(1120, wide_end)
        app.xdo("key", "Down")
        focused("Welcome home")
        app.xdo("key", "Escape")
        until("popup closed", lambda: "Welcome home" not in json.loads(app.accessible_controls()))
        app.open_settings()
        focused("Account")
        app.xdo("windowsize", "--sync", app.window, 640, 740)
        until("compact settings", lambda: app.button_bounds("Account")[2] == 40)
        app.xdo("key", "Down")
        focused("Sessions")
        app.xdo("windowsize", "--sync", app.window, 1120, 740)
        until("wide settings", lambda: app.button_bounds("Account")[2] == 220)
        focused("Sessions")
        app.press_button("Back to chat")
        app.button_bounds("Send message")
        print("PASS: Filter rooms kept Encrypted, Ctrl+K kept Outside, Escape restored BookmarkHereBack "
              "and resizing preserved the account menu and Sessions tab focus.", flush=True)


def element(page, separator, composer):
    from playwright.sync_api import expect
    from room_rows_journey import element_panel, element_window

    def space(name, key, room, opened):
        button = page.locator(f'.mx_SpaceButton[aria-label="{name}"]')
        if key:
            button.press("Enter")
        else:
            button.click()
        expect(button).to_have_class(re.compile("mx_SpaceButton_active"))
        expect(page.locator(".mx_RoomHeader")).to_contain_text(room)
        expect(composer).to_be_focused()
        element_panel(separator, name + (" Enter" if key else " click"), 36 if opened else 0, 36 if opened else 35)

    # Re-selecting the open room leaves focus on the row until a printable key.
    selected = page.locator(".mx_RoomListItemView_selected").first
    selected.get_by_test_id("room-name").filter(has_text="Outside space").click()
    expect(selected).to_be_focused()
    page.keyboard.type("Birch")
    expect(composer).to_be_focused()
    expect(composer).to_have_text("Birch")
    for opened, lab, home in [(False, "Ash", "BirchLeaf"), (True, "AshTree", "BirchLeafBud")]:
        element_window(page, 640)
        element_panel(separator, "narrow", 0, 35)
        if opened:
            separator.click()
            element_panel(separator, "settled grip", 36, 36)
        space("Lab", opened, "Encrypted workshop", opened)
        page.keyboard.type("Tree" if opened else "Ash")
        expect(composer).to_have_text(lab)
        space("Home", not opened, "Outside space", opened)
        page.keyboard.type("Bu" if opened else "Lea")
        element_window(page, 1120)
        expect(composer).to_be_focused()
        expect(separator).to_have_attribute("data-separator-type", "border")
        width = separator.evaluate("s => s.previousElementSibling.getBoundingClientRect().width")
        page.keyboard.type("d" if opened else "f")
        expect(composer).to_have_text(home)
        print(f"PASS: Element focused Lab's workshop ({lab}) and Home's Outside space ({home}). "
              f"Wide list {width} px.", flush=True)

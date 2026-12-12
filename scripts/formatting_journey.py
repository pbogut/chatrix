"""Use both composers' formatting controls and read the resulting Matrix events."""
import json
import os
import shutil
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server, until):
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")
    room = app.selected()
    session = app.session()["session"]
    def api(path, body=None):
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             json.dumps(body).encode() if body is not None else None,
                             {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                             method="PUT" if body is not None else "GET")) as response:
            return json.load(response)
    path = "rooms/" + quote(room, safe="")
    def message(word):
        return next((event for event in api(path + "/messages?dir=b&limit=30")["chunk"]
                     if word in event.get("content", {}).get("body", "")), None)
    def type_in(text, thread=False):
        x, y, _, h = app.button_bounds("Send" if thread else "Send message", 800 if thread else 440)
        app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1, "type", text)
    def empty_room_draft():
        try:
            until("empty room draft", lambda: app.accessible_controls("--can-press", "Send message").strip() == "false")
        except AssertionError:
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/empty-draft-failure.png")
            print("Visible after clearing:", " ".join(word["text"] for word in app.words()), flush=True)
            print("Send bounds:", app.button_bounds("Send message"), flush=True)
            raise
    def copy_draft(expected):
        # Repeating Select All and Copy while waiting for X11 can queue more
        # keystrokes than the software renderer can process between frames.
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"no draft copied", env=app.env, check=True)
        app.xdo("key", "ctrl+a", "ctrl+c")
        def clipboard():
            copied = app.run("xclip", "-selection", "clipboard", "-o", check=False)
            return copied.returncode == 0 and copied.stdout == expected
        try:
            until("copied composer selection " + repr(expected), clipboard)
        except AssertionError:
            app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/formatting-failure.png")
            print("Formatting focus:", app.accessible_controls("--focused"), flush=True)
            print("Actual clipboard:", repr(app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout), flush=True)
            raise
    layout = app.config / "layout.json"
    for mod in ("composer", "members"):
        shutil.copytree(app.config / ("shipped/mods/" + mod), app.config / ("mods/personal-" + mod))
        if mod == "composer":
            helper = app.config / "mods/personal-composer/formatting.js"
            helper.write_text(helper.read_text().replace('"Text formatting"', '"Personal text formatting"'))
        layout.write_text(layout.read_text().replace('"mod":"' + mod + '"', '"mod":"personal-' + mod + '"'))
    app.button_bounds("Personal text formatting")
    type_in("Poppy")
    word = app.see("Poppy", left=440)
    app.xdo("key", "ctrl+a")
    try:
        x, y, w, h = app.button_bounds("Selection Bold")
    except AssertionError:
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/selection-failure.png")
        print(app.accessible_controls(), flush=True)
        raise
    assert (w, h) == (28, 28), (x, y, w, h)
    assert abs(x - int(word["left"])) < 8 and y + h <= int(word["top"]), (word, (x, y, w, h))
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/selection-room.png")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    copy_draft("**Poppy**")
    app.xdo("key", "ctrl+z")
    copy_draft("Poppy")
    app.xdo("key", "Right")
    until("collapsed selection hides toolbar", lambda: "Selection Bold" not in json.loads(app.accessible_controls()))
    word = app.see("Poppy", left=440)
    wx, wy = int(word["left"]), int(word["top"]) + int(word["height"]) // 2
    app.xdo("mousemove", "--window", app.window, wx, wy, "mousedown", 1,
            "mousemove", "--window", app.window, wx + int(word["width"]) + 4, wy, "mouseup", 1)
    app.button_bounds("Selection Italic")
    app.xdo("key", "Escape")
    until("Escape hides selection toolbar", lambda: "Selection Bold" not in json.loads(app.accessible_controls()))
    copy_draft("Poppy")
    app.xdo("key", "BackSpace")
    print("PASS: selecting text by keyboard or drag opened a 28px-button toolbar above the selected word. Pointer Bold used one Undo; collapsing the selection and Escape hid the toolbar without changing the draft.", flush=True)
    type_in("Celandine")
    copy_draft("Celandine")
    app.xdo("key", "End")
    app.xdo("type", "Leaf")
    app.see("CelandineLeaf", left=440)
    app.xdo("key", "Return")
    until("collapsed toolbar kept typing and submit in the editor", lambda: message("CelandineLeaf"))
    empty_room_draft()
    print("PASS: collapsing a copied selection kept subsequent typing visible and Enter sent the current draft without another pointer click.", flush=True)
    empty_send = app.button_bounds("Send message")
    type_in("Meadow Poppy")
    app.xdo("key", "shift+Return")
    app.xdo("type", "Clover")
    first = app.see("Poppy", left=440)
    second = app.see("Clover", left=440)
    assert int(second["top"]) > int(first["top"])
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-multiline.png")
    lines = ["Cowslip", "Dahlia", "Elder", "Foxglove", "Gardenia", "Hyacinth",
             "Iris", "Jasmine", "Kalmia", "Lilac", "Mimosa", "Nasturtium"]
    copy_draft("Meadow Poppy\nClover")
    app.xdo("key", "BackSpace")
    empty_room_draft()
    pasted = app.config / "multiline.txt"
    pasted.write_text("\n".join(lines))
    subprocess.run(["xclip", "-selection", "clipboard", "-i", str(pasted)], env=app.env, check=True)
    until("multiline clipboard", lambda: app.run("xclip", "-selection", "clipboard", "-o").stdout == "\n".join(lines))
    app.xdo("key", "ctrl+v")
    app.see("Nasturtium", left=440)
    app.xdo("key", "ctrl+Home")
    top = app.see("Cowslip", left=440)
    assert int(top["top"]) >= 400, top
    app.xdo("key", "ctrl+End")
    app.see("Nasturtium", left=440)
    app.open_settings()
    app.press_button("Appearance")
    app.press_button("Text size: 16 px")
    app.press_button("36")
    app.press_button("Back to chat")
    type_in("")
    app.xdo("key", "ctrl+End")
    app.see("Nasturtium", left=440)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/room-multiline-large.png")
    app.open_settings()
    app.press_button("Appearance")
    app.press_button("Text size: 36 px")
    app.press_button("16 (default)")
    app.press_button("Back to chat")
    app.xdo("windowsize", app.window, 640, 740)
    app.button_bounds("Personal text formatting")
    app.see("Nasturtium", left=70)
    app.xdo("windowsize", app.window, 1120, 740)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds("Personal text formatting")
    type_in("")
    copy_draft("\n".join(lines))
    app.press_button("Send message")
    event = until("multiline draft after restart", lambda: message("Nasturtium"))
    assert event["content"]["body"] == "\n".join(lines), event
    empty_room_draft()
    until("composer shrank after send", lambda: app.button_bounds("Send message") == empty_send)
    wrapped = "Anemone " + "Buttercup " * 12 + "Verbena"
    type_in(wrapped)
    first = app.see("Anemone", left=440)
    last = app.see("Verbena", left=440)
    assert int(last["top"]) > int(first["top"]), (first, last)
    app.xdo("windowsize", app.window, 640, 740)
    app.see("Verbena", left=70)
    copy_draft(wrapped)
    app.xdo("key", "BackSpace")
    app.xdo("windowsize", app.window, 1120, 740)
    empty_room_draft()
    print("PASS: the room composer grew for multiline and wrapped drafts, scrolled a twelve-line paste, and kept its last line visible at 36 px and in a narrow window. Restart retained the draft; Send delivered every line and restored the original height.", flush=True)
    type_in("Marigold")
    app.see("Marigold", left=440)
    app.xdo("key", "ctrl+a", "ctrl+b")
    copy_draft("**Marigold**")
    app.xdo("key", "ctrl+b")
    copy_draft("Marigold")
    app.xdo("key", "ctrl+z")
    copy_draft("**Marigold**")
    app.xdo("key", "ctrl+y")
    copy_draft("Marigold")
    app.press_button("Personal text formatting")
    app.press_button("Bold")
    until("room formatting menu closed", lambda: "Bold" not in json.loads(app.accessible_controls()))
    app.xdo("key", "ctrl+i")
    copy_draft("***Marigold***")
    app.xdo("key", "Return")
    event = until("formatted room message", lambda: message("Marigold"))
    html = event["content"]["formatted_body"]
    assert "<strong>" in html and "<em>" in html, html
    assert "m.relates_to" not in event["content"]
    type_in("RoomDraft")
    print("PASS: a personal room composer applied and removed bold, undid and redid it, then combined toolbar bold with keyboard italic. Synapse received both HTML styles.", flush=True)

    root = api(path + "/send/m.room.message/format-root", {"msgtype":"m.text", "body":"Beech"})["event_id"]
    api(path + "/send/m.room.message/format-reply", {"msgtype":"m.text", "body":"Branch",
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    app.press_button("Room info: Workshop DM")
    app.press_button("Threads")
    app.click("Beech", left=800)
    app.button_bounds("Thread text formatting")
    warning = "Messages in this room are not end-to-end encrypted"
    until("unencrypted room and thread indicators", lambda: json.loads(app.accessible_controls("--text")).count(warning) == 2)
    type_in("Meadow Poppy", True)
    app.xdo("key", "shift+Return")
    app.xdo("type", "Clover")
    first = app.see("Poppy", left=800)
    second = app.see("Clover", left=800)
    app.xdo("key", "ctrl+Home", *(["Right"] * 7), "ctrl+shift+End")
    x, y, w, h = app.button_bounds("Selection Bold")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/selection-multiline.png")
    assert abs(x - int(second["left"])) < 8 and y + h <= int(first["top"]), (first, second, (x, y, w, h))
    copy_draft("Meadow Poppy\nClover")
    app.xdo("key", "BackSpace")
    print("PASS: a selection starting halfway across its first line anchored the toolbar above that line and at the second line's left edge.", flush=True)
    type_in("ThreadThyme", True)
    app.xdo("key", "ctrl+a")
    app.press_button("Thread text formatting")
    until("Bold focused", lambda: "Bold" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Down")
    until("Italic focused", lambda: "Italic" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    until("thread formatting menu closed", lambda: "Italic" not in json.loads(app.accessible_controls()))
    copy_draft("*ThreadThyme*")
    app.xdo("key", "ctrl+b")
    copy_draft("***ThreadThyme***")
    app.xdo("key", "ctrl+i")
    copy_draft("**ThreadThyme**")
    app.xdo("key", "ctrl+z")
    copy_draft("***ThreadThyme***")
    app.xdo("key", "Return")
    event = until("formatted thread reply", lambda: message("ThreadThyme"))
    assert event["content"]["m.relates_to"]["event_id"] == root
    html = event["content"]["formatted_body"]
    assert "<strong>" in html and "<em>" in html, html
    app.see("RoomDraft", left=440, right=800)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds("Thread text formatting")
    app.see("RoomDraft", left=440, right=800)
    print("PASS: the thread's keyboard-operated formatting menu and shortcuts combined and toggled styles independently. The reply kept its thread relation; restart restored the room draft and thread.", flush=True)

    type_in("BirchLeaf", True)
    app.xdo("key", "ctrl+a")
    until("focus selection bar", lambda: app.accessible_controls("--focus-if-present", "Selection Bold").strip() == "focused")
    until("selection Bold owns focus", lambda: "Selection Bold" in json.loads(app.accessible_controls("--focused")))
    for width in (1000, 1120):
        app.xdo("windowsize", app.window, width, 740)
        def anchored():
            word = app.see("BirchLeaf", left=width - 330)
            x, y, w, h = app.button_bounds("Selection Bold")
            return x >= width - 330 and y + h <= int(word["top"]) and x + 192 <= width
        until("thread toolbar follows resized input", anchored)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/selection-thread.png")
    app.xdo("key", "End")
    until("selection link focused", lambda: "Selection Insert link" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Home", "Right")
    until("selection Italic focused", lambda: "Selection Italic" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    copy_draft("*BirchLeaf*")
    app.xdo("key", "Return")
    event = until("selection-formatted thread reply", lambda: message("BirchLeaf"))
    assert "<em>BirchLeaf</em>" in event["content"]["formatted_body"], event
    assert event["content"]["m.relates_to"]["event_id"] == root
    app.see("RoomDraft", left=440, right=800)
    print("PASS: the focused thread selection toolbar followed a window resize and stayed inside the window. End, Home, Right and Enter sent an italic reply to its original thread while preserving the room draft.", flush=True)

    type_in("Thorn", True)
    app.xdo("key", "ctrl+a")
    app.xdo("key", "Escape")
    until("selection bar leaves the menu trigger reachable", lambda: "Selection Bold" not in json.loads(app.accessible_controls()))
    x, y, w, h = app.button_bounds("Thread text formatting")
    assert (w, h) == (26, 26)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    until("formatting menu keyboard focus", lambda: "Bold" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "End")
    until("Insert link focused", lambda: "Insert link" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Up")
    until("Quote focused", lambda: "Quote" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Up")
    until("Code focused", lambda: "Code" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Escape")
    copy_draft("Thorn")
    app.press_button("Thread text formatting")
    app.press_button("Strike-through")
    copy_draft("<del>Thorn</del>")
    app.xdo("key", "ctrl+z")
    copy_draft("Thorn")
    app.xdo("key", "ctrl+y", "Return")
    event = until("strike-through reply", lambda: message("Thorn"))
    assert "<del>Thorn</del>" in event["content"]["formatted_body"]
    assert event["content"]["m.relates_to"]["event_id"] == root

    type_in("a`b", True)
    app.xdo("key", "ctrl+a", "ctrl+e")
    copy_draft("``a`b``")
    app.xdo("key", "ctrl+e")
    copy_draft("a`b")
    app.xdo("key", "ctrl+z", "Return")
    event = until("inline code reply", lambda: message("a`b"))
    assert "<code>a`b</code>" in event["content"]["formatted_body"]
    type_in("maple", True)
    app.xdo("key", "shift+Return")
    app.xdo("type", "cedar")
    app.xdo("key", "ctrl+a", "ctrl+e")
    copy_draft("```\nmaple\ncedar\n```")
    app.xdo("key", "ctrl+e")
    copy_draft("maple\ncedar")
    app.xdo("key", "ctrl+z", "ctrl+Return")
    event = until("code block reply", lambda: message("cedar"))
    assert "<pre><code>maple\ncedar" in event["content"]["formatted_body"]
    assert event["content"]["m.relates_to"]["event_id"] == root
    app.see("RoomDraft", left=440, right=800)
    print("PASS: pointer activation, End and Escape kept the draft. Strike-through and code controls preserved Undo/Redo, chose a safe backtick fence and sent multiline code with the original thread relation.", flush=True)

    type_in("Sage leaf", True)
    app.xdo("key", "ctrl+a", "ctrl+shift+l")
    address = server + "/sage"
    app.xdo("type", address)
    copy_draft("[Sage leaf](" + address + ")")
    app.press_button("Thread text formatting")
    app.press_button("Insert link")
    until("link menu closed", lambda: "Insert link" not in json.loads(app.accessible_controls()))
    copy_draft("Sage leaf")
    app.xdo("key", "ctrl+z")
    copy_draft("[Sage leaf](" + address + ")")
    app.xdo("key", "Return")
    event = until("linked thread reply", lambda: message("Sage leaf"))
    assert 'href="' + address + '"' in event["content"]["formatted_body"]
    assert event["content"]["m.relates_to"]["event_id"] == root
    app.see("RoomDraft", left=440, right=800)
    print("PASS: Insert link placed the caret inside the address. Its menu action removed the link, Undo restored it, and the sent reply kept the label, URL and thread relation.", flush=True)

    type_in("before Elm", True)
    app.xdo("key", "shift+Return")
    app.xdo("type", "Ash after")
    app.xdo("key", "ctrl+Home", "Right", "Right", "Right", "Right", "Right", "Right", "Right",
            "shift+Right", "shift+Right", "shift+Right", "shift+Right",
            "shift+Right", "shift+Right", "shift+Right")
    app.press_button("Thread text formatting")
    app.press_button("Quote")
    copy_draft("before \n> Elm\n> Ash\n\n after")
    app.xdo("key", "ctrl+z")
    copy_draft("before Elm\nAsh after")
    app.xdo("key", "ctrl+y", "ctrl+Return")
    event = until("quoted thread reply", lambda: message("Elm"))
    assert "<blockquote>" in event["content"]["formatted_body"], event
    assert "Elm" in event["content"]["formatted_body"] and "Ash" in event["content"]["formatted_body"]
    assert event["content"]["m.relates_to"]["event_id"] == root
    app.see("RoomDraft", left=440, right=800)
    print("PASS: Quote split a partial multiline selection into a block. One Undo restored both original lines; Redo and send preserved the quote, surrounding text and thread relation.", flush=True)

    type_in("Clover", True)
    app.xdo("key", "ctrl+Home", "Right", "Right")
    app.press_button("Thread text formatting")
    app.press_button("Bold")
    until("word formatting menu closed", lambda: "Bold" not in json.loads(app.accessible_controls()))
    app.xdo("type", "X")
    copy_draft("**ClXover**")
    app.xdo("key", "ctrl+z", "ctrl+z")
    app.xdo("type", "Y")
    copy_draft("ClYover")
    app.xdo("key", "ctrl+a", "BackSpace")
    app.xdo("type", "  ")
    app.xdo("key", "ctrl+a", "ctrl+b")
    app.xdo("type", "Fir")
    copy_draft("Fir")
    app.xdo("key", "ctrl+a", "BackSpace")
    type_in("Holly", True)
    app.xdo("key", "shift+Return", "shift+Return")
    app.xdo("type", "Hazel")
    app.xdo("key", "ctrl+a", "ctrl+b")
    copy_draft("**Holly**\n\n**Hazel**")
    app.xdo("key", "ctrl+b")
    copy_draft("Holly\n\nHazel")
    app.xdo("key", "ctrl+z")
    copy_draft("**Holly**\n\n**Hazel**")
    app.xdo("key", "ctrl+Return")
    event = until("separate formatted paragraphs", lambda: message("Hazel"))
    assert event["content"]["formatted_body"].count("<strong>") == 2, event
    type_in("@bo", True)
    app.press_button("Mention bob @bob:chatrix.test")
    until("mention inserted before typing", lambda: "Mention bob @bob:chatrix.test" not in json.loads(app.accessible_controls()))
    app.xdo("type", "Hemlock")
    copy_draft("[@bob:chatrix.test](<https://matrix.to/#/@bob:chatrix.test>): Hemlock")
    app.press_button("Thread text formatting")
    app.press_button("Bold")
    until("mention formatting menu closed", lambda: "Bold" not in json.loads(app.accessible_controls()))
    app.xdo("key", "ctrl+z", "ctrl+y", "Return")
    event = until("formatted mention reply", lambda: message("Hemlock"))
    assert "@bob:chatrix.test" in event["content"].get("m.mentions", {}).get("user_ids", []), event
    html = event["content"]["formatted_body"]
    assert "<strong>" in html and "https://matrix.to/#/@bob:chatrix.test" in html, html
    assert event["content"]["m.relates_to"]["event_id"] == root
    app.see("RoomDraft", left=440, right=800)
    print("PASS: current-word formatting retained the inner caret, Undo restored its original position, whitespace stayed unformatted, separate paragraphs kept both styles, and toolbar formatting plus Undo/Redo retained a sent Matrix mention.", flush=True)

    type_in("@bo", True)
    app.press_button("Mention bob @bob:chatrix.test")
    until("paragraph mention inserted", lambda: "Mention bob @bob:chatrix.test" not in json.loads(app.accessible_controls()))
    app.xdo("type", "Alder")
    app.xdo("key", "shift+Return", "shift+Return")
    app.xdo("type", "HazelStem")
    app.xdo("key", "ctrl+a", "ctrl+c")
    def original_paragraphs():
        text = app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
        return text if "HazelStem" in text else None
    original = until("copied mention paragraphs", original_paragraphs)
    app.xdo("key", "ctrl+b", "ctrl+z")
    copy_draft(original)
    app.xdo("key", "ctrl+y", "ctrl+Return")
    event = until("formatted mention paragraphs", lambda: message("HazelStem"))
    assert event["content"]["formatted_body"].count("<strong>") == 2, event
    assert "@bob:chatrix.test" in event["content"]["m.mentions"]["user_ids"], event
    assert event["content"]["m.relates_to"]["event_id"] == root
    print("PASS: a single Undo restored both paragraphs and the original mention. Redo sent both emphasized paragraphs with the mention and thread relation intact.", flush=True)

    app.xdo("key", "ctrl+comma")
    app.press_button("Appearance")
    if "Match system theme: on" in json.loads(app.accessible_controls()):
        app.press_button("Match system theme: on")
    app.press_button("Dark")
    app.press_button("Back to chat")
    type_in("FernRind", True)
    app.xdo("key", "ctrl+a")
    app.button_bounds("Selection Bold")
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/selection-dark.png")
    until("focus dark selection bar", lambda: app.accessible_controls("--focus-if-present", "Selection Bold").strip() == "focused")
    until("dark selection Bold focused", lambda: "Selection Bold" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Escape")
    until("Escape from bar returns to draft", lambda: "Selection Bold" not in json.loads(app.accessible_controls()))
    copy_draft("FernRind")
    app.xdo("key", "BackSpace")
    print("PASS: the selection icons rendered in dark mode, and Escape from a focused toolbar restored the unchanged thread draft.", flush=True)

    app.xdo("key", "ctrl+comma")
    app.press_button("Preferences")
    app.press_button("Enable Markdown: on")
    app.button_bounds("Enable Markdown: off")
    app.press_button("Back to chat")
    app.button_bounds("Choose thread emoji")
    controls = json.loads(app.accessible_controls())
    assert "Personal text formatting" not in controls and "Thread text formatting" not in controls
    type_in("", False)
    app.xdo("key", "ctrl+a", "ctrl+b")
    copy_draft("RoomDraft")
    print("PASS: disabling Markdown removed both formatting menus and left Ctrl+B unable to change the draft.", flush=True)

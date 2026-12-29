"""Use ordinary arrow keys to edit earlier room messages and thread replies."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data


def run(app, bob, until, server):
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    room = app.selected()
    url = server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/"
    def api(sender, route, content=None):
        headers = {"Authorization":"Bearer " + sender.session()["session"]["access_token"], "Content-Type":"application/json"}
        request = Request(url + route, headers=headers, method="PUT" if content is not None else "GET",
                          data=json.dumps(content).encode() if content is not None else None)
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    def message(sender, word, root=None):
        content = {"msgtype":"m.text", "body":word}
        if root:
            content["m.relates_to"] = {"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}
        return api(sender, "send/m.room.message/" + word, content)["event_id"]
    expect_editor = app.check_focused_text
    def edit_open():
        return "Confirm Edit" in json.loads(app.accessible_controls())
    def replacements():
        return [(e["content"].get("m.new_content", {}).get("body"), e["content"]["m.relates_to"]["event_id"])
                for e in api(bob, "messages?dir=b&limit=35")["chunk"]
                if e["content"].get("m.relates_to", {}).get("rel_type") == "m.replace"]
    root = message(app, "Sumac")
    willow = message(bob, "Willow")
    dogwood = message(app, "Dogwood")
    first_reply = message(app, "Laurel", root)
    message(bob, "Balsa", root)
    last_reply = message(app, "Cedar", root)
    app.press_button("Room info")
    app.click("Threads", left=800)
    app.click("Sumac", left=800)
    app.see("Cedar", left=800)
    app.type_message("ThreadDraft", left=800)
    app.type_message("RoomDraft", left=440, right=800)
    for in_thread in (False, True):
        older, newer, target = ("Laurel", "Cedar", first_reply) if in_thread else ("Sumac", "Dogwood", root)
        body = older + "Flower"
        draft = "ThreadDraft" if in_thread else "RoomDraft"
        if in_thread:
            app.type_message("", left=800)
        app.xdo("key", "ctrl+a", "Up")
        assert not edit_open(), "a nonempty selection opened a message edit"
        app.xdo("key", "ctrl+Home", "Up")
        until("edit opened from " + draft, edit_open)
        expect_editor(newer)
        app.xdo("key", "ctrl+Home", "Up")
        expect_editor(older)
        app.xdo("key", "ctrl+End", "Down")
        expect_editor(newer)
        app.xdo("key", "ctrl+End", "Down")
        until("returned to the composer", lambda: not edit_open())
        expect_editor(draft)
        app.xdo("key", "ctrl+Home", "Up")
        until("editor reopened", edit_open)
        app.xdo("key", "ctrl+Home", "Up")
        expect_editor(older)
        app.xdo("key", "ctrl+End", "type", "Flower")
        app.xdo("key", "ctrl+End", "Down")
        assert edit_open(), "Down discarded a modified edit"
        expect_editor(body)
        app.press_button("Confirm Edit")
        until("peer received one replacement of " + older, lambda: replacements().count((body, target)) == 1)
        app.see("ThreadDraft", left=800)
        app.see("RoomDraft", left=440, right=800)
        print(f"PASS: Up and Down walked {newer} and {older}, skipped the peer, and returned to {draft}. Down kept the modified edit; the peer received one replacement on {older}'s original event.", flush=True)
    app.xdo("mousemove", "--window", app.window, 1, 1)
    app.focus_button("View sender profile: alice")
    app.button_bounds("Options", 800, 1120)
    app.focus_button("Options")
    app.xdo("key", "Return")
    until("thread options focused", lambda: "Forward" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    assert not {"Forward", "Share", "Send message"} & set(json.loads(app.accessible_controls()))
    app.xdo("key", "Escape")
    try:
        until("options regained focus", lambda: "Forward" in json.loads(app.accessible_controls("--focused")), 8)
    except AssertionError:
        print("Focus:", app.accessible_controls("--focused"), "Buttons:", app.accessible_controls(), flush=True)
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/restored-options.png")
        raise
    app.xdo("key", "Escape")
    until("thread toolbar regained focus", lambda: "Options" in json.loads(app.accessible_controls("--focused")))
    print("PASS: Ctrl+/ hid thread Options and the composer. Escape restored Forward and a second Escape returned to Options.", flush=True)
    for key, name in [("Right", "React"), ("Right", "Reply"), ("Right", "Edit")]:
        app.xdo("key", key)
        until("thread toolbar focused " + name, lambda: name in json.loads(app.accessible_controls("--focused")))
        if name == "React":
            before = app.button_bounds(name, 800, 1120)
            app.xdo("key", "Return")
            app.button_bounds("React with thumbs up")
            app.xdo("key", "Escape")
            until("Escape returned to React on Cedar", lambda: name in json.loads(app.accessible_controls("--focused")))
            assert app.button_bounds(name, 800, 1120) == before
    app.xdo("key", "Return")
    app.button_bounds("Confirm Edit", 800, 1120)
    expect_editor("Cedar")
    app.xdo("key", "Escape")
    expect_editor("ThreadDraft")
    print("PASS: the thread toolbar wrapped to React and skipped Reply in thread. Enter edited Cedar and Escape restored ThreadDraft.", flush=True)

    app.press_button("Close")
    until("thread panel closed", lambda: "Thread options" not in json.loads(app.accessible_controls()))
    sender = "View sender profile: alice"
    app.focus_button(sender)
    app.xdo("key", "Return")
    app.focus_button("Copy Matrix ID")
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    app.xdo("key", "Escape")
    until("profile action restored", lambda: "Copy Matrix ID" in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Escape")
    until("sender restored", lambda: sender in json.loads(app.accessible_controls("--focused")))
    print("PASS: Escape returned from Keyboard to Copy Matrix ID and then to Alice's sender button.", flush=True)
    marker = until("Sumac marker", lambda: next((label for label in json.loads(app.accessible_controls())
                   if label.startswith("Edited at ") or label == "Click to view edits"), None))
    app.focus_button(marker)
    app.xdo("key", "Return")
    app.button_bounds("Close message edits")
    app.see("Sumac", left=240, right=480)
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    app.xdo("key", "Escape")
    until("history regained keyboard focus", lambda: "Close message edits" in json.loads(app.accessible_controls("--focused")))
    app.see("Sumac", left=240, right=480)
    print("PASS: Ctrl+/ above edit history kept Sumac open. Escape restored focus to Close message edits.", flush=True)
    app.xdo("key", "Escape")
    until("keyboard focus returned to marker", lambda: marker in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    app.button_bounds("Close message edits")
    app.xdo("mousemove", "--window", app.window, 128, 200, "click", 1)
    until("backdrop closed history", lambda: "Close message edits" not in json.loads(app.accessible_controls()))
    assert app.selected() == room
    print("PASS: Enter opened the edit history. Escape restored marker focus and clicking outside dismissed the dialog.", flush=True)

    def remove_buttons(desktop=app):
        return [label for label in json.loads(desktop.accessible_controls()) if label.startswith("Remove edit at ")]

    def open_edits(left):
        x, y, w, h = app.edit_marker(left, 1120)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
        app.button_bounds("Close message edits")

    bob.click("DM", left=70, right=438)
    bob.see("SumacFlower", left=440)
    x, y, w, h = bob.edit_marker(440, 1120)
    bob.xdo("mousemove", "--window", bob.window, x + w//2, y + h//2, "click", 1)
    bob.see("Sumac", left=240, right=480)
    assert not remove_buttons(bob)
    bob.xdo("windowsize", bob.window, 640, 740)
    until("history fits narrow window", lambda: bob.button_bounds("Close message edits")[0] < 610)
    bob.see("Sumac", left=90, right=270)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-narrow.png")
    print("PASS: Bob could inspect Alice's edit at 640 px without a Remove action.", flush=True)
    bob.xdo("key", "ctrl+slash")
    bob.see("shortcuts")
    assert "New line: Shift+Enter" in json.loads(bob.accessible_controls("--text"))
    assert "Send message" not in json.loads(bob.accessible_controls())
    app.press_button(marker)
    remove, = until("one removable edit", remove_buttons)
    app.xdo("key", "Tab")
    until("focused edit action", lambda: remove in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    app.button_bounds("Remove")
    app.see("SumacFlower", left=330, right=780)
    app.xdo("key", "Escape")
    until("cancel restored edit focus", lambda: remove in json.loads(app.accessible_controls("--focused")))
    assert ("SumacFlower", root) in replacements()
    x, y, w, h = app.button_bounds(remove)
    app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
    app.button_bounds("Remove")
    app.xdo("key", "Tab", "Return")
    until("removed only the room edit", lambda: ("SumacFlower", root) not in replacements())
    assert api(bob, "event/" + quote(root, safe=""))["content"]["body"] == "Sumac"
    assert ("LaurelFlower", first_reply) in replacements()
    def history_closed(desktop):
        try:
            until(desktop.name + " history closed", lambda:
                  not {"Remove", "Close message edits"}.intersection(json.loads(desktop.accessible_controls())))
        except AssertionError:
            desktop.run("import", "-window", desktop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-remove-failure.png")
            raise
    history_closed(app)
    # Wait for Bob's window to process a sync after the redaction, while the
    # dialog is still covered. Alice's timeline alone can't tell us that.
    session = bob.session()["session"]
    settings = account_data(server, session, "im.vector.web.settings")
    account_data(server, session, "im.vector.web.settings", {**settings, "MessageComposerInput.ctrlEnterToSend": True})
    until("Bob synced the later send preference", lambda: "New line: Enter" in json.loads(bob.accessible_controls("--text")))
    bob.xdo("key", "Escape")
    bob.see("Sumac", left=80)
    history_closed(bob)
    bob.xdo("key", "ctrl+slash")
    bob.see("shortcuts")
    bob.xdo("key", "Escape")
    bob.button_bounds("Send message")
    account_data(server, session, "im.vector.web.settings", settings)
    print("PASS: after the only edit disappeared behind Keyboard, Escape returned Bob to Sumac and Ctrl+/ still opened shortcuts.", flush=True)
    app.see("Sumac", left=440)
    app.see("RoomDraft", left=440)
    print("PASS: Escape kept SumacFlower. Confirming removed only that replacement and restored Sumac, leaving the thread edit and room draft intact.", flush=True)
    summary = "Open thread: 3 replies, alice: Cedar"
    app.button_bounds(summary)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/restored-thread-preview.png")
    # Redact edits in two cached threads. A room-wide lookup can otherwise
    # deliver every redaction to whichever thread happens to be visited first.
    iris = message(bob, "Iris", dogwood)
    sibling = "Open thread: 1 reply, bob: Iris"
    app.button_bounds(sibling)
    app.press_button(summary)
    app.see("LaurelFlower", left=800)
    open_edits(800)
    remove, = until("one removable thread edit", remove_buttons)
    app.press_button(remove)
    app.press_button("Remove")
    history_closed(app)
    app.see("Laurel", left=800)
    app.see("ThreadDraft", left=800)
    app.see("RoomDraft", left=440, right=800)
    assert ("LaurelFlower", first_reply) not in replacements()
    app.press_button("Close")
    print("PASS: removing the edit of a thread reply restored Laurel and kept both drafts.", flush=True)
    app.button_bounds(summary)
    api(app, "redact/" + quote(last_reply, safe="") + "/cedar", {})
    app.button_bounds("Open thread: 2 replies, bob: Balsa")
    assert summary not in json.loads(app.accessible_controls())
    print("PASS: Cedar stayed in the summary after both edit removals. Redacting Cedar changed the preview to Balsa and the count to two.", flush=True)
    def edit(sender, target, text, html=None):
        body = {"msgtype":"m.text", "body":text}
        if html:
            body.update({"format":"org.matrix.custom.html", "formatted_body":html})
        return api(sender, "send/m.room.message/edit" + text.split()[0], {
            "msgtype":"m.text", "body":"* " + text, "m.new_content":body,
            "m.relates_to":{"rel_type":"m.replace", "event_id":target}})["event_id"]

    def edit_count():
        return sum(name.startswith("Remove edit at ") for name in json.loads(app.accessible_controls("--text")))

    for target, word, older, newer, left in (
        (willow, "Willow", "Birch", "Maple", 440), (iris, "Iris", "Lily", "Violet", 800),
    ):
        if target == iris:
            app.press_button(sibling)
            app.type_message("IrisDraft", left=800)
        first = edit(bob, target, older)
        last = edit(bob, target, newer)
        app.see(newer, left=left)
        open_edits(left)
        until("two removable peer edits", lambda: edit_count() == 2)
        app.xdo("key", "Tab", "Return")
        app.see(newer, left=330, right=780)
        app.press_button("Remove")
        until("older edit still removable", lambda: edit_count() == 1)
        app.button_bounds("Close message edits")
        assert api(bob, "event/" + quote(last, safe=""))["content"] == {}
        assert (older, target) in replacements()
        app.press_button("Close message edits")
        app.see(older, left=left)
        open_edits(left)
        remove, = until("last peer edit", remove_buttons)
        app.press_button(remove)
        app.press_button("Remove")
        history_closed(app)
        app.see(word, left=left)
        assert not any(name.startswith("Edited at ") or name == "Click to view edits"
                       for name in json.loads(app.accessible_controls()))
        assert api(bob, "event/" + quote(first, safe=""))["content"] == {}
        assert api(bob, "event/" + quote(target, safe=""))["content"]["body"] == word
        if target == iris:
            app.see("IrisDraft", left=800)
            app.press_button("Close")
            app.button_bounds(sibling)
        app.see("RoomDraft", left=440)
        print(f"PASS: removing {newer} kept history open and restored {older}. Removing {older} closed history and restored {word}.", flush=True)

    original = message(bob, "Primrose")
    def replace(sender, text, html=None):
        return edit(sender, original, text, html)

    for i in range(10):
        replace(bob, "Clover" + str(i))
    intermediate = replace(bob, "Marigold Secret", '<b>Marigold</b> <span data-mx-spoiler>Secret</span>')
    replace(app, "Impostor")
    api(bob, "send/m.room.message/invalid", {
        "msgtype":"m.text", "body":"* Invalid", "m.new_content":{"body":"Invalid"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":original}})
    replace(bob, "Trillium")
    word = app.see("Trillium", left=440)
    x, y = int(word["left"]) + int(word["width"]), int(word["top"])
    app.xdo("mousemove", "--window", app.window, x + 12, y + 6, "click", 1)
    try:
        app.button_bounds("Close message edits")
        app.see("Marigold", left=240, right=890)
        assert not {"Secret", "Impostor", "Invalid", "Primrose"}.intersection(w["text"] for w in app.words(region=(240, 890), enlarged=True))
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-first.png")
        app.xdo("key", "Tab")
        until("keyboard pagination", lambda: "Earlier edits" in json.loads(app.accessible_controls("--focused")))
        app.xdo("key", "Return")
        app.see("Primrose", left=240, right=480)
        app.see("Original", left=740, right=930)
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-last.png")
        print("PASS: the first history page masked Secret and excluded another sender's edit. Earlier edits reached Primrose.", flush=True)
        api(bob, "redact/" + quote(intermediate, safe="") + "/earlier", {})
        app.button_bounds("Earlier edits")
        # With Marigold gone, the first row now compares Clover9 to
        # Trillium. OCR merges the crossed-out and inserted words.
        top = app.button_bounds("Close message edits")[1] + 108
        until("first edit compares against Clover9", lambda:
              app.text_ink((255, 76, 85), f"54x24+305+{top}") and
              app.text_ink((26, 169, 123), f"64x24+360+{top}"))
        assert not any(w["text"] == "Marigold" for w in app.words(region=(240, 890), enlarged=True))
        print("PASS: a remote redaction refreshed the open history and removed the intermediate version.", flush=True)
        replace(bob, "Red Evergreen Fox Secret", '<b>Red</b> Evergreen <i>Fox</i> <span data-mx-spoiler>Secret</span>')
        latest = replace(bob, "Blue Evergreen Jay Hidden", '<b>Blue</b> Evergreen <i>Jay</i> <span data-mx-spoiler>Hidden</span>')
        def marked_changes(unchanged):
            # The top line has two separately highlighted edits around
            # the unchanged word, not a single replaced sentence.
            words = app.words(region=(290, 810), enlarged=True)
            center = next((w for w in words if w["text"] == unchanged), None)
            if not center:
                return False
            x, y, width = (int(center[k]) for k in ("left", "top", "width"))
            return (app.text_ink((236, 237, 239), f"{width}x20+{x}+{y}") and
                    all(app.text_ink(color, f"{w}x20+{left}+{y}")
                        for color in [(255, 76, 85), (26, 169, 123)]
                        for left, w in [(305, x - 305), (x + width, 65)]))
        until("both live formatted changes highlighted", lambda: marked_changes("Evergreen"))
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-formatted.png")
        assert not {"Secret", "Hidden"}.intersection(w["text"] for w in app.words(region=(240, 890), enlarged=True))
        print("PASS: two live formatted edits highlighted Red to Blue and Fox to Jay separately. Evergreen stayed unmarked and both spoilers stayed hidden.", flush=True)
        app.press_button("Close message edits")
        app.see("Jay", left=440)
        api(bob, "redact/" + quote(latest, safe="") + "/latest", {})
        app.see("Fox", left=440)
        x, y, w, h = app.edit_marker(440, 1120)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
        app.button_bounds("Earlier edits")
        app.see("Evergreen", left=305, right=810)
        print("PASS: redacting the newest edit restored the previous formatted message and its history.", flush=True)
        replace(bob, "Amber Pinecone Wren", "<p><b>Amber</b> Pinecone <i>Wren</i></p>")
        replace(bob, "Gold Pinecone Owl", "<p><i>Gold</i> Pinecone <b>Owl</b></p>")
        until("formatting changes leave Pinecone unmarked", lambda: marked_changes("Pinecone"))
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-structure.png")
        print("PASS: swapping bold and italic on both sides of Pinecone left the unchanged word in its normal color.", flush=True)
        api(bob, "redact/" + quote(original, safe="") + "/removed", {})
        until("redaction closed history", lambda: "Close message edits" not in json.loads(app.accessible_controls()))
        app.see("RoomDraft", left=440)
        print("PASS: redacting Primrose closed its history and kept the room draft.", flush=True)
    except AssertionError:
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-failure.png")
        raise

    api(bob, "send/m.room.message/long-preview", {"msgtype":"m.text", "body":"Rose\n" * 18 + "Celandine"})
    row = app.see("Celandine", left=440)
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    app.press_button("Forward")
    app.button_bounds("Close Forward")
    app.xdo("type", "Encr")
    app.button_bounds("Send: Encrypted workshop")
    app.xdo("mousemove", "--window", app.window, 490, 218, "click", "--repeat", 12, 5)
    def preview_end():
        return next((int(w["top"]) for w in app.words(region=(300, 815))
                     if w["text"] == "Celandine" and 140 < int(w["top"]) < 340), None)
    before = until("last line of Forward's preview", preview_end)
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    app.xdo("key", "Escape")
    app.button_bounds("Close Forward")
    until("Forward restored the scrolled preview", lambda: preview_end() == before)
    app.xdo("type", "ypted")
    expect_editor("Encrypted")
    app.xdo("key", "Escape")
    until("closed Forward", lambda: "Close Forward" not in json.loads(app.accessible_controls()))
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Outs")
    app.button_bounds("Open Outside space")
    app.xdo("key", "ctrl+slash")
    app.see("shortcuts")
    app.xdo("key", "Escape")
    app.button_bounds("Close room switcher")
    app.xdo("type", "ide")
    expect_editor("Outside")
    app.xdo("key", "Escape")
    app.see("RoomDraft", left=440)
    print(f"PASS: Keyboard kept Forward's preview at y={before}, both dialogs' queries and the original room draft.", flush=True)

    # After restart the room can show the stored preview before either
    # user has opened the thread in this session.
    oak = message(bob, "Oak", message(app, "Grove"))
    latest = edit(bob, oak, "Acorn")
    preview = "Open thread: 1 reply, bob: Acorn"
    app.button_bounds(preview)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds(preview)
    api(bob, "redact/" + quote(latest, safe="") + "/acorn", {})
    restored = "Open thread: 1 reply, bob: Oak"
    app.button_bounds(restored)
    assert preview not in json.loads(app.accessible_controls())
    app.press_button(restored)
    app.see("Oak", left=800)
    app.see("RoomDraft", left=440, right=800)
    print("PASS: after restart, removing Acorn remotely restored Oak in the room preview before opening the thread.", flush=True)

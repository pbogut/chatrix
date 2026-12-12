"""Use ordinary arrow keys to edit earlier room messages and thread replies."""
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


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
    def expect_editor(text):
        def copy_editor():
            app.xdo("key", "ctrl+a", "ctrl+c")
            return app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == text
        try:
            until("focused editor containing " + text, copy_editor)
        except AssertionError:
            print("Focus:", app.accessible_controls("--focused"), "Clipboard:",
                  repr(app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout), flush=True)
            app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "edit-focus.png"))
            raise
    def edit_open():
        return "Confirm Edit" in json.loads(app.accessible_controls())
    def replacements():
        return [(e["content"].get("m.new_content", {}).get("body"), e["content"]["m.relates_to"]["event_id"])
                for e in api(bob, "messages?dir=b&limit=35")["chunk"]
                if e["content"].get("m.relates_to", {}).get("rel_type") == "m.replace"]
    root = message(app, "Sumac")
    message(bob, "Willow")
    message(app, "Dogwood")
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
    for key, name in [("Right", "React"), ("Right", "Reply"), ("Right", "Edit")]:
        app.xdo("key", key)
        until("thread toolbar focused " + name, lambda: name in json.loads(app.accessible_controls("--focused")))
    app.xdo("key", "Return")
    app.button_bounds("Confirm Edit", 800, 1120)
    expect_editor("Cedar")
    app.xdo("key", "Escape")
    expect_editor("ThreadDraft")
    print("PASS: the thread toolbar wrapped to React and skipped Reply in thread. Enter edited Cedar and Escape restored ThreadDraft.", flush=True)

    app.press_button("Close")
    until("thread panel closed", lambda: "Thread options" not in json.loads(app.accessible_controls()))
    marker = until("Sumac marker", lambda: next((label for label in json.loads(app.accessible_controls())
                   if label.startswith("Edited at ") or label == "Click to view edits"), None))
    app.focus_button(marker)
    app.xdo("key", "Return")
    app.button_bounds("Close message edits")
    app.see("Sumac", left=240, right=480)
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
            until(desktop.name + " history closed", lambda: "Close message edits" not in json.loads(desktop.accessible_controls()))
        except AssertionError:
            desktop.run("import", "-window", desktop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/edits-remove-failure.png")
            raise
    history_closed(app)
    history_closed(bob)
    app.see("Sumac", left=440)
    app.see("RoomDraft", left=440)
    print("PASS: Escape kept SumacFlower. Confirming removed only that replacement and restored Sumac, leaving the thread edit and room draft intact.", flush=True)
    summary = "Open thread: 3 replies, alice: Cedar"
    app.button_bounds(summary)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/restored-thread-preview.png")
    app.press_button(summary)
    app.see("LaurelFlower", left=800)
    x, y, w, h = app.edit_marker(800, 1120)
    app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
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
    original = message(bob, "Primrose")
    def replace(sender, text, html=None):
        body = {"msgtype":"m.text", "body":text}
        if html:
            body.update({"format":"org.matrix.custom.html", "formatted_body":html})
        return api(sender, "send/m.room.message/edit" + text.split()[0], {
            "msgtype":"m.text", "body":"* " + text, "m.new_content":body,
            "m.relates_to":{"rel_type":"m.replace", "event_id":original}})["event_id"]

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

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
    message(app, "Cedar", root)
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

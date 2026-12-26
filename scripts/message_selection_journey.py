"""Use the message menu on a real mouse selection."""
import json
import os
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, until, server):
    def edge(word, end=False, thread=False):
        bounds = alice.see(word, left=800 if thread else 440, right=None if thread else 800)
        x = int(bounds["left"]) + (int(bounds["width"]) + 1 if end else -1)
        return x, int(bounds["top"]) + int(bounds["height"]) // 2

    def drag(first, last):
        alice.xdo("mousemove", "--window", alice.window, *first, "mousedown", 1,
                  "mousemove", "--window", alice.window, *last, "mouseup", 1)

    def select(start, end, thread=False):
        drag(edge(start, thread=thread), edge(end, True, thread))
        alice.xdo("click", 3)

    def clipboard():
        # The X11 selection can briefly have no owner while a copy completes.
        return alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout

    def close_menu_with(action):
        alice.press_button(action)
        until("message menu closed", lambda: "Copy link" not in json.loads(alice.accessible_controls()))

    def toolbar(word, action, thread=False):
        alice.xdo("mousemove", "--window", alice.window, 1, 1)
        x, y = edge(word, thread=thread)
        alice.xdo("mousemove", "--window", alice.window, x + 3, y)
        # The DM opens full width until we open Threads.
        left, right = (800, 1120) if thread else (440, 1120)
        try:
            alice.button_bounds("Options", left, right)
            x, y, w, h = alice.button_bounds(action, left, right)
            assert (w, h) == (28, 28)
        except AssertionError:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/toolbar-failure.png")
            print(word, action, x, y, alice.accessible_controls(), flush=True)
            raise
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)

    def restart():
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()

    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    path = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="")
    def api(route, content=None, version="v3"):
        headers = {"Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"}
        request = Request(path.replace("/v3/rooms/", "/" + version + "/rooms/") + route, headers=headers, method="PUT" if content is not None else "GET",
                          data=json.dumps(content).encode() if content is not None else None)
        with urlopen(request) as response:
            return json.load(response)
    first = api("/send/m.room.message/one", {"msgtype":"m.text", "body":"Oak @bob:chatrix.test Willow Ash"})["event_id"]
    second = api("/send/m.room.message/two", {"msgtype":"m.text", "body":"Lime Birch Elm"})["event_id"]
    alice.see("Birch", left=440, right=800)
    # Moving the unread divider between measuring the two mouse targets
    # changes which line is under the pointer. Wait for the room to settle.
    session = alice.session()["session"]
    marker = server + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/rooms/" + quote(alice.selected(), safe="") + "/account_data/m.fully_read"
    def marked_read():
        try:
            with urlopen(Request(marker, headers={"Authorization":"Bearer " + session["access_token"]}), timeout=5) as response:
                return json.load(response).get("event_id") == second
        except HTTPError as error:
            if error.code == 404:
                return False
            raise
    until("fully-read divider reached Birch before selection", marked_read, timeout=45)
    alice.xdo("mousemove", "--window", alice.window, *edge("Willow"), "click", 3)
    until("message menu", lambda: "Copy link" in json.loads(alice.accessible_controls()))
    assert {"Copy","Quote"}.isdisjoint(json.loads(alice.accessible_controls()))
    close_menu_with("Close")
    x, y = edge("Oak", True)
    drag((x + 16, y), (x + 72, y))
    alice.xdo("click", 3)
    close_menu_with("Copy")
    fragment = clipboard()
    assert len(fragment) >= 4 and fragment in "@bob:chatrix.test", repr(fragment)
    assert "Close profile" not in json.loads(alice.accessible_controls())
    select("Oak", "Willow")
    close_menu_with("Copy")
    assert clipboard() == "Oak @bob:chatrix.test Willow", repr(clipboard())
    print("PASS: dragging inside a linked Matrix ID copied just the selected characters. A larger selection included the literal ID without opening a profile.", flush=True)
    select("Willow", "Willow")
    close_menu_with("Copy")
    copied = clipboard()
    assert copied == "Willow", repr(copied)
    select("Willow", "Birch")
    until("multi-message copy", lambda: "Copy" in json.loads(alice.accessible_controls()))
    assert "Quote" not in json.loads(alice.accessible_controls())
    close_menu_with("Copy")
    assert clipboard().strip() == "Willow Ash\nLime Birch", repr(clipboard())
    print("PASS: copying a word preserved its boundaries; copying across two messages preserved their order and line break.", flush=True)
    alice.type_message("StartEnd")
    alice.xdo("key", "Left", "Left", "Left")
    select("Willow", "Willow")
    close_menu_with("Quote")
    alice.xdo("type", "New")
    alice.xdo("key", "Return")
    def sent(substring):
        result = api("/messages?dir=b&limit=12")
        return next((e["content"] for e in result["chunk"] if e["sender"] == "@alice:chatrix.test"
                     and substring in e["content"].get("body", "")), None)
    content = until("quote in the room", lambda: sent("NewEnd"))
    assert content["body"] == "Start\n> Willow\n\n NewEnd", content
    print("PASS: Quote inserted the selected word at the saved room caret; new typing followed it and the peer received the original draft around it.", flush=True)
    alice.type_message("MapleAsh")
    alice.xdo("key", "Left", "Left", "Left")
    for action, word in [("Reply", "Birch"), ("Edit", "NewEnd")]:
        alice.xdo("mousemove", "--window", alice.window, *edge(word), "click", 3)
        alice.press_button(action)
        until("confirm " + action, lambda: "Confirm " + action in json.loads(alice.accessible_controls()))
        alice.xdo("type", "Unsent")
        alice.xdo("key", "Escape")
        until("cancelled " + action, lambda: "Confirm " + action not in json.loads(alice.accessible_controls()))
    alice.xdo("type", "Leaf")
    alice.xdo("key", "Return")
    ordinary = until("returned to the draft caret", lambda: sent("MapleLeafAsh"))
    assert "m.relates_to" not in ordinary and not sent("Unsent")
    print("PASS: Escape discarded the reply and edit. Typing resumed at the room draft's caret and the peer received an ordinary message.", flush=True)
    alice.type_message("RoomDraft")
    toolbar("MapleLeafAsh", "Edit")
    alice.button_bounds("Confirm Edit", 440, 1120)
    alice.xdo("key", "ctrl+a", "type", "Alderberry")
    alice.see("Alderberry", left=440)
    restart()
    alice.see("Alderberry", left=440)
    alice.see("RoomDraft", left=440)
    assert not sent("Alderberry")
    alice.press_button("Cancel edit")
    until("room edit closed", lambda: "Confirm Edit" not in json.loads(alice.accessible_controls()))
    restart()
    alice.see("MapleLeafAsh", left=440)
    alice.see("RoomDraft", left=440)
    assert "Confirm Edit" not in json.loads(alice.accessible_controls()) and not sent("Alderberry")
    print("PASS: restart restored the unfinished room edit beside the separate room draft. Cancelling and restarting kept the original message and sent no replacement.", flush=True)
    reply = {"msgtype":"m.text", "body":"Green fern leaf", "format":"org.matrix.custom.html",
             "formatted_body":"Green <strong>fern</strong> leaf", "m.relates_to":{"rel_type":"m.thread",
             "event_id":first, "is_falling_back":True, "m.in_reply_to":{"event_id":first}}}
    reply_id = api("/send/m.room.message/three", reply)["event_id"]
    alice.press_button("Room info")
    alice.click("Threads", left=800)
    alice.click("Willow", left=800)
    alice.see("fern", left=800)
    def close_thread_prompt(action):
        # Closing a prompt moves the bottom-aligned messages back down. Wait
        # for the panel to resize before measuring the next pointer target.
        alice.press_button(action)
        until(action + " closed", lambda: action not in json.loads(alice.accessible_controls()))

    def thread_menu(action, word="fern"):
        until("thread ready for " + action, lambda:
              "Close thread selection menu" not in json.loads(alice.accessible_controls()))
        bounds = alice.see(word, left=800)
        alice.xdo("mousemove", "--window", alice.window,
                  int(bounds["left"]) + int(bounds["width"]) // 2, int(bounds["top"]) + int(bounds["height"]) // 2, "click", 3)
        alice.press_button(action)
        if action == "Edit":
            alice.button_bounds("Confirm Edit", 800, 1120)
    def prompt_input(label):
        x, y, width, _ = until("thread prompt", lambda: json.loads(alice.accessible_controls("--bounds", label).strip() or "null"))
        alice.xdo("mousemove", "--window", alice.window, x + width // 2, y - 18, "click", 1)
    def reports():
        import subprocess
        return json.loads(subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import json,sqlite3; print(json.dumps(sqlite3.connect('/data/homeserver.db').execute("
            "'SELECT event_id,user_id,reason FROM event_reports ORDER BY id').fetchall()))"]))
    toolbar("fern", "Options", thread=True)
    alice.press_button("Report")
    alice.see("incident", left=800)
    alice.press_button("Ignore sender: off")
    close_thread_prompt("Cancel thread Report")
    assert not reports()
    thread_menu("Report")
    prompt_input("Confirm Report")
    alice.xdo("type", "Thread report")
    alice.press_button("Confirm Report")
    close_thread_prompt("Done")
    assert reports() == [[reply_id, "@alice:chatrix.test", "Thread report"]]
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: cancelled reporting a reply with Ignore sender selected, then reported without ignoring. Synapse stored the reply ID and reason.", flush=True)
    thread_menu("Forward")
    x, y, w, h = alice.button_bounds("Send: Encrypted workshop")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    bob.see("fern", left=440, right=800)
    alice.button_bounds("Queued: Encrypted workshop")
    close_thread_prompt("Close Forward")
    alice.xdo("type", "ForwardFocus")
    alice.see("ForwardFocus", left=800)
    alice.xdo("key", "ctrl+a", "BackSpace")
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: Bob received the forwarded thread reply in the encrypted workshop. Typing resumed in Alice's DM thread and left her room draft alone.", flush=True)
    thread_menu("Pin")
    close_thread_prompt("Cancel thread pin change")
    def pins():
        from urllib.error import HTTPError
        try:
            return api("/state/m.room.pinned_events")["pinned"]
        except HTTPError as error:
            if error.code == 404:
                return []
            raise
    before = pins()
    assert reply_id not in before
    from session_record_journey import account_data
    def read_pins(content=None):
        return account_data(server, alice.session()["session"], "im.vector.room.read_pins", content, room=alice.selected())
    keep = {"org.example.ext":{"enabled":True}}
    read_pins({"event_ids":[first], **keep})
    def thread_badge():
        return alice.accessible_controls("--status-bounds", "Pinned message", "800", "1120").strip()
    assert not thread_badge()
    toolbar("fern", "Pin", thread=True)
    close_thread_prompt("Confirm Pin")
    until("thread reply pinned by its own event ID", lambda: pins() == before + [reply_id])
    until("own pin marked read without opening the list", lambda: read_pins() == {"event_ids":[first, reply_id], **keep})
    x, y, w, h = json.loads(until("pinned reply badge", thread_badge))
    assert x == 865 and h == 26 and 110 <= w <= 140, (x, y, w, h)
    toolbar("fern", "Unpin", thread=True)
    close_thread_prompt("Confirm Unpin")
    until("thread reply unpinned", lambda: pins() == before)
    until("pin badge removed", lambda: not thread_badge())
    assert read_pins() == {"event_ids":[first, reply_id], **keep}
    print("PASS: pinning the reply added its ID to Alice's read pins. Unpinning kept both read IDs and the nested account field.", flush=True)
    print("PASS: cancelled pinning a thread reply, then pinned and unpinned its event ID without changing the other pins.", flush=True)
    toolbar("fern", "React", thread=True)
    alice.press_button("React with thumbs up")
    def reactions():
        return [e for e in api("/relations/" + quote(reply_id, safe="") + "/m.annotation/m.reaction", version="v1")["chunk"]
                if e["sender"] == "@alice:chatrix.test" and e["content"]["m.relates_to"]["key"] == "👍"]
    until("reaction on the thread reply", reactions)
    thread_menu("React")
    alice.press_button("Remove thumbs up")
    until("thread reaction removed", lambda: not reactions())
    print("PASS: the thread reaction picker added a thumbs up to the reply. Reopening the picker offered to remove it, and Bob's homeserver view showed it gone.", flush=True)
    api("/send/m.reaction/fern", {"m.relates_to":{"rel_type":"m.annotation", "event_id":reply_id, "key":"👍"}})
    x, y, w, h = alice.button_bounds("React with 👍, 1", 800, 1120)
    assert h == 24, (x, y, w, h)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    until("inline reaction on the thread reply", reactions)
    alice.press_button("Remove 👍 reaction, 2")
    until("inline reaction removed from the reply", lambda: not reactions())
    alice.button_bounds("React with 👍, 1", 800, 1120)
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: the thread button toggled Alice's reaction on the reply and kept Bob's reaction and the room draft.", flush=True)
    for key in "ABCDEFGHI":
        api("/send/m.reaction/group-" + key, {"m.relates_to":{"rel_type":"m.annotation", "event_id":reply_id, "key":key}})
    x, y, w, h = alice.button_bounds("Show all reactions", 800, 1120)
    assert "React with I, 1" not in json.loads(alice.accessible_controls())
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.button_bounds("React with I, 1", 800, 1120)
    assert "Show all reactions" not in json.loads(alice.accessible_controls())
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: Show all expanded the reply's ten reactions in the thread without changing the room draft.", flush=True)
    x, y, w, h = alice.button_bounds("Add reaction", 800, 1120)
    assert (w, h) == (24, 24)
    alice.xdo("mousemove", "--window", alice.window, x + 12, y + 12, "click", 1)
    alice.button_bounds("React with thumbs up")
    alice.xdo("type", "thumbsup")
    alice.button_bounds("React with thumbs up")
    alice.xdo("key", "Return")
    until("picked reaction sent to thread reply", reactions)
    alice.button_bounds("Remove 👍 reaction, 2", 800, 1120)
    alice.xdo("type", "ThreadFocus")
    alice.see("ThreadFocus", left=800)
    alice.xdo("key", "ctrl+a", "BackSpace")
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: Add reaction opened on the reply. Searching and pressing Enter added Alice's thumbs up beside Bob's.", flush=True)
    toolbar("fern", "Options", thread=True)
    alice.press_button("View source")
    alice.press_button("Copy event ID")
    until("copied reply ID", lambda: clipboard() == reply_id)
    alice.press_button("Copy thread root ID")
    until("copied thread root", lambda: clipboard() == first)
    alice.press_button("Copy original event source")
    source = until("copied reply source", lambda: (text := clipboard()) and text.startswith("{") and text)
    assert json.loads(source)["content"]["body"] == reply["body"]
    alice.press_button("Close")
    alice.see("fern", left=800)
    thread_menu("Copy link")
    from urllib.parse import unquote
    def copied_reply_link():
        value = clipboard()
        return value if value.startswith("https://matrix.to/") and reply_id in unquote(value) else None
    link = until("thread reply permalink", copied_reply_link)
    thread_menu("Share")
    # The thread menu also has a Copy link action until Share opens.
    until("Share opened on the selected reply", lambda:
          alice.accessible_controls("--checked", "Link to selected message").strip() == "true")
    alice.press_button("Copy link")
    until("copied thread share link", lambda: "Link copied" in json.loads(alice.accessible_controls()))
    until("Share copied the same reply permalink", lambda: clipboard() == link)
    alice.press_button("Close")
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: View source in the thread showed the reply's event ID, thread root and body. Share and Copy link targeted the same reply.", flush=True)
    drag(edge("fern", thread=True), edge("fern", True, True))
    alice.xdo("mousemove", "--window", alice.window, *edge("Birch"), "click", 3)
    until("room actions", lambda: "Copy link" in json.loads(alice.accessible_controls()))
    assert {"Copy","Quote"}.isdisjoint(json.loads(alice.accessible_controls()))
    # Both the room message actions and the thread pane have a Close button.
    alice.click("Close", buttons=True, left=440, right=800)
    until("room actions closed beside thread", lambda: "Copy link" not in json.loads(alice.accessible_controls()))
    select("fern", "fern", thread=True)
    close_menu_with("Copy thread selection")
    until("thread selection replaced the copied link", lambda: clipboard() == "fern")
    alice.type_message("ThreadDraft", left=800)
    select("fern", "fern", thread=True)
    close_menu_with("Quote thread selection")
    alice.xdo("type", "Frond")
    alice.see("Frond", left=800)
    alice.xdo("key", "Return")
    threaded = until("quote in its thread", lambda: sent("Frond"))
    assert threaded["body"] == "ThreadDraft\n> fern\n\n Frond", threaded
    assert threaded["m.relates_to"]["event_id"] == first and threaded["m.relates_to"]["rel_type"] == "m.thread"
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: Copy and Quote used rendered text from a formatted thread reply. Sending the quote left the room draft intact.", flush=True)
    thread_id = next(e["event_id"] for e in api("/messages?dir=b&limit=12")["chunk"] if e["content"].get("body") == threaded["body"])
    alice.type_message("NextReply", left=800)
    toolbar("fern", "Reply", thread=True)
    alice.button_bounds("Confirm Reply", 800, 1120)
    alice.xdo("type", "Woodland")
    alice.see("Woodland", left=800)
    alice.xdo("key", "Return")
    relation = until("direct reply in thread", lambda: sent("Woodland"))["m.relates_to"]
    assert relation["rel_type"] == "m.thread" and relation["event_id"] == first, relation
    assert relation["m.in_reply_to"]["event_id"] == reply_id and not relation.get("is_falling_back"), relation
    alice.see("NextReply", left=800)
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: Reply in the thread addressed fern under Willow, with both composer drafts intact.", flush=True)
    toolbar("Frond", "Edit", thread=True)
    alice.button_bounds("Confirm Edit", 800, 1120)
    alice.xdo("type", "Unsent")
    alice.xdo("key", "Escape")
    until("thread edit cancelled", lambda: "Confirm Edit" not in json.loads(alice.accessible_controls()))
    alice.xdo("type", "Bud")
    alice.see("NextReplyBud", left=800)
    alice.xdo("key", "BackSpace", "BackSpace", "BackSpace")
    assert not sent("Unsent")
    thread_menu("Edit", "Frond")
    alice.xdo("key", "ctrl+Home", "type", "Violet ")
    alice.see("Violet", left=800)
    restart()
    alice.see("Violet", left=800)
    alice.see("NextReply", left=800)
    alice.see("RoomDraft", left=440, right=800)
    assert not sent("Violet")
    alice.press_button("Confirm Edit")
    edit = until("thread edit delivered", lambda: sent("Violet"))
    assert edit["m.relates_to"] == {"rel_type":"m.replace", "event_id":thread_id}
    assert edit["m.new_content"]["body"] == "Violet " + threaded["body"], edit
    restart()
    alice.see("Violet", left=800)
    assert "Confirm Edit" not in json.loads(alice.accessible_controls())
    replacements = api("/relations/" + quote(thread_id, safe="") + "/m.replace/m.room.message", version="v1")
    assert len(replacements["chunk"]) == 1 and not replacements.get("next_batch"), replacements
    print("PASS: the thread edit survived restart with both composer drafts. Confirm sent one replacement of the original reply and a further restart kept the editor closed.", flush=True)
    x, y, w, h = alice.edit_marker(800, 1120)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    try:
        alice.button_bounds("Close message edits", 800, 1120)
        alice.see("Original", left=740, right=930)
    finally:
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/thread-edits.png")
    alice.xdo("key", "Escape")
    until("closed thread history", lambda: "Close message edits" not in json.loads(alice.accessible_controls()))
    alice.see("NextReply", left=800)
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: the thread marker opened the original reply after restart. Escape kept both drafts.", flush=True)
    thread_menu("Remove", "Violet")
    close_thread_prompt("Cancel thread Remove")
    alice.see("Violet", left=800)
    thread_menu("Remove", "Violet")
    prompt_input("Confirm Remove")
    alice.xdo("type", "Duplicate reply")
    close_thread_prompt("Confirm Remove")
    def redacted():
        return api("/event/" + quote(thread_id, safe=""))["unsigned"].get("redacted_because")
    reason = until("thread reply redacted", redacted)
    assert reason["content"]["reason"] == "Duplicate reply"
    # Synapse can show the redaction while the thread still disables Send.
    try:
        alice.press_button("Send")
        next_reply = until("preserved thread draft delivered", lambda: sent("NextReply"))
    except AssertionError:
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/next-reply-failure.png")
        print("Thread after removal:", alice.accessible_controls("--text"), flush=True)
        raise
    assert next_reply["body"] == "NextReply" and next_reply["m.relates_to"]["event_id"] == first
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: edited a multiline thread reply, cancelled its removal, then redacted it with a reason. Both composers kept their drafts.", flush=True)
    api("/send/m.room.message/spaces", {"msgtype":"m.text", "body":"Rook        Wren"})
    drag(edge("Rook", True), edge("Wren"))
    alice.xdo("click", 3)
    until("copy spaces", lambda: "Copy" in json.loads(alice.accessible_controls()))
    assert "Quote" not in json.loads(alice.accessible_controls())
    close_menu_with("Copy")
    copied = clipboard()
    assert copied and not copied.strip(), repr(copied)
    print("PASS: selections stayed in their own panel. A whitespace selection could be copied but not quoted.", flush=True)
    alice.xdo("mousemove", "--window", alice.window, *edge("fern", thread=True), "click", 3)
    until("thread menu", lambda: "Close thread selection menu" in json.loads(alice.accessible_controls()))
    assert "View related event" not in json.loads(alice.accessible_controls())
    alice.press_button("Close thread selection menu")
    alice.xdo("key", "ctrl+comma")
    alice.press_button("Preferences")
    alice.press_button("Developer mode: off")
    alice.press_button("Back to chat")
    for i in range(40):
        api(f"/send/m.room.message/tail{i}", {"msgtype":"m.text", "body":f"Tulip {i}"})
    alice.see("Tulip", left=440, right=800)
    thread_menu("View related event")
    alice.see("Willow", left=440, right=800)
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: enabling developer mode added View related event to the thread menu. It returned the room timeline to the thread root and kept the draft.", flush=True)

    alice.press_button("Send message")
    target = until("room draft sent as an ordinary event", lambda: next((e["event_id"] for e in api("/messages?dir=b&limit=5")["chunk"]
                   if e["content"].get("body") == "RoomDraft" and "m.relates_to" not in e["content"]), None))
    x, y, _, h = json.loads(alice.accessible_controls("--bounds", "Send message"))
    alice.xdo("mousemove", "--window", alice.window, x - 30, y + h // 2, "click", 1, "type", "Hawthorn")
    alice.see("Hawthorn", left=440, right=800)
    bounds = alice.see("RoomDraft", left=440, right=800)
    alice.xdo("mousemove", "--window", alice.window, int(bounds["left"]) + 8, int(bounds["top"]) + 5, "click", 3)
    alice.press_button("Edit")
    alice.xdo("key", "ctrl+a", "type", "Marigold")
    alice.see("Marigold", left=440, right=800)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    for i in range(70):
        api(f"/send/m.room.message/gap{i}", {"msgtype":"m.text", "body":f"Crocus {i}"})
    alice.start()
    alice.see("Crocus", left=440, right=800)
    alice.press_button("View edited message")
    alice.see("Marigold", left=440, right=800)
    alice.see("RoomDraft", left=440, right=800)
    alice.press_button("Send message")
    assert until("sent independent draft", lambda: sent("Hawthorn"))["body"] == "Hawthorn"
    restart()
    restored = until("restored edit or its earlier-message action", lambda: set(json.loads(alice.accessible_controls()))
                     & {"View edited message", "Confirm Edit"})
    if "View edited message" in restored:
        alice.press_button("View edited message")
    alice.see("Marigold", left=440, right=800)
    redact_url = path + "/redact/" + quote(target, safe="") + "/outdated"
    with urlopen(Request(redact_url, b"{}", {"Authorization":"Bearer " + alice.session()["session"]["access_token"],
                                            "Content-Type":"application/json"}, method="PUT")):
        pass
    alice.press_button("Discard edit")
    edit_buttons = {"Confirm Edit", "View edited message", "Discard edit"}
    until("discard closed the unavailable edit", lambda: edit_buttons.isdisjoint(json.loads(alice.accessible_controls())))
    restart()
    alice.see("Hawthorn", left=440, right=800)
    controls = json.loads(alice.accessible_controls())
    assert edit_buttons.isdisjoint(controls), controls
    assert api("/relations/" + quote(target, safe="") + "/m.replace/m.room.message", version="v1")["chunk"] == []
    print("PASS: View edited message reopened an edit beyond a sync gap. Sending the separate composer draft kept that edit across restart. After the original was redacted, Discard removed the saved edit without sending a replacement.", flush=True)

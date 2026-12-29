"""Exercise restoration through a personal header and the native editors."""
import json
import shutil
import subprocess
from urllib.parse import quote

from devtools_journey import matrix
from room_mentions_journey import capture


def run(app, server, until):
    try:
        exercise(app, server, until)
    except Exception:
        if app.app.poll() is None:
            print(app.accessible_controls(), flush=True)
            capture(app, "large-draft-failure")
        raise


def exercise(app, server, until):
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    dm = app.selected()
    session = app.session()["session"]

    def messages():
        path = "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=30"
        return [e for e in matrix(server, session, path)["chunk"]
                if e["type"] == "m.room.message" and e["sender"] == session["user_id"]]

    def sent(word):
        return until(word, lambda: next((e for e in messages() if word in e["content"]["body"]), None))

    app.send("CedarRoot")
    root = sent("CedarRoot")["event_id"]
    row = app.see("CedarRoot", left=440)
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    app.press_button("Reply in thread")
    app.button_bounds("Send", 800, 1120)
    app.type_message("Sapling", left=800)
    app.xdo("key", "Return")
    sent("Sapling")
    initial = len(messages())
    header = app.config / "mods/draft-controls"
    header.mkdir()
    (header / "main.js").write_text("""
        import { View } from "gpui-kit";
        import { Button, h_flex } from "gpui-base";
        import { selectedRoom, setComposerDraft, mentionMarkup, threadConversation, composerDraft, draftRoomMentions,
                 messageEditDraft, setMessageEditDraft } from "chatrix";
        export default class Controls extends View {
          render(cx) {
            const row = h_flex(), thread = threadConversation();
            function controls(name, root, draft) {
              const edit = messageEditDraft(root);
              const set = (text, positions) => edit
                ? setMessageEditDraft(selectedRoom(), edit.eventId, text, root, positions)
                : setComposerDraft(selectedRoom(), text, root, positions);
              const text = "🍃 @room 🌻 " + (mentionMarkup("@bob:chatrix.test") + " ").repeat(147)
                + "@room " + (edit ? "Edit" : "") + name + "Tail";
              const action = (label, fn) => row.child(Button.new(label+name).accessibility_label(label+" "+name)
                .child(label).on_click(fn));
              action("Seed", () => set(text, [text.lastIndexOf("@room")]));
              const body = edit?.text ?? draft ?? "";
              // Clear without moving focus out of the editor.
              if ((edit || root) && body.endsWith("Taiql") && (edit?.roomMentions ?? draftRoomMentions(root)).length)
                cx.timer.after(0, () => set(body, []));
              if (body.includes("q") || body.includes("X") || body.includes("Y")) action(body.slice(-15), () => {});
              action("Huge", () => {
                if (edit && root) set("@room ".repeat(1001), Array.from({length:1001}, (_, i) => i*6));
                else set("🍃".repeat(262145) + " @room End", [524291]);
              });
            }
            controls("room", null, composerDraft());
            if (thread) controls("thread", thread.root, thread.draft);
            return row;
          }
        }
    """)
    layout = app.config / "layout.json"
    controls = layout.read_text().replace('"mod":"header"', '"mod":"draft-controls"')
    for mod in ("composer", "members", "timeline"):
        personal = app.config / "mods" / ("native-" + mod)
        shutil.copytree(app.config / "shipped/mods" / mod, personal)
        # A long wrapped line can put an avatar or scrollbar under the
        # pointer. Focus the native editor at a known UTF-16 position.
        mentions = personal / "mentions.js"
        marker = "wrapper.child(Popup.new"
        source = mentions.read_text()
        assert source.count(marker) == 1
        if mod == "composer":
            # Race another mod against a picker, a native change and Send,
            # without giving the composer an intervening render.
            source = source.replace("choose(choice) {", """choose(choice) {
              if (this.input.value() === "Stale @bo")
                setComposerDraft(selectedRoom(), "🍃".repeat(262145) + " @room End", null, [524291]);
            """).replace("saveDraft(room, thread = null) {", """saveDraft(room, thread = null) {
              if (this.input.value() === "StaleChange")
                setComposerDraft(selectedRoom(), "🍃".repeat(262145) + " @room End", null, [524291]);
            """).replace("prepareSend(room, thread = null) {", """prepareSend(room, thread = null) {
              if (this.input.value() === "@room ".repeat(1001))
                setComposerDraft(room, this.input.value(), null, Array.from({length:1001}, (_, i) => i*6));
            """)
        else:
            # Add an unseen selection inside Confirm. On the second
            # confirmation, clear it again before the edit goes out.
            confirm = 'editTokens(action = "confirm") {'
            assert source.count(confirm) == 1
            source = source.replace(confirm, confirm + """
              const body = this.input.value();
              if (action === "confirm" && body.endsWith("TaiYl"))
                setMessageEditDraft(selectedRoom(), this.editEvent, body, this.thread,
                  this.positions.length ? [] : [body.lastIndexOf("@room")]);
            """)
        mentions.write_text(source.replace(marker, """
            if (this.input.value().endsWith("Tail") && !this.armed) {
              const label = "Place caret " + (thread ? "thread" : "room");
              wrapper.child(Button.new("place").accessibility_label(label).child(label).on_click((_, cx) => {
                this.armed = true;
                const start = this.input.value().length - 1;
                this.input.set_selected_range({start, end:start});
                this.input.focus();
                cx.notify();
              }));
            }
        """ + marker))
        if mod != "timeline":
            shared = personal / "share.js"
            shared.write_text(shared.read_text().replace(
                'const sendButton =', 'composerMenu.count = input.tokens().length; const sendButton ='
            ).replace('t(thread ? "More thread reply options" : "More message options")',
                      '(thread ? "Thread " : "Room ") + this.count'))
        if mod != "composer":
            main = personal / "main.js"
            field, arg = ("editInput", "title") if mod == "timeline" else ("editReply", "text")
            marker = f'.accessibility_label({arg}).cursor_pointer()'
            source = main.read_text()
            assert marker in source
            # Open the same menu as a secondary click while an oversized
            # edit is pending. Reopening Edit must preserve the saved body.
            request = "const menuRow = takeMessageMenuRequest("
            assert source.count(request) == 1
            lookup = "messageEditDraft()" if mod == "timeline" else "edit"
            source = source.replace(request, f"""
                const pendingEdit = {lookup};
                const reopen = !this.reopened && pendingEdit &&
                  (pendingEdit.text.length > 65536 || pendingEdit.roomMentions.length > 1000);
                if (reopen) this.reopened = true;
                const menuRow = reopen ? pendingEdit.rowId : takeMessageMenuRequest(""")
            main.write_text(source.replace(marker, f'''.accessibility_label({arg} === "Confirm Edit"
                ? "Confirm Edit " + this.{field}.tokens().length : {arg}).cursor_pointer()''', 1))
        controls = controls.replace(f'"mod":"{mod}"', f'"mod":"native-{mod}"')
    layout.write_text(controls)
    app.button_bounds("Room 0")
    app.button_bounds("Thread 0")
    app.press_button("Seed room")
    app.button_bounds("Room 148")
    capture(app, "large-room")
    app.press_button("Seed thread")
    app.button_bounds("Thread 148")
    app.press_button("Outside space")
    until("other room", lambda: app.selected() and app.selected() != dm)
    app.button_bounds("Room 0")
    app.press_button("Workshop DM")
    app.button_bounds("Room 148")
    app.button_bounds("Thread 148")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.button_bounds("Room 148")
    app.button_bounds("Thread 148")
    assert len(messages()) == initial
    print("PASS: room and thread restored 147 links and a room selection across room switch and restart without sending.", flush=True)

    prefix = "🍃 @room 🌻 " + "@bob:chatrix.test " * 147 + "@room "
    huge = "🍃" * 262145 + " @room End"

    def copy(label, expected):
        app.press_button(label)
        until("full text copied", lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == expected)

    def place(name):
        label = "Place caret " + name
        app.press_button(label)
        until("editor focused", lambda: label not in json.loads(app.accessible_controls()))

    for name, button in (("thread", "Send"), ("room", "Send message")):
        place(name)
        if name == "thread":
            app.xdo("type", "q")
            app.button_bounds("Thread 147")
            app.xdo("key", "BackSpace")
        app.xdo("type", "X")
        until("typed X at the restored caret", lambda: any(name + "TaiXl" in b for b in json.loads(app.accessible_controls())), 6)
        app.press_button(button)
        event = sent(name + "TaiXl")["content"]
        assert event["body"] == prefix + name + "TaiXl"
        assert event["formatted_body"].count("<a href=") == 147
        expected = {"user_ids":["@bob:chatrix.test"]}
        if name == "room":
            expected["room"] = True
        else:
            assert event["m.relates_to"]["event_id"] == root
        assert event["m.mentions"] == expected
    print("PASS: exact bodies, HTML and alerts after normal typing and clearing the thread selection.", flush=True)

    for name, left in (("thread", 800), ("room", 440)):
        original = sent(name + "TaiXl")["event_id"]
        app.type_message("", left=left)
        app.xdo("key", "ctrl+Home", "Up")
        until("edit opened", lambda: any(b.startswith("Confirm Edit ") for b in json.loads(app.accessible_controls())))
        app.press_button("Huge " + name)
        app.press_button("Edit")
        app.button_bounds("Copy full edit")
        assert not any(b.startswith("Confirm Edit ") for b in json.loads(app.accessible_controls()))
        copy("Copy full edit", "@room " * 1001 if name == "thread" else huge)
        app.press_button("Seed " + name)
        app.button_bounds("Confirm Edit 148")
        place(name)
        app.xdo("type", "q")
        app.button_bounds("Confirm Edit 147")
        app.xdo("key", "BackSpace")
        app.xdo("type", "Y")
        until("typed Y at the restored caret", lambda: any(name + "TaiYl" in b for b in json.loads(app.accessible_controls())), 6)
        app.press_button("Confirm Edit 147")
        app.button_bounds("Confirm Edit 148")
        assert not any("Edit" + name + "TaiYl" in e["content"]["body"] for e in messages())
        app.press_button("Confirm Edit 148")
        edit = sent("Edit" + name + "TaiYl")["content"]
        assert edit["m.relates_to"] == {"rel_type":"m.replace", "event_id":original}
        assert edit["m.mentions"] == {}
        replacement = edit["m.new_content"]
        assert replacement["body"] == prefix + "Edit" + name + "TaiYl"
        assert replacement["formatted_body"].count("<a href=") == 147
        assert replacement["m.mentions"] == {"user_ids":["@bob:chatrix.test"]}
        until("edit closed", lambda: not any(b.startswith("Confirm Edit ") for b in json.loads(app.accessible_controls())))
    print("PASS: both edit snapshots kept the links and caret, and neither replacement requested another alert.", flush=True)

    def recover_room(expected):
        app.button_bounds("Copy full draft")
        assert "Send message" not in json.loads(app.accessible_controls())
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"reset", env=app.env, check=True)
        copy("Copy full draft", expected)
        app.press_button("Discard draft")
        app.button_bounds("Room 0")

    app.type_message("Stale @bo", left=440)
    app.press_button("Mention bob @bob:chatrix.test")
    recover_room(huge)
    app.type_message("StaleChange", left=440)
    recover_room(huge)
    for link in ("[@bob:chatrix.test](<https://matrix.to/#/@bob:chatrix.test>) ", "@room "):
        pasted = link * 1001
        app.type_message("", left=440)
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=pasted, text=True, env=app.env, check=True)
        app.xdo("key", "ctrl+v")
        if link == "@room ":
            app.press_button("Send message")
        recover_room(pasted)
    print("PASS: stale completion and typing preserved replacements. Recovery blocked 1,001 pasted links and same-turn room selections.", flush=True)

    for name, button in (("thread", "Send"), ("room", "Send message")):
        app.press_button("Huge " + name)
        app.button_bounds("Copy full draft")
        assert button not in json.loads(app.accessible_controls())
        app.xdo("key", "Return")
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.button_bounds("Copy full draft")
        capture(app, "recover-" + name)
        copy("Copy full draft", huge)
        app.press_button("Discard draft")
        app.button_bounds(button)
    assert len(messages()) == initial + 4
    print("PASS: drafts over 1 MiB survived restart and copied in full. Only the two sends and two edits reached Synapse.", flush=True)

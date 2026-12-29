"""Change live drafts from a second mod during the pre-queue power check."""
import json
from threading import Event
from urllib.parse import quote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def run(app, server, until, cleanup, alice):
    pending, release, reject = Event(), Event(), Event()
    release.set()

    def intercept(path, body):
        if not release.is_set() and path.rstrip("/").endswith("/state/m.room.power_levels"):
            pending.set()
            assert release.wait(25)
            if reject.is_set():
                return 403, {"errcode":"M_FORBIDDEN", "error":"Blocked power check"}

    proxy = matrix_proxy(server, cleanup, intercept)
    cleanup.callback(release.set)
    app.login("bob", server=proxy)
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    dm = app.selected()
    path = "rooms/" + quote(dm, safe="") + "/"
    power = path + "state/m.room.power_levels"
    levels = matrix(server, alice, power)
    sender = app.session()["session"]["user_id"]
    levels["users"][sender] = 50
    matrix(server, alice, power, levels)
    for rule in ("room_one_to_one", "message"):
        matrix(server, alice, "pushrules/global/underride/.m.rule." + rule + "/actions", {"actions":[]})

    def messages():
        return [e for e in matrix(server, alice, path + "messages?dir=b&limit=50")["chunk"]
                if e["type"] == "m.room.message" and e["sender"] == sender]

    def sent(body):
        return until(body, lambda: next((e for e in messages() if e["content"]["body"] == body), None))

    app.send("CedarRoot")
    root = sent("CedarRoot")["event_id"]
    row = app.see("CedarRoot", left=440)
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    app.press_button("Reply in thread")
    app.button_bounds("Send", 800, 1120)
    initial = {e["event_id"] for e in messages()}

    def new_messages():
        return {e["event_id"]: e["content"]["body"] for e in messages() if e["event_id"] not in initial}

    header = app.config / "mods/draft-controls"
    header.mkdir()
    (header / "main.js").write_text("""
        import { View } from "gpui-kit";
        import { Button, h_flex } from "gpui-base";
        import { selectedRoom, selectRoom, rooms, composerDraft, draftRoomMentions, setComposerDraft, threadConversation,
                 messageEditDraft, setMessageEditDraft } from "chatrix";
        export default class Controls extends View {
          render(cx) {
            const bar = h_flex(), thread = threadConversation();
            function controls(name, root, draft) {
              const edit = messageEditDraft(root);
              const text = edit?.text ?? draft ?? "";
              const positions = edit?.roomMentions ?? draftRoomMentions(root);
              const set = (value, offsets) => edit
                ? setMessageEditDraft(selectedRoom(), edit.eventId, value, root, offsets)
                : setComposerDraft(selectedRoom(), value, root, offsets);
              const seed = (edit ? "Edit" : "/plain Send") + name + " 🍃 @room @room";
              const button = (id, label, fn) => bar.child(Button.new(name + id)
                .accessibility_label(label).child(id).on_click(fn));
              button("Seed", "Seed " + name, () => set(seed, [seed.indexOf("@room")]));
              if (!root && !edit) {
                button("Spruce", "Selected Spruce", () => set("Spruce @room @room", [13, 7, 7]));
              }
              if (root && !edit) {
                button("Select", "Selected caption", () => set("Lime @room", [5]));
                button("Literal", "Literal caption", () => set("Lime @room", []));
              }
              button("Change", name + (edit ? " edit " : " draft ") + text + JSON.stringify(positions), () => {
                if (root && edit) {
                  // Queue navigation ahead of the write while the actor waits.
                  const here = selectedRoom();
                  selectRoom(rooms().find(r => r.name === "Encrypted workshop").id);
                  selectRoom(here);
                }
                set(text, root ? [text.lastIndexOf("@room")] : []);
              });
              if (edit) button("Draft", name + " draft " + draft + JSON.stringify(draftRoomMentions(root)), () => {});
              if (root && edit?.rowId) button("Row", "Editing " + edit.rowId, () => {});
            }
            controls("Room", null, composerDraft());
            if (thread) controls("Thread", thread.root, thread.draft);
            return bar;
          }
        }
    """)
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"header"', '"mod":"draft-controls"'))

    def controls():
        return json.loads(app.accessible_controls())

    def confirm(left):
        x, y, w, h = app.button_bounds("Confirm Edit", left, 800 if left == 440 else 1120)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()

    expected = set()
    originals = {}
    edits = set()
    for edit in (False, True):
        for name, button, left in (("Room", "Send message", 440), ("Thread", "Send", 800)):
            if edit:
                app.type_message("", left=left)
                app.xdo("key", "ctrl+Home", "Up")
                app.button_bounds("Confirm Edit", left, 800 if left == 440 else 1120)
            body = ("Edit" if edit else "Send") + name + " 🍃 @room @room"
            text = body if edit else "/plain " + body
            label = name + (" edit " if edit else " draft ") + text
            before = label + f"[{text.index('@room') + 1}]"
            after = label + (f"[{text.rindex('@room') + 1}]" if left == 800 else "[]")
            app.press_button("Seed " + name)
            app.button_bounds(before)
            pending.clear()
            release.clear()
            if edit:
                confirm(left)
            else:
                app.press_button(button)
            assert pending.wait(10), text
            previous = next((c for c in controls() if c.startswith("Editing thread-")), None)
            app.press_button(before)
            app.button_bounds(after)
            assert len(new_messages()) == len(expected)
            release.set()
            event = sent("* " + body if edit else body)
            content = event["content"]
            if edit:
                edits.add(event["event_id"])
                assert content["m.relates_to"] == {"rel_type":"m.replace", "event_id":originals[name]}
                assert content["m.mentions"] == {}
                assert content["m.new_content"]["body"] == body
                assert content["m.new_content"]["m.mentions"] == {"room":True}
            else:
                originals[name] = event["event_id"]
                assert content["m.mentions"] == {"room":True}
                if left == 800:
                    relation = content["m.relates_to"]
                    assert relation["rel_type"] == "m.thread" and relation["event_id"] == root
                else:
                    assert "m.relates_to" not in content
            expected.add(after)
            if edit and name == "Thread":
                assert previous
                until("reopened thread before its save", lambda: any(
                    c.startswith("Editing thread-") and c != previous for c in controls()))
            assert expected <= set(controls()), controls()
    print("PASS: clearing the room offsets and moving the thread offsets during the power check preserved all four drafts.", flush=True)

    def feed():
        return {n["event"]["event_id"] for n in matrix(server, alice, "notifications?limit=50")["notifications"]
                if "notify" in n["actions"]}

    until("only the original sends alerted Alice", lambda: set(originals.values()) <= feed())
    assert edits.isdisjoint(feed())
    app.press_button("Encrypted workshop")
    until("other room", lambda: app.selected() != dm)
    app.press_button("Workshop DM")
    until("drafts after navigation", lambda: expected <= set(controls()))
    restart()
    until("drafts after restart", lambda: expected <= set(controls()))
    assert len(new_messages()) == 4
    print("PASS: Alice received just the two alerts. Both edits and both composers survived navigation and restart without resending.", flush=True)

    # Refuse the power check while Bob continues typing in the native thread
    # edit. Queue a room change before releasing the request.
    pending.clear()
    release.clear()
    reject.set()
    confirm(800)
    assert pending.wait(10)
    x, y, _, _ = app.button_bounds("Confirm Edit", 800, 1120)
    app.xdo("mousemove", "--window", app.window, x + 24, y - 28, "click", 1,
            "key", "ctrl+End", "type", " Typed")
    old = "Thread edit EditThread 🍃 @room @room[20]"
    expected.remove(old)
    expected.add(old.replace("[20]", " Typed[20]"))
    until("typed in pending edit", lambda: expected <= set(controls()), 8)
    app.press_button("Encrypted workshop")
    release.set()
    until("navigated after rejection", lambda: app.selected() != dm)
    reject.clear()
    app.press_button("Workshop DM")
    until("drafts after rejection", lambda: expected <= set(controls()))
    restart()
    until("edits restored for retry", lambda: expected <= set(controls()))
    assert len(new_messages()) == 4
    confirm(800)
    retry = sent("* EditThread 🍃 @room @room Typed")["content"]
    assert retry["m.relates_to"] == {"rel_type":"m.replace", "event_id":originals["Thread"]}
    assert retry["m.mentions"] == {} and retry["m.new_content"]["m.mentions"] == {"room":True}
    until("only the thread edit closed", lambda: not any(c.startswith("Thread edit ") for c in controls()))
    assert {c for c in expected if not c.startswith("Thread edit ")} <= set(controls())
    print("PASS: the rejected edit kept new typing across restart. Retry replaced the thread reply once with no new alert.", flush=True)

    # Remove the room alert in the next revision, then send fresh text in
    # both composers without any further change during acceptance.
    x, y, _, h = app.button_bounds("Confirm Edit", 440, 800)
    app.xdo("mousemove", "--window", app.window, x - 36, y + h // 2, "click", 1,
            "key", "ctrl+End", "type", " Quiet")
    app.button_bounds("Room edit EditRoom 🍃 @room @room Quiet[]")
    confirm(440)
    quiet = sent("* EditRoom 🍃 @room @room Quiet")["content"]
    assert quiet["m.relates_to"] == {"rel_type":"m.replace", "event_id":originals["Room"]}
    assert quiet["m.mentions"] == quiet["m.new_content"]["m.mentions"] == {}
    until("both edits closed", lambda: "Confirm Edit" not in controls())
    for name, left, button in (("Room", 440, "Send message"), ("Thread", 800, "Send")):
        app.type_message("", left=left)
        app.xdo("key", "ctrl+End", "type", " Later")
        app.press_button(button)
        later = sent("Send" + name + " 🍃 @room @room Later")
        if name == "Thread":
            assert later["content"]["m.mentions"] == {"room":True}
            assert later["content"]["m.relates_to"]["event_id"] == root
            until("new selected thread alert", lambda: later["event_id"] in feed())
        else:
            assert later["content"]["m.mentions"] == {} and "m.relates_to" not in later["content"]
        app.button_bounds(name + " draft []")
    restart()
    app.button_bounds("Room draft []")
    app.button_bounds("Thread draft []")
    assert "Confirm Edit" not in controls()
    assert len(new_messages()) == 8
    alerts = {*originals.values(), later["event_id"]}
    assert feed() & new_messages().keys() == alerts, (feed(), new_messages())
    print("PASS: unchanged submissions cleared through restart. Eight events, three exact room alerts, no duplicate sends.", flush=True)

    note = app.data.parent / "Lime.txt"
    note.write_text("Attachment retry")
    app.drop_file(note, thread=True)
    app.press_button("Selected caption")
    app.button_bounds("Thread draft Lime @room[5]")
    pending.clear()
    release.clear()
    reject.set()
    app.press_button("Send")
    assert pending.wait(10)
    app.button_bounds("Thread draft []")
    app.press_button("Literal caption")
    app.button_bounds("Thread draft Lime @room[]")
    release.set()
    app.see("Blocked", left=800)
    reject.clear()
    app.button_bounds("Thread draft Lime @room[]")
    app.button_bounds("Remove", 800, 1120)
    assert len(new_messages()) == 8
    app.press_button("Send")
    file = sent("Lime @room")["content"]
    assert file["filename"] == note.name and file["m.mentions"] == {}
    assert file["m.relates_to"]["rel_type"] == "m.thread" and file["m.relates_to"]["event_id"] == root
    app.button_bounds("Thread draft []")
    assert "Remove" not in controls() and len(new_messages()) == 9
    assert feed() & new_messages().keys() == alerts, (feed(), new_messages())
    print("PASS: the failed thread attachment kept its file and one literal caption. Explicit retry sent it once without an alert.", flush=True)

    # The native editor presents two pills in document order. The personal
    # mod uses a different order and a duplicate for the very same selection.
    app.press_button("Selected Spruce")
    spruce = "Room draft Spruce @room @room[13,7,7]"
    app.button_bounds(spruce)
    pending.clear()
    release.clear()
    app.press_button("Send message")
    assert pending.wait(10)
    app.button_bounds("Room draft []")
    app.press_button("Selected Spruce")
    app.button_bounds(spruce)
    release.set()
    original = sent("Spruce @room @room")
    assert original["content"]["m.mentions"] == {"room":True}
    assert "m.relates_to" not in original["content"]
    alerts.add(original["event_id"])
    until("one new Spruce alert", lambda: alerts <= feed())
    app.type_message("", left=440)
    app.xdo("key", "ctrl+Home", "Up")
    app.button_bounds("Confirm Edit", 440, 800)
    app.press_button("Seed Room")
    app.button_bounds("Room edit EditRoom 🍃 @room @room[12]")
    pending.clear()
    release.clear()
    confirm(440)
    assert pending.wait(10)
    x, y, _, h = app.button_bounds("Confirm Edit", 440, 800)
    app.xdo("mousemove", "--window", app.window, x - 36, y + h // 2, "click", 1,
            "key", "ctrl+End", "type", " New")
    typed = "Room edit EditRoom 🍃 @room @room New[12]"
    app.button_bounds(typed)
    release.set()
    def replacement():
        return next((e["content"] for e in messages()
                     if e["content"].get("m.relates_to", {}).get("event_id") == original["event_id"]), None)
    edited = until("Spruce replacement", replacement)
    assert edited["m.relates_to"]["rel_type"] == "m.replace"
    assert edited["m.new_content"]["body"] == "EditRoom 🍃 @room @room"
    assert edited["m.mentions"] == {} and edited["m.new_content"]["m.mentions"] == {"room":True}
    restart()
    until("new typing and identical next draft", lambda: {spruce, typed, "Thread draft []"} <= set(controls()))
    assert len(new_messages()) == 11
    assert feed() & new_messages().keys() == alerts, (feed(), new_messages())
    print("PASS: an identical next draft and typing during a successful edit survived restart. Eleven events, four alerts.", flush=True)

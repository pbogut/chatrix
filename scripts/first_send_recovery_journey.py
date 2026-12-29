"""Reject a picker send and the next composer submission in the same chat."""
import json
import sqlite3
from contextlib import closing
from threading import Event
from urllib.parse import quote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def run(app, server, until, cleanup):
    pending, release, reject = Event(), Event(), Event()
    release.set()
    creations = []

    def intercept(path, body):
        if path.endswith("/createRoom"):
            creations.append(json.loads(body)["invite"])
        if reject.is_set() and path.rstrip("/").endswith("/state/m.room.power_levels"):
            pending.set()
            assert release.wait(25)
            return 403, {"errcode":"M_FORBIDDEN", "error":"Blocked power check"}

    proxy = matrix_proxy(server, cleanup, intercept)
    cleanup.callback(release.set)
    app.login(server=proxy)

    def api(path):
        return matrix(server, app.session()["session"], path)

    def rooms():
        return set(api("joined_rooms")["joined_rooms"])

    def messages(room):
        path = "rooms/" + quote(room, safe="") + "/messages?dir=b&limit=20"
        return [e for e in api(path)["chunk"]
                if e["type"] in ("m.room.message", "m.room.encrypted")]

    header = app.config / "mods/first-send"
    header.mkdir()
    (header / "main.js").write_text("""
        import { View } from "gpui-kit";
        import { Button, h_flex } from "gpui-base";
        import { selectedRoom, selectRoom, composerDraft, draftRoomMentions, composerDraftError,
                 setComposerDraft, sendText, timelineItem, timelineLength } from "chatrix";
        export default class Controls extends View {
          render(cx) {
            const draft = JSON.stringify([composerDraft(), draftRoomMentions()]);
            const events = {};
            for (let i = Math.max(0, timelineLength() - 20); i < timelineLength(); i++) {
              const row = timelineItem(i);
              if (row?.own && row.eventId && row.body.includes("@room")) events[row.eventId] = row.body;
            }
            return h_flex().child(Button.new("next").accessibility_label("Next send").child("Next")
              .on_click((_, cx) => {
                const id = this.room = selectedRoom(), text = "🍃 @room @room";
                setComposerDraft(id, text, null, [9]);
                const sent = sendText(id, text, false, null, true, [9]);
                setComposerDraft(id, "New @room", null, [4]);
                cx.spawn(async cx => {
                  try { await sent; } catch (e) { this.failed = String(e); cx.notify(); }
                });
              }))
              .child(Button.new("draft").accessibility_label("Draft " + draft).child("Draft"))
              .child(Button.new("events").accessibility_label("Events " + JSON.stringify(events)).child("Events"))
              .child(Button.new("back").accessibility_label("Return to new chat").child("Back")
                .on_click(() => selectRoom(this.room)))
              .child(Button.new("save").accessibility_label("Save again").child("Save")
                .on_click(() => setComposerDraft(selectedRoom(), composerDraft(), null, draftRoomMentions())))
              .child(Button.new("status").accessibility_label(this.failed || "Ready").child("Status"))
              .child(Button.new("error").accessibility_label("Error " + composerDraftError()).child("Error"));
          }
        }
    """)
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"header"', '"mod":"first-send"'))
    app.button_bounds("Next send")

    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()

    def controls():
        return json.loads(app.accessible_controls())

    fern, bob = "@fern:chatrix.test", "@bob:chatrix.test"
    for group, first in ((False, "Fern"), (True, "Rose")):
        before = rooms()
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", fern if not group else "bob")
        app.press_button("People")
        app.button_bounds("Search user directory")
        if group:
            app.xdo("key", "Up", "Return")
            app.press_button("Add " + bob)
            app.press_button("Add " + fern)
            app.press_button("Start chat")
            app.button_bounds("Send group message")
        else:
            app.press_button("Search user directory")
            app.press_button("Message " + fern)
            app.button_bounds("Send message to " + fern)
        app.xdo("type", first)
        pending.clear()
        release.clear()
        reject.set()
        app.xdo("key", "Return")
        assert pending.wait(15)
        room = app.selected()
        assert rooms() == before | {room} and room not in before
        app.press_button("Next send")
        app.button_bounds('Draft ["New @room",[4]]')
        # A new room can lack cached power levels. If the second send gets
        # past that check, reject its explicit @room permission lookup too.
        db = app.data / app.session()["store"] / "matrix-sdk-state.sqlite3"
        with closing(sqlite3.connect(db)) as store:
            if group:
                # The new room has no stored draft yet. Let sync replace
                # existing keys such as the sync token during this failure.
                store.execute("""CREATE TRIGGER reject_draft BEFORE INSERT ON kv_blob
                                 WHEN NOT EXISTS (SELECT 1 FROM kv_blob WHERE key = NEW.key)
                                 BEGIN SELECT RAISE(FAIL, 'test draft failure'); END""")
            try:
                release.set()
                error = until("second rejection", lambda: next((s for s in controls() if "chatrix.sendText" in s), None))
                assert "Blocked power check" in error or "Local cache" in error, error
                body = first + "\n🍃 @room @room\nNew @room"
                expected = "Draft " + json.dumps([body, [14, 24]], ensure_ascii=False, separators=(",", ":"))
                assert expected in controls(), controls()
                if group:
                    assert any(s.startswith("Error Could not save the draft: test draft failure") for s in controls()), controls()
            finally:
                reject.clear()
                if group:
                    store.execute("DROP TRIGGER reject_draft")
        notice = " ".join(row["text"] for row in app.words(enlarged=True) if int(row["top"]) < 40)
        print(first, error, notice, flush=True)
        assert ("Could not save the draft" if group else "First message not sent") in notice, notice
        assert "saved" not in notice, notice
        if group:
            app.press_button("Encrypted workshop")
            until("left the group", lambda: app.selected() != room)
            app.press_button("Return to new chat")
            app.button_bounds(expected)
            app.button_bounds("Error Draft is only in memory.")
            app.press_button("Save again")
            app.button_bounds("Error ")
            print("PASS: the failed SDK write kept the group draft and both offsets across navigation.", flush=True)
        restart()
        app.button_bounds(expected)
        assert app.selected() == room and not messages(room)
        app.press_button("Send message")
        sent = until("explicit retry", lambda: messages(room))
        assert len(sent) == 1 and sent[0]["type"] == "m.room.encrypted"
        app.button_bounds('Draft ["",[]]')
        restart()
        app.button_bounds('Draft ["",[]]')
        event_id = sent[0]["event_id"]
        def decrypted():
            return next((json.loads(s[7:]).get(event_id) for s in controls() if s.startswith("Events ")), None)
        assert until("decrypted retry", decrypted) == body
        assert app.selected() == room and [e["event_id"] for e in messages(room)] == [event_id]
        assert rooms() == before | {room}
        assert creations == ([[fern], [bob, fern]] if group else [[fern]]), creations
        print(f"PASS: {first} came first, offsets [14,24] survived restart. One room, one encrypted retry and all three decrypted lines.", flush=True)

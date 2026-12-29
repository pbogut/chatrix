"""Follow a device search hit to an older event, then reopen its permalink."""
import json
import os
import signal
from urllib.parse import quote

from devtools_journey import matrix


def run(app, server, remote, room, until, search, global_search, binary):
    def api(path, value=None):
        return matrix(server, remote, "rooms/" + quote(room, safe="") + "/" + path, value)

    messages = api("messages?dir=b&limit=100")["chunk"]
    original = next(e["event_id"] for e in messages if e["content"].get("body") == "Redwood")
    elm = next(e["event_id"] for e in messages if e["content"].get("body") == "* Elmwood"
               and e["content"]["m.relates_to"]["event_id"] == original)
    link = f"https://matrix.to/#/{quote(room, safe='')}/{quote(original, safe='')}?via=chatrix.test"

    def replace(word):
        return api("send/m.room.message/" + word, {
            "msgtype": "m.text", "body": "* " + word,
            "m.new_content": {"msgtype": "m.text", "body": word},
            "m.relates_to": {"rel_type": "m.replace", "event_id": original},
        })["event_id"]

    def remove(event, remaining, body=None):
        redaction = api("redact/" + quote(event, safe="") + "/remove-" + quote(event, safe=""), {})
        removed = api("event/" + quote(redaction["event_id"], safe=""))
        assert removed["content"].get("redacts", removed.get("redacts")) == event
        assert api("event/" + quote(event, safe=""))["content"] == {}
        assert api("event/" + quote(original, safe=""))["content"]["body"] == "Redwood"
        edits = [e for e in api("messages?dir=b&limit=100")["chunk"]
                 if e["content"].get("m.relates_to") == {"rel_type": "m.replace", "event_id": original}]
        assert [e["event_id"] for e in edits] == remaining, edits
        if remaining:
            assert edits[0]["content"]["m.new_content"]["body"] == body

    def history(count, capture=None):
        app.button_bounds("Close message edits")
        until(f"{count} surviving edits", lambda: sum(s.startswith("Remove edit at ")
              for s in json.loads(app.accessible_controls("--text"))) == count)
        app.see("Redwood", left=240, right=810)
        if count < 5:
            assert not any(word in label for label in json.loads(app.accessible_controls("--text"))
                           for word in ("Cypress", "Chestnut", "Juniper", "Walnut"))
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/history-{capture or count}.png")

    def focused(body, *removed, capture=None):
        app.button_bounds("Return to live")
        app.see(body, left=440)
        app.see("Archive", left=440)
        app.see("Brambleberrypie", left=440)
        assert app.selected() == room
        labels = json.loads(app.accessible_controls("--text"))
        assert not any(word in label for word in removed for label in labels), labels
        if body == "Redwood":
            assert not any(s.startswith("Edited at ") or s == "Click to view edits" for s in labels)
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/context-{capture or body}.png")

    def open_history():
        x, y, w, h = app.edit_marker(440, 1120)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)

    app.see("Elmwood", left=440)
    alder = replace("Alder")
    birch = replace("Birch")
    hemlock = replace("Hemlock")
    last = replace("Cypress")
    app.see("Cypress", left=440)
    app.press_button("Encrypted workshop")
    app.see("UnsentDraft", left=440)
    app.press_button("Search this room")
    app.press_button("Search all rooms")
    app.press_button("On this device")
    global_search("Cypress")
    app.press_button("Show message from alice in Outside space: Cypress")
    focused("Cypress")
    api("send/m.room.message/live", {"msgtype": "m.text", "body": "Driftwood"})
    open_history()
    history(5)
    # A live replacement can outlast the one bundled with the original.
    # After removing both, the next survivor is still outside this page.
    live = replace("Chestnut")
    history(6)
    remove(last, [live, hemlock, birch, alder, elm], "Chestnut")
    history(5)
    app.press_button("Close message edits")
    focused("Chestnut", "Cypress", "Driftwood")
    open_history()
    # A parent read triggered by the redaction can already see Walnut
    # before the desktop processes Juniper and Walnut in sync.
    app.app.send_signal(signal.SIGSTOP)
    try:
        remove(live, [hemlock, birch, alder, elm], "Hemlock")
        juniper = replace("Juniper")
        walnut = replace("Walnut")
    finally:
        app.app.send_signal(signal.SIGCONT)
    history(6, "burst")
    app.press_button("Close message edits")
    focused("Walnut", "Cypress", "Chestnut", "Driftwood")
    open_history()
    remove(walnut, [juniper, hemlock, birch, alder, elm], "Juniper")
    history(5, "juniper")
    app.press_button("Close message edits")
    focused("Juniper", "Walnut", "Chestnut", "Driftwood")
    open_history()
    remove(juniper, [hemlock, birch, alder, elm], "Hemlock")
    history(4)
    app.press_button("Close message edits")
    focused("Hemlock", "Cypress", "Chestnut", "Juniper", "Walnut", "Driftwood")
    app.press_button("Later messages")
    search("Archive entry 37")
    app.button_bounds("Show message from alice: Archive entry 37")
    app.xdo("key", "ctrl+a", "type", "Hemlock")
    app.button_bounds("Show message from alice: Hemlock")
    assert "Cypress" not in app.accessible_controls("--text")
    app.press_button("Show message from alice: Hemlock")
    print("PASS: removing Cypress kept Chestnut. After a redaction and two edits while paused, Walnut won. Removing Walnut restored Juniper, then Hemlock.", flush=True)
    app.press_button("Return to live")
    app.see("Driftwood", left=440)
    app.press_button("Encrypted workshop")
    app.see("UnsentDraft", left=440)
    app.run(binary, link)
    focused("Hemlock", "Cypress", "Chestnut", capture="reopened")
    # Page across the edits themselves. A copy bundled with the original
    # must not change which standalone edit wins when the latest is removed.
    app.press_button("Later messages")
    search("Driftwood")
    app.button_bounds("Show message from alice: Driftwood")
    app.xdo("key", "ctrl+a", "type", "Hemlock")
    app.press_button("Show message from alice: Hemlock")
    open_history()
    history(4)
    remove(elm, [hemlock, birch, alder], "Hemlock")
    history(3)
    app.press_button("Close message edits")
    focused("Hemlock", "Cypress", "Elmwood", capture="oldest")
    open_history()
    remove(hemlock, [birch, alder], "Birch")
    history(2)
    app.press_button("Close message edits")
    focused("Birch", "Cypress", "Hemlock")
    open_history()
    remove(alder, [birch], "Birch")
    history(1)
    app.press_button("Close message edits")
    focused("Birch", "Cypress", "Hemlock", "Alder", capture="intermediate")
    print("PASS: after paging over the edits, removing Hemlock restored Birch. Removing the earlier Alder kept Birch.", flush=True)
    open_history()
    history(1)
    remove(birch, [])
    until("history closed", lambda: "Close message edits" not in json.loads(app.accessible_controls()))
    edits = ("Juniper", "Walnut", "Chestnut", "Cypress", "Hemlock", "Alder", "Birch", "Elmwood")
    focused("Redwood", *edits)
    app.press_button("Encrypted workshop")
    app.see("UnsentDraft", left=440)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start(link)
    focused("Redwood", *edits, capture="restart")
    print("PASS: removing Birch closed history and cleared the marker. The link reopened the original after restart with the draft.", flush=True)
    search("Redwood")
    app.button_bounds("Show message from alice: Redwood")
    api("redact/" + quote(original, safe="") + "/remove-original", {})
    assert api("event/" + quote(original, safe=""))["content"] == {}
    until("original disappeared from room search", lambda:
          "No matches in loaded messages" in json.loads(app.accessible_controls("--text")))
    assert "Show message from alice: Redwood" not in app.accessible_controls("--text")
    app.xdo("key", "Escape")
    app.button_bounds("Return to live")
    app.see("removed", left=440)
    assert not any(w["text"] in (*edits, "Redwood") for w in app.words(region=(440, 1120)))
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/context-removed.png")
    app.press_button("Return to live")
    app.see("Driftwood", left=440)
    app.see("Brambleberrypie", left=440)
    print("PASS: removing Redwood cleared the open room result and its accessible action. Escape showed the removal in context.", flush=True)

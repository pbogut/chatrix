"""Open a permalink, then page backwards over replacements before their parent."""
import json
import os
from urllib.parse import quote

from devtools_journey import matrix


def run(app, server, binary, until, cleanup):
    app.login()
    app.type_message("WorkshopDraft")
    app.all_rooms()
    app.click("Outside", left=70, right=438)
    app.see("Newest", left=440)
    room = app.selected()
    app.type_room_draft("ForestDraft")
    app.press_button("Encrypted workshop")
    app.see("WorkshopDraft", left=440)

    def api(path, body=None):
        return matrix(server, {"access_token":"directory-fixture-token"},
                      "rooms/" + quote(room, safe="") + "/" + path, body)

    def capture(name):
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/" + name + ".png")

    events = {e["content"].get("body"): e for e in api("messages?dir=b&limit=100")["chunk"]}
    original = events["Redwood"]["event_id"]
    anchor = events["Newest"]["event_id"]
    tied = sorted(["Birch", "Cedar"], key=lambda w: events["* " + w]["event_id"], reverse=True)
    versions = ["Cypress", *tied, "Alder"]
    assert events["* Pine"]["sender"] != events["Redwood"]["sender"]
    assert [events["* " + w]["origin_server_ts"] - 1700000000000 for w in versions] == [3, 2, 2, 1]
    print("Matrix order:", [(w, events["* " + w]["event_id"]) for w in versions], flush=True)
    app.run(binary, f"https://matrix.to/#/{quote(room, safe='')}/{quote(anchor, safe='')}")
    app.button_bounds("Return to live")
    app.press_button("Search this room")
    app.button_bounds("Search all rooms")
    app.xdo("type", "Cypress")
    match = "Show message from @gardenbridge:chatrix.test: Cypress"
    for _ in range(2):
        assert match not in json.loads(app.accessible_controls())
        app.press_button("Search earlier messages")
    app.press_button(match)

    def check(word):
        app.button_bounds("Return to live")
        body = app.see(word, left=440)
        # The hover background can cover the middle of the selected row.
        assert app.color_area((38, 40, 45), f"40x10+1040+{body['top']}") > 350
        app.see("ForestDraft", left=440)
        assert app.selected() == room
        capture("timeline-" + word)
        parent = api("event/" + quote(original, safe=""))
        assert parent["event_id"] == original and parent["content"]["body"] == "Redwood"
        print("Displayed", word, "original Redwood", original, flush=True)
        if word == "Redwood":
            assert not any(label.startswith("Edited at ") or label == "Click to view edits"
                           for label in json.loads(app.accessible_controls()))
            return
        x, y, w, h = app.edit_marker(440, 1120)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
        app.button_bounds("Close message edits")
        app.see("Redwood", left=240, right=480)
        capture("history-" + word)
        remaining = versions[versions.index(word):]
        assert sum(label.startswith("Remove edit at ") for label in json.loads(app.accessible_controls("--text"))) == len(remaining)
        # Inspect the actual version under each diff without confirming removal.
        for expected in remaining:
            app.xdo("key", "Tab", "Return")
            app.button_bounds("Remove")
            app.see(expected, left=330, right=780)
            app.xdo("key", "Escape")
            app.button_bounds("Close message edits")
        app.press_button("Close message edits")

    def remove(word):
        event = events["* " + word]["event_id"]
        api("redact/" + quote(event, safe="") + "/remove-" + word, {})
        assert api("event/" + quote(event, safe=""))["content"] == {}

    for word in versions:
        check(word)
        remove(word)
    check("Redwood")
    app.press_button("Encrypted workshop")
    app.see("WorkshopDraft", left=440)
    print("PASS: backward pages preserved Matrix ordering and both drafts.", flush=True)

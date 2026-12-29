"""Open a permalink, then page backwards over replacements before their parent."""
import json
import os
from copy import deepcopy
from threading import Event
from time import monotonic
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def run(app, server, binary, until, cleanup):
    reads = []
    responses = []
    contexts = []
    history_pages = []
    edit_responses = []
    redactions = []
    held, release, returning = Event(), Event(), Event()
    started = 0

    def intercept(path, body):
        nonlocal started
        if "/context/" in path:
            contexts.append(path)
        if "/redact/" in path:
            redactions.append(path)
        if edit_responses and unquote(path).endswith("/event/" + edit_responses[-1]["event_id"]):
            return 200, edit_responses.pop()
        if history_pages and unquote(path).endswith("/relations/" + original + "/m.replace"):
            return 200, history_pages.pop()
        if responses and unquote(path).endswith("/event/" + original):
            response = responses.pop(0)
            reads.append(response)
            if response == "fail":
                return {"errcode":"M_UNKNOWN", "error":"Parent unavailable"}
            if response == "hold":
                started = monotonic()
                held.set()
                assert release.wait(4)
                returning.set()
                return 200, stale
            if response == "stale":
                return 200, stale
            if response == "wrong room":
                return 200, wrong_room
            if response == "wrong sender":
                return 200, wrong_sender
            if response == "historical":
                return 200, historical
            if response == "malformed":
                return 200, malformed
            assert response == "fresh", response

    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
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

    messages = api("messages?dir=b&limit=100")["chunk"]
    events = {e["content"].get("body"): e for e in messages}
    fir = next(e for e in messages if e["origin_server_ts"] == 1700000000099)
    assert fir["content"] == {} and "redacted_because" in fir["unsigned"]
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

    def selected(word):
        body = app.see(word, left=440)
        # The hover background can cover the middle of the selected row.
        return app.color_area((38, 40, 45), f"40x10+1040+{body['top']}") > 350

    def removal_count():
        return sum(label.startswith("Remove edit at ") for label in json.loads(app.accessible_controls("--text")))

    def open_history():
        x, y, w, h = app.edit_marker(440, 1120)
        app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
        app.button_bounds("Close message edits")

    def check_refetches(event_id):
        # Break only the subsequent /event reads for an edit that loaded
        # correctly in the dialog, leaving the server copy intact.
        path = "event/" + quote(event_id, safe="")
        valid = api(path)
        invalid = deepcopy(valid)
        del invalid["content"]["msgtype"]
        source = "View source of edit 1"
        app.button_bounds(source)
        edit_responses.append(invalid)
        app.press_button(source)
        app.see("available", left=180, right=940)
        assert not edit_responses and "Copy event ID" not in json.loads(app.accessible_controls())
        capture("source-rejected")

        app.press_button(source)
        app.press_button("Copy original event source")
        text = until("plaintext source", lambda:
                     (value := app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
                     and valid["event_id"] in value and value)
        wire = json.loads(text)
        assert wire["event_id"] == valid["event_id"] and wire["content"] == valid["content"]
        app.press_button("Close")
        app.focus_button(source)
        app.xdo("key", "shift+Tab", "Return")
        app.button_bounds("Remove")
        app.see("Spruce", left=330, right=780)
        edit_responses.append(invalid)
        app.press_button("Remove")
        until("malformed edit rejected on confirmation", lambda:
              "this edit is no longer available" in app.accessible_controls("--status"))
        assert not edit_responses and not redactions, redactions
        assert api(path)["content"] == valid["content"]
        capture("removal-rejected")
        app.xdo("key", "Escape")
        app.press_button("Close message edits")
        app.see("ForestDraft", left=440)
        print("PASS: malformed Spruce blocked source and removal. Valid source matched Synapse; no redaction sent.", flush=True)

    def check(word, base="Redwood"):
        app.button_bounds("Return to live")
        until("highlighted " + word, lambda: selected(word))
        app.see("ForestDraft", left=440)
        assert app.selected() == room
        capture("timeline-" + word)
        parent = api("event/" + quote(original, safe=""))
        assert parent["event_id"] == original and parent["content"]["body"] == base
        print("Displayed", word, "original", base, original, flush=True)
        if word == base:
            assert not any(label.startswith("Edited at ") or label == "Click to view edits"
                           for label in json.loads(app.accessible_controls()))
            return
        open_history()
        if word == "Cypress":
            app.button_bounds("Earlier edits")
            capture("first-page")
            assert removal_count() == 2  # Cypress and Alder only
            app.press_button("Earlier edits")
            assert not history_pages
        app.see(base, left=240, right=480)
        capture("history-" + word)
        remaining = versions[versions.index(word):]
        assert removal_count() == len(remaining)
        # Inspect the actual version under each diff without confirming removal.
        for expected in remaining:
            app.xdo("key", "Tab", "Return")
            app.button_bounds("Remove")
            app.see(expected, left=330, right=780)
            app.xdo("key", "Escape")
            app.button_bounds("Close message edits")
        app.press_button("Close message edits")

    def remove(word, event=None):
        event = event or events["* " + word]["event_id"]
        api("redact/" + quote(event, safe="") + "/remove-" + word, {})
        assert api("event/" + quote(event, safe=""))["content"] == {}

    def return_snapshot():
        # A timed-out read would discard the reply without checking its contents.
        release.set()
        assert returning.wait(1) and monotonic() - started < 4
        print(f"Released stale parent after {monotonic() - started:.2f}s", flush=True)

    # A malformed copy must neither win by timestamp nor hide the real
    # Birch when the client follows Synapse's continuation and merges by ID.
    url = server + f"/_matrix/client/v1/rooms/{quote(room, safe='')}/relations/{quote(original, safe='')}/m.replace?limit=3"
    with urlopen(Request(url, headers={"Authorization":"Bearer " + app.session()["session"]["access_token"]})) as result:
        page = json.load(result)
    first = [e["content"]["body"] for e in page["chunk"]]
    assert page["next_batch"] and "* Alder" in first and "* Birch" not in first, first
    hemlock = deepcopy(events["* Birch"])
    hemlock["origin_server_ts"] = events["* Cypress"]["origin_server_ts"] + 1
    hemlock["content"]["body"] = "* Hemlock"
    hemlock["content"]["m.new_content"]["body"] = "Hemlock"
    del hemlock["content"]["msgtype"]
    page["chunk"].insert(0, hemlock)
    print("First history page: Hemlock without outer msgtype, then", first, flush=True)
    history_pages.append(page)
    check("Cypress")
    print("PASS: history rejected Hemlock and kept Cypress first and the real Birch in order.", flush=True)
    stale = api("event/" + quote(original, safe=""))
    assert stale["unsigned"]["m.relations"]["m.replace"]["event_id"] == events["* Cypress"]["event_id"]
    before = len(contexts)
    responses.extend(["fail", "stale", "malformed", "fresh"])
    remove("Cypress")
    malformed = api("event/" + quote(original, safe=""))
    del malformed["unsigned"]["m.relations"]["m.replace"]["content"]["msgtype"]
    until("fallback after failed parent read", lambda: reads)
    app.see(tied[0], left=440)
    until("retry stale parent without resetting the page", lambda: not responses or len(contexts) > before, timeout=50)
    assert len(contexts) == before and reads == ["fail", "stale", "malformed", "fresh"], (contexts, reads)
    print("PASS: failed read, stale Cypress, missing outer msgtype and fresh retry kept the paged hit.", flush=True)
    for word in versions[1:]:
        check(word)
        remove(word)
    check("Redwood")
    app.press_button("Encrypted workshop")
    app.see("WorkshopDraft", left=440)
    print("PASS: backward pages preserved Matrix ordering and both drafts.", flush=True)

    # Only the latest bundle and a redacted placeholder are on this page.
    # No surviving predecessor is in /context or recent sync.
    original = events["Maple"]["event_id"]
    versions = ["Juniper", "Hazel", "Poplar", "Walnut", "Aspen"]
    link = f"https://matrix.to/#/{quote(room, safe='')}/{quote(original, safe='')}"
    app.run(binary, link)
    check("Juniper", "Maple")
    responses.extend(["fail", "historical", "malformed", "fresh"])
    remove("Juniper")
    until("parent read failed", lambda: responses == ["historical", "malformed", "fresh"])
    historical = api("event/" + quote(original, safe=""))
    historical["unsigned"]["m.relations"]["m.replace"]["event_id"] = fir["event_id"]
    malformed = api("event/" + quote(original, safe=""))
    del malformed["unsigned"]["m.relations"]["m.replace"]["content"]["m.new_content"]["msgtype"]
    app.see("Maple", left=440)
    capture("failed-parent")
    until("response named the already redacted Fir", lambda: responses == ["malformed", "fresh"])
    app.see("Maple", left=440)
    until("response missing replacement msgtype", lambda: responses == ["fresh"])
    app.see("Maple", left=440)
    until("quiet room retry", lambda: not responses, timeout=40)
    check("Hazel", "Maple")
    print("PASS: Maple stayed visible through failure, historical redaction and missing msgtype, then recovered Hazel.", flush=True)

    # Poplar is outside the page. Remove it before the currently bundled
    # edit, while away. Simulate an out-of-date bundle with its real event.
    app.press_button("Encrypted workshop")
    app.see("WorkshopDraft", left=440)
    stale = api("event/" + quote(original, safe=""))
    stale["unsigned"]["m.relations"]["m.replace"] = events["* Poplar"]
    remove("Poplar")
    remove("Hazel")
    wrong_room = api("event/" + quote(original, safe=""))
    wrong_room["unsigned"]["m.relations"]["m.replace"]["room_id"] = app.selected()
    wrong_sender = api("event/" + quote(original, safe=""))
    wrong_sender["unsigned"]["m.relations"]["m.replace"]["sender"] = events["* Pine"]["sender"]
    responses.extend(["stale", "wrong room", "wrong sender", "fresh"])
    app.run(binary, link)
    until("parent read with conflicting room", lambda: responses == ["wrong sender", "fresh"])
    app.see("Maple", left=440)
    until("parent read with conflicting sender", lambda: responses == ["fresh"])
    app.see("Maple", left=440)
    until("retried stale predecessor after reopening", lambda: not responses, timeout=40)
    check("Walnut", "Maple")
    print("PASS: reopening rejected removed Poplar, wrong room and wrong sender before recovering Walnut.", flush=True)

    # Return a real snapshot of Aspen after its redaction and a newer edit.
    responses.extend(["hold", "fresh"])
    remove("Walnut")
    assert held.wait(10)
    stale = api("event/" + quote(original, safe=""))
    assert stale["unsigned"]["m.relations"]["m.replace"]["event_id"] == events["* Aspen"]["event_id"]
    remove("Aspen")
    willow = api("send/m.room.message/willow", {
        "msgtype":"m.text", "body":"* Willow", "m.new_content":{"msgtype":"m.text", "body":"Willow"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":original},
    })["event_id"]
    app.see("Willow", left=440)
    assert responses == ["fresh"]
    return_snapshot()
    until("stale Aspen rejected and parent retried", lambda: not responses)
    assert monotonic() - started < 7  # five-second timeout plus two-second retry
    versions = ["Willow"]
    check("Willow", "Maple")
    release.clear()
    held.clear()
    returning.clear()
    responses.append("hold")
    remove("Willow", willow)
    assert held.wait(10)
    stale = api("event/" + quote(original, safe=""))
    app.see("Maple", left=440)
    print("PASS: Willow arrived during a held read. Removing Willow restored Maple without Aspen.", flush=True)
    remove("Maple", original)
    until("selected Maple removed while read held", lambda: selected("removed"), timeout=4)
    return_snapshot()
    app.press_button("Search this room")
    app.button_bounds("Search all rooms")
    app.xdo("type", "Maple")
    until("original still gone after delayed response", lambda:
          "No matches in loaded messages" in json.loads(app.accessible_controls("--text")))
    app.xdo("key", "Escape")
    assert selected("removed")
    assert not any(w["text"] in ("Maple", "Willow", "Aspen", "Walnut", "Poplar", "Hazel", "Juniper")
                   for w in app.words(region=(440, 1120)))
    app.see("ForestDraft", left=440)
    assert app.selected() == room
    capture("removed-original")
    print("PASS: the delayed original did not restore redacted Maple to the timeline or room search.", flush=True)

    # Opening the source viewer can change the timeline's scroll position.
    # Exercise it separately after the paged search and parent retry checks.
    app.enable_device_tools()
    original = events["Redwood"]["event_id"]
    spruce = api("send/m.room.message/spruce", {
        "msgtype":"m.text", "body":"* Spruce", "m.new_content":{"msgtype":"m.text", "body":"Spruce"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":original},
    })["event_id"]
    app.run(binary, f"https://matrix.to/#/{quote(room, safe='')}/{quote(original, safe='')}")
    app.see("Spruce", left=440)
    open_history()
    check_refetches(spruce)

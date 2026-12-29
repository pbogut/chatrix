"""Exercise poll rendering, voting and disclosure in the two desktop windows."""

import json
import os
import subprocess
import time
from pathlib import Path
from threading import Event
from urllib.error import HTTPError
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen


def capture_failure(app, name, controls):
    """A closed or unresponsive window must not hide the failed assertion."""
    if app.app.poll() is not None:
        return
    for cmd in (
        ["/usr/bin/python3", "scripts/accessible-controls.py", str(app.app.pid), controls],
        ["import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / name)],
    ):
        try:
            result = subprocess.run(cmd, env=app.env, timeout=5, capture_output=True, check=True)
            if result.stdout:
                print("Visible poll controls:", result.stdout.decode(errors="replace"), flush=True)
        except (OSError, subprocess.SubprocessError) as error:
            print("Poll diagnostic failed:", error, flush=True)


def open_history(app, name="DM"):
    other = app.see(name, left=70, right=438)
    app.xdo("mousemove", "--window", app.window, int(other["left"])+4, int(other["top"])+4, "click", 3)
    app.click("settings", left=70, right=438)
    app.press_button("Polls")


def focused(app, until, name):
    try:
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")), 6)
    except AssertionError:
        capture_failure(app, "poll-focus-failure.png", "--focused")
        raise


def check_private(app, selected, other):
    app.button_bounds("Selected: ✓ " + selected)
    labels = json.loads(app.accessible_controls("--text"))
    assert other in labels and "Submit vote" not in labels
    assert "Results will be visible when the poll is ended" in labels
    assert not any(" vote" in label.lower() or "Final result" in label for label in labels), labels


def polls(alice, bob, api, until):
    bob.click("DM", left=70, right=438)
    bob.see("Almanac", left=440)
    bob.press_button("Room Options")
    bob.press_button("Show message previews: off")
    def sidebar():
        return {word["text"] for word in bob.words(enlarged=True, region=(68, 438))}
    dm = quote(bob.selected(), safe="")
    poll_type = "org.matrix.msc3381.poll."
    text_key = "org.matrix.msc1767.text"
    def event(app, kind, txn, content):
        return api(app, f"rooms/{dm}/send/{poll_type}{kind}/{txn}", "PUT", content)["event_id"]
    def start(question, kind):
        return event(alice, "start", question, {text_key:"Fallback", poll_type+"start":{
            "question":{text_key:question}, "kind":poll_type + kind, "max_selections":1,
            "answers":[{"id":"a",text_key:"Apple"}, {"id":"p",text_key:"Pear"}],
        }})
    def finish(root, txn):
        return event(alice, "end", txn, {text_key:"Poll closed", poll_type+"end":{},
            "m.relates_to":{"rel_type":"m.reference", "event_id":root}})
    def responses(root):
        filters = quote(json.dumps({"types":[poll_type+"response"]}))
        history = api(bob, f"rooms/{dm}/messages?dir=b&limit=100&filter={filters}")
        return [e for e in history["chunk"] if e["content"].get("m.relates_to", {}).get("event_id") == root]
    def redact(target, txn):
        api(alice, f"rooms/{dm}/redact/{quote(target, safe='')}/{txn}", "PUT", {})
        assert api(bob, f"rooms/{dm}/event/{quote(target, safe='')}")["content"] == {}
    def mine(root):
        history = api(alice, f"rooms/{dm}/messages?dir=b&limit=20")
        return next((e["content"][poll_type+"response"]["answers"] for e in history["chunk"]
                     if e["sender"] == "@bob:chatrix.test" and e["type"] == poll_type+"response"
                     and e["content"].get("m.relates_to", {}).get("event_id") == root), None)

    pins = f"rooms/{dm}/state/m.room.pinned_events"
    solstice, = api(alice, pins)["pinned"]
    bob.type_message("VoteDraft")
    bob.press_button("Room info")
    bob.press_button("Pinned messages")
    evening = "Option 2, Evening"
    bob.button_bounds(evening, 800, 1120)
    until("previous vote loaded with the pinned poll", lambda: "1 vote cast. Vote to see the results" in json.loads(bob.accessible_controls("--status")))
    power = f"rooms/{dm}/state/m.room.power_levels"
    levels = api(alice, power)
    restricted = {**levels, "events":{**levels.get("events", {}), poll_type+"response":50}}
    api(alice, power, "PUT", restricted)
    until("read-only pinned answers", lambda: evening not in json.loads(bob.accessible_controls()))
    bob.see("Evening", left=800)
    assert mine(solstice) is None
    api(alice, power, "PUT", levels)
    bob.focus_button(evening)
    bob.xdo("key", "Return")
    until("pinned vote reached Synapse", lambda: mine(solstice) == ["b"])
    other = bob.button_bounds("Option 2, Evening, selected, 1 vote", 800, 1120)
    x, y, w, h = bob.button_bounds("Option 1, Morning, 1 vote", 800, 1120)
    assert other[1] - y - h == 16 and w == 229, (x, y, w, h, other)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/pinned-poll-tie.png")
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    until("pinned vote changed", lambda: mine(solstice) == ["a"])
    bob.button_bounds("Option 1, Morning, selected, 2 votes", 800, 1120)
    bob.button_bounds("Option 2, Evening, 0 votes", 800, 1120)
    bob.see("Almanac", left=440, right=800)
    bob.see("VoteDraft", left=440, right=800)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/pinned-poll.png")
    api(alice, pins, "PUT", {"pinned":[]})
    until("pin controls removed", lambda: "Option 2, Evening, 0 votes" not in json.loads(bob.accessible_controls()))
    api(alice, pins, "PUT", {"pinned":[solstice]})
    bob.button_bounds("Option 1, Morning, selected, 2 votes", 800, 1120)
    bob.button_bounds("Option 2, Evening, 0 votes", 800, 1120)
    api(alice, pins, "PUT", {"pinned":[]})
    until("Solstice removed again", lambda: "Option 2, Evening, 0 votes" not in json.loads(bob.accessible_controls()))
    bob.press_button("Close")
    print("PASS: the recent reaction did not hide Alice's older Solstice vote. Bob lost and regained voting permission, voted by keyboard and changed by pointer. Repinning counted both Morning votes and kept VoteDraft.", flush=True)

    def vote(root, question, answer, answer_id):
        bob.click(question, left=440)
        def choice():
            rows = [w for w in bob.words(True, enlarged=True) if w["text"] == answer and int(w["left"]) > 440]
            return max(rows, key=lambda w:int(w["top"]), default=None)
        row = until("answer selection", choice)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"])+4, int(row["top"])+4, "click", 1)
        bob.click("Submit", left=440)
        until("only the selected answer was sent", lambda: mine(root) == [answer_id])
    disclosed = start("Harvest", "disclosed")
    bob.see("Pear", left=440)
    until("sender and poll question in the DM preview", lambda: {"alice:", "Harvest"} <= sidebar())
    assert not sidebar().intersection({"Apple", "Pear", "Fallback"})
    print("PASS: the DM preview showed alice: Harvest, without the fallback or the answer choices.", flush=True)
    x, y, w, h = bob.button_bounds("View sender profile: alice", 440, 800)
    question = bob.see("Harvest", left=440)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/poll-preview.png")
    # The 20 px icon and its 12 px gap precede the question.
    assert (w, h) == (30, 30) and 8 <= int(question["top"]) - y - h <= 20, (question, x, y, w, h)
    assert abs(int(question["left"]) - x - 88) <= 2, (question, x)
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    bob.button_bounds("Send message to alice")
    bob.xdo("mousemove", "--window", bob.window, 1, 1)
    bob.press_button("Close profile")
    bob.see("Harvest", left=440)
    assert mine(disclosed) is None
    print("PASS: the poll avatar opened Alice's profile without voting.", flush=True)
    x, y, w, h = bob.button_bounds("Option 1, Apple", 440, 1120)
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    until("direct room vote", lambda: mine(disclosed) == ["a"])
    bob.button_bounds("Option 1, Apple, selected, 1 vote", 440, 1120)
    bob.focus_button("Option 2, Pear, 0 votes")
    bob.xdo("key", "Return")
    until("keyboard changed the room vote", lambda: mine(disclosed) == ["p"])
    bob.button_bounds("Option 2, Pear, selected, 1 vote", 440, 1120)
    bob.composer_menu()
    bob.press_button("Create poll")
    bob.click("Post", buttons=True)
    bob.see("question", buttons=True)
    for placeholder, value in [("Question", "Supper"), ("First", "Apple"), ("Second", "Pear")]:
        bob.click(placeholder, left=440)
        bob.xdo("type", value)
    bob.click("type", buttons=True)
    bob.see("hidden", buttons=True)
    bob.click("Post", buttons=True)
    def posted():
        events = api(alice, f"rooms/{dm}/messages?dir=b&limit=12")["chunk"]
        return next((e for e in events if e["type"] == poll_type+"start" and e["sender"] == "@bob:chatrix.test"), None)
    created = until("created poll reached the other account", posted)
    content = created["content"][poll_type+"start"]
    assert content["kind"] == poll_type+"undisclosed" and content["question"][text_key] == "Supper"
    assert [answer[text_key] for answer in content["answers"]] == ["Apple", "Pear"]
    hidden = created["event_id"]
    bob.see("visible", left=440)
    until("own poll question in the DM preview", lambda: "Supper" in sidebar())
    assert not sidebar().intersection({"bob:", "Apple", "Pear"})
    vote(hidden, "Supper", "Apple", content["answers"][0]["id"])
    bob.button_bounds("Option 1, Apple, selected", 440, 1120)
    api(alice, pins, "PUT", {"pinned":[hidden]})
    bob.press_button("Room info")
    bob.press_button("Pinned messages")
    bob.button_bounds("Option 1, Apple, selected", 800, 1120)
    bob.see("visible", left=800)
    # The question is on the 24 px line above the first answer, with an 8 px gap.
    x, y, w, h = bob.button_bounds("Option 1, Apple, selected", 440, 800)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/pinned-poll-hidden.png")
    bob.xdo("mousemove", "--window", bob.window, x + 36, y - 20, "click", 3)
    bob.click("End", buttons=True)
    bob.see("reveals", buttons=True)
    bob.click("Confirm", buttons=True)
    def ending():
        history = api(alice, f"rooms/{dm}/messages?dir=b&limit=12")["chunk"]
        return next((e["content"] for e in history if e["type"] == poll_type+"end"
                     and e["content"]["m.relates_to"]["event_id"] == hidden), None)
    assert "Apple" in until("peer received the final result", ending)[text_key]
    for left, right in [(440, 800), (800, 1120)]:
        until("final poll result", lambda: bob.accessible_controls("--status-bounds", "Final result based on 1 vote", str(left), str(right)).strip())
    assert "Option 1, Apple, selected" not in json.loads(bob.accessible_controls())
    bob.see("Apple", left=800)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/pinned-poll-ended.png")
    api(alice, pins, "PUT", {"pinned":[]})
    bob.press_button("Close")
    print("PASS: the pinned hidden poll concealed counts until it ended, then showed the final tally without voting controls.", flush=True)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("Final", left=440)
    bob.see("Supper", left=440)
    until("poll question after restart", lambda: "Supper" in sidebar())
    print("PASS: voting, ending the poll and restarting kept Supper in the room list.", flush=True)
    print("PASS: voted and changed the vote in an open poll. Created a hidden poll, voted and ended it. The other account received the winning answer, and the closed poll survived restart.", flush=True)
    original = alice.selected()
    alice.type_message("Sorrel")
    def message(txn, content):
        return api(alice, f"rooms/{dm}/send/m.room.message/{txn}", "PUT", {"msgtype":"m.text", **content})["event_id"]
    solstice_end = finish(solstice, "old-end")
    dusk = message("after-solstice", {"body":"Dusk"})
    view = "View poll in timeline"
    opened = Path(alice.env["CHATRIX_OPENED_URL"])
    def permalink(target, modifier="Control_L"):
        opened.unlink(missing_ok=True)
        x, y, w, h = alice.button_bounds(view)
        alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2,
                  "keydown", modifier, "click", 1, "keyup", modifier)
        url = until("poll permalink", lambda: opened.exists() and opened.read_text().strip())
        assert url == f"https://matrix.to/#/{bob.selected()}/{target}", url
        alice.button_bounds("Back to polls")
        assert alice.selected() == original
        opened.unlink()
    def highlighted(app, word, right=1120, ended=False):
        if ended:
            # The thread summary can repeat the question above the end card.
            label = "Poll ended: " + word
            bounds = until(label, lambda: app.accessible_controls("--status-bounds", label, "440", str(right)).strip())
            x, y, w, h = json.loads(bounds)
            crop = f"40x8+{x-48}+{y}"
        else:
            y = int(app.see(word, left=440, right=right)["top"])
            crop = f"40x8+{right-65}+{y}"
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/poll-target-{word}.png")
        assert 60 < y < 630 and app.color_area((38, 40, 45), crop) > 300, (word, crop)
        assert view not in json.loads(app.accessible_controls()) and not Path(app.env["CHATRIX_OPENED_URL"]).exists()
    def back():
        alice.xdo("key", "alt+Left")
        alice.see("Sorrel", left=440)
        assert alice.selected() == original
    def buttons():
        return json.loads(alice.accessible_controls())
    def results():
        return [s for s in json.loads(alice.accessible_controls("--text"))
                if s.startswith(("Option ", "Final result based on "))]
    def expect_results(*lines):
        try:
            until(f"poll results {lines}", lambda: results() == list(lines))
        except AssertionError:
            capture_failure(alice, "poll-history-failure.png", "--text")
            raise
        assert "Submit vote" not in buttons()
        assert alice.selected() == original
    apple = "Option 1, Apple, winning option, 1 vote"
    morning = "Option 1, Morning, winning option, 2 votes"
    two = "Final result based on 2 votes"
    pear = "Option 2, Pear, 0 votes"
    one = "Final result based on 1 vote"
    zero = "Final result based on 0 votes"
    private = "Results will be visible when the poll is ended"
    def room_history():
        open_history(alice)
        alice.button_bounds("Harvest")
        assert results() == []
        until("DM history reached the start", lambda: "Loading polls…" not in json.loads(alice.accessible_controls("--status")))
        assert not {"Load more polls", "Retry"}.intersection(buttons())
    def show_end(app, question):
        open_history(app)
        app.press_button("Past polls")
        app.press_button(question)
        app.press_button(view)
        check_end(app, question)
    def check_end(app, question, *labels):
        try:
            until(f"{question} end in the timeline", lambda: {"Poll ended: " + question, *labels}
                  <= set(json.loads(app.accessible_controls("--status"))))
        except AssertionError:
            capture_failure(app, "poll-target-failure.png", "--status")
            raise
    room_history()
    alice.press_button("Harvest")
    alice.button_bounds("Pear")
    assert "1 vote cast. Vote to see the results" in json.loads(alice.accessible_controls("--status"))
    assert results() == []
    assert "Submit vote" not in buttons()
    def click_choice(label):
        x, y, w, h = alice.button_bounds(label)
        alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
    def harvest_votes():
        return [e for e in reversed(responses(disclosed)) if e["sender"] == "@alice:chatrix.test"]
    click_choice("Apple")
    click_choice("Selected: ✓ Apple · 1 vote")
    alice.focus_button("Pear · 1 vote")
    alice.xdo("key", "Return", "Return")
    alice.button_bounds("Selected: ✓ Pear · 2 votes")
    click_choice("Selected: ✓ Pear · 2 votes")
    alice.button_bounds("Apple · 0 votes")
    assert alice.accessible_controls("--can-press", "Selected: ✓ Pear · 2 votes").strip() == "false"
    assert "Based on 2 votes" in json.loads(alice.accessible_controls("--status"))
    assert alice.selected() == original
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/history-vote.png")
    first, replacement = harvest_votes()
    for ballot, answer in ((first, "a"), (replacement, "p")):
        assert ballot["content"]["m.relates_to"] == {"rel_type":"m.reference", "event_id":disclosed}
        assert ballot["content"][poll_type+"response"]["answers"] == [answer]
    redact(replacement["event_id"], "undo-pear")
    alice.button_bounds("Selected: ✓ Apple · 1 vote")
    assert [v["event_id"] for v in harvest_votes()] == [first["event_id"]]
    redact(first["event_id"], "undo-apple")
    alice.button_bounds("Apple")
    alice.button_bounds("Pear")
    assert not harvest_votes()
    assert "1 vote cast. Vote to see the results" in json.loads(alice.accessible_controls("--status"))
    print("PASS: pointer Apple then Enter on Pear sent exactly two Harvest responses despite repeats. Bob read both references. Removing Pear restored Apple, and removing Apple concealed the counts.", flush=True)
    alice.press_button("Back to polls")
    focused(alice, until, "Harvest")
    trellis = start("Trellis", "undisclosed")
    alice.press_button("Trellis")
    alice.press_button("Apple")
    vote_event, = until("vote cast from the other room's settings", lambda: responses(trellis))
    assert vote_event["sender"] == "@alice:chatrix.test"
    assert vote_event["content"][poll_type+"response"]["answers"] == ["a"]
    until("Trellis vote synced", lambda: "Sending vote…" not in json.loads(alice.accessible_controls("--status")))
    check_private(alice, "Apple", "Pear")
    click_choice("Selected: ✓ Apple")
    assert private in json.loads(alice.accessible_controls("--status")) and results() == []
    permalink(trellis)
    alice.focus_button(view)
    alice.xdo("key", "Return")
    alice.button_bounds("Option 1, Apple, selected", 440, 1120)
    highlighted(alice, "Trellis")
    assert quote(alice.selected(), safe="") == dm
    assert private in json.loads(alice.accessible_controls("--status"))
    assert [e["event_id"] for e in responses(trellis)] == [vote_event["event_id"]]
    back()
    room_history()
    alice.press_button("Trellis")
    alice.button_bounds("Selected: ✓ Apple")
    trellis_end = finish(trellis, "hidden-end")
    expect_results(apple, pear, one)
    permalink(trellis_end, "Super_L")
    assert "Apple" not in buttons() and "Poll ended" in json.loads(alice.accessible_controls("--status"))
    alice.press_button("Back to polls")
    alice.button_bounds("Harvest")
    focused(alice, until, "✓ Active polls")
    assert "Trellis" not in buttons() and results() == []
    alice.press_button("Past polls")
    alice.button_bounds("Trellis")
    expect_results(apple, one, apple, one, morning, two)
    alice.press_button("Back to chat")
    assert alice.selected() == original
    alice.see("Sorrel", left=440)
    room_history()
    alice.press_button("Past polls")
    expect_results(apple, one, apple, one, morning, two)
    alice.press_button("Supper")
    expect_results(apple, pear, one)
    alice.press_button("Back to polls")
    alice.button_bounds("Trellis")
    show_end(bob, "Trellis")
    bob.xdo("key", "alt+Left")
    until("back to the original question", lambda: "Poll ended: Trellis" not in json.loads(bob.accessible_controls("--status")))
    redact(trellis_end, "reopen-trellis")
    until("end removed and tally hidden in the open timeline",
          lambda: private in json.loads(bob.accessible_controls("--status")))
    assert "Poll ended: Trellis" not in json.loads(bob.accessible_controls("--status"))
    bob.see("VoteDraft", left=440)
    expect_results(apple, one, morning, two)
    assert "Trellis" not in buttons()
    alice.press_button("Active polls")
    alice.press_button("Trellis")
    alice.button_bounds("Selected: ✓ Apple")
    assert private in json.loads(alice.accessible_controls("--status")) and results() == []
    permalink(trellis)
    alice.press_button("Back to polls")
    alice.press_button("Past polls")
    second_end = finish(trellis, "trellis-again")
    expect_results(apple, one, apple, one, morning, two)
    show_end(bob, "Trellis")
    redact(vote_event["event_id"], "remove-response")
    assert responses(trellis) == []
    expect_results(zero, apple, one, morning, two)
    alice.press_button("Trellis")
    expect_results("Option 1, Apple, 0 votes", pear, zero)
    permalink(second_end)
    until("response removed in the focused card", lambda: zero in json.loads(bob.accessible_controls("--status")))
    redact(trellis, "remove-start")
    until("redacted question removed from the timeline",
          lambda: "Poll ended: Trellis" not in json.loads(bob.accessible_controls("--status")))
    alice.button_bounds("Supper")
    assert view not in buttons() and "Trellis" not in buttons()
    focused(alice, until, "✓ Past polls")
    expect_results(apple, one, morning, two)
    print("PASS: Trellis hid Alice's vote until a live end. Reopening kept Apple, redacting the response left zero votes without a winner, and removing the question returned to Past polls. Solstice loaded automatically behind 72 messages.", flush=True)
    assert json.loads(alice.accessible_controls("--text")).count("Solstice") == 1
    ballots = responses(solstice)
    assert len(ballots) == 3
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/past-polls.png")
    alice.press_button("Solstice")
    expect_results(morning, "Option 2, Evening, 0 votes", two)
    # Put the end offscreen, within one sync batch. The subsequent
    # redaction tells us the desktop has received the newer messages.
    for i in range(10):
        message(f"after-dusk-{i}", {"body":f"Nightfall {i}\nMoonrise\nStarlight"})
    changed = next(e for e in ballots if e["sender"] == "@bob:chatrix.test"
                   and e["content"][poll_type+"response"]["answers"] == ["a"])
    redact(changed["event_id"], "restore-evening")
    morning = "Option 1, Morning, winning option, 1 vote"
    evening = "Option 2, Evening, winning option, 1 vote"
    expect_results(morning, evening, two)
    alice.press_button("Back to polls")
    expect_results(apple, one, morning, evening, two)
    alice.press_button("Solstice")
    expect_results(morning, evening, two)
    permalink(solstice_end)
    context = api(alice, f"rooms/{dm}/context/{quote(solstice_end, safe='')}?limit=20")
    assert context["event"]["event_id"] == solstice_end and context["events_after"][0]["event_id"] == dusk
    assert solstice not in [e["event_id"] for e in context["events_before"]]
    x, y, w, h = alice.button_bounds(view)
    alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
    check_end(alice, "Solstice", morning, evening, two)
    highlighted(alice, "Solstice", ended=True)
    alice.see("Dusk", left=440)
    assert quote(alice.selected(), safe="") == dm
    assert len(responses(solstice)) == 2
    back()
    alice.xdo("key", "alt+Right")
    check_end(alice, "Solstice", morning, evening, two)
    alice.see("Dusk", left=440)
    back()
    print("PASS: Ctrl and Super opened the exact Matrix event links in place. Enter highlighted private Trellis. Clicking Solstice showed the final tie before Dusk. Back restored Sorrel and Forward returned to the end.", flush=True)
    # Leave the deleted end in Forward history while Alice stays in the workshop.
    redact(solstice_end, "remove-solstice-end")

    root = message("tree", {"body":"ElmTree"})
    message("leaf", {"body":"Leaf", "m.relates_to":{"rel_type":"m.thread", "event_id":root,
            "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    bob.see("VoteDraft", left=440)
    bob.press_button("Room info")
    bob.press_button("Polls")
    bob.button_bounds("Past polls")
    bob.button_bounds("Harvest")
    focused(bob, until, "Back to General")
    bob.xdo("key", "shift+Tab")
    focused(bob, until, "Polls")
    bob.press_button("Past polls")
    bob.press_button("Supper")
    bob.button_bounds(view)
    assert "Submit vote" not in json.loads(bob.accessible_controls())
    focused(bob, until, "Back to polls")
    bob.xdo("key", "Return")
    focused(bob, until, "Supper")
    bob.press_button("Back to chat")
    bob.button_bounds("Polls", 800, 1120)
    bob.see("VoteDraft", left=440, right=800)
    print("PASS: Room info opened Polls directly. Back kept the past tab and returned to Room info with VoteDraft.", flush=True)
    bob.click("Threads", left=800)
    bob.click("ElmTree", left=800)
    bob.type_message("ThreadDraft", left=800)
    bob.composer_menu(thread=True)
    bob.press_button("Create thread poll")
    bob.press_button("Cancel")
    bob.see("ThreadDraft", left=800)
    bob.composer_menu(thread=True)
    bob.press_button("Create thread poll")
    for placeholder, value in [("Question", "Understory"), ("First", "Moss"), ("Second", "Fern")]:
        bob.click(placeholder, left=650)
        bob.xdo("type", value)
    bob.press_button("Post poll")
    def thread_poll():
        return next((e for e in api(alice, f"rooms/{dm}/messages?dir=b&limit=10")["chunk"]
                     if poll_type+"start" in e["content"] and e["content"][poll_type+"start"]["question"][text_key] == "Understory"), None)
    thread_event = until("thread poll received", thread_poll)
    content = thread_event["content"]
    assert content["m.relates_to"]["rel_type"] == "m.thread" and content["m.relates_to"]["event_id"] == root
    bob.see("Understory", left=800)
    bob.see("ThreadDraft", left=800)
    bob.see("VoteDraft", left=440, right=800)
    print("PASS: cancelled one thread poll and posted another. The peer received the question with its thread root and both drafts stayed in place.", flush=True)

    bob.click("Understory", left=800)
    bob.press_button("Fern")
    bob.button_bounds("Submit vote", 800, 1120)
    api(alice, power, "PUT", restricted)
    until("thread vote closed after losing permission", lambda: "Submit vote" not in json.loads(bob.accessible_controls()))
    assert mine(thread_event["event_id"]) is None
    bob.see("ThreadDraft", left=800)
    api(alice, power, "PUT", levels)
    bob.focus_button("Option 2, Fern")
    bob.xdo("key", "Return")
    fern = content[poll_type+"start"]["answers"][1]["id"]
    until("thread vote received", lambda: mine(thread_event["event_id"]) == [fern])
    bob.button_bounds("Option 2, Fern, selected, 1 vote", 800, 1120)
    row = bob.see("Understory", left=800)
    bob.xdo("mousemove", "--window", bob.window, int(row["left"])+4, int(row["top"])+4, "click", 3)
    bob.button_bounds("End poll", 800, 1120)
    assert "Pin" not in json.loads(bob.accessible_controls())
    api(alice, power, "PUT", {**levels, "events":{**levels.get("events", {}), "m.room.pinned_events":0}})
    bob.press_button("Pin")
    bob.press_button("Confirm Pin")
    until("thread poll pinned", lambda: api(alice, pins)["pinned"] == [thread_event["event_id"]])
    until("pin badge on thread poll", lambda: bob.accessible_controls("--status-bounds", "Pinned message", "800", "1120").strip())
    row = bob.see("Understory", left=800)
    bob.xdo("mousemove", "--window", bob.window, int(row["left"])+4, int(row["top"])+4, "click", 3)
    bob.button_bounds("Unpin", 800, 1120)
    bob.press_button("End poll")
    bob.press_button("Confirm End poll")
    bob.see("Final", left=800)
    assert any(e["type"] == poll_type+"end" and e["content"].get("m.relates_to", {}).get("event_id") == thread_event["event_id"]
               and "Fern" in e["content"][text_key] for e in api(alice, f"rooms/{dm}/messages?dir=b&limit=10")["chunk"])
    bob.see("ThreadDraft", left=800)
    print("PASS: voted for Fern inside the thread and ended the poll there. The peer received the final result for the same poll.", flush=True)
    row = bob.see("Understory", left=800)
    bob.xdo("mousemove", "--window", bob.window, int(row["left"])+4, int(row["top"])+4)
    bob.focus_button("Unpin")
    bob.xdo("key", "Return")
    bob.press_button("Confirm Unpin")
    until("thread poll unpinned", lambda: api(alice, pins)["pinned"] == [])
    bob.see("ThreadDraft", left=800)
    bob.see("VoteDraft", left=440, right=800)
    print("PASS: a role change enabled Pin in the thread poll menu. The badge appeared and keyboard Unpin removed the ended poll without disturbing either draft.", flush=True)

    open_history(bob)
    bob.button_bounds("Past polls")
    bob.press_button("Harvest")
    bob.press_button(view)
    bob.button_bounds("Option 2, Pear, selected, 1 vote", 440, 800)
    highlighted(bob, "Harvest", 800)
    bob.see("ThreadDraft", left=800)
    bob.see("VoteDraft", left=440, right=800)
    bob.xdo("key", "alt+Left")
    bob.see("ElmTree", left=440, right=800)
    bob.see("ThreadDraft", left=800)
    bob.see("VoteDraft", left=440, right=800)
    show_end(bob, "Understory")
    highlighted(bob, "Understory", 800, ended=True)
    until("Fern won in the room", lambda: bob.accessible_controls(
        "--status-bounds", "Option 2, Fern, winning option, 1 vote", "440", "800").strip())
    bob.see("ThreadDraft", left=800)
    bob.see("VoteDraft", left=440, right=800)
    bob.xdo("key", "alt+Left")
    bob.see("ElmTree", left=440, right=800)
    print("PASS: opening Harvest and Understory's end kept VoteDraft and ThreadDraft in the open thread. Back returned to ElmTree.", flush=True)
    bob.press_button("Close")
    multiple = event(alice, "start", "multiple", {text_key:"Meadow", poll_type+"start":{
        "question":{text_key:"Meadow"}, "kind":poll_type+"disclosed", "max_selections":2,
        "answers":[{"id":"a",text_key:"Clover"}, {"id":"b",text_key:"Poppy"}],
    }})
    bob.click("Meadow", left=440)
    bob.press_button("Clover")
    bob.press_button("Poppy")
    bob.press_button("Submit vote")
    until("two selections in one response", lambda: mine(multiple) == ["a", "b"])
    until("two votes from one voter", lambda: "Based on 2 votes" in json.loads(bob.accessible_controls("--status")))
    for label in ("Option 1, Clover, selected, 1 vote", "Option 2, Poppy, selected, 1 vote"):
        x, y, w, h = bob.button_bounds(label, 440, 1120)
        assert bob.accessible_controls("--can-press", label).strip() == "false"
        # Measure the middle of the rounded bar, excluding the 12 px padding and border.
        filled = bob.color_area((235, 238, 242), f"{w-26}x2+{x+13}+{y+h-12}")
        assert abs(filled - (w-26)) <= 4, (label, filled, w)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/poll-multiple.png")
    room_history()
    alice.press_button("Meadow")
    alice.press_button("Choose multiple answers")
    alice.press_button("Clover")
    alice.press_button("Poppy")
    assert len(responses(multiple)) == 1
    alice.press_button("Submit vote")
    alice.button_bounds("Retry vote")
    alice.button_bounds("Clover")
    alice.button_bounds("Poppy")
    assert len(responses(multiple)) == 1 and "Submit vote" not in buttons()
    alice.press_button("Back to polls")
    alice.press_button("Meadow")
    alice.press_button("Retry vote")
    alice.button_bounds("Selected: ✓ Clover · 2 votes")
    alice.button_bounds("Selected: ✓ Poppy · 2 votes")
    extra, = [e for e in responses(multiple) if e["sender"] == "@alice:chatrix.test"]
    assert extra["content"][poll_type+"response"]["answers"] == ["a", "b"]
    print("PASS: after a rejected multi-answer vote, Meadow restored the previous marks. Retry after Back submitted Clover and Poppy together in one response.", flush=True)
    redact(extra["event_id"], "undo-both")
    alice.button_bounds("Poppy")
    assert "Submit vote" not in buttons()
    alice.press_button("Poppy")
    until("three choices from two accounts", lambda: len(responses(multiple)) == 2)
    votes = responses(multiple)
    assert {e["sender"]:e["content"][poll_type+"response"]["answers"] for e in votes} == {
        "@bob:chatrix.test":["a", "b"], "@alice:chatrix.test":["b"]}
    until("active vote total", lambda: "Based on 3 votes" in json.loads(alice.accessible_controls("--status")))
    alice.press_button("Back to polls")
    alice.button_bounds("Meadow")
    assert results() == []
    alice.press_button("Past polls")
    alice.button_bounds("Supper")
    assert "Meadow" not in buttons()
    finish(multiple, "finish")
    poppy = "Option 2, Poppy, winning option, 2 votes"
    three = "Final result based on 3 votes"
    alice.button_bounds("Meadow")
    until("only the second option won", lambda: results()[:2] == [poppy, three])
    alice.focus_button("Meadow")
    alice.xdo("key", "Return")
    expect_results("Option 1, Clover, 1 vote", poppy, three)
    redact(next(e["event_id"] for e in votes if e["sender"] == "@alice:chatrix.test"), "remove-poppy")
    clover = "Option 1, Clover, winning option, 1 vote"
    poppy = "Option 2, Poppy, winning option, 1 vote"
    expect_results(clover, poppy, two)
    until("both winners in the final tally", lambda: {two, clover, poppy} <= set(json.loads(bob.accessible_controls("--status"))))
    alice.press_button("Back to polls")
    alice.button_bounds("Meadow")
    until("tie in Past polls", lambda: results()[:3] == [clover, poppy, two])
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/past-polls-tie.png")
    alice.press_button("Meadow")
    expect_results(clover, poppy, two)
    alice.press_button("Back to chat")
    alice.see("Sorrel", left=440)
    assert alice.selected() == original
    remaining, = responses(multiple)
    assert remaining["content"][poll_type+"response"]["answers"] == ["a", "b"]
    bob.see("VoteDraft", left=440)
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/poll-multiple-ended.png")
    print("PASS: Poppy won two of three votes from two people. Redacting Alice's vote left one response with Clover and Poppy. The room, Past polls and detail showed both winners and two votes. Both room drafts survived.", flush=True)
    alice.xdo("key", "alt+Right")
    alice.see("Meadow", left=440)
    assert quote(alice.selected(), safe="") == dm
    assert "Poll ended: Solstice" not in json.loads(alice.accessible_controls("--status"))
    back()
    print("PASS: after the end was redacted in the background, Forward opened the live DM and Back still restored Sorrel.", flush=True)

    alice.composer_menu()
    alice.press_button("Create poll")
    for placeholder, value in [("Question", "Canopy"), ("First", "Elm"), ("Second", "Ash")]:
        alice.click(placeholder, left=440)
        alice.xdo("type", value)
    alice.press_button("Poll type: open")
    alice.press_button("Post poll")
    workshop = quote(original, safe="")
    def ciphertext():
        events = api(alice, f"rooms/{workshop}/messages?dir=b&limit=12")["chunk"]
        assert not any(e["type"].startswith(poll_type) for e in events)
        return [e for e in events if e["type"] == "m.room.encrypted"]
    until("encrypted question reached Synapse", ciphertext)
    bob.all_rooms()
    open_history(bob, "Encrypted")
    bob.press_button("Canopy")
    bob.press_button("Elm")
    until("encrypted ballot reached Synapse", lambda: len(ciphertext()) == 2)
    response, start_event = ciphertext()
    assert response["sender"] == "@bob:chatrix.test"
    assert response["content"]["ciphertext"] and poll_type+"response" not in response["content"]
    assert response["content"]["m.relates_to"] == {"rel_type":"m.reference", "event_id":start_event["event_id"]}
    until("Canopy vote synced", lambda: "Sending vote…" not in json.loads(bob.accessible_controls("--status")))
    check_private(bob, "Elm", "Ash")
    assert private in json.loads(bob.accessible_controls("--status"))
    assert not any(s.startswith("Final result") for s in json.loads(bob.accessible_controls("--status")))
    question = alice.see("Canopy", left=440)
    alice.xdo("mousemove", "--window", alice.window, int(question["left"])+4, int(question["top"])+4, "click", 3)
    alice.press_button("End poll")
    alice.press_button("Confirm End poll")
    until("encrypted tally in the open settings", lambda:
          {one, "Option 1, Elm, winning option, 1 vote"} <= set(json.loads(bob.accessible_controls("--status"))))
    assert len(ciphertext()) == 3 and quote(bob.selected(), safe="") == dm
    print("PASS: Canopy, its ballot and its end reached Synapse encrypted. Bob voted from the workshop's settings while in the DM and saw one Elm vote only after the end.", flush=True)


def check_paging(app, server, cleanup, until):
    from room_loading_journey import matrix_proxy

    def api(method, path, data=None, token="directory-fixture-token"):
        headers = {"Authorization":"Bearer " + token, "Content-Type":"application/json"}
        request = Request(server + "/_matrix/client/v3/" + path,
                          json.dumps(data).encode() if data is not None else None, headers, method=method)
        with urlopen(request, timeout=15) as response:
            return json.load(response)

    # As in --timezone, Synapse accepts origin timestamps from an application service.
    room = api("POST", "createRoom", {"name":"Orchard", "preset":"public_chat"})["room_id"]
    path = "rooms/" + quote(room, safe="") + "/"
    poll = "org.matrix.msc3381.poll."
    text = "org.matrix.msc1767.text"
    now = int(time.time() * 1000)
    def send(kind, txn, content, days):
        ts = now - int(days * 86400000) if days else int(time.time() * 1000)
        return api("PUT", path + f"send/{kind}/{txn}?ts={ts}", content)["event_id"]
    def start(question, days):
        root = send(poll+"start", question, {text:question, poll+"start":{
            "question":{text:question}, "kind":poll+"undisclosed", "max_selections":1,
            "answers":[{"id":"a",text:"Apple"}, {"id":"p",text:"Pear"}]}}, days)
        assert api("GET", path + "event/" + quote(root, safe=""))["origin_server_ts"] == now - int(days * 86400000)
        return {"rel_type":"m.reference", "event_id":root}
    def end(root, txn, days):
        return send(poll+"end", txn, {text:"Closed", poll+"end":{}, "m.relates_to":root}, days)
    def messages(count, days):
        for i in range(count):
            send("m.room.message", f"gap-{days}-{i}", {"msgtype":"m.text", "body":f"Branch {i}"}, days)
    frost = start("Frost", 60)
    send(poll+"response", "vote", {"m.relates_to":frost, poll+"response":{"answers":["p"]}}, 59)
    end(frost, "frost-end", 58)
    messages(100, 40)
    thaw = start("Thaw", 30.5)
    messages(56, 30)
    rain = start("Rain", 29.5)
    send(poll+"response", "rain-vote", {"m.relates_to":rain, poll+"response":{"answers":["a"]}}, 29)
    messages(60, 2)

    requests = []
    attempts = []
    refused_multiple = set()
    changing, send_change, rejected = Event(), Event(), Event()
    abandoned, finish_vote = Event(), Event()
    pending, release, refused = Event(), Event(), Event()
    hold = False
    def intercept(url, body):
        if f"/send/{poll}response/" in unquote(url):
            response = json.loads(body)
            root = response["m.relates_to"]["event_id"]
            if len(response[poll+"response"]["answers"]) > 1 and root not in refused_multiple:
                refused_multiple.add(root)
                return 403, {"errcode":"M_FORBIDDEN", "error":"Refused multi-answer vote"}
        if f"/rooms/{room}/send/{poll}response/" in unquote(url):
            attempts.append((url, json.loads(body)))
            if len(attempts) == 1:
                return 403, {"errcode":"M_FORBIDDEN", "error":"Refused first vote"}
            if len(attempts) == 3:
                changing.set()
                assert send_change.wait(45)
                try:
                    api("PUT", path + "send/" + poll + "response/" + url.rsplit("/", 1)[1], json.loads(body), token)
                except HTTPError as error:
                    assert error.code == 403
                    rejected.set()
                    return error.code, json.load(error)
                raise AssertionError("Synapse accepted a vote without permission")
            if len(attempts) == 4:
                abandoned.set()
                assert finish_vote.wait(45)
                return 403, {"errcode":"M_FORBIDDEN", "error":"Refused abandoned vote"}
            return
        if not unquote(url).endswith(f"/rooms/{room}/messages"):
            return
        requests.append(url)
        if hold:
            pending.set()
            assert release.wait(45)
            refused.set()
        elif len(requests) != 3:
            return
        return 403, {"errcode":"M_FORBIDDEN", "error":"Fixture refused this page"}
    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
    cleanup.callback(send_change.set)
    cleanup.callback(finish_vote.set)
    original = app.selected()
    token = app.session()["session"]["access_token"]
    api("POST", path + "join", {}, token)
    # Alice can send a reference but isn't the creator or a moderator here.
    api("PUT", path + "send/" + poll + "end/invalid",
        {text:"Closed", poll+"end":{}, "m.relates_to":rain}, token)
    def buttons():
        return json.loads(app.accessible_controls("--text"))
    def status(label):
        until(label, lambda: label in json.loads(app.accessible_controls("--status")))
    more = "Load more polls"
    empty = "There are no past polls for the past 31 days"
    open_history(app, "Orchard")
    app.button_bounds("Retry")
    status("Could not load polls")
    app.button_bounds("Rain")
    assert buttons().count("Rain") == 1 and "Thaw" not in buttons()
    app.press_button("Rain")
    status("Results will be visible when the poll is ended")
    app.press_button("Pear")
    status("Could not send vote")
    app.button_bounds("Pear")
    app.press_button("Retry vote")
    until("Rain vote synced", lambda: len(attempts) == 2 and "Sending vote…" not in json.loads(app.accessible_controls("--status")))
    assert attempts[0] == attempts[1]
    check_private(app, "Pear", "Apple")
    def ballots():
        history = api("GET", path + "messages?dir=b&limit=20")
        return [e["content"][poll+"response"]["answers"] for e in history["chunk"]
                if e["type"] == poll+"response" and e["sender"] == "@alice:chatrix.test"
                and e["content"].get("m.relates_to") == rain]
    assert ballots() == [["p"]]
    app.focus_button("Apple")
    app.xdo("key", "Return", "Return")
    assert changing.wait(10)
    status("Sending vote…")
    app.button_bounds("Selected: ✓ Apple")
    assert app.accessible_controls("--can-press", "Selected: ✓ Apple").strip() == "false"
    app.press_button("Back to polls")
    app.press_button("Rain")
    status("Sending vote…")
    power = path + "state/m.room.power_levels"
    levels = api("GET", power)
    api("PUT", power, {**levels, "events":{**levels.get("events", {}), poll+"response":50}})
    status("Option 2, Pear, selected")
    assert not {"Submit vote", "Apple", "Retry vote"}.intersection(buttons())
    send_change.set()
    assert rejected.wait(10)
    api("PUT", power, levels)
    check_private(app, "Pear", "Apple")
    assert len(attempts) == 3 and ballots() == [["p"]]
    print("PASS: Retry reused Pear's transaction. Synapse rejected one held Apple replacement after permission loss. Reopening Rain kept Pear, with no stale error or counts.", flush=True)
    assert not any(line.startswith("Final result") for line in buttons())
    opened = Path(app.env["CHATRIX_OPENED_URL"])
    x, y, w, h = app.button_bounds("View poll in timeline")
    app.xdo("mousemove", "--window", app.window, x+w//2, y+h//2, "keydown", "Control_L", "click", 1, "keyup", "Control_L")
    assert until("Rain's start link", lambda: opened.exists() and opened.read_text().strip()) == \
        f"https://matrix.to/#/{room}/{rain['event_id']}"
    opened.unlink()
    app.press_button("Back to polls")
    print("PASS: an ordinary member's end event left Rain active. Alice voted, the tally stayed private and Ctrl-click linked to the question.", flush=True)
    app.press_button("Retry")
    app.button_bounds(more)
    app.button_bounds("Thaw")
    assert buttons().count("Rain") == buttons().count("Thaw") == 1
    app.press_button("Past polls")
    status(empty)
    assert "Frost" not in buttons()
    print("PASS: the third history request failed. Retry kept Rain at 29.5 days and reached Thaw at 30.5 days. The empty Past tab offered Load more polls.", flush=True)

    hold = True
    app.press_button(more)
    assert pending.wait(10)
    status("Loading polls…")
    assert more not in buttons()
    closed = end(thaw, "live-end", 0)
    app.button_bounds("Thaw")
    status("Final result based on 0 votes")
    api("PUT", path + "redact/" + quote(closed, safe="") + "/reopen", {})
    until("Thaw reopened during pagination", lambda: "Thaw" not in buttons())
    release.set()
    app.button_bounds("Retry")
    hold = False
    app.press_button("Active polls")
    assert buttons().count("Rain") == buttons().count("Thaw") == 1
    app.press_button("Past polls")
    before = len(requests)
    app.press_button("Retry")
    status(empty)
    app.button_bounds(more)
    assert len(requests) == before + 1 and "Frost" not in buttons()
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/empty-past-polls.png")
    print("PASS: Thaw ended and reopened during a held request. Both rows survived the failure. Retry loaded one page without matches and kept Load more polls.", flush=True)

    app.press_button("Active polls")
    app.press_button("Rain")
    app.press_button("Apple")
    assert abandoned.wait(10)
    app.press_button("Notifications")
    app.button_bounds("Notification sound")
    app.press_button("Polls")
    app.press_button("Rain")
    status("Sending vote…")
    assert app.accessible_controls("--can-press", "Selected: ✓ Apple").strip() == "false"
    finish_vote.set()
    until("old vote settled", lambda: "Sending vote…" not in buttons())
    check_private(app, "Pear", "Apple")
    assert len(attempts) == 4 and ballots() == [["p"]]
    app.press_button("Back to polls")
    focused(app, until, "Rain")
    print("PASS: switching to Notifications during a vote and reopening Rain neither repeated Apple nor offered a stale retry.", flush=True)

    def hold_page():
        nonlocal hold
        pending.clear()
        release.clear()
        refused.clear()
        hold = True
        # A reopened SDK timeline may serve older pages from local storage.
        for _ in range(8):
            until("cached page or held request", lambda: pending.is_set() or
                  app.accessible_controls("--press-if-present", more).strip() == "pressed", 10)
            if pending.wait(0.25):
                status("Loading polls…")
                return
        raise AssertionError("No history request reached the proxy")

    hold_page()
    app.press_button("Back to General")
    focused(app, until, "Back to settings")
    hold = False
    app.press_button("Polls")
    app.button_bounds("Thaw")
    release.set()
    assert refused.wait(10)
    app.button_bounds(more)
    assert "Retry" not in buttons()
    print("PASS: the abandoned page's error stayed out of a second Polls visit in Orchard.", flush=True)

    hold_page()
    app.press_button("Back to chat")
    app.press_button("Back to room info")
    app.press_button("Polls")
    status("There are no active polls in this room")
    release.set()
    assert refused.wait(10)
    hold = False
    app.press_button("Past polls")
    status("There are no past polls in this room")
    assert not {more, "Retry", "Thaw", "Rain"}.intersection(buttons())
    app.press_button("Back to chat")
    open_history(app, "Orchard")
    app.button_bounds("Thaw")
    api("PUT", path + "redact/" + quote(thaw["event_id"], safe="") + "/remove-question", {})
    until("boundary question removed", lambda: "Thaw" not in buttons())
    app.press_button("Past polls")
    status(empty)
    end(rain, "rain-end", 0)
    app.button_bounds("Rain")
    status("Final result based on 2 votes")
    app.button_bounds(more)
    print("PASS: removing Thaw preserved the 31-day search. Rain's creator ended it and both votes counted.", flush=True)
    for _ in range(8):
        if more not in buttons():
            break
        app.press_button(more)
        until("older page finished", lambda: "Loading polls…" not in json.loads(app.accessible_controls("--status")))
    app.button_bounds("Frost")
    status("Option 2, Pear, winning option, 1 vote")
    assert buttons().count("Frost") == 1 and app.selected() == original
    assert not {more, "Retry"}.intersection(buttons())
    app.press_button("Frost")
    app.press_button("View poll in timeline")
    status("Poll ended: Frost")
    status("Option 2, Pear, winning option, 1 vote")
    assert app.selected() == room
    app.xdo("key", "alt+Left")
    until("Back to the workshop", lambda: app.selected() == original)
    print("PASS: switching to the empty encrypted workshop discarded a delayed error. Paging reached the room start, removed Load more polls and opened Frost's 58-day-old end with one Pear vote.", flush=True)

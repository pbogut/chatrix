"""Exercise poll rendering, voting and disclosure in the two desktop windows."""

import json
import os
from urllib.parse import quote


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
    finish(solstice, "old-end")
    def buttons():
        return json.loads(alice.accessible_controls())
    def results():
        return [s for s in json.loads(alice.accessible_controls("--text"))
                if s.startswith(("Option ", "Final result based on "))]
    def expect_results(*lines):
        try:
            until(f"poll results {lines}", lambda: results() == list(lines))
        except AssertionError:
            print("Visible poll controls:", json.loads(alice.accessible_controls("--text")), flush=True)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/poll-history-failure.png")
            raise
        assert "Submit vote" not in buttons()
        assert alice.selected() == original
    apple = "Option 1, Apple, winning option, 1 vote"
    pear = "Option 2, Pear, 0 votes"
    one = "Final result based on 1 vote"
    zero = "Final result based on 0 votes"
    private = "Results will be visible when the poll is ended"
    def room_history():
        other = alice.see("DM", left=70, right=438)
        alice.xdo("mousemove", "--window", alice.window, int(other["left"])+4, int(other["top"])+4, "click", 3)
        alice.click("settings", left=70, right=438)
        alice.press_button("Poll history")
        alice.button_bounds("Harvest")
        assert results() == []
    room_history()
    alice.press_button("Harvest")
    alice.button_bounds("Pear")
    assert "1 vote cast. Vote to see the results" in json.loads(alice.accessible_controls("--status"))
    assert results() == []
    alice.press_button("Back to polls")
    trellis = start("Trellis", "undisclosed")
    alice.press_button("Trellis")
    alice.press_button("Apple")
    alice.press_button("Submit vote")
    vote_event, = until("vote cast from the other room's settings", lambda: responses(trellis))
    assert vote_event["sender"] == "@alice:chatrix.test"
    assert vote_event["content"][poll_type+"response"]["answers"] == ["a"]
    alice.button_bounds("Selected: ✓ Apple")
    assert private in json.loads(alice.accessible_controls("--status")) and results() == []
    trellis_end = finish(trellis, "hidden-end")
    expect_results(apple, pear, one)
    assert "Apple" not in buttons() and "Poll ended" in json.loads(alice.accessible_controls("--status"))
    alice.press_button("Back to polls")
    alice.button_bounds("Harvest")
    assert "Trellis" not in buttons() and results() == []
    alice.press_button("Past polls")
    alice.button_bounds("Trellis")
    expect_results(apple, one, apple, one)
    alice.press_button("Back to chat")
    assert alice.selected() == original
    alice.see("Sorrel", left=440)
    room_history()
    alice.press_button("Past polls")
    expect_results(apple, one, apple, one)
    alice.press_button("Supper")
    expect_results(apple, pear, one)
    alice.press_button("Back to polls")
    alice.button_bounds("Trellis")
    redact(trellis_end, "reopen-trellis")
    expect_results(apple, one)
    assert "Trellis" not in buttons()
    alice.press_button("Active polls")
    alice.press_button("Trellis")
    alice.button_bounds("Selected: ✓ Apple")
    assert private in json.loads(alice.accessible_controls("--status")) and results() == []
    alice.press_button("Back to polls")
    alice.press_button("Past polls")
    finish(trellis, "trellis-again")
    expect_results(apple, one, apple, one)
    redact(vote_event["event_id"], "remove-response")
    assert responses(trellis) == []
    expect_results(zero, apple, one)
    alice.press_button("Trellis")
    expect_results("Option 1, Apple, 0 votes", pear, zero)
    redact(trellis, "remove-start")
    alice.button_bounds("Supper")
    assert "Show in timeline" not in buttons() and "Trellis" not in buttons()
    expect_results(apple, one)
    print("PASS: Trellis hid Alice's vote until a live end. Reopening kept Apple, redacting the response left zero votes without a winner, and removing the question returned to Past polls.", flush=True)
    assert "Solstice" not in buttons()
    for _ in range(4):
        if "Solstice" in buttons(): break
        alice.press_button("Load earlier polls")
    morning = "Option 1, Morning, winning option, 2 votes"
    two = "Final result based on 2 votes"
    expect_results(apple, one, morning, two)
    ballots = responses(solstice)
    assert len(ballots) == 3
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/past-polls.png")
    alice.press_button("Solstice")
    expect_results(morning, "Option 2, Evening, 0 votes", two)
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
    alice.press_button("Show in timeline")
    alice.see("Solstice", left=440)
    alice.see("Almanac", left=440)
    assert quote(alice.selected(), safe="") == dm
    alice.xdo("key", "alt+Left")
    alice.see("Sorrel", left=440)
    assert alice.selected() == original
    print("PASS: paging found Solstice. Three responses gave two Morning votes. Removing Bob's change restored his Evening vote and both views showed the tie. Back from the DM restored Sorrel.", flush=True)

    def message(txn, content):
        return api(alice, f"rooms/{dm}/send/m.room.message/{txn}", "PUT", {"msgtype":"m.text", **content})["event_id"]
    root = message("tree", {"body":"ElmTree"})
    message("leaf", {"body":"Leaf", "m.relates_to":{"rel_type":"m.thread", "event_id":root,
            "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    bob.see("VoteDraft", left=440)
    bob.press_button("Room info")
    bob.press_button("Polls")
    bob.button_bounds("Harvest")
    assert "Back to General" not in json.loads(bob.accessible_controls())
    bob.press_button("Past polls")
    bob.press_button("Supper")
    bob.button_bounds("Show in timeline")
    assert "Submit vote" not in json.loads(bob.accessible_controls())
    bob.press_button("Back to polls")
    bob.button_bounds("Supper")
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
    alice.press_button("Poppy")
    alice.press_button("Submit vote")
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

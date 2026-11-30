"""Exercise poll rendering, voting and disclosure in the two desktop windows."""

from urllib.parse import quote


def polls(alice, bob, api, until):
    bob.click("DM", left=70, right=438)
    bob.see("DM", left=440)
    dm = quote(bob.selected(), safe="")
    poll_type = "org.matrix.msc3381.poll."
    text_key = "org.matrix.msc1767.text"
    def event(app, kind, txn, content):
        return api(app, f"rooms/{dm}/send/{poll_type}{kind}/{txn}", "PUT", content)["event_id"]
    def start(question, kind):
        return event(alice, "start", question, {text_key:question, poll_type+"start":{
            "question":{text_key:question}, "kind":poll_type + kind, "max_selections":1,
            "answers":[{"id":"a",text_key:"Apple"}, {"id":"p",text_key:"Pear"}],
        }})
    def mine(root):
        history = api(alice, f"rooms/{dm}/messages?dir=b&limit=20")
        return next((e["content"][poll_type+"response"]["answers"] for e in history["chunk"]
                     if e["sender"] == "@bob:chatrix.test" and e["type"] == poll_type+"response"
                     and e["content"]["m.relates_to"]["event_id"] == root), None)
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
    vote(disclosed, "Harvest", "Apple", "a")
    bob.see("voter", left=440)
    vote(disclosed, "Harvest", "Pear", "p")
    bob.click("Poll", left=440)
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
    bob.see("hidden", left=440)
    vote(hidden, "Supper", "Apple", content["answers"][0]["id"])
    bob.see("hidden", left=440)
    question = bob.see("Supper", left=440)
    bob.xdo("mousemove", "--window", bob.window, int(question["left"])+4, int(question["top"])+4, "click", 3)
    bob.click("End", buttons=True)
    bob.see("reveals", buttons=True)
    bob.click("Confirm", buttons=True)
    def ending():
        history = api(alice, f"rooms/{dm}/messages?dir=b&limit=12")["chunk"]
        return next((e["content"] for e in history if e["type"] == poll_type+"end"
                     and e["content"]["m.relates_to"]["event_id"] == hidden), None)
    assert "Apple" in until("peer received the final result", ending)[text_key]
    bob.see("ended", left=440)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("ended", left=440)
    bob.see("Supper", left=440)
    print("PASS: voted and changed the vote in an open poll. Created a hidden poll, voted and ended it. The other account received the winning answer, and the closed poll survived restart.", flush=True)

"""Inspect send timing events from a second Matrix device."""
import json
import os
import subprocess
import time
from urllib.parse import quote
from urllib.request import Request, urlopen


SETTING = "Performance.addSendMessageTimingMetadata"
METRICS = "io.element.performance_metrics"
EVENT = "io.element.performance_metric"


def run(alice, other_user, server, until):
    alice.sign_in()
    alice.enable_device_tools()
    bob = other_user()
    bob.sign_in()
    token = bob.session()["session"]["access_token"]
    encrypted = alice.selected()
    alice.click("DM", left=70, right=438)
    alice.button_bounds("Room info: Workshop DM")
    dm = alice.selected()

    def history(room=dm):
        url = server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/messages?dir=b&limit=50"
        with urlopen(Request(url, headers={"Authorization":"Bearer " + token})) as response:
            return json.load(response)["chunk"]

    def message(body):
        return next((e for e in history() if e["content"].get("body") == body), None)

    def send_and_keep_typing(body, following, left):
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"waiting for draft", env=alice.env, check=True)
        alice.xdo("key", "--delay", 0, "Return", "type", "--delay", 1, following)
        event = until("received " + body, lambda: message(body))
        try:
            alice.xdo("key", "ctrl+a", "ctrl+c")
            draft = until("copied the following draft", lambda:
                          (text := alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
                          and text != "waiting for draft" and text, timeout=6)
            assert draft == following, (body, draft)
            alice.see(following, left=left)
        finally:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/next-" + body + ".png")
        alice.xdo("key", "BackSpace")
        return event

    def inspect(enabled):
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button(SETTING)
        until("read-only timing setting", lambda: "Value: " + json.dumps(enabled) in json.loads(alice.accessible_controls("--status")))
        assert not any(name.startswith("Edit ") for name in json.loads(alice.accessible_controls()))
        alice.press_button("Close")

    def restart(settings):
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"setting_defaults":settings}))
        alice.start()
        alice.button_bounds("Room info: Workshop DM")
        inspect(settings.get(SETTING, False))

    def send(text):
        alice.type_room_draft(text)
        alice.press_button("Send message")
        alice.see(text, left=440)
        return until("received " + text, lambda: message(text))

    def open_action(word, name, toolbar=False):
        row = alice.see(word, left=440)
        alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4)
        if toolbar:
            alice.button_bounds("Options", 440, 1120)
            x, y, w, h = alice.button_bounds(name, 440, 1120)
            assert (w, h) == (28, 28) and y < int(row["top"]), (x, y, w, h, row)
            alice.xdo("mousemove", "--window", alice.window, x + 14, y + 14)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/tools-" + name + ".png")
            assert alice.button_bounds(name, 440, 1120) == [x, y, w, h]
            alice.xdo("click", 1)
        else:
            alice.xdo("click", 3)
            alice.press_button(name)
        warning = "Messages in this room are not end-to-end encrypted"
        until(name + " and room warnings", lambda: json.loads(alice.accessible_controls("--text")).count(warning) == 2)

    inspect(False)
    alice.type_room_draft("Basil")
    assert METRICS not in send_and_keep_typing("Basil", "Thyme", 440)["content"]
    alice.type_room_draft("Sage")
    send_and_keep_typing("Sage", "Sage", 440)
    assert sum(e["content"].get("body") == "Sage" for e in history()) == 1
    print("PASS: after sending Sage, Alice could type Sage again. Bob received one copy.", flush=True)
    assert not any(e["type"] == EVENT for e in history())
    restart({SETTING:True})
    started = time.time_ns() // 1_000_000
    root = send("Marigold")
    open_action("Marigold", "Reply", toolbar=True)
    alice.xdo("type", "Meadow")
    alice.press_button("Confirm Reply")
    reply = until("reply delivered", lambda: message("Meadow"))
    alice.type_room_draft("Orchid")
    open_action("Marigold", "Reply in thread", toolbar=True)
    alice.see("Marigold", left=800)
    alice.xdo("type", "Willow")
    alice.see("Willow", left=800)
    alice.see("Orchid", left=440, right=800)
    thread = send_and_keep_typing("Willow", "Birch", 800)
    print("PASS: typing immediately after Enter left only Thyme in the room and Birch in the thread. Bob received Basil and Willow.", flush=True)
    assert reply["content"]["m.relates_to"]["m.in_reply_to"]["event_id"] == root["event_id"]
    assert thread["content"]["m.relates_to"]["event_id"] == root["event_id"]
    assert thread["content"]["m.relates_to"]["rel_type"] == "m.thread"
    print("PASS: the 28 px Reply and Reply in thread controls both targeted Marigold. The room draft kept Orchid.", flush=True)
    document = alice.data.parent / "orchid.txt"
    document.write_text("Test upload")
    alice.press_button("Close")
    alice.type_message("", left=440)
    subprocess.run(["xclip", "-selection", "clipboard", "-t", "text/uri-list", "-i"],
                   input=(document.as_uri() + "\r\n").encode(), env=alice.env, check=True)
    alice.xdo("key", "ctrl+v")
    alice.button_bounds("Remove attachment")
    alice.press_button("Send message")
    upload = until("captioned file delivery", lambda: message("Orchid"))
    assert upload["content"]["msgtype"] == "m.file"

    def metrics():
        return [e["content"][METRICS] for e in history() if e["type"] == EVENT]
    until("response events", lambda: len(metrics()) >= 4)
    responses = metrics()
    assert len(responses) == 4, responses
    for event in [root, reply, thread, upload]:
        begin = event["content"][METRICS]["sendStartTs"]
        response, = [r for r in responses if r["forEventId"] == event["event_id"]]
        assert response["kind"] == "send_time" and started <= begin <= response["responseTs"] <= time.time_ns() // 1_000_000
    print("PASS: timing defaulted off. With the read-only deployment flag on, Bob saw matching start and response timestamps for a message, reply, thread and captioned upload.", flush=True)

    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.button_bounds("Room info: Encrypted workshop")
    ids = {e["event_id"] for e in history(encrypted)}
    alice.type_room_draft("Magnolia")
    alice.press_button("Send message")
    bob.see("Magnolia", left=440)
    def sent_encrypted():
        return [e for e in history(encrypted) if e["event_id"] not in ids and e["sender"] == "@alice:chatrix.test"]
    until("encrypted message and timing response", lambda: len(sent_encrypted()) >= 2)
    assert all(e["type"] == "m.room.encrypted" and METRICS not in e["content"] for e in sent_encrypted())
    alice.click("DM", left=70, right=438)
    alice.button_bounds("Room info: Workshop DM")
    restart({})
    poppy = send("Poppy")
    assert METRICS not in poppy["content"]
    assert responses == metrics()
    print("PASS: Bob read the encrypted message. Both events were encrypted on the server. Removing the flag stopped timing and restart did not replay prior responses.", flush=True)

    layout = alice.config / "layout.json"
    tree = json.loads(layout.read_text())
    view = next(node for node in tree["children"] if node["id"] == "room-view")
    view["children"] = [node for node in view["children"] if node["id"] != "members"]
    layout.write_text(json.dumps(tree))
    until("personal layout without Threads", lambda: "Room info" not in json.loads(alice.accessible_controls()))
    open_action("Poppy", "Reply in thread")
    alice.button_bounds("Confirm Thread")
    alice.xdo("type", "Petal")
    alice.press_button("Confirm Thread")
    event = until("thread reply without a room panel", lambda: message("Petal"))
    assert event["content"]["m.relates_to"]["event_id"] == poppy["event_id"]
    assert event["content"]["m.relates_to"]["rel_type"] == "m.thread"
    print("PASS: removing the room panel kept Reply in thread available. The inline editor sent Petal under Poppy.", flush=True)

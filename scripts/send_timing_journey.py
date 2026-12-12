"""Inspect send timing events from a second Matrix device."""
import json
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

    def action(word, name, text):
        row = alice.see(word, left=440)
        alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        alice.press_button(name)
        x, y, _, h = alice.button_bounds("Confirm " + name)
        alice.see("unencrypted", left=440)
        warning = "Messages in this room are not end-to-end encrypted"
        until(name + " and room warnings", lambda: json.loads(alice.accessible_controls("--text")).count(warning) == 2)
        alice.xdo("mousemove", "--window", alice.window, x - 12, y + h // 2, "click", 1, "type", text)
        assert json.loads(alice.accessible_controls("--text")).count(warning) == 2
        alice.press_button("Confirm " + name)
        return until(name + " delivered", lambda: message(text))

    inspect(False)
    assert METRICS not in send("Basil")["content"]
    assert not any(e["type"] == EVENT for e in history())
    restart({SETTING:True})
    started = time.time_ns() // 1_000_000
    root = send("Marigold")
    reply = action("Marigold", "Reply", "Meadow")
    thread = action("Marigold", "Thread", "Willow")
    assert reply["content"]["m.relates_to"]["m.in_reply_to"]["event_id"] == root["event_id"]
    assert thread["content"]["m.relates_to"]["event_id"] == root["event_id"]
    assert thread["content"]["m.relates_to"]["rel_type"] == "m.thread"
    document = alice.data.parent / "orchid.txt"
    document.write_text("Test upload")
    alice.type_room_draft("Orchid")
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

    alice.press_button("All")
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
    assert METRICS not in send("Poppy")["content"]
    assert responses == metrics()
    print("PASS: Bob read the encrypted message. Both events were encrypted on the server. Removing the flag stopped timing and restart did not replay prior responses.", flush=True)

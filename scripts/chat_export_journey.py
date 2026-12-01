import json
import os
import subprocess
from zipfile import ZipFile
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, until, directory, server):
    room = alice.selected()
    bob.send("Persimmon")
    alice.see("Persimmon", left=440)
    alice.send("Tamarind")
    bob.see("Tamarind", left=440)
    alice.type_message("DraftFern")
    alice.press_button("Room info: Encrypted workshop")
    alice.press_button("Export chat")
    alice.press_button("JSON")
    alice.press_button("Save chat export")
    alice.pick_file(None, save=True)
    alice.see("cancelled")
    destination = directory / "transcript.json"
    alice.press_button("Save chat export")
    alice.pick_file(destination, save=True)
    until("complete chat export", destination.exists)
    data = json.loads(destination.read_text())
    assert data["room_id"] == room and data["room_name"] == "Encrypted workshop"
    assert data["room_creator"] == data["exported_by"] == "alice", data
    messages = [event for event in data["messages"] if event["type"] == "m.room.message"]
    assert [(e["sender"], e["content"]["body"]) for e in messages[-2:]] == [
        ("@bob:chatrix.test", "Persimmon"), ("@alice:chatrix.test", "Tamarind")]
    for event in messages[-2:]:
        path = "/rooms/" + quote(room, safe="") + "/event/" + quote(event["event_id"], safe="")
        request = Request(server + "/_matrix/client/v3" + path,
                          headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"]})
        with urlopen(request) as response:
            assert json.load(response)["type"] == "m.room.encrypted"
    assert "DraftFern" not in destination.read_text()
    alice.press_button("Close")
    alice.see("DraftFern", left=440)
    until("returned to room info", lambda: "Share room" in json.loads(alice.accessible_controls()))
    print("PASS: cancelled the native chooser, then exported the encrypted room. The JSON contained decrypted messages in order, the room name, and event IDs matching Synapse's ciphertext. The unsent draft stayed in Chatrix.", flush=True)

    bob.send("/html <b>Orchard</b>")
    alice.see("Orchard", left=440)
    bob.send("/plain The <grove> & the sky")
    alice.see("sky", left=440)
    alice.press_button("Export chat")
    for extension in ("html", "txt"):
        if extension == "txt":
            alice.press_button("Plain text")
        alice.press_button("Save chat export")
        destination = directory / ("transcript." + extension)
        alice.pick_file(destination, save=True)
        until("saved " + extension, destination.exists)
        text = destination.read_text()
        if extension == "html":
            assert "<b>Orchard</b>" in text and "The &lt;grove&gt; &amp; the sky" in text
            assert "<title>Encrypted workshop</title>" in text
        else:
            assert "bob: The <grove> & the sky" in text
        assert text.index("Persimmon") < text.index("Tamarind") < text.index("Orchard")
        assert "DraftFern" not in text
    alice.press_button("Close")
    alice.see("DraftFern", left=440)
    print("PASS: the default HTML file retained bold text and escaped literal markup. The plain-text file kept the literal characters, sender and message order.", flush=True)

    sample = directory / "Orchard.txt"
    large = directory / "Hillside.bin"
    sample.write_text("Pears and plums.\n")
    large.write_bytes(bytes(1024 * 1024 + 1))
    for path, caption in [(sample, "Pearwood"), (large, "Hillside")]:
        bob.xdo("key", "ctrl+shift+u")
        bob.pick_file(path)
        bob.see(path.name, left=440)
        bob.send(caption)
        alice.see(caption, left=440)
    alice.press_button("Export chat")
    alice.press_button("JSON")
    alice.press_button("Include attachments: off")
    alice.click("8", left=10, right=175)
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "1")
    alice.press_button("Save chat export")
    archive = directory / "workshop.zip"
    alice.pick_file(archive, save=True)
    until("complete attachment archive", archive.exists)
    with ZipFile(archive) as zipped:
        data = json.loads(zipped.read("export.json"))
        events = {e["content"].get("body"): e["event_id"] for e in data["messages"]}
        included = data["attachments"][events["Pearwood"]]
        assert zipped.read(included) == sample.read_bytes()
        assert events["Hillside"] not in data["attachments"]
        assert "DraftFern" not in repr(data)
    alice.see("Exported")
    alice.press_button("Close")
    alice.see("DraftFern", left=440)
    print("PASS: the archive contained Bob's decrypted file byte-for-byte. The transcript kept the oversized file's caption without bundling its bytes.", flush=True)

    alice.press_button("Jump to room")
    until("open room picker", lambda: "Close room switcher" in json.loads(alice.accessible_controls()))
    alice.xdo("type", "Outside space")
    alice.xdo("key", "Return")
    alice.see("Newest", left=440)
    if "Export chat" not in json.loads(alice.accessible_controls()):
        alice.press_button("Room info: Outside space")
    alice.press_button("Export chat")
    alice.press_button("JSON")
    alice.press_button("From the beginning")
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    cancelled = directory / "cancelled.json"
    try:
        alice.press_button("Save chat export")
        alice.pick_file(cancelled, save=True)
        alice.see("Loading")
        alice.press_button("Cancel export")
        alice.press_button("Continue export")
        alice.press_button("Cancel export")
        alice.press_button("Stop export")
        alice.see("cancelled")
        assert not cancelled.exists()
    finally:
        subprocess.run(["docker", "unpause", container], check=True)

    alice.press_button("Last number of messages")
    def set_count(before, value):
        alice.click(before, left=10, right=175)
        alice.xdo("key", "ctrl+a")
        alice.xdo("type", value)
    set_count("100", "0")
    alice.press_button("Save chat export")
    alice.see("between")
    set_count("0", "3")
    def save(name):
        path = directory / name
        alice.press_button("Save chat export")
        alice.pick_file(path, save=True)
        until("saved " + name, path.exists)
        return [e["content"].get("body") for e in json.loads(path.read_text())["messages"]]
    assert save("last-three.json") == ["Archive entry 62", "Archive entry 63", "Newest"]
    alice.press_button("From the beginning")
    bodies = save("whole-room.json")
    assert bodies.count("Beginning") == bodies.count("Newest") == 1
    assert bodies[bodies.index("Beginning"):bodies.index("Newest") + 1] == [
        "Beginning", *(f"Archive entry {i}" for i in range(1, 64)), "Newest"]
    print("PASS: stopping a history export with Synapse paused wrote no file. After reconnect, the last-three export had exactly three messages and the full export contained all 65 seeded messages in order.", flush=True)

    alice.press_button("Close")
    room_url = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="")
    def put(suffix, content):
        req = Request(room_url + suffix, method="PUT", data=json.dumps(content).encode(), headers={
            "Authorization": "Bearer " + alice.session()["session"]["access_token"],
            "Content-Type": "application/json"})
        with urlopen(req) as response:
            return json.load(response)["event_id"]
    def message(body):
        return {"msgtype":"m.text", "body":body}
    edited = put("/send/m.room.message/first", message("Blueberry"))
    removed = put("/send/m.room.message/second", message("Blackberry"))
    put("/send/m.room.message/edit", dict(message("* Gooseberry"), **{
        "m.new_content":message("Gooseberry"), "m.relates_to":{"rel_type":"m.replace", "event_id":edited}}))
    put("/redact/" + quote(removed, safe="") + "/redact", {})
    alice.see("Gooseberry", left=440)
    alice.press_button("Export chat")
    alice.press_button("JSON")
    save("edited.json")
    edited_export = (directory / "edited.json").read_text()
    events = {e["event_id"]: e for e in json.loads(edited_export)["messages"]}
    assert events[edited]["content"]["body"] == "Gooseberry"
    assert events[removed]["content"] == {}
    assert all(word not in edited_export for word in ("Blueberry", "Blackberry", "Persimmon", "Pearwood"))
    print("PASS: the transcript used the original event ID with its edited body, removed the redacted content and excluded messages from the encrypted workshop.", flush=True)

    config = alice.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment["force_chat_export_parameters"] = {
        "range":"LastNMessages", "numberOfMessages":2, "format":"PlainText", "includeAttachments":False}
    config.write_text(json.dumps(deployment))
    alice.press_button("Close")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Gooseberry", left=440)
    if "Export chat" not in json.loads(alice.accessible_controls()):
        alice.press_button("Room info: Outside space")
    put("/send/m.room.message/third", message("Lime"))
    put("/send/m.room.message/fourth", message("Kumquat"))
    alice.see("Kumquat", left=440)
    alice.press_button("Export chat")
    controls = json.loads(alice.accessible_controls())
    assert all(name not in controls for name in ("JSON", "Current timeline", "Include attachments: off"))
    alice.press_button("Save chat export")
    path = directory / "managed.txt"
    alice.pick_file(path, save=True)
    until("saved configured transcript", path.exists)
    lines = path.read_text().splitlines()
    assert len(lines) == 2 and lines[0].endswith(": Lime") and lines[1].endswith(": Kumquat"), lines
    print("PASS: after restart, deployment-forced plain text, last two messages and attachments off were read-only and determined the saved file.", flush=True)

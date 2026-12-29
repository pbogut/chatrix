import json
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen
from room_loading_journey import matrix_proxy
from session_record_journey import account_data


def run(alice, bob, until, server):
    pending, release = Event(), Event()
    held = None
    def intercept(path, body):
        if held and unquote(path).endswith("/event/" + held):
            pending.set()
            assert release.wait(45)
    proxy = alice.cleanup.enter_context(ExitStack())
    alice.login(server=matrix_proxy(server, proxy, intercept))
    alice.cleanup.callback(release.set)
    bob.login()

    def menu(app, text, action=None, left=440):
        if text == "Changed the room topic":
            def topic_change():
                words = [w for w in app.words() if int(w["left"]) >= 440]
                return next((w for w in reversed(words) if w["text"].lower() == "topic"
                             and any(t["text"].lower() == "changed" and abs(int(t["top"]) - int(w["top"])) < 5
                                     for t in words)), None)
            bounds = until("topic change in timeline", topic_change)
        else:
            bounds = app.see(text, left=left)
        app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
        if action:
            app.press_button(action)
        else:
            until("message menu open", lambda: "View source" in json.loads(app.accessible_controls()))

    def copy(label):
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"waiting for copy", env=alice.env, check=True)
        alice.press_button("Copy " + label)
        return until("copied " + label, lambda:
                     (text := alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
                     and text != "waiting for copy" and text)

    def read_encrypted(text):
        menu(alice, text, "View source")
        alice.see("source")
        event = copy("event ID")
        clear = json.loads(copy("decrypted event source"))
        assert "Edit source" not in json.loads(alice.accessible_controls())
        alice.press_button("Show original event source")
        original = json.loads(copy("original event source"))
        assert original["type"] == "m.room.encrypted" and original["event_id"] == event
        assert clear["type"] == "m.room.message" and clear["event_id"] == event
        assert copy("room ID") == alice.selected()
        path = "/rooms/" + quote(alice.selected(), safe="") + "/event/" + quote(event, safe="")
        request = Request(server + "/_matrix/client/v3" + path,
                          headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"]})
        with urlopen(request) as response:
            assert original["content"] == json.load(response)["content"]
        alice.press_button("Close")
        alice.see("DraftWillow", left=440)
        return event, clear["content"]

    bob.send("Nectarine")
    alice.type_message("DraftWillow")
    first, content = read_encrypted("Nectarine")
    assert content["body"] == "Nectarine"
    menu(bob, "Nectarine", "Edit")
    # The action editor is on the same row as its confirmation button.
    left, top, _, height = until("message edit field", lambda: json.loads(
        bob.accessible_controls("--bounds", "Confirm Edit").strip() or "null"))
    bob.xdo("mousemove", "--window", bob.window, left - 12, top + height // 2, "click", 1,
            "key", "ctrl+a", "type", "Clementine")
    bob.press_button("Confirm Edit")
    middle, edit = read_encrypted("Clementine")
    assert middle != first and edit["m.relates_to"] == {"rel_type":"m.replace", "event_id":first}
    assert edit["m.new_content"]["body"] == "Clementine"
    print("PASS: View source showed decrypted JSON and Synapse's ciphertext for the same event. After Bob's edit it showed the replacement ID, replacement content and relation to the original.", flush=True)

    def content_field(app):
        app.click("content", dy=38)
        app.xdo("key", "ctrl+a")

    def escape_after_edit():
        until("Close focused after editing", lambda: "Close" in json.loads(bob.accessible_controls("--focused")))
        bob.xdo("key", "Escape")
        until("left source viewer", lambda: "Copy event ID" not in json.loads(bob.accessible_controls()))

    menu(bob, "Clementine", "View source")
    bob.press_button("Edit source")
    content_field(bob)
    bob.xdo("key", "ctrl+c")
    replacement = json.loads(until("selected replacement JSON", lambda:
        bob.run("xclip", "-selection", "clipboard", "-o", check=False).stdout))
    assert replacement["m.new_content"]["body"] == "Clementine" and replacement["m.relates_to"]["event_id"] == first
    bob.xdo("type", "{")
    bob.press_button("Send event")
    bob.see("Invalid")
    bob.press_button("Back to source")
    escape_after_edit()
    alice.see("Clementine", left=440)
    menu(bob, "Clementine", "View source")
    bob.press_button("Edit source")
    content_field(bob)
    replacement["body"] = " * Mandarin"
    replacement["m.new_content"].update(body="Mandarin", format="org.matrix.custom.html", formatted_body="<b>Mandarin</b>")
    bob.xdo("type", json.dumps(replacement))
    bob.press_button("Send event")
    escape_after_edit()
    second, edit = read_encrypted("Mandarin")
    assert edit["m.new_content"]["formatted_body"] == "<b>Mandarin</b>" and edit["m.relates_to"]["event_id"] == first
    print("PASS: the sender's source editor rejected invalid JSON. Its replacement targeted the original event, and the peer decrypted the new formatted content. The peer had no Edit source action.", flush=True)

    def open_edits():
        x, y, w, h = alice.edit_marker(440, 800)
        alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
        alice.button_bounds("Close message edits")
        alice.see("Original", left=740, right=930)

    open_edits()
    assert not any(label.startswith("View source") for label in json.loads(alice.accessible_controls()))
    session = alice.session()["session"]
    settings = account_data(server, session, "im.vector.web.settings")
    def history_without_source():
        keys = json.loads(alice.accessible_controls())
        return (any(key.startswith("Remove edit at ") for key in keys)
                and not any(key.startswith("View source") for key in keys))
    def developer(enabled):
        account_data(server, session, "im.vector.web.settings", {**settings, "developerMode":True} if enabled else settings)
        if enabled:
            alice.button_bounds("View source of edit 2")
        else:
            until("history reloaded without source actions", history_without_source)
    developer(True)
    held = middle
    alice.focus_button("View source of edit 2")
    alice.xdo("key", "Return")
    assert pending.wait(10)
    alice.xdo("key", "Tab")
    until("tabbed to original while waiting", lambda:
          "View source of original message" in json.loads(alice.accessible_controls("--focused")))
    release.set()
    assert copy("event ID") == middle
    alice.press_button("Close")
    until("returned to requested edit after Tab", lambda:
          "View source of edit 2" in json.loads(alice.accessible_controls("--focused")))
    print("PASS: Close returned to Clementine after Tab moved focus during its source request.", flush=True)
    pending.clear()
    release.clear()
    alice.press_button("View source of edit 2")
    assert pending.wait(10)
    developer(False)
    developer(True)
    release.set()
    alice.see("Original", left=740, right=930)
    alice.press_button("View source of edit 1")
    assert copy("event ID") == second
    developer(False)
    alice.button_bounds("Close message edits")
    print("PASS: disabling developer mode discarded a pending Clementine request even after re-enabling it. Disabling it again closed Mandarin's source and kept history open.", flush=True)
    alice.xdo("key", "Escape")
    alice.enable_device_tools()
    open_edits()
    for label, expected, body in (("View source of edit 2", middle, "Clementine"),
                                  ("View source of original message", first, "Nectarine"),
                                  ("View source of edit 1", second, "Mandarin")):
        alice.focus_button(label)
        alice.xdo("key", "Return")
        assert copy("event ID") == expected
        clear = json.loads(copy("decrypted event source"))
        assert clear["event_id"] == expected
        assert clear["content"].get("m.new_content", clear["content"])["body"] == body
        assert "Edit source" not in json.loads(alice.accessible_controls())
        alice.press_button("Show original event source")
        wire = json.loads(copy("original event source"))
        assert wire["event_id"] == expected and wire["type"] == "m.room.encrypted"
        alice.press_button("Close")
        until("returned to " + label, lambda: label in json.loads(alice.accessible_controls("--focused")))
    x, y, w, h = alice.button_bounds("View source of edit 2")
    alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
    assert copy("event ID") == middle
    url = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/redact/" + quote(middle, safe="")
    with urlopen(Request(url + "/middle", method="PUT", data=b"{}", headers={
            "Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"})):
        pass
    alice.button_bounds("View source of original message")
    assert "View source of edit 2" not in json.loads(alice.accessible_controls())
    alice.press_button("View source of edit 1")
    assert copy("event ID") == second
    alice.press_button("Close")
    alice.button_bounds("Close message edits")
    print("PASS: redacting Clementine closed its source and left only Mandarin and the original in history.", flush=True)
    alice.xdo("key", "Escape")
    alice.see("DraftWillow", left=440)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Use account developer mode")
    alice.button_bounds("Developer mode on this device: off")
    alice.press_button("Back to chat")
    print("PASS: device developer mode exposed read-only source for Nectarine, Clementine and Mandarin. Each clear event matched its encrypted ID. Close restored the selected version.", flush=True)

    topic_url = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/state/m.room.topic"
    auth = {"Authorization":"Bearer " + alice.session()["session"]["access_token"], "Content-Type":"application/json"}
    with urlopen(Request(topic_url, data=b'{"topic":"Orchards"}', method="PUT", headers=auth)) as response:
        topic_id = json.load(response)["event_id"]
    menu(bob, "Changed the room topic", "View source")
    assert "Edit source" not in json.loads(bob.accessible_controls())
    bob.press_button("Close")
    menu(alice, "Changed the room topic", "View source")
    assert copy("event ID") == topic_id
    alice.press_button("Edit source")
    content_field(alice)
    alice.xdo("type", '{"topic":"Glasshouses"}')
    alice.press_button("Send event")
    alice.see("sent")
    alice.press_button("Close")
    with urlopen(Request(topic_url, headers=auth)) as response:
        assert json.load(response)["topic"] == "Glasshouses"
    print("PASS: the owner changed a room topic in the state source editor. The member could read its source but had no edit control.", flush=True)

    alice.click("DM", left=70, right=438)
    until("opened Workshop DM", lambda: "Room info: Workshop DM" in json.loads(alice.accessible_controls()))

    def developer_settings():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Preferences")

    def send(txn, text, relation=None, **fields):
        body = {"msgtype":"m.text", "body":text, **fields}
        if relation:
            body["m.relates_to"] = relation
        url = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/send/m.room.message/" + txn
        request = Request(url, method="PUT", data=json.dumps(body).encode(),
                          headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"],
                                   "Content-Type":"application/json"})
        with urlopen(request) as response:
            return json.load(response)["event_id"]

    source = "https://bridge.example.test/channel/orchard/16"
    opened = Path(alice.env["CHATRIX_OPENED_URL"])
    root = send("original", "Huckleberry", external_url=source)
    menu(alice, "Huckleberry", "View source")
    plain = json.loads(copy("original event source"))
    assert plain["type"] == "m.room.message" and plain["content"]["body"] == "Huckleberry", plain
    assert plain["event_id"] == copy("event ID") == root
    assert not any("decrypted" in label for label in json.loads(alice.accessible_controls()))
    alice.press_button("Close")
    alice.see("Huckleberry", left=440)
    print("PASS: In an unencrypted DM, the original source opened directly and had no decryption controls.", flush=True)
    menu(alice, "Huckleberry", "Source URL")
    until("bridge source opened", lambda: opened.exists() and opened.read_text().strip() == source)
    relation = {"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}
    bridged = send("bridged", "Mountainberry", relation, external_url=source + "/reply")
    alice.press_button("Room info")
    alice.click("Threads", left=800)
    alice.press_button("Open thread: Huckleberry")
    alice.button_bounds("Thread options")
    menu(alice, "Mountainberry", "Source URL", left=800)
    until("thread reply source opened", lambda: opened.read_text().strip() == source + "/reply")
    alice.type_message("BerryDraft", left=800)
    alice.type_message("DraftFern", left=440, right=800)
    # Fill more than a viewport without exceeding a single sync batch.
    for i in range(7):
        send(f"twig-{i}", "\n".join(f"Twig {i}.{j}" for j in range(6)), relation)
    send("last-reply", "Blackthorn", relation)
    alice.see("Blackthorn", left=800)
    alice.focus_button("Thread options")
    alice.xdo("key", "ctrl+Home")
    top = int(alice.see("Mountainberry", left=800)["top"])
    room_top = int(alice.see("Huckleberry", left=440, right=800)["top"])
    menu(alice, "Mountainberry", "View source", left=800)
    assert copy("event ID") == bridged and copy("thread root ID") == root
    alice.click("View", right=200)  # Move focus from Close to the viewer background.
    alice.xdo("key", "Escape")
    assert abs(int(alice.see("Mountainberry", left=800)["top"]) - top) <= 2
    assert abs(int(alice.see("Huckleberry", left=440, right=800)["top"]) - room_top) <= 2
    alice.see("BerryDraft", left=800)
    alice.see("DraftFern", left=440, right=800)
    assert not any(w["text"] == "Blackthorn" for w in alice.words(region=(800, 1120)))
    alice.xdo("key", "ctrl+End")
    alice.see("Blackthorn", left=800)
    print(f"PASS: Escape kept Mountainberry at y={top}, Huckleberry at y={room_top} and both drafts. Ctrl+End reached Blackthorn in the thread.", flush=True)
    alice.press_button("Close")
    edit_content = {"msgtype":"m.text", "body":"Winterberry", "external_url":"file:///not-a-web-page"}
    send("changed-bridge", "* Winterberry", {"rel_type":"m.replace", "event_id":root}, **{"m.new_content":edit_content})
    menu(alice, "Winterberry")
    assert "Source URL" not in json.loads(alice.accessible_controls())
    alice.press_button("Close")
    print("PASS: the room and thread menus opened their own bridge source pages. Replacing the root's URL with a file URI removed its action.", flush=True)
    for i in range(35):
        send(str(i), f"Leaf {i}")
    send("reply", "Cloudberry", {"m.in_reply_to":{"event_id":root}})
    menu(alice, "Cloudberry")
    assert "View related event" not in json.loads(alice.accessible_controls())
    alice.press_button("Close")
    developer_settings()
    alice.press_button("Developer mode: off")
    until("synced developer mode", lambda: account_data(server, session, "im.vector.web.settings").get("developerMode") is True)
    alice.press_button("Back to chat")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    menu(alice, "Cloudberry", "View related event")
    alice.see("Winterberry", left=440)
    alice.see("DraftFern", left=440)
    menu(alice, "Winterberry")
    assert "View related event" not in json.loads(alice.accessible_controls())
    alice.press_button("Close")
    developer_settings()
    alice.press_button("Restore default developer mode")
    until("removed developer mode override", lambda: "developerMode" not in account_data(server, session, "im.vector.web.settings"))
    print("PASS: the reply's related-event action appeared after enabling developer mode and restarting. It revealed Winterberry 35 messages earlier and kept the draft. The root had no related-event action; reset removed the account override.", flush=True)

    alice.press_button("Back to chat")
    alice.press_button("Jump to room")
    until("room picker", lambda: "Close room switcher" in json.loads(alice.accessible_controls()))
    alice.xdo("type", "Encrypted workshop")
    alice.xdo("key", "Return")
    alice.see("Mandarin", left=440)
    room_url = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="")
    headers = {"Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"}
    with urlopen(Request(room_url + "/event/" + quote(first, safe=""), headers=headers)) as response:
        encrypted = json.load(response)["content"]
    # Model a sender whose outbound Megolm session was never shared with this device.
    import base64
    encrypted["session_id"] = base64.b64encode(os.urandom(32)).decode().rstrip("=")
    with urlopen(Request(room_url + "/send/m.room.encrypted/no-key", data=json.dumps(encrypted).encode(),
                         headers=headers, method="PUT")) as response:
        missing = json.load(response)["event_id"]
    menu(alice, "decryption", "View source")
    alice.see("unavailable")
    alice.press_button("Show original event source")
    assert copy("event ID") == missing
    assert json.loads(copy("original event source"))["content"] == encrypted
    assert "Copy decrypted event source" not in json.loads(alice.accessible_controls())
    alice.press_button("Close")
    print("PASS: for a message with no decryption key the source viewer showed the ciphertext and identified the unavailable decrypted source.", flush=True)

    proxy.close()
    # The offline banner moves the timeline when the last long poll finishes.
    until("Alice offline", lambda: "Offline" in json.loads(alice.accessible_controls("--status")), timeout=50)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/offline-source.png")
    menu(alice, "Mandarin", "View source")
    cached = json.loads(copy("cached event source"))
    assert cached["event_id"] == second and cached["content"]["m.new_content"]["body"] == "Mandarin", (first, second, cached)
    controls = json.loads(alice.accessible_controls())
    assert all("original event source" not in key for key in controls)
    alice.press_button("Close")
    alice.see("DraftWillow", left=440)
    print("PASS: while offline, View source labelled the edited message as cached and kept the draft.", flush=True)

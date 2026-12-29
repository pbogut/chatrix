import hashlib
import json
import os
import re
import select
import subprocess
from datetime import datetime, timezone
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen


def check_index(alice, bob, until):
    def storage(app):
        return app.data / app.session()["store"]

    def open_privacy():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Security & Privacy")

    def stat(name):
        words = " ".join(w["text"] for w in alice.words())
        match = re.search(r"\b" + name + r"\s*:?\s*(\d+)", words, re.IGNORECASE)
        if match:
            return int(match[1])

    def open_room(name):
        alice.press_button("Jump to room")
        until("open room picker", lambda: "Close room switcher" in json.loads(alice.accessible_controls()))
        alice.xdo("type", name)
        alice.xdo("key", "Return")

    def welcome_notices():
        return [s for s in json.loads(alice.accessible_controls()) if s.startswith("Show context in Workshop DM: ")]

    def welcome_mention(source, initially_hidden=False):
        alice.xdo("key", "ctrl+a", "type", "Welcome")
        alice.xdo("key", "Return")
        label = until(source + " Welcome result", lambda: next((s for s in json.loads(alice.accessible_controls())
                      if s.startswith("Show message from ") and s.endswith(" in Workshop DM: Welcome @alice:chatrix.test")), None))
        if initially_hidden:
            assert not welcome_notices(), welcome_notices()
            account_data(server, session, event, saved, room=dm)
            until("reset restored both neighbours without resubmitting", lambda: len(welcome_notices()) == 2)
        notices = welcome_notices()
        assert any(s.endswith(" joined the room") for s in notices), notices
        assert any(s.endswith(" · Changed their display name") for s in notices), notices
        assert all("Juniper" not in s for s in notices), notices
        _, y, _, h = alice.button_bounds(label)
        until(source + " mention background and literal mark", lambda:
              alice.color_area((37, 39, 31), f"48x26+510+{y+h-26}") > 1200 and
              alice.color_area((18, 154, 120), f"74x26+562+{y+h-26}") > 400)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/{source}-mention.png")
        print(f"PASS: {source} search kept the join, mention background and name change around Welcome in Workshop DM.", flush=True)

    alice.button_bounds("View member profile: Juniper", 800, 1120)
    bob.login()
    bob.send("Ultramarine Foxglove")
    alice.see("Foxglove", left=440)
    open_room("Outside space")
    alice.see("Newest", left=440)
    alice.type_message("LavenderDraft")
    alice.enable_device_tools()
    def locked_interval():
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button("crawlerSleepTime")
        alice.button_bounds("Back to settings list")
        assert not any(name.startswith("Edit ") for name in json.loads(alice.accessible_controls()))
        alice.see("Privacy")
        alice.press_button("Close")
    locked_interval()
    def api(app, path, method, content):
        auth = "Bearer " + app.session()["session"]["access_token"]
        request = Request(os.environ["CHATRIX_TEST_SERVER"] + "/_matrix/client/v3/" + path,
                          method=method, data=json.dumps(content).encode(),
                          headers={"Authorization": auth, "Content-Type": "application/json"})
        with urlopen(request) as response:
            return json.load(response)

    outside = "rooms/" + quote(alice.selected(), safe="")
    api(alice, outside + "/state/m.room.topic/", "PUT", {"topic":"Old garden"})
    api(alice, outside + "/send/m.room.message/myrtle", "PUT", {"msgtype":"m.text", "body":"Myrtle"})
    api(alice, outside + "/state/m.room.history_visibility/", "PUT", {"history_visibility":"invited"})
    alice.see("Myrtle", left=440)
    api(alice, outside + "/invite", "POST", {"user_id":bob.session()["session"]["user_id"]})
    api(alice, outside + "/send/m.room.message/mallow", "PUT", {"msgtype":"m.text", "body":"Mallow"})
    api(alice, outside + "/ban", "POST", {"user_id":"@briar:chatrix.test", "reason":"Thorny"})
    alice.button_bounds("Reveal banned user")

    def room_changes(source):
        alice.xdo("key", "ctrl+a", "type", "Myrtle")
        if source != "room":
            alice.xdo("key", "Return")
        prefix = "Show context:" if source == "room" else "Show context in Outside space:"
        def result_y(start, end):
            label = until(source + " " + end, lambda: next((s for s in json.loads(alice.accessible_controls())
                          if s.startswith(start) and s.endswith(end)), None))
            return alice.button_bounds(label)[1]
        topic = result_y(prefix, " · Changed the room topic")
        hit = result_y("Show message from ", ": Myrtle")
        history = result_y(prefix, " · Changed who can read room history")
        assert 0 < topic < hit < history < 740, (topic, hit, history)
        assert "1 match" in json.loads(alice.accessible_controls("--status"))
        print(f"PASS: {source} search showed the topic and history changes on either side of one Myrtle match.", flush=True)
        alice.xdo("key", "ctrl+a", "type", "Mallow")
        if source != "room":
            alice.xdo("key", "Return")
        hit = result_y("Show message from ", ": Mallow")
        ban = result_y(prefix, " · Banned a user")
        labels = [s for s in json.loads(alice.accessible_controls()) if s.startswith(prefix)]
        invite, = [s for s in labels if s.endswith((" invited bob", " invited @bob:chatrix.test"))]
        assert 0 < alice.button_bounds(invite)[1] < hit < ban < 740, labels
        assert all("briar" not in s.lower() and "Thorny" not in s for s in labels), labels
        assert "1 match" in json.loads(alice.accessible_controls("--status"))
        print(f"PASS: {source} search showed the invitation for bob and a concealed ban beside Mallow.", flush=True)

    alice.press_button("Search this room")
    room_changes("room")
    alice.press_button("Close")
    alice.see("LavenderDraft", left=440)

    # Join after the history exists, so the indexer must request several pages.
    archive = api(bob, "createRoom", "POST", {"name":"Botanical archive", "preset":"public_chat"})["room_id"]
    path = "rooms/" + quote(archive, safe="")
    for i in range(310):
        api(bob, path + "/send/m.room.message/leaf" + str(i), "PUT", {"msgtype":"m.text", "body":f"Leaf {i}"})
    api(alice, path + "/join", "POST", {})
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    def requests_to_archive():
        log = subprocess.run(["docker", "logs", container], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, check=True).stdout
        lines = [line for line in log.splitlines() if "{@alice:chatrix.test} Processed request:" in line and
                 " 200 \"GET " in line and archive + "/messages?" in unquote(line)]
        return [datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S,%f").replace(tzinfo=timezone.utc).timestamp()
                for line in lines]
    index = storage(alice) / "search-index"
    key = storage(alice) / "search-index.key"
    open_privacy()
    assert "Manage message search" not in json.loads(alice.accessible_controls())
    alice.press_button("Enable encrypted index")
    alice.click("Cancel", buttons=True)
    assert not key.exists() and not index.exists()
    alice.press_button("Enable encrypted index")
    alice.apply_and_restart()
    alice.see("LavenderDraft", left=440)
    until("stored history indexed", lambda: (index / "reindexed-v1").exists())
    rooms = [path for path in index.iterdir() if path.is_dir()]
    assert rooms and all(re.fullmatch(r"room-[0-9a-f]{64}", path.name) for path in rooms)
    assert len(key.read_bytes()) == 32 and not (storage(bob) / "search-index").exists()
    for path in index.rglob("*"):
        if path.is_file():
            assert b"foxglove" not in path.read_bytes().lower()
    open_privacy()
    alice.press_button("Manage message search")
    def set_delay(value):
        bounds = alice.see("3000", buttons=True)
        alice.xdo("mousemove", "--window", alice.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 1,
                  "key", "ctrl+a", "type", value)
        alice.press_button("Save download interval")
    initial = until("three history downloads at the default interval", lambda: (t := requests_to_archive()) and len(t) >= 3 and t)
    assert initial[-1] - initial[-2] >= 2.85, initial
    change_time = datetime.now().timestamp()
    set_delay("650")
    until("saved device delay", lambda: "Use default download interval" in json.loads(alice.accessible_controls()))
    alice.see("idle")
    after = [t for t in requests_to_archive() if t > change_time + 2]
    intervals = [round(b-a, 3) for a,b in zip(after, after[1:])]
    assert len(intervals) >= 2 and all(t >= 0.59 for t in intervals) and min(intervals) < 2, intervals
    print(f"PASS: Synapse served history pages {initial[-1] - initial[-2]:.2f}s apart by default and {intervals} seconds apart after saving 650 ms.", flush=True)
    alice.press_button("Refresh index statistics")
    messages = until("indexed messages", lambda: stat("messages"))
    assert until("disk usage in bytes", lambda: stat("usage")) > 0
    bob.send("Cobalt Larkspur")
    def updated():
        alice.press_button("Refresh index statistics")
        return stat("messages") == messages + 1
    try:
        until("one more searchable message", updated)
    except AssertionError as error:
        raise AssertionError(f"baseline {messages}; now {stat('messages')}; window: " + " ".join(w["text"] for w in alice.words())) from error
    alice.press_button("Done")
    until("refreshed count in Security & Privacy", lambda:
          f"to store {messages + 1} messages." in alice.accessible_controls("--text"))
    alice.press_button("Manage message search")
    until("updated count on reopening", lambda: stat("messages") == messages + 1)
    alice.press_button("Done")
    alice.press_button("Back to chat")
    print("PASS: Manage message search showed nonzero disk usage and counted one more indexed document after Bob sent another encrypted message.", flush=True)
    def close_indexed_window():
        pid = int(alice.xdo("getwindowpid", alice.window).stdout)
        handle = os.pidfd_open(pid)
        try:
            alice.xdo("key", "alt+F4")
            assert select.select([handle], [], [], 15)[0], "index writer still running"
        finally:
            os.close(handle)
        if alice.app is not None:
            assert alice.app.wait(timeout=5) == 0

    def failed_index():
        open_privacy()
        alice.button_bounds("Advanced message search")
        controls = json.loads(alice.accessible_controls())
        assert "Reset search index" not in controls and "Manage message search" not in controls
        alice.press_button("Advanced message search")
        alice.button_bounds("Reset search index")
        status = alice.accessible_controls("--status")
        assert "in memory" in status and str(storage(alice)) not in status, status
        alice.press_button("Reset search index")
        alice.button_bounds("Reset event store")

    def device_search(term):
        alice.press_button("Search this room")
        alice.press_button("Search all rooms")
        alice.press_button("On this device")
        alice.see("indexed", left=440)
        alice.xdo("key", "ctrl+a", "type", term)
        alice.xdo("key", "Return")

    def device_hit(term):
        device_search(term)
        until("encrypted device hit for " + term, lambda: any(
            name.startswith("Show message from ") and name.endswith(" in Encrypted workshop: " + term)
            for name in json.loads(alice.accessible_controls())))
        alice.press_button("Close")
        alice.see("LavenderDraft", left=440)

    device = alice.session()["session"]["device_id"]
    selected = alice.selected()
    workshop = bob.selected()
    marker = storage(alice) / "event-indexing"
    assert not marker.exists()
    close_indexed_window()
    meta = index / ("room-" + hashlib.sha256(workshop.encode()).hexdigest()) / "meta.json"
    assert meta.is_file()
    meta.write_bytes(b"damaged room metadata")
    old_key = key.read_bytes()
    def snapshot():
        return {p.relative_to(index): hashlib.sha256(p.read_bytes()).digest()
                for p in index.rglob("*") if p.is_file()}
    damaged = snapshot()
    alice.start()
    alice.see("LavenderDraft", left=440)
    open_room("Encrypted workshop")
    alice.see("Foxglove", left=440)
    bob.send("Wisteria")
    alice.see("Wisteria", left=440)
    open_room("Outside space")
    alice.see("LavenderDraft", left=440)
    device_hit("Wisteria")
    failed_index()
    alice.press_button("Cancel")
    alice.press_button("Back to chat")
    alice.see("LavenderDraft", left=440)
    close_indexed_window()
    assert snapshot() == damaged and key.read_bytes() == old_key
    print("PASS: unreadable workshop metadata left chat and in-memory encrypted search working. Cancel preserved every index file and the key.", flush=True)

    # A directory in place of the key prevents replacing it safely.
    saved_key = key.with_suffix(".saved")
    key.rename(saved_key)
    key.mkdir()
    alice.start()
    alice.see("LavenderDraft", left=440)
    failed_index()
    alice.press_button("Reset event store")
    until("reset failure", lambda: "Could not reset" in alice.accessible_controls("--status"))
    alice.press_button("Cancel")
    assert snapshot() == damaged and key.is_dir()
    alice.press_button("Reset search index")
    alice.button_bounds("Reset event store")
    key.rmdir()
    saved_key.rename(key)
    alice.press_button("Reset event store")
    until("stale reset rejected", lambda: "Could not reset" in alice.accessible_controls("--status"))
    alice.press_button("Cancel")
    alice.press_button("Remove encrypted index")
    alice.press_button("Apply and restart")
    until("stale removal rejected", lambda: "Could not remove" in alice.accessible_controls("--status"))
    alice.press_button("Cancel")
    alice.press_button("Back to chat")
    alice.see("LavenderDraft", left=440)
    close_indexed_window()
    assert snapshot() == damaged and key.read_bytes() == old_key
    print("PASS: reset rejected an obstructed key path. Restoring the key invalidated both Reset and Remove. Cancel returned to the draft with the damaged index intact.", flush=True)

    alice.start()
    alice.see("LavenderDraft", left=440)
    failed_index()
    alice.apply_and_restart("Reset event store")
    alice.see("LavenderDraft", left=440)
    assert alice.session()["session"]["device_id"] == device and alice.selected() == selected
    assert not marker.exists()
    assert len(key.read_bytes()) == 32 and key.read_bytes() != old_key
    until("reindexed stored history", lambda: (index / "reindexed-v1").is_file())
    assert meta.read_bytes() != b"damaged room metadata"
    assert not (storage(bob) / "search-index.key").exists()
    open_privacy()
    alice.press_button("Manage message search")
    alice.see("650")
    until("rebuilt searchable count", lambda: (stat("messages") or 0) >= messages + 2)
    alice.see("idle")
    completed = until("crawler completed rooms after reset", lambda: stat("completed"))
    alice.press_button("Done")
    alice.press_button("Back to chat")
    device_hit("Wisteria")
    log = subprocess.run(["docker", "logs", container], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, check=True).stdout
    assert not re.search(r"POST /_matrix/client/[^/]+/search\b", log)
    print(f"PASS: reset rotated only Alice's index key, completed {completed} rooms and kept 650 ms, the device, room and draft. Wisteria matched without a Matrix search request.", flush=True)
    close_indexed_window()
    subprocess.run(["docker", "stop", "-t", "1", container], check=True)
    try:
        alice.start()
        alice.see("LavenderDraft", left=440)
        alice.see("Offline", left=68, right=438)
        device_hit("Wisteria")
        device_search("Ultramarine")
        alice.see("Foxglove", left=440)
        print("PASS: a second cold start with Synapse stopped found both Wisteria and the earlier Ultramarine Foxglove in the encrypted workshop.", flush=True)
        welcome_mention("offline")
        room_changes("offline")
        alice.press_button("Close")
        open_privacy()
        alice.press_button("Manage message search")
        alice.see("650")
        alice.press_button("Done")
        alice.press_button("Back to chat")
        alice.edit_device_only("crawlerSleepTime", 875, 875)
        open_privacy()
        alice.press_button("Manage message search")
        alice.see("875")
        alice.press_button("Use default download interval")
        alice.see("3000")
        alice.press_button("Done")
        alice.press_button("Back to chat")
        print("PASS: with Synapse stopped, Manage message search showed the saved 650 ms interval, picked up 875 ms from the explorer and reset it to 3000 ms.", flush=True)
    finally:
        subprocess.run(["docker", "start", container], check=True)
    subprocess.run(["curl", "--retry-all-errors", "--retry", "30", "--retry-delay", "1", "-fsS",
                    os.environ["CHATRIX_TEST_SERVER"] + "/_matrix/client/versions"], check=True, stdout=subprocess.DEVNULL)
    print("PASS: after a cold start with the server stopped, local search found an encrypted message from another room received before indexing was enabled.", flush=True)
    alice.edit_device_only("crawlerSleepTime", 925, 925)
    alice.edit_device_only("crawlerSleepTime", None, 3000)
    open_privacy()
    alice.press_button("Manage message search")
    alice.see("3000")
    assert "Use default download interval" not in json.loads(alice.accessible_controls())
    alice.press_button("Done")
    alice.press_button("Remove encrypted index")
    alice.click("Cancel", buttons=True)
    assert key.exists() and index.exists()
    alice.press_button("Remove encrypted index")
    alice.apply_and_restart()
    alice.see("LavenderDraft", left=440)
    assert not index.exists() and not key.exists()
    locked_interval()
    alice.see("LavenderDraft", left=440)
    print("PASS: the explorer locked crawlerSleepTime without an index. Null cleared the 925 ms override and restored 3000 ms. Removing the index locked editing again and kept the draft.", flush=True)
    open_room("Encrypted workshop")
    alice.see("Foxglove", left=440)
    open_privacy()
    alice.see("Enable", buttons=True)
    print("PASS: cancelling kept the index. Confirming removed its files and key, while the room, draft and encrypted history remained available.", flush=True)

    alice.press_button("Enable encrypted index")
    alice.apply_and_restart()
    alice.see("Foxglove", left=440)
    until("encrypted index recreated", lambda: key.exists() and index.is_dir())
    alice.type_message("PrimroseDraft", left=440)
    def indexing(value, expected, cancel=False):
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button("enableEventIndexing")
        alice.button_bounds("Edit Device")
        assert "Value: " + expected in json.loads(alice.accessible_controls("--status"))
        assert "Edit Account" not in json.loads(alice.accessible_controls())
        alice.press_button("Edit Device")
        alice.click("JSON", dy=34)
        alice.xdo("key", "ctrl+a", "type", json.dumps(value))
        if cancel:
            alice.press_button("Cancel setting edit")
            alice.press_button("Close")
        else:
            alice.apply_and_restart()
            alice.see("PrimroseDraft", left=440)
    indexing(False, "true", cancel=True)
    assert not marker.exists() and key.exists()
    indexing(False, "true")
    assert json.loads(marker.read_text()) is False and not index.exists() and not key.exists()
    assert not (storage(bob) / "event-indexing").exists()
    open_privacy()
    alice.button_bounds("Enable local message search")
    alice.press_button("Back to chat")
    bob.send("Coriander")
    alice.see("Coriander", left=440)
    alice.press_button("Search this room")
    alice.click("Find", left=440, right=800)
    alice.xdo("type", "Coriander")
    until("loaded room history remains searchable", lambda: any("Show message" in name and "Coriander" in name
                                                              for name in json.loads(alice.accessible_controls())))
    alice.press_button("Search all rooms")
    alice.see("indexing", left=440)
    assert "On this device" not in json.loads(alice.accessible_controls())
    welcome_mention("homeserver")
    from session_record_journey import account_data
    server, session = os.environ["CHATRIX_TEST_SERVER"], alice.session()["session"]
    dm, = account_data(server, session, "m.direct")["@bob:chatrix.test"]
    event = "im.vector.web.settings"
    saved = account_data(server, session, event, room=dm)
    account_data(server, session, event, {**saved, "hideJoinLeaves":True, "hideDisplaynameChanges":True}, room=dm)
    until("DM override hid both neighbours in workshop search", lambda: not welcome_notices())
    assert "1 match" in json.loads(alice.accessible_controls("--status"))
    room_changes("homeserver")
    welcome_mention("homeserver", initially_hidden=True)
    print("PASS: the DM override hid both notices in the open workshop search. A new search began with both hidden and a remote reset restored them in place.", flush=True)
    alice.press_button("Close")
    print("PASS: cancelling kept the encrypted index. Disabling enableEventIndexing removed its key and files, hid device search and still received Coriander in the encrypted room.", flush=True)
    open_privacy()
    alice.press_button("Enable local message search")
    alice.apply_and_restart()
    alice.see("PrimroseDraft", left=440)
    assert json.loads(marker.read_text()) is True and not index.exists() and not key.exists()
    open_privacy()
    alice.button_bounds("Enable encrypted index")
    alice.press_button("Back to chat")
    print("PASS: filtering the open room still found Coriander. Security & Privacy re-enabled local search and offered persistent storage separately.", flush=True)
    indexing(False, "true")
    indexing(None, "false")
    assert not marker.exists() and not key.exists() and not index.exists()
    bob.send("Rosemary")
    alice.see("Rosemary", left=440)
    alice.press_button("Search this room")
    alice.press_button("Search all rooms")
    alice.press_button("On this device")
    alice.xdo("type", "Rosemary")
    alice.xdo("key", "Return")
    until("local encrypted result", lambda: any("Show message" in name and "Rosemary" in name
                                               for name in json.loads(alice.accessible_controls())))
    alice.press_button("Close")
    alice.see("PrimroseDraft", left=440)
    assert not key.exists() and not index.exists()
    print("PASS: resetting enableEventIndexing restored in-memory search. The device found Rosemary without recreating a persistent index and the draft survived.", flush=True)

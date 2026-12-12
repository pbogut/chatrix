import os
import json
import re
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
    alice.press_button("Manage message search")
    until("updated count on reopening", lambda: stat("messages") == messages + 1)
    alice.press_button("Done")
    alice.press_button("Back to chat")
    print("PASS: Manage message search showed nonzero disk usage and counted one more indexed document after Bob sent another encrypted message.", flush=True)
    alice.xdo("key", "alt+F4")
    until("indexed window closed", lambda: not alice.run("xdotool", "search", "--onlyvisible", "--class", "^chatrix$", check=False).stdout.strip())
    subprocess.run(["docker", "stop", "-t", "1", container], check=True)
    try:
        alice.start()
        alice.see("LavenderDraft", left=440)
        alice.see("Offline", left=68, right=438)
        alice.press_button("Search this room")
        alice.click("all", left=440)
        alice.click("device", left=440)
        alice.see("indexed", left=440)
        close = alice.see("Close", left=440)
        alice.xdo("mousemove", "--window", alice.window, 540, int(close["top"]) + int(close["height"]) // 2, "click", 1)
        alice.xdo("type", "Ultramarine")
        alice.xdo("key", "Return")
        alice.see("Foxglove", left=440)
        alice.click("Close", left=440)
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

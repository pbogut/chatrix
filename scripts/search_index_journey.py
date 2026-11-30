import os
import re
import subprocess


def check_index(alice, bob, until):
    def storage(app):
        return app.data / app.session()["store"]

    def open_privacy():
        alice.xdo("key", "ctrl+comma")
        alice.click("Privacy", buttons=True)

    bob.login()
    bob.send("Ultramarine Foxglove")
    alice.see("Foxglove", left=440)
    alice.click("All", right=68)
    alice.click("Outside", left=70, right=438)
    alice.see("Newest", left=440)
    alice.type_message("LavenderDraft")
    index = storage(alice) / "search-index"
    key = storage(alice) / "search-index.key"
    open_privacy()
    alice.click("Enable", buttons=True)
    alice.click("Cancel", buttons=True)
    assert not key.exists() and not index.exists()
    alice.click("Enable", buttons=True)
    alice.apply_and_restart()
    alice.see("LavenderDraft", left=440)
    until("stored history indexed", lambda: (index / "reindexed-v1").exists())
    rooms = [path for path in index.iterdir() if path.is_dir()]
    assert rooms and all(re.fullmatch(r"room-[0-9a-f]{64}", path.name) for path in rooms)
    assert len(key.read_bytes()) == 32 and not (storage(bob) / "search-index").exists()
    for path in index.rglob("*"):
        if path.is_file():
            assert b"foxglove" not in path.read_bytes().lower()
    alice.xdo("key", "alt+F4")
    until("indexed window closed", lambda: not alice.run("xdotool", "search", "--onlyvisible", "--class", "^chatrix$", check=False).stdout.strip())
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "stop", "-t", "1", container], check=True)
    try:
        alice.start()
        alice.see("LavenderDraft", left=440)
        alice.see("Offline", left=68, right=438)
        alice.click("Search", left=440)
        alice.click("all", left=440)
        alice.click("device", left=440)
        alice.see("indexed", left=440)
        close = alice.see("Close", left=440)
        alice.xdo("mousemove", "--window", alice.window, 540, int(close["top"]) + int(close["height"]) // 2, "click", 1)
        alice.xdo("type", "Ultramarine")
        alice.xdo("key", "Return")
        alice.see("Foxglove", left=440)
    finally:
        subprocess.run(["docker", "start", container], check=True)
    print("PASS: after a cold start with the server stopped, local search found an encrypted message from another room received before indexing was enabled.", flush=True)
    alice.click("Close", left=440)
    open_privacy()
    alice.click("Remove", buttons=True)
    alice.click("Cancel", buttons=True)
    assert key.exists() and index.exists()
    alice.click("Remove", buttons=True)
    alice.apply_and_restart()
    alice.see("LavenderDraft", left=440)
    assert not index.exists() and not key.exists()
    alice.click("Encrypted", left=70, right=438)
    alice.see("Foxglove", left=440)
    open_privacy()
    alice.see("Enable", buttons=True)
    print("PASS: cancelling kept the index. Confirming removed its files and key, while the room, draft and encrypted history remained available.", flush=True)

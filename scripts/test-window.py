"""Exercise the built Linux client on two private X servers and disposable Matrix accounts.

Run via `scripts/test-synapse --windows`. Requires Xvfb, Openbox, xdotool,
ImageMagick and Tesseract (English). Never connects to the user's display.
"""
import csv
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from contextlib import ExitStack
from urllib.parse import quote
from urllib.request import Request, urlopen

SERVER = os.environ["CHATRIX_TEST_SERVER"]
ROOM = os.environ["CHATRIX_TEST_ROOM"]
assert SERVER.startswith("http://127.0.0.1:")
BINARY = Path("target/debug/chatrix").resolve()


def until(description, probe, timeout=35):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = probe()
        if result:
            return result
        time.sleep(0.12)
    raise AssertionError(f"Timed out waiting for {description}")


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=10)


class Desktop:
    def __init__(self, name, root, cleanup):
        self.name = name
        self.config = root / name / "config"
        self.data = root / name / "data"
        self.cleanup = cleanup
        display = subprocess.Popen(["Xvfb", "-displayfd", "1", "-screen", "0",
                                    "1280x900x24", "-nolisten", "tcp"], stdout=subprocess.PIPE, text=True)
        cleanup.callback(stop, display)
        self.env = dict(os.environ, DISPLAY=":" + display.stdout.readline().strip(),
                        CHATRIX_CONFIG_DIR=str(self.config), CHATRIX_DATA_DIR=str(self.data))
        self.env.pop("WAYLAND_DISPLAY", None)
        manager = subprocess.Popen(["openbox", "--sm-disable"], env=self.env, stderr=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL)
        cleanup.callback(stop, manager)
        self.start()

    def start(self):
        self.app = subprocess.Popen([BINARY], env=self.env)
        self.cleanup.callback(stop, self.app)

        def window():
            assert self.app.poll() is None, f"{self.name}: Chatrix exited {self.app.returncode}"
            result = self.run("xdotool", "search", "--onlyvisible", "--pid", str(self.app.pid), check=False)
            return result.stdout.strip().splitlines()

        self.window = until("GPUI window", window)[-1]
        self.xdo("windowactivate", "--sync", self.window)

    def run(self, *cmd, check=True):
        return subprocess.run(cmd, env=self.env, check=check, capture_output=True, text=True)

    def xdo(self, *args):
        return self.run("xdotool", *map(str, args))

    def words(self):
        image = subprocess.check_output(["import", "-window", self.window, "png:-"], env=self.env)
        result = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], input=image,
                                capture_output=True, check=True)
        return [row for row in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t") if row["text"]]

    def see(self, word):
        return until(f"{self.name}: {word}", lambda: next(
            (r for r in self.words() if r["text"].casefold().strip("#.,:") == word.casefold()), None))

    def click(self, word, dy=0):
        row = self.see(word)
        self.xdo("mousemove", "--window", self.window, int(row["left"]) + int(row["width"]) // 2,
                 int(row["top"]) + int(row["height"]) // 2 + dy, "click", 1)

    def login(self):
        self.click("Homeserver", 30)
        self.xdo("type", SERVER)
        self.click("Matrix", 30)
        self.xdo("type", self.name)
        self.click("Password", 30)
        self.xdo("type", "chatrix-test-password")
        self.xdo("key", "Return")
        self.see("Encrypted")
        self.see("Members")

    def send(self, body):
        self.click("Write")
        self.xdo("type", body)
        self.xdo("key", "Return")

    def session(self):
        return json.loads((self.data / "session.json").read_text())

    def selected(self):
        return json.loads((self.data / self.session()["store"] / "selection.json").read_text())["room"]


with ExitStack() as cleanup:
    root = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="chatrix-windows-")))
    alice = Desktop("alice", root, cleanup)
    bob = Desktop("bob", root, cleanup)
    alice.login()
    bob.login()
    alice.send("Cinnamon")
    bob.see("Cinnamon")
    bob.send("Peppermint")
    alice.see("Peppermint")
    session = alice.session()["session"]
    request = Request(SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/messages?dir=b&limit=10",
                      headers={"Authorization": "Bearer " + session["access_token"]})
    with urlopen(request) as response:
        events = json.load(response)["chunk"]
    assert sum(e["type"] == "m.room.encrypted" for e in events) >= 2
    assert "Cinnamon" not in json.dumps(events) and "Peppermint" not in json.dumps(events)
    print("PASS: both GPUI composers sent messages decrypted by the other window; homeserver returned ciphertext", flush=True)

    alice.click("Outside")
    until("open another room", lambda: alice.selected() != ROOM)
    alice.click("Encrypted")
    until("return to encrypted room", lambda: alice.selected() == ROOM)
    alice.see("Peppermint")
    mod = alice.config / "mods/my-rooms"
    shutil.copytree(alice.config / "shipped/mods/rooms", mod)
    source = (mod / "main.js").read_text().replace('"All rooms"', '"Personal"')
    (mod / "main.js").write_text(source)
    layout_path = alice.config / "layout.json"
    layout = json.loads(layout_path.read_text())
    layout["children"][1]["content"]["mod"] = "my-rooms"
    layout["children"].pop()  # omit the optional members panel
    layout_path.write_text(json.dumps(layout))
    alice.see("Personal")
    assert not any(r["text"] == "Members" for r in alice.words())
    (mod / "main.js").write_text("export default @@")
    time.sleep(1)  # let the source watcher observe the broken edit
    alice.click("Outside")
    until("last good panel still responds", lambda: alice.selected() != ROOM)
    (mod / "main.js").write_text(source.replace('"Personal"', '"Customized"'))
    alice.see("Customized")
    alice.click("Encrypted")
    until("room selected by personal mod", lambda: alice.selected() == ROOM)
    alice.send("Coriander")
    bob.see("Coriander")
    print("PASS: live layout swap, hidden members, broken edit kept interactive panel, repaired JS reloaded", flush=True)

    # Close through the window manager so GPUI and the SDK shut down normally.
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Customized")
    assert alice.selected() == ROOM and alice.session()["session"]["device_id"] == session["device_id"]
    alice.send("Cardamom")
    bob.see("Cardamom")
    print("PASS: restart restored the device, selected room, and personal layout; encrypted send still works", flush=True)

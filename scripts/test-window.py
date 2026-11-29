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
import sys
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

    def words(self, buttons=False, member_list=False):
        image = subprocess.check_output(["import", "-window", self.window, "png:-"], env=self.env)
        if member_list:
            image = subprocess.run(["convert", "png:-", "-crop", "144x610+976+117", "+repage",
                                    "-resize", "200%", "png:-"], input=image, capture_output=True, check=True).stdout
        if buttons:
            image = subprocess.run(["convert", "png:-", "-colorspace", "gray", "-threshold", "55%",
                                    "-negate", "png:-"], input=image, capture_output=True, check=True).stdout
        result = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "6" if member_list else "11", "tsv"], input=image,
                                capture_output=True, check=True)
        return [row for row in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t") if row["text"]]

    def swatch(self, color):
        image = subprocess.check_output(["import", "-window", self.window, "png:-"], env=self.env)
        pixels = subprocess.run(["convert", "png:-", "-depth", "8", "rgb:-"], input=image,
                                capture_output=True, check=True).stdout
        return pixels.count(bytes(color)) >= 250

    def see(self, word, buttons=False):
        try:
            return until(f"{self.name}: {word}", lambda: next(
                (r for r in self.words(buttons) if r["text"].casefold().strip("#.,:") == word.casefold()), None))
        except AssertionError as error:
            artifact = Path(os.environ.get("CHATRIX_TEST_ARTIFACTS", tempfile.gettempdir())) / f"chatrix-{self.name}-failure.png"
            self.run("import", "-window", self.window, str(artifact))
            print(f"Failure screenshot: {artifact}", flush=True)
            raise AssertionError(str(error) + "; visible: " + " ".join(r["text"] for r in self.words())) from error

    def click(self, word, dy=0, buttons=False):
        row = self.see(word, buttons)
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
        button = self.see("Send")
        self.xdo("mousemove", "--window", self.window, int(button["left"]) - 45,
                 int(button["top"]) + int(button["height"]) // 2, "click", 1)
        self.xdo("type", body)
        self.xdo("key", "Return")

    def session(self):
        return json.loads((self.data / "session.json").read_text())

    def selected(self):
        return json.loads((self.data / self.session()["store"] / "selection.json").read_text())["room"]

    def open_member(self, name):
        row = until("member " + name, lambda: next((r for r in self.words(True, True)
                    if r["text"].casefold() == name.casefold()), None))
        self.xdo("mousemove", "--window", self.window, 976 + int(row["left"]) // 2 + 3,
                 117 + int(row["top"]) // 2 + 4, "click", 1)
        self.see("Private")


with ExitStack() as cleanup:
    root = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="chatrix-windows-")))
    alice = Desktop("alice", root, cleanup)
    if sys.argv[1:] == ["--reference"]:
        output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
        def shot(name):
            alice.run("import", "-window", alice.window, str(output / f"chatrix-{name}.png"))
        alice.login()
        until("Matrix room image", lambda: alice.swatch((237, 74, 163)))
        until("Matrix member avatar", lambda: alice.swatch((42, 191, 206)))
        shot("room")
        alice.open_member("bob")
        shot("profile")
        alice.click("Close")
        alice.click("Account")
        alice.see("pairing")
        shot("settings")
        print("Captured Chatrix room, profile and settings:", output, flush=True)
        sys.exit(0)
    bob = Desktop("bob", root, cleanup)
    alice.login()
    bob.login()
    until("Matrix room image", lambda: alice.swatch((237, 74, 163)))
    until("Matrix member avatar", lambda: alice.swatch((42, 191, 206)))
    print("PASS: authenticated room and member thumbnails rendered their fixture colors", flush=True)
    alice.open_member("bob")
    alice.click("Private", 31)
    alice.xdo("type", "Juniper")
    alice.xdo("key", "Return")
    alice.see("saved")
    alice.click("Close")
    until("saved member label", lambda: any(r["text"] == "Juniper" for r in alice.words(True, True)))
    assert not any(row["text"] == "Juniper" for row in bob.words())
    alice.click("Lab")
    until("space hides rooms outside it", lambda: not any(r["text"] == "Outside" for r in alice.words()))
    alice.click("All")
    alice.see("Outside")
    container = os.environ.get("CHATRIX_TEST_CONTAINER")
    if container:
        subprocess.run(["docker", "pause", container], check=True, stdout=subprocess.DEVNULL)
    try:
        alice.send("Cinnamon")
        if container:
            until("pending local echo while the homeserver is paused", lambda: any(
                "Sending" in r["text"] for r in alice.words()), timeout=12)
            print("PASS: pending local echo while delivery was offline", flush=True)
    finally:
        if container:
            subprocess.run(["docker", "unpause", container], check=True, stdout=subprocess.DEVNULL)
    bob.see("Cinnamon")
    bob.send("Basil")
    alice.see("Basil")
    session = alice.session()["session"]
    request = Request(SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/messages?dir=b&limit=10",
                      headers={"Authorization": "Bearer " + session["access_token"]})
    with urlopen(request) as response:
        events = json.load(response)["chunk"]
    assert sum(e["type"] == "m.room.encrypted" for e in events) >= 2
    assert "Cinnamon" not in json.dumps(events) and "Basil" not in json.dumps(events)
    print("PASS: both GPUI composers sent messages decrypted by the other window; homeserver returned ciphertext", flush=True)

    alice.click("Outside")
    until("open another room", lambda: alice.selected() != ROOM)
    alice.see("Newest")
    alice.click("earlier")
    # Scroll the timeline itself, away from the live tail.
    def scroll_to_history():
        alice.xdo("mousemove", "--window", alice.window, 500, 360, "click", "--repeat", 10, 4)
        words = {r["text"] for r in alice.words()}
        return "Archive" in words and "Newest" not in words
    until("older page", scroll_to_history)
    alice.click("earlier")
    assert "Newest" not in {r["text"] for r in alice.words()}
    def reached_start():
        alice.xdo("mousemove", "--window", alice.window, 500, 360, "click", "--repeat", 12, 4)
        return any(r["text"] == "Beginning" for r in alice.words())
    until("start of room history", reached_start)
    print("PASS: space filtering and two pages of history without jumping to the live tail", flush=True)
    alice.click("Encrypted")
    until("return to encrypted room", lambda: alice.selected() == ROOM)
    alice.see("Basil")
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
    alice.see("Encrypted")
    assert alice.selected() == ROOM and alice.session()["session"]["device_id"] == session["device_id"]
    alice.send("Cardamom")
    bob.see("Cardamom")
    print("PASS: restart restored the device, selected room, and personal layout; encrypted send still works", flush=True)

    room_url = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="")
    headers = {"Authorization": "Bearer " + session["access_token"], "Content-Type": "application/json"}
    power_url = room_url + "/state/m.room.power_levels/"
    with urlopen(Request(power_url, headers=headers)) as response:
        levels = json.load(response)
    levels.setdefault("events", {})["m.room.encrypted"] = 100
    with urlopen(Request(power_url, json.dumps(levels).encode(), headers, method="PUT")):
        pass
    bob.send("Unsent")
    bob.see("Unsent")
    until("failed local echo with the homeserver rejection", lambda: any(
        "FORBIDDEN" in r["text"] or "403" in r["text"] for r in bob.words()))
    layout["children"].append({"id":"members","type":"block","size":{"px":190},"content":{"mod":"members"}})
    layout_path.write_text(json.dumps(layout))
    alice.see("Members")
    alice.open_member("Juniper")
    alice.click("Remove")
    alice.see("removed")
    alice.click("Close")
    alice.open_member("bob")
    alice.click("Close")
    print("PASS: private contact label survived restart; removing it preserved the room and Bob's profile", flush=True)
    headers["Authorization"] = "Bearer " + bob.session()["session"]["access_token"]
    with urlopen(Request(room_url + "/leave", b"{}", headers, method="POST")):
        pass
    until("live member removal", lambda: not any(r["text"].lower() == "bob" for r in alice.words(True, True)))
    print("PASS: server-rejected send marked failed; leaving the room updated the live members panel", flush=True)
    bob.click("Account")
    bob.see("settings")
    bob.click("out", buttons=True)
    bob.click("Confirm", buttons=True)
    bob.see("Homeserver")
    assert not (bob.data / "session.json").exists()
    print("PASS: app-owned account settings signed the device out", flush=True)

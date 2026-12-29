"""Exercise the built Linux client on two private X servers and disposable Matrix accounts.

Run via `scripts/test-synapse --windows`. Requires Xvfb, Openbox, xdotool,
ImageMagick and Tesseract (English). Never connects to the user's display.
"""
import csv
import io
import json
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SERVER = os.environ["CHATRIX_TEST_SERVER"]
ROOM = os.environ["CHATRIX_TEST_ROOM"]
assert SERVER.startswith("http://127.0.0.1:")
BUILD_BINARY = Path("target/debug/chatrix").resolve()

if sys.argv[1:2] == ["--drag-source"]:
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk
    source = Gtk.Window(title="Drag fixture file")
    item = Gtk.Button(label="Drag file")
    item.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, [Gtk.TargetEntry.new("text/uri-list", 0, 0)], Gdk.DragAction.COPY)
    item.connect("drag-data-get", lambda widget, context, data, info, stamp: data.set_uris([Path(sys.argv[2]).as_uri()]))
    source.add(item)
    source.set_default_size(160, 80)
    source.show_all()
    Gtk.main()
    sys.exit(0)


def until(description, probe, timeout=35):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = probe()
        if result:
            return result
        time.sleep(0.12)
    raise AssertionError(f"Timed out waiting for {description}")


def assert_empty_topic(content):
    assert content["topic"] == "", content
    text = content["m.topic"]["m.text"]
    assert len(text) == 1 and text[0]["body"] == "" and text[0].get("mimetype", "text/plain") == "text/plain", content


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=10)


def new_session(name, device_id=None):
    login = {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"alice"},
             "initial_device_display_name":name, "password":"chatrix-test-password"}
    if device_id:
        login["device_id"] = device_id
    with urlopen(Request(SERVER + "/_matrix/client/v3/login", json.dumps(login).encode(),
                         {"Content-Type":"application/json"})) as response:
        return json.load(response)


def tied_sessions():
    # Reverse the names and IDs so ID-only sorting cannot pass by chance.
    devices = {"Walnut":"A_DESK", "":"LARCH", "birch":"Z_DESK", "Łan":"FIELD", "Érable":"MAPLE"}
    for name, device_id in devices.items():
        session = new_session(name, device_id)
        assert session["device_id"] == device_id
    subprocess.run(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
        "import sqlite3,sys; db=sqlite3.connect('/data/homeserver.db'); "
        "ids=','.join('?' for _ in sys.argv[3:]); "
        "assert db.execute(f'UPDATE devices SET last_seen=? WHERE user_id=? AND device_id IN ({ids})',"
        "sys.argv[1:]).rowcount==len(sys.argv[3:]); db.commit()",
        str(int(time.time() - 86400) * 1000), session["user_id"], *devices.values()], check=True)
    return {name or device_id:device_id for name, device_id in devices.items()}


def session_ids(app, prefix="Session: "):
    return {s.rsplit(" · ", 1)[-1] for s in json.loads(app.accessible_controls("--status")) if s.startswith(prefix)}


def other_sessions(app):
    session = app.session()["session"]
    with urlopen(Request(SERVER + "/_matrix/client/v3/devices",
                         headers={"Authorization":"Bearer " + session["access_token"]})) as response:
        return {d["device_id"] for d in json.load(response)["devices"]} - {session["device_id"]}


def irc_clocks(device):
    # At 12 px Tesseract merges the IRC clock with the adjacent avatar.
    # Read the chat at 3x and the isolated clock column at the same scale.
    image = subprocess.check_output(["import", "-window", device.window, "png:-"], env=device.env)
    for crop in ("370x560+440+90", "68x560+453+90"):
        png = subprocess.run(["convert", "png:-", "-crop", crop, "+repage", "-resize", "300%", "png:-"],
                             input=image, capture_output=True, check=True).stdout
        text = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11"],
                              input=png, capture_output=True, check=True).stdout.decode().lower()
        times = re.findall(r"\b\d{1,2}:\d{2}(?:am|pm)?\b", text)
        if times:
            return set(times)
    return set()


def clocks(device):
    # Keep duplicate minutes: each event has a separate time link.
    return [label.split()[-1] for label in json.loads(device.accessible_controls("--text"))
            if label.startswith("Go to message: ")]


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
        if sys.argv[1:] == ["--timeline-dividers"]:
            self.config.mkdir(parents=True, exist_ok=True)
            (self.config / "config.json").write_text(json.dumps({"setting_defaults":{
                "readMarkerInViewThresholdMs":180000, "readMarkerOutOfViewThresholdMs":180000}}))
        if sys.argv[1:] == ["--startup"]:
            self.env.update(XDG_CONFIG_HOME=str(root / name / "xdg"), XDG_CONFIG_DIRS=str(root / "system-config"))
        if sys.argv[1:] == ["--notification-prompt"]:
            self.config.mkdir(parents=True, exist_ok=True)
            (self.config / "config.json").write_text(json.dumps({"setting_defaults": {"notificationsEnabled": False}}))
        if sys.argv[1:] in (["--room-report"], ["--message-selection"]):
            self.config.mkdir(parents=True, exist_ok=True)
            (self.config / "config.json").write_text(json.dumps({"report_event": {"admin_message_md": "Include the **incident** date."}}))
        if name == "bob" and sys.argv[1:] == ["--location"]:
            self.config.mkdir(parents=True, exist_ok=True)
            (self.config / "config.json").write_text(json.dumps({"setting_defaults": {"UIFeature.locationSharing": False}}))
        if sys.argv[1:] in (["--room-settings"], ["--polls"], ["--bridge-tabs"]) or (name, sys.argv[1:]) in (("bob", ["--bridges"]), ("bob", ["--location"]), ("bob", ["--widget-permissions"]), ("alice", ["--desktop-menus"]), ("alice", ["--message-sharing"]), ("alice", ["--message-source"])):
            opener = root / "xdg-open"
            redirect = ">>" if sys.argv[1:] == ["--bridge-tabs"] else ">"
            opener.write_text(f'#!/bin/sh\necho "$1" {redirect} "$CHATRIX_OPENED_URL"\n')
            opener.chmod(0o700)
            self.env.update(PATH=str(root) + ":" + self.env["PATH"], CHATRIX_OPENED_URL=str(root / "opened-map"))
        # Keep fixture sounds off the developer's speakers. Capture the samples
        # for the receiving desktop in the notification journey.
        audio = root / f"{name}-alsa.conf"
        self.audio_capture = root / f"{name}-notification.wav"
        if (name in ("bob", "laptop") and sys.argv[1:] in (["--audio"], ["--video"])) or (name == "alice" and sys.argv[1:] in (["--guest"], ["--pin-media"])):
            # Pace the null sink so a pause can be observed before playback ends.
            record = f"|ffmpeg -loglevel error -re -f s16le -ar 48000 -ac 1 -i pipe:0 -y {self.audio_capture}"
            audio.write_text(f'''pcm.capture {{ type file slave.pcm {{ type null }} file "{record}" format "raw" }}
pcm.!default {{ type plug slave {{ pcm "capture" format S16_LE channels 1 rate 48000 }} }}
''')
        elif (name, sys.argv[1:]) in (("alice", ["--element-media"]), ("bob", ["--threads"])):
            microphone = root / "microphone.pcm"
            os.mkfifo(microphone)
            # ALSA probes the input before opening it to record. Keep the pipe
            # connected between those opens; FFmpeg paces samples at real time.
            cleanup.callback(os.close, os.open(microphone, os.O_RDWR | os.O_NONBLOCK))
            source = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-re", "-f", "lavfi",
                                       "-i", "sine=frequency=725:sample_rate=48000", "-f", "s16le", "-y", str(microphone)])
            cleanup.callback(source.kill)
            audio.write_text(f'''pcm.listen {{ type file slave.pcm {{ type null }} file "{self.audio_capture}" format "wav" }}
pcm.mic {{ type file slave.pcm {{ type null }} file "/dev/null" infile "{microphone}" format "raw" }}
pcm.!default {{ type asym
  playback.pcm {{ type plug slave {{ pcm "listen" format S16_LE channels 1 rate 48000 }} }}
  capture.pcm {{ type plug slave {{ pcm "mic" format S16_LE channels 1 rate 48000 }} }}
}}
''')
        elif (name == "bob" and sys.argv[1:] in (["--room-notifications"], ["--room-sound"], ["--grouped-notifications"])) or (
                name == "laptop" and sys.argv[1:] == ["--notification-prompt"]):
            audio.write_text(f'''pcm.capture {{ type file slave.pcm {{ type null }} file "{self.audio_capture}" format "wav" }}
pcm.!default {{ type plug slave {{ pcm "capture" format S16_LE channels 1 rate 48000 }} }}
''')
        else:
            audio.write_text("pcm.!default { type null }\n")
        self.env["ALSA_CONFIG_PATH"] = str(audio)
        self.yad = False
        if (sys.argv[1:] in (["--attachments"], ["--guest"], ["--element-media"], ["--audio"], ["--video"], ["--pin-media"], ["--keys"], ["--spaces"], ["--diagnostics"], ["--pairing-qr"], ["--chat-export"])
                or (sys.argv[1:] in (["--avatar-commands"], ["--stickers"], ["--room-tabs"]) and name == "alice")
                or (name == "bob" and sys.argv[1:] in (["--room-sound"], ["--threads"], ["--general-avatars"], ["--profile-retry"], ["--profile-levels"]))
                or (name == "fresh" and sys.argv[1:] == ["--login-qr"])):
            # Activate the GTK file chooser on this test display and private bus.
            # The user's running portal belongs to their desktop, not this Xvfb.
            desktop = root / name / "desktop"
            self.env["HOME"] = str(desktop)
            runtime = desktop / "run"
            runtime.mkdir(parents=True, mode=0o700)
            portal = desktop / "config/xdg-desktop-portal"
            portal.mkdir(parents=True)
            backend = "gtk"
            gtk = Path("/usr/share/xdg-desktop-portal/portals/gtk.portal")
            if not gtk.exists() or "portal.FileChooser;" not in gtk.read_text():
                backend = "termfilechooser"
                self.yad = True
                chooser = desktop / "config/xdg-desktop-portal-termfilechooser"
                chooser.mkdir()
                wrapper = chooser / "choose-file"
                wrapper.write_text('#!/bin/sh\nif [ "$3" = 1 ]; then\n'
                                   '  exec kdialog --getsavefilename "$4" > "$5"\nfi\n'
                                   'exec yad --file --title="Open File" > "$5"\n')
                wrapper.chmod(0o700)
                (chooser / "config").write_text(f"[filechooser]\ncmd={wrapper}\n")
            (portal / "portals.conf").write_text(f"[preferred]\ndefault=gtk\norg.freedesktop.impl.portal.FileChooser={backend}\n")
            self.env.update(XDG_RUNTIME_DIR=str(runtime), XDG_CONFIG_HOME=str(desktop / "config"),
                            XDG_CURRENT_DESKTOP="ChatrixFixture", XDG_SESSION_TYPE="x11",
                            GDK_BACKEND="x11", GTK_USE_PORTAL="0", NO_AT_BRIDGE="1")
            bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1"],
                                   env=self.env, stdout=subprocess.PIPE, text=True)
            # The document portal may leave a disconnected FUSE mount after its bus exits.
            cleanup.callback(subprocess.run, ["fusermount3", "-uz", str(runtime / "doc")],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cleanup.callback(stop, bus)
            self.env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
        else:
            # Desktop alerts default to on. Keep them on this private display.
            config = root / f"{name}-bus.conf"
            config.write_text('<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen>'
                              '<policy context="default"><allow send_destination="*"/><allow receive_sender="*"/>'
                              '<allow own="*"/></policy></busconfig>')
            bus = subprocess.Popen(["dbus-daemon", "--config-file=" + str(config), "--nofork", "--print-address=1"], env=self.env,
                                   stdout=subprocess.PIPE, text=True)
            cleanup.callback(stop, bus)
            self.env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
        # Header actions are icons. Address them by their accessible names in
        # every journey, including the shared sign-in and People helpers.
        runtime = root / f"{name}-runtime"
        runtime.mkdir(mode=0o700, exist_ok=True)
        self.env.update(XDG_RUNTIME_DIR=str(runtime), GSETTINGS_BACKEND="memory",
                        ATSPI_DBUS_IMPLEMENTATION="dbus-daemon")
        self.env.pop("AT_SPI_BUS_ADDRESS", None)
        launcher = subprocess.Popen(["/usr/lib/at-spi-bus-launcher", "--launch-immediately"], env=self.env)
        cleanup.callback(stop, launcher)
        until("screen reader bus", lambda: self.run("gdbus", "call", "--session", "--dest", "org.a11y.Bus",
              "--object-path", "/org/a11y/bus", "--method", "org.a11y.Bus.GetAddress", check=False).returncode == 0)
        self.run("gdbus", "call", "--session", "--dest", "org.a11y.Bus", "--object-path", "/org/a11y/bus",
                 "--method", "org.freedesktop.DBus.Properties.Set", "org.a11y.Status", "IsEnabled", "<true>")
        if name == "alice" and sys.argv[1:] == ["--location"]:
            portal = subprocess.Popen(["/usr/bin/python3", "scripts/location-portal.py", str(root)], env=self.env)
            cleanup.callback(stop, portal)
            until("private location portal", lambda: (root / "location-events").exists())
        if name == "alice" and sys.argv[1:] in (["--themes"], ["--effects"]):
            portal = subprocess.Popen(["/usr/bin/python3", "scripts/theme-portal.py"], env=self.env,
                                      stdout=subprocess.PIPE, text=True)
            cleanup.callback(stop, portal)
            assert portal.stdout.readline().strip() == "ready"
        if (name == "alice" and sys.argv[1:] == ["--room-mentions"]) or (
                name == "bob" and sys.argv[1:] in (["--room-notifications"], ["--grouped-notifications"], ["--effects"], ["--notify-replies"])) or (
                sys.argv[1:] == ["--notification-prompt"] and name in ("bob", "laptop")):
            dunst_config = root / "dunstrc"
            dunst_config.write_text("[global]\norigin = top-left\n[urgency_normal]\ntimeout = 120\n")
            daemon = subprocess.Popen(["dunst", "-config", str(dunst_config)], env=self.env, stderr=subprocess.DEVNULL)
            cleanup.callback(stop, daemon)
        wm_args = ["openbox", "--sm-disable"]
        if sys.argv[1:] in (["--drafts"], ["--threads"], ["--keyboard"], ["--creation-policy"], ["--account"]):
            # Openbox normally takes Ctrl+Alt+Up/Down for workspace switching.
            config = root / "composer-openbox.xml"
            config.write_text('<openbox_config><keyboard><keybind key="A-F4"><action name="Close"/>'
                              '</keybind></keyboard></openbox_config>')
            wm_args.extend(["--config-file", str(config)])
        manager = subprocess.Popen(wm_args, env=self.env, stderr=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL)
        cleanup.callback(stop, manager)
        until("Openbox supports window activation", lambda:
              "_NET_ACTIVE_WINDOW" in self.run("xprop", "-root", "_NET_SUPPORTED").stdout)
        self.start()

    def start(self, *args):
        stderr = None
        if sys.argv[1:] in (["--debug-settings"], ["--encryption-tabs"]):
            self.env.pop("RUST_LOG", None)
            self.data.parent.mkdir(exist_ok=True)
            self.console = self.data.parent / "console.log"
            stderr = self.cleanup.enter_context(self.console.open("ab"))
        self.app = subprocess.Popen([BINARY, *args], env=self.env, stderr=stderr)
        self.cleanup.callback(stop, self.app)

        def window():
            assert self.app.poll() is None, f"{self.name}: Chatrix exited {self.app.returncode}"
            result = self.run("xdotool", "search", "--onlyvisible", "--pid", str(self.app.pid), check=False)
            return result.stdout.strip().splitlines()

        self.window = until("GPUI window", window)[-1]
        self.xdo("windowactivate", "--sync", self.window)

    def run(self, *cmd, check=True):
        # ImageMagick can wait for a window selection if the target vanished.
        timeout = 8 if cmd[0] == "import" else None
        return subprocess.run(cmd, env=self.env, check=check, capture_output=True, text=True, timeout=timeout)

    def xdo(self, *args):
        return self.run("xdotool", *map(str, args))

    def accessible_controls(self, *args):
        pid = str(self.app.pid) if self.app is not None else self.xdo("getwindowpid", self.window).stdout.strip()
        result = self.run("/usr/bin/python3", "scripts/accessible-controls.py", pid, *args, check=False)
        assert result.returncode == 0, result.stderr
        return result.stdout

    def press_button(self, name):
        until(f"{self.name}: accessible button {name}", lambda: self.accessible_controls("--press-if-present", name).strip() == "pressed")

    def filter_sessions(self, name, current="All"):
        self.press_button("Show: " + current)
        self.press_button(name)
        self.button_bounds("Show: " + name)

    def press_checkbox(self, name):
        until(f"{self.name}: checkbox {name}", lambda: self.accessible_controls("--press-checkbox", name).strip() == "pressed")

    def checkbox_bounds(self, label):
        return json.loads(until(label, lambda: self.accessible_controls("--checkbox-bounds", label).strip()))

    def switch_bounds(self, label, checked, timeout=35):
        def find():
            state = json.loads(self.accessible_controls("--switches")).get(label)
            if state and state["pressed"] == checked and state["enabled"] and state["action"]:
                return state["bounds"]
        return until(f"{self.name}: {label} switched {'on' if checked else 'off'}", find, timeout)

    def edit_marker(self, left, right):
        def find():
            for label in json.loads(self.accessible_controls()):
                if label.startswith("Edited at ") or label == "Click to view edits":
                    bounds = self.accessible_controls("--bounds", label, str(left), str(right)).strip()
                    if bounds:
                        return json.loads(bounds)
        return until("inline edited marker", find)

    def enable_device_tools(self):
        self.open_settings()
        self.press_button("Preferences")
        self.press_button("Developer mode on this device: off")
        self.button_bounds("Use account developer mode")
        self.press_button("Back to chat")

    def edit_device_only(self, key, value, expected, invalid=None, error_word="listed"):
        self.edit_setting(key, "Device", value, expected, ("Device",), invalid, error_word)

    def edit_setting(self, key, scope, value, expected, editors=("Device", "Account"), invalid=None, error_word="listed", expected_room=None):
        self.press_button("Quick settings")
        self.press_button("Developer tools")
        self.press_button("Settings explorer")
        self.press_button(key)
        self.button_bounds("Edit " + scope)
        assert {name for name in json.loads(self.accessible_controls()) if name.startswith("Edit ")} == {"Edit " + name for name in editors}
        self.press_button("Edit " + scope)
        def save(choice):
            self.click("JSON", dy=34)
            self.xdo("key", "ctrl+a", "type", json.dumps(choice))
            self.press_button("Save setting value")
        if invalid is not None:
            save(invalid)
            self.see(error_word)
        save(value)
        try:
            self.button_bounds("Edit " + scope)
        except AssertionError:
            print("Explorer after saving", key, self.accessible_controls("--text"), flush=True)
            self.run("import", "-window", self.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/setting-save-failure.png")
            raise
        def shows(prefix, choice):
            statuses = json.loads(self.accessible_controls("--status"))
            if isinstance(choice, (dict, list)):
                return any(json.loads(text.removeprefix(prefix)) == choice
                           for text in statuses if text.startswith(prefix))
            return prefix + str(choice) in statuses
        until(key + " effective choice", lambda: shows("Value: ", expected))
        if expected_room is not None:
            until(key + " room choice", lambda: shows("Value in this room: ", expected_room))
        self.press_button("Close")

    def open_room_threads(self):
        # A reply arriving during lookup can change the header's unread label.
        def find_header():
            for name in json.loads(self.accessible_controls()):
                if name == "Threads" or name.startswith("Threads: "):
                    bounds = self.accessible_controls("--bounds", name, "440", "1120").strip()
                    if bounds and json.loads(bounds)[1] < 64:
                        return json.loads(bounds)
        x, y, w, h = until("room threads button", find_header)
        self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2, "click", 1)

    def see_thread_preview(self, text):
        # Isolate the small reply text from the count and sender avatar.
        until(f"thread list preview: {text}", lambda: text in " ".join(
            w["text"] for w in self.words(enlarged=True, region=(942, 1120))))

    def composer_menu(self, thread=False, first="Voice message"):
        label = "More thread reply options" if thread else "More message options"
        x, y, w, h = self.button_bounds(label)
        assert (w, h) == (26, 26), (label, x, y, w, h)
        self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2, "click", 1)
        self.button_bounds(first)

    def close_composer_menu(self):
        self.xdo("key", "Escape")
        until("closed composer menu", lambda: "Voice message" not in json.loads(self.accessible_controls()), timeout=6)

    def click_attachment(self, thread=False):
        name = "Attach a file to thread" if thread else "Attach a file"
        self.button_bounds("Choose thread emoji" if thread else "Choose room emoji")
        direct = name in json.loads(self.accessible_controls())
        if not direct:
            self.composer_menu(thread, name)
        x, y, w, h = self.button_bounds(name)
        if direct:
            assert (w, h) == (26, 26), (name, w, h)
        else:
            assert w >= 180 and h >= 38, (name, w, h)
        self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2, "click", 1)

    def drop_file(self, path, thread=False):
        process = subprocess.Popen(["/usr/bin/python3", __file__, "--drag-source", str(path)], env=self.env)
        try:
            source = until("drag source window", lambda: self.run("xdotool", "search", "--onlyvisible",
                           "--name", "^Drag fixture file$", check=False).stdout.strip())
            x = 940 if thread else 600
            self.xdo("windowmove", source, 40, 110, "windowactivate", "--sync", source)
            self.xdo("mousemove", "--window", source, 60, 25, "mousedown", 1,
                      "mousemove", "--window", source, 90, 25, "sleep", "0.2",
                      "mousemove", "--window", self.window, x, 400, "sleep", "0.3",
                      "mousemove", "--window", self.window, x + 30, 400, "sleep", "0.3", "mouseup", 1)
            self.see(path.name, left=800 if thread else 440, right=1120 if thread else 800)
        finally:
            stop(process)
            self.xdo("windowactivate", "--sync", self.window)

    def apply_and_restart(self, button=None):
        old_pid = self.xdo("getwindowpid", self.window).stdout.strip()
        if button:
            self.press_button(button)
        else:
            self.click("Apply", buttons=True)
        if self.app is not None:
            assert self.app.wait(timeout=15) == 0
            self.app = None

        def replacement():
            for window in self.run("xdotool", "search", "--onlyvisible", "--class", "^chatrix$", check=False).stdout.split():
                pid = self.run("xdotool", "getwindowpid", window, check=False).stdout.strip()
                if pid.isdigit() and pid != old_pid:
                    return window, int(pid)

        self.window, pid = until("restarted Chatrix window", replacement)
        handle = os.pidfd_open(pid)
        self.cleanup.callback(os.close, handle)
        def close():
            try:
                signal.pidfd_send_signal(handle, signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.cleanup.callback(close)
        self.xdo("windowactivate", "--sync", self.window)

    def words(self, buttons=False, member_list=False, enlarged=False, region=None):
        if self.app is not None:
            assert self.app.poll() is None, f"{self.name}: Chatrix exited {self.app.returncode}"
        image = subprocess.check_output(["import", "-window", self.window, "png:-"], env=self.env, timeout=8)
        if region:
            left, right = region
            image = subprocess.run(["convert", "png:-", "-crop", f"{right-left}x900+{left}+0", "+repage", "png:-"],
                                   input=image, capture_output=True, check=True).stdout
        if member_list:
            x = self.member_text_x()
            image = subprocess.run(["convert", "png:-", "-crop", f"{1120-x}x650+{x}+90", "+repage",
                                    "-resize", "200%", "png:-"], input=image, capture_output=True, check=True).stdout
        if buttons:
            background = [] if member_list or enlarged else ["-fill", "black", "-draw", "color 0,0 floodfill"]
            scale = ["-resize", "200%"] if enlarged else []
            image = subprocess.run(["convert", "png:-", *background, *scale, "-colorspace", "gray",
                                    "-threshold", "65%" if enlarged else "55%", "-negate", "-depth", "8", "PNG24:-"],
                                   input=image, capture_output=True, check=True).stdout
        elif enlarged:
            image = subprocess.run(["convert", "png:-", "-resize", "200%", "png:-"],
                                   input=image, capture_output=True, check=True).stdout
        result = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "6" if member_list else "11", "tsv"], input=image,
                                capture_output=True, check=True)
        rows = [row for row in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t",
                                              quoting=csv.QUOTE_NONE) if row["text"]]
        if enlarged:
            for row in rows:
                for metric in ("left", "top", "width", "height"):
                    row[metric] = str(int(row[metric]) // 2)
        if region:
            for row in rows:
                row["left"] = str(int(row["left"]) + region[0])
        return rows

    def color_area(self, color, crop=None):
        image = subprocess.check_output(["import", "-window", self.window, "png:-"], env=self.env)
        region = ["-crop", crop, "+repage"] if crop else []
        pixels = subprocess.run(["convert", "png:-", *region, "-depth", "8", "rgb:-"], input=image,
                                capture_output=True, check=True).stdout
        return pixels.count(bytes(color))

    def swatch(self, color):
        return self.color_area(color) >= 250

    def word_ink(self, word, color, left, right):
        bounds = self.see(word, left=left, right=right)
        crop = "{width}x{height}+{left}+{top}".format(**bounds)
        return self.text_ink(color, crop)

    def text_ink(self, color, crop):
        pixels = subprocess.check_output(["import", "-window", self.window, "-crop", crop, "-depth", "8", "rgb:-"], env=self.env)
        return sum(max(abs(channel-target) for channel, target in zip(pixel, color)) <= 10
                   for pixel in zip(pixels[::3], pixels[1::3], pixels[2::3])) >= 5

    def see(self, word, buttons=False, left=0, right=None):
        visible = []
        def locate():
            nonlocal visible
            for contrast, enlarged in ((buttons, False), (not buttons, False), (True, True)):
                rows = self.words(contrast, enlarged=enlarged)
                if not contrast and not enlarged:
                    visible = rows
                for row in rows:
                    x = int(row["left"])
                    if left <= x and (right is None or x < right) and row["text"].casefold().strip().strip("#.,:…") == word.casefold():
                        return row
            if right:
                return next((row for row in self.words(region=(left, right)) if
                             row["text"].casefold().strip().strip("#.,:…") == word.casefold()), None)
        try:
            return until(f"{self.name}: {word}", locate)
        except AssertionError as error:
            if self.app is not None and self.app.poll() is not None:
                raise
            artifact = Path(os.environ.get("CHATRIX_TEST_ARTIFACTS", tempfile.gettempdir())) / f"chatrix-{self.name}-failure.png"
            try:
                self.run("import", "-window", self.window, str(artifact))
                print(f"Failure screenshot: {artifact}", flush=True)
            except (OSError, subprocess.SubprocessError) as failure:
                print("Failure screenshot unavailable:", failure, flush=True)
            error.add_note("Visible: " + " ".join(r["text"] for r in visible))
            raise

    def click(self, word, dy=0, buttons=False, left=0, right=None):
        if (right is not None and right <= 70) or (word == "Close" and left >= 700):
            # Resolve icon controls through accessibility, then click them.
            right = right or 1120
            x, y, w, h = self.button_bounds(word, left, right)
            assert left <= x < right, (word, x, right)
            self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2 + dy, "click", 1)
            return
        row = self.see(word, buttons, left, right)
        self.xdo("mousemove", "--window", self.window, int(row["left"]) + int(row["width"]) // 2,
                  int(row["top"]) + int(row["height"]) // 2 + dy, "click", 1)

    def button_bounds(self, label, left=0, right=None):
        region = () if right is None else (str(left), str(right))
        bounds = until(label, lambda: self.accessible_controls("--bounds", label, *region).strip())
        return json.loads(bounds)

    def focus_button(self, label):
        until("focus " + label, lambda: self.accessible_controls("--focus-if-present", label).strip() == "focused")
        until("focused " + label, lambda: label in json.loads(self.accessible_controls("--focused")))

    def check_focused_text(self, expected):
        def copy():
            self.xdo("key", "ctrl+a", "ctrl+c")
            return self.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == expected
        try:
            until("focused editor containing " + expected, copy, 8)
        except AssertionError:
            print("Focus:", self.accessible_controls("--focused"), "Clipboard:",
                  repr(self.run("xclip", "-selection", "clipboard", "-o", check=False).stdout), flush=True)
            self.run("import", "-window", self.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/restored-focus.png")
            raise

    def media_tool(self, x, y, action, *, thread=False, can_hide=False):
        self.xdo("mousemove", "--window", self.window, x, y)
        left = 800 if thread else 440
        try:
            download = self.button_bounds("Download", left, 1120)
            assert download[2:] == [28, 28], download
            if can_hide:
                hide = self.button_bounds("Hide", left, 1120)
                assert hide == [download[0] - 36, *download[1:]], (hide, download)
            else:
                assert "Hide" not in json.loads(self.accessible_controls())
            bx, by, w, h = self.button_bounds(action, left, 1120)
            self.xdo("mousemove", "--window", self.window, bx + w // 2, by + h // 2, "click", 1)
        except AssertionError:
            self.run("import", "-window", self.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/media-toolbar.png")
            print(action, x, y, self.accessible_controls(), flush=True)
            raise

    def open_settings(self):
        self.button_bounds("Quick settings")
        self.xdo("key", "ctrl+comma")
        self.button_bounds("Appearance")

    def click_settings_button(self, label):
        def visible():
            x, y, w, h = self.button_bounds(label)
            if 140 <= y and y + h <= 708:
                return x + w // 2, y + h // 2
            self.xdo("mousemove", "--window", self.window, x + 5, 490, "click", 5 if y >= 140 else 4)
        point = until("scroll to " + label, visible)
        self.xdo("mousemove", "--window", self.window, *point, "click", 1)

    def open_directory(self):
        self.press_button("Room Options")
        self.press_button("Manage rooms and invitations")
        self.button_bounds("Search public rooms")

    def space_menu(self, action):
        self.press_button("Open space menu")
        self.press_button(action)

    def all_rooms(self):
        x, y, w, h = self.button_bounds("Home", 0, 182)
        self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2, "click", 3)
        self.press_button("All rooms")
        until("Home menu closed", lambda: "All rooms" not in json.loads(self.accessible_controls()))

    def sign_in(self, user=None, server=SERVER):
        self.click("Homeserver", 30)
        self.xdo("type", server)
        self.click("Matrix", 30)
        self.xdo("type", user or self.name)
        self.click("Password", 30)
        self.xdo("type", "chatrix-test-password")
        self.xdo("key", "Return")
        if sys.argv[1:] in (["--space-level"], ["--upgrade-level"], ["--address-level"], ["--privacy-levels"], ["--profile-levels"], ["--redaction-levels"], ["--unban-permissions"], ["--privileged-picker"], ["--permission-defaults"], ["--acl-level"], ["--notify-level"], ["--widget-level"], ["--message-levels"], ["--invite-level"]):
            # The sections announcement can obscure the workshop title.
            self.button_bounds("Room info: Encrypted workshop")
        else:
            self.see("Encrypted")

    def login(self, user=None, server=SERVER):
        self.sign_in(user, server)
        self.open_room_people()
        self.button_bounds("Back to room info")
        # Use the same fixed theme for screenshots, regardless of the desktop
        # portal's reported system appearance. Exercise both choices in the UI.
        self.open_settings()
        self.press_button("Appearance")
        self.click("Match")
        self.click("Light")
        until("light window background", lambda: self.corner() == "ffffff")
        if sys.argv[1:] == ["--reference"]:
            self.click("chat")
            until("Alice's light fallback avatar", lambda: self.color_area((241, 239, 255), "68x54+0+0") > 500)
            self.open_settings()
            self.press_button("Appearance")
        self.click("Dark")
        until("dark window background", lambda: self.corner() == "101317")
        self.click("chat")
        self.button_bounds("Back to room info")
        assert self.corner() == "101317"
        # Like the Element fixture, clear the first-run card before exercising
        # the header or a Home form underneath it.
        dismiss = "Dismiss sections announcement"
        if sys.argv[1:] != ["--sections"] and dismiss in json.loads(self.accessible_controls()):
            self.press_button(dismiss)
            until("sections card closed", lambda: dismiss not in json.loads(self.accessible_controls()))

    def corner(self):
        pixel = subprocess.check_output(["import", "-window", self.window, "-crop", "1x1+2+2",
                                         "-depth", "8", "rgb:-"], env=self.env)
        return pixel[:3].hex()

    def type_message(self, body, left=0, right=None):
        x, y, w, h = self.button_bounds("Send" if left >= 800 else "Send message", left, right)
        # Side chat places Emoji and More between the field and the round Send button.
        if w == h == 32:
            x = self.button_bounds("Choose room emoji")[0]
        self.xdo("mousemove", "--window", self.window, x - 45, y + h // 2, "click", 1, "type", body)

    def type_room_draft(self, body):
        self.type_message(body)

    def send(self, body):
        self.type_message(body)
        self.xdo("key", "Return")

    def room_notification_menu(self, name, title):
        row = self.see(name, left=70, right=438)
        self.xdo("mousemove", "--window", self.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        self.press_button("Notifications for " + title)

    def session(self):
        return json.loads((self.data / "session.json").read_text())

    def selected(self):
        return json.loads((self.data / self.session()["store"] / "selection.json").read_text())["room"]

    def open_member(self, name):
        x, y, w, h = self.button_bounds("View member profile: " + name)
        self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2, "click", 1)
        self.button_bounds("Close profile")

    def open_room_people(self):
        self.press_button("Room info")
        self.click_room_action("People")

    def click_room_action(self, name):
        x, y, w, h = self.button_bounds(name, 710, 1120)
        if y < 64 or y + h > 740:
            self.xdo("mousemove", "--window", self.window, x + w // 2, 400,
                     "click", "--repeat", 10, "--delay", 25, 4 if y < 64 else 5)
            x, y, w, h = self.button_bounds(name, 710, 1120)
        assert 64 <= y and y + h <= 740, (name, x, y, w, h)
        self.xdo("mousemove", "--window", self.window, x + w // 2, y + h // 2, "click", 1)

    def member_text_x(self):
        layout = json.loads((self.config / "layout.json").read_text())
        def nodes(node):
            yield node
            for child in node.get("children", []):
                yield from nodes(child)
        width = next(n["size"]["px"] for n in nodes(layout) if n["id"] == "members")
        return 1120 - width + 46

    def pick_file(self, path, save=False):
        def active_window():
            # Openbox briefly has no active window during the focus handoff.
            return self.run("xdotool", "getactivewindow", check=False).stdout.strip()

        def dialog():
            active = active_window()
            if active and active != self.window:
                return active
        try:
            picker = until("native file chooser", dialog)
        except AssertionError:
            print("\n".join(line for line in self.run("xwininfo", "-root", "-tree").stdout.splitlines()
                            if '"' in line), flush=True)
            raise AssertionError("Chooser failed; window shows: " + " ".join(r["text"] for r in self.words()))
        self.xdo("windowactivate", "--sync", picker)
        if path is None:
            self.xdo("key", "Escape")
            until("file chooser cancelled", lambda: active_window() == self.window)
            return
        if self.yad and not save:
            # A dialog opened over another desktop can extend below the screen
            # when GTK adds the location entry. Keep the OK button in view.
            self.xdo("windowmove", "--sync", picker, 40, 40)
            geometry = dict(line.split("=", 1) for line in
                            self.xdo("getwindowgeometry", "--shell", picker).stdout.splitlines())
            # YAD embeds a GtkFileChooserWidget. Focus the file list before
            # opening the location entry, then accept using the dialog button.
            width, height = int(geometry["WIDTH"]), int(geometry["HEIGHT"])
            self.xdo("mousemove", "--window", picker, width // 2, height // 3, "click", 1)
        self.xdo("key", "ctrl+l", "ctrl+a")
        self.xdo("type", str(path))
        if self.yad and not save:
            # GTK can resize the chooser after Ctrl+L. A completion popup can
            # also consume the first click on OK. Only retry on the same dialog.
            for attempt in range(2):
                if active_window() != picker:
                    break
                geometry = dict(line.split("=", 1) for line in
                                self.xdo("getwindowgeometry", "--shell", picker).stdout.splitlines())
                width, height = int(geometry["WIDTH"]), int(geometry["HEIGHT"])
                self.xdo("mousemove", "--window", picker, width - 54, height - 24, "click", 1)
                if not attempt:
                    try:
                        until("picker lost focus", lambda: active_window() != picker, timeout=2)
                    except AssertionError:
                        continue
                break
        else:
            self.xdo("key", "Return")
        try:
            until("file chooser closed", lambda: active_window() == self.window)
        except AssertionError:
            self.run("import", "-window", "root", str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "file-chooser-failure.png"))
            raise


with ExitStack() as cleanup:
    # GPUI restarts the running executable by path. Keep this build available
    # for the whole journey, even if a concurrent cargo build replaces it.
    binary_dir = cleanup.enter_context(tempfile.TemporaryDirectory(prefix="window-test-", dir=BUILD_BINARY.parent))
    BINARY = Path(binary_dir) / "chatrix"
    BINARY.hardlink_to(BUILD_BINARY)
    root = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="chatrix-windows-")))
    if sys.argv[1:] == ["--thread-read-all"]:
        from thread_read_all_journey import run
        run(Desktop("bob", root, cleanup), SERVER, new_session("Thread sender"), root, until)
        sys.exit(0)
    if sys.argv[1:] == ["--notify-replies"]:
        from notify_replies_journey import run
        bob = Desktop("bob", root, cleanup)
        daemon = subprocess.Popen(["dunst", "-config", str(root / "dunstrc")])
        cleanup.callback(stop, daemon)
        run(bob, SERVER, ROOM, root, until)
        sys.exit(0)
    if sys.argv[1:] in (["--mjolnir"], ["--element-mjolnir"], ["--bridges"]):
        config = root / ("bob" if sys.argv[1:] == ["--bridges"] else "alice") / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"show_labs_settings": True}))
    if sys.argv[1:] == ["--leave-intent"]:
        from leave_intent_journey import run
        # Stop both sync loops before closing either proxy.
        proxies = cleanup.enter_context(ExitStack())
        bob = Desktop("bob", root, cleanup)
        alice = Desktop("alice", root, cleanup)
        try:
            run(bob, alice, SERVER, ROOM, until, proxies, new_session("Owner"))
        except Exception:
            for desktop in (alice, bob):
                if desktop.app.poll() is None:
                    print(desktop.name, desktop.accessible_controls("--text"), flush=True)
                    desktop.run("import", "-window", desktop.window,
                                os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/intent-{desktop.name}.png")
            raise
        sys.exit(0)
    if sys.argv[1:] == ["--leave-review"]:
        from leave_journey import chatrix
        alice = Desktop("alice", root, cleanup)
        try:
            chatrix(alice, SERVER, until, cleanup)
        except Exception:
            print(alice.accessible_controls("--text"), flush=True)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/leave-failure.png")
            raise
        sys.exit(0)
    if sys.argv[1:] == ["--room-tabs"]:
        from room_tabs_journey import run
        run(Desktop("alice", root, cleanup), ROOM, until)
        sys.exit(0)
    if sys.argv[1:] == ["--bridge-tabs"]:
        from bridge_tabs_journey import run
        config = root / "alice" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"features": {"feature_bridge_state": "enable"}}))
        alice = Desktop("alice", root, cleanup)
        try:
            run(alice, SERVER, until)
        except Exception:
            if alice.app and alice.app.poll() is None:
                print("Focus:", alice.accessible_controls("--focused"), "Tabs:", alice.accessible_controls("--tabs"))
                alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-failure.png")
            raise
        sys.exit(0)
    if sys.argv[1:] == ["--help-tabs"]:
        from help_tabs_journey import run
        run(lambda: Desktop("alice", root, cleanup), root, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--join-requests"]:
        from join_requests_journey import chatrix
        config = root / "bob" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"features": {"feature_ask_to_join": True}}))
        bob = Desktop("bob", root, cleanup)
        try:
            chatrix(bob, SERVER, until)
        except Exception:
            print(bob.accessible_controls("--text"), flush=True)
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-failure.png")
            raise
        sys.exit(0)
    if sys.argv[1:] == ["--directory-visibility"]:
        from directory_visibility_journey import run
        def desktop(name):
            config = root / name / "config"
            config.mkdir(parents=True)
            (config / "config.json").write_text(json.dumps({"features": {"feature_ask_to_join": True}}))
            return Desktop(name, root, cleanup)
        run(desktop, SERVER, ROOM, until, cleanup, new_session("Owner"))
        sys.exit(0)
    if sys.argv[1:] == ["--alias-validation"]:
        from alias_validation_journey import run
        run(Desktop("bob", root, cleanup), SERVER, ROOM, until, new_session("Owner"))
        sys.exit(0)
    if sys.argv[1:] in (["--room-settings"], ["--upgrade"], ["--requests"]):
        config = root / "alice" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"bug_report_endpoint_url": "local" if sys.argv[1:] == ["--upgrade"] else None,
                                                       "features": {"feature_ask_to_join": True}}))
    if sys.argv[1:] == ["--bandwidth"]:
        config = root / "alice" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"setting_defaults": {"lowBandwidth": True}}))
    if sys.argv[1:] == ["--grouped-notifications"]:
        config = root / "bob" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"features": {"feature_notification_settings2": True}}))
    if sys.argv[1:] == ["--directory-servers"]:
        config = root / "alice" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"room_directory": {
            "servers": ["chatrix.test", "configured.test", "configured.test"]}}))
    if sys.argv[1:] == ["--general-avatars"]:
        from general_avatar_journey import run
        run(Desktop("bob", root, cleanup), SERVER, ROOM, root, until, cleanup, new_session("Owner"))
        sys.exit(0)
    if sys.argv[1:] == ["--profile-retry"]:
        from profile_retry_journey import run
        run(Desktop("bob", root, cleanup), SERVER, ROOM, root, until, new_session("Owner"))
        sys.exit(0)
    alice = Desktop("alice", root, cleanup)
    if sys.argv[1:] == ["--security-tabs"]:
        from security_tabs_journey import run
        run(alice, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--conditional-tabs"]:
        from conditional_tabs_journey import run
        run(alice, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--encryption-tabs"]:
        from encryption_tabs_journey import run
        run(alice, lambda: Desktop("laptop", root, cleanup), SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--poll-tabs"]:
        from poll_tabs_journey import run
        run(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--notification-tabs"]:
        from notification_tabs_journey import run
        run(alice, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--room-alternatives"]:
        from room_alternatives_journey import run
        run(alice, SERVER, ROOM, until)
        sys.exit(0)
    if sys.argv[1:] == ["--message-source"]:
        from message_source_journey import run
        run(alice, Desktop("bob", root, cleanup), until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--pins"]:
        from pin_journey import run
        run(alice, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--first-send-recovery"]:
        from first_send_recovery_journey import run
        run(alice, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--draft-send-races"]:
        from draft_send_races_journey import run
        run(alice, SERVER, until, cleanup, new_session("Recipient"))
        sys.exit(0)
    if sys.argv[1:] == ["--room-loading"]:
        from room_loading_journey import run
        run(alice, SERVER, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--presence"]:
        from presence_journey import run
        run(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--send-timing"]:
        from send_timing_journey import run
        run(alice, lambda: Desktop("bob", root, cleanup), SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--debug-settings"]:
        from debug_settings_journey import run
        run(alice, lambda: Desktop("laptop", root, cleanup), SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--bandwidth"]:
        from bandwidth_journey import run
        run(alice, lambda name: Desktop(name, root, cleanup), SERVER, ROOM, until)
        sys.exit(0)
    if sys.argv[1:] == ["--guest"]:
        from guest_journey import run
        run(alice, SERVER, until, stop)
        sys.exit(0)
    if sys.argv[1:] == ["--guest-denied"]:
        from guest_journey import denied
        denied(alice, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--tray"]:
        from tray_journey import run
        run(alice, until, stop)
        sys.exit(0)
    if sys.argv[1:] == ["--session-push"]:
        from session_push_journey import run
        run(alice, SERVER, new_session, until, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--session-reminders"]:
        from session_reminder_journey import run
        run(alice, lambda name: Desktop(name, root, cleanup), until, SERVER, cleanup)
        sys.exit(0)
    if sys.argv[1:] == ["--graphics"]:
        alice.sign_in()
        if "Dismiss sections announcement" in json.loads(alice.accessible_controls()):
            alice.press_button("Dismiss sections announcement")
        x, y, _, h = json.loads(alice.accessible_controls("--bounds", "Send message"))
        alice.xdo("mousemove", "--window", alice.window, x - 40, y + h // 2, "click", 1, "type", "Graphicsdraft")
        def graphics(device):
            device.open_settings()
            device.press_button("Preferences")
        graphics(alice)
        alice.press_button("Enable hardware acceleration: on")
        until("acceleration off", lambda: "Enable hardware acceleration: off" in json.loads(alice.accessible_controls()))
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Graphicsdraft")
        graphics(alice)
        def renderer():
            return next((s for s in json.loads(alice.accessible_controls("--status"))
                         if s.startswith("Current renderer: ")), None)
        driver = until("active renderer in Preferences", renderer)
        assert driver.startswith("Current renderer: Software · ") and driver.split(" · ")[-1].strip(), driver
        laptop = Desktop("laptop", root, cleanup)
        laptop.sign_in("alice")
        graphics(laptop)
        laptop.button_bounds("Enable hardware acceleration: on")
        alice.press_button("Enable hardware acceleration: off")
        until("acceleration on", lambda: "Enable hardware acceleration: on" in json.loads(alice.accessible_controls()))
        alice.press_button("Back to chat")
        alice.see("Graphicsdraft")
        print("PASS: after disabling hardware acceleration and restarting, Preferences reported", driver,
              "and chat restored its draft. The other device kept acceleration enabled.", flush=True)
        alice.enable_device_tools()
        key = "Electron.enableHardwareAcceleration"
        alice.edit_setting(key, "Platform", False, "false", ("Platform",), invalid=1, error_word="true")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Graphicsdraft")
        graphics(alice)
        assert until("software renderer after explorer change", renderer).startswith("Current renderer: Software")
        alice.button_bounds("Enable hardware acceleration: off")
        alice.press_button("Back to chat")
        alice.edit_setting(key, "Platform", None, "true", ("Platform",))
        assert "hardwareAcceleration" not in json.loads((alice.data / "window.json").read_text())
        graphics(alice)
        alice.button_bounds("Enable hardware acceleration: on")
        print("PASS: the platform editor rejected a number. The software setting survived restart and reset removed the override in Preferences.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--startup"]:
        from startup_journey import run
        run(alice, root, until, stop)
        sys.exit(0)
    if sys.argv[1:] in (["--oauth"], ["--login-qr"]):
        from oauth_journey import run
        fresh = (lambda: Desktop("fresh", root, cleanup)) if sys.argv[1:] == ["--login-qr"] else None
        run(alice, root, cleanup, SERVER, until, fresh)
        sys.exit(0)
    if sys.argv[1:] == ["--discovery"]:
        from directory_journey import run
        run(alice, root, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] in (["--pairing-qr"], ["--manual-verification"]):
        from identity_journey import enable_recovery, scroll_settings
        alice.login()
        enable_recovery(alice)
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        new_device = laptop.session()["session"]["device_id"]
        if sys.argv[1:] == ["--manual-verification"]:
            laptop.open_settings()
            laptop.click("Encryption", buttons=True)
            laptop.click("fingerprint", buttons=True)
            fingerprint = laptop.run("xclip", "-selection", "clipboard", "-o").stdout
            laptop.press_button("Back to settings")
            laptop.press_button("Sessions")
            laptop.button_bounds("Verify session")
            session = laptop.session()["session"]
            user = session["user_id"]
            def signed():
                request = Request(SERVER + "/_matrix/client/v3/keys/query",
                                  json.dumps({"device_keys": {user: [new_device]}}).encode(),
                                  {"Authorization": "Bearer " + session["access_token"], "Content-Type": "application/json"})
                with urlopen(request) as response:
                    keys = json.load(response)
                device = keys["device_keys"][user][new_device]
                assert device["keys"]["ed25519:" + new_device] == fingerprint
                return bool(device["signatures"][user].keys() & keys["self_signing_keys"][user]["keys"].keys())
            def review(key):
                alice.send(f"/verify {new_device} {key}")
                alice.see("Compare")
            assert not signed()
            review(fingerprint)
            alice.press_button("Cancel")
            assert not signed()
            review(fingerprint[::-1])
            alice.press_button("Verify session")
            alice.see("match")
            assert not signed()
            alice.press_button("Cancel")
            review(fingerprint)
            alice.press_button("Verify session")
            alice.see("verified")
            until("device cross-signature on Synapse", signed)
            laptop.press_button("Refresh sessions")
            laptop.button_bounds("Verify session")
            laptop.press_button("Verify session")
            laptop.press_button("Verify with " + alice.session()["session"]["device_id"])
            laptop.press_button("Cancel verification")
            laptop.press_button("Back to sessions")
            alice.press_button("Close")
            review(fingerprint)
            alice.press_button("Verify session")
            alice.see("already")
            alice.press_button("Cancel")
            print("PASS: /verify cancellation and a wrong fingerprint left the second device unsigned. Confirming the fingerprint copied from Encryption published its cross-signature. A repeat showed it was already verified.", flush=True)
            fern = new_session("Fern")["device_id"]
            others = other_sessions(alice)
            assert {new_device, fern} <= others
            alice.open_settings()
            alice.press_button("Sessions")
            alice.button_bounds("Device details for Fern")
            assert session_ids(alice) == others, (others, session_ids(alice))
            assert not any(b.startswith(("Verify session ", "Pair by QR with ")) for b in json.loads(alice.accessible_controls()))
            assert session_ids(alice, "Current session: ") == {alice.session()["session"]["device_id"]}
            current = "All"
            for name, ids in (("Verified", {new_device}), ("Unverified", others - {new_device}), ("All", others)):
                alice.filter_sessions(name, current)
                current = name
                until(name + " filter", lambda: session_ids(alice) == ids)
                alice.press_checkbox("Select all shown")
                alice.press_button("Remove 1 session" if len(ids) == 1 else f"Remove {len(ids)} sessions")
                until(name + " review", lambda: session_ids(alice, "Sign out: ") == ids)
                alice.press_button("Cancel sign out")
                alice.press_checkbox("Deselect all")
                alice.checkbox_bounds("Select all shown")
                assert "Cancel selection" not in json.loads(alice.accessible_controls())
            print("PASS: Verified showed only the signed laptop. Unverified included Fern and excluded the laptop. Each sign-out review listed exactly the filtered IDs and Deselect all cleared them.", flush=True)
            sys.exit(0)
        alice.xdo("key", "ctrl+comma")
        laptop.xdo("key", "ctrl+comma")
        alice.press_button("Find my other devices")
        code_image = root / "verification.png"
        for cancel in (True, False):
            if not cancel:
                alice.press_button("Sessions")
            alice.press_button("Pair by QR with " + new_device)
            laptop.press_button("Accept verification request")
            alice.press_button("Show verification QR code")
            def capture_code():
                scroll_settings(alice, True)
                alice.run("import", "-window", alice.window, str(code_image))
                return subprocess.run(["zbarimg", "-q", str(code_image)], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL).returncode == 0
            try:
                until("scannable verification code on the first screen", capture_code)
            except AssertionError as error:
                raise AssertionError("No visible QR code; window shows: " + " ".join(w["text"] for w in alice.words())) from error
            laptop.press_button("Scan verification image")
            if cancel:
                laptop.pick_file(None)
                laptop.press_button("Scan verification image")
            laptop.pick_file(code_image)
            until("the other session has scanned the displayed code", lambda: "Yes, I scanned it" in json.loads(alice.accessible_controls()))
            alice.press_button("Cancel verification" if cancel else "Yes, I scanned it")
            for desktop in (alice, laptop):
                scroll_settings(desktop, True)
                desktop.see("cancelled" if cancel else "done")
        alice.press_button("Back to sessions")
        alice.checkbox_bounds("Select all shown")
        alice.filter_sessions("Verified")
        until("QR peer in Verified", lambda: session_ids(alice) == {new_device})
        laptop.press_button("Back to chat")
        laptop.xdo("key", "alt+F4")
        assert laptop.app.wait(timeout=15) == 0
        laptop.start()
        laptop.see("Encrypted", left=440)
        laptop.xdo("key", "ctrl+comma")
        laptop.see("Verified")
        assert laptop.session()["session"]["device_id"] == new_device
        print("PASS: two sessions negotiated QR verification. Cancelling the scan confirmation cancelled both sides. A new scan and explicit confirmation verified the same device across restart.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--managed-account"]:
        from managed_account_journey import run
        run(alice, root, cleanup, stop, until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--deactivate"]:
        from deactivation_journey import run
        for app, erase in ((alice, False), (Desktop("bob", root, cleanup), True)):
            app.login()
            run(app, SERVER, erase, until)
        sys.exit(0)
    if sys.argv[1:] == ["--avatars"]:
        alice.login()
        alice.click("DM", left=70, right=438)
        until("DM uses Bob's picture in the header", lambda: alice.color_area((42, 191, 206), "55x62+440+0") > 700)
        alice.press_button("Portrait gallery")
        alice.button_bounds("Room info: Portrait gallery")
        if "View member profile: portrait00" not in json.loads(alice.accessible_controls()):
            alice.open_room_people()
        alice.button_bounds("View member profile: portrait00", 800, 1120)
        until("first member pictures loaded", lambda: alice.color_area((42, 191, 206), "46x640+800+100") > 2500)
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            alice.focus_button("View member profile: alice")
            alice.xdo("key", "End")
            last_label = "View member profile: zinnia"
            until("End focused the last member", lambda: last_label in json.loads(alice.accessible_controls("--focused")))
            last = alice.button_bounds(last_label, 800, 1120)
            assert alice.color_area((183, 121, 67), "320x650+800+90") == 0
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        until("last member's picture arrived without moving the list",
              lambda: alice.color_area((183, 121, 67), f"32x32+817+{last[1]+12}") > 720)
        x, y, w, h = alice.button_bounds("View member profile: yarrow", 800, 1120)
        alice.xdo("mousemove", "--window", alice.window, x + 32, y + h // 2, "click", 1)
        alice.button_bounds("Close profile")
        # A real member with a missing MXC file still has a clickable profile and a fallback.
        palette = [(0,38,0), (0,27,78), (55,0,78), (34,0,106), (69,0,24), (71,0,0)]
        fallback = palette[sum(map(ord, "@yarrow:chatrix.test")) % len(palette)]
        until("broken profile photo uses Element fallback", lambda: alice.color_area(fallback) > 2400)
        print("PASS: the DM showed its partner's picture. People scrolled to the last member with Synapse paused, then loaded their picture in place. A broken picture opened the correct profile.", flush=True)
        alice.press_button("Back to People")
        assert alice.button_bounds(last_label, 800, 1120) == last
        alice.press_button("Portrait studio")
        alice.button_bounds("Room info: Portrait studio")
        alice.open_room_people()
        def people_status():
            return set(json.loads(alice.accessible_controls("--status")))
        until("19 joined members", lambda: "19 Members" in people_status())
        assert alice.button_bounds("Invite", 800, 1120)[2:] == [288, 36]
        alice.press_button("Invite")
        x, y, _, _ = alice.button_bounds("Find people", 800, 1120)
        alice.xdo("mousemove", "--window", alice.window, x + 24, y - 22, "click", 1, "type", "@bob:chatrix.test")
        alice.press_button("Send invitation")
        alice.see("sent", left=800)
        alice.press_button("Close")
        until("the pending invitation counted", lambda: "20 Members" in people_status())
        x, y, w, h = alice.button_bounds("Invite", 800, 1120)
        assert (w, h) == (36, 36), (x, y, w, h)
        alice.focus_button("View member profile: alice")
        alice.xdo("key", "End")
        until("invited Bob follows the joined members", lambda: "bob: Invited" in people_status())
        assert "View member profile: bob" in json.loads(alice.accessible_controls("--focused"))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/people-invited.png")
        alice.xdo("mousemove", "--window", alice.window, x - 60, y + h // 2, "click", 1, "type", "@bob:")
        until("filter found just the invitee", lambda: {"bob: Invited", "Results: 1"} <= people_status())
        alice.open_member("bob")
        jump = "Jump to read receipt"
        until("no receipt before joining", lambda: alice.accessible_controls("--can-press", jump).strip() == "false")
        alice.focus_button("Send message to bob")
        alice.xdo("key", "Down")
        until("Down skipped disabled receipt", lambda: "Share profile" in json.loads(alice.accessible_controls("--focused")))
        alice.press_button("Withdraw invitation")
        alice.button_bounds("Apply action")
        assert not {"Invite to this room", "Remove from room"} & set(json.loads(alice.accessible_controls()))
        base = SERVER + "/_matrix/client/v3/"
        headers = {"Content-Type":"application/json"}
        login = {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":"bob"}, "password":"chatrix-test-password"}
        with urlopen(Request(base + "login", json.dumps(login).encode(), headers)) as response:
            headers["Authorization"] = "Bearer " + json.load(response)["access_token"]
        with urlopen(Request(base + "join/" + quote(alice.selected(), safe=""), b"{}", headers)) as response:
            assert response.status == 200
        until("acceptance closed the withdrawal prompt", lambda:
              not {"Apply action", "Withdraw invitation"} & set(json.loads(alice.accessible_controls())))
        until("the join supplied an implicit receipt", lambda: alice.accessible_controls("--can-press", jump).strip() == "true")
        print("PASS: Down skipped the invitee's disabled Jump to read receipt. The action became available when Bob joined.", flush=True)
        alice.button_bounds("Remove from room")
        alice.press_button("Back to People")
        until("accepted invitation lost its badge", lambda: "bob: Invited" not in people_status() and "Results: 1" in people_status())
        alice.button_bounds("View member profile: bob", 800, 1120)
        alice.xdo("mousemove", "--window", alice.window, x - 60, y + h // 2, "click", 1)
        alice.xdo("key", "ctrl+a", "BackSpace")
        until("20 joined members", lambda: "20 Members" in people_status())
        alice.button_bounds("View member profile: bob", 800, 1120)
        print("PASS: inviting Bob moved People from 19 to 20 and exposed search. End reached his invitation. Acceptance closed the withdrawal prompt, kept the filter and moved Bob into the joined list.", flush=True)
        from third_party_invites_journey import run
        run(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--space-tree"]:
        from space_tree_journey import run
        alice.sign_in()
        run(alice, lambda: Desktop("laptop", root, cleanup), SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--link-previews"]:
        from link_preview_journey import run
        run(alice, lambda: Desktop("laptop", root, cleanup), until)
        sys.exit(0)
    def open_element(mode="--sections", **env):
        peer = subprocess.Popen(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                                 os.environ.get("PLAYWRIGHT_PYTHON", sys.executable),
                                 "scripts/capture-element.py", mode], env=dict(os.environ, **env))
        cleanup.callback(stop, peer)
        return peer

    if sys.argv[1:] == ["--effects"]:
        from effects_journey import run
        run(alice, SERVER, until, lambda name: Desktop(name, root, cleanup), open_element)
        sys.exit(0)
    if sys.argv[1:] == ["--timezone"]:
        from timezone_journey import run
        run(alice, lambda name: Desktop(name, root, cleanup), SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--language"]:
        from language_journey import run
        run(alice, lambda: Desktop("laptop", root, cleanup), SERVER, until, tied_sessions)
        sys.exit(0)
    if sys.argv[1:] == ["--spellcheck"]:
        from spelling_journey import run
        run(alice, lambda: Desktop("laptop", root, cleanup), until)
        sys.exit(0)
    if sys.argv[1:] == ["--spellcheck-thread"]:
        from spelling_journey import thread
        thread(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--spellcheck-dictionary"]:
        from spelling_journey import dictionary
        dictionary(alice, lambda: Desktop("laptop", root, cleanup), until)
        sys.exit(0)
    if sys.argv[1:] == ["--editor-menu"]:
        from editor_menu_journey import run
        run(alice, until)
        sys.exit(0)
    if sys.argv[1:] == ["--account-menu"]:
        from account_menu_journey import run
        run(alice, until)
        sys.exit(0)
    if sys.argv[1:] == ["--devtools"]:
        from devtools_journey import run
        run(alice, SERVER, until, lambda name: Desktop(name, root, cleanup))
        sys.exit(0)
    if sys.argv[1:] == ["--formatting"]:
        from formatting_journey import run
        run(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--preview-policy"]:
        from link_preview_journey import server_disabled
        server_disabled(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--sso"]:
        from sso_journey import sign_in
        sign_in(alice, root, until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--room-rows"]:
        from room_rows_journey import chatrix
        alice.login()
        chatrix(alice, Path(os.environ["CHATRIX_TEST_ARTIFACTS"]), until)
        sys.exit(0)
    if sys.argv[1:] == ["--visual"]:
        from visual_journey import capture_chatrix
        alice.login()
        capture_chatrix(alice, Path(os.environ["CHATRIX_TEST_ARTIFACTS"]), until)
        sys.exit(0)
    if sys.argv[1:] == ["--public-spaces"]:
        from public_spaces_journey import chatrix
        alice.login()
        chatrix(alice, SERVER, until, lambda: Desktop("laptop", root, cleanup))
        sys.exit(0)
    if sys.argv[1:] == ["--public-rooms"]:
        from public_rooms_journey import chatrix
        alice.login()
        chatrix(alice, SERVER, ROOM, until, lambda: Desktop("laptop", root, cleanup))
        sys.exit(0)
    if sys.argv[1:] in (["--registration"], ["--registration-token"]):
        from update_feed_fixture import ReleaseFeed
        feed = ReleaseFeed(cleanup, SERVER, "v99.1.0")
        if sys.argv[1] == "--registration":
            for key, hidden, available in (
                ("UIFeature.registration", "Create account", "Forgot password?"),
                ("UIFeature.passwordReset", "Forgot password?", "Create account"),
            ):
                alice.xdo("key", "alt+F4")
                assert alice.app.wait(timeout=15) == 0
                (alice.config / "config.json").write_text(json.dumps({"setting_defaults": {key:False}}))
                alice.start()
                alice.button_bounds("Sign in")
                assert hidden not in json.loads(alice.accessible_controls())
                alice.press_button(available)
                alice.press_button("Back to sign in")
                alice.button_bounds("Sign in with browser")
                assert hidden not in json.loads(alice.accessible_controls())
            print("PASS: disabling registration kept password reset available. Disabling password reset kept registration available. Both retained sign-in.", flush=True)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"update_feed_url":feed.url}))
        alice.start()
        alice.click("Create", buttons=True)
        alice.click("Homeserver", 28)
        alice.xdo("type", SERVER)
        alice.click("Continue", buttons=True)
        candidate = "amaranthgardenfern"
        alice.click("Username", 28)
        alice.xdo("type", "orchid")
        alice.click("Password", 28)
        alice.xdo("type", candidate)
        until("initial strong score", lambda: "Strong" in alice.accessible_controls("--status"))
        alice.click("Username", 28)
        alice.xdo("key", "ctrl+a", "type", candidate)
        until("score followed edited username", lambda: "Avoid words related to your account or app" in alice.accessible_controls("--status"))
        alice.press_button("Register")
        until("blocked username password", lambda: "Choose a stronger password" in alice.accessible_controls("--status"))
        assert not (alice.data / "session.json").exists()
        alice.click("Username", 28)
        alice.xdo("key", "ctrl+a", "type", "orchid")
        until("restored strong score", lambda: "Strong" in alice.accessible_controls("--status"))
        alice.press_button("Register")
        until("missing registration confirmation", lambda: "Repeat your new password" in alice.accessible_controls("--status"))
        alice.xdo("type", "Fig-flower-39")
        alice.xdo("key", "Return")
        until("registration mismatch", lambda: "Enter the same new password twice" in alice.accessible_controls("--status"))
        alice.click("Password", 28)
        alice.xdo("key", "ctrl+a", "type", "Fig-flower-39")
        alice.xdo("key", "Return")
        print("PASS: registration rescored the password after username edits, rejected a matching username and a mismatched confirmation, then accepted correction with Enter.", flush=True)
        if sys.argv[1] == "--registration-token":
            alice.click("Registration", 28)
            assert "Password strength" not in alice.accessible_controls("--status")
            alice.xdo("type", "wrong-token")
            alice.click("Continue", buttons=True)
            alice.see("Invalid")
            assert not (alice.data / "session.json").exists()
            alice.click("Registration", 28)
            alice.xdo("key", "ctrl+a")
            alice.xdo("type", "orchard")
            alice.click("Continue", buttons=True)
        saved = until("new device session", lambda: (alice.data / "session.json").exists() and alice.session())["session"]
        def whoami():
            with urlopen(Request(SERVER + "/_matrix/client/v3/account/whoami",
                                 headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})) as response:
                return json.load(response)
        assert whoami()["user_id"] == "@orchid:chatrix.test"
        alice.open_settings()
        alice.see("pairing")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.open_settings()
        alice.see("pairing")
        assert whoami()["device_id"] == saved["device_id"]
        assert feed.requests == []
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        registered = alice.data / alice.session()["store"] / "registered_at"
        registered.write_text(str(int(registered.read_text()) - 86401))
        alice.start()
        alice.click("Dismiss", buttons=True)
        assert feed.requests == [feed.tag]
        print("PASS: registration and restart made no automatic update request in the first 24 hours. An older registration received the release banner.", flush=True)
        print("PASS: created the Matrix account from a signed-out window and restored its device after restart", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--reference"]:
        output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
        def shot(name):
            alice.run("import", "-window", alice.window, str(output / f"chatrix-{name}.png"))
        alice.login()
        until("Matrix room image", lambda: alice.swatch((237, 74, 163)))
        until("Matrix member avatar", lambda: alice.swatch((42, 191, 206)))
        until("Alice's dark fallback avatar", lambda: alice.color_area((34, 0, 106), "68x54+0+0") > 500)
        alice.type_message("WelcomeDraft")
        alice.xdo("key", "ctrl+alt+h")
        alice.see("Welcome", left=440)
        alice.see("Public", left=440)
        assert not alice.selected()
        shot("home")
        alice.click("Explore", left=440)
        alice.see("public", left=68, right=440)
        alice.click("Back", left=68, right=440)
        alice.click("Direct", left=440)
        alice.see("Find", left=440)
        alice.xdo("type", "bob")
        alice.xdo("key", "Return")
        alice.click("@bob:chatrix.test", left=440)
        alice.see("DM", left=440)
        alice.xdo("key", "ctrl+alt+h")
        alice.see("Welcome", left=440)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Welcome", left=440)
        alice.click("Lab", right=68)
        alice.click("Encrypted", left=68, right=440)
        alice.see("WelcomeDraft", left=440)
        # The workshop restores People. The summary must fit beside it.
        alice.button_bounds("Back to room info", 800, 1120)
        x, _, w, _ = alice.button_bounds("Expand")
        assert 440 <= x and x + w <= 800, (x, w)
        alice.press_button("Expand")
        alice.press_button("Collapse")
        alice.press_button("Close")
        alice.see("Today", left=440)
        alice.see("joined", left=440)
        alice.see("Encryption", left=440)
        alice.see("verify", left=440)
        alice.see("configured", left=440)
        alice.click("Expand", left=440)
        alice.see("permissions", left=440)
        alice.click("Collapse", left=440)
        alice.see("Expand", left=440)
        shot("room")
        def button_bounds(name):
            return json.loads(alice.accessible_controls("--bounds", name))
        space_x, space_y, space_w, space_h = button_bounds("Invite to Lab")
        room_x, room_y, room_w, room_h = button_bounds("Invite to just this room")
        assert space_y == room_y and space_x + space_w <= room_x and min(room_w, room_h, space_w, space_h) > 0
        print(f"Invite button bounds within window: space {(space_x, space_y, space_w, space_h)}, "
              f"room {(room_x, room_y, room_w, room_h)}", flush=True)
        alice.xdo("mousemove", "--window", alice.window, room_x + room_w // 2, room_y + room_h // 2, "click", 1)
        alice.see("Encrypted", left=440)
        alice.see("Find", left=440)
        alice.click("Close", left=440)
        alice.press_button("Invite to Lab")
        alice.see("Lab", left=440)
        alice.see("Find", left=440)
        alice.click("Close", left=440)
        alice.press_button("Add a topic")
        alice.see("General", buttons=True)
        alice.xdo("type", "CancelledTopic")
        alice.see("CancelledTopic")
        alice.press_button("Cancel")
        alice.press_button("Back to chat")
        alice.button_bounds("Add a topic")
        alice.press_button("Room info: Encrypted workshop")
        alice.button_bounds("Pinned messages", 800, 1120)
        until("room security badges", lambda:
              {"Encrypted", "New members see history"} <= set(json.loads(alice.accessible_controls("--status"))))
        alice.button_bounds("Add topic", 800, 1120)
        shot("details")
        alice.press_button("Add topic")
        alice.see("General", buttons=True)
        alice.xdo("type", "Orchids and other spring flowers from the workshop. Bring a pot and a label for your Camellia")
        alice.see("Camellia")
        alice.press_button("Save changes")
        until("topic saved", lambda: "Save changes" not in json.loads(alice.accessible_controls()))
        alice.press_button("Back to chat")
        alice.see("Orchids", left=800)
        alice.see("Camellia", left=800)
        before = alice.button_bounds("Favourite", 800, 1120)[1]
        alice.click_room_action("Collapse room topic")
        alice.button_bounds("Expand room topic")
        shot("details-collapsed")
        # The timeline introduction still offers Edit topic.
        assert not alice.accessible_controls("--bounds", "Edit topic", "800", "1120").strip()
        assert not any("Camellia" in w["text"] for w in alice.words(region=(800, 1120)))
        assert alice.button_bounds("Favourite", 800, 1120)[1] <= before - 45
        alice.press_button("Expand room topic")
        alice.see("Camellia", left=800)
        assert alice.button_bounds("Favourite", 800, 1120)[1] == before
        print("PASS: collapsing the room topic hid the last line and Edit. Expanding restored both and the menu position.", flush=True)
        alice.press_button("Edit topic")
        alice.see("General", buttons=True)
        alice.xdo("key", "ctrl+a", "type", "Irises")
        alice.see("Irises")
        alice.press_button("Save changes")
        until("topic replaced", lambda: "Save changes" not in json.loads(alice.accessible_controls()))
        alice.press_button("Back to chat")
        alice.see("Irises", left=800)
        alice.see("WelcomeDraft", left=440)
        print("PASS: Add a topic focused the editor and Cancel discarded typing. Room info focused the same field for Add and Edit. The room draft survived both saves.", flush=True)
        alice.xdo("mousemove", "--window", alice.window, 475, 32, "click", 1)
        alice.see("General", buttons=True)
        alice.click("chat", buttons=True)
        alice.see("Pinned", left=800)
        alice.click("People", left=800)
        alice.open_member("bob")
        shot("profile")
        alice.press_button("Close profile")
        alice.open_settings()
        alice.see("pairing")
        shot("settings")
        alice.click("chat")
        alice.xdo("key", "ctrl+alt+h")
        alice.click("Group", left=440)
        alice.xdo("type", "Greenhouse")
        alice.xdo("key", "Return")
        alice.see("Greenhouse", left=440)
        created = alice.selected()
        assert created and created != ROOM
        credentials = {"Authorization": "Bearer " + alice.session()["session"]["access_token"]}
        state = SERVER + "/_matrix/client/v3/rooms/" + quote(created, safe="") + "/state/"
        for kind, key, value in [("m.room.encryption", "algorithm", "m.megolm.v1.aes-sha2"),
                                 ("m.room.join_rules", "join_rule", "invite")]:
            with urlopen(Request(state + kind, headers=credentials)) as response:
                assert json.load(response)[key] == value
        print("PASS: Home survived restart, opened the public directory and Bob's DM, and created a private encrypted group. Returning to the workshop restored its draft.", flush=True)
        print("Captured Chatrix room, details, profile and settings:", output, flush=True)
        sys.exit(0)
    if sys.argv[1:] in (["--account"], ["--creation-policy"]):
        from room_creation_journey import run as check_creation
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        requests = []
        homeserver = SERVER
        if sys.argv[1:] == ["--creation-policy"]:
            from room_creation_journey import partial_creation_sync
            homeserver, withheld = partial_creation_sync(SERVER, cleanup)
        policy = {"im.vector.riot.e2ee": {"force_disable": True}} if sys.argv[1:] == ["--creation-policy"] else {
            "io.element.e2ee": {"force_disable": True}, "im.vector.riot.e2ee": {"force_disable": False}}
        class Discovery(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                if self.path != "/.well-known/matrix/client":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"m.homeserver": {"base_url": homeserver},
                                             "m.identity_server": {"base_url": "https://directory.example.org"}, **policy}).encode())
        def discovery_login(app):
            with ThreadingHTTPServer(("127.0.0.1", 0), Discovery) as discovery:
                worker = Thread(target=discovery.serve_forever, daemon=True)
                worker.start()
                try:
                    app.login("alice", server=f"http://127.0.0.1:{discovery.server_port}")
                finally:
                    discovery.shutdown()
                    worker.join()
        discovery_login(alice)
        saved = alice.session()
        assert requests == ["/.well-known/matrix/client"] and saved["server"].rstrip("/") == homeserver
        if sys.argv[1:] == ["--creation-policy"]:
            check_creation(alice, SERVER, ROOM, True, until, withheld)
            sys.exit(0)
        def discovered_identity():
            alice.open_settings()
            alice.press_button("Help & About")
            alice.see("https://directory.example.org")
            alice.press_button("Back to chat")
        def discovery_policy(app, locked=True):
            app.all_rooms()
            app.click("DM", left=70, right=438)
            app.button_bounds("View profile: bob")
            until("unencrypted composer", lambda: "Messages in this room are not end-to-end encrypted"
                  in json.loads(app.accessible_controls("--status")))
            assert "Enable encryption in settings" not in json.loads(app.accessible_controls())
            assert not any(w["text"] == "without" for w in app.words() if int(w["left"]) >= 440)
            app.press_button("Open room settings")
            app.press_button("Security & Privacy")
            if locked:
                app.see("requires")
                assert "Enable encryption" not in json.loads(app.accessible_controls())
            else:
                app.button_bounds("Enable encryption")
            app.press_button("Back to chat")
            app.click("Encrypted", left=70, right=438)
        discovered_identity()
        discovery_policy(alice)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Encrypted")
        assert alice.session()["session"]["device_id"] == saved["session"]["device_id"]
        discovered_identity()
        discovery_policy(alice)
        policy = {"io.element.e2ee": {"default": False}}
        laptop = Desktop("laptop", root, cleanup)
        discovery_login(laptop)
        discovery_policy(laptop, locked=False)
        other_device = laptop.session()["session"]
        laptop.xdo("key", "alt+F4")
        assert laptop.app.wait(timeout=15) == 0
        print("PASS: force_disable and default false both suppressed the private-room introduction warning. The composer still indicated plaintext. Only default false allowed enabling encryption.", flush=True)
        headers = {"Authorization":"Bearer " + saved["session"]["access_token"]}
        def ciphertext():
            path = "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/messages?dir=b&limit=10"
            with urlopen(Request(SERVER + path, headers=headers), timeout=10) as response:
                return {e["event_id"] for e in json.load(response)["chunk"] if
                        e["type"] == "m.room.encrypted" and e["sender"] == saved["session"]["user_id"]}
        before_send = ciphertext()
        alice.send("Fennel")
        until("Alice's new encrypted workshop event", lambda: ciphertext() - before_send)
        print("PASS: the owner's unencrypted DM retained the discovered encryption lock after an offline discovery restart. The previously encrypted workshop still sent ciphertext.", flush=True)
        print("PASS: login followed homeserver discovery and restored the same device after discovery went offline", flush=True)
        check_creation(alice, SERVER, ROOM, False, until)
        endpoint = SERVER + "/_matrix/client/v3/user/" + quote(other_device["user_id"], safe="") + "/account_data/m.identity_server"
        headers = {"Authorization":"Bearer " + other_device["access_token"], "Content-Type":"application/json"}
        def account_directory():
            with urlopen(Request(endpoint, headers=headers)) as response:
                return json.load(response)
        def open_discovery():
            alice.open_settings()
            alice.click("Privacy", buttons=True)
            until("private room encryption policy warning", lambda:
                  "Your server admin has disabled end-to-end encryption by default" in alice.accessible_controls("--status"))
            alice.click_settings_button("Discovery")
        open_discovery()
        alice.see("https://directory.example.org")
        alice.click("Disconnect", buttons=True)
        alice.button_bounds("Confirm disconnect")
        assert not json.loads(alice.accessible_controls("--tabs"))
        second_url = "https://contacts.example.net"
        content = {"base_url":second_url, "x.unrelated":"keep"}
        with urlopen(Request(endpoint, json.dumps(content).encode(), headers, method="PUT")):
            pass
        alice.see(second_url)
        alice.button_bounds("Disconnect identity server")
        assert "Confirm disconnect" not in json.loads(alice.accessible_controls())
        alice.click("Disconnect", buttons=True)
        alice.click("Cancel", buttons=True)
        until("Discovery back button focused", lambda: "Back to Security & Privacy" in json.loads(alice.accessible_controls("--focused")))
        assert [name for name, selected, *_ in json.loads(alice.accessible_controls("--tabs")) if selected] == ["Security & Privacy"]
        assert account_directory() == content
        alice.click("Disconnect", buttons=True)
        alice.click("Confirm", buttons=True)
        alice.see("connected")
        assert account_directory() == {**content, "base_url":None}
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Encrypted")
        open_discovery()
        alice.see("connected")
        alice.click("Back", buttons=True)
        alice.press_button("Back to chat")
        print("PASS: Discovery followed a second device's change during confirmation. Cancelling kept the directory; disconnect wrote an explicit opt-out that survived restart and preserved unrelated account data.", flush=True)
    elif sys.argv[1:] == ["--avatar-commands"]:
        from avatar_commands_journey import run
        bob = Desktop("bob", root, cleanup)
        bob.login()
        run(alice, bob, SERVER, root, until, cleanup)
        sys.exit(0)
    elif sys.argv[1:] == ["--integration-provisioning"]:
        from integration_provisioning_journey import discovered_login
        discovered_login(alice, SERVER)
    elif sys.argv[1:] == ["--polls"]:
        from poll_journey import check_paging
        check_paging(alice, SERVER, cleanup, until)
    elif sys.argv[1:] == ["--role-order"]:
        from role_order_journey import chatrix
        chatrix(alice, Desktop("bob", root, cleanup), SERVER, ROOM, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--privacy-levels"]:
        from privacy_levels_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--profile-levels"]:
        from profile_levels_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, ROOM, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--permission-defaults"]:
        from permission_defaults_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--upgrade-level"]:
        from upgrade_level_journey import run
        bob = Desktop("bob", root, cleanup)
        try:
            run(alice, bob, SERVER, root, until)
        except Exception:
            print(bob.accessible_controls("--text"), flush=True)
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/bob-failure.png")
            raise
        sys.exit(0)
    elif sys.argv[1:] == ["--address-level"]:
        from address_level_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--acl-level"]:
        from acl_level_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--widget-level"]:
        from widget_level_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--message-levels"]:
        from message_levels_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--space-level"]:
        from space_level_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--invite-level"]:
        from invite_level_journey import run
        config = root / "bob" / "config"
        config.mkdir(parents=True)
        (config / "config.json").write_text(json.dumps({"features": {"feature_ask_to_join": True}}))
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--notify-level"]:
        from notify_level_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, root, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--admin-warning"]:
        from admin_warning_journey import chatrix
        chatrix(alice, Desktop("bob", root, cleanup), SERVER, ROOM, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--privileged-picker"]:
        from privileged_picker_journey import chatrix
        chatrix(alice, Desktop("bob", root, cleanup), SERVER, ROOM, until)
        sys.exit(0)
    elif sys.argv[1:] == ["--redaction-levels"]:
        from redaction_levels_journey import chatrix
        bob = Desktop("bob", root, cleanup)
        try:
            chatrix(alice, bob, SERVER, until)
        except Exception:
            for app in (alice, bob):
                print(app.name, app.accessible_controls("--text"), app.accessible_controls(), flush=True)
                app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/redaction-{app.name}-failure.png")
            raise
        sys.exit(0)
    elif sys.argv[1:] == ["--unban-permissions"]:
        from unban_permissions_journey import chatrix
        bob = Desktop("bob", root, cleanup)
        try:
            chatrix(alice, bob, SERVER, ROOM, until)
        except Exception:
            for app in (alice, bob):
                print(app.name, app.accessible_controls("--text"), flush=True)
                app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/unban-{app.name}-failure.png")
            raise
        sys.exit(0)
    elif sys.argv[1:] == ["--edit-pages"]:
        from edit_pages_journey import run
        try:
            run(alice, SERVER, BINARY, until, cleanup)
        except AssertionError:
            print(alice.accessible_controls("--text"), flush=True)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/failure.png")
            raise
        sys.exit(0)
    elif sys.argv[1:] == ["--element-previews"]:
        import room_media_journey
        media_proxy = room_media_journey.login(alice, SERVER, cleanup)
    elif sys.argv[1:] == ["--upgrade"]:
        from advanced_journey import AdvancedProxy
        owner_proxy = AdvancedProxy(alice, SERVER)
    else:
        alice.login()
    if sys.argv[1:] == ["--timeline-dividers"]:
        from timeline_dividers_journey import chatrix
        chatrix(alice, SERVER, until, open_element)
        sys.exit(0)
    if sys.argv[1:] == ["--message-tools"]:
        from message_tools_journey import chatrix
        chatrix(alice, SERVER, until, open_element)
        sys.exit(0)
    if sys.argv[1:] == ["--image-viewer"]:
        from viewer_comparison import chatrix
        chatrix(alice, SERVER, until, open_element)
        sys.exit(0)
    if sys.argv[1:] == ["--section-keys"]:
        from room_order_journey import section_keys
        section_keys(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--room-order"]:
        from room_order_journey import chatrix
        chatrix(alice, until, lambda: Desktop("laptop", root, cleanup))
        sys.exit(0)
    if sys.argv[1:] == ["--long-list"]:
        from room_order_journey import long_list
        long_list(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--large-drafts"]:
        from large_drafts_journey import run
        run(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--stickers"]:
        from sticker_picker_journey import run
        run(alice, Desktop("bob", root, cleanup), SERVER, until)
        sys.exit(0)
    if sys.argv[1:] in (["--settings-explorer"], ["--sections"], ["--recent-searches"], ["--recent-emoji"], ["--space-people"], ["--session-records"], ["--redactions"], ["--membership-events"], ["--directory-servers"], ["--invite-warning"], ["--poll-buttons"], ["--sticker-buttons"], ["--send-scroll"], ["--widgets"], ["--widget-permissions"], ["--integration-provisioning"], ["--code-blocks"], ["--analytics"], ["--gif-autoplay"], ["--mention-images"], ["--room-mentions"], ["--historical-profiles"]):
        if sys.argv[1:] == ["--settings-explorer"]:
            from settings_explorer_journey import chatrix
            chatrix(alice, SERVER, until, open_element, root)
        elif sys.argv[1:] == ["--sections"]:
            from room_order_journey import chatrix_sections
            chatrix_sections(alice, until, open_element, lambda: Desktop("laptop", root, cleanup))
        elif sys.argv[1:] == ["--space-people"]:
            from space_people_journey import chatrix
            chatrix(alice, until, open_element)
        elif sys.argv[1:] == ["--analytics"]:
            from analytics_journey import run
            run(alice, SERVER, until, open_element, lambda: Desktop("bob", root, cleanup))
        elif sys.argv[1:] == ["--session-records"]:
            from session_record_journey import chatrix
            chatrix(alice, until, open_element, SERVER)
        elif sys.argv[1:] == ["--directory-servers"]:
            from directory_servers_journey import run
            run(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--invite-warning"]:
            from invite_warning_journey import run
            run(alice, SERVER, until, open_element, lambda: Desktop("laptop", root, cleanup))
        elif sys.argv[1:] == ["--widgets"]:
            from widget_journey import run
            run(alice, SERVER, until, open_element, lambda name="bob": Desktop(name, root, cleanup))
        elif sys.argv[1:] == ["--widget-permissions"]:
            from widget_permission_journey import run
            member = Desktop("bob", root, cleanup)
            run(alice, member, SERVER, until, open_element)
        elif sys.argv[1:] == ["--integration-provisioning"]:
            from integration_provisioning_journey import run
            run(alice, SERVER, until, open_element, lambda: Desktop("bob", root, cleanup))
        elif sys.argv[1:] in (["--poll-buttons"], ["--sticker-buttons"]):
            from composer_buttons_journey import chatrix
            chatrix(alice, SERVER, until, open_element, root, sys.argv[1] == "--sticker-buttons")
        elif sys.argv[1:] == ["--send-scroll"]:
            from send_scroll_journey import chatrix
            chatrix(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--code-blocks"]:
            from code_block_journey import run
            run(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--room-mentions"]:
            from room_mentions_journey import run
            run(alice, Desktop("bob", root, cleanup), SERVER, until, open_element)
        elif sys.argv[1:] == ["--mention-images"]:
            from mention_image_journey import run
            run(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--historical-profiles"]:
            from historical_profile_journey import run
            run(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--gif-autoplay"]:
            from gif_journey import run
            run(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--recent-emoji"]:
            from recent_emoji_journey import chatrix
            chatrix(alice, SERVER, until, open_element)
        elif sys.argv[1:] == ["--redactions"]:
            from redaction_journey import chatrix
            chatrix(alice, until, open_element, SERVER, lambda: Desktop("laptop", root, cleanup))
        elif sys.argv[1:] == ["--membership-events"]:
            from membership_journey import chatrix
            chatrix(alice, until, open_element, SERVER, lambda name: Desktop(name, root, cleanup))
        else:
            from recent_search_journey import chatrix
            chatrix(alice, until, open_element)
        sys.exit(0)
    if sys.argv[1:] == ["--desktop-menus"]:
        def pick(name):
            until("menu item " + name, lambda: alice.accessible_controls("--menu-item", name).strip() == "pressed")
        def menu(group, pinned=False):
            if not pinned:
                alice.xdo("key", "Alt_L")
                alice.see("Quit", right=300)
            pick(group)
        def state():
            return alice.run("xprop", "-id", alice.window, "_NET_WM_STATE").stdout
        def clip():
            return alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
        alice.type_message("Maple Leaves", left=440)
        opened_url = Path(alice.env["CHATRIX_OPENED_URL"])
        menu("Help")
        pick("Chatrix Help")
        until("default documentation opened", lambda: opened_url.exists()
              and opened_url.read_text().strip() == "https://github.com/pbogut/chatrix#readme")
        alice.xdo("key", "F10")
        alice.see("Quit", right=300)
        alice.xdo("key", "Right")
        alice.see("Undo", right=300)
        alice.xdo("key", "Escape")
        alice.xdo("key", "ctrl+shift+Left")
        menu("Edit")
        alice.click("Cut", right=230)
        until("cut words from the focused draft", lambda: clip() == "Leaves")
        menu("Edit")
        alice.click("Undo", right=230)
        alice.see("Leaves", left=440)
        menu("Edit")
        alice.click("Redo", right=230)
        menu("Edit")
        alice.click("Paste", right=230)
        alice.see("Leaves", left=440)
        from desktop_edit_journey import run as edit_menu
        edit_menu(alice, root, SERVER, until, menu, pick)
        menu("View")
        pick("Preferences")
        alice.see("Account")
        alice.press_button("Preferences")
        alice.press_button("Always show the window menu bar: off")
        until("persistent menu enabled", lambda: "Always show the window menu bar: on" in json.loads(alice.accessible_controls()))
        alice.press_button("Back to chat")
        alice.see("Edit", right=300)
        menu("View", pinned=True)
        alice.xdo("key", "Down", "Return")
        until("entered full screen", lambda: "_NET_WM_STATE_FULLSCREEN" in state())
        alice.xdo("key", "F11")
        until("left full screen", lambda: "_NET_WM_STATE_FULLSCREEN" not in state())
        menu("Window", pinned=True)
        pick("Minimize")
        until("window manager minimized Chatrix", lambda: "_NET_WM_STATE_HIDDEN" in state())
        alice.xdo("windowactivate", "--sync", alice.window)
        menu("Window", pinned=True)
        pick("Close")
        assert alice.app.wait(timeout=15) == 0
        help_url = SERVER + "/support"
        (alice.config / "config.json").write_text(json.dumps({"help_url":help_url}))
        alice.start()
        alice.see("Leaves", left=440)
        menu("Help", pinned=True)
        pick("Chatrix Help")
        until("configured help opened", lambda: opened_url.read_text().strip() == help_url)
        print("PASS: Help opened the default guide and the deployment's support URL after restart.", flush=True)
        menu("File", pinned=True)
        pick("Quit Chatrix")
        alice.press_button("Cancel")
        alice.see("Leaves", left=440)
        menu("View", pinned=True)
        pick("Preferences")
        alice.press_button("Preferences")
        alice.press_button("Always show the window menu bar: on")
        alice.press_button("Warn before quitting: on")
        until("quit warning disabled", lambda: "Warn before quitting: off" in json.loads(alice.accessible_controls()))
        alice.press_button("Back to chat")
        alice.xdo("key", "ctrl+q")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Leaves", left=440)
        assert alice.accessible_controls("--menu-item", "View").strip() == ""
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        assert laptop.accessible_controls("--menu-item", "View").strip() == ""
        laptop.xdo("key", "ctrl+q")
        laptop.see("Cancel")
        laptop.press_button("Quit")
        assert laptop.app.wait(timeout=15) == 0
        alice.enable_device_tools()
        pinned = "Electron.alwaysShowMenuBar"
        warn = "Electron.warnBeforeExit"
        path = alice.data / "window.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "other":{"keep":True}}))
        alice.edit_setting(pinned, "Platform", True, "true", ("Platform",))
        alice.see("Edit", right=300)
        alice.edit_setting(warn, "Platform", None, "true", ("Platform",))
        assert json.loads(path.read_text()) == {"alwaysShowMenuBar":True, "other":{"keep":True}}
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Edit", right=300)
        alice.xdo("key", "ctrl+q")
        alice.press_button("Cancel")
        alice.see("Leaves", left=440)
        alice.edit_setting(pinned, "Platform", None, "false", ("Platform",))
        assert alice.accessible_controls("--menu-item", "View").strip() == ""
        alice.edit_setting(warn, "Platform", False, "false", ("Platform",))
        assert json.loads(path.read_text()) == {"warnBeforeExit":False, "other":{"keep":True}}
        alice.xdo("key", "ctrl+q")
        assert alice.app.wait(timeout=15) == 0
        print("PASS: explorer changes pinned the menu and restored the quit prompt through restart. Independent resets preserved the other window settings. Disabling the prompt let Ctrl+Q quit.", flush=True)
        print("PASS: Edit, View and Window commands acted on the room draft, settings and X11 window. Reopening restored the draft.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--phone"]:
        from sms_journey import run
        run(alice, SERVER, until, os.environ["CHATRIX_TEST_CONTAINER"])
        sys.exit(0)
    if sys.argv[1:] == ["--refresh"]:
        def expired(token):
            try:
                with urlopen(Request(SERVER + "/_matrix/client/v3/account/whoami",
                                     headers={"Authorization":"Bearer " + token})):
                    return False
            except HTTPError as e:
                assert e.code == 401 and json.load(e)["errcode"] == "M_UNKNOWN_TOKEN"
                return True
        bob = Desktop("bob", root, cleanup)
        bob.login()
        first = alice.session()["session"]
        assert first.get("refresh_token")
        until("access token expired", lambda: expired(first["access_token"]), timeout=30)
        alice.send("Speedwell")
        bob.see("Speedwell", left=440)
        renewed = alice.session()["session"]
        assert all(renewed[k] != first[k] for k in ("access_token", "refresh_token"))
        assert renewed["device_id"] == first["device_id"]
        alice.type_message("Bluebell")
        alice.see("Bluebell", left=440)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        closed = alice.session()["session"]
        until("closed client's access token expired", lambda: expired(closed["access_token"]), timeout=30)
        alice.start()
        alice.see("Bluebell", left=440)
        alice.press_button("Send message")
        bob.see("Bluebell", left=440)
        restored = alice.session()["session"]
        assert restored["device_id"] == first["device_id"] and restored["access_token"] != closed["access_token"]
        print("PASS: the peer decrypted messages after access token expiry, both before and after a cold start. Chatrix kept the device, rotated the stored refresh token and restored the draft.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--accessibility"]:
        expected = {"Open room settings", "Room info", "Room info: Encrypted workshop", "Search this room", "2 members",
                    "Send message", "More message options", "Threads"}
        until("named header buttons in the screen reader tree", lambda: expected <= set(json.loads(alice.accessible_controls())))
        x, y, w, h = json.loads(alice.accessible_controls("--bounds", "2 members"))
        until("Bob's photo inside the header's member control",
              lambda: alice.color_area((42,191,206), f"{w}x{h}+{x}+{y}") > 120)
        def active_header(label, color):
            x, y, w, h = alice.button_bounds(label, 440, 800)
            until("active header control: " + label, lambda: alice.color_area(color, f"{w}x{h}+{x}+{y}") > 50)
        active_header("2 members", (0, 31, 14))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/people.png")
        for name, x in (("Back to room info", 817), ("Search room members", 1036), ("Close", 1076)):
            bounds = alice.button_bounds(name, 800, 1120)
            assert bounds[0] == x and bounds[1] in (17, 18) and bounds[2:] == [28, 28], (name, bounds)
        invite = alice.button_bounds("Invite", 800, 1120)
        assert invite[0] in (811, 812) and invite[1:] == [88, 288, 36], invite
        assert "2 Members" in json.loads(alice.accessible_controls("--status"))
        alice.press_button("Invite")
        alice.button_bounds("Find people")
        alice.press_button("Close")
        alice.press_button("Search room members")
        alice.xdo("type", "nobody")
        until("empty member results", lambda: "No matches" in json.loads(alice.accessible_controls("--status")))
        alice.xdo("key", "ctrl+a", "type", "@bob:")
        until("one result by Matrix ID", lambda: "Results: 1" in json.loads(alice.accessible_controls("--status")))
        alice.button_bounds("View member profile: bob")
        assert "View member profile: alice" not in json.loads(alice.accessible_controls())
        alice.press_button("Back to room info")
        alice.press_button("People")
        assert "2 Members" in json.loads(alice.accessible_controls("--status"))
        print("PASS: People opened Invite and returned to the member list. Search showed zero matches, then Bob by Matrix ID. Reopening People cleared the filter.", flush=True)
        first, second = "View member profile: alice", "View member profile: bob"
        ax, ay, aw, ah = alice.button_bounds(first, 800, 1120)
        bx, by, bw, bh = alice.button_bounds(second, 800, 1120)
        assert (ax, aw, ah) == (bx, bw, bh) == (801, 309, 56) and by - ay == 56, (ax, ay, aw, ah, bx, by, bw, bh)
        until("32 px member photo", lambda: alice.color_area((42, 191, 206), f"32x32+817+{by+12}") > 720)
        alice.focus_button(first)
        for key, name in (("Down", second), ("Home", first), ("End", second), ("Up", first), ("Down", second)):
            alice.xdo("key", key)
            until(key + " focused " + name, lambda: name in json.loads(alice.accessible_controls("--focused")))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/people-focused.png")
        alice.xdo("key", "Return")
        try:
            until("no cross-signing identity", lambda: "User verification unavailable" in json.loads(alice.accessible_controls("--status")), 10)
        except AssertionError:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/unavailable-failure.png")
            raise
        assert "Verify User" not in json.loads(alice.accessible_controls())
        for width in (1120, 640, 1120):
            alice.xdo("windowsize", "--sync", alice.window, width, 740)
            until("profile header at right edge", lambda: alice.button_bounds("Close profile")[0] == width-44)
            photo = alice.button_bounds("View profile picture: bob")
            assert photo[0] in (width-225, width-224) and photo[1:] == [112, 120, 120], photo
            labels = ("Send message to bob", "Jump to read receipt", "Share profile", "Mention")
            actions = [alice.button_bounds(label) for label in labels]
            assert actions == [[width-303, 491+40*i, 277, 40] for i in range(4)], actions
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/profile-{width}.png")
        print("PASS: Bob's picture measured 120 px at y=112. Four 277 × 40 profile actions started at y=491 at both widths.", flush=True)
        def profile_key(key, label):
            alice.xdo("key", key)
            until(key + " focused " + label, lambda: label in json.loads(alice.accessible_controls("--focused")), 5)
            until(label + " fully visible", lambda: (b := alice.button_bounds(label, 800, 1120))[1] >= 64 and b[1] + b[3] <= 740, 5)
        alice.focus_button("Send message to bob")
        for key, name in (("End", "Ignore user"), ("Down", "Send message to bob"), ("Up", "Ignore user"),
                          ("Home", "Send message to bob"), ("Down", "Jump to read receipt"), ("Down", "Share profile")):
            profile_key(key, name)
        alice.xdo("key", "Tab")
        until("contact editor visible", lambda: alice.button_bounds("Save contact")[1] < 700, 5)
        profile_key("Tab", "Save contact")
        room_labels = sorted(("Encrypted workshop", "Workshop DM"), key=lambda label: alice.button_bounds(label, 800, 1120)[1])
        profile_key("Tab", room_labels[0])
        profile_key("End", room_labels[1])
        profile_key("Down", room_labels[0])
        profile_key("Up", room_labels[1])
        profile_key("shift+Tab", "Save contact")
        alice.xdo("key", "shift+Tab")
        profile_key("shift+Tab", "Share profile")
        profile_key("shift+Tab", "Power level: Default")
        profile_key("shift+Tab", "Copy Matrix ID")
        print("PASS: arrows wrapped through profile actions. Tab revealed the contact editor. End, Down and Up moved between both shared rooms.", flush=True)
        alice.xdo("key", "Escape")
        until("Escape returned focus to Bob in People", lambda: second in json.loads(alice.accessible_controls("--focused")))
        assert "Close profile" not in json.loads(alice.accessible_controls())
        print("PASS: People showed 56 px rows with a 32 px picture. Arrows, Home and End moved focus. Enter opened Bob's profile and Escape returned to his row.", flush=True)
        assert "Attach a file" not in json.loads(alice.accessible_controls())
        alice.composer_menu()
        actions = ["Attach a file", "Stickers", "Voice message", "Create poll", "Location pin", "Current location"]
        bounds = [alice.button_bounds(label) for label in actions]
        assert all(38 <= b[1] - a[1] <= 40 for a, b in zip(bounds, bounds[1:])), bounds
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/narrow-composer-menu.png")
        alice.close_composer_menu()
        trigger = "More message options"
        until("Escape returned focus to More", lambda: trigger in json.loads(alice.accessible_controls("--focused")))
        for key in ("Tab", "shift+Tab"):
            alice.xdo("key", "Return")
            until("first composer action focused", lambda: actions[0] in json.loads(alice.accessible_controls("--focused")))
            alice.xdo("key", "Up")
            until("wrapped to Current location", lambda: actions[-1] in json.loads(alice.accessible_controls("--focused")))
            alice.xdo("key", key)
            until(key + " returned focus to More", lambda: trigger in json.loads(alice.accessible_controls("--focused")))
            assert "Voice message" not in json.loads(alice.accessible_controls())
        print("PASS: Escape, Tab and Shift+Tab restored focus to More. Enter reopened the menu and Up wrapped to Current location.", flush=True)
        for label in ("Search this room", "Room info", "Threads"):
            x, y, w, h = json.loads(alice.accessible_controls("--bounds", label))
            assert w == h == 32, (label, w, h)
            assert alice.color_area((128, 137, 148), f"{w}x{h}+{x}+{y}") >= 12, label
        x, y, w, h = json.loads(alice.accessible_controls("--bounds", "Search this room"))
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
        alice.see("all", left=440)
        alice.press_button("Search this room")
        alice.press_button("Room info")
        alice.see("Pinned", left=800)
        active_header("Room info", (18, 154, 120))
        session = alice.session()["session"]
        tags_url = (SERVER + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="")
                    + "/rooms/" + quote(ROOM, safe="") + "/tags")
        def favourite(enabled):
            with urlopen(Request(tags_url, headers={"Authorization":"Bearer " + session["access_token"]})) as response:
                saved = "m.favourite" in json.load(response)["tags"]
            return saved == enabled and alice.accessible_controls("--pressed", "Favourite").strip() == json.dumps(enabled)
        assert favourite(False)
        alice.click_room_action("Favourite")
        until("Favourite persisted in Matrix", lambda: favourite(True))
        alice.focus_button("Favourite")
        alice.xdo("key", "space")
        until("Space removed Favourite", lambda: favourite(False))
        print("PASS: clicking Favourite added the Matrix tag. Space cleared it. The Room info switch followed both changes.", flush=True)
        alice.press_button("2 members")
        alice.button_bounds("View member profile: bob", 800, 1120)
        alice.press_button("Threads")
        alice.see("threads", left=800)
        active_header("Threads", (18, 154, 120))
        alice.press_button("Threads")
        until("header closed the thread panel", lambda: not any(
              w["text"].lower() == "threads" and int(w["left"]) > 800 for w in alice.words()))
        alice.press_button("Open room settings")
        alice.see("General")
        alice.press_button("Back to chat")
        alice.type_message("Calen")
        for width, upload in ((940, False), (941, True), (1120, True)):
            alice.xdo("windowsize", "--sync", alice.window, width, 740)
            until(f"upload visibility at {width - 440} px", lambda:
                  ("Attach a file" in json.loads(alice.accessible_controls())) == upload)
            more = alice.button_bounds("More message options")
            emoji = alice.button_bounds("Choose room emoji")
            assert more[0] - emoji[0] == (64 if upload else 32), (width, more, emoji)
        alice.xdo("type", "dula")
        alice.see("Calendula", left=440)
        print("PASS: Attach moved into the menu at 500 px and returned beside Emoji at 501 px. The composer kept focus and the draft through both resizes.", flush=True)
        alice.press_button("Room info")
        for width in (1120, 640):
            alice.xdo("windowsize", "--sync", alice.window, width, 740)
            until("Room info search aligned", lambda: alice.button_bounds("Search messages…")[0] == width - 303)
            x, y, w, h = alice.button_bounds("Search messages…")
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            alice.button_bounds("Search all rooms")
            alice.xdo("key", "ctrl+a", "type", "Peony")
            alice.see("Peony", left=82)
            if width == 640:
                assert "Favourite" not in json.loads(alice.accessible_controls())
                x, y, w, h = alice.button_bounds("Close", 320, 640)
                alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/narrow-search.png")
                alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            else:
                alice.button_bounds("Favourite", 800, 1120)
                alice.xdo("key", "Escape")
            until("room search closed", lambda: "Search all rooms" not in json.loads(alice.accessible_controls()))
            alice.button_bounds("Favourite")
        alice.press_button("Close")
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        alice.see("Calendula", left=440)
        print("PASS: Room info focused search at both widths. At 640 px the panel made way for Close and returned with the draft intact.", flush=True)
        alice.xdo("key", "ctrl+comma")
        alice.press_button("My profile")
        alice.press_button("Copy username")
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == alice.session()["session"]["user_id"]
        alice.press_button("Back to settings")
        alice.press_button("Preferences")
        # The composer controls are below the viewport. AT-SPI addresses the
        # node directly; activating it must not click whatever is at its bounds.
        alice.press_button("Require Ctrl/Cmd + Enter to send: off")
        until("offscreen composer button activated", lambda: "Require Ctrl/Cmd + Enter to send: on" in json.loads(alice.accessible_controls()))
        for title, before, after in (("Show stickers button on this device", "on", "off"),
                                     ("Enable Markdown", "on", "off"),
                                     ("Use Ctrl+F to search the timeline", "off", "on")):
            alice.press_button(f"{title}: {before}")
            alice.button_bounds(f"{title}: {after}")
        alice.press_button("View shortcuts")
        alice.see("shortcuts")
        shortcuts = set(json.loads(alice.accessible_controls("--text")))
        assert {"Send message: Ctrl+Enter", "New line: Enter", "Bold (disabled): Ctrl+B",
                "Open sticker picker (disabled): Ctrl+;", "Search this room: Ctrl+F"} <= shortcuts, shortcuts
        print("PASS: View shortcuts reflected Ctrl+Enter, disabled Markdown and the local sticker override, and enabled Ctrl+F.", flush=True)
        alice.press_button("Back to chat")
        assert alice.selected() == ROOM
        bob = Desktop("bob", root, cleanup)
        bob.login()
        alice.see("Calendula", left=440)
        alice.press_button("Send message")
        bob.see("Calendula", left=440)
        powers_url = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/state/m.room.power_levels"
        def powers(content=None):
            headers = {"Authorization":"Bearer " + alice.session()["session"]["access_token"], "Content-Type":"application/json"}
            with urlopen(Request(powers_url, headers=headers, method="GET" if content is None else "PUT",
                                 data=None if content is None else json.dumps(content).encode())) as response:
                return json.load(response)
        original = powers()
        def roles():
            return set(json.loads(bob.accessible_controls("--status")))
        assert "alice: Owner" in roles(), roles()
        for level, role, enabled in ((75, "Moderator", "false"), (100, "Admin", "true")):
            powers({**original, "invite":100, "users":{**original.get("users", {}), "@bob:chatrix.test":level}})
            until("Bob became " + role, lambda: "bob: " + role in roles())
            until("Invite reflects Bob's permissions", lambda: bob.accessible_controls("--can-press", "Invite").strip() == enabled)
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/people-" + role + ".png")
        bob.press_button("Invite")
        x, y, _, _ = bob.button_bounds("Find people", 800, 1120)
        bob.xdo("mousemove", "--window", bob.window, x + 24, y - 22, "click", 1, "type", "@charlie:chatrix.test")
        bob.button_bounds("Send invitation")
        powers({**original, "invite":100})
        until("revoked permission in the open form", lambda: "Send invitation" not in json.loads(bob.accessible_controls()))
        bob.see("cannot", left=800)
        bob.press_button("Close")
        until("disabled Invite after demotion", lambda: bob.accessible_controls("--can-press", "Invite").strip() == "false")
        until("removed Bob's badge", lambda: not {"bob: Moderator", "bob: Admin"}.intersection(roles()))
        bob.press_button("Back to room info")
        bob.button_bounds("Favourite", 800, 1120)
        assert bob.accessible_controls("--can-press", "Invite").strip() == "false"
        powers(original)
        until("Room info restored Invite", lambda: bob.accessible_controls("--can-press", "Invite").strip() == "true")
        bob.click_room_action("Invite")
        bob.button_bounds("Find people")
        bob.press_button("Close")
        bob.button_bounds("Favourite", 800, 1120)
        print("PASS: Room info disabled Invite after demotion and opened the invitation form when permission returned.", flush=True)
        print("PASS: People kept Alice's Owner label. Bob's custom level 75 showed Moderator with Invite disabled. At 100 he saw Admin and could invite. Demoting him removed Send invitation from the open form and cleared his badge.", flush=True)
        alice.click("DM", left=70, right=438)
        until("DM header", lambda: "Room info: Workshop DM" in json.loads(alice.accessible_controls()))
        assert "2 members" not in json.loads(alice.accessible_controls())
        alice.press_button("Room info: Workshop DM")
        alice.press_button("People")
        alice.button_bounds("View member profile: bob", 800, 1120)
        print("PASS: the group header displayed Bob's photo inside its labelled two-member control. The DM left the avatars out and kept its people list under Room info.", flush=True)
        print("PASS: AT-SPI exposed the header and composer buttons by name. Their actions opened room info, people and room settings, and sent an encrypted message that the peer decrypted.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--search-index"]:
        from search_index_journey import check_index
        check_index(alice, Desktop("bob", root, cleanup), until)
        sys.exit(0)
    if sys.argv[1:] == ["--search"]:
        def result_key(key, text):
            alice.xdo("key", key)
            until(key + " focused " + text, lambda: any(
                name.startswith(("Show message from ", "Show context from ")) and name.endswith(": " + text)
                for name in json.loads(alice.accessible_controls("--focused"))))
        def result(text):
            name = until("accessible search result " + text, lambda: next((b for b in
                json.loads(alice.accessible_controls()) if b.startswith("Show message from ") and text in b), None))
            alice.press_button(name)
            return name
        def type_query(query):
            # The query shifts up within the 84 px header once a count appears.
            alice.xdo("mousemove", "--window", alice.window, 540, 98, "click", 1)
            alice.xdo("key", "ctrl+a", "type", query)
        def search(query):
            alice.press_button("Search this room")
            alice.button_bounds("Search all rooms")
            type_query(query)
        bob = Desktop("bob", root, cleanup)
        bob.login()
        for body in ["Hawthorn", "Scarlet Primrose", "Heather", "Scarlet Poppy", "Foxglove"]:
            bob.type_room_draft(body)
            bob.press_button("Send message")
            alice.see(body.split()[-1], left=440, right=800)
        alice.type_message("UnsentDraft")
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            search("sCaRlEt")
            expected = ["Hawthorn", "Scarlet Primrose", "Heather", "Scarlet Poppy", "Foxglove"]
            names = [f"Show {'message' if 'Scarlet' in text else 'context'} from bob: {text}" for text in expected]
            until("two matches with three neighbours", lambda: set(names) <= set(json.loads(alice.accessible_controls())))
            bounds = [alice.button_bounds(name) for name in names]
            assert all(y + h == following[1] for (_, y, _, h), following in zip(bounds, bounds[1:])), bounds
            assert bounds[-1][1] + bounds[-1][3] == 722, bounds
            _, y, _, h = bounds[0]
            photo = f"30x{h}+506+{y}"
            until("dimmed context photo", lambda: 600 < alice.color_area((27, 87, 96), photo) < 730)
            alice.xdo("mousemove", "--window", alice.window, 577, y + h // 2)
            until("full context photo on hover", lambda: 600 < alice.color_area((42, 191, 206), photo) < 730)
            for _, y, _, h in bounds[1::2]:
                assert alice.color_area((18, 154, 120), f"55x{h}+562+{y}") > 300
            _, y, _, h = bounds[3]
            gutter = f"50x{h}+490+{y}"
            assert alice.color_area((16, 19, 23), gutter) == 50 * h
            alice.xdo("mousemove", "--window", alice.window, 577, y + h // 2)
            until("hover clock beside Scarlet Poppy", lambda: 50 * h - 240 < alice.color_area((32, 35, 41), gutter) < 50 * h - 40)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/grouped-room-search.png")
            print("PASS: sCaRlEt highlighted both Scarlet matches in green. Hover showed the second result's clock.", flush=True)
            result_key("Down", "Scarlet Primrose")
            result_key("Down", "Heather")
            result_key("End", "Foxglove")
            result_key("Home", "Hawthorn")
            alice.xdo("key", "Up")
            result_key("Up", "Scarlet Poppy")
            result_key("Up", "Heather")
            result_key("Up", "Scarlet Primrose")
            alice.xdo("key", "Return")
            alice.button_bounds("Choose room emoji")
            alice.see("Primrose", left=440)
            alice.see("UnsentDraft", left=440)
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        print("PASS: offline room search showed two decrypted matches with their three neighbours. Heather appeared once between the matches. Opening Primrose preserved the draft.", flush=True)
        alice.all_rooms()
        alice.press_button("Outside space")
        alice.button_bounds("Room info: Outside space")
        alice.see("Newest", left=440)
        alice.press_button("View the pinned message in the timeline and the newest pinned message here")
        alice.see("Archive", left=440)
        alice.click("live", left=440)
        alice.see("Newest", left=440)
        alice.press_button("Room info")
        alice.click("Pinned", left=800)
        alice.see("Beginning", left=800)
        alice.press_button("Open menu")
        alice.press_button("View in timeline")
        alice.see("Beginning", left=440, right=800)
        alice.see("Archive", left=440, right=800)
        alice.click("Later", left=440, right=800)
        alice.click("live", left=440, right=800)
        alice.see("Newest", left=440, right=800)
        alice.press_button("Close")
        print("PASS: a pin outside loaded history opened with neighbouring messages. Returning to live restored the newest message.", flush=True)
        def find_older(query, body):
            search(query)
            def earlier_page():
                controls = json.loads(alice.accessible_controls())
                if any(b.startswith("Show message from ") and b.endswith(": " + body) for b in controls):
                    return "found"
                if "Search earlier messages" in controls:
                    return "more"
            for _ in range(5):
                if until("older search page", earlier_page) == "found": break
                alice.accessible_controls("--press-if-present", "Search earlier messages")
            result(body)
        find_older("beginn", "Beginning")
        alice.see("Beginning", left=440)
        alice.see("Archive", left=440)
        assert not any(w["text"] == "Newest" and int(w["left"]) > 440 for w in alice.words())
        print("PASS: paged past 65 messages in the room search and jumped to the matching event beside its neighbours.", flush=True)
        def shortcut(button):
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button(button)
            alice.press_button("Back to chat")
        shortcut("Use Ctrl+F to search the timeline: off")
        shortcut("Use Ctrl+F to search the timeline on this device: on")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.type_message("Bram")
        alice.xdo("key", "ctrl+f", "type", "ble")
        alice.see("Bramble", left=440)
        assert "Search all rooms" not in json.loads(alice.accessible_controls())
        laptop = Desktop("laptop", root, cleanup)
        laptop.sign_in("alice")
        laptop.type_room_draft("LaptopDraft")
        laptop.xdo("key", "ctrl+f")
        laptop.button_bounds("Search all rooms")
        laptop.xdo("key", "Escape")
        laptop.see("LaptopDraft", left=440)
        shortcut("Use account search shortcut")
        alice.click("Bramble", left=440)
        alice.xdo("key", "ctrl+End")
        print("PASS: Ctrl+F stayed in the composer after a device opt-out and restart. A second device opened search and Escape restored its draft.", flush=True)
        alice.xdo("key", "ctrl+f")
        alice.see("Find", left=440, right=800)
        alice.xdo("type", "new")
        alice.see("Newest", left=440)
        alice.xdo("key", "Escape")
        alice.see("Load", left=440)
        alice.xdo("type", "berry")
        alice.see("Brambleberry", left=440)
        shortcut("Restore default search shortcut")
        alice.click("Brambleberry", left=440)
        alice.xdo("key", "ctrl+End", "ctrl+f")
        alice.xdo("type", "pie")
        alice.see("Brambleberrypie", left=440)
        print("PASS: Ctrl+F focused room search after restart. Escape returned typing to the draft. Reset restored the default shortcut behavior.", flush=True)
        alice.click("Encrypted", left=70, right=438)
        alice.see("UnsentDraft", left=440)
        alice.xdo("mousemove", "--window", alice.window, 560, 380, "click", "--repeat", 20, 5)
        bob.send("Amber Persimmon")
        alice.see("Persimmon", left=440)
        alice.press_button("Outside space")
        alice.see("Brambleberrypie", left=440)
        alice.press_button("Search this room")
        alice.press_button("Search all rooms")
        def global_search(term):
            type_query(term)
            alice.xdo("key", "Return")
        global_search("Archive")
        alice.see("20", left=440)
        def check_archive_context(number):
            alice.xdo("mousemove", "--window", alice.window, 560, 380, "click", "--repeat", 32, 4)
            def at_boundary():
                names = json.loads(alice.accessible_controls())
                return (any(name.startswith("Show context from ") and name.endswith(f": Archive entry {number}") for name in names)
                        and any(name.startswith("Show message from ") and name.endswith(f": Archive entry {number + 1}") for name in names))
            try:
                until(f"page includes its preceding Archive entry {number}", at_boundary)
            except AssertionError:
                print("Search controls:", alice.accessible_controls(), flush=True)
                raise
        check_archive_context(43)
        result_key("Down", "Archive entry 44")
        result_key("End", "Newest")
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/last-search-result.png")
        result_key("Home", "Archive entry 43")
        print("PASS: Down and Up entered the first and last matches. Enter opened Primrose. Home and End reached both ends of a 20-match page, including its context.", flush=True)
        alice.press_button("More results")
        alice.see("40", left=440)
        check_archive_context(23)
        from devtools_journey import matrix
        remote = laptop.session()["session"]
        workshop = "rooms/" + quote(ROOM, safe="")
        outside = "rooms/" + quote(alice.selected(), safe="")
        def encrypted_ids():
            return [e["event_id"] for e in matrix(SERVER, remote, workshop + "/messages?dir=b")["chunk"]
                    if e["type"] == "m.room.encrypted" and e["sender"] == "@bob:chatrix.test"]
        def redact(path, event, txn):
            matrix(SERVER, remote, path + "/redact/" + quote(event, safe="") + "/" + txn, {})
        def search_requests():
            log = subprocess.check_output(["docker", "logs", container], stderr=subprocess.STDOUT, text=True)
            return sum("Processed request:" in line and "POST /_matrix/client/v3/search" in line for line in log.splitlines())
        def check_removed(query, count, *deleted):
            def updated():
                labels = json.loads(alice.accessible_controls("--text"))
                return count in labels and not any(word in label for word in deleted for label in labels)
            until(f"{count} and no accessible text for {deleted}", updated)
            # The same word also appears in the results. Wait for the header
            # itself to be readable between cursor blinks.
            until("unchanged search query " + query, lambda: any(
                int(word["top"]) < 140 and word["text"].casefold() == query.casefold()
                for word in alice.words(region=(440, 920), enlarged=True)))
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/redacted-{query}.png")
            assert search_requests() == submitted

        sycamore = next(e["event_id"] for e in matrix(SERVER, remote, outside + "/messages?dir=b")["chunk"]
                        if e["content"].get("body") == "Amber Sycamore")
        edit = matrix(SERVER, remote, outside + "/send/m.room.message/edit-sycamore", {
            "msgtype":"m.text", "body":"* Copper Sycamore",
            "m.new_content":{"msgtype":"m.text", "body":"Copper Sycamore"},
            "m.relates_to":{"rel_type":"m.replace", "event_id":sycamore},
        })
        global_search("Sycamore")
        alice.button_bounds("Show message from alice in Outside space: Copper Sycamore")
        submitted = search_requests()
        assert submitted > 0
        redact(outside, edit["event_id"], "undo-edit")
        check_removed("Sycamore", "1 match", "Copper")
        alice.button_bounds("Show message from alice in Outside space: Amber Sycamore")
        print("PASS: redacting Copper Sycamore restored the matching original Amber Sycamore once without another search.", flush=True)

        global_search("Amber")
        alice.see("Persimmon", left=440)
        def amber_matches():
            return [name for name in json.loads(alice.accessible_controls()) if name.startswith("Show message from ") and ": Amber " in name]
        until("combined encrypted and plaintext hits", lambda: sorted(name.split(": Amber ")[-1] for name in amber_matches()) ==
              ["Persimmon", "Sequoia", "Sycamore"])
        alice.see("3", left=440)
        welcome = next(s for s in json.loads(alice.accessible_controls()) if s.startswith("Show context from ")
                       and s.endswith(" in Workshop DM: Welcome @alice:chatrix.test"))
        _, y, _, h = alice.button_bounds(welcome)
        alice.xdo("mousemove", "--window", alice.window, 577, y + h - 12)
        until("mention background on hovered context", lambda:
              alice.color_area((37, 39, 31), f"32x26+526+{y+h-26}") > 720)
        _, y, _, h = alice.button_bounds(next(s for s in amber_matches() if s.endswith(": Amber Sycamore")))
        assert alice.color_area((37, 39, 31), f"48x26+510+{y+h-26}") == 0
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/combined-mention.png")
        print("PASS: combined search showed the mention background on Welcome beside Amber Sequoia, and none on Alice's own Amber Sycamore.", flush=True)
        from session_record_journey import account_data
        account_data(SERVER, remote, "m.ignored_user_list", {"ignored_users": {"@bob:chatrix.test": {}}})
        until("only Alice's match remains", lambda: [name.split(": Amber ")[-1] for name in amber_matches()] == ["Sycamore"])
        assert not any(name.startswith("Show context from ") and ("Welcome" in name or "Foxglove" in name)
                       for name in json.loads(alice.accessible_controls()))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/filtered-search.png")
        account_data(SERVER, remote, "m.ignored_user_list", {"ignored_users": {}})
        until("unignore restored all cached matches", lambda: len(amber_matches()) == 3)
        print("PASS: ignoring Bob on the laptop hid his encrypted and plaintext results in the open search. Unignore restored both without submitting the query again.", flush=True)
        submitted = search_requests()
        alice.button_bounds("Show context from bob in Encrypted workshop: Foxglove")
        _, foxglove = encrypted_ids()[:2]  # Persimmon followed Foxglove.
        redact(workshop, foxglove, "foxglove")
        redact(outside, sycamore, "sycamore")
        check_removed("Amber", "2 matches", "Foxglove", "Sycamore")
        assert sorted(name.split(": Amber ")[-1] for name in amber_matches()) == ["Persimmon", "Sequoia"]
        alice.button_bounds(welcome)
        print("PASS: redacting Foxglove and Sycamore removed the encrypted neighbour and plaintext match from the open Amber search and its accessibility tree.", flush=True)
        assert "Workshop DM" in result("Sequoia")
        alice.see("Sequoia", left=440)
        alice.see("Welcome", left=440)
        alice.press_button("Outside space")
        alice.see("Brambleberrypie", left=440)
        print("PASS: all-room search paged from 20 to 40 matches. Amber returned one encrypted workshop message and two plaintext messages, once each. Opening the DM result kept the other drafts.", flush=True)
        alice.click("Encrypted", left=70, right=438)
        alice.see("UnsentDraft", left=440)
        for body in ["Lupin", "Ultramarine Aster", "Dahlia", "Ultramarine Zinnia"]:
            bob.send(body)
            alice.xdo("mousemove", "--window", alice.window, 560, 380, "click", "--repeat", 20, 5)
            alice.see(body.split()[-1], left=440, right=800)
        alice.press_button("Outside space")
        until("outside room opened", lambda: alice.selected() != ROOM)
        alice.press_button("Search this room")
        alice.press_button("Search all rooms")
        alice.press_button("On this device")
        subprocess.run(["docker", "pause", container], check=True)
        try:
            global_search("Ultramarine")
            alice.see("results", left=440)
            alice.see("Room", left=440)
            alice.see("Aster", left=440)
            alice.see("Lupin", left=440)
            alice.see("Dahlia", left=440)
            alice.button_bounds("Show message from bob in Encrypted workshop: Ultramarine Zinnia")
            _, y, _, h = alice.button_bounds("Show context from bob in Encrypted workshop: Lupin")
            until("dimmed cached picture in offline device results", lambda:
                  600 < alice.color_area((27, 87, 96), f"30x{h}+506+{y}") < 730)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/grouped-device-search.png")
            assert alice.selected() != ROOM
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        zinnia, dahlia = encrypted_ids()[:2]
        redact(workshop, zinnia, "zinnia")
        redact(workshop, dahlia, "dahlia")
        check_removed("Ultramarine", "1 match", "Zinnia", "Dahlia")
        alice.button_bounds("Use homeserver")
        alice.button_bounds("Show context from bob in Encrypted workshop: Lupin")
        print("PASS: device search dropped Zinnia and the shared neighbour Dahlia after sync. Aster and Lupin stayed, with no new homeserver search.", flush=True)
        _, y, _, h = alice.button_bounds("Show message from bob in Encrypted workshop: Ultramarine Aster")
        assert alice.color_area((18, 154, 120), f"85x{h}+562+{y}") > 550
        alice.xdo("mousemove", "--window", alice.window, 580, y + h // 2, "click", 1)
        alice.see("UnsentDraft", left=440)
        assert alice.selected() == ROOM
        print("PASS: device search found Aster between Lupin and Dahlia in another encrypted room with the server paused. Opening it restored the room and its draft.", flush=True)
        from context_edits_journey import run
        alice.press_button("Outside space")
        alice.see("Brambleberrypie", left=440)
        # Ignoring and unignoring Bob clears the SDK's cached history.
        find_older("Elmwood", "Elmwood")
        try:
            run(alice, SERVER, remote, alice.selected(), until, search, global_search, BINARY)
            assert search_requests() == submitted
        except AssertionError:
            print(alice.accessible_controls("--text"), flush=True)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/context-failure.png")
            raise
        sys.exit(0)
    if sys.argv[1:] == ["--message-sharing"]:
        from message_sharing_journey import run as check_message_sharing
        bob = Desktop("bob", root, cleanup)
        bob.login()
        check_message_sharing(alice, bob, until)
        sys.exit(0)
    if sys.argv[1:] == ["--pin-media"]:
        from pin_media_journey import run
        run(alice, SERVER, root, until)
        sys.exit(0)
    if sys.argv[1:] == ["--message-selection"]:
        from message_selection_journey import run as check_message_selection
        bob = Desktop("bob", root, cleanup)
        bob.login()
        check_message_selection(alice, bob, until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--edit-keys"]:
        from edit_keys_journey import run as check_edit_keys
        bob = Desktop("bob", root, cleanup)
        bob.login()
        check_edit_keys(alice, bob, until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--autocomplete-delay"]:
        from autocomplete_delay_journey import run as check_delay
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        check_delay(alice, laptop, until)
        sys.exit(0)
    if sys.argv[1:] == ["--timeline-frame"]:
        from timeline_frame_journey import run
        run(alice, SERVER, until)
        sys.exit(0)
    if sys.argv[1:] == ["--read-markers"]:
        from read_marker_journey import run as check_read_markers
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        check_read_markers(alice, laptop, until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--requests"]:
        bob = Desktop("bob", root, cleanup)
        bob.login()
        room = "rooms/" + quote(ROOM, safe="")
        user = "@bob:chatrix.test"
        def api(desktop, method, path, data=None):
            headers = {"Authorization": "Bearer " + desktop.session()["session"]["access_token"], "Content-Type": "application/json"}
            with urlopen(Request(SERVER + "/_matrix/client/v3/" + path, headers=headers, method=method,
                                 data=None if data is None else json.dumps(data).encode())) as response:
                return json.load(response)
        def membership():
            return api(alice, "GET", room + "/state/m.room.member/" + quote(user, safe=""))["membership"]
        for desktop in (alice, bob):
            desktop.press_button("Room info")
            desktop.press_button("Open room settings")
            desktop.press_button("Security & Privacy")
            desktop.press_button("Back to General")
            assert "People" not in json.loads(desktop.accessible_controls())
        api(alice, "PUT", room + "/state/m.room.join_rules", {"join_rule": "knock"})
        alice.press_button("People")
        until("People selected", lambda: [name for name, selected, *_ in
              json.loads(alice.accessible_controls("--tabs")) if selected] == ["People"])
        bob.press_button("Security & Privacy")
        bob.see("knock")
        bob.press_button("Back to General")
        assert "People" not in json.loads(bob.accessible_controls())
        api(bob, "POST", room + "/leave", {})
        until("empty request list", lambda: "No requests" in json.loads(alice.accessible_controls("--status")))
        knock = "knock/" + quote(ROOM, safe="")
        api(bob, "POST", knock, {"reason": "Please allow me to join the workshop. " * 4 + "Dandelion"})
        alice.press_button("See more " + user)
        alice.see("Dandelion")
        alice.press_button("Deny " + user)
        until("denial reached the peer", lambda: membership() == "leave")
        api(bob, "POST", knock, {"reason": "Bluebells"})
        alice.see("Bluebells")
        alice.press_button("Approve " + user)
        until("peer invited", lambda: membership() == "invite")
        api(bob, "POST", "join/" + quote(ROOM, safe=""), {})
        assert membership() == "join"
        alice.press_button("Roles & Permissions")
        alice.press_button("Banned users")
        alice.button_bounds("Back to roles")
        assert not json.loads(alice.accessible_controls("--tabs"))
        until("empty ban list", lambda: "No banned users" in json.loads(alice.accessible_controls("--status")))
        api(alice, "POST", room + "/ban", {"user_id": user, "reason": "Snowdrops"})
        alice.see("Snowdrops")
        alice.click("Unban", buttons=True)
        alice.click("Cancel", buttons=True)
        assert membership() == "ban"
        alice.click("Unban", buttons=True)
        alice.click("Confirm", buttons=True)
        until("ban removed", lambda: membership() == "leave")
        until("empty ban list", lambda: "No banned users" in json.loads(alice.accessible_controls("--status")))
        alice.press_button("Back to roles")
        alice.button_bounds("Banned users")
        alice.press_button("Back to General")
        alice.press_button("People")
        api(bob, "POST", knock, {"reason": "Ready again"})
        until("new request after unban", lambda: "Ready again" in json.loads(alice.accessible_controls("--status")))
        assert membership() == "knock"
        print("PASS: a live join request showed its full reason; denial and approval changed peer membership. The ban list showed the moderator's reason and unbanning restored knocking.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--roles"]:
        bob = Desktop("bob", root, cleanup)
        bob.login()
        def state(desktop, room, kind, data=None, key=""):
            headers = {"Authorization": "Bearer " + desktop.session()["session"]["access_token"], "Content-Type": "application/json"}
            path = SERVER + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state/" + kind + "/" + quote(key, safe="")
            with urlopen(Request(path, headers=headers, method="PUT" if data is not None else "GET",
                                 data=json.dumps(data).encode() if data is not None else None)) as response:
                return json.load(response)
        def change_role(room, label, cancel=False):
            users = state(alice, room, kind).get("users", {})
            alice.click("bob", buttons=True)
            alice.click(label, buttons=True)
            if 100 not in users.values():
                alice.press_button("Continue")
            alice.press_button("Cancel" if cancel else "Apply")
        kind = "m.room.power_levels"
        initial = state(alice, ROOM, kind)
        bob_id = bob.session()["session"]["user_id"]
        levels = {**initial, "com.example.keep":{"orchid":True}, "users_default":5}
        state(alice, ROOM, kind, levels)
        alice.open_member("bob")
        bob.open_member("charlie")
        until("read-only role", lambda: "Default" in json.loads(bob.accessible_controls("--status")))
        assert "Power level: Default" not in json.loads(bob.accessible_controls())
        alice.click_room_action("Power level: Default")
        alice.button_bounds("Restricted")
        alice.click_room_action("Custom level")
        alice.button_bounds("Use custom level")
        alice.xdo("type", "7.5")
        alice.xdo("key", "Return")
        try:
            until("fraction rejected", lambda: "Enter a whole power level within your permissions." in
                  json.loads(alice.accessible_controls("--status")), 5)
        except AssertionError:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/profile-power-failure.png")
            print("Focus:", alice.accessible_controls("--focused"), "Status:", alice.accessible_controls("--status"), flush=True)
            raise
        assert state(bob, ROOM, kind) == levels
        alice.xdo("key", "ctrl+a", "type", "75")
        alice.xdo("key", "Return")
        alice.button_bounds("Power level: Custom (75)")
        assert state(bob, ROOM, kind) == {**levels, "users":{**levels.get("users", {}), bob_id:75}}
        alice.focus_button("Power level: Custom (75)")
        alice.xdo("key", "Return")
        alice.button_bounds("Admin")
        alice.xdo("key", "End", "Up", "Return")
        alice.button_bounds("Power level: Admin")
        bob.click_room_action("Power level: Default")
        bob.click_room_action("Admin")
        bob.button_bounds("Confirm change")
        bob.xdo("key", "Escape")
        bob.button_bounds("Power level: Default")
        assert "Confirm change" not in json.loads(bob.accessible_controls())
        bob.press_button("Back to People")
        bob.open_member("bob")
        bob.click_room_action("Power level: Admin")
        bob.click_room_action("Moderator")
        bob.button_bounds("Confirm change")
        assert state(alice, ROOM, kind)["users"][bob_id] == 100
        bob.click_room_action("Confirm change")
        until("self-demotion reached Alice", lambda: state(alice, ROOM, kind)["users"][bob_id] == 50)
        alice.click_room_action("Power level: Moderator")
        alice.click_room_action("Admin")
        bob.button_bounds("Power level: Admin")
        bob.press_button("Back to People")
        bob.open_member("charlie")
        print("PASS: Bob's self-demotion waited for confirmation. Alice saw the change and restored Admin from his open profile.", flush=True)
        bob.click_room_action("Ban from room")
        bob.button_bounds("Apply action")
        alice.click_room_action("Power level: Admin")
        alice.click_room_action("Default")
        until("demotion closed the ban review", lambda: {"Remove from room", "Ban from room", "Apply action"}.isdisjoint(
              json.loads(bob.accessible_controls())))
        bob.button_bounds("Close profile")
        alice.click_room_action("Power level: Default")
        alice.click_room_action("Admin")
        bob.button_bounds("Ban from room")
        assert "Apply action" not in json.loads(bob.accessible_controls())
        print("PASS: demotion closed the ban review and removed both actions. Restoring Admin left the review closed.", flush=True)
        bob.click_room_action("Power level: Default")
        bob.click_room_action("Admin")
        bob.button_bounds("Confirm change")
        alice.click_room_action("Power level: Admin")
        alice.click_room_action("Default")
        until("review closed on demotion", lambda: {"Confirm change", "Power level: Default"}.isdisjoint(
              json.loads(bob.accessible_controls())))
        assert state(bob, ROOM, kind) == {**levels, "users":{**levels.get("users", {}), bob_id:5}}
        assert {"Mute", "Unmute"}.isdisjoint(json.loads(bob.accessible_controls()))
        bob.button_bounds("Choose room emoji")
        alice.click_room_action("Mute")
        alice.button_bounds("Power level: Custom (-1)")
        until("muted composer", lambda: "Choose room emoji" not in json.loads(bob.accessible_controls()))
        muted = state(bob, ROOM, kind)
        assert muted["users"][bob_id] == -1
        # A change in the encrypted event threshold must affect Unmute even while the card stays open.
        updated = {**muted, "events":{**muted["events"], "m.room.message":10, "m.room.encrypted":4},
                   "users":{**muted["users"], bob_id:-2}}
        state(alice, ROOM, kind, updated)
        alice.button_bounds("Power level: Custom (-2)")
        alice.focus_button("Unmute")
        alice.xdo("key", "Return")
        bob.button_bounds("Choose room emoji")
        assert state(bob, ROOM, kind) == {**updated, "users":{**updated["users"], bob_id:4}}
        alice.button_bounds("Power level: Custom (4)")
        print("PASS: Mute set Bob to -1 and disabled his composer. Enter on Unmute used the updated encrypted threshold of 4 and restored posting.", flush=True)
        alice.press_button("Back to People")
        bob.press_button("Back to People")
        state(alice, ROOM, kind, initial)
        print("PASS: profile rejected a fractional level and saved 75 without losing custom room data. Enter promoted Bob to Admin. Escape cancelled his equal-power review and demotion closed the next one.", flush=True)
        bob.click("DM", left=70, right=438)
        welcome = bob.see("Welcome", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(welcome["left"]) + 4, int(welcome["top"]) + 4, "click", 3)
        bob.press_button("Forward")
        bob.button_bounds("Send: Encrypted workshop")
        bob.xdo("windowsize", "--sync", bob.window, 640, 740)
        x, y, w, h = bob.button_bounds("Close Forward", 0, 640)
        assert x + w < 640 and y + h < 740, (x, y, w, h)
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/forward-narrow.png")
        bob.xdo("windowsize", "--sync", bob.window, 1120, 740)
        bob.xdo("type", "Encrypted")
        until("filtered out the DM", lambda: "Open room: Workshop DM" not in json.loads(bob.accessible_controls()))
        original = state(alice, ROOM, "m.room.power_levels")
        state(alice, ROOM, "m.room.power_levels", {**original, "events":{**original["events"], "m.room.encrypted":50}})
        denied = "You don't have permission to do this: Encrypted workshop"
        x, y, w, h = bob.button_bounds(denied)
        assert bob.accessible_controls("--can-press", denied).strip() == "false"
        bob.xdo("key", "Return")
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/forward-restricted.png")
        until("Lab beside the disabled destination", lambda: any(
              word["text"] == "Lab" and y <= int(word["top"]) < y + h
              for word in bob.words(region=(350, x), enlarged=True)))
        state(alice, ROOM, "m.room.power_levels", original)
        bob.button_bounds("Send: Encrypted workshop")
        x, y, w, h = bob.button_bounds("Open room: Encrypted workshop")
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
        until("opened the destination", lambda: bob.selected() == ROOM)
        assert "Queued: Encrypted workshop" not in json.loads(bob.accessible_controls())
        url = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/messages?dir=b&limit=30"
        with urlopen(Request(url, headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})) as response:
            assert not any(e["type"] == "m.room.encrypted" and e["sender"] == "@bob:chatrix.test"
                           for e in json.load(response)["chunk"])
        if "Back to room info" not in json.loads(bob.accessible_controls()):
            bob.open_room_people()
        print("PASS: filtering Forward kept the encrypted destination. Revoking permission disabled Send. Clicking the room name after restoration opened the room without forwarding.", flush=True)
        alice.send("Peony")
        bob.see("Peony", left=440)
        bob.type_message("PeonyDraft", left=440, right=800)
        bob.see("PeonyDraft", left=440, right=800)
        peony = bob.see("Peony", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(peony["left"]) + 4, int(peony["top"]) + 4)
        bob.button_bounds("Options", 440, 800)
        assert {"Reply", "Reply in thread", "React"} <= set(json.loads(bob.accessible_controls()))
        assert {"Pin", "Edit"}.isdisjoint(json.loads(bob.accessible_controls()))
        bob.focus_button("Options")
        # A power-level notice can move the message out from under the pointer.
        bob.xdo("mousemove", "--window", bob.window, 1, 1)
        original = state(alice, ROOM, "m.room.power_levels")
        state(alice, ROOM, "m.room.power_levels", {**original, "events":{**original["events"], "m.room.encrypted":50}})
        def replies_hidden():
            buttons = set(json.loads(bob.accessible_controls()))
            return {"Options", "React"} <= buttons and {"Reply", "Reply in thread"}.isdisjoint(buttons)
        try:
            until("encrypted send permission revoked on the toolbar", replies_hidden)
            until("encrypted composer replaced", lambda: "You do not have permission to post to this room"
                  in json.loads(bob.accessible_controls("--status")))
            assert "Send message" not in json.loads(bob.accessible_controls())
            bob.xdo("key", "Return")
            bob.button_bounds("Forward")
            assert {"Reply", "Reply in thread", "Remove", "Copy link"}.isdisjoint(json.loads(bob.accessible_controls()))
            bob.xdo("key", "Escape")
            until("Options focus restored", lambda: "Options" in json.loads(bob.accessible_controls("--focused")))
            bob.xdo("key", "Return")
            until("first option focused", lambda: "Forward" in json.loads(bob.accessible_controls("--focused")))
            bob.xdo("key", "Tab")
            until("Tab returned to the toolbar", lambda: "Options" in json.loads(bob.accessible_controls("--focused")))
            peony = bob.see("Peony", left=440, right=800)
            bob.xdo("mousemove", "--window", bob.window, int(peony["left"]) + 4, int(peony["top"]) + 4, "click", 3)
            bob.button_bounds("Copy link")
            assert {"Reply", "Reply in thread"}.isdisjoint(json.loads(bob.accessible_controls()))
            state(alice, ROOM, "m.room.power_levels", original)
            bob.button_bounds("Reply in thread")
            bob.see("PeonyDraft", left=440, right=800)
        except AssertionError:
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/permission-failure.png")
            print("Focus:", bob.accessible_controls("--focused"), "Actions:", bob.accessible_controls(), flush=True)
            raise
        print("PASS: Bob could react but not reply while encrypted sends were restricted. Restoring permission brought back both replies. Enter opened Options.", flush=True)
        restricted = {**original, "events":{**original["events"], "m.reaction":50}}
        state(alice, ROOM, "m.room.power_levels", restricted)
        def reaction_restricted():
            buttons = json.loads(bob.accessible_controls())
            return "Reply" in buttons and "React" not in buttons
        until("reaction permission revoked with menu open", reaction_restricted)
        state(alice, ROOM, "m.room.power_levels", original)
        bob.press_button("React")
        bob.press_button("React with thumbs up")
        alice.button_bounds("React with 👍, 1")
        bob.focus_button("Add reaction")
        bob.xdo("key", "Return")
        bob.button_bounds("Remove thumbs up")
        state(alice, ROOM, "m.room.power_levels", restricted)
        until("open picker closed when Bob lost permission", lambda:
              {"Add reaction", "Remove thumbs up", "Emoji category: Flags"}.isdisjoint(json.loads(bob.accessible_controls())))
        print("PASS: Enter opened Add reaction. Revoking Bob's permission closed the picker and removed its button.", flush=True)
        peony = bob.see("Peony", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(peony["left"]) + 4, int(peony["top"]) + 4, "click", 3)
        until("only removal allowed", reaction_restricted)
        bob.xdo("key", "Escape")
        bob.press_button("Remove 👍 reaction, 1")
        until("removed reaction reached Alice", lambda: "React with 👍, 1" not in json.loads(alice.accessible_controls()))
        state(alice, ROOM, "m.room.power_levels", original)
        print("PASS: Bob's open menu followed the reaction permission. Losing it still let him remove his own thumbs up.", flush=True)
        alice.press_button("Room info")
        alice.click_room_action("Room settings")
        alice.click("Roles")
        levels = state(alice, ROOM, "m.room.power_levels")
        levels["com.example.setting"] = {"keep": True}
        state(alice, ROOM, "m.room.power_levels", levels)
        bob.press_button("Open room settings")
        bob.press_button("Roles & Permissions")
        bob.press_button("Show privileged members")
        assert "Add privileged members" not in json.loads(bob.accessible_controls())
        change_role(ROOM, "Moderator", cancel=True)
        assert state(bob, ROOM, "m.room.power_levels")["users"].get("@bob:chatrix.test", 0) == 0
        change_role(ROOM, "Moderator")
        until("moderator power on the peer", lambda: state(bob, ROOM, "m.room.power_levels")["users"].get("@bob:chatrix.test") == 50)
        bob.see("Moderator")
        state(bob, ROOM, "m.room.topic", {"topic": "Calendula"})
        assert state(alice, ROOM, "m.room.topic")["topic"] == "Calendula"
        change_role(ROOM, "Member")
        until("restored member level", lambda: state(bob, ROOM, "m.room.power_levels")["users"].get("@bob:chatrix.test") == 0)
        until("Bob disappeared from the privileged list", lambda: all(w["text"] != "Moderator" for w in bob.words()))
        bob.press_button("Show muted members")
        bob.see("matching")
        muted = state(alice, ROOM, "m.room.power_levels")
        muted["users"]["@charlie:chatrix.test"] = -1
        state(alice, ROOM, "m.room.power_levels", muted)
        bob.see("charlie")
        muted["users"].pop("@charlie:chatrix.test")
        state(alice, ROOM, "m.room.power_levels", muted)
        bob.see("matching")
        print("PASS: Bob's open role filters followed his promotion and demotion and Charlie's mute and unmute.", flush=True)
        assert state(alice, ROOM, "m.room.power_levels")["com.example.setting"] == {"keep": True}
        try:
            state(bob, ROOM, "m.room.topic", {"topic": "Denied"})
            raise AssertionError("demoted member could still edit the topic")
        except HTTPError as e:
            assert e.code == 403
        alice.click("Permission", buttons=True)
        alice.click("Find", 26)
        alice.xdo("type", "topic")
        def set_permission(current, label):
            alice.press_button("Change topic · " + current)
            alice.button_bounds("Use custom level")
            alice.press_button(label)
            alice.press_button("Confirm change")
        assert "m.room.topic" not in state(bob, ROOM, kind)["events"]
        set_permission("Moderator 50 (inherited)", "Member")
        until("topic permission changed independently", lambda: state(bob, ROOM, "m.room.power_levels")["events"].get("m.room.topic") == 0)
        state(bob, ROOM, "m.room.topic", {"topic": "Lilac"})
        set_permission("Member 0", "Moderator")
        until("topic permission restored", lambda: state(bob, ROOM, "m.room.power_levels")["events"].get("m.room.topic") == 50)
        assert state(alice, ROOM, "m.room.power_levels")["com.example.setting"] == {"keep": True}
        alice.press_button("Member roles")
        charlie_id = "@charlie:chatrix.test"
        remove_bob = f"Remove {bob_id} from selection"
        remove_charlie = f"Remove {charlie_id} from selection"
        pick_bob, pick_charlie = "bob · " + bob_id, "charlie · " + charlie_id
        def role_buttons():
            return set(json.loads(alice.accessible_controls()))
        def can_apply():
            return alice.accessible_controls("--can-press", "Apply role").strip() == "true"
        levels = state(bob, ROOM, kind)
        alice.press_button("Add privileged members")
        alice.button_bounds("Apply role")
        assert not can_apply() and {pick_bob, pick_charlie}.isdisjoint(role_buttons())
        alice.xdo("type", "bob")
        alice.button_bounds(pick_bob)
        assert pick_charlie not in role_buttons()
        alice.xdo("key", "Tab", "Return")
        alice.button_bounds(remove_bob)
        alice.xdo("type", "charlie")
        alice.button_bounds(pick_charlie)
        assert remove_bob in role_buttons() and pick_bob not in role_buttons()
        alice.press_button(pick_charlie)
        alice.press_button("Moderator")
        alice.press_button("Apply role")
        alice.press_button("Cancel")
        alice.button_bounds(remove_charlie)
        assert state(bob, ROOM, kind) == levels
        alice.xdo("type", "z")
        until("no matching members", lambda: "No matching members" in json.loads(alice.accessible_controls("--status")))
        assert {remove_bob, remove_charlie} <= role_buttons()
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/role-selection.png")
        alice.focus_button(remove_bob)
        alice.xdo("key", "Return")
        until("only Bob removed", lambda: remove_bob not in role_buttons())
        assert remove_charlie in role_buttons() and pick_bob not in role_buttons()
        alice.xdo("key", "BackSpace")
        alice.xdo("type", "bob")
        alice.button_bounds(pick_bob)
        assert remove_charlie in role_buttons()
        alice.press_button(pick_bob)
        alice.button_bounds(remove_bob)
        alice.xdo("key", "shift+BackSpace")
        assert remove_bob in role_buttons()
        alice.xdo("key", "BackSpace")
        until("removed last pick", lambda: remove_bob not in role_buttons())
        assert remove_charlie in role_buttons() and remove_bob not in role_buttons()
        assert state(bob, ROOM, kind) == levels
        alice.press_button("Apply role")
        alice.press_button("Confirm change")
        expected = {**levels, "users":{**levels["users"], charlie_id:50}}
        until("only Charlie promoted to Moderator", lambda: state(bob, ROOM, kind) == expected)
        alice.press_button("Back to members")
        alice.button_bounds(f"charlie · {charlie_id} · Moderator 50")
        state(alice, ROOM, kind, levels)
        alice.button_bounds(f"charlie · {charlie_id} · Member 0")
        print("PASS: typing filtered members on open and after selection. Enter removed Bob outside the filter. Backspace edited the query, then removed the last pick after reselection. Only Charlie received level 50 on confirmation.", flush=True)
        alice.press_button("Add privileged members")
        alice.xdo("type", "bob")
        alice.press_button(pick_bob)
        alice.button_bounds(remove_bob)
        alice.xdo("key", "BackSpace")
        until("selection empty", lambda: remove_bob not in role_buttons())
        assert not can_apply()
        for user in ("bob", "charlie"):
            alice.xdo("type", user)
            alice.press_button(user + " · @" + user + ":chatrix.test")
        alice.press_button("Moderator")
        alice.press_button("Apply role")
        alice.press_button("Cancel")
        until("cancelled grant ready to review again", can_apply)
        assert state(bob, ROOM, kind) == levels
        levels["users"][charlie_id] = 25
        state(alice, ROOM, "m.room.power_levels", levels)
        until("stale selection disabled Apply", lambda: not can_apply())
        assert {remove_bob, remove_charlie} <= role_buttons()
        assert state(alice, ROOM, "m.room.power_levels")["users"] == levels["users"]
        levels["users"][charlie_id] = 0
        state(alice, ROOM, "m.room.power_levels", levels)
        alice.press_button("Apply role")
        alice.press_button("Confirm change")
        def promoted_group():
            saved = state(bob, ROOM, "m.room.power_levels")
            return saved["com.example.setting"] == {"keep":True} and all(
                saved["users"].get(user) == 50 for user in ["@bob:chatrix.test", "@charlie:chatrix.test"])
        until("both selected members promoted", promoted_group)
        print("PASS: cancelling a group promotion left both roles alone. A stale selection changed neither role; retry promoted both members and preserved other power levels.", flush=True)
        alice.click("chat")
        alice.click("Lab", right=70)
        def selected_lab():
            space = json.loads((alice.data / alice.session()["store"] / "selection.json").read_text())["space"]
            return space if space.startswith("!") else None
        space = until("Lab selection saved", selected_lab)
        alice.space_menu("Space settings")
        alice.click("Roles")
        change_role(space, "Moderator")
        until("space role reached the member", lambda: state(bob, space, "m.room.power_levels")["users"].get("@bob:chatrix.test") == 50)
        state(bob, space, "m.space.child", {}, ROOM)
        alice.click("chat")
        alice.button_bounds("Open space menu")
        until("space no longer shows the child", lambda: all(w["text"] != "Encrypted" or int(w["left"]) > 438 for w in alice.words()))
        assert alice.selected() == ROOM
        print("PASS: a promoted member changed the topic and could no longer edit after demotion; a space moderator removed its child without leaving the chat", flush=True)
        bob.click("chat")
        user = "@bob:chatrix.test"
        def levels():
            return state(alice, ROOM, "m.room.power_levels")
        def role_command(desktop, text):
            desktop.type_message(text, left=440)
            desktop.press_button("Send message")
        role_command(alice, "/deop " + user)
        until("removed explicit moderator level", lambda: user not in levels()["users"])
        # A regular member can use the composer but cannot promote Charlie.
        bob.see("PeonyDraft", left=440)
        bob.type_message("", left=440)
        bob.xdo("key", "ctrl+a", "BackSpace")
        role_command(bob, "/op @charlie:chatrix.test 100")
        bob.see("permit", left=440)
        assert levels()["users"]["@charlie:chatrix.test"] == 50
        bob.type_message("", left=440)
        bob.xdo("key", "ctrl+a", "BackSpace")
        role_command(alice, "/op " + user)
        until("default /op level", lambda: levels()["users"].get(user) == 50)
        role_command(alice, "/op " + user + " -1")
        until("custom negative level", lambda: levels()["users"].get(user) == -1)
        until("negative power level blocked posting", lambda: "You do not have permission to post to this room"
              in json.loads(bob.accessible_controls("--status")))
        assert "Send message" not in json.loads(bob.accessible_controls())
        role_command(alice, "/op " + user + " 100")
        until("promoted Bob to admin", lambda: levels()["users"].get(user) == 100)
        for action in ("Cancel", "Change my power level"):
            role_command(bob, "/deop " + user)
            bob.see("lose")
            assert levels()["users"][user] == 100
            bob.press_button(action)
            bob.see("Send", left=440)
        until("confirmed self-demotion", lambda: user not in levels()["users"])
        assert levels()["com.example.setting"] == {"keep": True}
        print("PASS: /op granted level 50, set a custom negative level and denied an unauthorised promotion. Cancelling /deop kept Bob's admin role; confirming removed his override and preserved unrelated power levels.", flush=True)
        sys.exit(0)
    if sys.argv[1:] in (["--upgrade"], ["--upgrade-commands"]):
        bob = Desktop("bob", root, cleanup)
        if sys.argv[1:] == ["--upgrade"]:
            peer_proxy = AdvancedProxy(bob, SERVER)
        else:
            bob.login()
        def request(path, body=None, method=None):
            headers = {"Authorization":"Bearer " + alice.session()["session"]["access_token"], "Content-Type":"application/json"}
            data = None if body is None else json.dumps(body).encode()
            with urlopen(Request(SERVER + "/_matrix/client/v3/" + path, data=data, headers=headers, method=method)) as response:
                return json.load(response)
        def state(room, event, key=""):
            return request("rooms/" + quote(room, safe="") + "/state/" + event + "/" + quote(key, safe=""))
        if sys.argv[1:] == ["--upgrade-commands"]:
            from upgrade_commands_journey import run
            run(alice, bob, SERVER, request, state, until)
            sys.exit(0)
        def selected_space():
            return json.loads((alice.data / alice.session()["store"] / "selection.json").read_text())["space"]
        def advanced(desktop):
            desktop.press_button("Open room settings")
            desktop.press_button("Advanced")
            desktop.see("Internal")
        target = request("capabilities")["capabilities"]["m.room_versions"]["default"]
        request("rooms/" + quote(ROOM, safe="") + "/invite", {"user_id":"@charlie:chatrix.test"})
        for desktop in [alice, bob]:
            desktop.press_button("Room info")
            advanced(desktop)
            desktop.see("Recommended")
            desktop.press_button("Copy ID")
            assert desktop.run("xclip", "-selection", "clipboard", "-o").stdout == ROOM
        assert "Upgrade" not in json.loads(bob.accessible_controls())
        peer_proxy.permissions(bob, ROOM, target, request, state, until)
        alice.xdo("windowsize", "--sync", alice.window, 640, 560)
        alice.press_button("Upgrade")
        tabs = json.loads(alice.accessible_controls("--tabs"))
        assert [name for name, selected, *_ in tabs if selected] == ["Advanced"]
        def visible_review(label):
            x, y, w, h = alice.button_bounds(label)
            return 324 <= x and x + w <= 582 and 135 <= y and y + h <= 528
        assert not visible_review("Cancel")
        alice.focus_button("Back to General")
        alice.xdo("key", "Page_Down")
        until("paged to Cancel", lambda: visible_review("Cancel"))
        alice.xdo("mousemove", "--window", alice.window, 410, 410, "click", "--repeat", 10, 4)
        until("wheel returned to navigation", lambda: visible_review("Back to General"))
        alice.focus_button("Copy ID")
        alice.xdo("key", "Tab", "Tab")
        until("Tab revealed the invitation choice", lambda: visible_review("Invite members to the replacement: on"))
        assert json.loads(alice.accessible_controls("--tabs")) == tabs
        alice.press_button("Invite members to the replacement: on")
        alice.press_button("Report a problem")
        until("local diagnostic archive offered", lambda: "Download logs" in json.loads(alice.accessible_controls()))
        assert not json.loads(alice.accessible_controls("--tabs"))
        assert "Send logs" not in json.loads(alice.accessible_controls())
        alice.press_button("Back to upgrade")
        until("report kept the invitation choice", lambda: "Invite members to the replacement: off" in json.loads(alice.accessible_controls()))
        assert visible_review("Back to General") and "Back to General" in json.loads(alice.accessible_controls("--focused"))
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        print("PASS: Advanced stayed selected while paging, wheeling and tabbing at 640 × 560. Report return restored visible focus.", flush=True)
        alice.press_button("Cancel")
        try:
            state(ROOM, "m.room.tombstone")
            raise AssertionError("cancelling an upgrade tombstoned the room")
        except HTTPError as error:
            assert error.code == 404
        alice.press_button("Upgrade")
        until("fresh upgrade includes invitations by default", lambda: "Invite members to the replacement: on" in json.loads(alice.accessible_controls()))
        peer_proxy.sync.clear()
        owner_proxy.confirm(alice, ROOM, target, until)
        room = state(ROOM, "m.room.tombstone")["replacement_room"]
        for user in ["@bob:chatrix.test", "@charlie:chatrix.test"]:
            assert state(room, "m.room.member", user)["membership"] == "invite"
        assert state(room, "m.room.create")["room_version"] == target
        predecessor = state(room, "m.room.create")["predecessor"]
        assert predecessor["room_id"] == ROOM
        owner_proxy.retry_links(alice, ROOM, room, until)
        peer_proxy.replacement(bob, ROOM, room, until)
        assert state(room, "m.room.member", "@bob:chatrix.test")["membership"] == "join"
        alice.press_button("Open replacement")
        until("opened the replacement", lambda: alice.selected() == room)
        advanced(alice)
        alice.press_button("Copy ID")
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == room
        alice.press_button("Open predecessor")
        until("returned to the old timeline", lambda: alice.selected() == ROOM)
        if predecessor.get("event_id"):
            alice.see("live", left=440)
            print("PASS: the predecessor link opened the old event in timeline context.", flush=True)
        alice.click("Lab", right=70)
        space = selected_space()
        request("rooms/" + quote(space, safe="") + "/invite", {"user_id":"@bob:chatrix.test"})
        assert state(space, "m.space.child", room)["via"] and not state(space, "m.space.child", ROOM).get("via")
        alice.space_menu("Space settings")
        alice.press_button("Advanced")
        alice.press_button("Upgrade")
        alice.press_button("Invite members to the replacement: on")
        until("space member invitations turned off", lambda: "Invite members to the replacement: off" in json.loads(alice.accessible_controls()))
        alice.press_button("Confirm upgrade to " + target)
        alice.press_button("Open replacement")
        new_space = state(space, "m.room.tombstone")["replacement_room"]
        create = state(new_space, "m.room.create")
        assert create["type"] == "m.space" and create["room_version"] == target
        assert create["predecessor"]["room_id"] == space
        assert owner_proxy.posts == [(ROOM, target), (space, target)]
        until("selected the replacement space", lambda: selected_space() == new_space)
        assert state(new_space, "m.space.child", room)["via"]
        assert not any(e["type"] == "m.room.member" and e["state_key"] == "@bob:chatrix.test"
                       for e in request("rooms/" + quote(new_space, safe="") + "/state"))
        print("PASS: the replacement room invited both Bob and the pending invitee Charlie. Turning invitations off for the space left Bob uninvited there.", flush=True)
        assert alice.selected() == ROOM
        alice.space_menu("Space settings")
        alice.press_button("Advanced")
        alice.press_button("Open predecessor")
        until("returned to the original space", lambda: selected_space() == space)
        assert alice.selected() == ROOM
        print("PASS: upgraded an unstable room and its parent space; preserved child links, opened the replacement and returned to predecessor history", flush=True)
        advanced(alice)
        alice.button_bounds("Open replacement")
        owner_proxy.sync.clear()
        path = "rooms/" + quote(ROOM, safe="") + "/"
        request(path + "state/m.room.tombstone", {"body":"Changed destination", "replacement_room":new_space}, "PUT")
        alice.press_button("Refresh information")
        alice.button_bounds("Open replacement")
        alice.button_bounds("Update space links")
        alice.press_button("Open replacement")
        until("opened the changed destination before sync", lambda: selected_space() == new_space)
        assert alice.selected() == ROOM
        print("PASS: Refresh opened the new space while sync still named the previous replacement room.", flush=True)
        advanced(alice)
        alice.press_button("Refresh information")
        alice.button_bounds("Open replacement")
        event = next(e["event_id"] for e in request(path + "state") if e["type"] == "m.room.tombstone")
        request(path + "redact/" + quote(event, safe="") + "/remove-upgrade", {}, "PUT")
        alice.press_button("Open replacement")
        until("stale replacement rejected", lambda: "replacement changed" in alice.accessible_controls("--status"))
        owner_proxy.sync.set()
        until("redaction hid Advanced links", lambda: {"Open replacement", "Update space links", "Upgrade"}
              .isdisjoint(json.loads(alice.accessible_controls())))
        assert alice.selected() == ROOM
        alice.press_button("Back to chat")
        print("PASS: Open replacement rejected a redacted tombstone before sync. Both Advanced links disappeared after sync.", flush=True)
        outside = next(r for r in request("joined_rooms")["joined_rooms"] if state(r, "m.room.name")["name"] == "Outside space")
        landmark = request("rooms/" + quote(outside, safe="") + "/send/m.room.message/landmark",
                           {"msgtype":"m.text", "body":"Snowberry"}, "PUT")
        request("createRoom", {"name":"Conservatory", "room_version":"11", "creation_content":{
            "m.federate":False, "predecessor":{"room_id":outside, "event_id":landmark["event_id"]}}})
        alice.all_rooms()
        if any(w["text"] == "Back" and 70 < int(w["left"]) < 438 for w in alice.words()):
            alice.click("Back", left=70, right=438)
        alice.click("Conservatory", left=70, right=438)
        advanced(alice)
        alice.see("federate")
        alice.press_button("Open predecessor")
        alice.see("Snowberry", left=440, right=800)
        alice.see("live", left=440)
        print("PASS: Advanced identified a non-federating room and opened the event named by its predecessor in timeline context.", flush=True)
        from join_rule_upgrade_journey import run as check_join_upgrades
        check_join_upgrades(alice, bob, SERVER, request, state, until, owner_proxy)
        sys.exit(0)
    if sys.argv[1:] == ["--addresses"]:
        bob = Desktop("bob", root, cleanup)
        bob.login()
        headers = {"Authorization": "Bearer " + bob.session()["session"]["access_token"]}
        alias = "#meadow:chatrix.test"
        def get(path):
            try:
                with urlopen(Request(SERVER + "/_matrix/client/v3/" + path, headers=headers)) as response:
                    return json.load(response)
            except HTTPError as e:
                if e.code != 404:
                    raise
                return {}
        def published():
            return get("rooms/" + quote(ROOM, safe="") + "/state/m.room.canonical_alias")
        def resolve():
            return get("directory/room/" + quote(alias, safe="")).get("room_id")
        for desktop in [alice, bob]:
            desktop.press_button("Room info")
            desktop.click_room_action("Room settings")
            desktop.click("addresses")
        bob.press_button("Show local addresses")
        alice.see("Create", buttons=True)
        alice.click("Enter", 27)
        alice.xdo("type", "meadow")
        alice.check_focused_text("meadow")
        alice.click("Create", buttons=True)
        until("alias resolves for the peer", lambda: resolve() == ROOM)
        until("first address published as main", lambda: published().get("alias") == alias)
        bob.click("Refresh")
        bob.see("Delete", buttons=True)
        assert not any(w["text"].lower() == "clear" for w in bob.words(True))
        bob.click("Delete", buttons=True)
        bob.click("Confirm", buttons=True)
        bob.see("permission")
        assert resolve() == ROOM
        alice.press_button("Hide local addresses")
        assert "Delete local address: " + alias not in json.loads(alice.accessible_controls())
        alice.click("Alternative", 27)
        alice.xdo("type", alias)
        alice.press_button("Add alternative")
        until("alternative published", lambda: alias in published().get("alt_aliases", []))
        alice.press_button("Clear main address: " + alias)
        until("clearing main preserved alternative", lambda: (state := published()).get("alias") is None and alias in state.get("alt_aliases", []))
        alice.button_bounds("Set as main: " + alias)
        bob.press_button("Back to chat")
        bob.click("DM", left=70, right=438)
        bob.see("Welcome", left=440)
        bob.xdo("key", "ctrl+k")
        bob.button_bounds("Close room switcher")
        bob.xdo("type", "#MEADOW")
        until("only the alternative address matched in the switcher", lambda:
              "Open Encrypted workshop" in (labels := json.loads(bob.accessible_controls()))
              and "Open Workshop DM" not in labels)
        bob.xdo("key", "Escape")
        until("switcher dismissed", lambda: "Close room switcher" not in json.loads(bob.accessible_controls()))
        welcome = bob.see("Welcome", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(welcome["left"]) + 4, int(welcome["top"]) + 4, "click", 3)
        bob.press_button("Forward")
        bob.button_bounds("Close Forward")
        bob.xdo("type", "meadow")
        bob.see("meadow", left=300, right=820)
        until("alternative address in Forward", lambda:
              [b for b in json.loads(bob.accessible_controls()) if b.startswith("Send: ")] == ["Send: Encrypted workshop"])
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/forward-alias.png")
        alice.press_button("Set as main: " + alias)
        until("main restored", lambda: published().get("alias") == alias)
        alice.button_bounds("Clear main address: " + alias)
        alice.press_button("Unlist alternative: " + alias)
        alice.press_button("Confirm unlisting: " + alias)
        until("unlisted address still resolves", lambda: alias not in published().get("alt_aliases", []) and resolve() == ROOM)
        until("alternative removed in the editor", lambda:
              alias + " · alternative" not in json.loads(alice.accessible_controls("--status"))
              and "Confirm unlisting: " + alias not in json.loads(alice.accessible_controls()))
        bob.button_bounds("Send: Encrypted workshop")
        alice.press_button("Back to General")
        alice.press_button("Room addresses")
        alice.press_button("Show local addresses")
        alice.click("Delete", buttons=True)
        alice.click("Cancel", buttons=True)
        assert resolve() == ROOM
        alice.click("Delete", buttons=True)
        alice.click("Confirm", buttons=True)
        until("deleted address no longer resolves", lambda: not resolve() and published().get("alias") != alias)
        until("no destination for deleted alias", lambda: "Send: Encrypted workshop" not in json.loads(bob.accessible_controls()))
        bob.see("matching", left=280, right=820)
        bob.xdo("key", "Return", "Escape")
        bob.see("Welcome", left=440)
        print("PASS: Ctrl+K and Forward found the alternative address with no main address. Removing the last published address cleared the result while Forward stayed open.", flush=True)
        alice.click("chat")
        assert alice.selected() == ROOM
        print("PASS: a peer resolved the local address, saw independent main and alternative changes and could not delete it; the owner cancelled then deleted it", flush=True)
        from space_addresses_journey import run
        run(alice, bob, SERVER, get, until)
        sys.exit(0)
    if sys.argv[1:] == ["--spaces"]:
        session = alice.session()["session"]
        headers = {"Authorization": "Bearer " + session["access_token"]}
        def selected_space():
            return json.loads((alice.data / alice.session()["store"] / "selection.json").read_text())["space"]
        def state(room, event):
            url = SERVER + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/state/" + event
            with urlopen(Request(url, headers=headers)) as response:
                return json.load(response)
        alice.type_message("Seedling")
        alice.xdo("key", "ctrl+2")
        alice.button_bounds("Open space menu")
        lab = selected_space()
        assert lab.startswith("!")
        alice.xdo("key", "ctrl+9")
        alice.xdo("type", "s")
        alice.see("Seedlings", left=440)
        assert selected_space() == lab
        alice.xdo("key", "ctrl+1")
        until("Home from the composer", lambda: selected_space() == "home-space")
        assert alice.selected() == ROOM
        alice.xdo("key", "ctrl+a", "BackSpace")
        print("PASS: number shortcuts switched the spaces rail from the composer, kept its draft and ignored a missing ninth space.", flush=True)
        alice.xdo("mousemove", "--window", alice.window, 437, 360, "click", "--repeat", 2, 1)
        x, y, w, h = alice.button_bounds("Create space")
        assert (w, h) == (40, 40)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
        alice.click("Cancel")
        alice.xdo("mousemove", "--window", alice.window, 74, 360, "click", 1)
        alice.press_button("Expand spaces")
        alice.see("Create", right=240)
        alice.press_button("Collapse spaces")
        before = selected_space()
        for name, public in [("Fern", False), ("Iris", True)]:
            alice.xdo("mousemove", "--window", alice.window, 500, 400)
            until("Create space keyboard focus", lambda: alice.accessible_controls("--focus-if-present", "Create space").strip() == "focused")
            alice.xdo("key", "Return" if public else "space")
            alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-create-space-form.png"))
            # Timeline state events can also contain "name".
            input_name = until("space name field", lambda: next((r for r in alice.words()
                              if r["text"].casefold() == "name" and int(r["left"]) < 290), None))
            alice.xdo("mousemove", "--window", alice.window, int(input_name["left"]) + 3, int(input_name["top"]) + 4, "click", 1)
            alice.xdo("type", name)
            alice.click("Description")
            alice.xdo("type", "Garden notes")
            if public:
                alice.click("Private")
                alice.click("localpart")
                alice.xdo("type", "garden-iris")
            alice.click("Save")
            space = until("new space selected", lambda: (value := selected_space()) != before and value.startswith("!") and value)
            alice.button_bounds(name)
            assert state(space, "m.room.create")["type"] == "m.space"
            assert state(space, "m.room.join_rules")["join_rule"] == ("public" if public else "invite")
            assert state(space, "m.room.history_visibility")["history_visibility"] == ("world_readable" if public else "invited")
            assert state(space, "m.room.power_levels")["events_default"] == 100
            assert state(space, "m.room.topic")["topic"] == "Garden notes"
            if public:
                assert state(space, "m.room.canonical_alias")["alias"] == "#garden-iris:chatrix.test"
            else:
                private = space
            before = space
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.button_bounds("Iris")
        assert selected_space() == before and alice.selected() == ROOM
        print("PASS: the 40 px Create space icon opened by pointer, Space and Enter; the expanded rail showed its label. Created private and public spaces, checked state, public alias and restored selection.", flush=True)
        alice.see("yet", left=70, right=438)
        alice.focus_button("Start chat")
        alice.xdo("key", "Return")
        alice.button_bounds("Find or message")
        alice.press_button("Back to rooms")
        alice.press_button("New room")
        alice.see("Iris", left=70, right=438)
        alice.button_bounds("Public and listed")
        alice.press_button("Cancel room creation")
        alice.press_button("Filter by Rooms")
        until("empty Rooms filter", lambda: "You’re not in any room yet" in json.loads(alice.accessible_controls("--status")))
        assert "New room" not in json.loads(alice.accessible_controls())
        alice.press_button("Filter by Rooms")
        alice.button_bounds("New room")
        assert selected_space() == before and alice.selected() == ROOM
        print("PASS: empty Iris opened Start chat by keyboard and New room with Iris's public default. Cancelling and toggling Rooms kept the selected space and chat.", flush=True)
        alice.space_menu("Space home")
        for name, order in [("Fern", "Z"), ("Outside", "A")]:
            alice.click(name, left=70)
            alice.click("Suggested", left=70)
            alice.click("Sort", left=70)
            alice.xdo("type", order)
            alice.click("Add", left=70)
            alice.see("subspaces")
        def positions():
            return {w["text"]: int(w["top"]) for w in alice.words() if 70 < int(w["left"]) < 440}
        until("room sorted before subspace", lambda: (p := positions()).get("Outside", 1000) < p.get("Fern", 0))
        path = "m.space.child/" + quote(private, safe="")
        assert state(before, path) == {"suggested": True, "order": "Z", "via": ["chatrix.test"]}
        reverse = "m.space.parent/" + quote(before, safe="")
        assert state(private, reverse)["via"] == ["chatrix.test"]
        alice.click("Fern", left=70)
        alice.click("Z", left=70)
        alice.xdo("key", "ctrl+a")
        alice.xdo("type", "0")
        alice.click("Save", left=70)
        until("subspace reordered before room", lambda: (p := positions()).get("Fern", 1000) < p.get("Outside", 0))
        alice.click("Back", left=70)
        alice.press_button("Expand Iris")
        alice.press_button("Fern")
        until("open subspace without leaving chat", lambda: selected_space() == private and alice.selected() == ROOM)
        alice.press_button("Collapse spaces")
        alice.button_bounds("Expand spaces")
        alice.space_menu("Space home")
        alice.click("Encrypted", left=70, right=438)
        alice.click("Add", left=70, right=438)
        alice.see("subspaces")
        assert state(private, "m.space.child/" + quote(ROOM, safe=""))["via"]
        alice.click("Back", left=70)
        alice.click("Iris", right=70)
        until("selected parent from rail", lambda: selected_space() == before)
        alice.see("Encrypted", left=70, right=438)
        alice.see("Outside", left=70, right=438)
        assert "DM" not in positions()
        alice.space_menu("Space home")
        alice.click("Fern", left=70)
        alice.click("Remove", left=70)
        alice.click("removal", left=70)
        until("removed relationship in both rooms", lambda: state(before, path) == {} and state(private, reverse) == {})
        alice.click("Back", left=70)
        until("unlinked subspace rooms disappear from parent", lambda: "Outside space" in (rows := json.loads(alice.accessible_controls())) and "Encrypted workshop" not in rows)
        assert alice.selected() == ROOM
        print("PASS: linked a suggested room and subspace, changed their order and removed the inverse relationship", flush=True)
        def space_settings():
            alice.space_menu("Space settings")
            alice.see("General")
        def leave_dialog():
            alice.xdo("mousemove", "--window", alice.window, 560, 580, "click", "--repeat", 12, 5)
            alice.click("Leave", buttons=True)
            alice.see("Confirm", buttons=True)
        def joined():
            with urlopen(Request(SERVER + "/_matrix/client/v3/joined_rooms", headers=headers)) as response:
                return set(json.load(response)["joined_rooms"])
        def put(path, content):
            req = Request(SERVER + "/_matrix/client/v3/" + path, json.dumps(content).encode(),
                          {**headers, "Content-Type": "application/json"}, method="PUT")
            with urlopen(req) as response:
                assert response.status == 200
        def leave_count(n):
            status = f"Child rooms and spaces to leave: {n}"
            until(status, lambda: status in json.loads(alice.accessible_controls("--status")))
        def choose_after_all():
            alice.press_button("All")
            leave_count(3)
            alice.press_button("Choose rooms")
            leave_count(0)
        def search_children(query, *expected):
            alice.xdo("type", query)
            names = {"Outside space", "Lab", "Encrypted workshop", "Workshop DM"}
            rows = names | {"✓ " + name for name in names}
            until(f"leave results for {query!r}: {expected}",
                  lambda: rows.intersection(json.loads(alice.accessible_controls())) == set(expected))
        with urlopen(Request(SERVER + "/_matrix/client/v3/rooms/" + quote(before, safe="") + "/state", headers=headers)) as response:
            outside = next(e["state_key"] for e in json.load(response) if e["type"] == "m.space.child" and e["content"].get("via"))
        main, alternative = "#meadow:chatrix.test", "#green-house:chatrix.test"
        for address in (main, alternative):
            put("directory/room/" + quote(address, safe=""), {"room_id": outside})
        put("rooms/" + quote(outside, safe="") + "/state/m.room.canonical_alias", {"alias": main, "alt_aliases": [alternative]})
        put("rooms/" + quote(before, safe="") + "/state/m.space.child/" + quote(lab, safe=""), {"via": ["chatrix.test"]})
        alice.button_bounds("Encrypted workshop")
        memberships = joined()
        dm = next(room for room in memberships if state(room, "m.room.name")["name"] == "Workshop DM")
        space_settings()
        leave_dialog()
        alice.see("Iris?")
        leave_count(0)
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            choose_after_all()
            search_children("  SiDe SpA  ", "Outside space")
            alice.press_button("Outside space")
            leave_count(1)
            for address in (main.upper(), "green-h0use"):
                alice.press_button("Clear search")
                search_children(address, "✓ Outside space")
            alice.press_button("Clear search")
            search_children("workshop", "Encrypted workshop")
            alice.press_button("Encrypted workshop")
            leave_count(2)
            alice.press_button("Clear search")
            search_children("missing")
            alice.xdo("key", "Return")
            until("empty leave search", lambda: "No results" in json.loads(alice.accessible_controls("--status")))
            leave_count(2)
            alice.press_button("Cancel")
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        alice.press_button("Back to chat")
        alice.button_bounds("Open space menu")
        assert joined() == memberships and selected_space() == before and alice.selected() == ROOM
        print("PASS: with Synapse paused, Choose rooms started empty after All and found children by name and both addresses. Cancel kept all memberships.", flush=True)
        alice.type_room_draft("IrisDraft")
        def space_details():
            return [state(before, event) for event in ("m.room.canonical_alias", "m.room.join_rules",
                    "m.room.history_visibility", "m.room.power_levels", "m.space.child/" + quote(lab, safe=""))]
        original_details = space_details()
        space_settings()
        sample = root / "plum.png"
        subprocess.run(["convert", "-size", "48x48", "xc:#9d4671", str(sample)], check=True)
        alice.click("Choose", buttons=True)
        alice.pick_file(sample)
        until("space image preview", lambda: alice.swatch((157, 70, 113)))
        alice.click("Name", 27)
        alice.xdo("key", "ctrl+a", "type", "Cancelled")
        alice.click("Description", 27)
        alice.xdo("key", "ctrl+a", "type", "Discard this")
        alice.press_button("Cancel")
        until("space preview discarded", lambda: not alice.swatch((157, 70, 113)))
        alice.click("Description", 27)
        alice.check_focused_text("Garden notes")
        alice.click("Name", 27)
        alice.check_focused_text("Iris")
        assert state(before, "m.room.name")["name"] == "Iris"
        assert state(before, "m.room.topic")["topic"] == "Garden notes"
        assert "Save changes" not in json.loads(alice.accessible_controls())
        alice.xdo("key", "BackSpace")
        alice.press_button("Save changes")
        until("explicit space name cleared", lambda: state(before, "m.room.name")["name"] == "")
        alice.press_button("Back to chat")
        alice.button_bounds("garden-iris", 0, 70)
        space_settings()
        alice.click("Name", 27)
        alice.check_focused_text("#garden-iris:chatrix.test")
        assert "Save changes" not in json.loads(alice.accessible_controls())
        alice.click("Choose", buttons=True)
        alice.pick_file(sample)
        until("space image preview after cancellation", lambda: alice.swatch((157, 70, 113)))
        alice.click("Name", 27)
        alice.xdo("key", "ctrl+a", "type", "Lupin")
        alice.click("Description", 27)
        alice.xdo("key", "ctrl+a", "type", "Botanical notes")
        alice.press_button("Save changes")
        def saved_picture():
            try:
                return state(before, "m.room.avatar").get("url")
            except HTTPError as e:
                if e.code != 404:
                    raise
        until("space picture published", saved_picture)
        until("space profile saved", lambda: "Save changes" not in json.loads(alice.accessible_controls()))
        assert state(before, "m.room.name")["name"] == "Lupin"
        assert state(before, "m.room.avatar")["url"] and state(before, "m.room.topic")["topic"] == "Botanical notes"
        # A change consisting solely of padding is still a space rename.
        padded = "  Lupin  "
        alice.click("Name", 27)
        alice.xdo("key", "ctrl+a", "type", padded)
        alice.press_button("Save changes")
        until("space name kept both margins", lambda: state(before, "m.room.name")["name"] == padded)
        until("space name saved", lambda: "Save changes" not in json.loads(alice.accessible_controls()))
        alice.click("Description", 27)
        alice.xdo("key", "ctrl+a", "type", "Pending")
        alice.button_bounds("Save changes")
        alice.xdo("key", "Escape")
        until("new space image in rail", lambda: alice.color_area((157, 70, 113), "68x740+0+0") > 250)
        space_settings()
        alice.click("Name", 27)
        alice.check_focused_text(padded)
        alice.click("Description", 27)
        alice.check_focused_text("Botanical notes")
        assert "Save changes" not in json.loads(alice.accessible_controls())
        assert state(before, "m.room.topic")["topic"] == "Botanical notes"
        alice.xdo("key", "BackSpace")
        alice.press_button("Save changes")
        until("description saved", lambda: "Save changes" not in json.loads(alice.accessible_controls()))
        assert_empty_topic(state(before, "m.room.topic"))
        alice.press_button("Back to chat")
        space_settings()
        alice.click("Description", 27)
        alice.xdo("type", "Probe")
        alice.check_focused_text("Probe")
        alice.press_button("Back to chat")
        alice.see("IrisDraft", left=440)
        assert state(before, "m.room.name")["name"] == padded and space_details() == original_details
        assert selected_space() == before and alice.selected() == ROOM
        print("PASS: Cancel restored Iris and clearing it exposed the full alias. General and Synapse kept the padding around Lupin. Escape discarded a pending description. Clearing it kept the name and draft.", flush=True)
        alice.click("Fern", right=70)
        space_settings()
        leave_dialog()
        alice.click("Cancel")
        assert private in joined()
        leave_dialog()
        alice.click("Confirm")
        until("left Fern and kept encrypted child", lambda: private not in (ids := joined()) and ROOM in ids)
        alice.click("Lupin", right=70)
        space_settings()
        leave_dialog()
        # A child linked after the review opened must stay out of this selection.
        put("rooms/" + quote(before, safe="") + "/state/m.space.child/" + quote(dm, safe=""), {"via": ["chatrix.test"]})
        choose_after_all()
        search_children(alternative, "Outside space")
        alice.press_button("Outside space")
        alice.press_button("Clear search")
        search_children("lab", "Lab")
        alice.press_button("Lab")
        alice.press_button("Clear search")
        alice.button_bounds("✓ Outside space")
        alice.button_bounds("✓ Lab")
        search_children("workshop", "Encrypted workshop")
        leave_count(2)
        alice.press_button("Confirm leave")
        until("left only Fern, Lupin and the two selected children",
              lambda: joined() == memberships - {private, before, outside, lab})
        until("left space deselected", lambda: selected_space() == "")
        assert alice.selected() == ROOM
        print("PASS: Synapse confirmed leaving renamed Lupin and both hidden selections. The unchecked workshop stayed open and the newly linked DM stayed joined.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--receipt-group"]:
        from receipt_visibility_journey import group
        group(alice, SERVER, ROOM, until)
        sys.exit(0)
    if sys.argv[1:] == ["--receipts"]:
        from receipt_visibility_journey import bob_receipt, highlighted, public_only, run, widget_chat
        from session_record_journey import account_data
        bob = Desktop("bob", root, cleanup)
        bob.login()
        room_api = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="")
        settings = "im.vector.web.settings"
        def latest():
            headers = {"Authorization": "Bearer " + bob.session()["session"]["access_token"]}
            with urlopen(Request(room_api + "/messages?dir=b&limit=10", headers=headers)) as response:
                return next(e["event_id"] for e in json.load(response)["chunk"]
                            if e["type"] == "m.room.encrypted" and e["sender"] == "@alice:chatrix.test")
        def receipt_positions():
            query = "select receipt_type,event_id from receipts_linearized where room_id=? and user_id=?"
            return json.loads(subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
                "import sqlite3,json,sys; print(json.dumps(dict(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]))))",
                query, ROOM, "@bob:chatrix.test"], text=True))
        def send_covered(body, previous):
            before = receipt_positions()
            alice.send(body)
            alice.see(body, left=440)
            event = until("encrypted " + body, lambda: (e := latest()) != previous and e)
            # Wait for Bob's window to sync past the send while Preferences
            # still covers the room. Visibility is independent of sharing.
            session = bob.session()["session"]
            saved = account_data(SERVER, session, settings)
            account_data(SERVER, session, settings, {**saved, "hideReadReceipts": True})
            bob.button_bounds("Show read receipts: off")
            account_data(SERVER, session, settings, saved)
            bob.button_bounds("Show read receipts: on")
            assert receipt_positions() == before, f"a covered timeline sent a receipt for {body}"
            bob.press_button("Back to chat")
            bob.see(body, left=440)
            return event
        alice.send("Marigold")
        bob.see("Marigold")
        event = latest()
        until("Bob shared the read position", lambda: receipt_positions().get("m.read") == event)
        try:
            until("Bob's read receipt on Marigold", lambda: bob_receipt(alice, "Marigold"))
        finally:
            alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "receipt.png"))
        alice.press_button("Read by bob")
        alice.button_bounds("Close read receipts")
        reader = until("Bob and his receipt time", lambda: next((label for label in json.loads(alice.accessible_controls())
                       if re.fullmatch(r"View profile: bob, Today \d{1,2}:\d\d", label)), None))
        alice.press_button(reader)
        alice.button_bounds("Send message to bob")
        alice.press_button("Back to People")
        alice.press_button("Read by bob")
        alice.button_bounds("Close read receipts")
        alice.xdo("key", "Escape")
        until("Escape closed receipt details", lambda: "Close read receipts" not in json.loads(alice.accessible_controls()))
        print("PASS: Bob's receipt showed the local day and time. His name opened his profile, and Escape closed the reopened list.", flush=True)
        alice.open_settings()
        alice.click("Preferences")
        alice.press_button("Show read receipts: on")
        alice.press_button("Back to chat")
        until("hidden receipt", lambda: bob_receipt(alice, "Marigold", shown=False))
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        until("receipt still hidden after restart", lambda: bob_receipt(alice, "Marigold", shown=False))
        alice.open_settings()
        alice.click("Preferences")
        alice.press_button("Restore default receipt visibility")
        alice.press_button("Back to chat")
        until("reset shows the existing receipt", lambda: bob_receipt(alice, "Marigold"))
        print("PASS: Bob's read receipt appeared on Alice's encrypted timeline; hiding persisted after restart and resetting showed it again.", flush=True)
        bob.open_settings()
        bob.click("Preferences")
        bob.press_button("Send public receipts: on")
        until("account receipt override", lambda: "Use default receipt sharing" in json.loads(bob.accessible_controls()))
        assert account_data(SERVER, bob.session()["session"], settings)["sendReadReceipts"] is False
        private = send_covered("Coriander", event)
        until("private position advanced", lambda: receipt_positions().get("m.read.private") == private)
        assert receipt_positions()["m.read"] == event and bob_receipt(alice, "Marigold")
        assert not bob_receipt(alice, "Coriander")
        alice.open_member("bob")
        alice.press_button("Jump to read receipt")
        until("only Bob's public position highlighted", lambda: highlighted(alice, "Marigold"))
        assert not highlighted(alice, "Coriander")
        alice.press_button("Close profile")
        print("PASS: Bob read Coriander privately. Jump to read receipt still highlighted Marigold for Alice.", flush=True)
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.see("Coriander")
        bob.open_settings()
        bob.click("Preferences")
        bob.press_button("Use default receipt sharing")
        bob.button_bounds("Send public receipts: on")
        assert "sendReadReceipts" not in account_data(SERVER, bob.session()["session"], settings)
        event = send_covered("Hyacinth", private)
        try:
            until("restored public receipt reached the homeserver", lambda: receipt_positions().get("m.read") == event)
            until("Bob's public receipt on Hyacinth", lambda: bob_receipt(alice, "Hyacinth"))
            assert receipt_positions()["m.read.private"] == private
        finally:
            alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "receipt-hyacinth.png"))
        print("PASS: neither receipt advanced behind Preferences. After reset Alice saw Bob on Hyacinth. Synapse kept his private position on Coriander.", flush=True)
        bob.open_settings()
        bob.press_button("Preferences")
        bob.press_button("Send public receipts on this device: on")
        bob.button_bounds("Use account receipt sharing")
        bob.press_button("Back to chat")
        bob.type_room_draft("PrivateDraft")
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.see("PrivateDraft", left=440)
        alice.send("Gentian")
        bob.see("Gentian", left=440)
        device_only = latest()
        until("device sent only a private receipt", lambda: receipt_positions().get("m.read.private") == device_only)
        assert receipt_positions()["m.read"] == event and bob_receipt(alice, "Hyacinth")
        assert not bob_receipt(alice, "Gentian")
        bob.open_settings()
        bob.press_button("Preferences")
        bob.button_bounds("Send public receipts: on")
        bob.button_bounds("Send public receipts on this device: off")
        peer = Desktop("bob-laptop", root, cleanup)
        peer.sign_in("bob")
        peer.button_bounds("Room info: Encrypted workshop")
        alice.send("Lavender")
        alice.see("Lavender", left=440)
        public = until("new event for second device", lambda: (e := latest()) != device_only and e)
        until("second device sent a public receipt", lambda: receipt_positions().get("m.read") == public)
        until("second device receipt visible", lambda: bob_receipt(alice, "Lavender"))
        peer.xdo("key", "alt+F4")
        assert peer.app.wait(timeout=15) == 0
        bob.press_button("Use account receipt sharing")
        bob.press_button("Back to chat")
        bob.see("PrivateDraft", left=440)
        alice.send("Clover")
        bob.see("Clover", left=440)
        restored = latest()
        until("device reset restored public delivery", lambda: receipt_positions().get("m.read") == restored)
        until("reset receipt visible", lambda: bob_receipt(alice, "Clover"))
        print("PASS: a device-only private receipt survived restart. Bob's laptop sent public receipts. Reset restored public delivery on the first device without losing its draft.", flush=True)
        widget_chat(alice, bob, SERVER, latest, receipt_positions, until)
        run(alice, bob, lambda: Desktop("laptop", root, cleanup), SERVER, until)
        public_only(lambda name: Desktop(name, root, cleanup), SERVER, root, cleanup, stop, until)
        sys.exit(0)
    if sys.argv[1:] in (["--notification-prompt"], ["--room-notifications"], ["--message-notifications"], ["--grouped-notifications"], ["--event-notifications"], ["--keyword-notifications"], ["--room-sound"], ["--room-activity"], ["--notification-email"], ["--commands"], ["--threads"], ["--send-queue"], ["--thread-activity"], ["--polls"], ["--links"], ["--room-calls"], ["--bridges"], ["--mjolnir"]):
        bob = Desktop("bob", root, cleanup)
        if sys.argv[1:] == ["--notification-prompt"]:
            bob.sign_in()
        elif sys.argv[1:] == ["--room-sound"]:
            from room_sound_journey import SoundWrites
            sound_writes = SoundWrites(bob, SERVER)
        elif sys.argv[1:] != ["--send-queue"]:
            bob.login()
        def api(desktop, path, method="GET", data=None):
            headers = {"Authorization": "Bearer " + desktop.session()["session"]["access_token"], "Content-Type": "application/json"}
            with urlopen(Request(SERVER + "/_matrix/client/v3/" + path, method=method, headers=headers,
                                 data=json.dumps(data).encode() if data is not None else None)) as response:
                return json.load(response)
        if sys.argv[1:] == ["--notification-prompt"]:
            from notification_journeys import desktop_prompt
            desktop_prompt(alice, bob, lambda: Desktop("laptop", root, cleanup), api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--polls"]:
            from poll_journey import polls
            polls(alice, bob, api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--send-queue"]:
            from send_queue_journey import run
            run(alice, bob, api, until, SERVER, cleanup)
            sys.exit(0)
        if sys.argv[1:] == ["--links"]:
            from link_journey import links
            links(alice, bob, api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--room-calls"]:
            from room_call_journey import call_permissions
            call_permissions(alice, bob, api, ROOM)
            sys.exit(0)
        if sys.argv[1:] == ["--bridges"]:
            from bridge_journey import bridges
            bridges(alice, bob, api, ROOM, until)
            sys.exit(0)
        if sys.argv[1:] == ["--mjolnir"]:
            from mjolnir_journey import policies
            policies(alice, bob, api, until, lambda: Desktop("laptop", root, cleanup))
            sys.exit(0)
        if sys.argv[1:] == ["--thread-activity"]:
            from notification_journeys import thread_activity
            other = Desktop("other", root, cleanup)
            other.login("bob")
            thread_activity(alice, bob, other, api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--commands"]:
            history = "rooms/" + quote(ROOM, safe="") + "/messages?dir=b&limit=20"
            def megolm_ids():
                return [e["content"]["session_id"] for e in api(bob, history)["chunk"]
                        if e["type"] == "m.room.encrypted" and e["sender"] == "@alice:chatrix.test"]
            alice.send("Dillweed")
            bob.see("Dillweed", left=440)
            before = megolm_ids()
            alice.send("/discardsession")
            until("discard command cleared", lambda: alice.accessible_controls("--can-press", "Send message").strip() == "false"
                  and any(w["text"].lower() == "send" for w in alice.words(enlarged=True, region=(440, 800))))
            alice.send("Aniseed")
            bob.see("Aniseed", left=440)
            after = megolm_ids()
            assert after[1:] == before and after[0] != before[0], (before, after)
            print("PASS: /discardsession rotated only the next outbound Megolm session. Bob decrypted both messages, and the command added no room event.", flush=True)
            direct_path = "user/%40alice%3Achatrix.test/account_data/m.direct"
            original = api(alice, direct_path)
            bob_mapping = api(bob, direct_path.replace("alice", "bob"))
            alice.send("/converttodm")
            until("new DM mapping", lambda: api(alice, direct_path) == {
                **original, "@bob:chatrix.test": original["@bob:chatrix.test"] + [ROOM]})
            alice.press_button("Filter by People")
            alice.button_bounds("Encrypted workshop", 68, 440)
            alice.send("/converttoroom")
            until("workshop no longer in People", lambda:
                  not alice.accessible_controls("--bounds", "Encrypted workshop", "68", "440").strip())
            assert api(alice, direct_path) == original and api(bob, direct_path.replace("alice", "bob")) == bob_mapping
            assert alice.selected() == ROOM
            alice.press_button("Filter by People")
            print("PASS: converting the workshop to a DM added it to Alice's People filter. Converting back restored the original DM mapping and left Bob's account and the open chat unchanged.", flush=True)
            for app in (alice, bob):
                app.click("DM", left=70, right=438)
                app.see("Welcome", left=440)
            history = "rooms/" + quote(alice.selected(), safe="") + "/messages?dir=b&limit=20"
            def received(text):
                return next((event["content"] for event in api(bob, history)["chunk"]
                             if event["content"].get("body") == text), None)
            def send_setting(button):
                alice.xdo("key", "ctrl+comma")
                alice.press_button("Preferences")
                alice.press_button(button)
                until("composer setting updated", lambda: button not in json.loads(alice.accessible_controls()))
                alice.press_button("Back to chat")
            def restart_dm():
                alice.xdo("key", "alt+F4")
                assert alice.app.wait(timeout=15) == 0
                alice.start()
                alice.button_bounds("Room info: Workshop DM")
                # Send is present while the draft is loading and the editor is disabled.
                alice.button_bounds("Choose room emoji")
            def mention_pixels():
                return alice.color_area((42, 191, 206), "360x56+440+684")
            alice.type_message("Parsley @bo")
            x, y, w, h = alice.button_bounds("Mention bob @bob:chatrix.test")
            until("Bob's thumbnail in the completion menu",
                  lambda: alice.color_area((42, 191, 206), f"{w}x{h}+{x}+{y}") > 240)
            alice.xdo("key", "Return")
            alice.xdo("type", "please")
            alice.see("please", left=440)
            until("Bob's thumbnail inside the composer", lambda: mention_pixels() > 90)
            send_setting("Show avatars in user, room and event mentions: on")
            alice.see("please", left=440)
            until("account preference hid the thumbnail", lambda: mention_pixels() == 0)
            send_setting("Show mention avatars on this device: off")
            until("device preference showed the thumbnail", lambda: mention_pixels() > 90)
            restart_dm()
            until("restored mention thumbnail", lambda: mention_pixels() > 90)
            send_setting("Use account mention avatars")
            alice.see("please", left=440)
            until("restored account preference", lambda: mention_pixels() == 0)
            send_setting("Restore default mention avatars")
            until("default shows the mention thumbnail", lambda: mention_pixels() > 90)
            alice.click("Send", left=440)
            mentioned = until("restored mention sent", lambda: received("Parsley @bob:chatrix.test please"))
            assert mentioned["m.mentions"] == {"user_ids":["@bob:chatrix.test"]}
            assert 'href="https://matrix.to/#/@bob:chatrix.test"' in mentioned["formatted_body"]
            bob.see("Parsley", left=440)
            print("PASS: completed a member mention with Enter, restarted with the draft, and sent Bob's Matrix ID, profile link and explicit notification.", flush=True)
            alice.open_room_people()
            alice.open_member("alice")
            assert not {"Mention", "Jump to read receipt"} & set(json.loads(alice.accessible_controls()))
            alice.press_button("Back to People")
            until("self profile closed", lambda: "Close profile" not in json.loads(alice.accessible_controls()))
            alice.type_message("Hello again", left=440)
            alice.xdo("key", "ctrl+shift+Left")
            alice.open_member("bob")
            x, y, w, h = alice.button_bounds("Mention")
            alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
            until("mention pill in the room draft", lambda: mention_pixels() > 90)
            alice.xdo("type", "please ")
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/profile-mention.png")
            alice.xdo("key", "Return")
            mentioned = until("profile mention preserved the previous selection", lambda: received("Hello @bob:chatrix.test please again"))
            assert mentioned["m.mentions"] == {"user_ids":["@bob:chatrix.test"]}
            assert 'href="https://matrix.to/#/@bob:chatrix.test"' in mentioned["formatted_body"]
            until("mention sent", lambda: mention_pixels() == 0)
            alice.xdo("windowsize", "--sync", alice.window, 640, 740)
            until("narrow mention action", lambda: alice.button_bounds("Mention")[0] < 640)
            alice.focus_button("Mention")
            alice.xdo("key", "Return")
            until("profile and People uncovered the composer", lambda: not {"Close profile", "View member profile: bob"}
                  & set(json.loads(alice.accessible_controls())))
            until("narrow mention pill", lambda: alice.color_area((42, 191, 206), "360x56+82+684") > 90)
            alice.xdo("type", "Hyssop")
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/narrow-mention.png")
            alice.xdo("key", "Return")
            mentioned = until("profile mention at the start", lambda: received("@bob:chatrix.test: Hyssop"))
            assert mentioned["m.mentions"] == {"user_ids":["@bob:chatrix.test"]}
            alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
            until("wide composer", lambda: alice.button_bounds("Send message")[0] > 800)
            print("PASS: Mention inserted Bob before the selection, kept the following words and focused the room editor. Enter at 640 px inserted the leading colon. Both events notified only Bob.", flush=True)
            alice.type_message("Sorrel @")
            alice.xdo("key", "Down", "Tab")
            alice.xdo("type", "again")
            alice.xdo("key", "Return")
            until("second member selected with arrows and Tab", lambda: received("Sorrel @bob:chatrix.test again"))
            alice.type_message("Rosemary @")
            until("two mention suggestions", lambda: {"Mention bob @bob:chatrix.test", "Mention alice @alice:chatrix.test"}
                  <= set(json.loads(alice.accessible_controls())))
            alice.xdo("key", "Down", "Up", "Return")
            assert received("Rosemary @alice:chatrix.test") is None
            alice.xdo("type", "again")
            alice.xdo("key", "Return")
            until("previous suggestion accepted", lambda: received("Rosemary @alice:chatrix.test again"))
            alice.type_message("Keep :sunflower")
            until("emoji completion open", lambda: any(name.startswith("Insert ") for name in json.loads(alice.accessible_controls())))
            alice.xdo("key", "Escape")
            until("emoji completion closed", lambda: not any(name.startswith("Insert ") for name in json.loads(alice.accessible_controls())))
            assert received("Keep :sunflower") is None
            alice.xdo("key", "Return")
            until("cancelled shortcode delivered literally", lambda: received("Keep :sunflower"))
            print("PASS: Down and Up selected different members. Enter inserted Alice without sending. Escape kept the emoji shortcode literal until the next Enter.", flush=True)
            for typed, body, kind in [
                ("/me waves", "waves", "m.emote"),
                ("/plain **Clover**", "**Clover**", "m.text"),
                ("/shrug perhaps", "¯\\_(ツ)_/¯ perhaps", "m.text"),
                ("//lenny", "/lenny", "m.text"),
            ]:
                alice.send(typed)
                sent = until(body + " received", lambda: received(body))
                assert sent["msgtype"] == kind and "formatted_body" not in sent
            bob.see("waves", left=440)
            def multiline(first, second, newline_key, send_key):
                alice.type_message(first)
                alice.xdo("key", newline_key)
                alice.xdo("type", second)
                assert received(first) is None
                alice.xdo("key", send_key)
                until("one multiline event received", lambda: received(first + "\n" + second))
            multiline("Birch", "Ash", "shift+Return", "Return")
            def complete_sunflower(app, prefix):
                app.type_message(prefix + " :sunflower")
                app.xdo("key", "Tab")
                app.xdo("type", "blooms")
                app.xdo("key", "Return")
                until("selected emoji arrived as Unicode", lambda: received(prefix + " 🌻 blooms"))
            complete_sunflower(alice, "Garden")
            send_setting("Enable Emoji suggestions while typing: on")
            restart_dm()
            alice.send("Literal :sunflower")
            until("suggestions stayed off after restart", lambda: received("Literal :sunflower"))
            send_setting("Use inherited emoji suggestions")
            complete_sunflower(alice, "Orchard")
            print("PASS: Tab inserted a Unicode emoji. Disabling suggestions kept the shortcode literal after restart; reset restored completion.", flush=True)
            def initial_mention(word, separator):
                alice.type_message("@bo")
                alice.xdo("key", "Tab")
                alice.xdo("type", word)
                alice.xdo("key", "Return")
                body = "@bob:chatrix.test" + separator + word
                event = until("peer received " + body, lambda: received(body))
                assert event["m.mentions"] == {"user_ids":["@bob:chatrix.test"]}
            initial_mention("Heather", ": ")
            send_setting("Insert a colon after mentions at the start of a message: on")
            restart_dm()
            initial_mention("Hazel", " ")
            send_setting("Restore default mention punctuation")
            initial_mention("Alder", ": ")
            print("PASS: leading mentions added a colon, an account override survived restart, and reset restored the punctuation without changing the notified user.", flush=True)
            send_setting("Require Ctrl/Cmd + Enter to send: off")
            restart_dm()
            multiline("Elm", "Fir", "Return", "ctrl+Return")
            send_setting("Restore default send shortcut")
            multiline("Oak", "Larch", "shift+Return", "Return")
            print("PASS: Shift+Enter composed two lines. The account's send shortcut survived restart; Enter inserted a line and Ctrl+Enter sent both. Reset restored Enter to send.", flush=True)
            state_path = "rooms/" + quote(alice.selected(), safe="") + "/state/"
            before_help = api(bob, history)["chunk"][0]["event_id"]
            alice.send("/help")
            alice.see("commands")
            alice.see("emoticon")
            alice.press_button("Close")
            until("room composer after command help", lambda: "Send message" in json.loads(alice.accessible_controls()))
            assert api(bob, history)["chunk"][0]["event_id"] == before_help
            print("PASS: /help listed message commands and closed without posting a room event.", flush=True)
            alice.send("/topic")
            alice.see("No")
            alice.press_button("Close")
            alice.send("/topic **Primrose** in bloom")
            def updated_topic():
                try:
                    return api(bob, state_path + "m.room.topic")
                except HTTPError as error:
                    if error.code != 404:
                        raise
            topic = until("new room topic", updated_topic)
            assert topic["topic"] == "**Primrose** in bloom"
            assert any("<strong>Primrose</strong>" in t["body"] for t in topic["m.topic"]["m.text"])
            bob.send("/topic")
            bob.see("Primrose")
            bob.press_button("Close")
            print("PASS: /topic showed the empty topic, then the owner set a Markdown topic and the member opened it. Synapse stored both plain and HTML versions.", flush=True)
            ignored_path = "user/%40alice%3Achatrix.test/account_data/m.ignored_user_list"
            alice.type_message("/ignore @bob:chatrix.test")
            alice.press_button("Send message")
            alice.see("hidden")
            assert "@bob:chatrix.test" in api(alice, ignored_path)["ignored_users"]
            alice.press_button("Close")
            alice.type_message("/unignore @bob:chatrix.test")
            alice.press_button("Send message")
            alice.see("visible")
            assert "@bob:chatrix.test" not in api(alice, ignored_path)["ignored_users"]
            alice.press_button("Close")
            bob.send("Peppermint")
            alice.see("Peppermint", left=440)
            assert received("/ignore @bob:chatrix.test") is None
            print("PASS: /ignore and /unignore updated Alice's account list without posting either command. Bob's next message appeared after unignore.", flush=True)
            member = state_path + "m.room.member/%40alice%3Achatrix.test"
            profile = "profile/%40alice%3Achatrix.test/displayname"
            alice.send("/nick Holly")
            until("global display name changed", lambda: api(bob, profile).get("displayname") == "Holly")
            for command, name in [("roomnick", "Hazel"), ("myroomnick", "Juniper")]:
                alice.send(f"/{command} {name}")
                until("room display name changed", lambda: api(bob, member).get("displayname") == name)
                assert api(bob, profile)["displayname"] == "Holly"
            alice.send("/roomname Conservatory")
            bob.see("Conservatory", left=70, right=438)
            bob.send("/roomname Forbidden")
            bob.see("role", left=440)
            assert api(bob, state_path + "m.room.name")["name"] == "Conservatory"
            print("PASS: /nick changed the account name and both room-nick commands changed only the membership. The owner renamed the room; the ordinary member saw a permission error.", flush=True)
            alice.send("/nonexistent KeepDraft")
            alice.see("Unknown", left=440)
            assert received("/nonexistent KeepDraft") is None
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("KeepDraft", left=440)
            print("PASS: the peer received an emote, literal Markdown, a shrug and an escaped slash. An unknown command stayed in the draft across restart.", flush=True)
            sys.exit(0)
        if sys.argv[1:] == ["--threads"]:
            bob.click("DM", left=70, right=438)
            bob.see("Welcome", left=440)
            dm = bob.selected()
            path = "rooms/" + quote(dm, safe="") + "/send/m.room.message/"
            def send_thread_event(text, thread=None):
                message = {"body":text,"msgtype":"m.text"}
                if thread:
                    message["m.relates_to"] = {"rel_type":"m.thread", "event_id":thread,
                        "is_falling_back":True, "m.in_reply_to":{"event_id":thread}}
                return api(alice, path + text, "PUT", message)["event_id"]
            def thread_list():
                bob.press_button("Room info")
                bob.click("Threads", left=800)
            def empty_threads():
                until("empty thread list", lambda: any(label.startswith("Threads help keep")
                      for label in json.loads(bob.accessible_controls("--status"))))
                assert "Show: All threads" not in json.loads(bob.accessible_controls())
            bob.xdo("key", "ctrl+comma")
            bob.press_button("Preferences")
            bob.press_button("Require Ctrl/Cmd + Enter to send: off")
            until("Ctrl+Enter required", lambda: "Require Ctrl/Cmd + Enter to send: on" in json.loads(bob.accessible_controls()))
            bob.press_button("Automatically replace plain text Emoji: off")
            until("thread emoticons enabled", lambda: "Automatically replace plain text Emoji: on" in json.loads(bob.accessible_controls()))
            bob.press_button("Surround selected text when typing special characters: off")
            bob.press_button("Back to chat")
            bob.type_message("UnsentDraft")
            thread_list()
            empty_threads()
            thread = send_thread_event("FigTree")
            def thread_receipts():
                query = "select receipt_type,event_id from receipts_linearized where room_id=? and thread_id=? and user_id=?"
                return json.loads(subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
                    "import sqlite3,json,sys; print(json.dumps(dict(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]))))",
                    query, dm, thread, "@bob:chatrix.test"], text=True))
            fig = bob.see("FigTree", left=440, right=800)
            bob.xdo("mousemove", "--window", bob.window, int(fig["left"]) + 4, int(fig["top"]) + 4, "click", 3)
            bob.press_button("Reply in thread")
            for name, x in [("All threads", 817), ("Thread options", 1036), ("Close", 1076)]:
                bounds = bob.button_bounds(name, 800, 1120)
                assert bounds[0] == x and bounds[1] in (17, 18) and bounds[2:] == [28, 28], (name, bounds)
            bob.see("FigTree", left=800)
            bob.xdo("type", "FernDraft")
            bob.see("FernDraft", left=800)
            bob.see("UnsentDraft", left=440, right=800)
            bob.press_button("All threads")
            empty_threads()
            assert not thread_receipts()
            print("PASS: starting a thread focused its draft. Back to All threads left the list empty and sent no thread receipt for the root.", flush=True)
            send_thread_event("Foliage", thread)
            bob.see("FigTree", left=800)
            bob.see_thread_preview("Foliage")
            def summary(replies, text):
                label = f"Open thread: {replies}, alice: {text}"
                try:
                    bounds = bob.button_bounds(label, 440, 800)
                    assert bounds[3] == 40 and bounds[0] + bounds[2] <= 800, bounds
                    return bounds
                except AssertionError as error:
                    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/summary-failure.png")
                    raise AssertionError(bob.accessible_controls()) from error
            summary("1 reply", "Foliage")
            send_thread_event("Harvest", thread)
            bob.see_thread_preview("Harvest")
            until("thread count updated in the list", lambda: "2 replies" in json.loads(bob.accessible_controls("--status")))
            x, y, w, h = summary("2 replies", "Harvest")
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/thread-summary.png")
            bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
            bob.see("FernDraft", left=800)
            bob.xdo("key", "ctrl+a", "BackSpace")
            until("cleared the restored thread draft", lambda: not any(
                w["text"] == "FernDraft" for w in bob.words(region=(800,1120))))
            bob.button_bounds("All threads", 800, 1120)
            bob.xdo("mousemove", "--window", bob.window, 1, 1)
            replies = [bob.see(word, left=800) for word in ("FigTree", "Foliage", "Harvest")]
            assert all(abs(int(word["left"]) - 865) <= 2 for word in replies), replies
            assert all(24 <= int(b["top"]) - int(a["top"]) <= 28 for a, b in zip(replies, replies[1:])), replies
            avatar = bob.button_bounds("View sender profile: alice", 800, 1120)
            assert avatar[0] == 817 and avatar[2:] == [32, 32] and avatar[1] < int(replies[0]["top"]), avatar
            def latest_clock():
                return next(label for label in json.loads(bob.accessible_controls())
                            if label.startswith("Go to message: ") and bob.accessible_controls("--bounds", label, "800", "1120").strip())
            latest = latest_clock()
            x, y, w, h = bob.button_bounds(latest, 800, 1120)
            assert 809 <= x and x + w < 865 and abs(y - int(replies[-1]["top"])) < 8, (x, y, w, h)
            bob.focus_button(latest)
            print("PASS: FigTree, Foliage and Harvest shared a 32 px avatar. Their text lined up at x=865 with Harvest's clock in the gutter.", flush=True)
            orchard = send_thread_event("OrchardReply", thread)
            bob.see("OrchardReply", left=800)
            summary("3 replies", "OrchardReply")
            print("PASS: the 40 px thread summary went from Foliage to Harvest. Clicking it opened FigTree and the third reply appeared in both views.", flush=True)
            until("public threaded receipt for the visible reply", lambda: thread_receipts().get("m.read") == orchard)
            until("Harvest kept its clock after the new reply", lambda: len(clocks(bob)) == 3)
            bob.focus_button("Thread options")
            until("room and thread each have a latest clock", lambda: len(clocks(bob)) == 2)
            earlier = bob.see("Foliage", left=800)
            bob.xdo("mousemove", "--window", bob.window, int(earlier["left"]) + 8, int(earlier["top"]) + 5)
            until("hover clock on earlier reply", lambda: len(clocks(bob)) == 3)
            bob.xdo("mousemove", "--window", bob.window, 1, 1)
            until("only the latest clocks remain", lambda: len(clocks(bob)) == 2)
            latest = latest_clock()
            x, y, w, h = bob.button_bounds(latest, 800, 1120)
            bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1,
                    "mousemove", "--window", bob.window, 1, 1)
            # Move the toolbar shadow off the highlighted row before sampling.
            bob.focus_button("Thread options")
            def selected_reply():
                reply = bob.see("OrchardReply", left=800)
                return bob.color_area((38, 40, 45), f"70x10+980+{reply['top']}") > 650
            try:
                until("clock highlighted the thread reply", selected_reply)
            finally:
                bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/thread-clock.png")
            bob.see("UnsentDraft", left=440, right=800)
            print("PASS: Harvest kept its clock while focused as OrchardReply arrived. Hovering Foliage showed its time. Clicking the latest clock highlighted OrchardReply in the thread and kept the room draft.", flush=True)
            def open_readers():
                x, y, w, h = bob.button_bounds("Read by alice", 800, 1120)
                reply = bob.see("OrchardReply", left=800)
                assert x > 1040 and abs(y + h // 2 - int(reply["top"]) - 6) <= 4, (x, y, w, h, reply)
                bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
                bob.button_bounds("Close read receipts", 800, 1120)
            open_readers()
            bob.xdo("key", "Escape")
            until("Escape closed thread readers", lambda: "Close read receipts" not in json.loads(bob.accessible_controls()))
            open_readers()
            reader = until("thread reader and time", lambda: next((label for label in json.loads(bob.accessible_controls())
                           if re.fullmatch(r"View profile: alice, Today \d{1,2}:\d\d", label)), None))
            bob.press_button(reader)
            bob.button_bounds("Send message to alice")
            bob.press_button("Mention")
            until("Alice's mention in the room draft", lambda: any(
                w["text"].lower().strip(":") == "alice" and int(w["top"]) > 660
                for w in bob.words(region=(440, 800), enlarged=True)))
            bob.xdo("key", "ctrl+a", "ctrl+c")
            until("thread reader mentioned in room", lambda: bob.run("xclip", "-selection", "clipboard", "-o",
                  check=False).stdout == "UnsentDraft[@alice:chatrix.test](<https://matrix.to/#/@alice:chatrix.test>) ")
            bob.xdo("type", "UnsentDraft")
            bob.press_button("Back to thread")
            bob.see("OrchardReply", left=800)
            bob.see("UnsentDraft", left=440, right=800)
            print("PASS: Alice's receipt lined up with OrchardReply. Escape dismissed the reader list. Mention from her profile focused the room draft beside the thread.", flush=True)
            bob.type_message("/help", left=800)
            bob.xdo("key", "ctrl+Return")
            bob.see("commands")
            bob.see("emoticon")
            assert not any(w["text"].startswith("/roomname") for w in bob.words())
            bob.press_button("Close")
            bob.see("OrchardReply", left=800)
            assert api(alice, "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=1")["chunk"][0]["event_id"] == orchard
            bob.type_message("ThreadDraft", left=800)
            bob.xdo("key", "Return")
            bob.xdo("type", "SecondLine <3")
            bob.see("SecondLine", left=800)
            bob.click("Encrypted", left=70, right=438)
            bob.button_bounds("View member profile: alice", 800, 1120)
            bob.click("DM", left=70, right=438)
            bob.see("SecondLine", left=800)
            bob.see("OrchardReply", left=800)
            bob.xdo("key", "alt+F4")
            assert bob.app.wait(timeout=15) == 0
            bob.start()
            bob.see("OrchardReply", left=800)
            bob.see("SecondLine", left=800)
            bob.see("UnsentDraft", left=440, right=800)
            bob.xdo("key", "ctrl+period")
            bob.see("UnsentDraft", left=440)
            bob.xdo("key", "ctrl+period")
            bob.see("SecondLine", left=800)
            print("PASS: returning to the DM restored its thread and draft; the workshop kept People. Restart and the panel shortcut reopened the same reply composer.", flush=True)
            bob.press_button("All threads")
            bob.see_thread_preview("OrchardReply")
            bob.press_button("Close")
            bob.see("UnsentDraft", left=440)
            assert bob.selected() == dm
            print("PASS: the room thread list showed the original and latest reply, updated for a new reply, and preserved the main draft when closed.", flush=True)
            print("PASS: opening the thread displayed its root and older replies. A new reply appeared both in the open conversation and on return to the list.", flush=True)
            bob.xdo("key", "alt+F4")
            assert bob.app.wait(timeout=15) == 0
            bob.start()
            bob.see("UnsentDraft", left=440)
            thread_list()
            bob.focus_button("Open thread: FigTree")
            bob.xdo("key", "Return")
            bob.click("SecondLine", left=800)
            bob.xdo("key", "ctrl+Return")
            def sent_reply():
                history = api(alice, "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=10")
                return next((e for e in history["chunk"] if e["content"].get("body") == "ThreadDraft\nSecondLine ❤️"), None)
            event = until("reply sent in the correct thread", sent_reply)
            relation = event["content"]["m.relates_to"]
            assert relation["rel_type"] == "m.thread" and relation["event_id"] == thread
            bob.type_message("Hello @ali", left=800)
            until("Alice in the thread suggestion popup",
                  lambda: "Mention alice @alice:chatrix.test" in json.loads(bob.accessible_controls()))
            bob.xdo("key", "Return")
            bob.xdo("type", ":-) leaves")
            bob.xdo("key", "ctrl+a", "apostrophe")
            bob.xdo("key", "ctrl+Return")
            def thread_mention():
                page = api(alice, "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=10")
                return next((e["content"] for e in page["chunk"]
                    if e["content"].get("body", "").strip() == "'Hello @alice:chatrix.test 🙂 leaves'"
                    and e["content"].get("m.mentions", {}).get("user_ids") == ["@alice:chatrix.test"]), None)
            assert until("thread mention", thread_mention)["m.relates_to"]["event_id"] == thread
            bob.type_message("Juniper", left=800)
            bob.see("Juniper", left=800)
            def copied_thread_draft():
                bob.xdo("key", "ctrl+a", "ctrl+c")
                return bob.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
            bob.xdo("key", "ctrl+alt+Up")
            try:
                until("mention recalled in thread composer", lambda: "@alice:chatrix.test" in copied_thread_draft())
            except AssertionError as error:
                bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "recalled-thread.png"))
                raise AssertionError(f"recalled draft: {copied_thread_draft()!r}") from error
            bob.xdo("key", "ctrl+alt+Up")
            until("multiline reply recalled", lambda: copied_thread_draft() == "ThreadDraft\nSecondLine ❤️")
            bob.xdo("key", "ctrl+alt+Down", "ctrl+alt+Down")
            bob.see("Juniper", left=800)
            print("PASS: thread history recalled the wrapped mention and the two-line reply, then restored Juniper.", flush=True)
            bob.xdo("key", "ctrl+a", "BackSpace")
            bob.press_button("Close")
            bob.see("UnsentDraft", left=440)
            print("PASS: Enter inserted a line in the thread draft. After restart, Ctrl+Enter sent both lines in the original thread and preserved the room draft.", flush=True)
            bob.open_settings()
            bob.click("Preferences")
            bob.press_button("Send public receipts: on")
            until("private receipts selected", lambda: "Send public receipts: off" in json.loads(bob.accessible_controls()))
            bob.press_button("Show read receipts: on")
            until("reader avatars hidden", lambda: "Show read receipts: off" in json.loads(bob.accessible_controls()))
            hidden = send_thread_event("PrivateReply", thread)
            bob.press_button("Back to chat")
            thread_list()
            bob.see("PrivateReply", left=800)
            assert hidden not in thread_receipts().values()
            bob.click("FigTree", left=800)
            bob.see("PrivateReply", left=800)
            until("private threaded receipt for the visible reply", lambda: thread_receipts().get("m.read.private") == hidden)
            assert thread_receipts()["m.read"] != hidden
            assert not bob.accessible_controls("--bounds", "Read by alice", "800", "1120").strip()
            bob.open_settings()
            bob.press_button("Preferences")
            bob.press_button("Restore default receipt visibility")
            bob.press_button("Back to chat")
            bob.button_bounds("Read by alice", 800, 1120)
            assert thread_receipts()["m.read"] != hidden
            print("PASS: resetting receipt visibility restored Alice's avatar in the thread while Bob's read position stayed private.", flush=True)
            print("PASS: viewing a thread sent a receipt scoped to its root. With sharing off, viewing the list left the thread unread and opening it advanced only the private threaded receipt.", flush=True)
            bob.enable_device_tools()
            bob.edit_device_only("lowBandwidth", True, "true")
            before = thread_receipts()
            send_thread_event("QuietReply", thread)
            bob.see("QuietReply", left=800)
            quiet = send_thread_event("QuietLeaf", thread)
            bob.see("QuietLeaf", left=800)
            assert thread_receipts() == before
            bob.edit_device_only("lowBandwidth", None, "false")
            bob.see("QuietLeaf", left=800)
            until("reset restored private thread receipts", lambda: thread_receipts().get("m.read.private") == quiet)
            assert thread_receipts()["m.read"] == before["m.read"]
            print("PASS: two live replies stayed unread in low-bandwidth mode. Reset advanced the private thread receipt to QuietLeaf and left the public one in place.", flush=True)
            bob.press_button("Close")
            for i in range(6):
                tree = send_thread_event("Cedar" if i == 5 else "Sapling" + str(i))
                send_thread_event("Sprout" + str(i), tree)
            for i in range(34):
                send_thread_event("OldestBlossom" if i == 0 else "Petal" + str(i), tree)
            thread_list()
            bob.see("Cedar", left=800)
            bob.click("More", left=800)
            until("older roots loaded", lambda: "More threads" not in json.loads(bob.accessible_controls()))
            bob.xdo("mousemove", "--window", bob.window, 985, 518, "click", "--repeat", 35, 4)
            bob.see("FigTree", left=800)
            bob.xdo("mousemove", "--window", bob.window, 985, 518, "click", "--repeat", 35, 5)
            bob.click("Cedar", left=800)
            def earliest_reply():
                bob.xdo("mousemove", "--window", bob.window, 985, 518, "click", "--repeat", 20, 4)
                words = [w for w in bob.words(True, enlarged=True) if int(w["left"]) > 800]
                if any(w["text"] == "OldestBlossom" for w in words):
                    return True
                earlier = next((w for w in words if w["text"] == "Earlier"), None)
                if earlier:
                    bob.xdo("mousemove", "--window", bob.window, int(earlier["left"]) + 4, int(earlier["top"]) + 4, "click", 1)
            until("loaded and scrolled to the oldest reply", earliest_reply)
            bob.see("OldestBlossom", left=800)
            bob.press_button("All threads")
            bob.click("Encrypted", left=70, right=438)
            bob.button_bounds("View member profile: alice", 800, 1120)
            bob.press_button("Room info")
            bob.click("Threads", left=800)
            empty_threads()
            bob.click("DM", left=70, right=438)
            bob.see("Cedar", left=800)
            print("PASS: the first thread appeared in an already-open empty list. A second page contained the oldest thread; earlier replies loaded in the conversation. Switching rooms replaced the list.", flush=True)
            room_file = root / "Ledger"
            room_file.write_text("Keep this in the room composer")
            bob.click_attachment()
            bob.pick_file(room_file)
            bob.see("Ledger", left=440, right=800)
            bob.click("Cedar", left=800)
            picture = root / "Chestnut.png"
            subprocess.run(["convert", "-size", "64x64", "xc:#a16639", str(picture)], check=True)
            bob.click_attachment(thread=True)
            bob.pick_file(picture)
            until("thread composer preview", lambda: bob.color_area((161, 102, 57), "320x180+800+560") > 400)
            bob.click("Remove", left=800)
            bob.type_message("Chestnut", left=800)
            subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(picture)],
                           env=bob.env, check=True)
            bob.xdo("key", "ctrl+v")
            bob.see("clipboard.png", left=800)
            bob.see("Ledger", left=440, right=800)
            note = root / "Hazel.txt"
            note.write_text("A thread file")
            bob.drop_file(note, thread=True)
            bob.see("Chestnut", left=800)
            bob.see("Ledger", left=440, right=800)
            bob.type_message("", left=800)
            subprocess.run(["xclip", "-selection", "clipboard", "-t", "text/uri-list", "-i"],
                           input=(picture.as_uri() + "\r\n").encode(), env=bob.env, check=True)
            bob.xdo("key", "ctrl+v")
            bob.see("Chestnut.png", left=800)
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/thread-paste.png")
            bob.click("Remove", left=800)
            bob.see("Ledger", left=440, right=800)
            bob.type_message("", left=800)
            print("PASS: image paste, file drop and file-manager paste replaced only the thread attachment. Both captions and the room file survived.", flush=True)
            bob.xdo("key", "ctrl+shift+u")
            bob.pick_file(picture)
            bob.see("Remove", left=800)
            bob.xdo("key", "ctrl+Return")
            def thread_image():
                page = api(alice, "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=10")
                return next((e["content"] for e in page["chunk"] if e["content"].get("msgtype") == "m.image"
                             and e["content"].get("body") == "Chestnut"), None)
            received = until("captioned image in the thread", thread_image)
            assert received["m.relates_to"]["event_id"] == tree and received["m.relates_to"]["rel_type"] == "m.thread"
            # The staged 26 px thumbnail can still be on screen at server acceptance.
            until("thread picture in the conversation", lambda: bob.color_area((161, 102, 57), "320x600+800+80") > 3000)
            def picture_action(action):
                if action == "Use room setting":
                    row = bob.see("Chestnut", left=800)
                    bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
                    bob.press_button(action)
                else:
                    x, y, w, h = bob.button_bounds("Open image: Chestnut", 800, 1120)
                    bob.media_tool(x + w // 2, y + h // 2, action, thread=True, can_hide=True)
            picture_action("Hide")
            until("thread preview hidden", lambda: bob.color_area((161, 102, 57), "320x600+800+80") < 20)
            picture_action("Use room setting")
            until("thread preview inherited", lambda: bob.color_area((161, 102, 57), "320x600+800+80") > 500)
            picture_action("Download")
            saved = root / "ThreadChestnut.png"
            bob.pick_file(saved, save=True)
            until("exact thread attachment saved", lambda: saved.exists() and saved.read_bytes() == picture.read_bytes())
            print("PASS: the thread toolbar hid a picture and downloaded its original PNG after restoring the inherited preview.", flush=True)
            bob.see("Ledger", left=440, right=800)
            bob.see("UnsentDraft", left=440, right=800)
            print("PASS: a thread image arrived with its caption and thread relation. Removing and sending thread attachments left the room file and caption intact.", flush=True)
            bob.composer_menu(thread=True)
            bob.press_button("Voice message")
            bob.see("Thread")
            bob.click("Start")
            until("thread microphone samples", lambda: any(re.fullmatch(r"0:0[1-9]", w["text"]) for w in bob.words()))
            bob.click("Stop")
            bob.click("Use")
            bob.click("Send", left=800)
            def thread_voice():
                page = api(alice, "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=10")
                return next((e["content"] for e in page["chunk"] if "org.matrix.msc3245.voice" in e["content"]), None)
            voice = until("voice message in the thread", thread_voice)
            assert voice["msgtype"] == "m.audio" and voice["info"]["mimetype"] == "audio/ogg"
            assert voice["m.relates_to"]["event_id"] == tree and voice["m.relates_to"]["rel_type"] == "m.thread"
            audio = voice["org.matrix.msc1767.audio"]
            assert audio["duration"] >= 1000 and 0 < max(audio["waveform"]) <= 1024
            bob.see("Ledger", left=440, right=800)
            bob.see("UnsentDraft", left=440, right=800)
            print("PASS: the thread recording had Opus audio, a duration, a waveform, and the original thread root. The room kept its staged file and text.", flush=True)
            bob.composer_menu(thread=True)
            bob.press_button("Location pin")
            bob.click("Latitude")
            bob.xdo("type", "12.25, -45.5")
            bob.click("Post", buttons=True)
            def thread_pin():
                page = api(alice, "rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=10")
                return next((e["content"] for e in page["chunk"] if e["content"].get("msgtype") == "m.location"), None)
            pin = until("pin in the thread", thread_pin)
            assert pin["geo_uri"] == "geo:12.25,-45.5", pin
            assert pin["m.relates_to"]["event_id"] == tree and pin["m.relates_to"]["rel_type"] == "m.thread"
            bob.see("map", left=800)
            bob.see("UnsentDraft", left=440, right=800)
            print("PASS: a location pin appeared in the original thread with its coordinates and thread relation.", flush=True)
            from urllib.parse import unquote
            for i in range(35):
                send_thread_event(f"Meadow{i}")
            bob.see("Meadow34", left=440, right=800)
            bob.type_message("ThreadOak", left=800)
            bob.focus_button("Thread options")
            bob.xdo("key", "Return")
            until("first thread option focused", lambda: "View in room" in json.loads(bob.accessible_controls("--focused")))
            bob.xdo("key", "Up")
            until("last thread option focused", lambda: "Copy link to thread" in json.loads(bob.accessible_controls("--focused")))
            bob.xdo("key", "Return")
            def copied_root():
                link = bob.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
                return unquote(link).partition("?")[0] == f"https://matrix.to/#/{dm}/{tree}"
            until("clipboard contains the Cedar root permalink", copied_root)
            bob.press_button("Thread options")
            bob.press_button("View in room")
            bob.see("Cedar", left=440, right=800)
            bob.see("ThreadOak", left=800)
            bob.see("Ledger", left=440, right=800)
            bob.see("UnsentDraft", left=440, right=800)
            print("PASS: Thread options copied Cedar's root permalink and brought it back into view after 35 room messages. Both drafts and the staged room attachment survived.", flush=True)
            sys.exit(0)
        if sys.argv[1:] == ["--event-notifications"]:
            from notification_journeys import event_rules
            event_rules(alice, bob, api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--keyword-notifications"]:
            from notification_journeys import keywords
            keywords(alice, bob, api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--room-sound"]:
            from notification_journeys import room_sound
            room_sound(alice, bob, api, until, root, sound_writes)
            sys.exit(0)
        if sys.argv[1:] == ["--room-activity"]:
            from notification_journeys import room_activity
            room_activity(alice, bob, api, until)
            sys.exit(0)
        if sys.argv[1:] == ["--grouped-notifications"]:
            from notification_journeys import grouped_notifications
            def second_device():
                config = root / "other" / "config"
                config.mkdir(parents=True)
                shutil.copy(bob.config / "config.json", config)
                other = Desktop("other", root, cleanup)
                other.login("bob")
                return other
            grouped_notifications(alice, bob, api, until, second_device)
            sys.exit(0)
        if sys.argv[1:] == ["--notification-email"]:
            from email import message_from_string, policy
            def pushkeys():
                return {p["pushkey"] for p in api(bob, "pushers")["pushers"] if p["kind"] == "email"}
            def recipients(word):
                with urlopen(os.environ["CHATRIX_TEST_MAILBOX"] + "/api/v2/messages") as response:
                    mails = json.load(response)["items"]
                found = set()
                for mail in mails:
                    message = message_from_string(mail["Raw"]["Data"], policy=policy.default)
                    if any(word in part.get_content() for part in message.walk() if part.get_content_type() in ("text/plain","text/html")):
                        found.update(f'{a["Mailbox"]}@{a["Domain"]}' for a in mail["To"])
                return found
            def open_targets():
                bob.xdo("key", "ctrl+comma")
                bob.see("pairing")
                bob.click("Notifications", buttons=True)
                bob.click("Email", buttons=True)
            open_targets()
            assert not pushkeys()
            bob.click("off", buttons=True)
            first = until("first email enabled", lambda: next(iter(pushkeys()), None))
            bob.click("off", buttons=True)
            addresses = {"first@chatrix.test", "second@chatrix.test"}
            until("both email pushers registered", lambda: pushkeys() == addresses)
            bob.see("targets")
            alice.click("DM", left=70, right=438)
            alice.send("Pineapple")
            until("both mailboxes received the DM", lambda: recipients("Pineapple") == addresses, timeout=120)
            bob.xdo("key", "alt+F4")
            assert bob.app.wait(timeout=15) == 0
            bob.start()
            bob.see("Encrypted", left=440)
            open_targets()
            bob.click("on", buttons=True)
            remaining = addresses - {first}
            until("disabling one address preserved the other pusher", lambda: pushkeys() == remaining)
            alice.send("Persimmon")
            try:
                until("remaining address received the next DM", lambda: recipients("Persimmon") == remaining, timeout=90)
            except AssertionError:
                with urlopen(os.environ["CHATRIX_TEST_MAILBOX"] + "/api/v2/messages") as response:
                    (Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "mailbox.json").write_bytes(response.read())
                raise
            print("PASS: two email addresses received a real message via SMTP. After restart, disabling one preserved delivery to the other.", flush=True)
            def open_emails():
                bob.xdo("key", "ctrl+comma")
                bob.see("pairing")
                bob.click("profile")
                bob.click("addresses", buttons=True)
                bob.see("New")
            bob.click("chat")
            open_emails()
            def addresses_on_server():
                return {p["address"] for p in api(bob,"account/3pid")["threepids"]}
            address = "verified@chatrix.test"
            bob.click("New", 28)
            bob.xdo("type", " " + address + " ")
            bob.xdo("key", "Return")
            until("invalid email rejected", lambda: "enter a valid email address" in bob.accessible_controls("--status"))
            assert "Cancel verification" not in json.loads(bob.accessible_controls())
            bob.click("New", 28)
            bob.xdo("key", "ctrl+a")
            bob.xdo("type", address)
            bob.xdo("key", "Return")
            bob.see("Follow")
            def confirm_email():
                bob.click("Current", 28)
                bob.xdo("type", "chatrix-test-password")
                bob.click("Continue", buttons=True)
            confirm_email()
            bob.see("Follow")
            assert address not in addresses_on_server()
            from urllib.parse import urlsplit
            def email_link(mailbox, path):
                with urlopen(os.environ["CHATRIX_TEST_MAILBOX"] + "/api/v2/messages") as response:
                    for mail in json.load(response)["items"]:
                        if not any(to["Mailbox"] == mailbox for to in mail["To"]):
                            continue
                        message = message_from_string(mail["Raw"]["Data"], policy=policy.default)
                        for part in message.walk():
                            if part.get_content_type() == "text/plain":
                                match = re.search(r"https?://[^\s<>]+" + re.escape(path) + r"\?[^\s<>]+", part.get_content())
                                if match:
                                    return urlsplit(match.group(0))
            url = until("account verification email", lambda: email_link("verified", "/add_threepid/email/submit_token"))
            assert url.path.endswith("/add_threepid/email/submit_token")
            with urlopen(SERVER + url.path + "?" + url.query) as validated:
                assert validated.status == 200
            confirm_email()
            until("verified email added", lambda: addresses_on_server() == addresses | {address})
            bob.xdo("key", "alt+F4")
            assert bob.app.wait(timeout=15) == 0
            bob.start()
            bob.see("Encrypted", left=440)
            open_emails()
            assert {"Remove " + a for a in addresses | {address}} <= set(json.loads(bob.accessible_controls()))
            bob.focus_button("Remove " + address)
            bob.xdo("key", "Return")
            bob.button_bounds("Confirm removal of " + address)
            assert f"Remove {address} from your Matrix account?" in json.loads(bob.accessible_controls("--status"))
            bob.press_button("Cancel")
            assert addresses_on_server() == addresses | {address}
            bob.press_button("Remove " + address)
            bob.focus_button("Confirm removal of " + address)
            bob.xdo("key", "Return")
            until("removed only the selected address", lambda: addresses_on_server() == addresses)
            print("PASS: an unverified email could not be added. Following its emailed link added the address; restart, cancelled removal and confirmed removal preserved both other addresses.", flush=True)
            fresh = Desktop("reset", root, cleanup)
            fresh.press_button("Forgot password?")
            fresh.see("Reset")
            fresh.click("Homeserver", 28)
            fresh.xdo("type", SERVER)
            fresh.click("Account", 28)
            fresh.xdo("type", first)
            fresh.xdo("key", "Return")
            fresh.see("Follow")
            replacement = "Persimmon-Window-48"
            fresh.click("New", 28)
            fresh.xdo("type", "p a s s w o r d")
            fresh.xdo("key", "Return")
            until("reset rejects weak password", lambda: "Choose a stronger password" in fresh.accessible_controls("--status"))
            assert "Avoid common passwords" in fresh.accessible_controls("--status")
            fresh.xdo("key", "ctrl+a", "type", replacement)
            fresh.xdo("key", "Return")
            until("missing reset confirmation", lambda: "Repeat your new password" in fresh.accessible_controls("--status"))
            fresh.xdo("type", replacement)
            fresh.xdo("key", "Return")
            fresh.see("first")
            print("PASS: password reset rejected a spaced common password locally. Enter with a strong replacement still required email verification.", flush=True)
            def verify_reset(address):
                url = until("password reset email", lambda: email_link(address.split("@")[0], "/password_reset/email/submit_token"))
                with urlopen(SERVER + url.path + "?" + url.query) as confirmation:
                    assert b"form" in confirmation.read()
                with urlopen(SERVER + url.path, data=url.query.encode()) as confirmation:
                    assert confirmation.status == 200
            verify_reset(first)
            fresh.press_button("Sign out other sessions: off")
            fresh.click("Repeat", 28)
            fresh.xdo("key", "Return")
            fresh.button_bounds("Confirm reset and sign out other devices")
            fresh.xdo("key", "Return", "Return")
            fresh.press_button("Sign out other sessions: on")
            fresh.button_bounds("Set password")
            assert api(bob, "account/whoami")["user_id"] == "@bob:chatrix.test"
            print("PASS: repeated Enter in the confirmation field did not approve signing out other devices. Turning the option off restored Set password.", flush=True)
            fresh.press_button("Set password")
            until("back at sign in", lambda: "Forgot password?" in json.loads(fresh.accessible_controls()))
            assert "Password strength" not in fresh.accessible_controls("--status")
            assert api(bob, "account/whoami")["user_id"] == "@bob:chatrix.test"
            fresh.click("Matrix", 28)
            fresh.xdo("type", "bob")
            fresh.click("Password", 28)
            fresh.xdo("type", "chatrix-test-password")
            fresh.xdo("key", "Return")
            fresh.see("Invalid")
            fresh.click("Password", 28)
            fresh.xdo("type", replacement)
            fresh.xdo("key", "Return")
            fresh.see("Encrypted")
            print("PASS: a signed-out client reset the password using verified email, signed in only with the new password, and kept the previous device signed in.", flush=True)
            tokens = [app.session()["session"]["access_token"] for app in (bob, fresh)]
            from reset_code_journey import code_service
            proxy, attempts, writes = code_service(SERVER, cleanup, verify_reset)
            config = root / "reset-pl" / "config"
            config.mkdir(parents=True)
            (config / "config.json").write_text(json.dumps({"setting_defaults":{"language":"pl"}}))
            polish = Desktop("reset-pl", root, cleanup)
            polish.press_button("Nie pamiętasz hasła?")
            polish.see("Zresetuj")
            polish.click("Serwer", 28)
            polish.xdo("type", proxy)
            polish.xdo("key", "Tab")
            other, = remaining
            polish.xdo("type", other)
            polish.press_button("Wyślij e-mail do resetowania hasła")
            polish.press_button("Ustaw hasło")
            def reset_status():
                return json.loads(polish.accessible_controls("--status"))
            until("empty verification code", lambda: "Wpisz kod weryfikacyjny" in reset_status())
            assert not attempts and not writes
            polish.xdo("type", "000000")
            polish.press_button("Wyloguj pozostałe sesje: nie")
            polish.click("Nowe", 28)
            polish.xdo("type", "Anemone-Sunrise-79")
            polish.xdo("key", "Return")
            until("Polish confirmation prompt", lambda: "Powtórz nowe hasło" in json.loads(polish.accessible_controls("--status")))
            polish.xdo("type", "Anemone-Sunrise-79")
            polish.xdo("key", "Return")
            confirm = "Potwierdź resetowanie i wyloguj pozostałe urządzenia"
            polish.button_bounds(confirm)
            polish.xdo("key", "BackSpace")
            polish.button_bounds("Ustaw hasło")
            polish.xdo("type", "9")
            polish.xdo("key", "Return")
            polish.button_bounds(confirm)
            polish.xdo("key", "shift+Tab", "shift+Tab", "BackSpace")
            polish.button_bounds("Ustaw hasło")
            polish.xdo("type", "1")
            polish.xdo("key", "Return")
            polish.press_button(confirm)
            until("wrong code rejected", lambda: "Kod weryfikacyjny został odrzucony" in reset_status())
            polish.button_bounds("Ustaw hasło")
            assert confirm not in json.loads(polish.accessible_controls())
            assert attempts == ["000001"] and not writes
            polish.xdo("key", "ctrl+a", "type", "538142")
            polish.xdo("key", "Return")
            polish.press_button(confirm)
            until("accepted code and refused password", lambda: f"Zaakceptowano kod dla adresu {other}" in reset_status()
                  and "Retry password change" in polish.accessible_controls("--status"))
            assert attempts == ["000001", "538142"] and writes == [True]
            polish.press_button("Ustaw hasło")
            polish.focus_button(confirm)
            assert "Powtórz nowe hasło" not in reset_status()
            print("PASS: editing the code withdrew the warning. A wrong code sent no password. A corrected code verified the email and a refused change required fresh confirmation.", flush=True)
            polish.run("import", "-window", polish.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/reset-pl.png")
            for app in (bob, fresh):
                assert api(app, "account/whoami")["user_id"] == "@bob:chatrix.test"
            polish.xdo("key", "Return")
            polish.button_bounds("Zaloguj się")
            assert attempts == ["000001", "538142"] and writes == [True, True]
            for token in tokens:
                try:
                    with urlopen(Request(SERVER + "/_matrix/client/v3/account/whoami",
                                         headers={"Authorization":"Bearer " + token})):
                        raise AssertionError("Previous session survived confirmed reset")
                except HTTPError as error:
                    assert error.code == 401 and json.load(error)["errcode"] == "M_UNKNOWN_TOKEN"
            print("PASS: editing the Polish password confirmation withdrew the sign-out warning. Both sessions stayed signed in until explicit confirmation, then Synapse rejected both tokens.", flush=True)
            sys.exit(0)
        if sys.argv[1:] == ["--message-notifications"]:
            alice.all_rooms()
            bob.xdo("key", "ctrl+comma")
            bob.click("Preferences")
            bob.press_button("Send public receipts: on")
            until("private read receipts enabled", lambda: "Send public receipts: off" in json.loads(bob.accessible_controls()))
            bob.press_button("Back to chat")
            bob.xdo("key", "ctrl+comma")
            bob.see("pairing")
            bob.click("Notifications", buttons=True)
            bob.click("rules", buttons=True)
            def choose_mode(index, mode):
                def locate():
                    words = bob.words(True, enlarged=True)
                    rows = []
                    for word in words:
                        if word["text"].casefold() != "off":
                            continue
                        line = {w["text"].casefold(): w for w in words if abs(int(w["top"]) - int(word["top"])) < 6}
                        if {"on", "off", "noisy"} <= line.keys():
                            rows.append(line)
                    return rows[index][mode.lower()] if len(rows) == 4 else None
                button = until("message rule controls", locate)
                bob.xdo("mousemove", "--window", bob.window, int(button["left"]) + 4, int(button["top"]) + 4, "click", 1)
            def delivered():
                return {n["event"]["event_id"]: n["actions"] for n in api(bob, "notifications?limit=50")["notifications"]}
            tips = {}
            for index, (room_name, rule) in enumerate([
                ("DM", "room_one_to_one"), ("Encrypted", "encrypted_room_one_to_one"),
                ("Meadow", "message"), ("Harbor", "encrypted")]):
                alice.click(room_name, left=70, right=438)
                alice.see(room_name, left=440)
                selected = alice.selected()
                prefix = "rooms/" + quote(selected, safe="") + "/messages?dir=b&limit=8"
                kind = "m.room.encrypted" if index in (1,3) else "m.room.message"
                def latest():
                    return next((e["event_id"] for e in api(alice, prefix)["chunk"]
                                 if e["type"] == kind and e["sender"] == "@alice:chatrix.test"), None)
                def send_event(text):
                    before = latest()
                    alice.send(text)
                    return until("new message on homeserver", lambda: (event := latest()) and event != before and event)
                def poll_events(txn):
                    poll = "org.matrix.msc3381.poll."
                    text = "org.matrix.msc1767.text"
                    path = "rooms/" + quote(selected, safe="") + "/send/" + poll
                    start = api(alice, path + "start/" + txn, "PUT", {text:"Fruit?", poll+"start":{
                        "kind":poll+"disclosed", "question":{text:"Fruit?"}, "max_selections":1,
                        "answers":[{"id":"a",text:"Apple"},{"id":"b",text:"Pear"}]}})["event_id"]
                    end = api(alice, path + "end/" + txn, "PUT", {text:"Ended", poll+"end":{},
                        "m.relates_to":{"rel_type":"m.reference","event_id":start}})["event_id"]
                    return [start, end]
                for mode in ["Off", "On", "Noisy"]:
                    choose_mode(index, mode)
                    expected = [] if mode == "Off" else ["notify"]
                    if mode == "Noisy":
                        expected.append({"set_tweak":"sound","value":"default"})
                    until("message actions saved", lambda: api(bob, "pushrules/global/underride/.m.rule." + rule)["actions"] == expected)
                    events = []
                    if index in (0, 2):
                        poll_ids = [".org.matrix.msc3930.rule.poll_" + action +
                                    ("_one_to_one" if index == 0 else "") for action in ("start", "end")]
                        until("poll rules follow the message level", lambda: all(
                            api(bob, "pushrules/global/underride/" + id)["actions"] == expected for id in poll_ids))
                        events = poll_events(room_name + mode)
                    event = send_event(room_name + mode)
                    events.append(event)
                    if mode == "Off":
                        muted = events
                    else:
                        until("notifications with chosen actions", lambda: all(delivered().get(e) == expected for e in events))
                        assert not set(muted).intersection(delivered())
                print("PASS: Off, On and Noisy changed delivery for " + rule, flush=True)
                tips[selected] = event
            original = bob.selected()
            def room_data(room, kind):
                return "user/%40bob%3Achatrix.test/rooms/" + quote(room, safe="") + "/account_data/" + kind
            for room in tips:
                api(bob, room_data(room, "m.marked_unread"), "PUT", {"unread":True})
            bob.click("Back", buttons=True)
            bob.click("Mark", buttons=True)
            bob.xdo("mousemove", "--window", bob.window, 550, 540, "click", "--repeat", 15, 5)
            marked = until("marked four rooms as read", lambda: bob.accessible_controls(
                "--status-bounds", "Marked 4 rooms as read").strip())
            _, y, _, h = json.loads(marked)
            assert 140 <= y < y + h <= 708, marked
            def read_positions():
                sql = "select room_id,event_id from receipts_linearized where user_id='@bob:chatrix.test' and receipt_type=?"
                def receipts(kind):
                    return json.loads(subprocess.check_output(["docker","exec",os.environ["CHATRIX_TEST_CONTAINER"],"python","-c",
                        "import json,sqlite3,sys; print(json.dumps(dict(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],(sys.argv[2],)))))", sql,kind]))
                return receipts("m.read.private"), receipts("m.read")
            private, public = read_positions()
            for room, event in tips.items():
                assert private.get(room) == event and public.get(room) != event
                assert not api(bob, room_data(room, "m.marked_unread"))["unread"]
            bob.xdo("mousemove", "--window", bob.window, 550, 320, "click", "--repeat", 15, 4)
            bob.click("chat")
            bob.all_rooms()
            bob.click("Unreads", left=70, right=438)
            bob.see("unread", left=70, right=438)
            bob.press_button("Show all chats")
            bob.button_bounds("Encrypted workshop")
            assert not json.loads(bob.accessible_controls("--pressed", "Filter by Unreads"))
            assert bob.selected() == original
            print("PASS: Mark all as read cleared four rooms and their manual flags, sent private receipts, and preserved the open chat.", flush=True)
            sys.exit(0)
        bob.click("DM", left=70, right=438)
        dm = until("opened DM", lambda: (r := bob.selected()) != ROOM and r)
        path = quote(dm, safe="")
        push = "pushrules/global/"
        custom = {"conditions": [{"kind":"event_match","key":"room_id","pattern":dm},
                                 {"kind":"event_match","key":"type","pattern":"test.special"}], "actions":[]}
        api(bob, push + "override/special", "PUT", custom)
        def open_notifications():
            bob.press_button("Room info")
            bob.click_room_action("Room settings")
            bob.button_bounds("Back to settings")
            bob.press_button("Notifications")
            bob.button_bounds("Back to General")
        def send(text, mention=False):
            content = {"msgtype":"m.text", "body":text,
                       "m.mentions":{"user_ids":["@bob:chatrix.test"]} if mention else {}}
            return api(alice, "rooms/" + path + "/send/m.room.message/" + text, "PUT", content)["event_id"]
        def notices():
            return {n["event"]["event_id"] for n in api(bob, "notifications?limit=40")["notifications"]}
        bob.all_rooms()
        bob.click("Encrypted", left=70, right=438)
        bob.button_bounds("Room info: Encrypted workshop")
        bob.type_room_draft("Chervil")
        bob.see("Chervil", left=440)
        more = "More Options: Workshop DM"
        bell = "Notification options: Workshop DM"
        assert bell not in json.loads(bob.accessible_controls())
        bob.xdo("key", "ctrl+k")
        bob.button_bounds("Close room switcher")
        bob.xdo("type", "Workshop")
        def result_button(name, button=1):
            x, y, w, h = bob.button_bounds(name)
            assert (w, h) == (20, 20)
            bob.xdo("mousemove", "--window", bob.window, x + 10, y + 10, "click", button)
        def result_menu_closed(label):
            until("closed " + label, lambda: label not in json.loads(bob.accessible_controls()))
            bob.button_bounds("Open Workshop DM")
            assert bob.selected() == ROOM
        x, y, w, h = bob.button_bounds("Open Encrypted workshop")
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2)
        result_button("More Options: Encrypted workshop", 3)
        bob.button_bounds("Copy link to Encrypted workshop")
        bob.xdo("key", "Escape")
        result_menu_closed("Copy link to Encrypted workshop")
        bob.xdo("mousemove", "--window", bob.window, 560, 90)
        until("hovered result became the keyboard selection", lambda: more not in json.loads(bob.accessible_controls()))
        bob.button_bounds("More Options: Encrypted workshop")
        bob.xdo("type", " DM")
        result_button(more)
        bob.button_bounds("Favourite Workshop DM")
        assert "Copy link to Workshop DM" not in json.loads(bob.accessible_controls())
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-options.png")
        bob.xdo("key", "End", "Escape")
        result_menu_closed("Favourite Workshop DM")
        bob.xdo("key", "BackSpace")
        bob.button_bounds("Open Workshop DM")
        result_button(more)
        x, y, w, h = bob.button_bounds("Favourite Workshop DM")
        bob.xdo("mousemove", "--window", bob.window, x+w//2, y+h//2, "click", 1)
        bob.button_bounds("Unfavourite Workshop DM")
        assert json.loads(bob.accessible_controls("--pressed", "Unfavourite Workshop DM"))
        bob.xdo("key", "Home", "Down", "Return")
        result_menu_closed("Unfavourite Workshop DM")
        result_button(bell)
        bob.button_bounds("Mute room")
        assert json.loads(bob.accessible_controls("--pressed", "Match default setting"))
        bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/picker-notifications.png")
        # Finish the menu's async request after Keyboard has taken focus.
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            bob.xdo("key", "End", "Return", "ctrl+slash")
            bob.see("shortcuts")
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        until("picker mute", lambda: any(r["rule_id"] == dm for r in api(bob, "pushrules/")["global"]["override"]))
        from session_record_journey import account_data
        session = bob.session()["session"]
        settings = account_data(SERVER, session, "im.vector.web.settings")
        account_data(SERVER, session, "im.vector.web.settings", {**settings, "MessageComposerInput.ctrlEnterToSend":True})
        until("synced after mute", lambda: "New line: Enter" in json.loads(bob.accessible_controls("--text")))
        bob.xdo("key", "End")
        bob.see("Autocomplete")
        bob.xdo("key", "Escape")
        result_menu_closed("Mute room")
        bob.check_focused_text("Workshop D")
        account_data(SERVER, session, "im.vector.web.settings", settings)
        print("PASS: delayed Mute completed behind Keyboard. End and Escape worked and the switcher regained query focus.", flush=True)
        result_button(bell)
        bob.button_bounds("Match default setting")
        assert json.loads(bob.accessible_controls("--pressed", "Mute room"))
        bob.press_button("Match default setting")
        result_menu_closed("Mute room")
        until("picker reset", lambda: all(r["rule_id"] != dm for r in api(bob, "pushrules/")["global"]["override"]))
        result_button(more)
        bob.button_bounds("Favourite Workshop DM")
        def rename_dm(name):
            api(alice, "rooms/" + path + "/state/m.room.name", "PUT", {"name":name})
        rename_dm("Hawthorn")
        until("renamed result dismissed the popup", lambda: "Favourite Workshop DM" not in json.loads(bob.accessible_controls()))
        bob.xdo("key", "ctrl+a")
        bob.xdo("type", "Hawthorn")
        bob.button_bounds("Open Hawthorn")
        rename_dm("Workshop DM")
        until("original name restored", lambda: "Open Hawthorn" not in json.loads(bob.accessible_controls()))
        bob.xdo("key", "Escape")
        until("closed the picker", lambda: "Close room switcher" not in json.loads(bob.accessible_controls()))
        bob.see("Chervil", left=440)
        print("PASS: Ctrl+K favourited and unfavourited the DM. End and Enter muted its notifications. Reset removed its push rule and kept the workshop draft.", flush=True)
        def hover_dm():
            def hover():
                x, y, w, h = bob.button_bounds("Workshop DM", 68, 440)
                bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2)
                return more in json.loads(bob.accessible_controls())
            until("DM hover shortcuts", hover)
            mx, my, mw, mh = bob.button_bounds(more)
            bx, by, bw, bh = bob.button_bounds(bell)
            assert (mw, mh, bw, bh, bx - mx, by - my) == (24, 24, 24, 24, 28, 0)
            return (mx + 12, my + 12), (bx + 12, by + 12)
        options, _ = hover_dm()
        bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "row-menu.png"))
        bob.xdo("mousemove", "--window", bob.window, *options, "click", 1)
        bob.button_bounds("Favourite Workshop DM")
        bob.xdo("mousemove", "--window", bob.window, 560, 100, "click", 1)
        until("More Options dismissed", lambda: "Favourite Workshop DM" not in json.loads(bob.accessible_controls()))
        assert bob.selected() == ROOM
        bob.xdo("mousemove", "--window", bob.window, 560, 400)
        until("room actions hidden", lambda: more not in json.loads(bob.accessible_controls()))
        _, notifications = hover_dm()
        before = bob.button_bounds("Workshop DM")
        bob.xdo("mousemove", "--window", bob.window, *notifications, "click", 1)
        x, y, w, h = bob.button_bounds("Mute room")
        assert bob.button_bounds("Workshop DM") == before
        assert json.loads(bob.accessible_controls("--pressed", "Match default settings"))
        bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "notification-options.png"))
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
        until("mute override", lambda: any(r["rule_id"] == dm for r in api(bob, "pushrules/")["global"]["override"]))
        assert bob.selected() == ROOM
        bob.see("Chervil", left=440)
        print("PASS: both hover shortcuts opened their own menu. Muting the DM kept the workshop and its draft open.", flush=True)
        muted = send("Silent", True)
        until("mute menu closed", lambda: "Mute room" not in json.loads(bob.accessible_controls()))
        def select_dm():
            if bob.selected() == dm:
                return True
            bob.click("DM", left=70, right=438)
        until("opened muted DM", select_dm)
        bob.see("Silent", left=440)
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.see("Silent", left=440)
        open_notifications()
        until("Mute selected after restart", lambda: bob.accessible_controls("--pressed", "Mute").strip() == "true")
        bob.press_button("Mentions & keywords")
        until("mentions room rule", lambda: any(r["rule_id"] == dm and not r["actions"] for r in api(bob, "pushrules/")["global"]["room"]))
        ordinary = send("Ordinary")
        mention = send("Mentioned", True)
        until("mention reached notification list", lambda: mention in notices())
        assert not {muted, ordinary} & notices()
        bob.press_button("All messages")
        until("all messages use sound", lambda: any(r["rule_id"] == dm and {"set_tweak":"sound","value":"default"} in r["actions"]
                                                    for r in api(bob, "pushrules/")["global"]["room"]))
        loud = send("Audible")
        until("ordinary message reached notification list", lambda: loud in notices())
        bob.press_button("Default")
        until("room rule removed", lambda: all(r["rule_id"] != dm for r in api(bob, "pushrules/")["global"]["room"]))
        assert api(bob, push + "override/special")["conditions"] == custom["conditions"]
        assert not any(r["rule_id"] == dm for r in api(alice, "pushrules/")["global"]["room"])
        print("PASS: a room member muted even mentions, restarted, enabled mentions only, received all messages, then restored defaults without changing another rule.", flush=True)
        bob.press_button("Account notification settings")
        bob.press_button("Notifications for this account: on")
        until("account notifications disabled", lambda: api(bob, push + "override/.m.rule.master")["enabled"])
        bob.see("centre", buttons=True)
        hidden = {"email", "desktop", "keywords", "targets", "audible"}
        assert hidden.isdisjoint(w["text"].lower() for w in bob.words(True, enlarged=True))
        blocked = send("Quiet", True)
        bob.click("chat")
        bob.see("Quiet", left=440)
        bob.xdo("key", "ctrl+comma")
        bob.see("pairing")
        bob.click("Notifications", buttons=True)
        bob.press_button("Notifications for this account: off")
        until("account notifications restored", lambda: not api(bob, push + "override/.m.rule.master")["enabled"])
        restored = send("Resumed", True)
        until("new mention delivered", lambda: restored in notices())
        assert blocked not in notices()
        print("PASS: disabling the account master switch suppressed a mention; enabling it in account settings restored delivery.", flush=True)
        bob.see("Desktop", buttons=True)
        bob.click("chat")
        bob.click("Encrypted", left=70, right=438)
        until("different timeline selected", lambda: bob.selected() == ROOM)
        def count():
            return int(bob.run("dunstctl", "count", "displayed").stdout.strip())
        bob.run("dunstctl", "close-all")
        api(alice, "rooms/" + path + "/send/m.room.message/spoiler", "PUT",
            {"msgtype":"m.text", "body":"Petals Daffodil", "format":"org.matrix.custom.html",
             "formatted_body":"Petals <span data-mx-spoiler><strong>Daffodil</strong></span>",
             "m.mentions":{"user_ids":["@bob:chatrix.test"]}})
        until("desktop received a spoiler", lambda: count() > 0)
        bob.run("dunstctl", "close-all")
        history = bob.run("dunstctl", "history").stdout
        assert "Petals [Spoiler]" in history and "Daffodil" not in history, history
        print("PASS: the native notification kept Petals and replaced the concealed word with [Spoiler].", flush=True)
        send("Cornflower", True)
        until("desktop displayed a notification", lambda: count() > 0)
        bob.run("dunstctl", "action")
        until("activating notification opened its DM", lambda: bob.selected() == dm)
        bob.see("Cornflower", left=440)
        def archive():
            bob.run("dunstctl", "close-all")
            return bob.run("dunstctl", "history").stdout
        assert "Cornflower" in archive()
        send("AlreadyVisible", True)
        bob.see("AlreadyVisible", left=440)
        assert count() == 0
        bob.xdo("key", "ctrl+comma")
        bob.click("Notifications", buttons=True)
        bob.click("preview", buttons=True)
        settings_file = bob.data / bob.session()["store"] / "notifications.json"
        until("preview disabled on this device", lambda: not json.loads(settings_file.read_text())["notificationBodyEnabled"])
        assert "notificationsEnabled" not in json.loads(settings_file.read_text())
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.see("AlreadyVisible", left=440)
        bob.click("Encrypted", left=70, right=438)
        until("left the DM", lambda: bob.selected() == ROOM)
        send("Confidential", True)
        until("desktop displayed a private preview", lambda: count() > 0)
        history = archive()
        assert "New room activity" in history and "Confidential" not in history
        bob.xdo("key", "ctrl+comma")
        bob.click("Notifications", buttons=True)
        bob.see("Desktop", buttons=True)
        device = bob.session()["session"]["device_id"]
        api(bob, "devices/" + quote(device, safe=""), "PUT", {"display_name":"Receiver"})
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("bob")
        laptop.xdo("key", "ctrl+comma")
        laptop.click("Sessions")
        from identity_journey import scroll_settings
        laptop.button_bounds("Device details for Receiver")
        scroll_settings(laptop, True)
        laptop.see("Receiver")
        x, y, w, h = laptop.button_bounds("Device details for Receiver")
        assert 0 < y < y + h < 740, (x, y, w, h)
        laptop.xdo("mousemove", "--window", laptop.window, x + w//2, y + h//2, "click", 1)
        laptop.press_button("Session notifications: on")
        def device_settings(id):
            return api(bob, "user/%40bob%3Achatrix.test/account_data/org.matrix.msc3890.local_notification_settings." + id)
        until("receiver silenced remotely", lambda: device_settings(device)["is_silenced"])
        until("receiver observed the remote switch", lambda: not any(w["text"] == "Desktop" for w in bob.words(True, enlarged=True)))
        silenced = send("RemoteMute", True)
        until("account still received the muted device's message", lambda: silenced in notices())
        assert count() == 0 and not device_settings(laptop.session()["session"]["device_id"])["is_silenced"]
        laptop.press_button("Session notifications: off")
        bob.see("Desktop", buttons=True)
        send("RemoteRestore", True)
        until("receiver resumed native delivery", lambda: count() > 0)
        archive()
        print("PASS: a second session silenced and re-enabled just the receiver's desktop notifications.", flush=True)
        bob.click("Desktop", buttons=True)
        send("Suppressed", True)
        bob.click("chat")
        bob.click("DM", left=70, right=438)
        bob.see("Suppressed", left=440)
        assert count() == 0 and "Suppressed" not in archive()
        print("PASS: a native desktop notification opened its DM. Viewing the room suppressed duplicates. Hidden previews survived restart and turning off desktop notifications stopped delivery.", flush=True)
        bob.click("Encrypted", left=70, right=438)
        bob.see("workshop", left=440)
        bob.audio_capture.unlink(missing_ok=True)
        send("SoundOnly", True)
        def heard_chime():
            import array, wave
            if not bob.audio_capture.exists():
                return False
            try:
                with wave.open(str(bob.audio_capture)) as wav:
                    assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
                    samples = array.array("h", wav.readframes(wav.getnframes()))
                    peaks = [i for i in range(1, len(samples)) if samples[i-1] < 0 <= samples[i]]
                    cycles = sum(abs(b - a - wav.getframerate()/740) < 2 for a,b in zip(peaks,peaks[1:]))
                    return cycles > 80 and max(samples) > 200
            except (EOFError, wave.Error):
                return False
        until("noisy mention produced the chime on the audio output", heard_chime)
        assert count() == 0
        bob.xdo("key", "ctrl+comma")
        bob.click("Notifications", buttons=True)
        bob.click("Audible", buttons=True)
        bob.click("default", buttons=True)
        until("reset banner override", lambda: "notificationsEnabled" not in json.loads(settings_file.read_text()))
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.see("workshop", left=440)
        bob.audio_capture.unlink(missing_ok=True)
        send("BannerOnly", True)
        until("desktop alert with sound disabled", lambda: count() > 0)
        archive()
        until("open the room with the silent banner", select_dm)
        bob.see("BannerOnly", left=440)
        assert not bob.audio_capture.exists()
        print("PASS: recorded the notification tone with banners off, then disabled sound, restarted, and received a silent banner.", flush=True)
        bob.click("Encrypted", left=70, right=438)
        bob.see("Encrypted", left=440)
        bob.xdo("key", "ctrl+comma")
        bob.click("Notifications", buttons=True)
        bob.click("Audible", buttons=True)
        bob.click("chat")
        bus_config = root / "bob-bus.conf"
        original = bus_config.read_text()
        def apply_policy(config):
            bus_config.write_text(config)
            bob.run("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus",
                    "/org/freedesktop/DBus", "org.freedesktop.DBus.ReloadConfig")
        deny = '<deny send_destination="org.freedesktop.Notifications" send_interface="org.freedesktop.Notifications" send_member="Notify"/>'
        apply_policy(original.replace("</policy>", deny + "</policy>"))
        probe = bob.run("notify-send", "Permission probe", check=False)
        assert probe.returncode != 0 and any(word in probe.stderr.lower() for word in ("denied", "rejected")), probe.stderr
        archive()
        blocked = send("OSDenied", True)
        until("server notification despite OS denial", lambda: blocked in notices())
        until("audio output despite OS denial", heard_chime)
        assert count() == 0 and "OSDenied" not in archive()
        apply_policy(original)
        send("OSRestored", True)
        until("banner after restoring OS permission", lambda: count() > 0)
        print("PASS: the private desktop bus denied native banners. The same mention still produced sound and a server notification; restoring OS permission resumed banners without changing Chatrix settings.", flush=True)
        archive()
        bob.xdo("key", "ctrl+comma")
        bob.click("Notifications", buttons=True)
        def test_notification(expected_error=None):
            bob.xdo("mousemove", "--window", bob.window, 550, 540, "click", "--repeat", 15, 5)
            bob.click("Test", buttons=True)
            if expected_error:
                # Errors appear under the heading, above the scrolled Test button.
                until(expected_error, lambda: expected_error in bob.accessible_controls("--status"))
                top()
        position = bob.selected()
        previous = notices()
        bob.audio_capture.unlink(missing_ok=True)
        test_notification()
        until("test produced a native banner", lambda: count() == 1)
        until("test played the notification sound", heard_chime)
        assert "Test notification" in archive() and notices() == previous and bob.selected() == position
        def top():
            bob.xdo("mousemove", "--window", bob.window, 550, 320, "click", "--repeat", 15, 4)
        def toggle(word):
            top()
            bob.click(word, buttons=True)
        toggle("Desktop")
        bob.audio_capture.unlink(missing_ok=True)
        test_notification()
        until("test sound with banners disabled", heard_chime)
        assert count() == 0
        toggle("Audible")
        bob.audio_capture.unlink(missing_ok=True)
        test_notification("desktop banners and sound are both off")
        bob.see("both")
        assert count() == 0 and not bob.audio_capture.exists()
        toggle("Desktop")
        test_notification()
        until("silent test banner", lambda: count() == 1)
        assert "Test notification" in archive() and not bob.audio_capture.exists()
        toggle("Audible")
        laptop.press_button("Session notifications: on")
        until("receiver silenced for the test", lambda: device_settings(device)["is_silenced"])
        test_notification("notifications are off for this session")
        bob.see("session")
        assert count() == 0 and not bob.audio_capture.exists()
        laptop.press_button("Session notifications: off")
        top()
        bob.see("Desktop", buttons=True)
        print("PASS: the test button followed each channel separately and stayed silent with both channels off or the session silenced.", flush=True)
        bob.click("on", buttons=True)
        until("account muted before testing", lambda: api(bob, push + "override/.m.rule.master")["enabled"])
        bob.audio_capture.unlink(missing_ok=True)
        test_notification("account notifications are off")
        bob.see("off")
        assert count() == 0 and not bob.audio_capture.exists()
        print("PASS: Test notification produced an OS banner and recorded tone without sending a Matrix event. Muting the account stopped both.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--typing"]:
        bob = Desktop("bob", root, cleanup)
        bob.login()
        def indicator(desktop):
            return any(" is typing" in label for label in json.loads(desktop.accessible_controls("--status")))
        def change(desktop, *controls):
            desktop.open_settings()
            desktop.press_button("Preferences")
            for control in controls:
                desktop.press_button(control)
            desktop.press_button("Back to chat")
        def quiet(desktop):
            for _ in range(5):
                assert not indicator(desktop)
        alice.type_message("Crocus")
        alice.see("Crocus", left=440)
        until("Bob sees Alice typing", lambda: indicator(bob))
        label = bob.see("typing", left=440)
        x, y, w, h = bob.button_bounds("View profile: alice", 440, 800)
        assert (x, w, h) == (468, 26, 26) and y <= int(label["top"]) < y + h, (x, y, w, h, label)
        assert y + h < bob.button_bounds("Send message")[1]
        assert not indicator(alice)
        bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "bob-typing.png"))
        alice.xdo("key", "Return")
        until("sending clears typing", lambda: not indicator(bob))
        change(bob, "Show typing notifications: on")
        alice.type_message("Quiet")
        quiet(bob)
        change(bob, "Show typing notifications on this device: off")
        alice.xdo("type", "again")
        until("re-enabled incoming notices", lambda: indicator(bob))
        change(alice, "Send typing notifications: on")
        until("turning off outgoing notices clears typing", lambda: not indicator(bob))
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Quietagain", left=440)
        alice.type_message("private")
        quiet(bob)
        change(alice, "Restore default outgoing typing notifications")
        alice.type_message("public")
        until("outgoing notices restored after restart", lambda: indicator(bob))
        print("PASS: typing is visible on the peer only; incoming and outgoing switches suppress it", flush=True)
        change(bob, "Send typing notifications on this device: on")
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.see("Crocus", left=440)
        laptop = Desktop("laptop", root, cleanup)
        laptop.sign_in("bob")
        laptop.button_bounds("Room info: Encrypted workshop")
        alice.type_message("Tulip")
        until("local show overrides hidden account after restart", lambda: indicator(bob))
        quiet(laptop)
        bob.type_message("LocalDraft")
        quiet(alice)
        laptop.type_room_draft("VisibleDraft")
        until("second device can send typing", lambda: indicator(alice))
        laptop.xdo("key", "ctrl+a", "BackSpace")
        until("empty draft stopped typing", lambda: not indicator(alice))
        change(bob, "Use account outgoing typing notifications")
        bob.see("LocalDraft", left=440)
        bob.type_message("shared")
        until("reset restored outgoing notices", lambda: indicator(alice))
        alice.type_message("Rose")
        until("outgoing reset kept incoming override", lambda: indicator(bob))
        change(bob, "Use account incoming typing notifications")
        alice.type_message("Narcissus")
        quiet(bob)
        change(bob, "Restore default incoming typing notifications")
        alice.type_message("Daisy")
        until("account reset showed incoming notices on both devices", lambda: indicator(bob) and indicator(laptop))
        print("PASS: Bob's device showed incoming typing and suppressed outgoing typing across restart. His laptop followed the opposite account choices. Independent resets restored both directions and kept the draft.", flush=True)
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        config = bob.config / "config.json"
        deployment = json.loads(config.read_text()) if config.exists() else {}
        deployment.setdefault("setting_defaults", {}).update({
            "dontSendTypingNotifications": True, "showTypingNotifications": False})
        config.write_text(json.dumps(deployment))
        bob.start()
        bob.button_bounds("Send message")
        until("previous typing expired", lambda: not indicator(alice))
        alice.type_room_draft("Iris")
        until("peer without deployment overrides sees typing", lambda: indicator(laptop))
        quiet(bob)
        bob.type_room_draft("Hidden")
        quiet(alice)
        change(bob, "Send typing notifications: off", "Show typing notifications: off")
        bob.type_room_draft("Shared")
        until("explicit account send beats disabled deployment", lambda: indicator(alice))
        alice.type_room_draft("Peony")
        until("explicit account display beats disabled deployment", lambda: indicator(bob))
        change(bob, "Restore default outgoing typing notifications", "Restore default incoming typing notifications")
        until("account reset cleared both active indicators", lambda: not indicator(bob) and not indicator(alice))
        print("PASS: explicit account choices overrode deployment defaults in both directions. Reset cleared active typing and restored both defaults.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--room-settings"]:
        bob = Desktop("bob", root, cleanup)
        bob.login()
        def header_icons(device):
            icons = {}
            for name in ("Public room", "New members see history", "Anyone can see history"):
                rect = device.accessible_controls("--image-bounds", name).strip()
                if rect:
                    icons[name] = json.loads(rect)
            return icons
        until("shared history in the encrypted header", lambda:
              set(header_icons(bob)) == {"New members see history"})
        owner = alice.session()["session"]
        owner_headers = {"Authorization":"Bearer " + owner["access_token"], "Content-Type":"application/json"}
        state_url = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/state"
        def room_state():
            with urlopen(Request(state_url, headers=owner_headers)) as response:
                return {e["type"] + "/" + e["state_key"]: e["content"] for e in json.load(response)}
        def account_name(device):
            user = quote(device.session()["session"]["user_id"], safe="")
            with urlopen(Request(SERVER + "/_matrix/client/v3/profile/" + user, headers=owner_headers)) as response:
                return json.load(response)["displayname"]
        def general(device):
            device.click_room_action("Room settings")
            device.see("General")
            device.xdo("mousemove", "--window", device.window, 560, 585, "click", "--repeat", 12, 5)
        original = room_state()
        names = [account_name(device) for device in (alice, bob)]
        alice.type_message("Unsaved")
        alice.press_button("Room info")
        general(alice)
        alice.click("Name", 28)
        alice.xdo("key", "ctrl+a", "type", "Cancelled")
        alice.click("topic", 28)
        alice.xdo("type", "Unsaved topic")
        alice.press_button("Remove picture")
        alice.press_button("Cancel")
        until("original room picture restored", lambda: alice.swatch((237, 74, 163)))
        alice.click("Name", 28)
        alice.check_focused_text("Encrypted workshop")
        assert "Save changes" not in json.loads(alice.accessible_controls()) and room_state() == original
        alice.xdo("type", "Pending")
        alice.click("topic", 28)
        alice.xdo("type", "Pending topic")
        alice.check_focused_text("Pending topic")
        alice.button_bounds("Save changes")
        alice.press_button("Advanced")
        alice.press_button("Refresh information")
        alice.button_bounds("Copy ID")
        alice.press_button("Back to General")
        alice.button_bounds("Save changes")
        alice.xdo("mousemove", "--window", alice.window, 560, 585, "click", "--repeat", 12, 5)
        alice.click("Name", 28)
        alice.check_focused_text("Pending")
        alice.click("topic", 28)
        alice.check_focused_text("Pending topic")
        assert alice.selected() == ROOM and room_state() == original
        print("PASS: Advanced refresh and Back kept the pending name and topic without writing either.", flush=True)
        alice.xdo("key", "Escape")
        alice.see("Unsaved", left=440)
        general(alice)
        alice.click("Name", 28)
        alice.check_focused_text("Encrypted workshop")
        assert "Save changes" not in json.loads(alice.accessible_controls()) and room_state() == original
        print("PASS: Cancel restored the picture and both fields. Escape discarded pending edits. Reopening General and reading Synapse confirmed the original room state.", flush=True)
        alice.click("topic", 28)
        alice.xdo("type", "Wildflowers **Crocus**")
        alice.press_button("Save changes")
        alice.xdo("mousemove", "--window", alice.window, 560, 320, "click", "--repeat", 12, 4)
        alice.click("chat")
        alice.see("Unsaved", left=440)
        bob.press_button("Room info")
        bob.see("Wildflowers", left=800)
        topic_url = state_url + "/m.room.topic/"
        topic = room_state()["m.room.topic/"]
        assert topic["topic"] == "Wildflowers **Crocus**"
        assert any("<strong>Crocus</strong>" in t["body"] for t in topic["m.topic"]["m.text"] if t.get("mimetype") == "text/html")
        # A distinct HTML rendering lets us distinguish it from the plain fallback on screen.
        topic["m.topic"]["m.text"] = [{"body":topic["topic"]}, {"mimetype":"text/html", "body":"Wildflowers <b>Primrose</b>"}]
        with urlopen(Request(topic_url, json.dumps(topic).encode(), owner_headers, method="PUT")):
            pass
        bob.see("Primrose", left=800)
        until("room info confirms the shared history icon", lambda:
              "New members see history" in json.loads(bob.accessible_controls("--status")))
        assert not any(w["text"] == "Edit" and int(w["left"]) >= 800 for w in bob.words(True, enlarged=True))
        general(bob)
        for field in ("Name", "Topic"):
            bob.click(field, 28)
            bob.xdo("key", "ctrl+a", "type", "Denied")
        assert {"Room Name: Encrypted workshop", "Room Topic: Wildflowers **Crocus**"} <= set(json.loads(bob.accessible_controls("--status")))
        assert "Save changes" not in json.loads(bob.accessible_controls())
        bob.press_button("Security & Privacy")
        assert not any(w["text"] == "Ask" for w in bob.words())
        opened_help = Path(bob.env["CHATRIX_OPENED_URL"])
        bob.press_button("Learn about history sharing")
        until("member opened history help", lambda: opened_help.exists() and
              opened_help.read_text().strip() == "https://element.io/en/help#e2ee-history-sharing")
        alice.click_room_action("Room settings")
        alice.click("Privacy")
        alice.press_button("Members since invited")
        until("invited history reached the member", lambda:
              "✓ Members since invited" in json.loads(bob.accessible_controls("--status")))
        assert room_state()["m.room.history_visibility/"] == {"history_visibility": "invited"}
        alice.press_button("Anyone can join")
        alice.click("Cancel")
        bob.see("invite")
        bob.press_button("Back to chat")
        bob.button_bounds("Room info: Encrypted workshop")
        until("invited history removed the shared icon", lambda: not header_icons(bob))
        alice.press_button("Anyone can join")
        alice.click("Make")
        until("public join rule reached the member's header", lambda: set(header_icons(bob)) == {"Public room"})
        history_url = topic_url.replace("m.room.topic/", "m.room.history_visibility/")
        def set_history(value):
            data = json.dumps({"history_visibility":value}).encode()
            with urlopen(Request(history_url, data, owner_headers, method="PUT")):
                pass
        set_history("world_readable")
        # Wait for the second icon before measuring the first. Its position changes
        # when the title shrinks to make room for both.
        until("public history icon", lambda: bob.accessible_controls("--image-bounds", "Anyone can see history").strip())
        icons = header_icons(bob)
        globe, profile = icons["Public room"], icons["Anyone can see history"]
        assert globe[2:] == profile[2:] == [16, 16] and profile[0] == globe[0] + 22, icons
        assert 440 < globe[0] < profile[0] < 784 and globe[1] == profile[1] < 48, icons
        set_history("invited")
        until("public room with invited history", lambda: set(header_icons(bob)) == {"Public room"})
        bob.press_button("Open room settings")
        bob.click("Privacy")
        bob.see("public")
        alice.see("public")
        alice.press_button("Invitation only")
        bob.see("invite")
        alice.click("chat")
        # Returning from settings retains the scroll offset of the menu item.
        alice.button_bounds("Room settings", 800, 1120)
        alice.xdo("mousemove", "--window", alice.window, 960, 400, "click", "--repeat", 12, 4)
        badge = "New members don't see history"
        def restricted_history_badge():
            bounds = alice.accessible_controls("--status-bounds", badge, "800", "1120").strip()
            return bounds and 64 <= json.loads(bounds)[1] <= 400
        until("room info shows invited history visibility", restricted_history_badge)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/restricted-history.png")
        assert not header_icons(alice)
        print("PASS: the member's encrypted header followed shared, invited and world-readable history. The public room icon followed the join rule independently.", flush=True)
        before = room_state()
        general(alice)
        alice.click("Name", 28)
        alice.xdo("key", "ctrl+a", "type", "  Marigold  ")
        alice.press_button("Save changes")
        until("room name saved", lambda: "Save changes" not in json.loads(alice.accessible_controls()))
        alice.click("Name", 28)
        alice.check_focused_text("Marigold")
        renamed = {**before, "m.room.name/": {"name": "Marigold"}}
        assert room_state() == renamed and renamed["m.room.topic/"] == topic
        alice.press_button("Back to chat")
        bob.press_button("Back to chat")
        bob.button_bounds("Room info: Marigold")
        powers = before["m.room.power_levels/"]
        def set_powers(value):
            with urlopen(Request(state_url + "/m.room.power_levels/", json.dumps(value).encode(), owner_headers, method="PUT")):
                pass
        set_powers({**powers, "events": {**powers["events"], "m.room.topic": 0}})
        bob.button_bounds("Edit topic", 800, 1120)
        general(bob)
        bob.click("Name", 28)
        bob.xdo("key", "ctrl+a", "type", "Denied")
        assert "Room Name: Marigold" in json.loads(bob.accessible_controls("--status"))
        assert "Save changes" not in json.loads(bob.accessible_controls())
        bob.click("Topic", 28)
        bob.check_focused_text("Wildflowers **Crocus**")
        bob.xdo("key", "BackSpace")
        bob.press_button("Save changes")
        until("empty topic saved", lambda: "Save changes" not in json.loads(bob.accessible_controls()))
        cleared = room_state()["m.room.topic/"]
        assert_empty_topic(cleared)
        bob.press_button("Security & Privacy")
        set_powers(powers)
        alice.button_bounds("Add topic", 800, 1120)
        general(alice)
        alice.click("Name", 28)
        alice.check_focused_text("Marigold")
        alice.click("Topic", 28)
        # Typing without selecting must leave only the probe in the reopened field.
        alice.xdo("type", "Probe")
        alice.check_focused_text("Probe")
        alice.press_button("Back to chat")
        alice.see("Unsaved", left=440)
        assert alice.selected() == ROOM and room_state() == {**renamed, "m.room.topic/": cleared}
        assert [account_name(device) for device in (alice, bob)] == names
        print("PASS: General trimmed Marigold and kept the formatted topic. With only topic permission Bob cleared both representations. Reopening kept the name, empty topic, profiles and draft.", flush=True)
        alice.click("Lab", right=70)
        alice.space_menu("Space settings")
        alice.see("General")
        alice.see("Lab")
        alice.click("Privacy")
        alice.button_bounds("Ask to join")
        assert "Show advanced" not in json.loads(alice.accessible_controls())
        alice.click("Ask")
        alice.see("knock")
        space_id = json.loads((alice.data / alice.session()["store"] / "selection.json").read_text())["space"]
        space_path = quote(space_id, safe="")
        peer_headers = {"Authorization": "Bearer " + bob.session()["session"]["access_token"], "Content-Type": "application/json"}
        with urlopen(Request(SERVER + "/_matrix/client/v3/knock/" + space_path, data=b"{}", headers=peer_headers)):
            pass
        tabs = json.loads(alice.accessible_controls("--tabs"))
        assert [name for name, active, *_ in tabs if active] == ["Security & Privacy"]
        assert "People" not in [name for name, *_ in tabs]
        alice.press_button("Room directory")
        alice.press_button("Publish")
        listing = SERVER + "/_matrix/client/v3/directory/list/room/" + space_path
        def listing_visibility():
            with urlopen(Request(listing, headers=peer_headers)) as response:
                return json.load(response)["visibility"]
        until("ask-to-join space listed", lambda: listing_visibility() == "public")
        alice.press_button("Unpublish")
        alice.press_button("Confirm unlisting")
        until("ask-to-join space unlisted", lambda: listing_visibility() == "private")
        alice.press_button("Back to Security & Privacy")
        alice.see("knock")
        alice.press_button("Anyone can join")
        from guest_access_journey import run as check_guest_access
        check_guest_access(alice, bob, SERVER, ROOM, space_id, until)
        def listed():
            search = {"filter": {"generic_search_term": "Lab", "room_types": ["m.space"]}}
            with urlopen(Request(SERVER + "/_matrix/client/v3/publicRooms", headers=peer_headers, data=json.dumps(search).encode())) as response:
                return any(r["room_id"] == space_id for r in json.load(response)["chunk"])
        alice.click("directory")
        alice.click("Publish")
        until("space found in public directory", listed)
        alice.click("Unpublish")
        alice.press_button("Confirm unlisting")
        until("space no longer listed", lambda: not listed())
        alice.click("chat")
        alice.see("Unsaved", left=440)
        assert alice.selected() == ROOM
        alice.click_room_action("Room settings")
        alice.click("Privacy")
        from allowed_spaces_journey import run as check_allowed_spaces
        check_allowed_spaces(alice, bob, SERVER, ROOM, space_id, until)
        print("PASS: room and space panels opened their General settings; moderator topic reached the member's read-only page, draft and room retained", flush=True)
        print("PASS: history and join rules synced to the member; public-room confirmation cancelled, peer knocked then joined the space and saw its guest policy", flush=True)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"help_encryption_url": SERVER + "/encryption-guide", "setting_defaults": {
            "UIFeature.advancedSettings": False, "UIFeature.roomHistorySettings": False}}))
        alice.start()
        alice.see("Unsaved", left=440)
        alice.press_button("Open room settings")
        alice.see("General")
        def absent(word):
            return all(w["text"].casefold() != word for w in alice.words(True, enlarged=True))
        assert absent("advanced")
        alice.click("Privacy")
        alice.see("invite")
        assert absent("history") and absent("since")
        assert "Learn about history sharing" not in json.loads(alice.accessible_controls())
        alice.click("chat")
        alice.space_menu("Space settings")
        alice.see("General")
        assert absent("advanced")
        alice.click("Privacy")
        from sidebar_journey import checkbox
        checkbox(alice, until, "Preview space", True)
        alice.press_button("Show advanced")
        checkbox(alice, until, "Enable guest access", True)
        print("PASS: deployment disabled both Advanced tabs and room history controls. Preview space and guest access remained available.", flush=True)
        warning = "Messages in this room are not end-to-end encrypted"
        for desktop in [alice, bob]:
            desktop.click("chat")
            desktop.all_rooms()
            desktop.xdo("key", "ctrl+k")
            desktop.button_bounds("Close room switcher")
            desktop.xdo("type", "Workshop DM")
            desktop.xdo("key", "Return")
            until("opened the existing DM", lambda: "Room info: Workshop DM" in json.loads(desktop.accessible_controls()))
            desktop.see("without", left=440)
            assert not header_icons(desktop)
            until("unencrypted composer warning", lambda: warning in json.loads(desktop.accessible_controls("--status")))
        bob.type_room_draft("PrimroseDraft")
        bob.see("PrimroseDraft", left=440)
        assert warning in json.loads(bob.accessible_controls("--status"))
        assert not any(w["text"] == "Enable" for w in bob.words() if int(w["left"]) >= 440)
        alice.press_button("Enable encryption in settings")
        alice.see("Privacy")
        assert [name for name, active, *_ in json.loads(alice.accessible_controls("--tabs")) if active] == ["Security & Privacy"]
        bob.press_button("Open room settings")
        bob.click("Privacy")
        bob.see("disabled")
        assert not any(w["text"] == "Enable" for w in bob.words(True, enlarged=True))
        alice.press_button("Anyone can join")
        alice.see("public")
        alice.click("Enable", buttons=True)
        alice.click("Continue", buttons=True)
        alice.press_button("Learn about encryption")
        assert not json.loads(alice.accessible_controls("--tabs"))
        until("owner opened deployment encryption guide", lambda: opened_help.read_text().strip() == SERVER + "/encryption-guide")
        alice.click("Cancel", buttons=True)
        bob.see("disabled")
        alice.click("Enable", buttons=True)
        alice.click("Continue", buttons=True)
        alice.click("Confirm", buttons=True)
        bob.see("enabled")
        bob.click("chat")
        alice.click("chat")
        for desktop in [alice, bob]:
            assert not any(w["text"] == "without" for w in desktop.words() if int(w["left"]) >= 440)
            until("encryption cleared composer warning", lambda: warning not in json.loads(desktop.accessible_controls("--status")))
        bob.see("PrimroseDraft", left=440)
        print("PASS: the unencrypted warning stayed visible while typing. Enabling encryption removed it on both devices and preserved Bob's draft.", flush=True)
        alice.send("Moonflower")
        bob.see("Moonflower", left=440)
        dm_path = quote(alice.selected(), safe="")
        with urlopen(Request(SERVER + "/_matrix/client/v3/rooms/" + dm_path + "/messages?dir=b&limit=5", headers=peer_headers)) as response:
            latest = json.load(response)["chunk"][0]
            assert latest["type"] == "m.room.encrypted" and "Moonflower" not in str(latest["content"])
        print("PASS: a member could not enable encryption. The owner cancelled once before enabling it, and the peer decrypted the next message.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--invites"]:
        headers = {"Content-Type": "application/json"}
        def api(path, data=None):
            with urlopen(Request(SERVER + "/_matrix/client/v3/" + path,
                                 None if data is None else json.dumps(data).encode(), headers)) as response:
                return json.load(response)
        bob = api("login", {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": "bob"},
                            "password": "chatrix-test-password"})
        headers["Authorization"] = "Bearer " + bob["access_token"]
        invitee = alice.session()["session"]["user_id"]
        avatar = api("rooms/" + quote(ROOM, safe="") + "/state/m.room.avatar/")["url"]
        targets = [api("createRoom", {"name": name, "invite": [invitee], "initial_state":[
            {"type":"m.room.avatar", "state_key":"", "content":{"url":avatar}}]})["room_id"] for name in ("Aster", "Sage")]
        space = api("createRoom", {"name": "Nursery", "creation_content": {"type": "m.space"}, "invite": [invitee]})["room_id"]
        def membership(room):
            return api("rooms/" + quote(room, safe="") + "/state/m.room.member/" + quote(invitee, safe=""))["membership"]
        account_url = SERVER + "/_matrix/client/v3/user/" + quote(invitee, safe="") + "/account_data/io.element.msc4278.media_preview_config"
        own = {"Content-Type":"application/json", "Authorization":"Bearer " + alice.session()["session"]["access_token"]}
        def invite_rule():
            with urlopen(Request(SERVER + "/_matrix/client/v3/pushrules/", headers=own)) as response:
                return any(r["rule_id"] == targets[0] for r in json.load(response)["global"]["override"])
        def invite_bell(current, mode):
            x, y, w, h = alice.button_bounds("Invitation to Aster", 68, 440)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2)
            alice.press_button("Notification options: Aster")
            until("checked invitation mode " + current, lambda:
                  alice.accessible_controls("--pressed", current).strip() == "true")
            alice.press_button(mode)
            until("invitation menu closed", lambda: mode not in json.loads(alice.accessible_controls()))
            assert alice.selected() == ROOM and membership(targets[0]) == "invite"
        invite_bell("Match default settings", "Mute room")
        until("muted the pending invitation", invite_rule)
        def invite_options():
            x, y, w, h = alice.button_bounds("Invitation to Aster", 68, 440)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2)
            alice.press_button("More Options: Aster")
            alice.button_bounds("Leave Aster")
            assert {"Settings for Aster", "Invite to Aster"}.isdisjoint(json.loads(alice.accessible_controls()))
        def invite_action(label):
            invite_options()
            alice.press_button(label)
            until("closed Aster menu", lambda: "Leave Aster" not in json.loads(alice.accessible_controls()))
            assert alice.selected() == ROOM and membership(targets[0]) == "invite"
        def invite_data(path, value=None):
            url = SERVER + "/_matrix/client/v3/user/" + quote(invitee, safe="") + "/rooms/" + quote(targets[0], safe="") + "/" + path
            with urlopen(Request(url, None if value is None else json.dumps(value).encode(), own,
                                 method="GET" if value is None else "PUT")) as response:
                return json.load(response)
        invite_action("Copy link to Aster")
        from urllib.parse import unquote
        assert targets[0] in unquote(alice.run("xclip", "-selection", "clipboard", "-o").stdout)
        invite_data("account_data/m.marked_unread", {"unread":True})
        invite_action("Mark Aster as read")
        assert not invite_data("account_data/m.marked_unread")["unread"]
        invite_data("tags/u.botany", {"order":0.41})
        invite_action("Favourite Aster")
        alice.button_bounds("Collapse Favourites")
        assert invite_data("tags")["tags"] == {"u.botany":{"order":0.41}, "m.favourite":{}}
        print("PASS: copying Aster's link, clearing its unread flag and favouriting it kept the invitation pending and preserved u.botany.", flush=True)
        def preview_data(update=None):
            req = Request(account_url, None if update is None else json.dumps(update).encode(), own,
                          method="GET" if update is None else "PUT")
            with urlopen(req) as response:
                return json.load(response)
        baseline = {"media_previews":"private", "org.example.keep":7}
        preview_data(baseline)
        alice.click("Aster", left=70, right=438)
        alice.see("Decline")
        assert alice.selected() == ROOM and membership(targets[0]) == "invite"
        def avatar_pixels():
            return alice.color_area((237,74,163), "372x715+68+22")
        until("invitation thumbnail", lambda: avatar_pixels() > 400)
        alice.xdo("key", "ctrl+comma")
        alice.click("Privacy")
        alice.click_settings_button("Moderation and safety")
        alice.click("Hide", buttons=True)
        until("account hides invitation pictures", lambda: preview_data() == {**baseline, "invite_avatars":"off"})
        alice.click("chat")
        alice.see("Aster", left=70, right=438)
        until("invitation now uses a fallback", lambda: avatar_pixels() == 0)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.press_button("Expand filter list")
        alice.press_button("Filter by Invites")
        alice.press_button("Collapse filter list")
        until("Invites stayed visible after collapsing", lambda:
              "Filter by Invites" in (labels := json.loads(alice.accessible_controls()))
              and "Filter by Mentions" not in labels)
        invite_bell("Mute room", "Match default settings")
        until("invitation rule removed", lambda: not invite_rule())
        print("PASS: the invitation bell muted Aster, showed the rule after restart and restored the default without joining or leaving the workshop.", flush=True)
        alice.button_bounds("Collapse Favourites")
        invite_options()
        alice.button_bounds("Unfavourite Aster")
        assert json.loads(alice.accessible_controls("--pressed", "Unfavourite Aster"))
        alice.press_button("Set low priority for Aster")
        alice.button_bounds("Collapse Low priority")
        assert invite_data("tags")["tags"] == {"u.botany":{"order":0.41}, "m.lowpriority":{}}
        invite_action("Restore priority for Aster")
        assert invite_data("tags")["tags"] == {"u.botany":{"order":0.41}}
        invite_data("tags/m.favourite", {})
        invite_action("Unfavourite Aster")
        assert invite_data("tags")["tags"] == {"u.botany":{"order":0.41}}
        invite_options()
        alice.press_button("Move Aster to section")
        alice.button_bounds("New section for Aster")
        assert "Leave Aster" in json.loads(alice.accessible_controls())
        assert alice.selected() == ROOM and membership(targets[0]) == "invite"
        alice.press_button("New section for Aster")
        alice.click("name", left=70, right=438)
        alice.xdo("type", "Wildflowers")
        alice.press_button("Create section")
        alice.button_bounds("Collapse Wildflowers")
        assert any(tag.startswith("element.io.section.") for tag in invite_data("tags")["tags"])
        invite_action("Remove Aster from Wildflowers")
        assert invite_data("tags")["tags"] == {"u.botany":{"order":0.41}}
        print("PASS: reopening the invitation menu picked up a remote favourite. Aster moved into a new custom section and back without joining.", flush=True)
        invite_action("Leave Aster")
        alice.button_bounds("Confirm decline")
        alice.press_button("Back to rooms")
        assert membership(targets[0]) == "invite"
        print("PASS: invitation tags survived restart. Low priority replaced Favourites, reset kept the unrelated tag and cancelling decline kept Aster pending.", flush=True)
        alice.press_button("Invitation to Aster")
        alice.button_bounds("Decline")
        assert avatar_pixels() == 0
        preview_data({**baseline, "invite_avatars":"on"})
        until("remote account change restored invitation picture", lambda: avatar_pixels() > 400)
        assert membership(targets[0]) == "invite"
        alice.click("Back", left=70, right=438)
        print("PASS: selecting an invitation displayed its room image. Hiding invitation avatars synced to the account and survived restart. A remote setting change restored the image without joining.", flush=True)
        alice.open_settings()
        alice.click("Privacy")
        alice.click_settings_button("Reject all 3 invites")
        until("bulk rejection", lambda: all(membership(r) == "leave" for r in targets))
        assert membership(space) == "invite"
        alice.click_settings_button("Moderation and safety")
        with urlopen(SERVER + "/_matrix/client/versions") as response:
            versions = json.load(response)
        features = versions.get("unstable_features", {})
        stable = any(v.startswith("v1.") and int(v[3:]) >= 18 for v in versions["versions"]) or features.get("org.matrix.msc4380.stable")
        legacy = features.get("org.matrix.msc4155")
        if stable or legacy:
            alice.click("Block")
            alice.see("Allow")
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("Send", left=440)
            alice.xdo("key", "ctrl+comma")
            alice.click("Privacy")
            alice.click_settings_button("Moderation and safety")
            alice.see("Allow")
            try:
                api("rooms/" + quote(targets[0], safe="") + "/invite", {"user_id": invitee})
            except HTTPError as error:
                assert error.code == 403 and json.load(error)["errcode"] == "M_INVITE_BLOCKED"
            else:
                raise AssertionError("Homeserver accepted an invitation while blocking was enabled")
            assert membership(targets[0]) == "leave" and membership(space) == "invite"
            alice.click("Allow")
            alice.see("Block")
            print("PASS: invitation blocking survived restart and Synapse refused the inviter. A pending space invitation stayed intact.", flush=True)
        else:
            alice.see("unavailable")
            assert not any(r["text"] == "Block" for r in alice.words())
            print("PASS: the older homeserver offers no invitation blocking control.", flush=True)
        alice.press_button("Back to chat")
        alice.enable_device_tools()
        from session_record_journey import account_data
        for key, supported, event, enabled, disabled in (
            ("inviteRules", legacy, "org.matrix.msc4155.invite_permission_config", {"allBlocked":True}, {"allBlocked":False}),
            ("blockInvites", stable, "m.invite_permission_config", True, False),
        ):
            if not supported:
                alice.press_button("Quick settings")
                alice.press_button("Developer tools")
                alice.press_button("Settings explorer")
                alice.press_button(key)
                alice.button_bounds("Back to settings list")
                assert not any(name.startswith("Edit ") for name in json.loads(alice.accessible_controls()))
                alice.press_button("Close")
                print("PASS:", key, "was locked on a homeserver without that rule.", flush=True)
                continue
            session = alice.session()["session"]
            keep = {"org.example.keep":{"nested":7}}
            if key == "inviteRules":
                keep["blocked_users"] = ["@stranger:chatrix.test"]
            account_data(SERVER, session, event, keep)
            alice.edit_setting(key, "Account", enabled, json.dumps(enabled, separators=(",", ":")), ("Account",),
                               invalid=1, error_word="boolean" if key == "inviteRules" else "true")
            data = account_data(SERVER, session, event)
            assert data == ({**keep, "default_action":"block"} if key == "blockInvites" else
                            {**keep, "blocked_users":[*keep["blocked_users"], "*"]}), data
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.button_bounds("Send message")
            try:
                api("rooms/" + quote(targets[0], safe="") + "/invite", {"user_id": invitee})
            except HTTPError as error:
                assert error.code == 403 and json.load(error)["errcode"] == "M_INVITE_BLOCKED"
            else:
                raise AssertionError("The explorer failed to block an invitation")
            if stable and key == "inviteRules":
                alice.open_settings()
                alice.press_button("Security & Privacy")
                alice.press_button("Moderation and safety")
                alice.button_bounds("Allow new invitations")
                account_data(SERVER, alice.session()["session"], "m.invite_permission_config", {"default_action":"allow"})
                alice.button_bounds("Block new invitations")
                alice.press_button("Back to chat")
                assert account_data(SERVER, alice.session()["session"], event) == data
                print("PASS: the stable allow rule took precedence in Moderation without removing the legacy block.", flush=True)
            alice.edit_setting(key, "Account", None, json.dumps(disabled, separators=(",", ":")), ("Account",))
            assert account_data(SERVER, alice.session()["session"], event) == keep
            print("PASS:", key, "blocked the inviter after restart. Reset preserved the other fields and rules.", flush=True)
        alice.open_settings()
        alice.press_button("Security & Privacy")
        for room in targets:
            api("rooms/" + quote(room, safe="") + "/invite", {"user_id": invitee})
        alice.click_settings_button("Accept all 2 invites")
        until("bulk acceptance", lambda: all(membership(r) == "join" for r in targets))
        assert membership(space) == "invite"
        alice.press_button("Back to chat")
        assert alice.selected() == ROOM
        alice.open_directory()
        alice.click("Accept")
        until("separate space invitation accepted", lambda: membership(space) == "join")
        print("PASS: bulk rejection and acceptance changed room memberships, kept the chat open and left space invitations pending", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--privacy"]:
        from identity_journey import scroll_settings
        from session_record_journey import account_data
        session = alice.session()["session"]
        event = "m.ignored_user_list"
        invite = "Invitation to Workshop invitation"
        accept = "Accept all 1 invites"
        alice.all_rooms()
        alice.button_bounds(invite)
        alice.press_button("Room Options")
        alice.press_button("Show message previews: off")
        def previews():
            return {r["text"] for r in alice.words(enlarged=True, region=(68, 438))}
        bob = Desktop("bob", root, cleanup)
        bob.login()
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        laptop.open_settings()
        laptop.click("Privacy")
        scroll_settings(laptop, True)
        laptop.see("ignored")
        laptop.button_bounds(accept)
        laptop.press_button("Back to chat")
        laptop.all_rooms()
        laptop.button_bounds(invite)
        bob.send("Campion")
        campion = alice.see("Campion", left=440)
        until("Bob's encrypted room preview", lambda: "Campion" in previews())
        alice.xdo("mousemove", "--window", alice.window, int(campion["left"]) + 4, int(campion["top"]) + 4, "click", 3)
        alice.click("React", left=440)
        alice.press_button("React with thumbs up")
        until("reaction on Bob's encrypted message", lambda: {"You", "reacted", "Campion"} <= previews())
        root_word = laptop.see("Campion", left=440, right=800)
        laptop.xdo("mousemove", "--window", laptop.window, int(root_word["left"]) + 4, int(root_word["top"]) + 4, "click", 3)
        laptop.press_button("Reply in thread")
        laptop.see("Campion", left=800)
        laptop.xdo("type", "ThreadDraft")
        laptop.see("ThreadDraft", left=800)
        alice.open_member("bob")
        alice.click_room_action("Ignore user")
        until("Cancel focused", lambda: "Cancel" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "Encr")
        alice.button_bounds("Open Encrypted workshop")
        alice.xdo("key", "ctrl+slash")
        alice.see("shortcuts")
        alice.xdo("key", "Escape")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "ypted")
        alice.check_focused_text("Encrypted")
        alice.xdo("key", "Escape")
        until("Cancel regained focus", lambda: "Cancel" in json.loads(alice.accessible_controls("--focused")))
        print("PASS: Keyboard returned to the switcher above Ignore. Closing the switcher restored Cancel.", flush=True)
        alice.xdo("key", "Escape")
        until("Ignore focus restored", lambda: "Ignore user" in json.loads(alice.accessible_controls("--focused")))
        assert not account_data(SERVER, session, event).get("ignored_users")
        alice.button_bounds(invite)
        alice.xdo("key", "Return")
        alice.button_bounds("Ignore")
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/ignore-review.png")
        extra = {"org.example.keep": {"nested": True}, "ignored_users": {"@ivy:chatrix.test": {"extra": 1}}}
        account_data(SERVER, session, event, extra)
        alice.click_room_action("Ignore")
        alice.button_bounds("Unignore user")
        saved = account_data(SERVER, session, event)
        assert saved == {**extra, "ignored_users": {**extra["ignored_users"], "@bob:chatrix.test": {}}}, saved
        until("invitation hidden", lambda: invite not in json.loads(alice.accessible_controls()))
        until("laptop received Ignore", lambda: invite not in json.loads(laptop.accessible_controls()))
        laptop.see("ThreadDraft", left=800)
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/ignored-thread.png")
        assert not any(w["text"] == "Campion" for w in laptop.words(region=(440, 1120)))
        laptop.button_bounds("Thread options")
        laptop.press_button("Close")
        laptop.open_settings()
        laptop.click("Privacy")
        scroll_settings(laptop, True)
        laptop.see("Unignore")
        for user in ("bob", "ivy"):
            laptop.button_bounds(f"Unignore @{user}:chatrix.test")
        print("PASS: Ignore removed Campion from the open room and thread on the laptop. The thread draft stayed visible.", flush=True)
        until("hidden invitation excluded from bulk actions", lambda: accept not in json.loads(laptop.accessible_controls()))
        account_data(SERVER, session, event, {**extra, "ignored_users": {"@bob:chatrix.test": {}}})
        laptop.see("Unignore")
        print("PASS: Escape kept the invitation. Ignore preserved another person's entry and nested account data, hid the invitation and removed it from bulk actions on a second device.", flush=True)
        alice.press_button("Back to People")
        alice.button_bounds("View member profile: bob")
        until("profile closed", lambda: "Close profile" not in json.loads(alice.accessible_controls()))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/ignored-previews.png")
        until("ignore also removed Bob's room previews", lambda: {"Campion", "Welcome", "bob:", "reacted"}.isdisjoint(previews()))
        bob.send("Nightshade")
        bob.see("Nightshade", left=440)
        assert "Nightshade" not in previews()
        alice.send("Hawthorn")
        alice.see("Hawthorn", left=440)
        until("own preview after ignoring Bob", lambda: "Hawthorn" in previews())
        hawthorn = bob.see("Hawthorn", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(hawthorn["left"]) + 4, int(hawthorn["top"]) + 4, "click", 3)
        bob.press_button("React")
        bob.press_button("React with red heart")
        bob.button_bounds("Remove ❤️ reaction, 1")
        # A later encrypted send proves Alice has synced past Bob's reaction.
        laptop.press_button("Back to chat")
        laptop.send("Nightbloom")
        alice.see("Nightbloom", left=440)
        assert "React with ❤️, 1" not in json.loads(alice.accessible_controls())
        laptop.open_settings()
        laptop.click("Privacy")
        scroll_settings(laptop, True)
        laptop.see("Unignore")
        print("PASS: Bob reacted to Alice's own message. His heart stayed hidden after Alice synced the next message.", flush=True)
        assert not any(w["text"] == "Nightshade" for w in alice.words())
        alice.press_button("Search this room")
        alice.button_bounds("Search all rooms")
        alice.xdo("type", "Night")
        def night_results():
            rows = [name for name in json.loads(alice.accessible_controls()) if name.startswith(("Show message from ", "Show context from "))]
            if any("Nightbloom" in r for r in rows):
                return rows
        results = until("visible Nightbloom result", night_results)
        assert all("Nightshade" not in r and "Campion" not in r for r in results), results
        print("PASS: searching Night showed Alice's Nightbloom and excluded Bob's text from results and context.", flush=True)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.open_settings()
        alice.click("Privacy")
        scroll_settings(alice, True)
        alice.see("Unignore")
        laptop.click_settings_button("Unignore @bob:chatrix.test")
        until("empty ignored list", lambda: alice.accessible_controls("--paragraph-bounds", "You have no ignored users.").strip())
        assert account_data(SERVER, session, event) == {**extra, "ignored_users": {}}
        laptop.button_bounds(accept)
        alice.press_button("Back to chat")
        alice.button_bounds(invite)
        bob.send("Cyclamen")
        alice.see("Cyclamen", left=440)
        until("Bob's preview after unignore", lambda: "Cyclamen" in previews())
        print("PASS: ignore removed the encrypted and DM previews. Alice's own text and Bob's next message after unignore both appeared.", flush=True)
        print("PASS: ignore hid the sender's new message, survived restart and synced unignore from another device", flush=True)
        alice.open_member("bob")
        alice.press_button("Ignore user")
        until("Cancel focused again", lambda: "Cancel" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "Outside")
        alice.button_bounds("Open Outside space")
        alice.xdo("key", "Return")
        alice.button_bounds("Room info: Outside space")
        until("picker and profile closed", lambda:
              {"Close room switcher", "Close profile"}.isdisjoint(json.loads(alice.accessible_controls())))
        alice.xdo("type", "WillowDraft")
        alice.see("WillowDraft", left=440)
        assert account_data(SERVER, session, event) == {**extra, "ignored_users": {}}
        print("PASS: selecting Outside from the switcher above Ignore focused the new draft without ignoring Bob.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--chat-export"]:
        from chat_export_journey import run as check_export
        bob = Desktop("bob", root, cleanup)
        bob.login()
        check_export(alice, bob, until, root, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--room-report"]:
        from room_report_journey import run as check_room_report
        bob = Desktop("bob", root, cleanup)
        bob.login()
        check_room_report(bob, alice, until, SERVER)
        sys.exit(0)
    if sys.argv[1:] == ["--bulk-redaction"]:
        from bulk_redaction_journey import run
        bob = Desktop("bob", root, cleanup)
        bob.login()
        run(alice, bob, until, SERVER, ROOM)
        sys.exit(0)
    if sys.argv[1:] == ["--moderation"]:
        bob = Desktop("bob", root, cleanup)
        bob.login()
        bob.open_member("alice")
        bob.button_bounds("Ignore user")
        assert {"Room moderation", "Remove from room", "Ban from room", "Mute"}.isdisjoint(json.loads(bob.accessible_controls()))
        bob.press_button("Back to People")
        bob.send("Daffodil")
        row = alice.see("Daffodil", left=440)
        alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 5, "click", 3)
        alice.click("Report", left=440)
        alice.click("Confirm", left=440)
        alice.see("reason", left=440)
        alice.click("Enter", left=440)
        alice.xdo("type", "Repeated advertising")
        alice.click("Confirm", left=440)
        alice.see("homeserver", left=440)
        # Check the submitted event report in this fixture's Synapse database.
        query = "SELECT room_id,user_id,reason FROM event_reports"
        saved = subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            f"import json,sqlite3;print(json.dumps(sqlite3.connect('/data/homeserver.db').execute({query!r}).fetchall()))"])
        assert json.loads(saved) == [[ROOM, "@alice:chatrix.test", "Repeated advertising"]]
        close = until("close report", lambda: next((w for w in alice.words()
                      if w["text"] == "Close" and 440 < int(w["left"]) < 800), None))
        alice.xdo("mousemove", "--window", alice.window, int(close["left"]) + 4, int(close["top"]) + 4, "click", 1)
        path = "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/state/m.room.member/" + quote("@bob:chatrix.test", safe="")
        token = alice.session()["session"]["access_token"]
        def membership():
            with urlopen(Request(SERVER + path, headers={"Authorization": "Bearer " + token})) as response:
                return json.load(response)
        for action, expected, reason in [("Remove from room", "leave", "First warning"), ("Ban from room", "ban", "Repeated spam"),
                                          ("Unban from room", "leave", "Appeal accepted")]:
            if action != "Remove from room":
                if "Search room members" in json.loads(alice.accessible_controls()):
                    alice.press_button("Search room members")
                else:
                    x, y, w, h = alice.button_bounds("Invite", 800, 1120)
                    alice.xdo("mousemove", "--window", alice.window, x - 60, y + h // 2, "click", 1)
                alice.xdo("key", "ctrl+a")
                alice.xdo("type", "bob")
                alice.xdo("key", "Return")
            alice.open_member("bob")
            alice.click_room_action(action)
            alice.button_bounds("Apply action")
            if action == "Remove from room":
                alice.xdo("key", "Escape")
                until("returned to Remove", lambda: action in json.loads(alice.accessible_controls("--focused")))
                assert membership()["membership"] == "join"
                alice.xdo("key", "Return")
            elif action == "Unban from room":
                # The room introduction has its own Invite to this room button.
                assert not alice.accessible_controls("--bounds", "Invite to this room", "800", "1120").strip()
            until("visible moderation review", lambda: 64 < alice.button_bounds("Apply action")[1] < 700)
            alice.xdo("type", reason)
            alice.see(reason.split()[0], left=800)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/" + action.split()[0] + "-review.png")
            alice.click_room_action("Apply action")
            until(action + " membership and reason", lambda: (m := membership())["membership"] == expected and m.get("reason") == reason)
            if action == "Remove from room":
                alice.see("removed", left=440, right=800)
                alice.see("warning", left=440, right=800)
            elif action == "Ban from room":
                alice.see("banned", left=440, right=800)
                alice.see("spam", left=440, right=800)
                alice.press_button("Reveal banned user")
                hide = until("revealed ban target", lambda: next((label for label in json.loads(alice.accessible_controls())
                             if label in ("Hide banned user: bob", "Hide banned user: @bob:chatrix.test")), None))
                alice.see("spam", left=440, right=800)
                alice.press_button(hide)
                alice.button_bounds("Reveal banned user")
                assert hide not in json.loads(alice.accessible_controls("--text"))
                print("PASS: the ban notice revealed Bob on request and hid his name again while keeping the reason visible.", flush=True)
            else:
                alice.see("unbanned", left=440, right=800)
        until("removed member no longer sees workshop", lambda: bob.selected() != ROOM)
        print("PASS: member denied; moderator cancelled, kicked, banned and unbanned with the recorded reasons", flush=True)
        # A kick can also withdraw an invitation. The owner remains in the room throughout.
        invite = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/invite"
        def invite_bob():
            with urlopen(Request(invite, headers={"Authorization":"Bearer " + token, "Content-Type":"application/json"},
                                 data=json.dumps({"user_id":"@bob:chatrix.test"}).encode())) as response:
                assert response.status == 200
            until("new invitation visible to moderator", lambda: membership()["membership"] == "invite")
        invite_bob()
        until("room invitation takes precedence over directory match", lambda:
              "bob: Invited" in json.loads(alice.accessible_controls("--status")))
        alice.open_member("bob")
        alice.press_button("Withdraw invitation")
        alice.press_button("Apply action")
        until("withdrawal reached the server", lambda: membership()["membership"] == "leave")
        until("directory match lost its invitation", lambda:
              "bob: Invited" not in json.loads(alice.accessible_controls("--status")))
        alice.open_member("bob")
        alice.button_bounds("Invite to this room", 800, 1120)
        alice.press_button("Close profile")
        print("PASS: Bob's pending invitation replaced his directory match. Withdrawing it from his profile restored the directory result and Invite action.", flush=True)
        for command, expected, reason in [
                ("remove", "leave", "Withdraw invitation"), ("kick", "leave", "Second withdrawal"),
                ("ban", "ban", "Unsolicited invitations"), ("unban", "leave", "")]:
            if command in ("remove", "kick"):
                invite_bob()
            alice.send(f"/{command} @bob:chatrix.test " + reason)
            until(command + " applied", lambda: (m := membership())["membership"] == expected and m.get("reason", "") == reason)
            if command == "kick":
                alice.see("withdrew", left=440, right=800)
                alice.see("withdrawal", left=440, right=800)
        print("PASS: /remove and /kick withdrew two invitations. /ban and /unban changed the same member's state; Synapse stored the supplied reasons.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--drafts"]:
        def focus_draft(button="Send"):
            if button == "Post":
                alice.see("Post", left=440)
            _, y, _, h = alice.button_bounds("Send message")
            alice.xdo("mousemove", "--window", alice.window, 500, y + h // 2, "click", 1)
        def type_draft(text):
            focus_draft()
            alice.xdo("type", text)
            alice.see(text, left=440)
        def composer_words():
            return {r["text"] for r in alice.words() if int(r["top"]) > 665 and int(r["left"]) >= 440}
        alice.all_rooms()
        for message in ("Primrose", "Cedar"):
            alice.send(message)
            until("queued " + message, lambda: message not in composer_words() and any(
                w["text"] == message and int(w["left"]) >= 440 for w in alice.words()))
        anchor = int(alice.see("Cedar", left=440)["top"])
        type_draft("Iris")
        alice.xdo("key", "shift+Return")
        alice.xdo("type", "Rose")
        alice.xdo("key", "ctrl+Home")
        alice.xdo("type", "A")
        alice.xdo("key", "ctrl+End")
        alice.xdo("type", "s")
        def copy_draft(expected, button=None):
            def clipboard():
                return alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
            if button:
                until("restored draft ready", lambda: alice.accessible_controls("--can-press", "Send message").strip() == "true")
                focus_draft(button)
            subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"no draft copied", env=alice.env, check=True)
            until("clipboard ready", lambda: clipboard() == "no draft copied")
            alice.xdo("key", "ctrl+a", "ctrl+c")
            try:
                until("copied " + expected, lambda: clipboard() == expected)
            except AssertionError as error:
                image = Path(os.environ.get("CHATRIX_TEST_ARTIFACTS", tempfile.gettempdir())) / "chatrix-draft-failure.png"
                alice.run("import", "-window", alice.window, str(image))
                raise AssertionError(f"{error}; clipboard: {clipboard()!r}; screen: {image}; visible: {composer_words()}; focus: {alice.accessible_controls('--focused')}") from error
        copy_draft("AIris\nRoses")
        alice.xdo("key", "ctrl+z")
        copy_draft("AIris\nRose")
        alice.xdo("key", "ctrl+y")
        copy_draft("AIris\nRoses")
        alice.xdo("key", "ctrl+a", "BackSpace")
        assert abs(int(alice.see("Cedar", left=440)["top"]) - anchor) <= 1
        print("PASS: Ctrl+Home and Ctrl+End edited opposite ends of a two-line draft. Undo removed the last letter, Redo restored it, and the sent message stayed at the same height.", flush=True)
        type_draft("Crocus")
        copy_draft("Crocus")
        for direction, text in (("Up", "Cedar"), ("Up", "Primrose"), ("Up", "Primrose"),
                                ("Down", "Cedar"), ("Down", "Crocus")):
            alice.xdo("key", "ctrl+alt+" + direction)
            copy_draft(text)
        alice.press_button("Outside space")
        until("empty draft in second room", lambda: alice.selected() != ROOM and "Crocus" not in composer_words())
        type_draft("Heather")
        alice.xdo("key", "ctrl+alt+Up")
        copy_draft("Heather")
        alice.press_button("Encrypted workshop")
        until("workshop selected", lambda: alice.selected() == ROOM)
        copy_draft("Crocus", "Send")
        personal = alice.config / "mods/personal-composer"
        shutil.copytree(alice.config / "shipped/mods/composer", personal)
        main = personal / "main.js"
        main.write_text(main.read_text().replace(' : "Send"', ' : "Post"'))
        layout = alice.config / "layout.json"
        layout.write_text(layout.read_text().replace('"mod":"composer"', '"mod":"personal-composer"'))
        copy_draft("Crocus", "Post")
        alice.xdo("key", "ctrl+alt+Up")
        copy_draft("Cedar")
        alice.xdo("key", "ctrl+alt+Down")
        copy_draft("Crocus")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        copy_draft("Crocus", "Post")
        x, y, w, h = alice.button_bounds("Send message")
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
        try:
            until("queued message removed from draft", lambda:
                  alice.accessible_controls("--can-press", "Send message").strip() == "false" and "Crocus" not in composer_words())
        except AssertionError:
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/post-failure.png")
            raise
        alice.press_button("Outside space")
        until("second room selected", lambda: alice.selected() != ROOM)
        copy_draft("Heather", "Post")
        alice.press_button("Encrypted workshop")
        until("workshop reopened", lambda: alice.selected() == ROOM)
        until("sent once, composer empty", lambda: "Crocus" not in composer_words() and len(
              [r for r in alice.words() if r["text"] == "Crocus" and int(r["left"]) >= 440]) == 1)
        print("PASS: independent room drafts survived composer replacement and restart; queued draft cleared once", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--previews"]:
        def sidebar_has(desktop, word):
            return any(r["text"] == word for r in desktop.words(enlarged=True, region=(68, 438)))
        def preview_setting(desktop, word):
            desktop.open_settings()
            desktop.press_button("Preferences")
            desktop.press_button("Use default preview setting" if word == "default" else "Show message previews: on")
            desktop.press_button("Back to chat")
        alice.all_rooms()
        alice.send("Clematis")
        alice.see("Clematis", left=440)
        assert not sidebar_has(alice, "Clematis")
        bounds = until("Room Options bounds", lambda: alice.accessible_controls("--bounds", "Room Options").strip())
        x, y, width, height = json.loads(bounds)
        alice.xdo("mousemove", "--window", alice.window, x + width // 2, y + height // 2, "click", 1)
        until("Room Options opened by pointer", lambda: "Show message previews: off" in json.loads(alice.accessible_controls()))
        alice.xdo("click", 1)
        until("Room Options closed by pointer", lambda: "Show message previews: off" not in json.loads(alice.accessible_controls()))
        alice.press_button("Room Options")
        alice.press_button("Show message previews: off")
        until("message preview in Alice's sidebar", lambda: sidebar_has(alice, "Clematis"))
        def replies():
            return {r["text"] for r in alice.words(enlarged=True, region=(68, 438))}
        alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "reply-previews.png"))
        until("plain and formatted reply previews", lambda: {"Seedling", "bob:", "Dogwood"} <= replies())
        assert {"Sprout", "Willow", "Birch", "Secret", "alice:"}.isdisjoint(replies())
        print("PASS: the room list omitted quoted text from a plain reply and displayed the edited DM reply without its spoiler.", flush=True)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        until("message previews after restart", lambda: sidebar_has(alice, "Clematis"))
        alice.send("/me waves")
        until("own emote includes the sender", lambda: {"alice", "waves"} <= replies())
        alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "emote-preview.png"))
        print("PASS: Bob's DM preview included his name. Alice's own message omitted it and her emote showed it after restart.", flush=True)
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        laptop.all_rooms()
        laptop.see("Encrypted")
        # Use a new event so both devices have its keys.
        alice.send("Marigold")
        laptop.see("Marigold", left=440)
        until("new message in first device's sidebar", lambda: sidebar_has(alice, "Marigold"))
        assert not sidebar_has(laptop, "Marigold")
        preview_setting(alice, "default")
        until("built-in preview default", lambda: not sidebar_has(alice, "Marigold"))
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"setting_defaults": {"RoomList.showMessagePreview": True}}))
        alice.start()
        until("deployment enables previews", lambda: sidebar_has(alice, "Marigold"))
        preview_setting(alice, "previews")
        until("device overrides deployment", lambda: not sidebar_has(alice, "Marigold"))
        preview_setting(alice, "default")
        until("reset restores deployment value", lambda: sidebar_has(alice, "Marigold"))
        print("PASS: room list previews followed device and deployment choices across restart and reset", flush=True)
        laptop.send("/html Petals <span data-mx-spoiler>Magnolia</span>")
        until("sidebar shows the visible part of a spoiler", lambda: sidebar_has(alice, "Petals"))
        assert not sidebar_has(alice, "Magnolia")
        alice.press_button("Reveal spoiler")
        alice.see("Magnolia", left=440)
        assert not sidebar_has(alice, "Magnolia")
        print("PASS: revealing Magnolia in the encrypted timeline kept it concealed in the sidebar preview.", flush=True)
        alice.open_settings()
        alice.press_button("Preferences")
        alice.press_button("Developer mode on this device: off")
        alice.button_bounds("Use account developer mode")
        alice.press_button("Back to chat")
        alice.edit_device_only("RoomList.showMessagePreview", False, "false")
        until("explorer hid the sidebar preview", lambda: not sidebar_has(alice, "Petals"))
        alice.edit_device_only("RoomList.showMessagePreview", None, "true")
        until("explorer restored the deployment default", lambda: sidebar_has(alice, "Petals"))
        assert not sidebar_has(alice, "Magnolia") and not sidebar_has(laptop, "Petals")
        print("PASS: the explorer hid the sidebar preview only on this device. Null restored Petals without revealing Magnolia.", flush=True)
        alice.click("DM", left=70, right=438)
        alice.button_bounds("Room info: Workshop DM")
        laptop.send("/html Lavender Iris Violet Lotus Jasmine Clover Tulip Poppy Mint <span data-mx-spoiler>Juniper</span> Orchid")
        until("long encrypted preview", lambda: sidebar_has(alice, "Lavender"))
        assert not sidebar_has(alice, "Orchid")
        lavender = next(r for r in alice.words(enlarged=True, region=(68, 438)) if r["text"] == "Lavender")
        alice.xdo("mousemove", "--window", alice.window, int(lavender["left"]) + 4, int(lavender["top"]) + 4)
        alice.see("Orchid", left=68)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/preview-tooltip.png")
        assert not any(w["text"] == "Juniper" for w in alice.words(enlarged=True))
        alice.xdo("mousemove", "--window", alice.window, 1, 1)
        until("preview tooltip closed", lambda: not any(w["text"] == "Orchid" for w in alice.words(enlarged=True)))
        print("PASS: hovering a truncated room preview showed Orchid at the end and kept Juniper concealed.", flush=True)
        dogwood = alice.see("Dogwood", left=440)
        alice.xdo("mousemove", "--window", alice.window, int(dogwood["left"]) + 4, int(dogwood["top"]) + 4, "click", 3)
        alice.click("React", left=440)
        alice.press_button("React with thumbs up")
        until("reaction on the edited reply", lambda: {"You", "reacted", "Dogwood"} <= replies())
        assert {"Birch", "Willow", "Secret"}.isdisjoint(replies())
        print("PASS: the reaction preview used the edited reply and concealed its spoiler and quotation.", flush=True)
        def masked_match(term):
            def found():
                controls = json.loads(alice.accessible_controls())
                matches = [name for name in controls if name.startswith("Show message from ") and term in name]
                if matches and "1 match" in json.loads(alice.accessible_controls("--status")):
                    assert len(matches) == 1, matches
                    assert all(name.endswith(": " + term + " [Spoiler]") for name in matches), matches
                    assert not any(word in name for name in controls if name.startswith(("Show message from ", "Show context from "))
                                   for word in ("Secret", "Magnolia", "Juniper")), controls
                    return matches[0]
            return until("one masked search result for " + term, found)
        alice.press_button("Search this room")
        alice.button_bounds("Search all rooms")
        alice.xdo("type", "a+b")
        _, y, _, h = alice.button_bounds("Show message from bob: A+b <br> & a+B")
        # A real <br> would put the second match on another line.
        until("both literal matches painted on the same line", lambda:
              alice.color_area((18, 154, 120), f"32x22+562+{y+h-24}") > 150 and
              alice.color_area((18, 154, 120), f"45x22+635+{y+h-24}") > 150)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/literal-search.png")
        print("PASS: searching for a+b highlighted A+b and a+B on either side of literal <br> & text.", flush=True)
        alice.xdo("key", "ctrl+a", "type", "Dogwood")
        masked_match("Dogwood")
        alice.press_button("Search all rooms")
        alice.press_button("Find")
        alice.press_button(masked_match("Dogwood"))
        until("the edited reply opened in the timeline", lambda:
              "Search all rooms" not in json.loads(alice.accessible_controls()) and
              "On this device" not in json.loads(alice.accessible_controls()))
        alice.see("Dogwood", left=440)
        alice.button_bounds("Reveal spoiler")
        alice.press_button("Search this room")
        alice.press_button("Search all rooms")
        alice.press_button("On this device")
        alice.xdo("key", "ctrl+a", "type", "Petals")
        alice.press_button("Find")
        masked_match("Petals")
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/masked-search.png")
        print("PASS: room and global search showed Dogwood [Spoiler] without the reply fallback. Device search kept Magnolia concealed after the timeline reveal.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--timestamps"]:
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        alice.send("Timekeeper")
        for device in [alice, laptop]:
            device.see("Timekeeper", left=440)
        def setting(device, page, control):
            device.open_settings()
            device.click(page)
            if page == "Preferences" or control.startswith("Compact layout:"):
                device.press_button(control)
            else:
                device.click(control)
            device.press_button("Back to chat")
        alice.send("Hourglass")
        def message_positions(device):
            def positions():
                words = {w["text"]: w for w in device.words() if int(w["left"]) >= 440 and int(w["top"]) < 660}
                if "Timekeeper" in words and "Hourglass" in words:
                    first, second = words["Timekeeper"], words["Hourglass"]
                    return int(first["left"]), int(second["top"]) - int(first["top"])
            return until("positions of the two timeline messages", positions)
        # A pending message still has a status heading. Measure after delivery.
        laptop_normal = message_positions(laptop)
        normal = until("sender and receiver show the same delivered spacing", lambda:
                       pos if abs((pos := message_positions(alice))[1] - laptop_normal[1]) <= 1 else None)
        for device in (alice, laptop):
            device.xdo("mousemove", "--window", device.window, 1, 1)
            until("only the latest message shows its clock", lambda: len(clocks(device)) == 1)
        alice.focus_button("View sender profile: alice")
        until("sender focus reveals the earlier clock", lambda: len(clocks(alice)) == 2)
        alice.button_bounds("Options", 440, 800)
        alice.xdo("key", "Tab")
        if any(label.startswith("Go to message:") for label in json.loads(alice.accessible_controls("--focused"))):
            alice.xdo("key", "Tab")
        until("Tab from the sender reached the first message action", lambda:
              "React" in json.loads(alice.accessible_controls("--focused")))
        for key, name in [("Left", "Options"), ("Right", "React"), ("End", "Options"),
                          ("Home", "React"), ("Right", "Reply"), ("Right", "Reply in thread")]:
            alice.xdo("key", key)
            until(key + " focused " + name, lambda: name in json.loads(alice.accessible_controls("--focused")))
        assert message_positions(alice) == normal
        alice.xdo("key", "Tab")
        until("Tab left the action bar", lambda: "Options" not in json.loads(alice.accessible_controls())
              or any(label.startswith("Go to message:") for label in json.loads(alice.accessible_controls("--focused"))))
        print("PASS: the message toolbar used one tab stop. Left and Right wrapped between React and Options, and Home and End reached both ends.", flush=True)
        alice.focus_button("Room info")
        until("leaving the row hides its clock", lambda: len(clocks(alice)) == 1)
        assert "Options" not in json.loads(alice.accessible_controls())
        print("PASS: focusing the earlier sender revealed the time without a pointer. Moving focus to Room info hid the earlier clock.", flush=True)
        first = alice.see("Timekeeper", left=440)
        y = int(first["top"]) + int(first["height"]) // 2
        alice.xdo("mousemove", "--window", alice.window, normal[0] + 30, y)
        until("hover shows an earlier clock", lambda: len(clocks(alice)) == 2)
        assert message_positions(alice) == normal
        alice.xdo("mousemove", "--window", alice.window, 1, 1)
        until("leaving hides only the earlier clock", lambda: len(clocks(alice)) == 1)
        alice.xdo("mousemove", "--window", alice.window, normal[0] + 30, y)
        until("earlier clock available to click", lambda: len(clocks(alice)) == 2)
        alice.xdo("mousemove", "--window", alice.window, 468, y + 3, "click", 1)
        def highlight():
            text = alice.see("Timekeeper", left=440)
            return alice.color_area((38, 40, 45), f"80x10+645+{text['top']}") > 700
        until("the earlier clock highlighted Timekeeper", highlight)
        alice.xdo("mousemove", "--window", alice.window, 1, 1)
        # Clicking the time can leave keyboard focus inside the highlighted row.
        alice.focus_button("Room info")
        until("only the latest time remains after leaving the link", lambda: len(clocks(alice)) == 1)
        print("PASS: the last message kept its timestamp. Hovering the earlier message revealed its clock without moving either line. Clicking that clock highlighted the earlier message.", flush=True)
        alice.press_button("Close")
        alice.xdo("windowsize", alice.window, 640, 740)
        narrow = alice.see("Hourglass", left=82, right=440)
        alice.xdo("mousemove", "--window", alice.window, int(narrow["left"]) + 4, int(narrow["top"]) + 5)
        controls = [alice.button_bounds(label, 82, 640) for label in ("React", "Reply", "Reply in thread", "Edit", "Pin", "Options")]
        assert all(w == h == 28 and 82 <= x <= 612 for x, _, w, h in controls), controls
        x, y, _, _ = controls[-1]
        alice.xdo("mousemove", "--window", alice.window, x + 14, y + 14, "click", 1)
        left, top, width, height = alice.button_bounds("Forward")
        assert abs(left + width - (x + 28 - 16)) <= 2 and 38 <= height <= 39, (left, top, width, height)
        assert "Copy link" not in json.loads(alice.accessible_controls())
        assert int(alice.see("Hourglass", left=82, right=440)["top"]) == int(narrow["top"])
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/narrow-message-options.png")
        # Dismissing Options over the room picture must not open settings.
        alice.xdo("mousemove", "--window", alice.window, 120, 34, "click", 1)
        until("narrow Options closed", lambda: "Forward" not in json.loads(alice.accessible_controls()))
        alice.button_bounds("Room info")
        alice.xdo("mousemove", "--window", alice.window, 1, 1, "windowsize", alice.window, 1120, 740)
        alice.open_room_people()
        until("message positions restored", lambda: message_positions(alice) == normal)
        print("PASS: all six actions fit at 640 px. Clicking Options opened Hourglass's menu and restoring the window kept the message positions.", flush=True)
        setting(alice, "Appearance", "Compact layout: off")
        compact = message_positions(alice)
        assert compact[0] < normal[0] and compact[1] < normal[1], (normal, compact)
        assert message_positions(laptop) == laptop_normal
        assert len(clocks(alice)) == len(clocks(laptop)) == 1, (clocks(alice), clocks(laptop))
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"setting_defaults": {
            "layout": "irc", "showTwelveHourTimestamps": True}}))
        alice.start()
        until("deployment IRC column in 12 hour format", lambda: any(t.endswith(("am", "pm")) for t in irc_clocks(alice)))
        def sender_column(device):
            # The composer can still contain the text for a frame after Send.
            def timeline_word():
                word = device.see("Timekeeper", left=440, right=1119)
                return word if 90 < int(word["top"]) < 655 else None
            word = until("Timekeeper in the IRC timeline", timeline_word)
            return int(word["left"]), int(word["top"]) + 5
        setting(laptop, "Appearance", "IRC")
        laptop_column = sender_column(laptop)[0]
        initial, y = sender_column(alice)
        handle = initial - 4
        alice.xdo("mousemove", "--window", alice.window, handle, y, "mousedown", 1,
                  "mousemove", "--window", alice.window, handle + 48, y, "mouseup", 1)
        until("message body moved with the IRC divider", lambda: sender_column(alice)[0] == initial + 48)
        alice.type_message("IrcDraft", left=440)
        alice.see("IrcDraft", left=440)
        alice.press_button(until("DM in room list", lambda: next((label for label in json.loads(alice.accessible_controls())
                           if label.split(",")[0] == "Workshop DM"), None)))
        alice.button_bounds("Room info: Workshop DM")
        alice.type_message("Timekeeper", left=440)
        alice.press_button("Send message")
        other_column = sender_column(alice)[0]
        assert abs(other_column - initial) <= 1, (other_column, initial)
        alice.all_rooms()
        alice.click("Encrypted", left=70, right=438)
        alice.see("IrcDraft", left=440)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("IrcDraft", left=440)
        widened, y = sender_column(alice)
        assert abs(widened - initial - 48) <= 1, (widened, initial)
        assert sender_column(laptop)[0] == laptop_column
        # Move off the divider so its tooltip doesn't cover the measured text.
        alice.xdo("mousemove", "--window", alice.window, widened - 4, y, "click", "--repeat", 2, 1,
                  "mousemove", "--window", alice.window, 340, 400)
        until("reset room sender width", lambda: sender_column(alice)[0] == initial)
        laptop.open_settings()
        laptop.press_button("Appearance")
        laptop.press_button("Use account layout")
        laptop.press_button("Back to chat")
        print("PASS: dragging the IRC sender divider moved the message body by 48 pixels in one room. Restart restored that width and draft; another room and device kept their original widths. Double-click reset it.", flush=True)
        alice.enable_device_tools()
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button("useCompactLayout")
        alice.button_bounds("Back to settings list")
        assert "Edit Device" not in json.loads(alice.accessible_controls())
        assert "Value: false" in json.loads(alice.accessible_controls("--status"))
        alice.see("Modern")
        alice.press_button("Close")
        setting(alice, "Appearance", "Modern")
        until("device layout hides IRC column", lambda: len(clocks(alice)) == 1)
        # OCR can round a glyph edge by one pixel when the list moves after a restart.
        def check_spacing(expected):
            actual = message_positions(alice)
            assert all(abs(a - b) <= 1 for a, b in zip(actual, expected)), (actual, expected)
        check_spacing(compact)
        alice.edit_device_only("useCompactLayout", None, "false")
        check_spacing(normal)
        assert "compact" not in json.loads((alice.data / alice.session()["store"] / "appearance.json").read_text())
        print("PASS: Compact reduced indentation and spacing on one device. After restart IRC locked it off. Modern restored the stored choice and explorer null restored both measurements.", flush=True)
        setting(alice, "Preferences", "Always show timestamps: off")
        until("account timestamp setting reached other device", lambda: len(clocks(laptop)) >= 2)
        until("account timestamp setting visible on sender", lambda: len(clocks(alice)) >= 2)
        assert all(t.endswith(("am", "pm")) for t in clocks(alice)) and not any(t.endswith(("am", "pm")) for t in clocks(laptop))
        setting(alice, "Preferences", "Use 12 hour timestamps: on")
        until("account 24 hour override", lambda: (ts := clocks(alice)) and not any(t.endswith(("am", "pm")) for t in ts))
        setting(alice, "Preferences", "Use 12 hour timestamps on this device: off")
        until("device 12 hour override", lambda: any(t.endswith(("am", "pm")) for t in clocks(alice)))
        setting(alice, "Preferences", "Always show timestamps on this device: on")
        until("only Alice's first device hid earlier times", lambda: len(clocks(alice)) == 1 and len(clocks(laptop)) >= 2)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("IrcDraft", left=440)
        assert len(clocks(alice)) == 1
        alice.open_settings()
        alice.press_button("Preferences")
        for label in ("Always show timestamps: on", "Always show timestamps on this device: off",
                      "Use 12 hour timestamps: off", "Use 12 hour timestamps on this device: on"):
            alice.button_bounds(label)
        alice.press_button("Use account timestamp visibility")
        alice.press_button("Back to chat")
        until("reset visibility kept local 12 hour format", lambda:
              len(ts := clocks(alice)) >= 2 and all(t.endswith(("am", "pm")) for t in ts))
        assert (times := clocks(laptop)) and not any(t.endswith(("am", "pm")) for t in times)
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button("showTwelveHourTimestamps")
        until("device clock in explorer", lambda: "Value: true" in json.loads(alice.accessible_controls("--status")))
        alice.press_button("Edit Device")
        alice.click("JSON", dy=34)
        alice.xdo("key", "ctrl+a", "type", "null")
        alice.press_button("Save setting value")
        until("account clock in explorer", lambda: "Value: false" in json.loads(alice.accessible_controls("--status")))
        alice.press_button("Close")
        alice.see("IrcDraft", left=440)
        until("reset device clock inherited 24 hours", lambda: (ts := clocks(alice)) and not any(t.endswith(("am", "pm")) for t in ts))
        print("PASS: timestamp visibility and clock overrides survived restart on one device. Preferences showed the account choices separately. Resetting visibility kept the local clock, then explorer null restored the account format and the draft.", flush=True)
        setting(alice, "Preferences", "Restore default clock format")
        until("inherited deployment clock", lambda: any(t.endswith(("am", "pm")) for t in clocks(alice)))
        setting(alice, "Preferences", "Restore default timestamp visibility")
        until("reset left the last clock on both devices", lambda: len(clocks(alice)) == len(clocks(laptop)) == 1)
        session = alice.session()["session"]
        url = SERVER + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/account_data/im.vector.web.settings"
        headers = {"Authorization": "Bearer " + session["access_token"], "Content-Type": "application/json"}
        with urlopen(Request(url, headers=headers)) as response:
            values = json.load(response)
        assert "alwaysShowTimestamps" not in values and "showTwelveHourTimestamps" not in values
        values["layout"] = "irc"
        with urlopen(Request(url, method="PUT", headers=headers, data=json.dumps(values).encode())):
            pass
        until("unmodified device inherited account IRC", lambda: sender_column(laptop)[0] == laptop_column)
        check_spacing(normal)
        assert len(clocks(alice)) == 1
        alice.open_settings()
        alice.press_button("Appearance")
        alice.press_button("Use account layout")
        alice.press_button("Back to chat")
        until("reset device inherits account layout", lambda: sender_column(alice)[0] == initial)
        print("PASS: timeline clock format and visibility follow deployment and account settings; device layout overrides reset", flush=True)
        def width_explorer(dm=False):
            if dm:
                row = alice.see("DM", left=70, right=438)
                alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
                alice.press_button("Developer tools for Workshop DM")
            else:
                alice.press_button("Quick settings")
                alice.press_button("Developer tools")
            alice.press_button("Settings explorer")
            alice.press_button("ircDisplayNameWidth")
            alice.button_bounds("Edit Room on this device")
            assert "Edit Account" not in json.loads(alice.accessible_controls())
        def width(scope, value, device, room):
            alice.press_button("Edit " + scope)
            alice.click("JSON", dy=34)
            alice.xdo("key", "ctrl+a", "type", json.dumps(value))
            alice.press_button("Save setting value")
            if device is None:
                alice.see("600")
                alice.press_button("Cancel setting edit")
            else:
                until("global and room sender widths", lambda: {f"Value: {device}", f"Value in this room: {room}"}
                      <= set(json.loads(alice.accessible_controls("--status"))))
        width_explorer(dm=True)
        width("Device", 19, None, None)
        width("Device", 104, 104, 104)
        width("Room on this device", 136, 104, 136)
        alice.press_button("Close")
        alice.see("IrcDraft", left=440)
        assert abs(sender_column(alice)[0] - initial - 24) <= 1
        alice.click("DM", left=70, right=438)
        alice.button_bounds("Room info: Workshop DM")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        assert abs(sender_column(alice)[0] - other_column - 56) <= 1
        assert sender_column(laptop)[0] == laptop_column
        width_explorer()
        width("Room on this device", None, 104, 104)
        alice.press_button("Close")
        assert abs(sender_column(alice)[0] - other_column - 24) <= 1
        width_explorer()
        width("Device", None, 80, 80)
        alice.press_button("Close")
        assert abs(sender_column(alice)[0] - other_column) <= 1
        alice.click("Encrypted", left=70, right=438)
        alice.see("IrcDraft", left=440)
        print("PASS: the explorer rejected 19 px, set 104 px for this device and 136 px for an unopened DM. Both survived restart. Null restored 104 then 80 px. The other device and workshop draft stayed intact.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--fonts"]:
        from font_journey import check_fonts
        check_fonts(alice, Desktop("laptop", root, cleanup), until)
        sys.exit(0)
    if sys.argv[1:] == ["--themes"]:
        def quick_theme(current, choice):
            alice.press_button("Quick settings")
            alice.press_button("Theme: " + current)
            alice.press_button(choice)
        alice.send('/html <a href="https://matrix.org">Marjoram</a>')
        def link_ink(color):
            return alice.word_ink("Marjoram", color, 440, 800)
        until("dark accent on the message link", lambda: link_ink((102,219,194)))
        alice.type_message("QuickDraft", left=440)
        x, y, w, h = alice.button_bounds("Quick settings")
        gear = f"{w}x{h}+{x}+{y}"
        until("dark theme settings gear", lambda: alice.color_area((128,137,148), gear) > 80)
        quick_theme("Dark", "Light")
        until("quick settings repainted the rail", lambda: alice.corner() == "ffffff")
        until("light accent on the same link", lambda: link_ink((0,118,96)))
        alice.see("QuickDraft", left=440)
        x, y, w, h = alice.button_bounds("Quick settings")
        assert (w, h) == (32, 32)
        alice.xdo("mousemove", "--window", alice.window, 400, 400)
        until("light theme settings gear", lambda: alice.color_area((101,109,119), gear) > 80)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
        alice.press_button("All settings")
        alice.press_button("Appearance")
        alice.press_button("✓ Light")
        alice.press_button("Back to chat")
        alice.press_button("Expand spaces")
        alice.see("Settings", right=240)
        alice.press_button("Collapse spaces")
        print("PASS: the collapsed rail's 32 px Quick settings button opened by pointer. Its gear changed colour with the theme. Expanding the rail added the Settings label.", flush=True)
        def appearance():
            alice.open_settings()
            alice.click("Appearance")
        def scheme(value):
            alice.run("gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
                      "--object-path", "/org/freedesktop/portal/desktop", "--method", "test.chatrix.Appearance.SetScheme", str(value))
        def high_contrast():
            return alice.corner() == "f7f9fa" and alice.color_area((26, 28, 33)) > 150
        def restart():
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("Encrypted", left=440)
        appearance()
        alice.click("High")
        alice.click("chat")
        until("contrast palette in chat", high_contrast)
        quick_theme("Light", "Match system theme")
        until("system light theme on the spaces rail", lambda: alice.corner() == "ffffff")
        scheme(1)
        until("desktop switched to dark with the chat open", lambda: alice.corner() == "101317")
        restart()
        until("same dark scheme on restart", lambda: alice.corner() == "101317")
        appearance()
        alice.click("Match")
        alice.click("chat")
        until("remembered contrast theme", high_contrast)
        scheme(2)
        scheme(1)
        assert high_contrast()
        appearance()
        alice.click("Inherit")
        alice.click("chat")
        until("default light theme on the spaces rail", lambda: alice.corner() == "ffffff")
        session = alice.session()["session"]
        url = SERVER + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/account_data/im.vector.web.settings"
        def account_theme(value):
            headers = {"Authorization": "Bearer " + session["access_token"], "Content-Type": "application/json"}
            with urlopen(Request(url, method="PUT", headers=headers, data=json.dumps(value).encode())):
                pass
        account_theme({"theme": "dark", "unrelated": "keep"})
        until("account theme above deployment", lambda: alice.corner() == "101317")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        fern = {"name":"Fern", "is_dark":True, "colors":{
            "sidebar-color":"#21483b", "roomlist-background-color":"#193831",
            "timeline-background-color":"#122b22", "timeline-text-color":"#e8f5df", "accent-color":"#fcba80"}}
        (alice.config / "config.json").write_text(json.dumps({
            "default_theme": "light-high-contrast", "setting_defaults": {"theme":"light", "custom_themes":[fern]}}))
        alice.start()
        alice.see("Encrypted", left=440)
        until("account override restored", lambda: alice.corner() == "101317")
        account_theme({"unrelated": "keep"})
        until("deployment contrast theme after account reset", high_contrast)
        print("PASS: chat followed the live desktop color scheme, restored its high-contrast choice, and inherited the account, deployment and built-in themes after reset.", flush=True)
        quick_theme("Light", "Fern")
        def fern_colors():
            return (alice.corner() == "21483b" and alice.color_area((25,56,49), "360x680+70+36") > 120000
                    and alice.color_area((18,43,34), "338x560+450+70") > 70000)
        until("custom rail, room list and timeline colors", fern_colors)
        restart()
        until("saved Fern palette", fern_colors)
        until("configured link color after restart", lambda: link_ink((252,186,128)))
        print("PASS: the same Matrix HTML link used the dark, light and configured accent colors, including after restart.", flush=True)
        alice.see("QuickDraft", left=440)
        # The synced theme list replaces the deployment list. Fern is no
        # longer available, so the account's theme takes effect.
        plum = {"name":"Plum", "is_dark":True, "compound":{
            "--cpd-color-bg-canvas-default":"var(--cpd-color-plum)", "--cpd-color-plum":"#372142"}}
        account_theme({"theme":"custom-Plum", "custom_themes":[plum], "unrelated":"keep"})
        until("synced Compound palette replaced unavailable Fern", lambda: alice.corner() == "372142")
        appearance()
        alice.see("Plum")
        alice.click("Dark")
        alice.click("chat")
        until("explicit dark overrides synced palette", lambda: alice.corner() == "101317")
        appearance()
        alice.click("Inherit")
        alice.click("chat")
        until("reset restores synced Plum", lambda: alice.corner() == "372142")
        account_theme({"unrelated":"keep"})
        until("removed account palette reveals deployment default", high_contrast)
        print("PASS: selected a configured palette, measured rail, room list and timeline colors after restart, then inherited and reset a synced Compound palette.", flush=True)
        alice.enable_device_tools()
        alice.edit_setting("theme", "Account", "light", "light", invalid="custom-Plum")
        until("account light theme", lambda: alice.corner() == "ffffff")
        alice.edit_setting("theme", "Device", "custom-Fern", "custom-Fern")
        until("device palette overrides the account", fern_colors)
        alice.edit_device_only("use_system_theme", None, "true")
        until("system matching follows desktop dark", lambda: alice.corner() == "101317")
        restart()
        alice.edit_setting("theme", "Account", "dark", "custom-Fern")
        scheme(2)
        until("account edit kept desktop matching", lambda: alice.corner() == "ffffff")
        alice.edit_device_only("use_system_theme", False, "false")
        until("desktop matching kept the device's palette", fern_colors)
        alice.edit_setting("theme", "Device", None, "dark")
        until("reset revealed account dark", lambda: alice.corner() == "101317")
        alice.edit_setting("theme", "Account", None, "light-high-contrast")
        until("deployment theme after both resets", high_contrast)
        with urlopen(Request(url, headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})) as response:
            data = json.load(response)
        assert data["unrelated"] == "keep" and "theme" not in data
        alice.see("QuickDraft", left=440)
        print("PASS: explorer rejected removed Plum. The Fern device override survived system matching and restart. Clearing it revealed account Dark, then account reset restored deployment contrast and kept the draft.", flush=True)
        palettes = "custom_themes"
        plum["vendor"] = {"keep":True}
        alice.edit_setting(palettes, "Account", [plum], [plum], invalid=[plum, plum], error_word="unique")
        alice.edit_setting("theme", "Account", "custom-Plum", "custom-Plum")
        until("account palette applied to the rail", lambda: alice.corner() == "372142")
        local = {"name":"Plum", "colors":{"sidebar-color":"#433556"}}
        alice.edit_setting(palettes, "Device", [local], [local],
                           invalid=[{"name":"Plum", "colors":{"sidebar-color":1}}], error_word="strings")
        until("local version of Plum", lambda: alice.corner() == "433556")
        restart()
        until("local palette after restart", lambda: alice.corner() == "433556")
        with urlopen(Request(url, headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})) as response:
            data = json.load(response)
        assert data[palettes] == [plum] and data["unrelated"] == "keep"
        alice.edit_setting(palettes, "Device", [], [])
        until("empty device list hid Plum", high_contrast)
        alice.edit_setting(palettes, "Device", None, [plum])
        until("restored account palette without choosing it again", lambda: alice.corner() == "372142")
        alice.edit_setting(palettes, "Account", None, [fern])
        until("missing account palette fell back to deployment contrast", high_contrast)
        alice.edit_setting("theme", "Account", None, "light-high-contrast")
        quick_theme("Light", "Fern")
        until("restored deployment palette in Quick settings", fern_colors)
        alice.see("QuickDraft", left=440)
        print("PASS: the explorer rejected duplicate palettes and non-string colors. Local Plum survived restart without changing the account's Compound tokens or extra fields. An empty list hid Plum. Independent resets restored account Plum and deployment Fern.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--layout"]:
        from space_focus_journey import append, check_room_focus, personal_panels
        assert alice.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
        alice.xdo("mousemove", "--window", alice.window, 28, 24, "click", 1)
        alice.click("settings", left=30)
        alice.see("Appearance")
        alice.click("chat")
        alice.xdo("key", "ctrl+comma")
        alice.see("Sessions")
        alice.click("chat")
        print("PASS: account avatar menu and keyboard shortcut opened account settings", flush=True)
        alice.click("Close", left=800)
        alice.type_message("Ash")
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "nonexistentchat")
        until("empty room picker", lambda: "No matching rooms" in json.loads(alice.accessible_controls("--status")))
        alice.xdo("key", "Escape")
        until("switcher closed",
              lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
        alice.xdo("type", "en")
        alice.see("Ashen", left=440)
        alice.xdo("key", "BackSpace", "BackSpace", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "Outside")
        alice.button_bounds("Open Outside space")
        alice.xdo("key", "Return")
        # selection.json changes before the previous switcher leaves the window.
        until("Outside mounted and the first switcher closed", lambda:
              "Room info: Outside space" in (labels := json.loads(alice.accessible_controls()))
              and "Close room switcher" not in labels)
        assert alice.selected() != ROOM
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
        alice.xdo("type", "Encrypted")
        alice.button_bounds("Open Encrypted workshop")
        alice.xdo("key", "Return")
        alice.see("Ash", left=440)
        assert alice.selected() == ROOM
        print("PASS: Ctrl+K searched all joined rooms from the draft, Escape restored typing, and Enter switched away and back without sending.", flush=True)
        alice.xdo("key", "ctrl+period")
        alice.button_bounds("View member profile: bob", 800, 1120)
        alice.xdo("key", "ctrl+period")
        until("details closed", lambda: "Back to room info" not in json.loads(alice.accessible_controls()))
        alice.xdo("type", "Tree")
        alice.see("AshTree", left=440)
        alice.xdo("key", "Left", "Left", "Left", "Left", "ctrl+slash")
        alice.see("shortcuts")
        assert "New line: Shift+Enter" in json.loads(alice.accessible_controls("--text"))
        alice.xdo("key", "End")
        alice.see("Autocomplete")
        alice.xdo("key", "Escape")
        alice.button_bounds("Send message")
        alice.xdo("type", "en")
        alice.see("AshenTree", left=440)
        alice.xdo("key", "BackSpace", "BackSpace", "End")
        alice.see("AshTree", left=440)
        assert alice.selected() == ROOM
        print("PASS: Ctrl+. reopened People. Ctrl+/ opened Keyboard from the draft. End showed Autocomplete and Escape returned typing to the same caret.", flush=True)
        def sidebar_end(device=alice):
            bounds = device.accessible_controls("--splitter-bounds", "Resize rooms").strip()
            if bounds:
                x, _, width, _ = json.loads(bounds)
                return x + width
        until("default sidebar width", lambda: sidebar_end() == 440)
        alice.xdo("mousemove", "--window", alice.window, 437, 360, "mousedown", 1)
        alice.xdo("mousemove", "--window", alice.window, 332, 360)
        alice.xdo("mouseup", 1)
        until("drag narrowed sidebar", lambda: sidebar_end() == 335)
        alice.open_room_people()
        def members_x():
            return alice.button_bounds("Back to room info", 700, 1120)[0]
        assert 808 <= members_x() <= 820
        alice.open_member("bob")
        alice.button_bounds("Copy Matrix ID", 800, 1120)
        alice.xdo("mousemove", "--window", alice.window, 802, 360, "mousedown", 1,
                  "mousemove", "--window", alice.window, 650, 360, "mouseup", 1)
        # The details panel stops halfway across the room view (1120 - 335).
        until("profile left room for the composer", lambda: 680 <= alice.button_bounds("More message options")[0] < 700)
        alice.xdo("key", "Escape")
        until("profile closed", lambda: "Close profile" not in json.loads(alice.accessible_controls()))
        until("right panel stopped at half of room view", lambda: 735 <= members_x() <= 746)
        alice.click("Close", left=710)
        alice.open_room_people()
        until("right panel width retained on reopen", lambda: 735 <= members_x() <= 746)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        until("resized sidebar restored", lambda: sidebar_end() == 335)
        until("right panel width restored after restart", lambda: 735 <= members_x() <= 746)
        layout = alice.config / "layout.json"
        original_layout = layout.read_text()
        tree = json.loads(original_layout)
        room_view = next(n for n in tree["children"] if n["id"] == "room-view")
        room_view["children"] = [n for n in room_view["children"] if n["id"] != "members"]
        alice.open_member("bob")
        assert 680 <= alice.button_bounds("More message options")[0] < 700
        layout.write_text(json.dumps(tree))
        until("panel removed from the layout", lambda: "Back to room info" not in json.loads(alice.accessible_controls()))
        until("profile floats over the full conversation", lambda: alice.button_bounds("More message options")[0] > 1000)
        x, y, w, h = alice.button_bounds("Copy Matrix ID", 800, 1120)
        alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
        alice.button_bounds("Matrix ID copied")
        alice.press_button("Close profile")
        until("floating profile closed", lambda: "Close profile" not in json.loads(alice.accessible_controls()))
        alice.see("AshTree", left=335)
        layout.write_text(original_layout)
        until("restored layout reopens People", lambda: 735 <= members_x() <= 746)
        print("PASS: resizing Bob's profile resized People across restart. Removing the panel kept Copy Matrix ID working in a floating profile. Restoring it kept the width and draft.", flush=True)
        alice.xdo("mousemove", "--window", alice.window, 730, 360, "mousedown", 1,
                  "mousemove", "--window", alice.window, 860, 360, "mouseup", 1)
        until("right panel minimum width", lambda: 808 <= members_x() <= 820)
        alice.click("Close", left=800)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("AshTree", left=335)
        assert "Back to room info" not in json.loads(alice.accessible_controls())
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        laptop.button_bounds("View member profile: bob", 800, 1120)
        assert "Back to room info" not in json.loads(alice.accessible_controls())
        alice.xdo("key", "ctrl+period")
        alice.button_bounds("View member profile: bob", 800, 1120)
        alice.click("Close", left=800)
        laptop.button_bounds("View member profile: bob", 800, 1120)
        print("PASS: a closed panel stayed closed after restart. Ctrl+. reopened People. Closing it on this device left the same account's other window open.", flush=True)
        from widget_journey import check_chat_width
        check_chat_width(alice, laptop, SERVER, until)
        alice.xdo("mousemove", "--window", alice.window, 332, 360, "click", "--repeat", 2, 1)
        until("double click collapsed sidebar", lambda: sidebar_end() == 82)
        alice.xdo("mousemove", "--window", alice.window, 76, 360, "click", 1)
        until("single click restored saved width", lambda: sidebar_end() == 335)
        def focus_divider():
            until("focusable room divider", lambda: alice.accessible_controls(
                "--focus-splitter", "Resize rooms").strip() == "focused")
            until("room divider focused", lambda: "Resize rooms" in json.loads(alice.accessible_controls("--focused")))
        def resize_key(key, end):
            alice.xdo("key", key)
            until(f"{key} moved the room divider to {end}", lambda: sidebar_end() == end)
            assert "Resize rooms" in json.loads(alice.accessible_controls("--focused"))
        focus_divider()
        resize_key("Left", 282)
        resize_key("Return", 82)
        resize_key("Return", 282)
        resize_key("Right", 335)
        resize_key("Home", 82)
        resize_key("Right", 268)
        resize_key("Left", 82)
        resize_key("End", 440)
        print("PASS: the focused divider moved by 5% of the space beside the rail. Enter restored its width. Home, End and the arrows reached collapse and both layout limits.", flush=True)
        alice.xdo("mousemove", "--window", alice.window, 437, 360, "mousedown", 1,
                  "mousemove", "--window", alice.window, 332, 360, "mouseup", 1)
        until("restored the original width", lambda: sidebar_end() == 335)
        selection = alice.data / alice.session()["store"] / "selection.json"
        def room_choice():
            return json.loads(selection.read_text())["widths"]["rooms"]
        wide = room_choice()
        assert wide["width"] == 267
        alice.type_message("")
        alice.xdo("windowsize", "--sync", alice.window, 640, 740)
        until("narrow window automatically collapsed sidebar", lambda: sidebar_end() == 82)
        alice.check_focused_text("AshTree")
        alice.xdo("key", "End", "F6")
        until("Home focused before Ctrl+2", lambda: "Home" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "ctrl+2")
        until("Lab opened with the wide share", lambda: sidebar_end() == 274)
        assert alice.button_bounds("Encrypted workshop", 68, 274)[2] == 205
        append(alice, "AshTree", "s")
        alice.xdo("key", "ctrl+1")
        alice.button_bounds("Outside space", 68, 274)
        append(alice, "AshTree", "Top")
        focus_divider()
        resize_key("Home", 82)
        resize_key("Return", 274)
        resize_key("Right", 303)
        resize_key("Return", 82)
        alice.click("Lab", right=70)
        until("Lab reopened at the temporary width", lambda: sidebar_end() == 303)
        assert alice.selected() == ROOM and room_choice() == wide
        append(alice, "AshTree", "Leaf")
        focus_divider()
        resize_key("Home", 82)
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        until("temporary collapse ended", lambda: sidebar_end() == 335)
        assert room_choice() == wide and sidebar_end(laptop) == 440
        assert "Resize rooms" in json.loads(alice.accessible_controls("--focused"))
        # Return from the divider by activating the already open chat.
        x, y, w, h = alice.button_bounds("Encrypted workshop", 68, 335)
        alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
        # There's no new header to signal completion of the room selection.
        alice.check_focused_text("AshTree")
        alice.xdo("key", "End")
        append(alice, "AshTree", "Bark")
        print("PASS: Ctrl+2 and Ctrl+1 kept typing in AshTree. Lab opened at 303 and accepted Leaf. "
              "The divider kept focus at 1120; reselecting the workshop accepted Bark.", flush=True)
        # Set 40% in a smaller wide window. Recomputing from 333 px on
        # restart at 1120 would give 32% and hit the narrow minimum.
        alice.xdo("windowsize", "--sync", alice.window, 900, 740)
        until("900 px room", lambda: 800 < alice.button_bounds("More message options")[0] < 900)
        alice.xdo("mousemove", "--window", alice.window, 332, 360, "mousedown", 1,
                  "mousemove", "--window", alice.window, 398, 360)
        until("333 px while dragging", lambda: sidebar_end() == 401)
        alice.xdo("mouseup", 1)
        print("Room divider at 900 px:", sidebar_end(), room_choice(), flush=True)
        until("40% grip", lambda: sidebar_end() == 401 and room_choice().get("reopen_percent") == 40)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        until("wide pixels after restart", lambda: sidebar_end() == 401)
        alice.xdo("windowsize", "--sync", alice.window, 640, 740)
        until("collapsed after restart", lambda: sidebar_end() == 82)
        alice.xdo("mousemove", "--window", alice.window, 76, 360, "click", 1)
        until("40% after restart", lambda: sidebar_end() == 297)
        focus_divider()
        resize_key("Home", 82)
        alice.xdo("windowsize", "--sync", alice.window, 768, 740)
        alice.xdo("mousemove", "--window", alice.window, 76, 360, "click", 1)
        until("40% after resizing while narrow", lambda: sidebar_end() == 348)
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        until("wide pixels after grip", lambda: sidebar_end() == 401)
        alice.xdo("mousemove", "--window", alice.window, 398, 360, "mousedown", 1,
                  "mousemove", "--window", alice.window, 332, 360, "mouseup", 1)
        until("original width and grip", lambda: sidebar_end() == 335 and room_choice() == wide)
        alice.xdo("windowsize", "--sync", alice.window, 640, 740)
        until("collapsed for a second visit", lambda: sidebar_end() == 82)
        alice.all_rooms()
        until("space selection used the wide share", lambda: sidebar_end() == 274)
        x, y, w, h = alice.button_bounds("Outside space", 68, 274)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
        until("room selected and narrow list collapsed", lambda: alice.selected() != ROOM and sidebar_end() == 82)
        alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-narrow.png"))
        alice.xdo("windowsize", alice.window, 1120, 740)
        until("wide window kept the last manual width", lambda: sidebar_end() == 335)
        print("PASS: dragged, restored, collapsed and reopened the sidebar; selected a room in a narrow window", flush=True)
        outside = alice.selected()
        alice.see("Newest", left=335)
        alice.click("Load", left=335)
        alice.type_message("Bookmark")
        alice.xdo("mousemove", "--window", alice.window, 610, 380, "click", "--repeat", 6, 4)
        def anchors():
            return {w["text"]: int(w["top"]) for w in alice.words()
                    if int(w["left"]) > 335 and re.fullmatch(r"Archive\d{2}", w["text"])}
        positions = until("archive messages above the live tail", lambda: anchors() if not any(
            w["text"] == "Newest" and int(w["left"]) > 335 for w in alice.words()) else None)
        anchor = min(positions, key=lambda name: abs(positions[name] - 380))
        def same_position():
            return abs(anchors().get(anchor, -1000) - positions[anchor]) <= 2
        alice.click("Outside", left=335)
        alice.see("Pinned", left=730)
        until("opening details kept the visible message", same_position)
        alice.click("Close", left=730)
        until("closing details kept the visible message", same_position)
        alice.xdo("type", "Here")
        alice.see("BookmarkHere", left=335)
        assert alice.selected() == outside
        print("PASS: opening room info from the header and closing it kept the same archive message at the same height and restored typing to the draft.", flush=True)
        check_room_focus(alice, until, sidebar_end, 335, 274)
        assert room_choice() == wide and sidebar_end(laptop) == 440
        alice.enable_device_tools()
        width_key, collapse_key = "RoomList.panelSize", "RoomList.isPanelCollapsed"
        alice.edit_device_only(collapse_key, True, "true")
        until("collapsed by the explorer", lambda: sidebar_end() == 82)
        alice.edit_device_only(width_key, 314, 314, invalid=199, error_word="integer")
        assert sidebar_end() == 82 and sidebar_end(laptop) == 440
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        until("collapsed after restart", lambda: sidebar_end() == 82)
        alice.edit_device_only(collapse_key, None, "false")
        until("new width restored after expansion", lambda: sidebar_end() == 382)
        alice.see("BookmarkHere", left=382)
        alice.edit_device_only(width_key, None, 372)
        until("default room list width", lambda: sidebar_end() == 440)
        widths = json.loads(selection.read_text())["widths"]
        assert "rooms" not in widths and "members" in widths
        print("PASS: the explorer rejected 199 px and saved 314 px while collapsed. Restart kept the list closed. Resetting collapse revealed 314 px and resetting width restored 372 px. The other device and draft stayed intact.", flush=True)
        alice.xdo("mousemove", "--window", alice.window, 437, 360, "click", "--repeat", 2, 1)
        until("collapsed at inherited width", lambda: sidebar_end() == 82)
        alice.xdo("mousemove", "--window", alice.window, 76, 360, "click", 1)
        until("reopened at inherited width", lambda: sidebar_end() == 440)
        assert json.loads(selection.read_text())["widths"]["rooms"] == {"collapsed":False}
        alice.xdo("windowsize", "--sync", alice.window, 640, 740)
        until("collapsed at narrow inherited width", lambda: sidebar_end() == 82)
        alice.click("Lab", right=70)
        until("Lab opened at inherited width", lambda: sidebar_end() == 440)
        focus_divider()
        resize_key("Return", 82)
        resize_key("Return", 440)
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        alice.all_rooms()
        assert alice.selected() == outside and room_choice() == {"collapsed":False}
        custom = json.loads(original_layout)
        rooms = next(n for n in custom["children"] if n["id"] == "rooms")
        rooms["size"]["px"] = 310
        rooms["resize"] = {"min":240, "max":340}
        layout.write_text(json.dumps(custom))
        until("personal room list width", lambda: sidebar_end() == 378)
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button(width_key)
        alice.press_button("Edit Device")
        alice.click("JSON", dy=34)
        alice.xdo("key", "ctrl+a", "type", "275")
        backup = selection.with_suffix(".backup")
        selection.rename(backup)
        selection.mkdir()
        try:
            alice.press_button("Save setting value")
            alice.see("panel")
            alice.button_bounds("Cancel setting edit")
        finally:
            selection.rmdir()
            backup.rename(selection)
        alice.press_button("Cancel setting edit")
        until("failed save kept inherited width", lambda: "Value: 310" in json.loads(alice.accessible_controls("--status")))
        alice.press_button("Close")
        assert sidebar_end() == 378
        print("PASS: when the device store rejected the save, the editor stayed open and cancelling kept the inherited 310 px width.", flush=True)
        alice.edit_device_only(width_key, 285, 285, invalid=350, error_word="integer")
        until("device width within custom limits", lambda: sidebar_end() == 353)
        focus_divider()
        resize_key("Home", 82)
        wide = room_choice()
        assert wide == {"width":285, "collapsed":True}
        alice.xdo("windowsize", "--sync", alice.window, 640, 740)
        alice.xdo("mousemove", "--window", alice.window, 76, 360, "click", 1)
        until("personal narrow minimum", lambda: sidebar_end() == 314)
        focus_divider()
        resize_key("End", 408)
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        until("saved wide collapse restored", lambda: sidebar_end() == 82)
        assert room_choice() == wide and sidebar_end(laptop) == 440
        personal_panels(alice, layout)
        alice.button_bounds("Personal Send message")
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        check_room_focus(alice, until, sidebar_end, 82, 314, personal=True)
        assert room_choice() == wide and sidebar_end(laptop) == 440
        layout.write_text(json.dumps(custom))
        alice.button_bounds("Send message")
        focus_divider()
        resize_key("Return", 353)
        print("PASS: narrow resize respected the personal limits and preserved the wide collapse, 285 px width and second device.", flush=True)
        alice.edit_device_only(width_key, None, 310)
        until("personal default restored", lambda: sidebar_end() == 378)
        del rooms["resize"]
        layout.write_text(json.dumps(custom))
        until("fixed room list", lambda: sidebar_end() is None)
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        for key in [width_key, collapse_key]:
            alice.press_button(key)
            alice.button_bounds("Back to settings list")
            assert "Edit Device" not in json.loads(alice.accessible_controls())
            alice.press_button("Back to settings list")
        alice.press_button("Close")
        layout.write_text(original_layout)
        until("shipped width restored", lambda: sidebar_end() == 440)
        alice.see("BookmarkHere", left=440)
        print("PASS: the explorer followed the personal layout's 240 to 340 px limits and reset to 310 px. Removing the divider locked both editors. Restoring the layout brought back the original width.", flush=True)
        global_panel = "RightPanel.phasesGlobal"
        local_panel = "RightPanel.phases"
        room_scope = "Room on this device"
        def panel(*names, opened=True):
            return {"isOpen":opened, "history":[{"phase":name, "state":{}} for name in names]}
        def set_local(value, invalid=None, word=None):
            alice.edit_setting(local_panel, room_scope, value, "null", (room_scope,), invalid, word,
                               expected_room=value if value is not None else "null")
        global_files = panel("FilePanel")
        people = panel("RoomSummary", "MemberList")
        alice.edit_device_only(global_panel, global_files, global_files, {"isOpen":1, "history":[]}, "boolean")
        assert not {"Info", "Back to room info"}.intersection(json.loads(alice.accessible_controls()))
        set_local(people, panel("ThreadView"), "requires")
        alice.button_bounds("Back to room info", 780, 1120)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.button_bounds("Back to room info", 780, 1120)
        saved = json.loads(selection.read_text())
        assert saved["global_panel"] == global_files
        assert saved["room_panels"][outside]["page"] == "people"
        assert not saved["room_panels"][ROOM]["open"]
        assert "global_panel" not in json.loads((laptop.data / laptop.session()["store"] / "selection.json").read_text())
        alice.edit_device_only(global_panel, None, "null")
        alice.button_bounds("Back to room info", 780, 1120)
        assert "global_panel" not in json.loads(selection.read_text())
        print("PASS: the device history did not open Files. A missing thread root was rejected. The room's People card survived restart and global reset without changing the workshop or laptop.", flush=True)
        set_local(panel("FilePanel", opened=False), panel("Timeline"), "maximise")
        alice.see("BookmarkHere", left=440)
        assert not json.loads(selection.read_text())["room_panels"][outside]["open"]
        alice.xdo("key", "ctrl+period")
        alice.see("Files", left=780)
        set_local(panel("RoomSummary", "PinnedMessages"))
        alice.see("Beginning", left=780)
        set_local(None)
        assert outside not in json.loads(selection.read_text())["room_panels"]
        alice.see("BookmarkHere", left=440)
        assert not {"Info", "Back to room info"}.intersection(json.loads(alice.accessible_controls()))
        print("PASS: Ctrl+. reopened the saved Files card. Editing the room history opened the older pin. Null cleared only this room's panel and kept the draft.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--keyboard"]:
        from session_record_journey import account_data
        from sidebar_journey import ALL, DEVICE, OUTSIDE, VIDEO, check_sidebar, checkbox

        alice.click("Close", left=800)
        alice.all_rooms()
        output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
        alice.press_button("Quick settings")
        alice.press_button("All settings")
        settings_tabs = ["Account", "Sessions", "Appearance", "Notifications", "Preferences", "Keyboard",
                         "Sidebar", "Security & Privacy", "Encryption", "Labs", "Help & About"]
        def check_tabs(selected, width):
            size = 220 if width == 1120 else 40
            until(f"{selected} tab at {width}", lambda: alice.button_bounds(selected)[2] == size)
            tabs = json.loads(alice.accessible_controls("--tabs"))
            assert [name for name, *_ in tabs] == settings_tabs, tabs
            assert [name for name, active, *_ in tabs if active] == [selected], tabs
            x, y = tabs[0][2:4]
            assert all(tab[2:] == [x, y + 40*i, size, 40] for i, tab in enumerate(tabs)), tabs
            assert 0 <= x < x + size <= width and 0 <= y < y + 40*len(tabs) <= 740, tabs
        def click_tab(name, width):
            x, y, w, h = alice.button_bounds(name)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            check_tabs(name, width)
        check_tabs("Account", 1120)
        until("Account tab focused", lambda: "Account" in json.loads(alice.accessible_controls("--focused")))
        alice.run("import", "-window", alice.window, str(output / "chatrix-account-tabs-1120.png"))
        alice.press_button("Keyboard")
        until("Back to settings focused", lambda: "Back to settings" in json.loads(alice.accessible_controls("--focused")))
        alice.see("shortcuts")
        labels = json.loads(alice.accessible_controls("--text"))
        groups = ["Message composer", "Room", "Room list", "Accessibility", "Navigation", "Autocomplete"]
        rows = [s for s in labels if ": " in s]
        assert {"Search this room (disabled): Ctrl+F", "Cancel reply or edit: Esc",
                "Next message in composer history: Ctrl+Alt+↓", "Previous message in composer history: Ctrl+Alt+↑",
                "Back in history: Alt+←", "Forward in history: Alt+→",
                "Close dialog or context menu: Esc", "Activate focused button: Enter",
                "Save image in viewer: Ctrl+S", "Accept suggestion: Enter", "Force completion: Tab"} <= set(rows), rows
        extra = {"First item: Home", "Last item: End", "Open settings: Ctrl+,"}
        assert extra <= set(rows)
        # Compare the actual keycaps in category order with the pinned Linux desktop.
        starts = [labels.index(name) for name in groups] + [len(labels)]
        reference = json.loads((output / "element-shortcuts.json").read_text())
        for i, group in enumerate(reference):
            keys = [s.rsplit(": ", 1)[1].lower().replace("1–9", "[number]")
                    for s in labels[starts[i]:starts[i+1]] if s in rows and s not in extra]
            assert keys == [key.lower() for key in group], (groups[i], keys, group)
        alice.run("import", "-window", alice.window, str(output / "chatrix-keyboard.png"))
        bold_y = int(alice.see("Bold")["top"])
        alice.xdo("key", "Down")
        until("Down scrolled one row", lambda: int(alice.see("Bold")["top"]) == bold_y - 40)
        alice.xdo("key", "Up")
        until("Up restored the first row", lambda: int(alice.see("Bold")["top"]) == bold_y)
        alice.xdo("key", "Page_Down")
        alice.see("Attach")
        alice.xdo("key", "Page_Up")
        alice.see("Bold")
        alice.xdo("key", "End")
        alice.see("Autocomplete")
        alice.see("Force")
        alice.run("import", "-window", alice.window, str(output / "chatrix-shortcuts-end.png"))
        alice.xdo("key", "Home")
        alice.see("Bold")
        alice.xdo("key", "Tab")
        until("Back to chat focused", lambda: "Back to chat" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Return")
        alice.button_bounds("Send message")
        print("PASS: Page Down and Page Up moved between Room and Composer. End revealed Autocomplete, Home returned to Bold and Tab then Enter closed the page.", flush=True)
        print("PASS: all 53 key combinations matched Element in order. Chatrix also lists Home, End and Ctrl+comma.", flush=True)
        def focus_key(key, name):
            alice.xdo("key", key)
            try:
                until("keyboard focus on " + name,
                      lambda: name in json.loads(alice.accessible_controls("--focused")), timeout=6)
            except AssertionError as error:
                raise AssertionError(f"{error}; focused: {alice.accessible_controls('--focused')}") from error
        focus_key("ctrl+slash", "Back to settings")
        focus_key("shift+Tab", "Keyboard")
        for width in (1120, 640):
            if width == 640:
                alice.xdo("windowsize", "--sync", alice.window, width, 740)
            check_tabs("Keyboard", width)
            for key, name in [("Home", "Account"), ("Up", "Help & About"), ("Down", "Account"), ("End", "Help & About")]:
                focus_key(key, name)
            check_tabs("Keyboard", width)
            alice.run("import", "-window", alice.window, str(output / f"chatrix-settings-tabs-{width}.png"))
        focus_key("Return", "Back to settings")
        alice.button_bounds("Copy versions")
        focus_key("Return", "Back to chat")
        check_tabs("Account", 640)
        alice.run("import", "-window", alice.window, str(output / "chatrix-account-tabs-640.png"))
        focus_key("shift+Tab", "Account")
        for name in settings_tabs[1:6]:
            focus_key("Down", name)
        check_tabs("Account", 640)
        focus_key("space", "Back to settings")
        check_tabs("Keyboard", 640)
        focus_key("shift+Tab", "Keyboard")
        focus_key("Home", "Account")
        alice.xdo("key", "space")
        alice.button_bounds("Find my other devices")
        check_tabs("Account", 640)
        focus_key("Down", "Sessions")
        focus_key("Return", "Back to settings")
        alice.button_bounds("Device details for Chatrix")
        check_tabs("Sessions", 640)
        alice.run("import", "-window", alice.window, str(output / "chatrix-sessions-tabs-640.png"))
        focus_key("shift+Tab", "Sessions")
        for name in settings_tabs[2:6]:
            focus_key("Down", name)
        check_tabs("Sessions", 640)
        focus_key("space", "Back to settings")
        check_tabs("Keyboard", 640)
        click_tab("Sessions", 640)
        alice.button_bounds("Refresh sessions")
        click_tab("Account", 640)
        alice.button_bounds("Find my other devices")
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        check_tabs("Account", 1120)
        alice.press_button("My profile")
        alice.button_bounds("Copy username")
        alice.press_button("Back to settings")
        check_tabs("Account", 1120)
        alice.press_button("Preferences")
        alice.press_button("Device timeline overrides")
        alice.press_button("Back to Preferences")
        alice.press_button("Back to settings")
        click_tab("Sessions", 1120)
        until("current session loaded", lambda: alice.accessible_controls("--heading-bounds", "Current session").strip())
        until("session list ready", lambda: "Working…" not in json.loads(alice.accessible_controls("--status")))
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            alice.press_button("Refresh sessions")
            until("pending refresh", lambda: "Working…" in json.loads(alice.accessible_controls("--status")))
            check_tabs("Sessions", 1120)
            click_tab("Keyboard", 1120)
            click_tab("Account", 1120)
            for name in ("Sessions", "Find my other devices", "Sign out", "My profile"):
                assert alice.accessible_controls("--can-press", name).strip() == "false", name
            click_tab("Preferences", 1120)
            assert alice.accessible_controls("--can-press", "Save autocomplete delay").strip() == "false"
            assert alice.accessible_controls("--can-press", "Back to settings").strip() == "true"
            click_tab("Appearance", 1120)
            assert alice.accessible_controls("--can-press", "Light").strip() == "false"
            click_tab("Sidebar", 1120)
            checkbox(alice, until, ALL, False, enabled=False)
            click_tab("Keyboard", 1120)
            alice.button_bounds("Back to settings")
            assert alice.accessible_controls("--can-press", "Sessions").strip() == "false"
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        until("Sessions available again", lambda: alice.accessible_controls("--can-press", "Sessions").strip() == "true")
        check_tabs("Keyboard", 1120)
        assert "Refresh sessions" not in json.loads(alice.accessible_controls())
        click_tab("Sessions", 1120)
        alice.button_bounds("Device details for Chatrix")
        alice.press_button("Back to settings")
        check_tabs("Account", 1120)
        alice.press_button("Back to chat")
        alice.button_bounds("Send message")
        print("PASS: Account, Keyboard and Sessions exposed 11 tabs at 220 × 40 and 40 × 40. Arrows wrapped, Home and End moved focus only. Enter, Space and clicks switched pages.", flush=True)
        print("PASS: My profile and Device timeline overrides opened. Switching from Sessions to Keyboard during refresh kept Keyboard open after Synapse replied. Back to settings returned to Account.", flush=True)
        device_file = alice.data / alice.session()["store"] / "appearance.json"
        def web_settings():
            return account_data(SERVER, alice.session()["session"], "im.vector.web.settings")
        original = web_settings()
        home, groups = "Spaces.allRoomsInHome", "Spaces.enabledMetaSpaces"
        for width, theme, color in [(1120, "Light", "ffffff"), (640, "Dark", "101317")]:
            alice.xdo("windowsize", "--sync", alice.window, width, 740)
            focus_key("ctrl+comma", "Account")
            focus_key("Down", "Sessions")
            focus_key("Down", "Appearance")
            check_tabs("Account", width)
            focus_key("Return", "Back to settings")
            check_tabs("Appearance", width)
            x, y, w, h = alice.button_bounds("Match system theme: off")
            assert w == (638 if width == 1120 else 466) and x + w <= width, (x, y, w, h)
            focus_key("Tab", "Back to chat")
            focus_key("Tab", "Match system theme: off")
            if theme == "Dark":
                focus_key("Tab", "✓ Light")
            focus_key("Tab", theme)
            focus_key("Return", "✓ " + theme)
            until("settings repainted in " + theme, lambda: alice.corner() == color)
            assert json.loads(device_file.read_text())["preferredTheme"] == theme.lower()
            alice.run("import", "-window", alice.window, str(output / f"chatrix-appearance-tabs-{width}.png"))
            alice.press_button("Text size: 16 px")
            alice.button_bounds("16 (default)")
            alice.xdo("mousemove", "--window", alice.window, x + 20, 480, "click", "--repeat", 12, 5)
            bottom = alice.button_bounds("Reset device appearance")
            assert bottom[0] == x and bottom[1] + bottom[3] <= 708, bottom
            assert alice.button_bounds("Match system theme: off")[1] < y
            check_tabs("Appearance", width)
            alice.focus_button("Appearance")
            for name in settings_tabs[3:7]:
                focus_key("Down", name)
            check_tabs("Appearance", width)
            alice.button_bounds("16 (default)")
            focus_key("space", "Back to settings")
            check_tabs("Sidebar", width)
            focus_key("shift+Tab", "Sidebar")
            focus_key("Tab", "Back to settings")
            enable = width == 1120
            checkbox(alice, until, "Home", True, enabled=False)
            checkbox(alice, until, ALL, False)
            checkbox(alice, until, OUTSIDE, not enable)
            checkbox(alice, until, DEVICE, not enable)
            assert not alice.accessible_controls("--checked", VIDEO).strip()
            alice.xdo("mousemove", "--window", alice.window, 1, 1)
            alice.run("import", "-window", alice.window, str(output / f"chatrix-sidebar-before-{width}.png"))
            check_sidebar(alice, output, width)
            focus_key("Tab", "Back to chat")
            focus_key("Tab", ALL)
            focus_key("Tab", OUTSIDE)
            if enable:
                subprocess.run(["docker", "pause", container], check=True)
                try:
                    alice.xdo("key", "space")
                    until("pending Sidebar save", lambda: alice.accessible_controls("--can-press", "Appearance").strip() == "false")
                    for name in ("Back to settings", "Back to chat"):
                        assert alice.accessible_controls("--can-press", name).strip() == "false"
                    for name in (ALL, OUTSIDE, DEVICE):
                        checkbox(alice, until, name, False, enabled=False)
                    alice.xdo("key", "space")
                    check_tabs("Sidebar", width)
                finally:
                    subprocess.run(["docker", "unpause", container], check=True)
            else:
                ox, oy, _, oh = alice.checkbox_bounds(OUTSIDE)
                alice.xdo("mousemove", "--window", alice.window, ox + 60, oy + oh // 2, "click", 1)
            checkbox(alice, until, OUTSIDE, enable)
            if enable:
                focus_key("Tab", DEVICE)
                alice.xdo("key", "space")
                alice.button_bounds("Use account rooms in Home")
            else:
                alice.press_button("Use account rooms in Home")
            checkbox(alice, until, DEVICE, enable)
            assert alice.checkbox_bounds(DEVICE)[::2] == [x, w]
            checkbox(alice, until, ALL, False)
            saved = web_settings()
            assert saved[groups]["orphans-space"] is enable and saved[groups]["home-space"]
            assert saved.get(home) == original.get(home) and saved.get("theme") == original.get("theme")
            local = json.loads(device_file.read_text())
            assert groups not in local and local.get(home) is (True if enable else None)
            alice.run("import", "-window", alice.window, str(output / f"chatrix-sidebar-tabs-{width}.png"))
            click_tab("Appearance", width)
            assert alice.button_bounds("Match system theme: off") == [x, y, w, h]
            assert "16 (default)" not in json.loads(alice.accessible_controls())
            alice.button_bounds("✓ " + theme)
            focus_key("shift+Tab", "Appearance")
            click_tab("Sidebar", width)
            checkbox(alice, until, DEVICE, enable)
            focus_key("Return", "Account")
            check_tabs("Account", width)
            alice.press_button("Back to chat")
            alice.button_bounds("Send message")
            print(f"PASS: at {width} px, Enter opened Appearance, Space switched to Sidebar and clicks reopened both. The {w} px panel scrolled independently. {theme} and Home stayed local, Other synced.", flush=True)
        from preferences_tabs_journey import chatrix as preferences_tabs
        preferences_tabs(alice, output, until, check_tabs, click_tab, focus_key, web_settings)
        alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
        alice.type_message("Ced")
        def room_landmarks():
            focus_key("F6", "Home")
            focus_key("F6", "Jump to room")
            focus_key("F6", "Encrypted workshop")
            alice.xdo("key", "F6")
            alice.xdo("type", "ar")
            alice.see("Cedar", left=440)
            focus_key("shift+F6", "Encrypted workshop")
            focus_key("shift+F6", "Jump to room")
            focus_key("shift+F6", "Home")
            alice.xdo("key", "shift+F6", "BackSpace", "BackSpace")
            alice.see("Ced", left=440)
        room_landmarks()
        def header_x():
            return json.loads(alice.accessible_controls("--bounds", "Open room settings"))[0]
        collapsed_x = header_x()
        alice.xdo("key", "ctrl+shift+d")
        until("expanding spaces moved the room header", lambda: header_x() > collapsed_x + 80)
        alice.xdo("key", "ctrl+shift+d")
        until("collapsing spaces restored the room header", lambda: header_x() == collapsed_x)
        alice.xdo("key", "ctrl+grave")
        alice.see("profile", buttons=True)
        alice.xdo("key", "ctrl+grave")
        until("closed the account menu", lambda: not any(w["text"].casefold() == "profile" for w in alice.words(True)))
        alice.xdo("type", "ar")
        alice.see("Cedar", left=440)
        def jump(name):
            alice.xdo("key", "ctrl+k")
            until("room switcher open", lambda: "Close room switcher" in json.loads(alice.accessible_controls()))
            alice.xdo("type", name)
            alice.xdo("key", "Return")
        def visit_contact():
            jump("Workshop DM")
            alice.button_bounds("Room info: Workshop DM")
            until("switcher dismissed", lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
            alice.xdo("type", "/whois @bob:chatrix.test ")
            alice.xdo("key", "Return")
            alice.button_bounds("Share profile")
            alice.button_bounds("Copy Matrix ID", 800, 1120)
            alice.press_button("Copy Matrix ID")
            alice.button_bounds("Matrix ID copied")
            assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == "@bob:chatrix.test"
            alice.xdo("key", "Escape")
            until("contact profile closed", lambda: "Share profile" not in json.loads(alice.accessible_controls()))
            alice.xdo("type", "FernDraft")
            alice.see("FernDraft", left=440)
            assert not any("whois" in w["text"] for w in alice.words() if int(w["left"]) > 440)
            alice.xdo("key", "ctrl+a", "BackSpace")
            jump("Encrypted")
            alice.see("Cedar", left=440)
        visit_contact()
        jump("Workshop DM")
        until("DM reopened before entering its draft", lambda: alice.selected() != ROOM)
        alice.type_message("Maple", left=440)
        alice.see("Maple", left=440)
        dm = alice.selected()
        selection_file = alice.data / alice.session()["store"] / "selection.json"
        def place():
            saved = json.loads(selection_file.read_text())
            return (saved["room"], saved["space"], saved["home"])
        dm_in_all = place()
        alice.press_button("Lab")
        until("Lab selected above DM", lambda: place()[1] != dm_in_all[1])
        dm_in_lab = place()
        alice.xdo("key", "alt+Left")
        until("back from Lab", lambda: place() == dm_in_all)
        alice.xdo("key", "alt+Left")
        alice.see("Cedar", left=440)
        alice.xdo("key", "alt+Right")
        alice.see("Maple", left=440)
        assert place() == dm_in_all
        alice.xdo("key", "alt+Right")
        until("forward to Lab", lambda: place() == dm_in_lab)
        alice.xdo("key", "alt+Left")
        until("back in All before branching", lambda: place() == dm_in_all)
        alice.xdo("key", "ctrl+alt+h")
        until("new branch opened Home", lambda: place()[2])
        alice.xdo("key", "alt+Right", "alt+Left")
        alice.see("Maple", left=440)
        assert alice.selected() == dm and place() == dm_in_all
        alice.type_message("", left=440)
        alice.xdo("key", "ctrl+a", "BackSpace")
        alice.xdo("key", "alt+Right")
        until("Home retained as forward destination", lambda: place()[2])
        alice.see("Welcome", left=440)
        jump("Encrypted")
        alice.see("Cedar", left=440)
        print("PASS: Alt+Left and Alt+Right restored the room, space and both drafts. Opening Home after going back replaced the old forward branch.", flush=True)
        alice.all_rooms()
        def visit_neighbours():
            # Start both lists without a retained position for the open room.
            alice.press_button("Filter by People")
            until("People hid the open room", lambda: "Encrypted workshop" not in json.loads(alice.accessible_controls()))
            alice.press_button("Filter by Rooms")
            until("Rooms filter applied", lambda: alice.accessible_controls("--pressed", "Filter by Rooms").strip() == "true")
            labels = {"Encrypted": "Encrypted workshop", "Outside": "Outside space",
                      "Meadow": "Meadow", "Invitation": "Invitation to Workshop invitation"}
            positions = {name: alice.button_bounds(label, 68, 440)[1] for name, label in labels.items()}
            assert len(set(positions.values())) == len(labels), positions
            displayed = sorted(labels, key=positions.get)
            print(f"Chatrix keyboard room order: {displayed}", flush=True)
            index = displayed.index("Encrypted")
            alice.type_message("")
            focus_key("shift+F6", "Encrypted workshop")
            alice.button_bounds("More Options: Encrypted workshop")
            focus_key("Tab", "More Options: Encrypted workshop")
            focus_key("Tab", "Notification options: Encrypted workshop")
            focus_key("shift+Tab", "More Options: Encrypted workshop")
            focus_key("shift+Tab", "Encrypted workshop")
            print("PASS: Tab and Shift+Tab reached both room actions and returned to the focused row.", flush=True)
            alice.xdo("mousemove", "--window", alice.window, 950, 85)
            for key in ("shift+F10", "Menu"):
                x, y, w, h = alice.button_bounds("Encrypted workshop", 68, 440)
                focus_key(key, "Mark Encrypted workshop as unread")
                mx, my, _, _ = alice.button_bounds("Mark Encrypted workshop as unread")
                # The focus ring leaves the row's 12 px inset and popup's 8 px padding intact.
                # The popup shifts up if it would extend past the window.
                assert mx == x + 20 and 0 < my <= y + h + 18, (mx, my, x, y, h)
                focus_key("End", "Close menu for Encrypted workshop")
                focus_key("Up", "Leave Encrypted workshop")
                focus_key("Up", "Settings for Encrypted workshop")
                focus_key("Escape", "Encrypted workshop")
                assert alice.selected() == ROOM
            print("PASS: Shift+F10 and Menu opened the focused room's menu with the pointer over the chat. Escape returned to the same row.", flush=True)
            focus_key("Tab", "More Options: Encrypted workshop")
            focus_key("Return", "Mark Encrypted workshop as unread")
            focus_key("Up", "Leave Encrypted workshop")
            focus_key("Up", "Move Encrypted workshop to section")
            focus_key("Right", "New section for Encrypted workshop")
            focus_key("Left", "Move Encrypted workshop to section")
            focus_key("Return", "New section for Encrypted workshop")
            focus_key("Escape", "Move Encrypted workshop to section")
            assert "New section for Encrypted workshop" not in json.loads(alice.accessible_controls())
            print("PASS: Right and Enter opened Move to. Left and Escape returned to the parent menu without changing sections.", flush=True)
            focus_key("Home", "Mark Encrypted workshop as unread")
            focus_key("Down", "Favourite Encrypted workshop")
            focus_key("Escape", "Encrypted workshop")
            print("PASS: keyboard More Options wrapped from Mark as unread to Leave. Escape restored the workshop row.", flush=True)
            focus_key("Tab", "More Options: Encrypted workshop")
            focus_key("Tab", "Notification options: Encrypted workshop")
            focus_key("Return", "Match default settings")
            focus_key("Up", "Mute room")
            focus_key("Home", "Match default settings")
            focus_key("Down", "All messages")
            focus_key("End", "Mute room")
            focus_key("Escape", "Encrypted workshop")
            assert "Mute room" not in json.loads(alice.accessible_controls())
            print("PASS: Return opened notification choices, arrows wrapped and Escape returned to the room row.", flush=True)
            for key, i in [("Home", 0), ("Down", 1), ("Up", 0), ("End", -1)]:
                focus_key(key, labels[displayed[i]])
                assert alice.selected() == ROOM
            focus_key("Home", labels[displayed[0]])
            for name in displayed[1:displayed.index("Invitation") + 1]:
                focus_key("Down", labels[name])
            focus_key("shift+F10", "Mark Workshop invitation as read")
            assert "Settings for Workshop invitation" not in json.loads(alice.accessible_controls())
            focus_key("Escape", labels["Invitation"])
            assert alice.selected() == ROOM
            alice.xdo("key", "F6")
            for delta in [1] * len(displayed) + [-1] * len(displayed):
                index = (index + delta) % len(displayed)
                alice.xdo("key", "alt+Down" if delta == 1 else "alt+Up")
                if displayed[index] == "Invitation":
                    alice.see("Decline", left=70, right=438, buttons=True)
                else:
                    until("returned from invitation to " + displayed[index],
                          lambda: "Filter by People" in json.loads(alice.accessible_controls()))
                    alice.see(displayed[index], left=440, right=795)
            alice.see("Cedar", left=440)
            return displayed
        shipped_order = visit_neighbours()
        alice.press_button("Filter by People")
        alice.type_message("")
        alice.xdo("key", "alt+Down")
        alice.xdo("type", "wood")
        alice.see("Cedarwood", left=440)
        alice.xdo("key", "BackSpace", "BackSpace", "BackSpace", "BackSpace")
        assert alice.selected() == ROOM
        focus_key("shift+F6", "Workshop DM")
        assert alice.selected() == ROOM
        alice.xdo("key", "Return")
        until("Enter opened the focused DM", lambda: alice.selected() != ROOM)
        alice.button_bounds("Room info: Workshop DM")
        alice.xdo("type", "Alder")
        alice.see("Alder", left=440)
        alice.press_button("Filter by People")
        alice.click("Encrypted", left=68, right=438)
        alice.button_bounds("Room info: Encrypted workshop")
        alice.xdo("type", "wood")
        alice.see("Cedarwood", left=440)
        alice.xdo("key", "BackSpace", "BackSpace", "BackSpace", "BackSpace")
        alice.click("DM", left=68, right=438)
        alice.button_bounds("Room info: Workshop DM")
        alice.xdo("type", "leaf")
        alice.see("Alderleaf", left=440)
        alice.xdo("key", "ctrl+a", "BackSpace")
        print("PASS: Enter and a pointer click focused the selected room's composer. Typing continued the right draft without a second click.", flush=True)
        alice.focus_button("Jump to room")
        jump("Encrypted")
        alice.see("Cedar", left=440)
        alice.xdo("type", "wood")
        alice.see("Cedarwood", left=440)
        alice.xdo("key", "BackSpace", "BackSpace", "BackSpace", "BackSpace")
        folder = alice.config / "mods/personal-rooms"
        shutil.copytree(alice.config / "shipped/mods/rooms", folder)
        source = folder / "main.js"
        source.write_text(source.read_text().replace('t("Search")', '"Orchard"').replace(
            "const root = v_flex()", "visible.reverse(); const root = v_flex()"))
        layout = alice.config / "layout.json"
        layout.write_text(layout.read_text().replace('"mod":"rooms"', '"mod":"personal-rooms"'))
        alice.see("Orchard", left=68, right=440)
        reversed_order = visit_neighbours()
        assert reversed_order == list(reversed(shipped_order))
        # Element ran first and read the DM. Mark a specific room unread here.
        for direction in ("Down", "Up"):
            row = alice.see("Meadow", left=74, right=438)
            alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
            alice.click("unread", left=70, right=438, buttons=True)
            alice.type_message("")
            alice.xdo("key", "alt+shift+" + direction)
            unread = [name for name in reversed_order if name in ("Encrypted", "Meadow", "Invitation")]
            step = 1 if direction == "Down" else -1
            if unread[(unread.index("Encrypted") + step) % len(unread)] == "Invitation":
                alice.see("Decline", left=70, right=438, buttons=True)
                alice.xdo("key", "alt+shift+" + direction)
            alice.see("Meadow", left=440)
            jump("Encrypted")
            alice.see("Cedar", left=440)
        visit_contact()
        print("PASS: the same keyboard journey opened Bob's contact in Chatrix. Escape restored the DM composer, the first draft stayed in its room, and the journey worked again with a hot-reloaded personal room list.", flush=True)
        alice.xdo("key", "ctrl+period")
        alice.button_bounds("View member profile: bob", 800, 1120)
        source.write_text(source.read_text().replace("visible.reverse();", """
            visible.reverse();
            visible.unshift(...Array.from({length: 50}, (_, i) => ({
              id:"group-" + i, key:"group-" + i, title:"Group " + i
            })));
        """))
        alice.button_bounds("Collapse Group 49")
        alice.button_bounds("Encrypted workshop", 68, 440)
        alice.xdo("mousemove", "--window", alice.window, 215, 380, "click", "--repeat", 55, "--delay", 25, 4)
        until("scrolling the personal list placed the selected room off screen", lambda:
              "Collapse Group 0" in json.loads(alice.accessible_controls()) and
              "Encrypted workshop" not in json.loads(alice.accessible_controls()))
        alice.type_message("")
        alice.xdo("key", "BackSpace", "BackSpace")
        room_landmarks()
        alice.xdo("key", "ctrl+alt+h")
        alice.see("Welcome", left=440)
        focus_key("F6", "Home")
        focus_key("shift+F6", "Welcome home")
        alice.xdo("mousemove", "--window", alice.window, 437, 360, "click", "--repeat", 2, 1)
        until("room list collapsed", lambda: "Jump to room" not in json.loads(alice.accessible_controls()))
        focus_key("F6", "Home")
        focus_key("F6", "Welcome home")
        alice.xdo("mousemove", "--window", alice.window, 76, 360, "click", 1)
        until("room list expanded", lambda: "Jump to room" in json.loads(alice.accessible_controls()))
        saved = json.loads(layout.read_text())
        saved["children"] = [node for node in saved["children"] if node["id"] != "rooms"]
        layout.write_text(json.dumps(saved))
        until("removed room-list mod", lambda: "Jump to room" not in json.loads(alice.accessible_controls()))
        focus_key("F6", "Home")
        focus_key("F6", "Welcome home")
        print("PASS: Chatrix's landmarks wrapped both ways, including with a personal room list. F6 skipped the removed panel and reached Home without changing the selected space.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--diagnostics"]:
        from diagnostic_journey import reports
        reports(alice, root, until)
        sys.exit(0)
    if sys.argv[1:] == ["--cache"]:
        folder = alice.config / "mods/personal-rooms"
        shutil.copytree(alice.config / "shipped/mods/rooms", folder)
        source = folder / "main.js"
        source.write_text(source.read_text().replace('"All rooms"', '"Orchard"'))
        layout = alice.config / "layout.json"
        layout.write_text(layout.read_text().replace('"mod":"rooms"', '"mod":"personal-rooms"'))
        alice.all_rooms()
        alice.see("Orchard", left=70, right=438)
        alice.click("Close", left=800)
        for message in ("Calendula", "Midnight"):
            alice.send(message)
            until("queued " + message, lambda: [int(w["top"]) < 660 for w in alice.words()
                  if w["text"] == message and int(w["left"]) >= 440] == [True])
        alice.type_message("UnsentOrchid")
        before = alice.session()["session"]["device_id"]
        def clear_page():
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Help & About")
            alice.press_button("Clear timeline cache and reload")
        clear_page()
        alice.press_button("Cancel")
        alice.press_button("Back to settings")
        alice.press_button("Back to chat")
        alice.see("Calendula", left=440)
        clear_page()
        container = os.environ["CHATRIX_TEST_CONTAINER"]
        subprocess.run(["docker", "pause", container], check=True)
        try:
            alice.apply_and_restart("Apply and restart")
            alice.see("UnsentOrchid", left=440)
            assert not any(w["text"] == "Calendula" for w in alice.words())
            alice.see("Orchard", left=70, right=438)
            alice.button_bounds("Encrypted workshop")
            assert "Loading rooms…" not in json.loads(alice.accessible_controls("--status"))
        finally:
            subprocess.run(["docker", "unpause", container], check=True)
        alice.see("Calendula", left=440)
        assert alice.selected() == ROOM and alice.session()["session"]["device_id"] == before
        alice.see("UnsentOrchid", left=440)
        print("PASS: cancelled cache clearing, then reloaded offline. The personal room list and draft survived. The old message returned and decrypted on the same device after reconnect.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--about"]:
        import tomllib
        from datetime import date, datetime, timedelta
        from update_feed_fixture import ReleaseFeed
        versions = {p["name"]: p["version"] for p in tomllib.loads(Path("Cargo.lock").read_text())["package"]}
        def open_help():
            alice.button_bounds("My profile")
            alice.press_button("Help & About")
            alice.button_bounds("Reveal access token")
            assert "Copy token to clipboard" not in json.loads(alice.accessible_controls())

        alice.open_settings()
        open_help()
        alice.press_button("Copy versions")
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == (
            f"Chatrix version: {versions['chatrix']}\nMatrix crypto version: {versions['matrix-sdk-crypto']}")
        alice.see("Homeserver")
        assert not any(w["text"] == "Identity" for w in alice.words())
        assert not any(w["text"] == "updates" for w in alice.words(True, enlarged=True))
        assert not any(w["text"] == "Legal" for w in alice.words())
        assert "Report a Matrix security issue" not in json.loads(alice.accessible_controls())
        # OCR captures the entire window, including on failure. Only address
        # controls by accessible name until the page is concealed again.
        alice.press_button("Reveal access token")
        alice.press_button("Copy token to clipboard")
        try:
            alice.button_bounds("Hide access token")
            with urlopen(Request(SERVER + "/_matrix/client/v3/account/whoami",
                                 headers={"Authorization": "Bearer " + alice.run("xclip", "-selection", "clipboard", "-o").stdout})) as response:
                identity = json.load(response)
        finally:
            alice.press_button("Copy versions")
        assert identity["user_id"] == "@alice:chatrix.test" and identity["device_id"] == alice.session()["session"]["device_id"]
        alice.press_button("Back to settings")
        open_help()
        print("PASS: explicitly revealed and copied the current session token. Synapse identified the device and reopening Help concealed the token.", flush=True)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        links = [{"text": t, "url": SERVER + "/" + t} for t in ["Terms", "Policy"]]
        identity_server = "https://contacts.example.org"
        feed = ReleaseFeed(cleanup, SERVER, "v99.9.0")
        (alice.config / "config.json").write_text(json.dumps({
            "help_url": SERVER + "/faq", "help_key_storage_url": SERVER + "/recovery", "terms_and_conditions_links": links,
            "bug_report_endpoint_url":"local",
            "user_notice":{"title":"Orchard", "description":"Pruning guide https://garden.example/guide", "show_once":True},
            "update_feed_url": feed.url,
            "default_server_config": {"m.homeserver": {"base_url": SERVER}, "m.identity_server": {"base_url": identity_server}}
        }))
        bin_dir = root / "bin"
        bin_dir.mkdir()
        opener = bin_dir / "xdg-open"
        opener.write_text('#!/bin/sh\necho "$1" >> "$CHATRIX_OPENED_URLS"\n')
        opener.chmod(0o700)
        opened = root / "opened"
        alice.env.update(PATH=str(bin_dir) + ":" + alice.env["PATH"], CHATRIX_OPENED_URLS=str(opened))
        alice.start()
        alice.see("Orchard")
        alice.click("https://garden.example/guide")
        until("notice link opened", lambda: opened.exists() and "https://garden.example/guide" in opened.read_text().splitlines())
        until("notice link accessible by name", lambda:
              alice.accessible_controls("--link", "https://garden.example/guide").strip() == "pressed")
        until("accessible link opened the same address", lambda:
              opened.read_text().splitlines().count("https://garden.example/guide") == 2)
        alice.press_button("Acknowledge notice")
        until("notice dismissed", lambda: "Acknowledge notice" not in json.loads(alice.accessible_controls()))
        dismiss = "Dismiss update until tomorrow"
        until("available release link", lambda: alice.accessible_controls("--link", "View available release").strip() == "pressed")
        until("banner opened the release page", lambda: SERVER + "/releases/v99.9.0" in opened.read_text().splitlines())
        alice.press_button(dismiss)
        deferral = alice.data / "mx_defer_update"
        until("deferral saved", deferral.exists)
        version, end = json.loads(deferral.read_text())
        morning = datetime.fromtimestamp(end / 1000)
        assert version == "99.9.0" and morning.date() == date.today() + timedelta(days=1)
        assert (morning.hour, morning.minute, morning.second) == (8, 0, 0)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Encrypted")
        assert dismiss not in json.loads(alice.accessible_controls())
        alice.open_settings()
        open_help()
        alice.see(identity_server)
        assert feed.requests == ["v99.9.0"] * 2
        feed.tag = versions["chatrix"]
        alice.click("updates")
        alice.see("date")
        assert not deferral.exists()
        feed.tag = None
        alice.click("updates")
        alice.see("failed")
        feed.tag = "v99.10.0"
        alice.click("updates")
        alice.click("release")
        until("opened the newer release", lambda: opened.exists() and SERVER + "/releases/v99.10.0" in opened.read_text().splitlines())
        assert len(feed.requests) == 5
        print("PASS: Help compared the installed version to the release feed, reported an unavailable feed, and opened the newer release after retry.", flush=True)
        def identity_preference(value):
            path = "/_matrix/client/v3/user/%40alice%3Achatrix.test/account_data/m.identity_server"
            with urlopen(Request(SERVER + path, method="PUT", data=json.dumps({"base_url": value}).encode(),
                                 headers={"Authorization": "Bearer " + alice.session()["session"]["access_token"], "Content-Type": "application/json"})):
                pass
            def reopened():
                alice.press_button("Back to settings")
                open_help()
                alice.see("Homeserver")
                words = [w["text"] for w in alice.words()]
                return value in words if value else "Identity" not in words
            until("synced identity server preference", reopened)
        identity_preference("https://directory.example.org")
        identity_preference(None)
        for name, url in [("Help and documentation", SERVER + "/faq"),
                          ("Twemoji Mozilla font · Apache 2.0", "https://github.com/matrix-org/twemoji-colr"),
                          ("Twemoji artwork · CC BY 4.0", "https://github.com/twitter/twemoji#license"), *[(v["text"], v["url"]) for v in links]]:
            alice.press_button(name)
            until("dispatched " + name, lambda: opened.exists() and url in opened.read_text().splitlines())
        alice.press_button("Report a Matrix security issue")
        until("system opened the disclosure policy", lambda: "https://matrix.org/security-disclosure-policy/" in opened.read_text().splitlines())
        assert "Copy versions" in json.loads(alice.accessible_controls())
        alice.press_button("Back to settings")
        alice.button_bounds("My profile")
        alice.press_button("Encryption")
        alice.press_button("Key storage help")
        until("opened the deployment key storage guide", lambda: SERVER + "/recovery" in opened.read_text().splitlines())
        alice.click("Back", buttons=True)
        alice.click("chat")
        assert alice.selected() == ROOM
        print("PASS: copied installed versions, opened deployment help and legal links, returned to room", flush=True)
        alice.type_message("QuinceDraft", left=440)
        def reopen(app, config=None):
            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            if config is not None:
                (app.config / "config.json").write_text(json.dumps(config))
            app.start()
        reopen(alice)
        alice.see("QuinceDraft", left=440)
        assert "Acknowledge notice" not in json.loads(alice.accessible_controls())
        alice.press_button(dismiss)
        until("second release deferred", lambda: deferral.exists() and json.loads(deferral.read_text())[0] == "99.10.0")
        config = json.loads((alice.config / "config.json").read_text())
        laptop = Desktop("laptop", root, cleanup)
        reopen(laptop, config)
        laptop.sign_in("alice")
        laptop.see("Orchard")
        laptop.press_button("Acknowledge notice")
        laptop.press_button(dismiss)
        feed.tag = "v99.11.0"
        del config["terms_and_conditions_links"]
        del config["bug_report_endpoint_url"]
        config["user_notice"].update(title="Hedgerow", show_once=False)
        reopen(alice, config)
        alice.see("Hedgerow")
        alice.press_button("Acknowledge notice")
        alice.press_button(dismiss)
        until("newer release could prompt", lambda: json.loads(deferral.read_text())[0] == "99.11.0")
        alice.open_settings()
        open_help()
        assert {"Terms", "Policy", "Report a Matrix security issue", "Debug logs"}.isdisjoint(json.loads(alice.accessible_controls()))
        alice.press_button("Back to settings")
        alice.press_button("Back to chat")
        alice.see("QuinceDraft", left=440)
        print("PASS: Help opened the configured FAQ, both legal pages and the Matrix disclosure policy without leaving settings. Removing reporting and legal links hid those actions on restart and kept the draft.", flush=True)
        deferral.write_text(json.dumps(["99.11.0", 1]))
        until("repeatable notice dismissed", lambda: "Acknowledge notice" not in json.loads(alice.accessible_controls()))
        reopen(alice)
        alice.see("Hedgerow")
        alice.see("QuinceDraft", left=440)
        alice.press_button(dismiss)
        print("PASS: dismissal lasted until tomorrow at 08:00 on this device. A manual check cleared it. Another device, a later release and an expired deadline all allowed the banner.", flush=True)
        print("PASS: the notice opened its link. Acknowledging Orchard survived restart on only one device. The repeatable Hedgerow notice reappeared with the draft intact.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--recipients"]:
        from recipient_journey import recipients
        recipients(alice, lambda name: Desktop(name, root, cleanup), ROOM, until)
        sys.exit(0)
    if sys.argv[1:] in (["--rotate"], ["--dehydration"], ["--identity"], ["--recovery-indicator"]):
        dehydration = sys.argv[1:] == ["--dehydration"]
        alice.send("Coriander")
        alice.see("Coriander", left=440)
        indicator = None
        if sys.argv[1:] == ["--recovery-indicator"]:
            from recovery_indicator_journey import Indicator
            indicator = Indicator(Desktop("laptop", root, cleanup), SERVER, root, until, cleanup)
            indicator.check("missing")
        alice.open_settings()
        if indicator:
            indicator.check_local(alice, True)
        alice.click("Encryption")
        alice.click("Enable")
        def account_api(path):
            account = alice.session()["session"]
            try:
                with urlopen(Request(SERVER + "/_matrix/client/v3/" + path, headers={"Authorization":"Bearer " + account["access_token"]})) as response:
                    return json.load(response)
            except HTTPError as error:
                if error.code != 404: raise
        data_path = "user/%40alice%3Achatrix.test/account_data/"
        def default_key():
            return (account_api(data_path + "m.secret_storage.default_key") or {}).get("key")
        def save_key(previous, current=None):
            alice.press_button("Copy recovery key")
            value = alice.run("xclip", "-selection", "clipboard", "-o").stdout
            assert len(value.replace(" ", "")) >= 48
            alice.press_button("Continue")
            alice.click("Enter", 28)
            alice.xdo("type", "wrong")
            alice.click("Use", buttons=True)
            alice.see("match")
            assert default_key() == previous
            alice.click("Enter", 28)
            alice.xdo("key", "ctrl+v")
            if previous is None:
                alice.click("password", 28)
                alice.xdo("type", "chatrix-test-password")
            elif current is not None:
                alice.click("Current", 28)
                alice.xdo("type", current)
            alice.click("Use", buttons=True)
            until("new recovery key stored", lambda: default_key() and default_key() != previous)
            return value
        original = save_key(None)
        alice.see("active")
        if indicator:
            indicator.check("setup")
            alice.press_button("Back to settings")
            indicator.check_local(alice, False)
            alice.press_button("Encryption")
        if sys.argv[1:] == ["--identity"]:
            from identity_journey import reset_identity
            reset_identity(alice, Desktop("bob", root, cleanup), account_api, default_key, original, SERVER, ROOM, until)
            sys.exit(0)
        if dehydration:
            alice.see("Offline")
        first_id = default_key()
        alice.click("Change")
        alice.press_button("Cancel")
        assert default_key() == first_id
        alice.click("Change")
        replacement = save_key(first_id, original if dehydration else None)
        assert replacement != original
        if indicator:
            indicator.check("rotated")
            indicator.restart()
            indicator.check("restarted")
            alice.press_button("Back to settings")
            indicator.check_local(alice, False)
            alice.press_button("Encryption")
        print("PASS: setup and rotation rejected a mismatched key without changing secret storage. Cancelling preserved the old key; confirming the copied key changed it.", flush=True)
        backup = account_api("room_keys/version")
        if dehydration:
            alice.see("Offline")
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            bob = Desktop("bob", root, cleanup)
            bob.login()
            bob.send("Chamomile")
            bob.see("Chamomile", left=440)
            path = "rooms/" + quote(ROOM, safe="") + "/messages?dir=b&limit=5"
            latest = until("Bob's ciphertext on the server", lambda: next((e for e in account_api(path)["chunk"]
                if e["sender"].startswith("@bob:") and e["type"] == "m.room.encrypted"), None))
            session_id = latest["content"]["session_id"]
            assert account_api("room_keys/keys/" + quote(ROOM, safe="") + "/" + quote(session_id, safe="")
                               + "?version=" + backup["version"]) is None
            bob.xdo("key", "alt+F4")
            assert bob.app.wait(timeout=15) == 0
            original_device = alice
            alice = Desktop("laptop", root, cleanup)
            alice.login("alice")
            alice.see("decryption", left=440)
            alice.open_settings()
            alice.press_button("Sessions")
            alice.button_bounds("Verify session")
            assert "Current session · Unverified" in json.loads(alice.accessible_controls("--status"))
            alice.filter_sessions("Verified")
            alice.press_button("Verify session")
            alice.press_button("Open Encryption")
            alice.button_bounds("Copy fingerprint")
            alice.press_button("Enter recovery key")
            alice.click("existing", 28)
            alice.xdo("type", replacement)
            alice.press_button("Recover keys")
            alice.see("complete")
            alice.press_button("Back to sessions")
            alice.button_bounds("Show: Verified")
            alice.checkbox_bounds("Select all shown")
            assert session_ids(alice) == {original_device.session()["session"]["device_id"]}
            assert "Current session · Verified" in json.loads(alice.accessible_controls("--status"))
            assert "Verify session" not in json.loads(alice.accessible_controls())
            alice.press_button("Back to settings")
            alice.press_button("Back to chat")
            alice.see("Chamomile", left=440)
            assert original_device.app.poll() == 0 and bob.app.poll() == 0
            alice.xdo("key", "ctrl+comma")
            alice.click("Privacy", buttons=True)
            alice.see("Offline")
            alice.press_button("Back to settings")
            alice.click("Encryption", buttons=True)
            alice.see("active")
            print("PASS: a fresh device recovered Chamomile while both chat devices were offline. Its Megolm session was absent from backup.", flush=True)
        alice.click("Delete", buttons=True)
        alice.click("Cancel", buttons=True)
        assert account_api("room_keys/version")["version"] == backup["version"]
        alice.click("Delete", buttons=True)
        alice.click("Confirm", buttons=True)
        alice.see("Allow", buttons=True)
        assert account_api("room_keys/version") is None and default_key() is None
        assert account_api(data_path + "m.key_backup") == {"enabled":False}
        if indicator:
            indicator.check("deleted")
        if dehydration:
            assert account_api(data_path + "org.matrix.msc3814") == {"encrypted":{}}
            try:
                with urlopen(Request(SERVER + "/_matrix/client/unstable/org.matrix.msc3814.v1/dehydrated_device",
                                     headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})):
                    raise AssertionError("dehydrated device survived deletion")
            except HTTPError as error:
                assert error.code == 404 and json.load(error)["errcode"] == "M_NOT_FOUND"
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Coriander", left=440)
        alice.open_settings()
        alice.click("Encryption")
        alice.click("Allow", buttons=True)
        alice.see("active")
        assert account_api("room_keys/version")["version"] != backup["version"]
        assert account_api(data_path + "m.key_backup") == {"enabled":True}
        print("PASS: cancelling preserved the backup. Confirming deleted the backup and recovery key, but local encrypted history survived restart. Allow key storage created a new version.", flush=True)
        alice.click("Back")
        if indicator:
            indicator.check_local(alice, True)
            indicator.finish()
        alice.click("chat")
        assert alice.selected() == ROOM
        sys.exit(0)
    if sys.argv[1:] == ["--keys"]:
        path = root / "workshop-keys.txt"
        phrase = "Glacier-whistle-paprika-42"
        def open_keys(desktop, mode):
            desktop.open_settings()
            desktop.click("Encryption")
            desktop.click(mode)
            desktop.see("passphrase")
        def fill_file_phrase(desktop, phrase):
            desktop.click("File", 27)
            desktop.xdo("type", phrase)
        alice.send("Pomegranate")
        alice.see("Pomegranate", left=440)
        open_keys(alice, "Export")
        fill_file_phrase(alice, phrase)
        alice.click("Repeat", 27)
        alice.xdo("type", phrase)
        alice.click("destination")
        alice.pick_file(path, save=True)
        alice.see("exported")
        until("SDK wrote an encrypted export", lambda: path.is_file() and path.read_text().startswith("-----BEGIN MEGOLM SESSION DATA-----"))
        assert "session_key" not in path.read_text() and phrase not in path.read_text()
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice")
        laptop.see("decryption", left=440)
        open_keys(laptop, "Import")
        fill_file_phrase(laptop, "wrong-file-passphrase")
        laptop.click("Choose")
        laptop.pick_file(path)
        until("invalid export passphrase", lambda: any(r["text"].lower().strip(":.") in
              {"mac", "invalid", "decrypt", "decryption"} for r in laptop.words()))
        fill_file_phrase(laptop, phrase)
        laptop.click("Choose")
        laptop.pick_file(path)
        laptop.see("Imported")
        laptop.click("Back")
        laptop.click("Back")
        laptop.xdo("mousemove", "--window", laptop.window, 540, 360, "click", "--repeat", 18, 4)
        laptop.click("chat")
        laptop.see("Pomegranate", left=440)
        print("PASS: exported encrypted room keys through the native picker; fresh device decrypted history after import", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--account"]:
        def login_with(password):
            url = SERVER + "/_matrix/client/v3/login"
            form = {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": "alice"},
                    "password": password}
            with urlopen(Request(url, json.dumps(form).encode(), {"Content-Type": "application/json"})) as response:
                return json.load(response)
        old = "chatrix-test-password"
        new = "Lavender-Solstice-58"
        alice.open_settings()
        alice.click("profile")
        alice.click("username", buttons=True)
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == other_device["user_id"]
        def display_name():
            path = "/_matrix/client/v3/profile/" + quote(other_device["user_id"], safe="")
            with urlopen(Request(SERVER + path, headers=headers)) as response:
                return json.load(response)["displayname"]
        def edit_display_name(value):
            alice.click("Display", 28)
            alice.xdo("key", "ctrl+a", "type", value)
            alice.button_bounds("Cancel name change")
        previous = display_name()
        edit_display_name("Magnolia")
        alice.press_button("Cancel name change")
        alice.click("Display", 28)
        alice.xdo("key", "ctrl+a", "ctrl+c")
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == previous
        assert display_name() == previous and "Save name" not in json.loads(alice.accessible_controls())
        rejected = "X" * 257
        edit_display_name(rejected)
        alice.press_button("Save name")
        until("Synapse rejected the long name", lambda: any("too long" in text.lower()
              for text in json.loads(alice.accessible_controls("--status"))))
        alice.click("Display", 28)
        alice.xdo("key", "ctrl+a", "ctrl+c")
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == rejected
        assert display_name() == previous
        edit_display_name("  Maple  ")
        alice.xdo("key", "Return")
        until("second session sees Maple", lambda: display_name() == "Maple")
        until("name saved", lambda: "Cancel name change" not in json.loads(alice.accessible_controls()))
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Encrypted")
        alice.open_settings()
        alice.press_button("My profile")
        alice.see("Maple")
        alice.press_button("Back to settings")
        alice.press_button("My room profile")
        alice.click("Display", 28)
        alice.xdo("key", "ctrl+a", "type", "Sycamore")
        assert "Cancel name change" not in json.loads(alice.accessible_controls())
        alice.press_button("Save name")
        member = "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/state/m.room.member/" + quote(other_device["user_id"], safe="")
        def room_name():
            with urlopen(Request(SERVER + member, headers=headers)) as response:
                return json.load(response)["displayname"]
        until("room-specific Sycamore", lambda: room_name() == "Sycamore")
        assert display_name() == "Maple"
        alice.press_button("Back to settings")
        alice.press_button("My profile")
        alice.see("Maple")
        edit_display_name(previous)
        alice.press_button("Save name")
        until("original display name restored", lambda: display_name() == previous)
        until("finished editing", lambda: "Cancel name change" not in json.loads(alice.accessible_controls()))
        print("PASS: Cancel restored the saved name. A rejected name stayed editable. Enter saved Maple across restart and a second login. Sycamore changed only the room profile. Save name restored the account name.", flush=True)
        alice.press_button("Change password")
        alice.button_bounds("Save password")
        alice.xdo("type", "discarded")
        alice.press_button("Back to profile")
        alice.press_button("Change password")
        alice.press_button("Save password")
        def validation(message):
            until(message, lambda: message in json.loads(alice.accessible_controls("--status")))
        validation("Enter your current password")
        alice.xdo("type", "incorrect")
        alice.xdo("key", "Return")
        validation("Enter a new password")
        alice.xdo("type", "p a s s w o r d")
        until("weak password feedback", lambda: "Avoid common passwords" in alice.accessible_controls("--status"))
        alice.xdo("key", "Return")
        validation("Choose a stronger password")
        alice.see("stronger")
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/password-strength.png")
        alice.xdo("key", "ctrl+a", "BackSpace")
        until("weak warning cleared", lambda: all(word not in alice.accessible_controls("--status")
                                                  for word in ("Password strength", "Choose a stronger password")))
        alice.xdo("type", new)
        alice.xdo("key", "Return")
        validation("Repeat your new password")
        assert "Strong" in alice.accessible_controls("--status")
        alice.xdo("type", new + "x")
        alice.press_button("Save password")
        validation("Enter the same new password twice")
        alice.xdo("key", "BackSpace", "Return")
        until("rejected current password", lambda: any(r["text"].lower() in {"rejected", "forbidden", "invalid"}
                                                      for r in alice.words()))
        alice.press_button("Save password")
        validation("Enter your current password")
        alice.xdo("type", old)
        alice.xdo("key", "Return")
        validation("Enter a new password")
        alice.xdo("type", new)
        alice.xdo("key", "Return")
        validation("Repeat your new password")
        alice.xdo("type", new)
        alice.xdo("key", "Return")
        alice.see("changed")
        assert "Password strength" not in alice.accessible_controls("--status")
        assert login_with(new)["user_id"] == other_device["user_id"]
        try:
            login_with(old)
        except HTTPError as e:
            assert e.code == 403
        else:
            raise AssertionError("old password still accepted")
        for device in (other_device, alice.session()["session"]):
            with urlopen(Request(SERVER + "/_matrix/client/v3/account/whoami",
                                 headers={"Authorization": "Bearer " + device["access_token"]})) as response:
                assert json.load(response)["device_id"] == device["device_id"]
        print("PASS: password mismatch and wrong current password rejected; new password works and both devices remain signed in", flush=True)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"dangerously_allow_unsafe_and_insecure_passwords": True}))
        alice.start()
        alice.see("Encrypted")
        alice.open_settings()
        alice.press_button("My profile")
        alice.press_button("Change password")
        alice.button_bounds("Save password")
        alice.xdo("type", new)
        alice.xdo("key", "Return")
        validation("Enter a new password")
        alice.xdo("type", "p a s s w o r d")
        alice.xdo("key", "Return")
        validation("Repeat your new password")
        assert "Weak, but allowed" in alice.accessible_controls("--status")
        alice.press_button("Back to profile")
        print("PASS: a spaced common password was blocked before confirmation. An explicit deployment override allowed confirmation and kept the weak rating.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--sessions"]:
        def check_session_details(app):
            session = app.session()["session"]
            user, device = session["user_id"], session["device_id"]
            request = Request(SERVER + "/_matrix/client/v3/keys/query",
                              json.dumps({"device_keys": {user: [device]}}).encode(),
                              {"Authorization": "Bearer " + session["access_token"], "Content-Type": "application/json"})
            with urlopen(request) as response:
                expected = json.load(response)["device_keys"][user][device]["keys"]["ed25519:" + device]
            for button, value in [("identifier", device), ("fingerprint", expected)]:
                app.click(button, buttons=True)
                until("copied " + button, lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == value)
            return device, expected
        alice.open_settings()
        alice.click("Encryption", buttons=True)
        first_id, first_key = check_session_details(alice)
        alice.click("Back", buttons=True)
        alice.click("Sessions")
        alice.press_button("Learn more about verification: Chatrix")
        alice.see("identity")
        alice.press_button("Back to sessions")
        alice.press_button("Device details for Chatrix")
        alice.press_button("Learn more about verification: Chatrix")
        alice.see("identity")
        alice.press_button("Back to sessions")
        request = Request(SERVER + "/_matrix/client/v3/devices/" + quote(first_id, safe=""),
                          headers={"Authorization":"Bearer " + alice.session()["session"]["access_token"]})
        def session_name():
            with urlopen(request) as response:
                return json.load(response).get("display_name")
        def rename():
            alice.press_button("Rename")
            alice.button_bounds("Cancel rename")
        rename()
        alice.xdo("key", "ctrl+a", "type", "Garden")
        alice.press_button("About session names")
        alice.see("rooms")
        alice.press_button("Back to sessions")
        alice.button_bounds("Save name")
        alice.xdo("key", "ctrl+a", "ctrl+c")
        until("name retained after help", lambda: alice.run("xclip", "-selection", "clipboard", "-o").stdout == "Garden")
        alice.press_button("Cancel rename")
        alice.button_bounds("Rename")
        assert session_name() == "Chatrix"
        rename()
        alice.xdo("key", "ctrl+a", "type", "Unsaved")
        with urlopen(Request(request.full_url, json.dumps({"display_name":"Orchard"}).encode(),
                             {**request.headers, "Content-Type":"application/json"}, method="PUT")) as response:
            assert response.status == 200
        alice.press_button("Refresh sessions")
        alice.button_bounds("Hide details for Orchard")
        alice.xdo("key", "ctrl+a", "ctrl+c")
        until("refreshed name in editor", lambda: alice.run("xclip", "-selection", "clipboard", "-o").stdout == "Orchard")
        alice.xdo("key", "ctrl+a", "BackSpace", "Return")
        alice.button_bounds("Hide details for " + first_id)
        assert not session_name()
        rename()
        alice.xdo("type", "End")
        limit = "A" * 94 + "🌿"
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=(limit + "🌻").encode(), env=alice.env, check=True)
        alice.xdo("key", "Home", "ctrl+v", "type", "XY")
        alice.xdo("key", "Return")
        until("100 UTF-16 units with existing suffix", lambda: session_name() == limit + "XEnd")
        rename()
        alice.xdo("key", "ctrl+a", "type", "Desk")
        alice.press_button("Save name")
        alice.button_bounds("Hide details for Desk")
        alice.see("Desk")
        assert session_name() == "Desk"
        print("PASS: help preserved Garden and Cancel kept Chatrix. Refresh picked up Orchard while editing. Enter cleared the name. A paste at the 100-unit limit kept a whole emoji and the suffix. Save set Desk.", flush=True)
        from room_loading_journey import matrix_proxy
        from threading import Event
        refreshing, resume = Event(), Event()
        resume.set()
        cleanup.callback(resume.set)
        renames = []
        sign_out_retries = []
        def refuse_first_rename(path, body):
            if path.endswith("/devices") and not resume.is_set():
                refreshing.set()
                resume.wait(40)
            if "/devices/" in path and body and "display_name" in json.loads(body):
                renames.append((path.rsplit("/", 1)[-1], json.loads(body)["display_name"]))
                if len(renames) == 1:
                    return 403, {"errcode":"M_FORBIDDEN", "error":"Change rejected"}
            if path.endswith("/delete_devices") and "auth" in (payload := json.loads(body)):
                sign_out_retries.append(payload["auth"].get("password") == "wrong-password")
        laptop = Desktop("laptop", root, cleanup)
        laptop.login("alice", matrix_proxy(SERVER, cleanup, refuse_first_rename))
        laptop.open_settings()
        laptop.click("Encryption", buttons=True)
        second_id, second_key = check_session_details(laptop)
        assert first_id != second_id and first_key != second_key
        print("PASS: each session copied its own device ID and the matching public Ed25519 key from Encryption.", flush=True)
        laptop.click("Verify", buttons=True)
        laptop.click("Verify", buttons=True)
        laptop.see("waiting")
        laptop.click("Cancel", buttons=True)
        laptop.see("cancelled")
        laptop.click("Back", buttons=True)
        laptop.click("Back", buttons=True)
        laptop.click("Sessions")
        from identity_journey import reveal_settings_button, scroll_settings
        laptop.button_bounds("Device details for Desk")
        scroll_settings(laptop, True)
        laptop.see("Desk")
        laptop.filter_sessions("Unverified")
        laptop.press_checkbox("Select session Desk")
        laptop.press_button("Device details for Desk")
        laptop.press_button("Rename")
        laptop.button_bounds("Cancel rename")
        laptop.xdo("key", "ctrl+a", "type", "Unsaved")
        laptop.press_button("Preferences")
        laptop.button_bounds("Device timeline overrides")
        laptop.press_button("Back to settings")
        laptop.button_bounds("Find my other devices")
        laptop.press_button("Sessions")
        laptop.button_bounds("Show: All")
        laptop.button_bounds("Device details for Desk")
        assert not renames and "Cancel rename" not in json.loads(laptop.accessible_controls())
        assert laptop.accessible_controls("--checked", "Select session Desk").strip() == "false"
        assert laptop.button_bounds("Back to settings")[1] == 140
        print("PASS: leaving Sessions for Preferences discarded the unsaved name, selection, filter, expansion and scroll position.", flush=True)
        scroll_settings(laptop, True)
        laptop.focus_button("Show: All")
        laptop.xdo("key", "Down")
        def focused(label):
            until("focus on " + label, lambda: label in json.loads(laptop.accessible_controls("--focused")))
        focused("All")
        assert laptop.accessible_controls("--pressed", "All").strip() == "true"
        laptop.xdo("key", "Up")
        focused("Inactive")
        assert laptop.accessible_controls("--pressed", "Inactive").strip() == "false"
        laptop.xdo("key", "Escape")
        focused("Show: All")
        assert session_ids(laptop) == other_sessions(laptop)
        resume.clear()
        laptop.press_button("Refresh sessions")
        assert refreshing.wait(10)
        laptop.press_button("Show: All")
        ux, uy, uw, uh = laptop.button_bounds("Unverified")
        laptop.xdo("mousemove", "--window", laptop.window, ux + uw // 2, uy + uh // 2)
        focused("Unverified")
        laptop.xdo("key", "Return")
        focused("Show: Unverified")
        resume.set()
        until("device list refreshed", lambda: "Working…" not in json.loads(laptop.accessible_controls("--status")))
        focused("Show: Unverified")
        laptop.xdo("mousemove", "--window", laptop.window, 80, 60)
        print("PASS: hovering Unverified then pressing Enter applied it while the device request was pending. Refresh kept the filter.", flush=True)
        laptop.xdo("key", "Return")
        focused("Unverified")
        laptop.xdo("key", "End")
        focused("Inactive")
        laptop.xdo("key", "Return")
        focused("Show: Inactive")
        laptop.xdo("key", "space")
        focused("Inactive")
        assert laptop.accessible_controls("--pressed", "Inactive").strip() == "true"
        laptop.xdo("key", "Tab")
        focused("Show: Inactive")
        print("PASS: Down opened the sessions filter, Up wrapped to Inactive, Escape restored Show: All, and End then Enter applied Inactive.", flush=True)
        laptop.see("found")
        assert "No inactive sessions found." in json.loads(laptop.accessible_controls("--status"))
        assert "Learn more" not in json.loads(laptop.accessible_controls())
        assert not any(w["text"] == "Desk" for w in laptop.words())
        laptop.press_button("Show all")
        laptop.button_bounds("Device details for Desk")
        scroll_settings(laptop, True)
        # Left edge and usable width beside the tabs, excluding the scrollbar.
        session_area = {1120:(342, 638), 640:(116, 466)}
        for width in (1120, 640, 1120):
            laptop.xdo("windowsize", "--sync", laptop.window, width, 740)
            left, inner = session_area[width]
            def desk_tile():
                x, y, w, h = laptop.checkbox_bounds("Select session Desk")
                dx, dy, dw, dh = laptop.button_bounds("Device details for Desk")
                if x != left + 16 or dx + dw != left + inner - 16:
                    return
                assert w == h == dw == dh == 32 and y == dy, (x, y, w, h, dx, dy, dw, dh)
                return x, y
            x, y = until("Desk controls aligned at " + str(width), desk_tile)
            assert 140 <= y < y + 32 <= 708, (x, y)
            cx, cy, cw, ch = json.loads(laptop.accessible_controls("--group-bounds", "Unverified session: Chatrix"))
            assert (cx, cw) == (left, inner), (width, cx, cw)
            for label in ("Learn more about verification: Chatrix", "Verify session"):
                bx, by, bw, bh = laptop.button_bounds(label)
                assert cx < bx < bx + bw < cx + cw and cy < by < by + bh < cy + ch, (label, bx, by, bw, bh)
            laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/session-list-{width}.png")
        laptop.xdo("mousemove", "--window", laptop.window, x + 10, y + 16, "click", 1)
        until("Desk checked", lambda: laptop.accessible_controls("--checked", "Deselect session Desk").strip() == "true")
        assert "1 session selected" in json.loads(laptop.accessible_controls("--status"))
        assert "Show: All" not in json.loads(laptop.accessible_controls())
        assert laptop.checkbox_bounds("Deselect session Desk") == [x, y, 32, 32]
        laptop.button_bounds("Device details for Desk")
        laptop.xdo("key", "space")
        until("Desk unchecked", lambda: laptop.accessible_controls("--checked", "Select session Desk").strip() == "false")
        print("PASS: Desk's 32 px controls stayed aligned at 1120 and 640 px. Clicking the checkbox selected Desk and Space deselected it without opening details.", flush=True)
        assert session_ids(laptop) == other_sessions(laptop), laptop.accessible_controls("--status")
        summaries = json.loads(laptop.accessible_controls("--status"))
        assert any(re.match(r"Unverified · Last activity \d\d:\d\d · ", s)
                   and s.endswith(" · " + first_id) for s in summaries), summaries
        assert "Show all" not in json.loads(laptop.accessible_controls())
        laptop.focus_button("Device details for Desk")
        laptop.xdo("key", "Return")
        laptop.button_bounds("Hide details for Desk")
        details = set(json.loads(laptop.accessible_controls("--status")))
        assert "Verify your current session before verifying this one." in details, details
        assert "Verify your current session to confirm your identity." in details, details
        laptop.button_bounds("Learn more about verification: Desk")
        laptop.button_bounds("Learn more about verification: Chatrix")
        scroll_settings(laptop, False)
        reveal_settings_button(laptop, "Device details for Chatrix", until, margin=145)
        current = "Current session: Chatrix · " + second_id
        x, y, w, h = json.loads(laptop.accessible_controls("--status-bounds", current))
        assert 0 < y < 740, (x, y, w, h)
        laptop.xdo("mousemove", "--window", laptop.window, x + w // 2, y + h // 2, "click", 1)
        laptop.button_bounds("Hide details for Chatrix")
        laptop.button_bounds("Hide details for Desk")
        ids = {"Session ID: " + device for device in (first_id, second_id)}
        details = set(json.loads(laptop.accessible_controls("--status")))
        assert ids <= details
        assert "Verify your current session to confirm your identity." in details, details
        laptop.xdo("mousemove", "--window", laptop.window, 80, 60)
        for width in (1120, 640, 1120):
            laptop.xdo("windowsize", "--sync", laptop.window, width, 740)
            left, inner = session_area[width]
            def expanded_bounds():
                x, y, w, h = laptop.button_bounds("Hide details for Chatrix")
                if x + w != left + inner:
                    return
                right = x + w - 25
                for device, inset in ((second_id, 56), (first_id, 88 + 16)):
                    label = "Session ID: " + device
                    mx, my, mw, mh = json.loads(laptop.accessible_controls("--status-bounds", label))
                    assert mx == left + inset + 25, (width, label, mx, x)
                    assert mx + mw == right - (0 if device == second_id else 16), (width, label, mx, mw)
                return True
            until("expanded cards fit at " + str(width), expanded_bounds)
            laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/session-details-{width}.png")
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/expanded-sessions.png")
        laptop.filter_sessions("Inactive")
        laptop.button_bounds("Show all")
        laptop.button_bounds("Hide details for Chatrix")
        laptop.press_button("Hide details for Chatrix")
        laptop.press_button("Show all")
        laptop.button_bounds("Device details for Chatrix")
        laptop.press_button("Hide details for Desk")
        assert not ids.intersection(json.loads(laptop.accessible_controls("--status")))
        print("PASS: Return expanded Desk and clicking the current session title opened both devices. Filtering and collapsing Chatrix kept Desk expanded.", flush=True)
        laptop.press_checkbox("Select session Desk")
        laptop.press_button("Device details for Chatrix")
        laptop.press_button("Rename")
        laptop.button_bounds("Cancel rename")
        laptop.xdo("key", "ctrl+a", "type", "Lilac")
        laptop.press_button("Device details for Desk")
        laptop.button_bounds("Cancel rename")
        laptop.press_button("Save name")
        failed = "Failed to set session name"
        until("inline rename error", lambda: failed in json.loads(laptop.accessible_controls("--status")))
        assert renames == [(second_id, "Lilac")], renames
        laptop.button_bounds("Hide details for Chatrix")
        laptop.check_focused_text("Lilac")
        reveal_settings_button(laptop, "Save name", until, margin=180)
        ex, ey, ew, eh = json.loads(laptop.accessible_controls("--status-bounds", failed))
        sx, sy, sw, sh = laptop.button_bounds("Save name")
        assert ex == sx and 0 < ey < ey + eh <= sy < 740, (ex, ey, eh, sx, sy)
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/rename-refused.png")
        laptop.xdo("key", "Return")
        laptop.button_bounds("Hide details for Lilac")
        assert renames == [(second_id, "Lilac")] * 2 and failed not in laptop.accessible_controls("--status")
        print("PASS: a refused rename left Lilac focused with an inline error above Save. Enter retried only the same device.", flush=True)
        laptop.button_bounds("Hide details for Desk")
        laptop.press_checkbox("Deselect session Desk")
        until("offscreen Desk unchecked", lambda: laptop.accessible_controls("--checked", "Select session Desk").strip() == "false")
        laptop.press_button("Rename: Lilac")
        laptop.button_bounds("Cancel rename")
        laptop.xdo("key", "ctrl+a", "type", "Desk")
        laptop.xdo("key", "Return")
        laptop.button_bounds("Rename: Desk · " + first_id)
        laptop.press_button("Rename: Desk · " + second_id)
        laptop.button_bounds("Cancel rename")
        laptop.xdo("key", "ctrl+a", "type", "Lilac")
        laptop.xdo("key", "Return")
        laptop.button_bounds("Hide details for Lilac")
        assert session_name() == "Desk"
        laptop.press_button("Hide details for Desk")
        laptop.press_button("Hide details for Lilac")
        print("PASS: opening Desk preserved the pending Lilac rename. Saving kept both cards open and Desk selected. With two devices named Desk, Rename targeted only the chosen ID.", flush=True)
        # Seed an old last-seen time without waiting 90 days. This device
        # never starts sync, so it stays inactive until the bulk sign-out.
        archived = new_session("Archive")
        fern = new_session("Fern")
        laptop.press_button("Refresh sessions")
        laptop.button_bounds("Device details for Fern")
        laptop.press_checkbox("Select session Desk")
        laptop.checkbox_bounds("Deselect session Desk")
        laptop.press_button("Device details for Fern")
        laptop.button_bounds("Hide details for Fern")
        assert "This session has no available encryption keys for verification." in json.loads(laptop.accessible_controls("--status"))
        laptop.press_button("Learn more about verification: Fern")
        laptop.see("encryption")
        laptop.press_button("Back to sessions")
        laptop.press_button("Sign out session Fern")
        laptop.button_bounds("Confirm sign out")
        assert not json.loads(laptop.accessible_controls("--tabs"))
        laptop.click("password", 30)
        laptop.xdo("type", "CancelledPassword")
        laptop.press_button("Cancel sign out")
        until("Desk still selected after cancelling sign-out", lambda:
              laptop.accessible_controls("--checked", "Deselect session Desk").strip() == "true")
        def who(device):
            return Request(SERVER + "/_matrix/client/v3/account/whoami",
                           headers={"Authorization":"Bearer " + device["access_token"]})
        with urlopen(who(fern)) as response:
            assert json.load(response)["device_id"] == fern["device_id"]
        laptop.press_button("Account")
        laptop.button_bounds("Find my other devices")
        laptop.press_button("Sessions")
        laptop.press_button("Device details for Fern")
        laptop.press_button("Sign out session Fern")
        laptop.click("password", 30)
        # Type without clearing: no part of the cancelled password may be submitted.
        laptop.xdo("type", "wrong-password")
        laptop.press_button("Confirm sign out")
        rejected = "The homeserver rejected your password. Try again."
        until("password rejected", lambda: rejected in json.loads(laptop.accessible_controls("--status")))
        assert sign_out_retries == [True]
        assert session_ids(laptop, "Sign out: ") == {fern["device_id"]}
        with urlopen(who(fern)) as response:
            assert json.load(response)["device_id"] == fern["device_id"]
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/password-rejected.png")
        # Type without clicking or clearing the old value.
        laptop.xdo("type", "chatrix-test-password")
        laptop.press_button("Confirm sign out")
        until("only Fern removed from the list", lambda:
              "Select session Fern" not in (names := json.loads(laptop.accessible_controls("--text"))) and "Select session Desk" in names)
        try:
            with urlopen(who(fern)):
                raise AssertionError("Fern's revoked token still worked")
        except HTTPError as error:
            assert error.code == 401
        for survivor in [alice, laptop]:
            with urlopen(who(survivor.session()["session"])) as response:
                assert json.load(response)["device_id"] == survivor.session()["session"]["device_id"]
        print("PASS: Cancel kept Desk selected. A wrong password kept Fern signed in and cleared the field. Retrying without clicking revoked only Fern.", flush=True)
        from session_record_journey import account_data
        account_data(SERVER, laptop.session()["session"], "io.element.matrix_client_information." + archived["device_id"],
                     {"name":"Hawthorn", "version":"7.2.1", "url":"garden.example"})
        stamp = int(time.time()) - 91 * 86400
        subprocess.run(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import sqlite3,sys; db=sqlite3.connect('/data/homeserver.db'); "
            "assert db.execute('UPDATE devices SET last_seen=?, ip=? WHERE user_id=? AND device_id=?',"
            "sys.argv[1:]).rowcount==1; db.commit()",
            str(stamp * 1000), "192.0.2.17", archived["user_id"], archived["device_id"]], check=True)
        laptop.press_button("Refresh sessions")
        inactive_label = "View all inactive sessions (1)"
        laptop.button_bounds(inactive_label)
        scroll_settings(laptop, False)
        for width in (640, 1120):
            laptop.xdo("windowsize", "--sync", laptop.window, width, 740)
            reveal_settings_button(laptop, inactive_label, until, margin=160)
            def recommendation_visible():
                cards = [json.loads(laptop.accessible_controls("--group-bounds", name + " sessions"))
                         for name in ("Unverified", "Inactive")]
                if any((x, w) != session_area[width] for x, _, w, _ in cards):
                    return
                assert cards[1][1] - cards[0][1] - cards[0][3] == 48, cards
                x, y, w, h = cards[1]
                bx, by, bw, bh = laptop.button_bounds(inactive_label)
                assert 135 < y < by < by + bh < y + h < 708 and bx == x + 73 and bx + bw < x + w
                return bx + bw // 2, by + bh // 2
            centre = until("visible inactive recommendation", recommendation_visible)
            laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/recommendations-{width}.png")
        laptop.xdo("mousemove", "--window", laptop.window, *centre, "click", 1)
        laptop.see("Archive")
        assert session_ids(laptop) == {archived["device_id"]}
        assert json.loads(laptop.accessible_controls("--text")).count(
            "Consider removing old sessions (90 days or older) you don't use anymore.") == 2
        laptop.press_button("Learn more")
        laptop.see("keys")
        laptop.press_button("Back to sessions")
        laptop.button_bounds("Show: Inactive")
        seen = time.localtime(stamp)
        date = time.strftime("%b %-d" if seen.tm_year == time.localtime().tm_year else "%b %-d, %Y", seen)
        inactive = f"Inactive for 90+ days ({date}) · 192.0.2.17"
        assert inactive in json.loads(laptop.accessible_controls("--status"))
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/inactive-session.png")
        assert "Device details for Desk" not in json.loads(laptop.accessible_controls())
        laptop.press_button("Device details for Archive")
        laptop.button_bounds("Hide details for Archive")
        details = json.loads(laptop.accessible_controls("--status"))
        full = "%a %-d %b, %H:%M" if seen.tm_year == time.localtime().tm_year else "%a, %-d %b %Y, %H:%M"
        assert {"Session ID: " + archived["device_id"], "IP address: 192.0.2.17",
                "Last activity: " + time.strftime(full, seen)} <= set(details), details
        print(f"PASS: Desk showed its clock and ID. Archive showed {inactive}. Details included the weekday, time and session ID.", flush=True)
        scroll_settings(laptop, True)
        for field in ("Hawthorn", "7.2.1", "garden.example"):
            laptop.see(field)
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/archive-details.png")
        laptop.press_button("Hide details for Archive")
        scroll_settings(laptop, False)
        laptop.press_checkbox("Select all shown")
        laptop.press_button("Remove 1 session")
        until("only the inactive device in review", lambda: session_ids(laptop, "Sign out: ") == {archived["device_id"]})
        laptop.press_button("Cancel sign out")
        other_ids = other_sessions(laptop)
        assert {first_id, archived["device_id"]} <= other_ids
        current_options = "Options: Current session"
        other_options = "Options: Other sessions"
        all_others = f"Remove all other sessions ({len(other_ids)})"
        reveal_settings_button(laptop, current_options, until, margin=145)
        laptop.focus_button(current_options)
        laptop.xdo("key", "Return")
        focused("Remove this device")
        laptop.xdo("key", "Up")
        focused(all_others)
        laptop.xdo("key", "Escape")
        focused(current_options)
        assert all_others not in json.loads(laptop.accessible_controls())
        laptop.xdo("key", "Down")
        focused("Remove this device")
        laptop.xdo("key", "End")
        focused(all_others)
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/current-options.png")
        laptop.xdo("key", "Return")
        until("all sessions despite inactive filter", lambda: session_ids(laptop, "Sign out: ") == other_ids)
        laptop.press_button("Cancel sign out")
        laptop.checkbox_bounds("Deselect session Archive")
        assert session_ids(laptop) == {archived["device_id"]} and other_sessions(laptop) == other_ids
        laptop.press_button("About inactive sessions")
        laptop.see("days")
        laptop.press_button("Back to sessions")
        laptop.button_bounds("Remove 1 session")
        scroll_settings(laptop, False)
        laptop.focus_button(f"View all unverified sessions ({len(other_ids)})")
        laptop.xdo("key", "Return")
        laptop.see("Desk")
        assert "Cancel selection" not in json.loads(laptop.accessible_controls())
        laptop.press_button("About unverified sessions")
        laptop.see("identity")
        assert any("their identity. Verify your current session before verifying others." in s
                   for s in json.loads(laptop.accessible_controls("--status")))
        laptop.press_button("Back to sessions")
        laptop.button_bounds("Show: Unverified")
        assert session_ids(laptop) == other_ids
        print("PASS: recommendations counted the other unverified devices and one inactive device. Each opened its matching list. Reading an explanation preserved selection; switching filters cleared it.", flush=True)
        laptop.press_checkbox("Select all shown")
        laptop.press_button("Cancel selection")
        laptop.checkbox_bounds("Select all shown")
        assert "Cancel selection" not in json.loads(laptop.accessible_controls())
        laptop.press_checkbox("Select all shown")
        laptop.checkbox_bounds("Deselect all")
        assert laptop.accessible_controls("--checked", "Deselect all").strip() == "true"
        assert f"{len(other_ids)} sessions selected" in json.loads(laptop.accessible_controls("--status"))
        laptop.xdo("key", "space")
        laptop.checkbox_bounds("Select all shown")
        laptop.xdo("key", "space")
        laptop.press_button(f"Remove {len(other_ids)} sessions")
        until("review lists all other IDs", lambda: session_ids(laptop, "Sign out: ") == other_ids)
        laptop.press_button("Cancel sign out")
        laptop.press_button("Cancel selection")
        laptop.filter_sessions("Inactive", "Unverified")
        scroll_settings(laptop, True)
        reveal_settings_button(laptop, other_options, until, margin=145)
        ox, oy, ow, oh = laptop.button_bounds(other_options)
        assert 140 <= oy < oy + oh <= 708, (ox, oy, ow, oh)
        laptop.xdo("mousemove", "--window", laptop.window, ox + ow // 2, oy + oh // 2, "click", 1)
        remove = f"Remove {len(other_ids)} sessions"
        focused(remove)
        assert all_others not in json.loads(laptop.accessible_controls())
        rx, ry, rw, rh = laptop.button_bounds(remove)
        assert 0 < rx < rx + rw <= 1120 and 0 < ry < ry + rh < 740, (rx, ry, rw, rh)
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/other-options.png")
        laptop.xdo("mousemove", "--window", laptop.window, rx + rw // 2, ry + rh // 2, "click", 1)
        until("confirming only reviewed devices", lambda: session_ids(laptop, "Sign out: ") == other_ids)
        late = new_session("Violet")["device_id"]
        laptop.xdo("mousemove", "--window", laptop.window, 560, 600, "click", "--repeat", 8, 5)
        laptop.click("password", 30)
        laptop.xdo("type", "chatrix-test-password")
        laptop.click("Confirm")
        alice.see("Homeserver")
        assert not (alice.data / "session.json").exists() and (laptop.data / "session.json").is_file()
        until("only newer login survived", lambda: other_sessions(laptop) == {late})
        laptop.press_button("Show all")
        laptop.checkbox_bounds("Select session Violet")
        print("PASS: Sign out all other sessions included Desk even under Inactive. Cancel preserved Archive's selection. Confirm revoked all reviewed IDs and kept the current session and the later Violet login.", flush=True)
        tied_sessions()
        laptop.press_button("Refresh sessions")
        positions = [laptop.button_bounds("Device details for " + name)[1]
                     for name in ("birch", "Érable", "Łan", "LARCH", "Walnut")]
        assert positions == sorted(set(positions)), positions
        print("PASS: tied sessions appeared in English name order: birch, Érable, Łan, ID-only LARCH, Walnut.", flush=True)
        def resize_sessions(size, choice, new_size):
            laptop.press_button("Back to settings")
            laptop.press_button("Appearance")
            laptop.press_button(f"Text size: {size} px")
            laptop.press_button(choice)
            laptop.button_bounds(f"Text size: {new_size} px")
            laptop.press_button("Back to settings")
            laptop.press_button("Sessions")
            laptop.button_bounds("Show: All")
        resize_sessions(16, "36", 36)
        laptop.xdo("windowsize", "--sync", laptop.window, 640, 480)
        def visible_trigger():
            x, y, w, h = laptop.button_bounds("Show: All")
            if x + w > 640:
                return
            if 140 <= y and y + h <= 448:
                return x + w // 2, y + h // 2
            laptop.xdo("mousemove", "--window", laptop.window, 330, 240, "click", 5 if y > 140 else 4)
        centre = until("visible Show: All at maximum text size", visible_trigger)
        laptop.xdo("mousemove", "--window", laptop.window, *centre, "click", 1)
        focused("All")
        laptop.xdo("key", "Return")
        focused("Show: All")
        laptop.xdo("key", "Return")
        focused("All")
        laptop.xdo("key", "End")
        focused("Inactive")
        def visible_option():
            x, y, w, h = laptop.button_bounds("Inactive")
            return x >= 0 and y >= 0 and x + w <= 640 and y + h <= 480
        until("last option visible at maximum text size", visible_option)
        laptop.run("import", "-window", laptop.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/large-filter.png")
        laptop.xdo("key", "Return")
        focused("Show: Inactive")
        laptop.xdo("windowsize", "--sync", laptop.window, 1120, 740)
        resize_sessions(36, "16 (default)", 16)
        print("PASS: End revealed Inactive at 640 × 480 with 36 px text. Enter applied it.", flush=True)
        session = laptop.session()
        whoami = Request(SERVER + "/_matrix/client/v3/account/whoami",
                         headers={"Authorization": "Bearer " + session["session"]["access_token"]})
        from identity_journey import scroll_settings
        scroll_settings(laptop, False)
        reveal_settings_button(laptop, "Device details for Lilac", until, margin=145)
        x, y, w, h = laptop.button_bounds("Device details for Lilac")
        laptop.xdo("mousemove", "--window", laptop.window, x + w//2, y + h//2, "click", 1)
        laptop.button_bounds("Hide details for Lilac")
        laptop.focus_button("Sign out")
        laptop.xdo("key", "Return")
        laptop.see("lose")
        assert not json.loads(laptop.accessible_controls("--tabs"))
        laptop.click("Cancel", buttons=True)
        with urlopen(whoami) as response:
            assert json.load(response)["device_id"] == second_id
        laptop.press_button("Sign out")
        laptop.click("Review", buttons=True)
        laptop.click("Enable", buttons=True)
        laptop.click("Copy", buttons=True)
        laptop.click("Continue", buttons=True)
        laptop.click("Enter", 28)
        laptop.xdo("key", "ctrl+v")
        laptop.click("password", 28)
        laptop.xdo("type", "chatrix-test-password")
        laptop.click("Use", buttons=True)
        laptop.see("active")
        laptop.click("Back", buttons=True)
        laptop.click("profile", buttons=True)
        laptop.see("username", buttons=True)
        scroll_settings(laptop, True)
        laptop.click("out", buttons=True)
        laptop.see("Confirm", buttons=True)
        assert not any(w["text"] == "Review" for w in laptop.words(True, enlarged=True))
        laptop.click("Confirm", buttons=True)
        laptop.see("Homeserver")
        until("signed-out device store removed", lambda: not (laptop.data / session["store"]).exists())
        try:
            with urlopen(whoami):
                raise AssertionError("signed-out device still authenticated")
        except HTTPError as error:
            assert error.code == 401
        print("PASS: current-session sign out warned about unrecoverable keys. Cancel kept the session. After recovery setup, confirming in My profile revoked the token and removed the local store.", flush=True)
        sys.exit(0)
    element_media = sys.argv[1:] == ["--element-media"]
    element_messages = sys.argv[1:] == ["--element-messages"]
    element_composer = sys.argv[1:] == ["--element-composer"]
    element_emoji = sys.argv[1:] == ["--element-emoji"]
    element_appearance = sys.argv[1:] == ["--element-appearance"]
    element_sidebar = sys.argv[1:] == ["--element-sidebar"]
    element_notifications = sys.argv[1:] == ["--element-notifications"]
    element_previews = sys.argv[1:] == ["--element-previews"]
    element_mjolnir = sys.argv[1:] == ["--element-mjolnir"]
    element_directory = sys.argv[1:] == ["--element-directory"]
    if element_media or element_messages or element_composer or element_appearance or element_sidebar or element_notifications or element_previews or element_mjolnir or element_emoji or element_directory:
        if element_directory:
            alice.click("Close", left=800)
            from picker_directory_journey import check_filters
            check_filters(alice, SERVER, until)
            def directory(device=alice):
                device.open_directory()
                device.press_button("Search public rooms")
                device.button_bounds("Garden Fern")
            def directory_names(device=alice):
                return {n for n in json.loads(device.accessible_controls()) if n.startswith("Garden ")}
            directory()
            assert directory_names() == {"Garden Fern"}
            alice.press_button("Network: Matrix")
            alice.press_button("Search Orchard bridge")
            until("only the bridge's published room", lambda: directory_names() == {"Garden Apple"})
            alice.press_button("Network: Orchard bridge")
            alice.press_button("Search Matrix")
            until("only the Matrix directory", lambda: directory_names() == {"Garden Fern"})
            print("PASS: the homeserver advertised Orchard bridge. Switching networks replaced the Matrix results with its application-service room and back.", flush=True)
        if element_emoji:
            alice.click("Close", left=800)
            alice.click("DM", left=70, right=438)
            alice.see("Garden", left=440)
            def petals(crop="300x565+485+94", device=alice):
                pixels = subprocess.check_output(["import", "-window", device.window, "-crop", crop,
                                                  "-depth", "8", "rgb:-"], env=device.env)
                return sum(r >= 249 and 166 <= g <= 178 and 45 <= b <= 57 for r,g,b in zip(pixels[::3], pixels[1::3], pixels[2::3]))
            large_petals = until("large sunflower in Chatrix", lambda: n if (n := petals()) > 100 else None)
            def open_emoji_thread():
                alice.open_room_threads()
                alice.click("Garden", left=800)
                alice.button_bounds("All threads", 800, 1120)
                alice.see("Send", left=800)
            open_emoji_thread()
            thread_crop = "300x555+812+85"
            thread_petals = until("large emoji-only reply in the thread panel",
                                  lambda: n if (n := petals(thread_crop)) > 100 else None)
        if element_mjolnir:
            from mjolnir_journey import create_personal, remove_personal
            create_personal(alice, SERVER, until)
        if element_previews:
            alice.click("DM", left=70, right=438)
            alice.see("Violet", left=440)
            violet, sienna = room_media_journey.VIOLET, room_media_journey.SIENNA
            until("both images displayed", lambda: alice.swatch(violet) and alice.swatch(sienna))
        if element_notifications:
            alice.press_button("Room info")
            alice.click_room_action("Room settings")
            alice.click("Notifications", buttons=True)
        if element_sidebar:
            from sidebar_journey import ALL, DEVICE, OUTSIDE, VIDEO, checkbox

            def click_square(name):
                x, y, _, h = alice.checkbox_bounds(name)
                alice.xdo("mousemove", "--window", alice.window, x + 10, y + h // 2, "click", 1)

            def sidebar_names(device=alice):
                controls = json.loads(device.accessible_controls())
                names = {"Outside space":"outside", "Workshop DM":"dm", "Encrypted workshop":"encrypted", "Studio":"studio"}
                return {short for name, short in names.items()
                        if any(label == name or label.startswith(name + ",") for label in controls)}
            def pick_group(name, hidden):
                alice.xdo("key", "ctrl+k")
                alice.button_bounds("Close room switcher")
                alice.xdo("type", hidden)
                until("no results for disabled group", lambda: "No matching rooms" in json.loads(alice.accessible_controls("--status")))
                assert "Open space " + hidden not in json.loads(alice.accessible_controls())
                alice.xdo("key", "ctrl+a", "type", name)
                alice.press_button("Open space " + name)
                until("selected " + name, lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
            pick_group("All rooms", "Home")
            until("All rooms includes DMs and space children", lambda: {"outside", "dm", "encrypted"} <= sidebar_names())
            alice.open_settings()
            alice.click("Sidebar")
            checkbox(alice, until, "Home", False)
            checkbox(alice, until, ALL, False, enabled=False)
            assert not alice.accessible_controls("--checked", VIDEO).strip()
            click_square(ALL)
            alice.focus_button("Back to chat")
            alice.xdo("key", "Tab")
            until("unchecked Home gets focus", lambda: "Home" in json.loads(alice.accessible_controls("--focused")))
            alice.xdo("key", "space")
            checkbox(alice, until, ALL, False)
            checkbox(alice, until, "Home", True, enabled=False)
            click_square("Home")
            alice.press_button("Back to chat")
            alice.press_button("Home")
            until("Home space selected", lambda:
                  json.loads((alice.data / alice.session()["store"] / "selection.json").read_text())["space"] == "home-space")
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            deployment = alice.config / "config.json"
            deployment.write_text(json.dumps({"features": {"feature_video_rooms": True}}))
            alice.start()
            alice.see("Studio")
            video = until("video room badge", lambda:
                          alice.accessible_controls("--image-bounds", "This room is a video room", "68", "440").strip())
            vx, vy, vw, vh = json.loads(video)
            assert (vx, vw, vh) == (112, 16, 16), video
            until("visible video icon", lambda: alice.text_ink((101,108,118), f"16x16+{vx}+{vy}"))
            try:
                until("Home contains ungrouped rooms and DMs", lambda: {"outside", "dm"} <= sidebar_names() and "encrypted" not in sidebar_names())
            except AssertionError:
                print("Sidebar names:", sidebar_names(), "Controls:", alice.accessible_controls(), flush=True)
                alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "home-list-failure.png"))
                raise
            alice.type_message("SidebarDraft", left=440)
            alice.open_settings()
            alice.press_button("Sidebar")
            checkbox(alice, until, VIDEO, False)
            assert "Group all private video rooms and conferences." in json.loads(alice.accessible_controls("--text"))
        peer = subprocess.Popen(["xvfb-run", "-a", "-s", "-screen 0 1280x900x24 -nolisten tcp",
                                 os.environ.get("PLAYWRIGHT_PYTHON", sys.executable),
                                 "scripts/capture-element.py", sys.argv[1].replace("--element-", "--")],
                                 env=dict(os.environ, CHATRIX_TEST_ROOM=alice.selected()) if element_mjolnir or element_emoji or element_previews else None)
        cleanup.callback(stop, peer)
        if element_directory:
            expected = {"Garden Fern", "Garden NSfW", "Garden Moss"}
            until("name and topic results appeared in the open directory", lambda: directory_names() == expected, timeout=90)
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button("Show NSFW content on this device: on")
            alice.press_button("Back to chat")
            until("device hides both matches", lambda: directory_names() == {"Garden Fern"})
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("Encrypted", left=440)
            directory()
            assert directory_names() == {"Garden Fern"}
            laptop = Desktop("laptop", root, cleanup)
            laptop.sign_in("alice")
            directory(laptop)
            until("second device follows account filter", lambda: directory_names(laptop) == expected)
            alice.open_settings()
            alice.press_button("Preferences")
            alice.button_bounds("Show NSFW content: on")
            alice.button_bounds("Show NSFW content on this device: off")
            alice.press_button("Use account directory filter")
            alice.press_button("Back to chat")
            until("device reset revealed both filtered rooms", lambda: directory_names() == expected)
            print("PASS: the directory filter hid room names and topics on one device across restart. Reset restored the account results in the open list.", flush=True)
            laptop.press_button("Back to rooms")
            laptop.xdo("key", "ctrl+k")
            laptop.button_bounds("Close room switcher")
            laptop.xdo("type", "Garden")
            laptop.press_button("Public rooms")
            laptop.press_button("Search public rooms")
            laptop.button_bounds("Join: Garden NSfW")
            laptop.button_bounds("Join: Garden Moss")
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            alice.press_button("Restore default directory filter")
            alice.press_button("Back to chat")
            until("restored public directory filter", lambda: directory_names() == {"Garden Fern"})
            until("second device picker followed account reset", lambda:
                  {n for n in json.loads(laptop.accessible_controls()) if n.startswith("Join: Garden ")} == {"Join: Garden Fern"})
            laptop.xdo("key", "Escape", "Escape")
            directory(laptop)
            assert directory_names(laptop) == {"Garden Fern"}
            assert peer.wait(timeout=50) == 0
            print("PASS: both clients filtered public room names and topics. The change reached the open list, survived restart and reset from Preferences.", flush=True)
            sys.exit(0)
        if element_emoji:
            until("Element disabled big emoji in Chatrix", lambda: 5 < petals() < large_petals // 2, timeout=90)
            until("Element's setting resized the open thread reply", lambda: 5 < petals(thread_crop) < thread_petals // 2)
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button("Enable big emoji in chat on this device: off")
            alice.press_button("Back to chat")
            until("device enlarged the room and thread emoji", lambda:
                  petals() >= large_petals * .9 and petals(thread_crop) >= thread_petals * .9)
            alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "emoji-device.png"))
            alice.press_button("Close")
            alice.type_message("PetalDraft", left=440)
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("PetalDraft", left=440)
            until("device emoji size after restart", lambda: petals() >= large_petals * .9)
            laptop = Desktop("laptop", root, cleanup)
            laptop.sign_in("alice")
            laptop.click("DM", left=70, right=438)
            laptop.see("Garden", left=440)
            until("second device kept the account size", lambda: 5 < petals(device=laptop) < large_petals // 2)
            alice.open_settings()
            alice.press_button("Preferences")
            alice.button_bounds("Enable big emoji in chat: off")
            alice.button_bounds("Enable big emoji in chat on this device: on")
            alice.press_button("Use account emoji size")
            alice.press_button("Back to chat")
            until("local reset restored small emoji", lambda: 5 < petals() < large_petals // 2)
            print("PASS: the device override enlarged room and thread emoji and survived restart. Another device kept small emoji. Reset restored the account size and kept the draft.", flush=True)
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            alice.press_button("Restore default emoji size")
            alice.press_button("Back to chat")
            until("restored sunflower size", lambda: petals() >= large_petals * .9)
            until("restored second device size", lambda: petals(device=laptop) >= large_petals * .9)
            open_emoji_thread()
            try:
                until("restored thread emoji size", lambda: petals(thread_crop) >= thread_petals * .9)
            except AssertionError:
                alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "thread-emoji-reset.png"))
                raise AssertionError(f"thread sunflower pixels before: {thread_petals}, after reset: {petals(thread_crop)}")
            assert peer.wait(timeout=45) == 0
            print("PASS: emoji size followed the account across clients and survived restart. Reset restored the original glyph size.", flush=True)
            alice.press_button("Close")
            alice.open_settings()
            alice.press_button("Preferences")
            alice.press_button("Developer mode: off")
            alice.press_button("Back to chat")
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            config = alice.config / "config.json"
            deployment = json.loads(config.read_text()) if config.exists() else {}
            deployment.setdefault("setting_defaults", {})["TextualBody.disableBigEmoji"] = True
            config.write_text(json.dumps(deployment))
            alice.start()
            alice.see("PetalDraft", left=440)
            until("deployment disabled large emoji", lambda: 5 < petals() < large_petals // 2)
            for value, expected in [("true", "true"), ("null", "false")]:
                alice.press_button("Quick settings")
                alice.press_button("Developer tools")
                alice.press_button("Settings explorer")
                alice.press_button("TextualBody.enableBigEmoji")
                alice.press_button("Edit Device")
                alice.click("JSON", dy=34)
                alice.xdo("key", "ctrl+a", "type", value)
                alice.press_button("Save setting value")
                until("explorer emoji size " + expected, lambda:
                      "Value: " + expected in json.loads(alice.accessible_controls("--status")))
                alice.press_button("Close")
                alice.see("PetalDraft", left=440)
                until("rendered explorer emoji size", lambda: petals() >= large_petals * .9
                      if expected == "true" else 5 < petals() < large_petals // 2)
                assert petals(device=laptop) >= large_petals * .9
            print("PASS: explorer true enlarged emoji above an inverse deployment default. Null restored small emoji on just that device.", flush=True)
            sys.exit(0)
        if element_composer:
            session = alice.session()["session"]
            account_url = SERVER + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/account_data/im.vector.web.settings"
            def suggestions_off():
                try:
                    with urlopen(Request(account_url, headers={"Authorization":"Bearer " + session["access_token"]})) as response:
                        return json.load(response).get("MessageComposerInput.dontSuggestEmoji") is True
                except HTTPError as e:
                    if e.code != 404: raise
            until("Element disabled emoji suggestions", suggestions_off, timeout=90)
            alice.click("Close", left=800)
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("Encrypted", left=440)
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            until("autoconversion enabled after restart", lambda: "Automatically replace plain text Emoji: on" in json.loads(alice.accessible_controls()))
            alice.press_button("Back to chat")
            def check_composer(expected):
                def copied():
                    alice.xdo("key", "ctrl+a", "ctrl+c")
                    return alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == expected
                until("copied draft: " + expected, copied)
                alice.xdo("key", "End")
            def composer_ready():
                until("send finished and draft cleared", lambda:
                      alice.accessible_controls("--can-press", "More message options").strip() == "true" and
                      alice.accessible_controls("--can-press", "Send message").strip() == "false")
                alice.button_bounds("Send message")
            alice.type_message("  Ivy  ", left=440)
            alice.see("Ivy", left=440)
            check_composer("  Ivy  ")
            alice.xdo("key", "ctrl+a", "bracketleft")
            def copied_selection():
                alice.xdo("key", "ctrl+c")
                return alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout
            until("wrapped selection remains selected", lambda: copied_selection() == "[Ivy]")
            alice.xdo("key", "bracketleft")
            check_composer("  Ivy  ")
            alice.xdo("key", "ctrl+a", "BackSpace")
            alice.type_message("Moss mixD ", left=440)
            alice.xdo("key", "Home", "Right", "Right", "Right", "Right", "Right")
            alice.xdo("type", ":-) ")
            check_composer("Moss 🙂 mixD ")
            alice.xdo("type", "<3")
            alice.xdo("key", "Return")
            alice.see("Moss", left=440)
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            alice.press_button("Restore default emoticon replacement")
            alice.press_button("Restore default selection wrapping")
            until("conversion off after reset", lambda: "Automatically replace plain text Emoji: off" in json.loads(alice.accessible_controls()))
            alice.press_button("Back to chat")
            alice.type_message("replace this", left=440)
            alice.xdo("key", "ctrl+a", "bracketleft")
            check_composer("[")
            alice.xdo("key", "ctrl+a", "BackSpace")
            alice.type_message("Literal :-) end :D", left=440)
            check_composer("Literal :-) end :D")
            alice.xdo("key", "Return")
            composer_ready()
            alice.send("Garden :sunflower")
            alice.see("Garden", left=440)
            until("literal shortcode in the timeline", lambda: any("sunflower" in w["text"] for w in alice.words()
                  if int(w["left"]) >= 440 and int(w["top"]) < 665))
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            alice.press_button("Use inherited emoji suggestions")
            until("suggestions on after reset", lambda: "Enable Emoji suggestions while typing: on" in json.loads(alice.accessible_controls()))
            alice.press_button("Back to chat")
            alice.type_message("Orchard :sunflower")
            alice.xdo("key", "Tab")
            alice.xdo("type", "blooms")
            alice.xdo("key", "Return")
            composer_ready()
            alice.type_message("Fern *spores*")
            alice.xdo("key", "ctrl+a", "ctrl+e", "Return")
            composer_ready()
            alice.type_message("Field guide")
            alice.xdo("key", "ctrl+a", "ctrl+shift+l")
            alice.xdo("type", "https://example.org/ferns")
            check_composer("[Field guide](https://example.org/ferns)")
            alice.xdo("key", "Return")
            composer_ready()
            alice.type_message("Under the canopy")
            alice.xdo("key", "shift+Return")
            alice.xdo("type", "New shoots")
            check_composer("Under the canopy\nNew shoots")
            alice.xdo("key", "ctrl+a", "ctrl+shift+period")
            check_composer("> Under the canopy\n> New shoots\n")
            alice.xdo("key", "Return")
            assert peer.wait(timeout=100) == 0
            sys.exit(0)
        if element_mjolnir:
            remove_personal(alice, until)
            assert peer.wait(timeout=45) == 0
            sys.exit(0)
        if element_previews:
            until("Element hid the peer's image", lambda: not alice.swatch(violet) and alice.swatch(sienna), timeout=90)
            alice.see("hidden", left=440)
            alice.xdo("key", "ctrl+comma")
            alice.click("Preferences")
            alice.click("Moderation")
            alice.click("private", buttons=True)
            alice.click("chat")
            until("peer's image displayed in an invite-only room", lambda: alice.swatch(violet))
            session, dm = alice.session()["session"], alice.selected()
            def api(path, body=None):
                with urlopen(Request(SERVER + "/_matrix/client/v3/" + path,
                                     None if body is None else json.dumps(body).encode(),
                                     {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                                     method="GET" if body is None else "PUT")) as response:
                    return json.load(response)
            event = room_media_journey.EVENT
            images = {item["content"]["body"]: item["event_id"] for item in
                      api("rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=30")["chunk"]
                      if item["content"].get("msgtype") == "m.image"}
            prefix = "user/" + quote(session["user_id"], safe="")
            room_data = prefix + "/rooms/" + quote(dm, safe="") + "/account_data/" + event
            room_media_journey.run(alice, Desktop("bob", root, cleanup), api, room_data,
                                   prefix + "/account_data/" + event, media_proxy, until)
            assert peer.wait(timeout=35) == 0
            api(room_data, {"org.example.keep":7})
            def preview_action(body, name):
                row = alice.see(body, left=440)
                alice.xdo("mousemove", "--window", alice.window, int(row["left"])+4, int(row["top"])+3, "click", 3)
                alice.click(name, left=440, buttons=True)
            preview_action("Violet", "Show")
            until("one peer image revealed", lambda: alice.swatch(violet))
            preview_action("Sienna", "Hide")
            until("own image hidden", lambda: not alice.swatch(sienna) and alice.swatch(violet))
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            until("per-event choices survived restart", lambda: alice.swatch(violet) and not alice.swatch(sienna))
            other = Desktop("other", root, cleanup)
            other.login("alice")
            other.click("DM", left=70, right=438)
            until("other device follows room policy", lambda: other.swatch(sienna) and not other.swatch(violet))
            preview_action("Sienna", "Use")
            # Restoring Sienna moves Violet when the message menu closes.
            until("both images visible before resetting Violet", lambda: alice.swatch(sienna) and alice.swatch(violet))
            preview_action("Violet", "Use")
            until("images follow inherited visibility again", lambda: alice.swatch(sienna) and not alice.swatch(violet))
            print("PASS: revealing a peer's image and hiding one's own persisted only on this device. Both messages returned to the room policy after reset.", flush=True)
            alice.enable_device_tools()
            choices = {images["Violet"]:True, images["Sienna"]:False}
            expected = json.dumps(choices, sort_keys=True, separators=(",", ":"))
            alice.edit_device_only("showMediaEventIds", choices, expected, invalid={"Violet":True}, error_word="keys")
            until("explorer choices replaced the inherited display", lambda: alice.swatch(violet) and not alice.swatch(sienna))
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            until("explorer choices survived restart", lambda: alice.swatch(violet) and not alice.swatch(sienna))
            assert other.swatch(sienna) and not other.swatch(violet)
            preview_action("Sienna", "Use")
            until("resetting one event kept the other", lambda: alice.swatch(violet) and alice.swatch(sienna))
            alice.edit_device_only("showMediaEventIds", None, "{}", invalid={images["Violet"]:1}, error_word="boolean")
            until("explorer reset restored the private-room rule", lambda: alice.swatch(sienna) and not alice.swatch(violet))
            print("PASS: showMediaEventIds validated IDs and booleans. Restart restored both choices only here. Resetting Sienna kept Violet visible. Clearing the map restored the account rule.", flush=True)
            session = alice.session()["session"]
            account_data = prefix + "/account_data/" + event
            keep = {"org.example.keep":{"nested":7}}
            api(account_data, {**api(account_data), **keep})
            scopes = ("Account", "Your account in this room")
            def policy(scope, value, global_rule, local_rule, invalid=None):
                def effective(rule):
                    return json.dumps(rule, separators=(",", ":"), sort_keys=True)
                alice.edit_setting("mediaPreviewConfig", scope, value, effective(global_rule), scopes,
                                   invalid, "private", expected_room=effective(local_rule))
            off = {"media_previews":"off", "invite_avatars":"off"}
            policy(scopes[0], off, off, off, {"invite_avatars":"private"})
            assert api(account_data) == {**keep, **off}
            local = {"media_previews":"on"}
            policy(scopes[1], local, off, {**off, **local})
            assert api(room_data) == {"org.example.keep":7, **local}
            until("both devices show the peer image in this room", lambda: alice.swatch(violet) and other.swatch(violet))
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            until("room policy survived restart", lambda: alice.swatch(violet))
            session = alice.session()["session"]
            policy(scopes[1], None, off, off)
            assert api(room_data) == {"org.example.keep":7}
            until("both devices inherit Off", lambda: not alice.swatch(violet) and not other.swatch(violet))
            on = {"media_previews":"on", "invite_avatars":"on"}
            policy(scopes[0], None, on, on)
            assert api(account_data) == keep
            until("default policy shows both images", lambda: alice.swatch(violet) and other.swatch(violet) and alice.swatch(sienna))
            print("PASS: mediaPreviewConfig applied the personal room override and inherited invite avatars. Both devices followed both resets. Nested account data and an unrelated room field survived.", flush=True)
            sys.exit(0)
        if element_notifications:
            def current_mode():
                words = alice.words()
                for i, row in enumerate(words):
                    if row["text"].lower().strip(":") == "setting" and i+1 < len(words):
                        return words[i+1]["text"]
            try:
                until("Element mute visible in open settings", lambda: current_mode() == "Mute", timeout=100)
            except AssertionError:
                alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-notifications-failure.png"))
                print("Room settings:", " ".join(r["text"] for r in alice.words()), flush=True)
                raise
            alice.click("chat")
            alice.all_rooms()
            alice.room_notification_menu("Encrypted", "Encrypted workshop")
            alice.see("Mute", left=70, right=438)
            alice.press_button("All messages")
            until("notification menu closed", lambda: "Back to room menu" not in json.loads(alice.accessible_controls()))
            alice.room_notification_menu("Encrypted", "Encrypted workshop")
            until("sidebar shows All as the current setting", lambda: alice.accessible_controls("--pressed", "All messages").strip() == "true")
            alice.press_button("Back to room menu")
            alice.click("Close", left=70, right=438, buttons=True)
            alice.send("Resonance")
            assert peer.wait(timeout=60) == 0
            sys.exit(0)
        if element_sidebar:
            def group_icon(name):
                x, y, w, h = alice.button_bounds(name)
                assert (w, h) == (44, 48), (name, w, h)
                until(name + " visible icon", lambda:
                      alice.color_area((128, 137, 148), f"18x18+{x+13}+{y+15}") > 15)
                return x, y

            checkbox(alice, until, VIDEO, True, timeout=90)
            checkbox(alice, until, "Home", True, enabled=False)
            checkbox(alice, until, ALL, True)
            checkbox(alice, until, DEVICE, True)
            checkbox(alice, until, OUTSIDE, False)
            vx, vy, _, vh = alice.checkbox_bounds(VIDEO)
            assert vx == 342 and vy + vh // 2 == 455
            assert alice.color_area((18, 154, 120), "20x20+342+445") > 250
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-sidebar-video.png")
            alice.press_button("Back to chat")
            alice.press_button("All chats")
            try:
                until("Home shows the space room after an Element save", lambda:
                      "encrypted" in sidebar_names() or peer.poll() is not None, timeout=90)
                assert "encrypted" in sidebar_names()
            except AssertionError:
                print("After Element save:", alice.accessible_controls(), flush=True)
                alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "home-sync-failure.png"))
                raise
            group_icon("Video")
            pick_group("Video rooms and conferences", "All rooms")
            until("only call rooms in Video", lambda: "studio" in sidebar_names() and
                  {"outside", "encrypted", "dm"}.isdisjoint(sidebar_names()))
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            until("selected Video group restored", lambda: "studio" in sidebar_names() and
                  {"outside", "encrypted", "dm"}.isdisjoint(sidebar_names()))
            x, y, w, h = alice.button_bounds("All chats")
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
            alice.press_button("Show all rooms in Home: on")
            until("Home context choice saved", lambda:
                  "Show all rooms in Home: on" not in json.loads(alice.accessible_controls())
                  and "Home" in json.loads(alice.accessible_controls()))
            until("right-clicking Home kept the Video group selected", lambda: "studio" in sidebar_names()
                  and {"outside", "encrypted", "dm"}.isdisjoint(sidebar_names()))
            alice.see("SidebarDraft", left=440)
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            try:
                until("Preferences shows the saved Home choice", lambda:
                      "Show all rooms in Home: off" in json.loads(alice.accessible_controls()))
            except AssertionError:
                print("Preferences controls:", alice.accessible_controls(), flush=True)
                raise
            alice.press_button("Back to settings")
            alice.press_button("Sidebar")
            checkbox(alice, until, ALL, False)
            click_square(OUTSIDE)
            checkbox(alice, until, OUTSIDE, True)
            alice.press_checkbox(VIDEO)
            checkbox(alice, until, VIDEO, False)
            alice.press_button("Back to chat")
            group_icon("Other")
            pick_group("Rooms outside of a space", "Video rooms and conferences")
            until("outside rooms exclude DMs and space children", lambda: "outside" in sidebar_names()
                  and {"dm", "encrypted"}.isdisjoint(sidebar_names()))
            print("PASS: Ctrl+K followed the enabled All rooms, Video and Other groups and hid disabled groups.", flush=True)
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.button_bounds("Other")
            until("outside group survived restart", lambda: "outside" in sidebar_names() and "dm" not in sidebar_names())
            x, y = group_icon("Other")
            until("selected Other outline", lambda:
                  alice.color_area((236, 237, 239), f"40x40+{x+2}+{y+4}") > 180)
            alice.press_button("Expand spaces")
            assert alice.button_bounds("Other")[2] > 44
            alice.press_button("Collapse spaces")
            group_icon("Other")
            alice.press_button("Home")
            until("Home shows DMs and rooms outside spaces", lambda: {"outside", "dm"} <= sidebar_names()
                  and "encrypted" not in sidebar_names())
            assert peer.wait(timeout=45) == 0
            session = alice.session()["session"]
            url = SERVER + "/_matrix/client/v3/user/" + quote(session["user_id"], safe="") + "/account_data/im.vector.web.settings"
            with urlopen(Request(url, headers={"Authorization": "Bearer " + session["access_token"]})) as response:
                settings = json.load(response)
            assert settings["unrelated"] == "keep"
            assert settings["Spaces.enabledMetaSpaces"] == {"home-space": True, "custom-space": True,
                                                            "orphans-space": True, "video-rooms-space": False}
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            deployment.write_text(json.dumps({"features":{"feature_video_rooms":True}, "setting_defaults":{"Spaces.allRoomsInHome":True},
                                              "element_call":{"guest_spa_url":"https://guest.example/"}}))
            alice.start()
            until("account choice still hides the space child", lambda: {"outside", "dm"} <= sidebar_names() and "encrypted" not in sidebar_names())
            alice.open_settings()
            alice.press_button("Sidebar")
            checkbox(alice, until, DEVICE, False)
            assert ("Group all private video rooms and conferences. In conferences you can invite people outside of matrix."
                    in json.loads(alice.accessible_controls("--text")))
            click_square(DEVICE)
            checkbox(alice, until, DEVICE, True)
            alice.button_bounds("Use account rooms in Home")
            checkbox(alice, until, ALL, False)
            alice.press_button("Restore default rooms in Home")
            checkbox(alice, until, ALL, True)
            alice.focus_button("Back to chat")
            alice.xdo("key", "Tab")
            until("Show all rooms focused", lambda: ALL in json.loads(alice.accessible_controls("--focused")))
            alice.xdo("key", "space")
            checkbox(alice, until, ALL, False)
            checkbox(alice, until, DEVICE, True)
            alice.button_bounds("Use account rooms in Home")
            alice.press_button("Back to chat")
            until("device includes the space child", lambda: "encrypted" in sidebar_names())
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.button_bounds("All chats")
            until("space child still visible", lambda: "encrypted" in sidebar_names())
            alice.see("SidebarDraft", left=440)
            laptop = Desktop("laptop", root, cleanup)
            laptop.sign_in("alice")
            laptop.press_button("Home")
            until("other device follows the account", lambda: {"outside", "dm"} <= sidebar_names(laptop)
                  and "encrypted" not in sidebar_names(laptop))
            x, y, w, h = alice.button_bounds("All chats")
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
            alice.button_bounds("Show all rooms in Home for this account: off")
            alice.xdo("key", "Escape")
            alice.open_settings()
            alice.press_button("Preferences")
            alice.button_bounds("Show all rooms in Home: off")
            alice.button_bounds("Show all rooms in Home on this device: on")
            alice.press_button("Use account rooms in Home")
            alice.press_button("Back to chat")
            alice.button_bounds("Home")
            until("device reset removed the space child", lambda: "encrypted" not in sidebar_names())
            print("PASS: a Sidebar override kept the space child in All chats across restart. The other device and the Home menu showed the account choice. Preferences reset restored Home and kept the draft.", flush=True)
            alice.xdo("key", "ctrl+comma")
            alice.press_button("Preferences")
            alice.press_button("Restore default rooms in Home")
            alice.press_button("Back to chat")
            until("deployment default restores the space child", lambda: "encrypted" in sidebar_names())
            with urlopen(Request(url, headers={"Authorization": "Bearer " + session["access_token"]})) as response:
                reset = json.load(response)
            assert reset == {key:value for key, value in settings.items() if key != "Spaces.allRoomsInHome"}
            print("PASS: all Sidebar controls, call-room filtering, prerequisite visibility, restart and unrelated settings", flush=True)
            alice.enable_device_tools()
            groups = "Spaces.enabledMetaSpaces"
            def edit_groups(scope, value, effective, invalid=None):
                alice.edit_setting(groups, scope, value, json.dumps(effective, separators=(",", ":"), sort_keys=True),
                                   invalid=invalid, error_word="boolean")
            def rail(app):
                return {"Home", "All chats", "Other", "Video"} & set(json.loads(app.accessible_controls()))
            def stored_groups():
                headers = {"Authorization":"Bearer " + alice.session()["session"]["access_token"]}
                with urlopen(Request(url, headers=headers)) as response:
                    return json.load(response)
            local = {"orphans-space":True}
            edit_groups("Device", local, local, invalid={"home-space":"no"})
            until("device hides Home", lambda: rail(alice) == {"Other"})
            alice.press_button("All")
            until("All still includes space children without Home", lambda: "encrypted" in sidebar_names())
            alice.press_button("Other")
            until("outside rooms including Studio", lambda: sidebar_names() == {"outside", "studio"})
            assert rail(laptop) == {"Home", "Other"} and stored_groups() == reset
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            deployment.write_text(json.dumps({"features":{"feature_video_rooms":True},
                "setting_defaults":{"Spaces.allRoomsInHome":True, groups:{"video-rooms-space":True}}}))
            alice.start()
            alice.button_bounds("Other")
            until("other group retained", lambda: sidebar_names() == {"outside", "studio"})
            alice.see("SidebarDraft", left=440)
            alice.open_settings()
            alice.press_button("Sidebar")
            alice.button_bounds("Use account sidebar groups")
            checkbox(alice, until, "Home", True, enabled=False)
            checkbox(alice, until, OUTSIDE, True)
            alice.press_checkbox(OUTSIDE)
            checkbox(alice, until, OUTSIDE, False)
            alice.press_button("Back to chat")
            until("account hides Other on laptop", lambda: rail(laptop) == {"Home"})
            assert rail(alice) == {"Other"} and stored_groups()[groups]["custom-space"]
            print("PASS: a device group list hid Home across restart. Sidebar changed the account on the other device while preserving the custom group and the local selection.", flush=True)
            edit_groups("Account", {"home-space":True, "video-rooms-space":True}, local)
            assert stored_groups()[groups] == {"home-space":True, "video-rooms-space":True}
            edit_groups("Device", None, {"home-space":True, "video-rooms-space":True})
            until("reset selects Home", lambda: rail(alice) == {"All chats", "Video"} and "encrypted" in sidebar_names())
            assert rail(laptop) == {"Home"}
            edit_groups("Account", None, {"video-rooms-space":True})
            until("deployment groups restored", lambda: rail(alice) == {"Video"})
            assert stored_groups() == {k:v for k,v in reset.items() if k != groups}
            alice.open_settings()
            alice.press_button("Sidebar")
            checkbox(alice, until, ALL, True, enabled=False)
            click_square("Home")
            checkbox(alice, until, ALL, True)
            alice.press_button("Back to chat")
            until("Home and inherited Video", lambda: rail(alice) == {"All chats", "Video"})
            assert stored_groups()[groups] == {"home-space":True, "video-rooms-space":True}
            edit_groups("Device", {}, {})
            until("empty device map hides every group", lambda: not rail(alice))
            alice.open_settings()
            alice.press_button("Sidebar")
            alice.press_button("Use account sidebar groups")
            alice.press_button("Back to chat")
            until("Sidebar reset restored both groups", lambda: rail(alice) == {"All chats", "Video"})
            alice.see("SidebarDraft", left=440)
            print("PASS: independent JSON resets restored account and deployment groups. Enabling Home kept the configured Video group. The laptop without video rooms showed only Home.", flush=True)
            sys.exit(0)
        if element_appearance:
            alice.click("Close", left=800)
            fern = (72, 135, 102)
            try:
                until("normal image size in Chatrix", lambda: 55000 < alice.color_area(fern) < 69000, timeout=90)
            except AssertionError:
                alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-image-size-failure.png"))
                raise
            alice.send("Measured")
            until("larger image after changing Element settings", lambda: alice.color_area(fern) > 130000)
            alice.run("import", "-window", alice.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-large-image.png"))
            alice.open_settings()
            alice.click("Appearance")
            alice.click("Default")
            alice.click("chat")
            until("image returned to normal", lambda: 55000 < alice.color_area(fern) < 69000)
            def bubbles():
                return alice.color_area((38, 40, 45), "675x590+440+65")
            normal = bubbles()
            alice.open_settings()
            alice.click("Appearance")
            alice.click("Bubbles")
            alice.click("chat")
            until("bubble drawn behind Alice's image", lambda: bubbles() > normal + 1000)
            alice.enable_device_tools()
            alice.edit_setting("Images.size", "Device", "large", "large")
            until("device enlarged the image", lambda: alice.color_area(fern) > 130000)
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            until("bubble layout restored", lambda: bubbles() > normal + 1000)
            until("device image size restored", lambda: alice.color_area(fern) > 130000)
            alice.open_settings()
            alice.press_button("Appearance")
            alice.button_bounds("✓ Default")
            alice.button_bounds("Use account image size")
            alice.press_button("Back to chat")
            alice.open_settings()
            alice.click("Appearance")
            alice.click("IRC")
            alice.click("chat")
            until("IRC time column", lambda: len(clocks(alice)) >= 2 and irc_clocks(alice))
            alice.open_settings()
            alice.click("Appearance")
            alice.click("Modern")
            alice.click("chat")
            alice.send("Restored")
            assert peer.wait(timeout=60) == 0
            alice.open_settings()
            alice.press_button("Appearance")
            alice.press_button("Use account image size")
            alice.press_button("Back to chat")
            until("account image size restored", lambda: 55000 < alice.color_area(fern) < 69000)
            print("PASS: after restart, Chatrix displayed a large image while Element and the account row still showed Default. Resetting the device restored the normal image.", flush=True)
            alice.type_room_draft("FernDraft")
            alice.edit_setting("layout", "Account", "irc", "group")
            alice.edit_setting("layout", "Device", None, "irc")
            until("account IRC after device reset", lambda: len(clocks(alice)) >= 2 and irc_clocks(alice))
            alice.edit_setting("layout", "Account", None, "group")
            alice.see("FernDraft", left=440)
            print("PASS: the local Modern layout took priority over account IRC. Clearing the device revealed the IRC clock and clearing the account restored Modern with the draft intact.", flush=True)
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            (alice.config / "config.json").write_text(json.dumps({"setting_defaults": {"Images.size": "large"}}))
            alice.start()
            until("explicit normal size survived larger deployment default", lambda: 55000 < alice.color_area(fern) < 69000)
            alice.xdo("key", "ctrl+comma")
            alice.click("Appearance")
            alice.click("deployment")
            alice.click("chat")
            until("image inherited larger deployment size", lambda: alice.color_area(fern) > 130000)
            print("PASS: the explicit Default choice followed the account across restart. Removing that override enlarged the image to the deployment size.", flush=True)
            alice.edit_setting("Images.size", "Device", "normal", "normal")
            until("small device override", lambda: 55000 < alice.color_area(fern) < 69000)
            alice.open_settings()
            alice.press_button("Appearance")
            alice.press_button("Reset device appearance")
            alice.press_button("Back to chat")
            until("device reset restores deployment image size", lambda: alice.color_area(fern) > 130000)
            alice.see("FernDraft", left=440)
            print("PASS: Reset device appearance removed the local image override, restored the deployment's large image and kept FernDraft.", flush=True)
            sys.exit(0)
        if element_messages:
            until("Element opened the encrypted workshop", lambda:
                  (Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "element-room.png").exists(), timeout=90)
            alice.see("Petals", left=440, right=800)
            def spoiler_words():
                return {w["text"] for w in alice.words() if 440 < int(w["left"]) < 800}
            alice.press_button("Reveal spoiler 1: Bloom")
            alice.see("Crocus", left=440, right=800)
            assert "Damson" not in spoiler_words()
            alice.press_button("Hide spoiler 1: Bloom")
            alice.press_button("Reveal spoiler 2: Fruit")
            alice.see("Damson", left=440, right=800)
            assert "Crocus" not in spoiler_words()
            alice.press_button("Hide spoiler 2: Fruit")
            print("PASS: Element's two spoilers kept their reasons and the surrounding text. Revealing either left the other hidden.", flush=True)
            for word, color in [("Goldenrod", (250, 193, 72)), ("Orchid", (238, 132, 243)), ("Aster", (250, 193, 72))]:
                until("Element's color on " + word, lambda: alice.word_ink(word, color, 440, 800))
            print("PASS: Chatrix rendered Element's gold bold text, orchid inner span and gold text after the inner span.", flush=True)
            alice.see("Maple")
            alice.type_message("Present")
            alice.xdo("key", "ctrl+a", "ctrl+b", "Return")
            alice.see("Present", left=440)
            alice.type_message("This Willow")
            alice.xdo("key", "ctrl+i", "ctrl+End", "Return")
            alice.see("Willow", left=440)
            alice.type_message("PlainOak")
            alice.xdo("key", "ctrl+a", "ctrl+i", "ctrl+i")
            alice.press_button("Send message")
            until("PlainOak in the timeline", lambda: any(
                w["text"] == "PlainOak" and int(w["left"]) > 440 and int(w["top"]) < 655 for w in alice.words()))
            alice.open_settings()
            alice.click("Preferences")
            alice.press_button("Enable Markdown: on")
            until("Markdown disabled", lambda: "Enable Markdown: off" in json.loads(alice.accessible_controls()))
            alice.press_button("Back to chat")
            alice.xdo("key", "alt+F4")
            assert alice.app.wait(timeout=15) == 0
            alice.start()
            alice.see("PlainOak", left=440, right=800)
            alice.send("**Literal**")
            alice.see("**Literal**", left=440)
            alice.send("/rainbow Gardenia")
            alice.see("Gardenia", left=440, right=800)
            alice.type_message("/html <strong>Dogwood</strong>", left=440)
            alice.press_button("Send message")
            def stable_edit():
                # Typing and receipt updates can move Birch between OCR and AT-SPI reads.
                marker = alice.edit_marker(440, 800)
                row = alice.see("Birch", left=440, right=800)
                if marker == alice.edit_marker(440, 800):
                    return row, marker
            row, (x, y, w, h) = until("stable Birch edit", stable_edit)
            print("Chatrix edited marker:", (x, y, w, h), flush=True)
            assert 4 <= x - int(row["left"]) - int(row["width"]) < 12 and abs(y + h // 2 - int(row["top"]) - 6) < 6, (row, x, y, w, h)
            assert not any(r["text"] == "Maple" for r in alice.words())
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            try:
                original = alice.see("Maple", left=240, right=450)
                close = alice.button_bounds("Close message edits")
                assert close[0] == 892 and abs(close[1] - 278) < 4 and close[2:] == [28, 28], close
                assert abs(int(original["left"]) - 306) < 3, original
                assert alice.text_ink((255, 76, 85), "140x55+295+358")
                assert alice.text_ink((26, 169, 123), "140x55+295+358")
                print("Chatrix history close and original:", close, original, flush=True)
            finally:
                alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-edits.png")
            alice.xdo("key", "Escape")
            until("closed message history", lambda: "Close message edits" not in json.loads(alice.accessible_controls()))
            print("PASS: the inline marker opened Element's encrypted Birch edit with the Maple original. Escape closed the history.", flush=True)
            def birch_action(label, action):
                # The pin banner repeats the body. Track the edited event by
                # its inline marker as the banner and notice move the timeline.
                def hover():
                    x, y, _, h = alice.edit_marker(440, 800)
                    assert y > 128, (x, y)
                    alice.xdo("mousemove", "--window", alice.window, x - 36, y + h // 2)
                    if label not in json.loads(alice.accessible_controls()):
                        return False
                    # The receipt can move the text again. Enter the toolbar's
                    # hover area and check the same event before clicking.
                    bounds = alice.button_bounds(action, 440, 800)
                    bx, by, w, h = bounds
                    alice.xdo("mousemove", "--window", alice.window, bx + w // 2, by + h // 2)
                    # The typing indicator can disappear under the pointer,
                    # moving this same button down by a full row.
                    return (label in json.loads(alice.accessible_controls()) and
                            json.loads(alice.accessible_controls("--bounds", action, "440", "800") or "null") == bounds)
                try:
                    until("Birch toolbar with " + label, hover)
                finally:
                    alice.run("import", "-window", alice.window,
                              os.environ["CHATRIX_TEST_ARTIFACTS"] + "/birch-" + label + ".png")
                alice.xdo("click", 1)
            birch_action("Pin", "Pin")
            alice.press_button("Confirm Pin")
            until("pin saved", lambda: "Confirm Pin" not in json.loads(alice.accessible_controls()))
            def pinned_badge(left, right):
                bounds = until("pinned message badge", lambda:
                               alice.accessible_controls("--status-bounds", "Pinned message", str(left), str(right)).strip())
                x, y, w, h = json.loads(bounds)
                assert 110 <= w <= 140 and h == 26, bounds
                return x, y
            pinned_badge(440, 800)
            banner = alice.button_bounds("View the pinned message in the timeline and the newest pinned message here")
            assert banner[1] == 64 and banner[3] == 63, banner
            alice.button_bounds("Go to pinned message")
            birch_action("Unpin", "Reply in thread")
            options = alice.button_bounds("Thread options")
            assert options[0] == 1036 and options[1] in (17, 18) and options[2:] == [28, 28], options
            alice.see("Birch", left=800)
            assert alice.accessible_controls("--can-press", "Send").strip() == "false"
            alice.xdo("type", "Branch")
            branch = alice.see("Branch", left=800)
            send = alice.button_bounds("Send", 800, 1120)
            emoji = alice.button_bounds("Choose thread emoji")
            more = alice.button_bounds("More thread reply options")
            print("Chatrix thread draft, Send, emoji and menu:", branch, send, emoji, more, flush=True)
            assert abs(int(branch["left"]) - 809) <= 2 and abs(send[1] + send[3] / 2 - emoji[1] - 13) <= 1, (branch, send, emoji)
            assert emoji[1:] == more[1:] and more[0] - emoji[0] == 32 and more[2:] == [26, 26]
            alice.composer_menu(thread=True)
            alice.button_bounds("Attach a file to thread")
            alice.close_composer_menu()
            assert alice.accessible_controls("--can-press", "Send").strip() == "true"
            alice.xdo("mousemove", "--window", alice.window, send[0] + send[2] // 2, send[1] + send[3] // 2, "click", 1)
            leaf = alice.see("Leaflet", left=800)
            pin_x, pin_y = pinned_badge(800, 1120)
            x, y, w, h = alice.edit_marker(800, 1120)
            assert 895 < x < 930 and y < pin_y, (x, y, w, h, pin_y)
            assert pin_x == 865 and int(alice.see("Birch", left=800)["top"]) < pin_y < int(leaf["top"])
            print("PASS: Birch showed a 26 px Pinned message badge in the room and under the root in the thread.", flush=True)
            assert 0 < alice.button_bounds("Send", 800, 1120)[1] - int(leaf["top"]) < 65, leaf
            alice.see("Today", left=800)
            alice.xdo("mousemove", "--window", alice.window, 1050, 32, "click", 1)
            copy_link = alice.button_bounds("Copy link to thread")
            assert abs(copy_link[0] - 874) <= 3 and abs(copy_link[1] - 85) <= 2, copy_link
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-thread-options.png")
            alice.xdo("mousemove", "--window", alice.window, 910, 32, "click", 1)
            until("outside click closed thread options", lambda: "View in room" not in json.loads(alice.accessible_controls()))
            print("PASS: Reply in thread opened Birch and focused its composer. Element received Branch and replied with Leaflet.", flush=True)
            x, y, _, h = alice.edit_marker(800, 1120)
            alice.xdo("mousemove", "--window", alice.window, x - 30, y + h // 2)
            x, y, w, h = alice.button_bounds("Options", 800, 1120)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            items = [alice.button_bounds(label, 800, 1040) for label in
                     ("View in room", "Forward", "Share", "Report", "View source", "Remove")]
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-thread-root-menu.png")
            print("Chatrix thread root menu:", (x, y, w, h), items, flush=True)
            assert all(abs(left + width - (x + w - 17)) <= 2 and 38 <= height <= 39
                       for left, top, width, height in items)
            assert all(38 <= b[1] - a[1] <= 40 for a, b in zip(items, items[1:]))
            assert abs(items[-1][1] + items[-1][3] - y) <= 2
            assert alice.edit_marker(800, 1120)[1] > y + h
            left, top, width, height = items[0]
            alice.xdo("mousemove", "--window", alice.window, left + width // 2, top + height // 2, "click", 1)
            def birch_highlighted():
                _, y, _, _ = alice.edit_marker(440, 800)
                return alice.color_area((38, 40, 45), f"60x10+665+{y}") > 500
            until("Birch highlighted in the room", birch_highlighted)
            alice.see("Leaflet", left=800)
            print("PASS: View in room highlighted Birch and kept its replies open.", flush=True)
            alice.type_message("/rainbowme sprouts!", left=800)
            alice.xdo("key", "Return")
            until("rainbow emote on the thread summary", lambda:
                  any(label.startswith("Open thread:") and "sprouts!" in label
                      for label in json.loads(alice.accessible_controls())))
            alice.type_message("/spoiler Elderberry <Bud>", left=800)
            alice.xdo("key", "Return")
            try:
                alice.press_button("Reveal spoiler")
            except AssertionError:
                alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/thread-spoiler.png")
                print("Thread controls:", alice.accessible_controls(), flush=True)
                raise
            alice.see("Elderberry", left=800)
            assert all("Elderberry" not in label for label in json.loads(alice.accessible_controls())
                       if label.startswith("Open thread:"))
            alice.type_message("Blossom", left=800)
            alice.xdo("key", "Return")
            alice.see("Blossom", left=800)
            row = alice.see("Branch", left=800)
            alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 3,
                      int(row["top"]) + 4)
            x, y, w, h = alice.button_bounds("Options", 800, 1120)
            alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
            x, y, w, h = alice.button_bounds("Forward", 800, 1120)
            controls = set(json.loads(alice.accessible_controls()))
            assert {"Share", "View source", "Remove"} <= controls
            assert {"View in room", "Report", "Copy link"}.isdisjoint(controls)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-thread-reply-menu.png")
            alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
            close = alice.button_bounds("Close Forward")
            send = alice.button_bounds("Send: Encrypted workshop")
            print("Chatrix Forward close and first Send:", close, send, flush=True)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-forward-dialog.png")
            assert close == [816, 58, 28, 28] and send[0] == 732 and send[2:] == [74, 32], (close, send)
            assert abs(send[1] - 284.5) <= 2, send
            alice.xdo("type", "Encrypted")
            until("filtered out Workshop DM", lambda: "Send: Workshop DM" not in json.loads(alice.accessible_controls()))
            x, y, w, h = alice.button_bounds("Clear search")
            alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
            alice.button_bounds("Send: Workshop DM")
            print("PASS: Clear search restored Workshop DM and kept the Branch preview open.", flush=True)
            alice.press_button("Send: Workshop DM")
            alice.button_bounds("Queued: Workshop DM")
            alice.press_button("Close Forward")
            until("closed forward dialog", lambda: "Close Forward" not in json.loads(alice.accessible_controls()))
            alice.press_button("Close")
            until("room composer expanded after closing the thread", lambda:
                  json.loads(alice.accessible_controls("--bounds", "Send message") or "[0]")[0] > 800)
            assert alice.selected() == ROOM
            alice.composer_menu()
            x, y, w, h = alice.button_bounds("Create poll", 440, 1120)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            for placeholder, text in [("Question", "Orchard"), ("First", "Plum"), ("Second", "Apricot")]:
                alice.click(placeholder, left=440)
                alice.xdo("type", text)
            alice.press_button("Post poll")
            row = alice.see("Orchard", left=440)
            alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 5)
            x, y, w, h = alice.button_bounds("Pin", 440, 1120)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            alice.press_button("Confirm Pin")
            alice.press_button("View all")
            x, y, w, h = alice.button_bounds("Option 1, Plum", 800, 1120)
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
            alice.button_bounds("Option 1, Plum, selected, 1 vote", 800, 1120)
            until("Element's encrypted response in the pinned poll", lambda:
                  alice.accessible_controls("--bounds", "Option 2, Apricot, 1 vote", "800", "1120").strip(), timeout=65)
            print("Chatrix pin poll option:", (x, y, w, h), flush=True)
            assert (x, w, h) == (865, 229, 54) and abs(y - 247.5) <= 2, (x, y, w, h)
            alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-pin-poll.png")
            print("PASS: Chatrix pinned Orchard from its toolbar and counted Element's encrypted Apricot vote beside Plum.", flush=True)
            x, y, w, h = alice.edit_marker(800, 1120)
            assert 900 <= x <= 915 and 106 <= y <= 112, (x, y, w, h)
            alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
            alice.button_bounds("Close message edits")
            alice.see("Maple", left=240, right=480)
            # The deleted and inserted words touch, so OCR can join them.
            assert alice.text_ink((255, 76, 85), "44x22+306+378")
            assert alice.text_ink((26, 169, 123), "36x22+352+378")
            alice.xdo("key", "Escape")
            alice.button_bounds("Close list")
            print("PASS: the pinned Birch marker opened the original encrypted Maple message and returned to the pin list.", flush=True)
            assert peer.wait(timeout=70) == 0
            alice.click("DM", left=70, right=438)
            alice.see("Branch", left=440)
            for layout, left, top, send_y in [("Bubbles", 652, 167, 275), ("IRC", 450, 137, 238)]:
                alice.open_settings()
                alice.press_button("Appearance")
                alice.press_button(layout)
                alice.button_bounds("✓ " + layout)
                alice.press_button("Back to chat")
                row = alice.see("Branch", left=440)
                alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
                alice.press_button("Forward")
                alice.xdo("mousemove", "--window", alice.window, 100, 400)
                # The poll response can put Encrypted workshop ahead of the DM.
                send = min((alice.button_bounds("Send: " + name) for name in ("Workshop DM", "Encrypted workshop")),
                           key=lambda bounds: bounds[1])
                alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-forward-" + layout + ".png")
                text = alice.see("Branch", left=left - 30, right=left + 30)
                print("Chatrix Forward", layout, text, send, flush=True)
                assert abs(int(text["left"]) - left) <= 5 and abs(int(text["top"]) - top) <= 4, text
                assert abs(send[1] - send_y) <= 2, send
                if layout == "Bubbles":
                    assert alice.color_area((0, 37, 19), "124x40+640+153") > 3500
                alice.xdo("key", "Escape")
                until("closed Forward", lambda: "Close Forward" not in json.loads(alice.accessible_controls()))
            print("PASS: Forward put Branch in an outgoing bubble and then beside the IRC sender column.", flush=True)
            sys.exit(0)
        def received_from_element():
            assert peer.poll() is None, "Element exited before sending the image"
            return alice.swatch((113, 70, 164))
        until("Element's decrypted indigo image", received_from_element, timeout=90)
        alice.run("import", "-window", alice.window,
                  str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-received-indigo.png"))
    else:
        bob = Desktop("bob", root, cleanup)
        bob.login()
    if sys.argv[1:] == ["--location"]:
        alice.click("Close", left=800)
        bob.click("Close", left=800)
        alice.type_message("WorkshopDraft")
        alice.focus_button("More message options")
        alice.xdo("key", "Return")
        until("first composer action focused", lambda: "Stickers" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Up")
        until("composer options wrapped", lambda: "Current location" in json.loads(alice.accessible_controls("--focused")))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/composer-options.png")
        alice.xdo("key", "Escape")
        until("closed composer menu", lambda: "Voice message" not in json.loads(alice.accessible_controls()))
        alice.see("WorkshopDraft", left=440)
        alice.composer_menu()
        alice.press_button("Location pin")
        alice.click("Latitude", left=440)
        alice.xdo("type", "95, -0.127")
        alice.click("Post", buttons=True)
        alice.see("range")
        alice.click("Optional", dy=-40, left=440)
        alice.xdo("key", "ctrl+a")
        alice.xdo("type", "51.507, -0.127")
        alice.click("Optional")
        alice.xdo("type", "Sundial")
        alice.click("Post", buttons=True)
        bob.see("Sundial", left=440)
        opened = root / "opened-map"
        assert not opened.exists()
        # The typing strip moves the map link when Alice's draft goes idle.
        until("typing stopped before clicking the map", lambda:
              not any("is typing" in label for label in json.loads(bob.accessible_controls("--status"))))
        bob.see("map", left=440)
        bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-received-pin.png"))
        bob.click("map", left=440)
        url = until("pin opened in the map handler", lambda: opened.exists() and opened.read_text().strip())
        assert url == "https://www.openstreetmap.org/?mlat=51.507&mlon=-0.127#map=16/51.507/-0.127", url
        opened.unlink()
        pin = bob.see("Sundial", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(pin["left"]) + 4, int(pin["top"]) + 4, "click", 3)
        bob.press_button("Open in OpenStreetMap")
        until("location menu opened the same coordinates", lambda: opened.exists() and opened.read_text().strip() == url)
        alice.see("WorkshopDraft", left=440)
        print("PASS: Chatrix rejected a latitude outside ±90, delivered a labelled encrypted pin, and opened the peer's map at the chosen coordinates. Sharing kept the room draft.", flush=True)
        mode, events = root / "location-mode", root / "location-events"
        def open_location():
            alice.composer_menu()
            alice.press_button("Current location")
            alice.see("Locate")
        def has_fix(desktop):
            text = " ".join(r["text"] for r in desktop.words())
            return "48.125" in text and "11.625" in text
        open_location()
        alice.click("Cancel")
        assert events.read_text().splitlines() == ["ready"]
        mode.write_text("wait")
        open_location()
        alice.click("Locate")
        until("location requested", lambda: "start wait" in events.read_text())
        alice.click("Cancel")
        until("portal released after cancelling lookup", lambda: "disconnect" in events.read_text())
        mode.write_text("deny")
        open_location()
        alice.click("Locate")
        alice.see("permission")
        mode.write_text("allow")
        alice.click("Locate")
        until("location ready for review", lambda: has_fix(alice))
        assert events.read_text().count("close") == 2
        alice.click("Cancel")
        alice.see("WorkshopDraft", left=440)
        assert not has_fix(bob)
        open_location()
        alice.click("Locate")
        until("fresh location ready for review", lambda: has_fix(alice))
        alice.click("Post")
        until("reviewed location in the recipient's room", lambda: has_fix(bob))
        alice.see("WorkshopDraft", left=440)
        print("PASS: the device location form requested permission only after Locate. It handled denial, ignored a different session's coordinates, closed the location session before review, and sent the reviewed location to the encrypted room.", flush=True)
        bob.composer_menu()
        until("voice recorder available without location sharing", lambda: "Voice message" in json.loads(bob.accessible_controls()))
        assert not {"Current location", "Location pin"}.intersection(json.loads(bob.accessible_controls()))
        bob.press_button("Voice message")
        bob.see("Record")
        bob.click("Cancel")
        bob.see("Sundial", left=440)
        print("PASS: disabling location sharing removed both sending choices. The peer could still open a received pin and open the voice recorder.", flush=True)
        bob.click("DM", left=70, right=438)
        bob.see("Welcome", left=440)
        dm = bob.selected()
        def forward_location(word):
            row = alice.see(word, left=440)
            alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
            alice.press_button("Forward")
            alice.button_bounds("Send: Workshop DM")
            words = " ".join(w["text"] for w in alice.words(region=(300, 820), enlarged=True)
                             if 150 <= int(w["top"]) < 240)
            if word == "My":
                assert "My location" not in words and "48.125" in words and "11.625" in words, words
            else:
                assert "Sundial" in words, words
            alice.xdo("type", "workshop dm")
            alice.press_button("Send: Workshop DM")
            alice.button_bounds("Queued: Workshop DM")
            alice.press_button("Close Forward")
            alice.see("WorkshopDraft", left=440)
            assert alice.selected() == ROOM
        forward_location("Sundial")
        bob.see("Sundial", left=440)
        forward_location("My")
        until("forwarded device location arrived", lambda: has_fix(bob))
        url = SERVER + "/_matrix/client/v3/rooms/" + quote(dm, safe="") + "/messages?dir=b&limit=10"
        with urlopen(Request(url, headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"]})) as response:
            locations = [e["content"] for e in json.load(response)["chunk"] if e["content"].get("msgtype") == "m.location"]
        assert len(locations) == 2, locations
        device, pin = locations
        assert all(c["org.matrix.msc3488.asset"]["type"] == "m.pin" and "m.relates_to" not in c for c in locations)
        assert pin["org.matrix.msc3488.location"]["description"] == "Sundial"
        assert device["geo_uri"] == "geo:48.125,11.625" and "My location" not in json.dumps(device), device
        assert "description" not in device["org.matrix.msc3488.location"]
        print("PASS: Forward kept the Sundial pin label. The device location arrived as a static pin at the same coordinates without the original sender's description.", flush=True)
        sys.exit(0)
    if sys.argv[1:] == ["--video"]:
        sample = root / "Harbour.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=320x240:d=6:r=12",
                        "-f", "lavfi", "-i", "color=yellow:s=320x240:d=30:r=12",
                        "-f", "lavfi", "-i", "sine=frequency=755:duration=36", "-filter_complex",
                        "[0:v][1:v]concat=n=2:v=1:a=0[clip]", "-map", "[clip]", "-map", "2:a",
                        "-c:v", "libx264", "-g", "12", str(sample)], check=True)
        bob.click("Close", left=800)
        alice.click_attachment()
        alice.pick_file(sample)
        until("selected clip shows its blue poster", lambda: alice.swatch((0, 0, 254)))
        alice.send("HarbourLights")
        bob.see("HarbourLights", left=440)
        until("decrypted poster in the recipient's timeline", lambda: bob.color_area((0, 0, 254)) > 20000)
        bob.see("video", left=440)
        def player():
            return bob.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix video$", check=False).stdout.strip()
        assert not player()
        bob.click("Play", left=440)
        window = until("mpv opened the decrypted clip", player)
        def frame():
            pixels = subprocess.check_output(["import", "-window", window, "-resize", "1x1!", "-depth", "8",
                                              "rgb:-"], env=bob.env)
            return tuple(pixels[:3])
        until("blue opening frame", lambda: frame()[2] > 200)
        bob.xdo("windowactivate", "--sync", window, "key", "space", "Right", "Right")
        until("sought to the yellow frame while paused", lambda: min(frame()[:2]) > 200)
        bob.run("import", "-window", window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-video-frame.png"))
        bob.xdo("windowactivate", "--sync", bob.window)
        bob.click("DM", left=70, right=438)
        until("the old room's player closed", lambda: not player())
        print("PASS: the received video waited for Play. mpv showed the original blue frame, sought to yellow while paused and closed on room change.", flush=True)
        from video_autoplay_journey import run
        run(bob, SERVER, player, sample, until)
        sys.exit(0)
    if sys.argv[1:] == ["--audio"]:
        from notification_journeys import recorded_tone
        sample = root / "Chime.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=625:duration=8", str(sample)], check=True)
        bob.click("Close", left=800)
        bob.audio_capture.unlink(missing_ok=True)
        alice.click_attachment()
        alice.pick_file(sample)
        alice.button_bounds("Remove attachment")
        alice.send("Bluebell")
        bob.see("Bluebell", left=440)
        bob.see("Play", left=440)
        bob.press_button("View sender profile: alice")
        bob.button_bounds("Send message to alice")
        bob.press_button("Close profile")
        bob.button_bounds("Play audio: Chime.wav")
        assert not bob.audio_capture.exists()
        print("PASS: opening Alice's profile from her audio message left the recording silent.", flush=True)
        bob.click("Play", left=440)
        def timers():
            return json.loads(bob.accessible_controls("--timers"))
        until("audio clock advanced within the decoded eight seconds", lambda:
              any(re.fullmatch(r"0:0[1-7] / 0:08", value) for value in timers()))
        bob.xdo("key", "space")
        bob.see("Resume", left=440)
        paused_clock = timers()
        # Isolate the clock so OCR doesn't merge it with a timestamp or seek bar.
        x, y, w, h = json.loads(bob.accessible_controls("--timer-bounds", paused_clock[0]))
        clock = Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "paused-clock.png"
        bob.run("import", "-window", bob.window, "-crop", f"{w}x{h}+{x}+{y}", str(clock))
        image = subprocess.check_output(["convert", str(clock), "-resize", "400%", "-colorspace", "gray",
                                         "-auto-level", "-negate", "-bordercolor", "white", "-border", "16", "png:-"])
        text = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "7", "-c", "tessedit_char_whitelist=0123456789:/"],
                              input=image, capture_output=True, check=True).stdout.decode().strip()
        assert text == paused_clock[0].replace(" ", ""), (text, paused_clock, clock)
        time.sleep(1.1)
        assert timers() == paused_clock
        bob.xdo("key", "space")
        bob.see("Pause", left=440)
        bob.see("Play", left=440)
        until("decrypted attachment played the original tone", lambda: recorded_tone(bob.audio_capture, 625))
        bob.click("Play", left=440)
        bob.click("Pause", left=440)
        bob.click("DM", left=70, right=438)
        bob.see("Welcome", left=440)
        bob.all_rooms()
        bob.click("Encrypted", left=70, right=438)
        bob.see("Bluebell", left=440)
        bob.see("Play", left=440)
        print("PASS: encrypted audio stayed silent on receipt, paused and resumed, played the sender's tone, and stopped on room change.", flush=True)
        from audio_seek_journey import run as seek_audio
        seek_audio(alice, bob, root, until)
        broken = root / "Broken.wav"
        broken.write_bytes(b"not audio")
        alice.click_attachment()
        alice.pick_file(broken)
        alice.button_bounds("Remove attachment")
        alice.send("Damaged")
        bob.press_button("Play audio: Broken.wav")
        bob.see("unsupported", left=440)
        bob.click("Retry", left=440)
        bob.see("unsupported", left=440)
        bob.press_button("Play audio: Chime.wav")
        bob.press_button("Pause audio: Chime.wav")
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        print("PASS: a bad recording showed a decoder error and a retry action. Another recording still played and the window closed while paused.", flush=True)
        from voice_position_journey import run
        run(SERVER, root, alice, bob, lambda: Desktop("laptop", root, cleanup), until)
        sys.exit(0)
    if element_media or sys.argv[1:] == ["--attachments"]:
        sample = root / "ochre.png"
        subprocess.run(["convert", "-size", "720x400", "xc:#b75d29", "-fill", "#20bf60",
                        "-draw", "rectangle 220,130 259,169", str(sample)], check=True)
        alice.click_attachment()
        alice.pick_file(sample)
        until("selected picture preview", lambda: alice.swatch((183, 93, 41)))
        alice.send("Ochre")
        if element_media:
            until("Element decrypted the ochre thumbnail", lambda:
                  (Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "element-received-ochre.png").exists(), timeout=95)
            alice.click("DM", left=70, right=438)
            alice.see("Hibiscus", left=440)
            assert not alice.swatch((204, 66, 113))
            def sticker_menu():
                label = alice.see("Hibiscus", left=440)
                alice.xdo("mousemove", "--window", alice.window, int(label["left"]) + 5, int(label["top"]) + 4, "click", 3)
                return any(w["text"] == "Forward" for w in alice.words(True))
            until("sticker actions", sticker_menu)
            alice.click("Show", left=440)
            until("sticker loaded after enabling the preview", lambda: alice.swatch((204, 66, 113)))
            # Hit the rendered sticker, whose description is now a tooltip.
            pixels = subprocess.check_output(["import", "-window", alice.window, "-depth", "8", "rgb:-"], env=alice.env)
            index = pixels.index(bytes((204, 66, 113)) * 4) // 3
            y, x = divmod(index, 1120)
            alice.xdo("mousemove", "--window", alice.window, x + 3, y + 3, "click", 3)
            alice.click("Forward", left=440)
            alice.button_bounds("Close Forward")
            alice.xdo("type", "Encrypted workshop")
            alice.press_button("Send: Encrypted workshop")
            alice.button_bounds("Queued: Encrypted workshop", 440, 1120)
            alice.press_button("Close Forward")
            alice.all_rooms()
            alice.click("Encrypted", left=70, right=438)
            alice.see("voice", left=440)
            alice.click("Play", left=440)
            from notification_journeys import recorded_tone
            until("heard Element's microphone tone", lambda: recorded_tone(alice.audio_capture, 810))
            alice.send("Heard")
            def open_recorder():
                alice.composer_menu()
                x, y, w, h = alice.button_bounds("Voice message")
                alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
                alice.see("microphone")
            open_recorder()
            alice.click("Start")
            alice.click("Cancel")
            open_recorder()
            alice.click("Start")
            until("microphone recorded two seconds", lambda: any(re.fullmatch(r"0:0[2-9]", w["text"]) for w in alice.words()))
            alice.click("Stop")
            alice.click("Listen")
            until("review played the microphone tone", lambda: recorded_tone(alice.audio_capture, 725))
            alice.click("Use")
            alice.button_bounds("Remove attachment")
            alice.press_button("Send message")
            until("voice left the composer before attaching the video",
                  lambda: "Remove attachment" not in json.loads(alice.accessible_controls()))
            video = root / "Cobalt.webm"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=480x270:d=5:r=12",
                            "-c:v", "libvpx", str(video)], check=True)
            alice.click_attachment()
            alice.pick_file(video)
            until("sender's video poster", lambda: any(alice.swatch((0, 0, b)) for b in (253, 254, 255)))
            alice.send("Cobalt")
            assert peer.wait(timeout=100) == 0
        else:
            bob.see("Ochre")
            until("decrypted image shown in Bob's timeline", lambda: bob.swatch((183, 93, 41)))
            bob.type_message("GalleryDraft", left=440)
            bob.xdo("key", "Home")
            bob.press_button("Open image: Ochre")
            until("image viewer", lambda: "Download image" in json.loads(bob.accessible_controls()))
            until("full-size decrypted image", lambda: bob.color_area((183, 93, 41), "1120x600+0+85") > 100000)
            from image_viewer_journey import zoom_and_pan
            zoom_and_pan(bob, until)
            bob.xdo("key", "ctrl+s")
            bob.pick_file(None, save=True)
            until("cancel kept the viewer open", lambda: "Close image" in json.loads(bob.accessible_controls()))
            saved = root / "viewer-ochre.png"
            bob.xdo("key", "ctrl+s")
            bob.pick_file(saved, save=True)
            until("viewer saved the original image", lambda: saved.exists() and saved.read_bytes() == sample.read_bytes())
            bob.xdo("key", "Escape")
            bob.see("ABGalleryDraft", left=440)
            bob.xdo("type", "C")
            bob.see("ABCGalleryDraft", left=440)
            print("PASS: Ctrl+S cancelled once, then saved the original encrypted attachment byte for byte. Close, the backdrop and Escape each returned typing to the same draft caret.", flush=True)
            def download(label, original):
                def open_download():
                    caption = bob.see(label, left=440)
                    bob.xdo("mousemove", "--window", bob.window, int(caption["left"])+4, int(caption["top"])+4, "click", 3)
                    bob.button_bounds("Copy link")
                    bob.press_button("Download")
                destination = root / ("received-" + original.name)
                open_download()
                bob.pick_file(None, save=True)
                until("returned to the message", lambda: not any(w["text"] == "Forward" for w in bob.words(True, enlarged=True)))
                assert not destination.exists()
                caption = bob.see(label, left=440)
                bob.media_tool(int(caption["left"]) + 4, int(caption["top"]) + 4, "Download", can_hide=original == sample)
                bob.pick_file(destination, save=True)
                until("saved the original decrypted bytes", lambda: destination.exists() and destination.read_bytes() == original.read_bytes())
            download("Ochre", sample)
            document = root / "Seedling.txt"
            document.write_text("Download the original file, including its trailing newline.\n")
            alice.type_message("Nettle")
            alice.xdo("key", "ctrl+shift+u")
            alice.pick_file(None)
            alice.see("Nettle", left=440)
            alice.xdo("key", "ctrl+shift+u")
            alice.pick_file(document)
            alice.see("Seedling.txt", left=440)
            alice.xdo("key", "Return")
            download("Nettle", document)
            print("PASS: cancelled and then saved both an encrypted image and a captioned file on the receiver. Both downloads matched the sender's original bytes.", flush=True)
            bob.press_button("Room info")
            bob.click("Files", left=800)
            bob.see("Nettle", left=800)
            bob.see("Ochre", left=800)
            alice.click_attachment()
            alice.pick_file(document)
            alice.see("Seedling.txt", left=440)
            alice.send("Hawthorn")
            bob.see("Hawthorn", left=800)
            bob.click("DM", left=70, right=438)
            bob.press_button("Room info")
            bob.press_button("Files")
            until("empty DM gallery", lambda:
                  "No files visible in this room" in json.loads(bob.accessible_controls("--status")))
            back = bob.button_bounds("Back to room info", 800, 1120)
            close = bob.button_bounds("Close", 800, 1120)
            assert back[0] == 817 and close[0] == 1076 and back[1:] == close[1:], (back, close)
            assert back[1] in (17, 18) and back[2:] == [28, 28], back
            bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/empty-files.png")
            bob.press_button("Back to room info")
            bob.press_button("Files")
            assert not any(w["text"] == "Hawthorn" for w in bob.words())
            alice.all_rooms()
            alice.press_button("Outside space")
            alice.press_button("Room info")
            alice.click("Files", left=800)
            alice.see("swatch", left=800)
            alice.press_button("Open image from Files: Workshop swatch")
            alice.press_button("View image in room")
            alice.see("swatch", left=440, right=800)
            print("PASS: Files listed decrypted attachments, received a new file live, cleared on room switch and found an older image beyond 65 messages.", flush=True)
            alice.click("Encrypted", left=70, right=438)
            until("encrypted room restored", lambda: alice.selected() == ROOM)
            alice.see("Hawthorn", left=440, right=800)
            alice.drop_file(sample)
            alice.click("Remove", left=440, right=800)
            until("dropped draft removed", lambda: not any(w["text"] == "ochre.png" and 440 < int(w["left"]) < 800 for w in alice.words()))
            alice.drop_file(sample)
            bob.click("Encrypted", left=70, right=438)
            alice.send("Marigold")
            bob.see("Marigold", left=800)
            print("PASS: dropped a file from another app, discarded it, dropped it again and sent the captioned image to the receiver's Files panel.", flush=True)
            alice.type_message("Copper")
            subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(sample)], env=alice.env, check=True)
            alice.xdo("key", "ctrl+v")
            alice.see("clipboard.png", left=440, right=800)
            alice.see("Copper", left=440, right=800)
            subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"leaf", env=alice.env, check=True)
            alice.xdo("key", "ctrl+v")
            alice.see("Copperleaf", left=440, right=800)
            alice.xdo("key", "Return")
            bob.see("Copperleaf", left=800)
            print("PASS: pasting an image kept the caption in the composer. Pasting text extended the caption; sending delivered the image to the peer's Files panel.", flush=True)
            subprocess.run(["xclip", "-selection", "clipboard", "-t", "text/uri-list", "-i"],
                           input=(document.as_uri() + "\r\n").encode(), env=alice.env, check=True)
            alice.type_message("Paper")
            alice.xdo("key", "ctrl+v")
            alice.see("Seedling.txt", left=440, right=800)
            alice.xdo("key", "Return")
            bob.see("Paper", left=800)
            print("PASS: pasting the file manager's URI list attached the file, and its caption appeared in the recipient's gallery.", flush=True)
            levels_url = SERVER + "/_matrix/client/v3/rooms/" + quote(ROOM, safe="") + "/state/m.room.power_levels"
            def powers(content=None):
                headers = {"Authorization":"Bearer " + alice.session()["session"]["access_token"], "Content-Type":"application/json"}
                with urlopen(Request(levels_url, headers=headers, method="GET" if content is None else "PUT",
                                     data=None if content is None else json.dumps(content).encode())) as response:
                    return json.load(response)
            original = powers()
            def restrict_posting():
                powers({**original, "events":{**original["events"], "m.room.encrypted":50}})
                until("Bob lost posting permission", lambda: "You do not have permission to post to this room"
                      in json.loads(bob.accessible_controls("--status")))
            for action, button in (("Voice message", "Start recording"), ("Current location", "Locate me")):
                bob.composer_menu()
                bob.press_button(action)
                bob.button_bounds(button)
                restrict_posting()
                assert button not in json.loads(bob.accessible_controls())
                powers(original)
                bob.see("ABCGalleryDraft", left=440, right=800)
            print("PASS: revoking posting permission closed the voice recorder and location form. Restoring it brought back the caption.", flush=True)
            bob.click_attachment()
            bob.pick_file(document)
            bob.button_bounds("Remove attachment")
            bob.click_attachment()
            until("second file picker opened", lambda: bob.xdo("getactivewindow").stdout.strip() != bob.window)
            restrict_posting()
            bob.pick_file(sample)
            subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(sample)], env=bob.env, check=True)
            bob.xdo("key", "ctrl+v")
            powers(original)
            bob.see("Seedling.txt", left=440, right=800)
            bob.see("ABCGalleryDraft", left=440, right=800)
            bob.press_button("Remove attachment")
            print("PASS: a file picker opened before the role change and an image pasted while read-only both left the original file and caption intact.", flush=True)
        print("PASS: native file picker, preview, caption and encrypted image displayed in a second window", flush=True)
        sys.exit(0)
    until("Matrix room image", lambda: alice.swatch((237, 74, 163)))
    until("Matrix member avatar", lambda: alice.swatch((42, 191, 206)))
    print("PASS: authenticated room and member thumbnails rendered their fixture colors", flush=True)
    alice.click("Close", left=800)
    alice.type_room_draft("Draft")
    alice.see("Draft", left=440)
    x, y, w, h = json.loads(alice.accessible_controls("--bounds", "Room info"))
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.button_bounds("Favourite", 800, 1120)
    alice.click("Close", left=800)
    until("room info closed", lambda: "Favourite" not in json.loads(alice.accessible_controls()))
    alice.xdo("type", " preserved")
    alice.xdo("key", "Return")
    bob.see("preserved")
    alice.open_room_people()
    print("PASS: room info closed with the composer draft and keyboard focus intact", flush=True)
    alice.open_member("bob")
    alice.xdo("mousemove", "--window", alice.window, 944, 540, "click", "--repeat", 12, 5)
    x, y, w, h = alice.button_bounds("Save contact")
    alice.xdo("mousemove", "--window", alice.window, x+w//2, y-26, "click", 1)
    alice.xdo("type", "Juniper")
    alice.xdo("key", "Return")
    alice.button_bounds("Remove contact")
    alice.press_button("Back to People")
    until("saved member label", lambda: any(r["text"] == "Juniper" for r in alice.words(True, True)))
    assert not any(row["text"] == "Juniper" for row in bob.words())
    alice.click("Lab", right=68)
    until("space hides rooms outside it", lambda: not any(r["text"] == "Outside" for r in alice.words()))
    alice.all_rooms()
    alice.see("Outside")
    row = alice.see("Outside")
    alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    alice.press_button("Favourite Outside space")
    def room_names():
        return {r["text"] for r in alice.words() if 68 <= int(r["left"]) < 440}
    alice.click("Favourites")
    until("favourites collapsed", lambda: "Outside" not in room_names() and "Encrypted" in room_names())
    alice.click("Favourites")
    until("favourite room restored", lambda: "Outside" in room_names())
    print("PASS: favouriting a room moved it into the collapsible Favourites section", flush=True)
    container = os.environ.get("CHATRIX_TEST_CONTAINER")
    if container:
        subprocess.run(["docker", "pause", container], check=True, stdout=subprocess.DEVNULL)
    try:
        alice.send("Cinnamon")
        if container:
            alice.see("Cinnamon")
            alice.see("Sending", buttons=True)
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
    alice.press_button("Load earlier messages")
    # Scroll the timeline itself, away from the live tail.
    def scroll_to_history():
        alice.xdo("mousemove", "--window", alice.window, 500, 360, "click", "--repeat", 10, 4)
        words = {r["text"] for r in alice.words() if 440 <= int(r["left"]) < 930}
        return "Archive" in words and "Newest" not in words
    until("older page", scroll_to_history)
    alice.press_button("Load earlier messages")
    assert "Newest" not in {r["text"] for r in alice.words() if 440 <= int(r["left"]) < 930}
    def reached_start():
        alice.xdo("mousemove", "--window", alice.window, 500, 360, "click", "--repeat", 2, 4)
        return any(r["text"].lower() == "created" for r in alice.words() if int(r["left"]) >= 440)
    try:
        until("start of room history", reached_start)
        assert "Load earlier messages" not in json.loads(alice.accessible_controls())
    except AssertionError:
        alice.run("import", "-window", alice.window,
                  str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "chatrix-room-history.png"))
        raise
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
    room_view = next(n for n in layout["children"] if n["id"] == "room-view")
    room_view["children"].pop()  # omit the optional members panel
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
    assert alice.corner() == "101317", "saved theme changed on restart"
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
    room_view["children"].append({"id":"members","type":"block","size":{"px":190},"content":{"mod":"members"}})
    layout_path.write_text(json.dumps(layout))
    alice.see("Members")
    alice.open_member("Juniper")
    alice.click_room_action("Remove contact")
    until("contact removed", lambda: "Remove contact" not in json.loads(alice.accessible_controls()))
    alice.press_button("Close profile")
    alice.open_member("bob")
    alice.press_button("Close profile")
    print("PASS: private contact label survived restart; removing it preserved the room and Bob's profile", flush=True)
    headers["Authorization"] = "Bearer " + bob.session()["session"]["access_token"]
    with urlopen(Request(room_url + "/leave", b"{}", headers, method="POST")):
        pass
    until("live member removal", lambda: not any(r["text"].lower() == "bob" for r in alice.words(True, True)))
    print("PASS: server-rejected send marked failed; leaving the room updated the live members panel", flush=True)
    bob.open_settings()
    bob.see("settings")
    bob.xdo("mousemove", "--window", bob.window, 560, 600, "click", "--repeat", 8, 5)
    bob.click("out", buttons=True)
    bob.click("Confirm", buttons=True)
    bob.see("Homeserver")
    assert not (bob.data / "session.json").exists()
    print("PASS: app-owned account settings signed the device out", flush=True)

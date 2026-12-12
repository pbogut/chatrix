"""Use pins older than the initial room timeline, including the native file chooser."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


NOTE = b"Uncached note\n\x00\xff"


def seed(server, token, room, api):
    def upload(data, mime):
        with urlopen(Request(server + "/_matrix/media/v3/upload", data,
                             {"Authorization":"Bearer " + token, "Content-Type":mime})) as response:
            return json.load(response)["content_uri"]

    def tone(hz):
        data = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                                        f"sine=frequency={hz}:duration=9", "-c:a", "libopus", "-f", "ogg", "-"])
        return upload(data, "audio/ogg")

    base = "rooms/" + quote(room, safe="")
    def send(name, kind, url, mime, **extra):
        return api("PUT", base + "/send/m.room.message/" + name,
                   {"body":name, "msgtype":kind, "url":url, "info":{"mimetype":mime}, **extra}, token)["event_id"]
    sound = send("Bell.ogg", "m.audio", tone(625), "audio/ogg", info={"mimetype":"audio/ogg", "duration":9000})
    voice = send("Garden.ogg", "m.audio", tone(455), "audio/ogg", **{
        "org.matrix.msc1767.audio":{"duration":9000, "waveform":[400, 900]}, "org.matrix.msc3245.voice":{}})
    note = send("Note.bin", "m.file", upload(NOTE, "application/octet-stream"), "application/octet-stream")
    poster = subprocess.check_output(["convert", "-size", "320x240", "xc:#3650ab", "png:-"])
    clip = subprocess.check_output(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=yellow:s=320x240:d=20:r=12",
                                    "-f", "lavfi", "-i", "sine=frequency=755:duration=20",
                                    "-c:v", "libvpx", "-c:a", "libopus", "-f", "webm", "-"])
    video = send("Bay.webm", "m.video", upload(clip, "video/webm"), "video/webm",
                 info={"w":320, "h":240, "mimetype":"video/webm", "thumbnail_url":upload(poster, "image/png")})
    api("PUT", base + "/state/m.room.pinned_events", {"pinned":[sound, voice, video, note]}, token)


def run(app, server, root, until):
    from notification_journeys import recorded_tone
    from voice_position_journey import waveform_heights, waveform_pixels

    app.all_rooms()
    app.press_button("Outside space")
    app.see("Newest", left=440)
    app.type_message("MediaDraft")
    app.press_button("View all")
    def click(label):
        x, y, w, h = app.button_bounds(label, 800, 1120)
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    app.button_bounds("Play audio: Bell.ogg", 800, 1120)
    idle = waveform_pixels(app, until, "Garden.ogg")
    heights = waveform_heights(idle)
    assert all(abs(height - (12 if i < 20 else 26)) <= 2 for i, height in enumerate(heights)), heights
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "pin-media.png"))
    assert not app.audio_capture.exists()
    click("Play audio: Bell.ogg")
    try:
        app.button_bounds("Pause audio: Bell.ogg", 800, 1120)
        until("pin audio clock advanced", lambda:
              any(t in ("0:01 / 0:09", "0:02 / 0:09") for t in json.loads(app.accessible_controls("--timers"))))
    except AssertionError:
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/pin-audio-failure.png")
        raise
    click("Pause audio: Bell.ogg")
    app.focus_button("Resume audio: Bell.ogg")
    app.xdo("key", "Right")
    until("pin audio sought forward", lambda: any(t.startswith(("0:06", "0:07")) for t in json.loads(app.accessible_controls("--timers"))))
    app.xdo("key", "Return")
    until("pin audio reproduced Bell", lambda: recorded_tone(app.audio_capture, 625))
    app.button_bounds("Play audio: Bell.ogg")
    print("PASS: the pinned audio clock advanced, paused, sought five seconds and played the 625 Hz tone.", flush=True)
    app.audio_capture.unlink(missing_ok=True)
    click("Play voice message: Garden.ogg")
    app.button_bounds("Pause voice message: Garden.ogg")
    app.press_button("Close list")
    app.press_button("View all")
    click("Pause voice message: Garden.ogg")
    app.button_bounds("Resume voice message: Garden.ogg")
    click("Resume voice message: Garden.ogg")
    until("pin voice reproduced Garden", lambda: recorded_tone(app.audio_capture, 455))
    print("PASS: the pinned voice waveform matched both amplitudes. Reopening the list preserved playback and the 455 Hz recording.", flush=True)
    click("Download Note.bin")
    saved = root / "Saved.bin"
    app.pick_file(saved, save=True)
    until("original bytes saved", lambda: saved.exists() and saved.read_bytes() == NOTE)
    app.see("Newest", left=440, right=800)
    app.see("MediaDraft", left=440, right=800)
    print("PASS: the native picker saved the exact pinned file while the timeline stayed on Newest and kept MediaDraft.", flush=True)

    base = server + "/_matrix/client/v3/rooms/" + quote(app.selected(), safe="")
    headers = {"Authorization":"Bearer " + app.session()["session"]["access_token"], "Content-Type":"application/json"}
    pins = base + "/state/m.room.pinned_events"
    with urlopen(Request(pins, headers=headers)) as response:
        ids = json.load(response)["pinned"]
    video_id, note_id = ids[-2:]
    def content(event):
        with urlopen(Request(base + "/event/" + quote(event, safe=""), headers=headers)) as response:
            return json.load(response)["content"]
    def replace_pins(events):
        with urlopen(Request(pins, json.dumps({"pinned":events}).encode(), headers, method="PUT")) as response:
            assert json.load(response)["event_id"]
    click("Download Note.bin")
    until("save dialog opened", lambda: app.xdo("getactivewindow").stdout.strip() not in ("", app.window))
    replace_pins(ids[:-1])
    until("file left the pin panel", lambda: "Download Note.bin" not in json.loads(app.accessible_controls()))
    stale = root / "Stale.bin"
    app.pick_file(stale, save=True)
    app.see("changed", left=800)
    assert "attachment changed" in app.accessible_controls("--status")
    assert not stale.exists()
    app.see("MediaDraft", left=440, right=800)
    print("PASS: unpinning the old file while the chooser was open prevented a stale save and kept MediaDraft.", flush=True)

    replace_pins([note_id])
    app.button_bounds("Download Note.bin", 800, 1120)
    original = content(note_id)
    personal = app.config / "mods/forward"
    shutil.copytree(app.config / "shipped/mods/forward", personal)
    dialog = personal / "main.js"
    dialog.write_text(dialog.read_text().replace('t("Close Forward")', '"Close personal Forward"'))
    app.press_button("Open menu")
    app.press_button("Forward")
    app.button_bounds("Close personal Forward")
    assert "attachment changed" not in app.accessible_controls("--status")
    app.xdo("key", "ctrl+a", "type", "Workshop DM")
    app.press_button("Send: Workshop DM")
    app.button_bounds("Queued: Workshop DM")
    app.press_button("Close personal Forward")
    app.press_button("Open menu")
    app.press_button("Delete")
    app.button_bounds("Cancel")
    assert content(note_id) == original
    app.press_button("Delete")
    until("old note redacted on Synapse", lambda: not content(note_id))
    until("download removed", lambda: "Download Note.bin" not in json.loads(app.accessible_controls()))
    app.see("Newest", left=440, right=800)
    app.see("MediaDraft", left=440, right=800)
    replace_pins(ids[:-1])

    def player():
        return app.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix video$", check=False).stdout.strip()

    def autoplay(label, expected):
        app.open_settings()
        app.press_button("Preferences")
        app.press_button(label)
        app.button_bounds(expected)
        app.press_button("Back to chat")
        app.button_bounds("Close list")

    def scroll_to_video():
        app.xdo("mousemove", "--window", app.window, 975, 390, "click", "--repeat", 10, "--delay", 25, 5)
        app.button_bounds("Play video: Bay.webm", 800, 1120)
        app.xdo("mousemove", "--window", app.window, 1, 1)

    def poster():
        return app.color_area((54, 80, 171), "320x600+800+64") == 30000

    app.audio_capture.unlink(missing_ok=True)
    scroll_to_video()
    until("200 by 150 blue poster", poster)
    assert not player()
    click("Download Bay.webm")
    saved = root / "Saved.webm"
    app.pick_file(saved, save=True)
    mxc = content(video_id)["url"].removeprefix("mxc://")
    with urlopen(Request(server + "/_matrix/client/v1/media/download/" + mxc, headers=headers)) as response:
        clip = response.read()
    until("video saved intact", lambda: saved.exists() and saved.read_bytes() == clip)
    click("Play video: Bay.webm")
    window = until("poster opened mpv", player)
    app.xdo("windowactivate", "--sync", window, "key", "q")
    until("mpv closed", lambda: not player())
    app.xdo("windowactivate", "--sync", app.window)
    app.audio_capture.unlink(missing_ok=True)
    print("PASS: the pinned poster opened mpv by pointer and the native download matched the original WebM.", flush=True)
    autoplay("Autoplay videos on this device: off", "Use account video autoplay")
    scroll_to_video()
    def yellow():
        pixels = subprocess.check_output(["import", "-window", app.window, "-crop", "320x600+800+64",
                                          "-depth", "8", "rgb:-"], env=app.env)
        return sum(r > 230 and g > 230 and b < 20 for r, g, b in zip(pixels[::3], pixels[1::3], pixels[2::3]))
    try:
        until("200 by 150 silent video", lambda: yellow() == 30000)
    finally:
        app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "pin-video.png"))
    assert not player() and not app.audio_capture.exists()
    autoplay("Use account video autoplay", "Autoplay videos on this device: off")
    scroll_to_video()
    until("reset restored the poster", poster)
    app.focus_button("Play video: Bay.webm")
    app.xdo("key", "Return")
    window = until("mpv opened pinned video", player)
    def playing():
        rgb = subprocess.check_output(["import", "-window", window, "-resize", "1x1!", "-depth", "8", "rgb:-"], env=app.env)
        return min(rgb[:2]) > 200 and rgb[2] < 30
    until("original yellow video frame", playing)
    app.xdo("windowactivate", "--sync", app.window)
    app.see("MediaDraft", left=440, right=800)
    app.click("DM", left=70, right=438)
    until("room switch stopped video", lambda: not player())
    print("PASS: the pinned video stayed at 200 by 150 during silent autoplay. Reset restored its poster. Enter opened the original in mpv and changing rooms closed it.", flush=True)
    app.see("Note.bin", left=440)
    destination = server + "/_matrix/client/v3/rooms/" + quote(app.selected(), safe="")
    with urlopen(Request(destination + "/messages?dir=b&limit=10", headers=headers)) as response:
        copy, = [e for e in json.load(response)["chunk"] if e["content"].get("body") == "Note.bin"]
    assert copy["event_id"] != note_id and copy["content"]["url"] == original["url"]
    print("PASS: Forward copied the old pinned file to Workshop DM. Confirming Delete redacted the original and left its copy intact.", flush=True)

    app.press_button("Room info")
    app.press_button("Files")
    app.focus_button("Download Note.bin")
    app.xdo("key", "Return")
    saved = root / "Forwarded.bin"
    app.pick_file(saved, save=True)
    until("Files saved the forwarded attachment", lambda: saved.exists() and saved.read_bytes() == NOTE)
    app.press_button("Outside space")
    app.see("MediaDraft", left=440, right=800)
    app.press_button("Room info")
    app.press_button("Files")
    for _ in range(4):
        labels = json.loads(app.accessible_controls())
        if "Play video: Bay.webm" in labels or "Load earlier files" not in labels:
            break
        app.press_button("Load earlier files")
        until("file page loaded", lambda: "Load earlier files" not in json.loads(app.accessible_controls())
              or app.accessible_controls("--can-press", "Load earlier files").strip() == "true")
    app.button_bounds("Play video: Bay.webm", 800, 1120)
    assert not app.accessible_controls("--bounds", "Download Note.bin", "800", "1120").strip()
    until("Files showed the video poster", poster)
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "files-media.png"))
    click("Play video: Bay.webm")
    window = until("Files opened mpv", player)
    until("original yellow video frame from Files", playing)
    app.xdo("windowactivate", "--sync", window, "key", "q")
    until("closed video from Files", lambda: not player())
    app.xdo("windowactivate", "--sync", app.window)
    click("Play voice message: Garden.ogg")
    click("Pause voice message: Garden.ogg")
    app.button_bounds("Resume voice message: Garden.ogg", 800, 1120)
    app.xdo("mousemove", "--window", app.window, 975, 390, "click", "--repeat", 6, 5)
    click("Play audio: Bell.ogg")
    click("Pause audio: Bell.ogg")
    app.focus_button("Resume audio: Bell.ogg")
    app.xdo("key", "Right")
    until("Files audio sought forward", lambda:
          any(t.startswith(("0:05", "0:06", "0:07")) for t in json.loads(app.accessible_controls("--timers"))))
    app.focus_button("View in timeline: Bell.ogg")
    app.xdo("key", "Return")
    app.button_bounds("Resume audio: Bell.ogg", 440, 800)
    app.see("MediaDraft", left=440, right=800)
    print("PASS: Files saved the forwarded bytes, skipped the redacted original, played the video and voice message, and jumped to the paused audio after seeking. MediaDraft survived.", flush=True)

    # This reply belongs to a thread and never has a row in the main timeline.
    reply = {**original, "body":"Reply.bin", "m.relates_to":{
        "rel_type":"m.thread", "event_id":ids[0], "is_falling_back":True,
        "m.in_reply_to":{"event_id":ids[0]}}}
    with urlopen(Request(base + "/send/m.room.message/file-reply", json.dumps(reply).encode(),
                         headers, method="PUT")) as response:
        assert json.load(response)["event_id"]
    app.xdo("mousemove", "--window", app.window, 975, 390, "click", "--repeat", 10, 4)
    app.button_bounds("Download Reply.bin", 800, 1120)
    app.button_bounds("Resume audio: Bell.ogg", 440, 800)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/files-reply.png")
    app.press_button("View in timeline: Reply.bin")
    app.button_bounds("Thread options", 800, 1120)
    app.see("Reply.bin", left=800)
    app.see("MediaDraft", left=440, right=800)
    print("PASS: Files received a live thread attachment while the room stayed on Bell. Its timestamp opened the reply and kept MediaDraft.", flush=True)

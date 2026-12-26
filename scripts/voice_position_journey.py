"""Seek and resume a voice recording and compare the sound emitted by two devices."""
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from notification_journeys import recorded_tone


def waveform_pixels(app, until, name):
    bounds = until("voice waveform bounds", lambda: app.accessible_controls("--image-bounds", "Voice waveform: " + name).strip())
    x, y, width, height = json.loads(bounds)
    assert (width, height) == (154, 30), (width, height)
    return subprocess.check_output(["import", "-window", app.window, "-crop", f"{width}x{height}+{x}+{y}",
        "-depth", "8", "rgb:-"], env=app.env)


def waveform_heights(pixels):
    # Compare against a gap between bars, independent of theme and focus fill.
    def painted(x, y):
        pos = (y * 154 + x) * 3
        gap = (y * 154 + 2) * 3
        return max(abs(pixels[pos + channel] - pixels[gap + channel]) for channel in range(3)) > 30
    return [sum(painted(index * 4 + 1, y) for y in range(30)) for index in range(39)]


def bar_colors(pixels):
    return [pixels[pos:pos + 3] for pos in range((15 * 154 + 1) * 3, 16 * 154 * 3, 12)]


def changed_bars(before, after):
    return sum(a != b for a, b in zip(bar_colors(before), bar_colors(after)))


def voice_position(device, room, event):
    positions = device.data / device.session()["store"] / "voice-positions.json"
    if not positions.exists():
        return None
    return json.loads(positions.read_text()).get(room, {}).get(event, {}).get("position_ms")


def drag_seek_bar(device, until, label, fraction):
    bounds = until(label, lambda: device.accessible_controls("--slider-bounds", label).strip())
    x, y, w, h = json.loads(bounds)
    device.xdo("mousemove", "--window", device.window, x + 1, y + h // 2, "mousedown", 1,
               "mousemove", "--window", device.window, x + w // 3, y + h // 2,
               "mousemove", "--window", device.window, x + round(fraction * w), y + h // 2, "mouseup", 1)
    return bounds


def run(server, root, sender, bob, second_device, until):
    def select_room(device, name):
        # A tooltip can cover the room name after the list reorders.
        label = until(name, lambda: next((label for label in json.loads(device.accessible_controls())
                                         if label.split(",")[0] == name), None))
        device.press_button(label)

    clip = root / "Two tones.ogg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=455:duration=4",
                    "-f", "lavfi", "-i", "sine=frequency=870:duration=5", "-filter_complex",
                    "[0:a][1:a]concat=n=2:v=0:a=1", "-c:a", "libopus", str(clip)], check=True)
    bob.start()
    select_room(bob, "Workshop DM")
    bob.see("Welcome", left=440)
    room = bob.selected()
    auth = {"Authorization":"Bearer " + sender.session()["session"]["access_token"]}
    with urlopen(Request(server + "/_matrix/media/v3/upload", clip.read_bytes(),
                         {**auth, "Content-Type":"audio/ogg"})) as response:
        uri = json.load(response)["content_uri"]
    content = {"msgtype":"m.audio", "body":"Two tones.ogg", "url":uri, "info":{"mimetype":"audio/ogg"},
               "org.matrix.msc1767.audio":{"duration":9000, "waveform":[400, 900]}, "org.matrix.msc3245.voice":{}}
    path = "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/send/m.room.message/two-tones"
    with urlopen(Request(server + path, json.dumps(content).encode(), {**auth, "Content-Type":"application/json"}, method="PUT")) as response:
        thread = json.load(response)["event_id"]

    def drag_slider(name, fraction):
        return drag_seek_bar(bob, until, "Seek " + name, fraction)

    def paused_at(seconds):
        until(f"voice paused at {seconds} seconds", lambda:
              f"0:0{seconds} / 0:09" in json.loads(bob.accessible_controls("--timers"))
              and "Resume voice message: Two tones.ogg" in json.loads(bob.accessible_controls()))

    def saved_position():
        return voice_position(bob, room, thread)

    bob.button_bounds("Play voice message: Two tones.ogg")
    assert "0:00 / 0:09" in json.loads(bob.accessible_controls("--timers"))
    idle = waveform_pixels(bob, until, content["body"])
    bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "room-voice-idle.png"))
    heights = waveform_heights(idle)
    assert all(abs(height - (12 if index < 20 else 26)) <= 2 for index, height in enumerate(heights)), heights
    bob.audio_capture.unlink(missing_ok=True)
    bob.focus_button("Play voice message: Two tones.ogg")
    for key, seconds in [("Right", 5), ("Right", 9), ("Left", 4), ("Left", 0)]:
        bob.xdo("key", key)
        paused_at(seconds)
        # The Opus container includes 6.5 ms of encoder delay at the upper bound.
        saved = saved_position() or 0
        assert abs(saved - seconds * 1000) <= 7, (key, seconds, saved)
    assert not any(recorded_tone(bob.audio_capture, hz) for hz in (455, 870))
    assert changed_bars(idle, waveform_pixels(bob, until, content["body"])) == 0
    print("PASS: Right sought before Play. Both arrows moved five seconds, stopped at the ends and left the voice message paused.", flush=True)
    bob.xdo("key", "space")
    until("voice clock advanced in the first tone", lambda: "0:02 / 0:09" in json.loads(bob.accessible_controls("--timers")))
    bob.xdo("key", "space")
    bob.button_bounds("Resume voice message: Two tones.ogg")
    assert 0 < changed_bars(idle, waveform_pixels(bob, until, content["body"])) < 18
    drag_slider(content["body"], .72)
    paused_at(6)
    saved = saved_position()
    assert 6000 <= saved < 7000, saved
    paused = waveform_pixels(bob, until, content["body"])
    assert 26 <= changed_bars(idle, paused) <= 31
    bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "room-voice-paused.png"))
    select_room(bob, "Encrypted workshop")
    bob.see("Bluebell", left=440)
    select_room(bob, "Workshop DM")
    paused_at(6)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    paused_at(6)
    assert saved_position() == saved
    assert changed_bars(paused, waveform_pixels(bob, until, content["body"])) <= 1
    peer = second_device()
    peer.sign_in("bob")
    select_room(peer, "Workshop DM")
    peer.see("Play", left=440)
    peer_idle = waveform_pixels(peer, until, content["body"])
    assert waveform_heights(peer_idle) == heights
    assert "0:00 / 0:09" in json.loads(peer.accessible_controls("--timers"))
    assert len(set(bar_colors(peer_idle))) == 1
    print("PASS: the room resampled two voice amplitudes to 39 bars. Dragging while paused moved the clock and waveform to six seconds. Only the listening device restored that position after restart.", flush=True)
    def listen(device, action, first_tone):
        device.audio_capture.unlink(missing_ok=True)
        device.click(action, left=440)
        device.see("Pause", left=440)
        device.see("Play", left=440)
        until("second tone on the audio output", lambda: recorded_tone(device.audio_capture, 870))
        assert recorded_tone(device.audio_capture, 455) == first_tone
    listen(bob, "Resume", False)
    assert changed_bars(idle, waveform_pixels(bob, until, content["body"])) == 0
    assert saved_position() is None
    listen(peer, "Play", True)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    listen(bob, "Play", True)
    print("PASS: after a room change and restart, Resume played only the 870 Hz second tone. Another device played both tones, as did replay after a full listen and restart.", flush=True)
    reply = {"msgtype":"m.audio", "body":"ReplySong.ogg", "url":uri, "info":{"mimetype":"audio/ogg"},
             "m.relates_to":{"rel_type":"m.thread", "event_id":thread, "is_falling_back":True,
                             "m.in_reply_to":{"event_id":thread}}}
    with urlopen(Request(server + path + "-reply", json.dumps(reply).encode(),
                         {**auth, "Content-Type":"application/json"}, method="PUT")):
        pass
    bob.open_room_threads()
    bob.click("tones.ogg", left=800)
    button = "Play audio: ReplySong.ogg"
    bob.button_bounds(button, 800, 1120)
    x, y, w, h = bob.button_bounds("View sender profile: alice", 800, 1120)
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    bob.button_bounds("Send message to alice")
    bob.press_button("Back to thread")
    bob.button_bounds(button, 800, 1120)
    bob.button_bounds("Play voice message: Two tones.ogg", 800, 1120)
    print("PASS: a thread avatar opened Alice's profile and returned to the thread with both recordings idle.", flush=True)
    drag_slider(content["body"], .72)
    paused_at(6)
    bob.button_bounds("Resume voice message: Two tones.ogg", 440, 800)
    bob.button_bounds("Resume voice message: Two tones.ogg", 800, 1120)
    print("PASS: dragging the idle voice slider left the same recording paused in the room and thread.", flush=True)

    # Replace a playing recording under the same event ID and understate its duration.
    bob.focus_button("Resume voice message: Two tones.ogg")
    bob.xdo("key", "Left")
    paused_at(1)
    replacement = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
        "sine=frequency=660:duration=9", "-c:a", "libopus", "-f", "ogg", "-"])
    with urlopen(Request(server + "/_matrix/media/v3/upload", replacement,
                         {**auth, "Content-Type":"audio/ogg"})) as response:
        updated = {**content, "body":"Edited.ogg", "url":json.load(response)["content_uri"],
                   "org.matrix.msc1767.audio":{"duration":3000}}
    edit = {**updated, "m.new_content":updated, "m.relates_to":{"rel_type":"m.replace", "event_id":thread}}
    bob.xdo("key", "space")
    bob.button_bounds("Pause voice message: Two tones.ogg", 440, 800)
    with urlopen(Request(server + path + "-edit", json.dumps(edit).encode(),
                         {**auth, "Content-Type":"application/json"}, method="PUT")):
        pass
    bob.button_bounds("Play voice message: Edited.ogg", 440, 800)
    assert "0:00 / 0:03" in json.loads(bob.accessible_controls("--timers"))
    assert saved_position() is None
    bob.focus_button("Play voice message: Edited.ogg")
    bob.audio_capture.unlink(missing_ok=True)
    bob.xdo("key", "Right")
    until("decoded length overrides the short duration", lambda:
          "0:05 / 0:09" in json.loads(bob.accessible_controls("--timers"))
          and "Resume voice message: Edited.ogg" in json.loads(bob.accessible_controls()))
    bob.xdo("key", "space")
    bob.button_bounds("Play voice message: Edited.ogg", 440, 800)
    until("edited recording played", lambda: recorded_tone(bob.audio_capture, 660))
    assert not recorded_tone(bob.audio_capture, 870)
    print("PASS: seeking after a voice edit used the new 660 Hz recording and its decoded nine seconds despite a three-second label.", flush=True)

    until("focus the reply attachment", lambda: bob.accessible_controls("--focus-if-present", button).strip() == "focused")
    until("reply owns keyboard focus", lambda: button in json.loads(bob.accessible_controls("--focused")))
    bob.xdo("key", "Right")
    until("thread reply decoded its missing duration and stayed paused at five seconds", lambda:
          "0:05 / 0:09" in json.loads(bob.accessible_controls("--timers")))
    bob.press_button("Resume audio: ReplySong.ogg")
    bob.press_button("Pause audio: ReplySong.ogg")
    print("PASS: Right on a thread's ordinary Opus reply used the decoded duration when the sender omitted it. The reply stayed paused until Resume.", flush=True)

    # Seek far enough into a podcast-length Opus file to inspect the controls
    # while the decoder is consuming packets, without slowing the app for tests.
    minute = root / "minute.ogg"
    podcast = root / "Podcast.ogg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                    "-t", "60", "-c:a", "libopus", str(minute)], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-stream_loop", "29", "-i", str(minute),
                    "-c:a", "copy", str(podcast)], check=True)
    with urlopen(Request(server + "/_matrix/media/v3/upload", podcast.read_bytes(),
                         {**auth, "Content-Type":"audio/ogg"})) as response:
        long_reply = {**reply, "body":"Podcast.ogg", "url":json.load(response)["content_uri"],
                      "info":{"mimetype":"audio/ogg", "duration":1800000}}
    with urlopen(Request(server + path + "-podcast", json.dumps(long_reply).encode(),
                         {**auth, "Content-Type":"application/json"}, method="PUT")):
        pass
    bounds = drag_slider("Podcast.ogg", .8)
    try:
        until("thread player is decoding", lambda: "Decoding audio: Podcast.ogg" in json.loads(bob.accessible_controls()))
    except AssertionError:
        print("Podcast slider:", bounds, "playback controls:", bob.accessible_controls(),
              "clocks:", bob.accessible_controls("--timers"), flush=True)
        raise
    assert bob.accessible_controls("--can-press", "Decoding audio: Podcast.ogg").strip() == "false"
    until("thread player re-enabled at the requested position", lambda:
          "Resume audio: Podcast.ogg" in json.loads(bob.accessible_controls())
          and any(t.startswith(("23:", "24:")) for t in json.loads(bob.accessible_controls("--timers"))), timeout=120)
    print("PASS: seeking into a 30-minute Opus reply disabled the playback action while decoding and restored Resume at the selected position.", flush=True)
    voice = {**reply, "body":"VoiceReply.ogg", "org.matrix.msc1767.audio":{"duration":9000}, "org.matrix.msc3245.voice":{}}
    with urlopen(Request(server + path + "-voice", json.dumps(voice).encode(),
                         {**auth, "Content-Type":"application/json"}, method="PUT")):
        pass
    button = "Play voice message: VoiceReply.ogg"
    bob.button_bounds(button, 800, 1120)
    until("focus thread voice message", lambda: bob.accessible_controls("--focus-if-present", button).strip() == "focused")
    until("thread voice owns focus", lambda: button in json.loads(bob.accessible_controls("--focused")))
    baseline = waveform_pixels(bob, until, voice["body"])
    assert max(waveform_heights(baseline)) <= 2
    bob.audio_capture.unlink(missing_ok=True)
    bob.xdo("key", "space")
    bob.button_bounds("Pause voice message: VoiceReply.ogg", 800, 1120)
    until("thread voice progress", lambda: 4 < changed_bars(baseline, waveform_pixels(bob, until, voice["body"])) < 39)
    bob.xdo("key", "Right")
    until("playing voice sought into the second tone", lambda:
          changed_bars(baseline, waveform_pixels(bob, until, voice["body"])) >= 26
          and "Pause voice message: VoiceReply.ogg" in json.loads(bob.accessible_controls()))
    bob.xdo("key", "space")
    bob.button_bounds("Resume voice message: VoiceReply.ogg", 800, 1120)
    assert bob.accessible_controls("--slider-bounds", "Seek VoiceReply.ogg").strip()
    bob.run("import", "-window", bob.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "thread-voice-paused.png"))
    bob.xdo("key", "space")
    bob.button_bounds(button, 800, 1120)
    until("thread voice played the sought tone", lambda: recorded_tone(bob.audio_capture, 870))
    assert not recorded_tone(bob.audio_capture, 455)
    print("PASS: Right kept the thread voice reply playing. Its flat waveform advanced, Space paused and resumed, and the new output contained only 870 Hz.", flush=True)

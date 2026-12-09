"""Resume an interrupted voice recording and compare the sound emitted by two devices."""
import json
import subprocess
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from notification_journeys import recorded_tone


def run(server, root, sender, bob, second_device, until):
    clip = root / "Two tones.ogg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=455:duration=1",
                    "-f", "lavfi", "-i", "sine=frequency=870:duration=8", "-filter_complex",
                    "[0:a][1:a]concat=n=2:v=0:a=1", "-c:a", "libopus", str(clip)], check=True)
    bob.start()
    bob.click("DM", left=70, right=438)
    bob.see("Welcome", left=440)
    room = bob.selected()
    auth = {"Authorization":"Bearer " + sender.session()["session"]["access_token"]}
    with urlopen(Request(server + "/_matrix/media/v3/upload", clip.read_bytes(),
                         {**auth, "Content-Type":"audio/ogg"})) as response:
        uri = json.load(response)["content_uri"]
    content = {"msgtype":"m.audio", "body":"Two tones.ogg", "url":uri, "info":{"mimetype":"audio/ogg", "duration":9000},
               "org.matrix.msc1767.audio":{"duration":9000, "waveform":[400, 900]}, "org.matrix.msc3245.voice":{}}
    path = "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/send/m.room.message/two-tones"
    with urlopen(Request(server + path, json.dumps(content).encode(), {**auth, "Content-Type":"application/json"}, method="PUT")) as response:
        thread = json.load(response)["event_id"]
    bob.click("Play", left=440)
    bob.see("Pause", left=440)
    time.sleep(1.6)  # Pause after the first tone has finished.
    bob.click("Pause", left=440)
    bob.see("Resume", left=440)
    bob.click("Encrypted", left=70, right=438)
    bob.see("Bluebell", left=440)
    bob.click("DM", left=70, right=438)
    bob.see("Resume", left=440)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("Resume", left=440)
    peer = second_device()
    peer.sign_in("bob")
    peer.click("DM", left=70, right=438)
    peer.see("Play", left=440)
    def listen(device, action, first_tone):
        device.audio_capture.unlink(missing_ok=True)
        device.click(action, left=440)
        device.see("Pause", left=440)
        device.see("Play", left=440)
        until("second tone on the audio output", lambda: recorded_tone(device.audio_capture, 870))
        assert recorded_tone(device.audio_capture, 455) == first_tone
    listen(bob, "Resume", False)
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
    threads = until("room threads control", lambda: next(
        (name for name in json.loads(bob.accessible_controls()) if name == "Threads" or name.startswith("Threads: ")), None))
    bob.press_button(threads)
    bob.click("tones.ogg", left=800)
    button = "Play audio: ReplySong.ogg"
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
    bounds = until("thread podcast seek slider", lambda: bob.accessible_controls("--slider-bounds", "Seek Podcast.ogg").strip())
    x, y, w, h = json.loads(bounds)
    bob.xdo("mousemove", "--window", bob.window, x + 1, y + h // 2, "mousedown", 1,
            "mousemove", "--window", bob.window, x + w // 3, y + h // 2,
            "mousemove", "--window", bob.window, x + round(.8 * w), y + h // 2, "mouseup", 1)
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

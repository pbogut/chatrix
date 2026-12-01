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
    bob.press_button("Threads")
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

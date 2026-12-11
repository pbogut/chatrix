import json
import subprocess

from notification_journeys import recorded_tone


def run(sender, bob, root, until):
    sample = root / "Wren.ogg"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=505:duration=4",
                    "-f", "lavfi", "-i", "sine=frequency=935:duration=8", "-filter_complex",
                    "[0:a][1:a]concat=n=2:v=0:a=1", "-c:a", "libopus", str(sample)], check=True)
    sender.click_attachment()
    sender.pick_file(sample)
    sender.button_bounds("Remove attachment")
    sender.send("Wren")
    button = "Play audio: Wren.ogg"
    until("the received Opus attachment advertises its duration before Play", lambda:
          "0:00 / 0:12" in json.loads(bob.accessible_controls("--timers")))
    until("focus idle audio", lambda: bob.accessible_controls("--focus-if-present", button).strip() == "focused")
    until("Wren owns keyboard focus", lambda: button in json.loads(bob.accessible_controls("--focused")))

    def seek(key, seconds):
        bob.xdo("key", key)
        until(f"paused at {seconds} seconds", lambda:
              f"0:{seconds:02} / 0:12" in json.loads(bob.accessible_controls("--timers"))
              and "Resume audio: Wren.ogg" in json.loads(bob.accessible_controls()))

    seek("Right", 5)
    seek("Right", 10)
    seek("Right", 12)
    seek("Left", 7)
    seek("Left", 2)
    seek("Left", 0)
    seek("Right", 5)
    bob.xdo("key", "space")
    until("Wren finished playing", lambda: button in json.loads(bob.accessible_controls()))
    until("the high tone played", lambda: recorded_tone(bob.audio_capture, 935))
    assert not recorded_tone(bob.audio_capture, 505)
    x, y, w, h = json.loads(bob.accessible_controls("--slider-bounds", "Seek Wren.ogg"))
    bob.xdo("mousemove", "--window", bob.window, x + 1, y + h // 2, "mousedown", 1,
            "mousemove", "--window", bob.window, x + w // 3, y + h // 2,
            "mousemove", "--window", bob.window, x + round(w * .77), y + h // 2, "mouseup", 1)
    until("slider released at nine seconds without starting playback", lambda:
          "0:09 / 0:12" in json.loads(bob.accessible_controls("--timers"))
          and "Resume audio: Wren.ogg" in json.loads(bob.accessible_controls()))
    print("PASS: dragging the idle Ogg Opus attachment to 77% left it paused at 0:09 / 0:12.", flush=True)
    x, y, _, h = json.loads(bob.accessible_controls("--bounds", "Send message"))
    bob.xdo("mousemove", "--window", bob.window, x - 40, y + h // 2, "click", 1, "type", "Wren")
    bob.xdo("key", "space")
    bob.xdo("type", "song")
    bob.xdo("key", "Return")
    sender.see("song", left=440)
    print("PASS: the focused attachment sought five seconds per arrow while paused and stopped at both ends. Space played only the high tone after seeking. Space in the composer inserted a space.", flush=True)

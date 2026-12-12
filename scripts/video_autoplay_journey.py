import json
import subprocess

from session_record_journey import account_data


def run(app, server, player, sample, until):
    session = app.session()["session"]
    key = "im.vector.web.settings"
    prefs = account_data(server, session, key)
    account_data(server, session, key, {**prefs, "org.example.video": "keep"})
    app.click("Encrypted", left=70, right=438)
    app.see("HarbourLights", left=440)
    app.audio_capture.unlink(missing_ok=True)
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    app.press_button("Close")

    def choose(label):
        app.open_settings()
        app.press_button("Preferences")
        app.press_button(label)
        app.press_button("Back to chat")
        app.see("HarbourLights", left=440)
    def explorer(scope, value, expected):
        app.press_button("Quick settings")
        app.press_button("Developer tools")
        app.press_button("Settings explorer")
        app.press_button("autoplayVideo")
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", value)
        app.press_button("Save setting value")
        until("video explorer value", lambda: "Value: " + str(expected).lower() in json.loads(app.accessible_controls("--status")))
        app.press_button("Close")
        app.see("HarbourLights", left=440)

    def yellow(region="650x590+440+65"):
        raw = subprocess.check_output(["import", "-window", app.window, "-crop", region,
                                       "-resize", "10%", "-depth", "8", "rgb:-"], env=app.env)
        return sum(r > 230 and g > 230 and b < 20 for r, g, b in zip(raw[::3], raw[1::3], raw[2::3])) > 150

    explorer("Account", "true", True)
    until("encrypted clip advanced to yellow in the timeline", yellow)
    assert not player() and not app.audio_capture.exists()
    def decoding():
        return app.run("pgrep", "-x", "-P", str(app.app.pid), "ffmpeg", check=False).returncode == 0

    assert decoding()
    app.xdo("windowminimize", app.window)
    until("minimising released the inline video decoder", lambda: not decoding())
    app.xdo("windowactivate", "--sync", app.window)
    until("restoring the window started a fresh video decoder", decoding)
    explorer("Device", "false", False)
    until("the poster replaced the playing video", lambda: app.color_area((0, 0, 254)) > 20000)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("the blue poster returned after restart", lambda: app.color_area((0, 0, 254)) > 20000)
    assert account_data(server, session, key)["autoplayVideo"] is True
    choose("Use account video autoplay")
    until("the inherited account setting played the clip", yellow)
    word = app.see("HarbourLights", left=440)
    app.xdo("mousemove", "--window", app.window, int(word["left"]) + 4, int(word["top"]) + 4, "click", 3)
    app.press_button("Hide preview")
    app.see("hidden", left=440)
    until("hiding the room video released its decoder", lambda: not decoding())
    assert not yellow() and not app.audio_capture.exists()
    word = app.see("HarbourLights", left=440)
    app.xdo("mousemove", "--window", app.window, int(word["left"]) + 4, int(word["top"]) + 4, "click", 3)
    app.press_button("Thread")
    app.button_bounds("Confirm Thread")
    app.xdo("type", "Boathouse")
    app.xdo("key", "Return")
    app.press_button("Threads")
    app.click("HarbourLights", left=800)
    app.see("Boathouse", left=800)
    app.click_attachment(thread=True)
    app.pick_file(sample)
    app.type_message("ThreadHarbour", left=800)
    app.xdo("key", "Return")
    app.see("ThreadHarbour", left=800)
    until("the reply video advanced inside the thread", lambda: yellow("320x570+800+82"))
    assert decoding() and not player() and not app.audio_capture.exists()
    app.click("Close", left=800)
    until("closing the thread released its decoder", lambda: not decoding())
    explorer("Account", "null", False)
    data = account_data(server, session, key)
    assert "autoplayVideo" not in data and data["org.example.video"] == "keep"
    print("PASS: the encrypted clip advanced from blue to yellow inside the room without opening mpv or the audio device. The device opt-out survived restart. Inheriting the account choice restored playback; hiding the event removed it.", flush=True)
    print("PASS: minimising stopped the room decoder and restoring the window restarted it. The video reply played silently in the thread while its root stayed hidden; closing the thread stopped its decoder.", flush=True)

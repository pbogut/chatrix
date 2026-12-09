import json
import os
from pathlib import Path


def run(app, server, until, stop):
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    session_file = app.data / "session.json"
    until("saved guest session", session_file.exists)
    original = json.loads(session_file.read_text())
    assert original["guest"] is True
    app.button_bounds("Quick settings")
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    app.button_bounds("End guest session")
    artifacts = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    app.run("import", "-window", app.window, str(artifacts / "guest-session.png"))
    stop(app.app)
    app.start()
    app.button_bounds("Quick settings")
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    restored = json.loads(session_file.read_text())
    assert restored["session"] == original["session"]
    app.press_button("End guest session")
    app.button_bounds("Sign in")
    assert not session_file.exists()
    print("PASS: guest entry saved a session, restored it after restart and ended it through the account screen.", flush=True)
    stop(app.app)
    (app.config / "config.json").write_text(json.dumps({"disable_guests": True}))
    app.start()
    app.button_bounds("Sign in")
    assert "Continue as guest" not in json.loads(app.accessible_controls())
    print("PASS: deployment disable_guests removes guest entry after restart.", flush=True)

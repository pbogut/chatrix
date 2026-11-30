"""Exercise Help's report dialog on a disposable account and desktop."""
import gzip
import json
import re


def reports(alice, root):
    def help_page():
        alice.xdo("key", "ctrl+comma")
        alice.click("About")

    def restart(endpoint):
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"bug_report_endpoint_url":endpoint}))
        alice.start()
        alice.see("Encrypted", left=440)
        help_page()

    alice.send("MarshMarigold")
    alice.see("MarshMarigold", left=440)
    help_page()
    alice.see("Homeserver")
    assert not any(w["text"] == "Debug" for w in alice.words())
    restart("local")
    alice.click("Debug")
    assert not any(w["text"] == "Send" for w in alice.words())
    alice.click("Download")
    alice.pick_file(None, save=True)
    alice.see("Cancelled")
    alice.click("Download")
    path = root / "workshop.log.gz"
    alice.pick_file(path, save=True)
    alice.see("saved")
    log = gzip.decompress(path.read_bytes()).decode()
    for value in ("Chatrix ", "Matrix crypto ", "matrix_sdk::http_client:"):
        assert value in log, f"missing {value} in downloaded log"
    assert re.search(r"^Sync: (online|syncing)$", log, re.M)
    identity = alice.session()["session"]
    assert all(value not in log for value in ("MarshMarigold", identity["user_id"], identity["access_token"], identity["device_id"]))
    print("PASS: with local reporting enabled, cancelled a native save and then opened the saved gzip log. It contained SDK warning locations and omitted the message and session identifiers.", flush=True)

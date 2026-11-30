"""Deactivate two disposable Synapse accounts and check the erasure choice."""
import json
import os
import subprocess
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def run(app, server, erase, until):
    saved = app.session()
    user = saved["session"]["user_id"]
    token = saved["session"]["access_token"]
    password = "chatrix-test-password"
    login = Request(server + "/_matrix/client/v3/login", json.dumps({"type": "m.login.password",
                    "identifier": {"type": "m.id.user", "user": user}, "password": password}).encode(),
                    {"Content-Type": "application/json"})
    with urlopen(login) as response:
        other = json.load(response)["access_token"]

    def whoami(access):
        return Request(server + "/_matrix/client/v3/account/whoami", headers={"Authorization": "Bearer " + access})

    if erase:
        config = app.config / "config.json"
        settings = json.loads(config.read_text()) if config.exists() else {}
        for enabled in (False, True):
            settings.setdefault("setting_defaults", {})["UIFeature.deactivate"] = enabled
            config.write_text(json.dumps(settings))
            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            app.start()
            if not enabled:
                app.click("Settings")
                app.click("profile", buttons=True)
                app.see("Change", buttons=True)
                assert not any(w["text"].casefold() == "deactivate" for w in app.words(True, enlarged=True))
    app.click("Settings")
    app.click("profile", buttons=True)
    app.click("Deactivate", buttons=True)
    app.click("Cancel", buttons=True)
    with urlopen(whoami(token)) as response:
        assert json.load(response)["user_id"] == user
    app.click("Deactivate", buttons=True)
    if erase:
        app.click("erasure", buttons=True)
    app.click("Confirm", buttons=True)
    app.click("password", 28)
    app.xdo("type", "incorrect")
    app.click("permanently", buttons=True)
    app.see("rejected")
    with urlopen(whoami(other)) as response:
        assert json.load(response)["user_id"] == user
    app.click("password", 28)
    app.xdo("type", password)
    app.click("permanently", buttons=True)
    app.see("Homeserver")
    until("deactivated device store removed",
          lambda: not (app.data / "session.json").exists() and not (app.data / saved["store"]).exists())
    for req, status in ((whoami(token), 401), (whoami(other), 401), (login, 403)):
        try:
            with urlopen(req):
                raise AssertionError("deactivated account was still accessible")
        except HTTPError as e:
            assert e.code == status
    query = "SELECT count(*) FROM erased_users WHERE user_id = ?"
    result = subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
        "import sqlite3,sys;print(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]).fetchone()[0])",
        query, user], text=True)
    assert int(result) == int(erase)
    print(f"PASS: deactivation revoked both {user} sessions, prevented login and removed the local store. Synapse erasure: {erase}.", flush=True)

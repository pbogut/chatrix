import json
from urllib.request import Request, urlopen


def reset_identity(alice, account_api, default_key, old_key, server, room, until):
    base = server + "/_matrix/client/v3/"
    owner = "@alice:chatrix.test"
    session = alice.session()["session"]["device_id"]

    def post(path, data, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(base + path, data=json.dumps(data).encode(), headers=headers)) as response:
            return json.load(response)

    peer = post("login", {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                          "password":"chatrix-test-password"})["access_token"]

    def peer_keys():
        return post("keys/query", {"device_keys":{owner:[session]}}, peer)

    def master():
        return peer_keys()["master_keys"][owner]["keys"]

    def scroll(down):
        alice.xdo("mousemove", "--window", alice.window, 560, 580, "click", "--repeat", 20, 5 if down else 4)

    backup = account_api("room_keys/version")["version"]
    previous, storage = master(), default_key()
    scroll(True)
    alice.click("Forgot", buttons=True)
    alice.see("forgotten")
    alice.click("Cancel", buttons=True)
    scroll(True)
    alice.click("cryptographic", buttons=True)
    alice.click("Cancel", buttons=True)
    assert default_key() == storage and master() == previous and account_api("room_keys/version")["version"] == backup

    scroll(True)
    alice.click("cryptographic", buttons=True)
    alice.click("Continue", buttons=True)
    alice.click("password", 27)
    alice.xdo("type", "wrong-password")
    alice.click("Finish", buttons=True)
    alice.see("password")
    assert master() == previous
    alice.click("password", 27)
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "chatrix-test-password")
    alice.click("Finish", buttons=True)
    until("replacement master key published", lambda: master() != previous)
    keys = peer_keys()
    signing = keys["self_signing_keys"][owner]
    assert set(signing["signatures"][owner]) & set(keys["master_keys"][owner]["keys"])
    assert set(keys["device_keys"][owner][session]["signatures"][owner]) & set(signing["keys"])
    assert not default_key() and account_api("room_keys/version") is None
    assert account_api("user/%40alice%3Achatrix.test/account_data/org.matrix.msc3814") == {"encrypted":{}}
    scroll(False)
    alice.see("Disabled")
    alice.click("existing", 28)
    alice.xdo("type", old_key)
    alice.click("keys", buttons=True)
    scroll(True)
    alice.click("can't", buttons=True)
    alice.click("Cancel", buttons=True)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Coriander", left=440)
    assert alice.selected() == room and alice.session()["session"]["device_id"] == session
    print("PASS: cancelling both reset warnings kept the identity and backup. Bob saw a new master key and the same device signed by the replacement identity. The old recovery key failed and local history survived restart.", flush=True)

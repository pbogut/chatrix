import json
import re
from urllib.request import Request, urlopen


def scroll_settings(app, down):
    app.xdo("mousemove", "--window", app.window, 550, 540, "click", "--repeat", 24, 5 if down else 4)


def open_settings(app):
    app.xdo("key", "ctrl+comma")
    app.see("Encryption", buttons=True)


def enable_recovery(app, password="chatrix-test-password"):
    open_settings(app)
    app.click("Encryption", buttons=True)
    app.click("Enable", buttons=True)
    app.click("Copy")
    app.click("Continue", buttons=True)
    app.click("Enter", 28)
    app.xdo("key", "ctrl+v")
    if password:
        app.click("password", 28)
        app.xdo("type", password)
    app.click("Use", buttons=True)
    app.see("active")
    app.click("Back", buttons=True)
    app.click("chat", buttons=True)


def verify_peers(alice, bob, until):
    alice.open_member("bob")
    alice.press_button("Verify identity")
    try:
        until("contact verification started", lambda: "Cancel verification" in json.loads(alice.accessible_controls()))
    except AssertionError as error:
        raise AssertionError("Sender's verification screen: " + " ".join(w["text"] for w in alice.words())) from error
    open_settings(bob)
    for app in (alice, bob):
        scroll_settings(app, True)
    bob.press_button("Accept verification request")
    for app in (alice, bob):
        until("SAS comparison ready", lambda: "They match" in json.loads(app.accessible_controls()))
        scroll_settings(app, True)
    def sas(app):
        return [w["text"] for w in app.words() if re.fullmatch(r"\d{4}", w["text"])]
    until("three matching SAS numbers", lambda: len(sas(alice)) == 3 and sas(alice) == sas(bob))
    for app in (alice, bob):
        app.press_button("They match")
    for app in (alice, bob):
        app.see("done")
        scroll_settings(app, False)
        app.click("chat", buttons=True)


def reset_identity(alice, bob, account_api, default_key, old_key, server, room, until):
    base = server + "/_matrix/client/v3/"
    owner = "@alice:chatrix.test"
    session = alice.session()["session"]["device_id"]

    def post(path, data, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(base + path, data=json.dumps(data).encode(), headers=headers)) as response:
            return json.load(response)

    bob.login()
    enable_recovery(bob)
    peer = bob.session()["session"]["access_token"]

    def peer_keys():
        return post("keys/query", {"device_keys":{owner:[session]}}, peer)

    def master():
        return peer_keys()["master_keys"][owner]["keys"]

    def scroll(down):
        scroll_settings(alice, down)

    backup = account_api("room_keys/version")["version"]
    previous, storage = master(), default_key()
    alice.click("Back", buttons=True)
    alice.click("chat", buttons=True)
    verify_peers(alice, bob, until)
    def signed_by_bob():
        return peer_keys()["master_keys"][owner].get("signatures", {}).get("@bob:chatrix.test", {})
    until("Bob signed Alice's original identity", signed_by_bob)
    alice.click("All", left=0, right=70)
    alice.click("Encrypted", left=70, right=438)
    alice.see("Coriander", left=440)
    open_settings(alice)
    alice.click("Encryption", buttons=True)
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
    def replacement_signed_device():
        keys = peer_keys()
        signing = keys["self_signing_keys"][owner]
        master_keys = keys["master_keys"][owner]["keys"]
        device_signatures = keys["device_keys"][owner][session]["signatures"][owner]
        return (master_keys != previous
                and signing["signatures"][owner].keys() & master_keys.keys()
                and device_signatures.keys() & signing["keys"].keys())
    until("Bob sees the replacement identity signing Alice's device", replacement_signed_device)
    assert not signed_by_bob()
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
    alice.click("People", left=440)
    verify_peers(alice, bob, until)
    until("Bob signed the replacement identity", signed_by_bob)
    print("PASS: Bob's signature on the retired identity did not carry over. A new SAS comparison signed Alice's replacement master key.", flush=True)
    print("PASS: cancelling both reset warnings kept the identity and backup. Bob saw a new master key and the same device signed by the replacement identity. The old recovery key failed and local history survived restart.", flush=True)

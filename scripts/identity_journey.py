import json
import os
import re
from urllib.request import Request, urlopen


def scroll_settings(app, down):
    app.xdo("mousemove", "--window", app.window, 550, 540, "click", "--repeat", 24, 5 if down else 4)


def reveal_settings_button(app, label, until, margin=0):
    def visible():
        _, y, _, h = app.button_bounds(label)
        if margin < y and y + h < 740 - margin:
            return True
        app.xdo("mousemove", "--window", app.window, 550, 540, "click", 5 if y > margin else 4)
    until("scroll to " + label, visible)


def open_settings(app):
    app.xdo("key", "ctrl+comma")
    app.see("Encryption", buttons=True)


def open_dm(app):
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "Workshop DM")
    app.xdo("key", "Return")
    app.button_bounds("Room info: Workshop DM")


def check_request(app, label, until):
    x, y, w, h = json.loads(until(label, lambda: app.accessible_controls("--status-bounds", label).strip()))
    assert 440 <= x and x + w <= 1120 and 64 <= y and y + h <= 740, (x, y, w, h)
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/request-{app.name}.png")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 3)
    app.button_bounds("Copy link")
    assert "Forward" not in json.loads(app.accessible_controls())
    app.xdo("key", "Escape")


def check_trust(app, label, until):
    other = "Untrusted" if label == "Verified" else "Verified"
    rect = until(f"{app.name}: {label} in DM header",
                 lambda: app.accessible_controls("--image-bounds", label).strip())
    x, y, w, h = json.loads(rect)
    assert (w, h) == (16, 16) and y < 48 and x > 440, rect
    assert not app.accessible_controls("--image-bounds", other).strip()
    color = (18, 154, 120) if label == "Verified" else (253, 62, 60)
    until("visible " + label, lambda: app.text_ink(color, f"16x16+{x}+{y}"))


def enable_recovery(app, password="chatrix-test-password"):
    open_settings(app)
    app.click("Encryption", buttons=True)
    app.click("Enable", buttons=True)
    app.press_button("Copy recovery key")
    app.press_button("Continue")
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
    alice.click_room_action("Verify User")
    try:
        until("contact verification started", lambda: "Cancel verification" in json.loads(alice.accessible_controls()))
    except AssertionError as error:
        raise AssertionError("Sender's verification screen: " + " ".join(w["text"] for w in alice.words())) from error
    open_settings(bob)
    for app in (alice, bob):
        scroll_settings(app, True)
    compare_sas(alice, bob, until)
    for app in (alice, bob):
        app.press_button("They match")
    for app in (alice, bob):
        app.see("done")
        scroll_settings(app, False)
        app.click("chat", buttons=True)


def compare_sas(alice, bob, until):
    bob.press_button("Accept verification request")
    for app in (alice, bob):
        until("SAS comparison ready", lambda: "They match" in json.loads(app.accessible_controls()))
        scroll_settings(app, True)
    def sas(app):
        return [w["text"] for w in app.words() if re.fullmatch(r"\d{4}", w["text"])]
    until("three matching SAS numbers", lambda: len(sas(alice)) == 3 and sas(alice) == sas(bob))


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
    if "Close profile" in json.loads(alice.accessible_controls()):
        alice.press_button("Close profile")
    open_dm(alice)
    check_request(alice, "You sent a verification request: @bob:chatrix.test", until)
    open_dm(bob)
    check_trust(bob, "Verified", until)
    check_request(bob, "alice wants to verify: @alice:chatrix.test", until)
    print("PASS: both DMs showed the verification request and the other person's Matrix ID. The context menus offered Copy link without Forward.", flush=True)
    bob.press_button("View profile: alice")
    def verified_profile():
        return bob.accessible_controls("--status-bounds", "Verified", "800", "1120").strip()
    badge = json.loads(until("verified identity on Alice's profile", verified_profile))
    assert badge[2] >= 68 and badge[3] == 20, badge
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/verified-profile.png")
    assert "Verify User" not in json.loads(bob.accessible_controls())
    alice.all_rooms()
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
    check_trust(bob, "Untrusted", until)
    bob.button_bounds("Verify User")
    assert not verified_profile()
    assert not default_key() and account_api("room_keys/version") is None
    assert account_api("user/%40alice%3Achatrix.test/account_data/org.matrix.msc3814") == {"encrypted":{}}
    scroll(False)
    alice.see("Disabled")
    alice.press_button("Enter recovery key")
    alice.click("existing", 28)
    alice.xdo("type", old_key)
    alice.press_button("Recover keys")
    scroll(True)
    alice.click("can't", buttons=True)
    alice.click("Cancel", buttons=True)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Coriander", left=440)
    assert alice.selected() == room and alice.session()["session"]["device_id"] == session
    alice.open_room_people()
    verify_peers(alice, bob, until)
    until("Bob signed the replacement identity", signed_by_bob)
    check_trust(bob, "Verified", until)
    until("fresh verification on the open profile", verified_profile)
    assert "Verify User" not in json.loads(bob.accessible_controls())
    print("PASS: Alice's open profile replaced its Verified badge with Verify User after the reset. A fresh comparison restored the badge.", flush=True)
    print("PASS: Bob's open DM changed from Verified to Untrusted after Alice reset her identity. A fresh comparison restored Verified.", flush=True)
    print("PASS: Bob's signature on the retired identity did not carry over. A new SAS comparison signed Alice's replacement master key.", flush=True)
    print("PASS: cancelling both reset warnings kept the identity and backup. Bob saw a new master key and the same device signed by the replacement identity. The old recovery key failed and local history survived restart.", flush=True)

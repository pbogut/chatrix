import os
import re
import signal


def recipients(alice, desktop, room, until):
    def scroll(app, down):
        app.xdo("mousemove", "--window", app.window, 550, 540, "click", "--repeat", 24, 5 if down else 4)

    def open_settings(app):
        app.xdo("key", "ctrl+comma")
        app.see("Encryption", buttons=True)

    def enable_recovery(app):
        open_settings(app)
        app.click("Encryption", buttons=True)
        app.click("Enable", buttons=True)
        app.click("Copy")
        app.click("Continue", buttons=True)
        app.click("Enter", 28)
        app.xdo("key", "ctrl+v")
        app.click("password", 28)
        app.xdo("type", "chatrix-test-password")
        app.click("Use", buttons=True)
        app.see("active")
        app.click("Back", buttons=True)
        app.click("chat", buttons=True)

    def open_policy(app):
        open_settings(app)
        app.click("Encryption", buttons=True)
        scroll(app, True)
        app.click("Never", buttons=True)

    def apply(app):
        old_pid = app.xdo("getwindowpid", app.window).stdout.strip()
        app.click("Apply", buttons=True)
        if app.app is not None:
            assert app.app.wait(timeout=15) == 0
            app.app = None

        def replacement():
            for window in app.run("xdotool", "search", "--onlyvisible", "--class", "^chatrix$", check=False).stdout.split():
                pid = app.run("xdotool", "getwindowpid", window, check=False).stdout.strip()
                if pid.isdigit() and pid != old_pid:
                    return window, int(pid)

        app.window, pid = until("restarted Chatrix window", replacement)
        handle = os.pidfd_open(pid)
        app.cleanup.callback(os.close, handle)
        def close():
            try:
                signal.pidfd_send_signal(handle, signal.SIGTERM)
            except ProcessLookupError:
                pass
        app.cleanup.callback(close)
        app.xdo("windowactivate", "--sync", app.window)

    bob = desktop("bob")
    bob.login()
    for app in (alice, bob):
        enable_recovery(app)
    alice.open_member("bob")
    alice.click("Verify", buttons=True)
    open_settings(bob)
    for app in (alice, bob):
        scroll(app, True)
    bob.click("Accept", buttons=True)
    for app in (alice, bob):
        app.see("match", buttons=True)
    def sas(app):
        return [w["text"] for w in app.words() if re.fullmatch(r"\d{4}", w["text"])]
    until("three matching SAS numbers", lambda: len(sas(alice)) == 3 and sas(alice) == sas(bob))
    for app in (alice, bob):
        app.click("match", buttons=True)
    for app in (alice, bob):
        app.see("done")
        scroll(app, False)
        app.click("chat", buttons=True)
    other = desktop("unverified")
    other.login("bob")
    # Contact verification opens its DM. Return explicitly to the encrypted room.
    alice.click("All", left=0, right=70)
    alice.click("Encrypted", left=70, right=438)
    until("encrypted workshop selected", lambda: alice.selected() == room)
    device = alice.session()["session"]["device_id"]
    alice.send("Marjoram")
    for app in (bob, other):
        app.see("Marjoram", left=440)
    alice.type_message("Cardamom")
    open_policy(alice)
    alice.click("Cancel", buttons=True)
    scroll(alice, True)
    alice.click("Never", buttons=True)
    apply(alice)
    alice.see("Cardamom", left=440)
    assert alice.selected() == room and alice.session()["session"]["device_id"] == device
    alice.click("Send", left=440)
    bob.see("Cardamom", left=440)
    other.see("decryption", left=440)
    assert not any(w["text"] == "Cardamom" for w in other.words())
    print("PASS: both devices read Marjoram. After enabling verified recipients, only the SAS-verified device read the restored Cardamom draft.", flush=True)
    bob.send("Saffron")
    other.see("Saffron", left=440)
    open_policy(alice)
    alice.see("Unverified")
    apply(alice)
    alice.see("Saffron", left=440)
    alice.send("Tarragon")
    for app in (bob, other):
        app.see("Tarragon", left=440)
    assert alice.session()["session"]["device_id"] == device
    print("PASS: Bob's sender policy was unchanged. After Alice disabled the restriction both devices decrypted her next message.", flush=True)

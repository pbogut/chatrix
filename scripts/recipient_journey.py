from identity_journey import enable_recovery, open_settings, scroll_settings, verify_peers


def recipients(alice, desktop, room, until):
    def open_policy(app):
        open_settings(app)
        app.click("Encryption", buttons=True)
        scroll_settings(app, True)
        app.click("Never", buttons=True)

    bob = desktop("bob")
    bob.login()
    for app in (alice, bob):
        enable_recovery(app)
    verify_peers(alice, bob, until)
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
    scroll_settings(alice, True)
    alice.click("Never", buttons=True)
    alice.apply_and_restart()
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
    alice.apply_and_restart()
    alice.see("Saffron", left=440)
    alice.send("Tarragon")
    for app in (bob, other):
        app.see("Tarragon", left=440)
    assert alice.session()["session"]["device_id"] == device
    print("PASS: Bob's sender policy was unchanged. After Alice disabled the restriction both devices decrypted her next message.", flush=True)

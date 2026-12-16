import json
import os
import time

from identity_journey import compare_sas, enable_recovery, scroll_settings


def run(alice, new_device, until):
    alice.login()
    enable_recovery(alice)
    if "Dismiss sections announcement" in json.loads(alice.accessible_controls()):
        alice.press_button("Dismiss sections announcement")
    x, y, _, h = json.loads(alice.accessible_controls("--bounds", "Send message"))
    alice.xdo("mousemove", "--window", alice.window, x - 40, y + h // 2, "click", 1, "type", "Aster")

    def buttons():
        return json.loads(alice.accessible_controls())

    def create(name, action):
        device = new_device(name)
        device.sign_in("alice")
        id = device.session()["session"]["device_id"]
        label = until("new login prompt for " + id, lambda: next((b for b in buttons()
                      if b.startswith(action + ": New login.") and b.endswith(id)), None), timeout=80)
        alice.press_button(label)
        return id, device

    def restart():
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("Aster", left=440)

    old, laptop = create("laptop", "Yes, it was me")
    restart()
    later = "Later: You have unverified sessions"
    review = "Review: You have unverified sessions"
    alice.press_button(later)
    snooze = until("saved device snooze", lambda: next(alice.data.rglob("unverified-session-snooze.json"), None))
    assert abs(json.loads(snooze.read_text()) - time.time() - 7 * 86400) < 60
    restart()
    assert later not in buttons()
    fresh, _ = create("tablet", "No")
    def show_unverified():
        alice.press_button("Unverified")
        until("both named devices in the unverified filter",
              lambda: all("Pair by QR with " + id in buttons() for id in (old, fresh)))
        alice.press_button("Back to settings")
        alice.press_button("Back to chat")
    show_unverified()
    alice.see("Aster", left=440)
    assert review not in buttons()
    print("PASS: Later snoozed existing unverified sessions for seven days across restart. A new login still prompted by device ID. No opened Sessions with both devices unverified.", flush=True)

    snooze.write_text(str(int(time.time()) - 1))
    restart()
    alice.press_button(review)
    show_unverified()
    alice.see("Aster", left=440)
    assert review not in buttons()
    print("PASS: after the deadline, Review opened Sessions. The unverified filter still listed both test devices. Returning to chat kept the room draft and cleared the reminder for this visit.", flush=True)

    laptop.open_settings()
    laptop.press_button("Sessions")
    laptop.button_bounds("Select all shown")
    assert not any(b.startswith(("Verify session ", "Pair by QR with ")) for b in json.loads(laptop.accessible_controls()))
    laptop.press_button("Back to settings")
    alice.open_settings()
    alice.press_button("Sessions")
    alice.press_button("Unverified")
    for cancel in (True, False):
        alice.press_button("Verify session " + old)
        compare_sas(alice, laptop, until)
        if cancel:
            alice.press_button("Cancel verification")
        else:
            alice.press_button("They match")
            laptop.press_button("They match")
        for app in (alice, laptop):
            app.see("cancelled" if cancel else "done")
        alice.press_button("Back to sessions")
        alice.button_bounds("✓ Unverified")
        alice.button_bounds("Verify session " + fresh)
    until("signed laptop left Unverified", lambda: "Verify session " + old not in buttons())
    alice.press_button("Verified")
    until("only the laptop in Verified", lambda: [s.rsplit(" · ", 1)[-1]
          for s in json.loads(alice.accessible_controls("--status")) if s.startswith("Session: ")] == [old])
    assert not any(b.startswith(("Verify session ", "Pair by QR with ")) for b in buttons())
    scroll_settings(alice, False)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/verified-sessions.png")
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    alice.see("Aster", left=440)
    scroll_settings(laptop, False)
    laptop.see("Verified")
    print("PASS: an unverified laptop could not verify other sessions. Both windows cancelled once, then confirmed matching numbers. Only the laptop moved to Verified and the room draft survived.", flush=True)

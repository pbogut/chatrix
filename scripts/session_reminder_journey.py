import json
import os
import time
from threading import Event
from urllib.request import Request, urlopen

from identity_journey import compare_sas, enable_recovery, reveal_settings_button, scroll_settings
from room_loading_journey import matrix_proxy


def run(alice, new_device, until, server, cleanup):
    alice.login()
    enable_recovery(alice)
    if "Dismiss sections announcement" in json.loads(alice.accessible_controls()):
        alice.press_button("Dismiss sections announcement")
    x, y, _, h = json.loads(alice.accessible_controls("--bounds", "Send message"))
    alice.xdo("mousemove", "--window", alice.window, x - 40, y + h // 2, "click", 1, "type", "Aster")

    def buttons():
        return json.loads(alice.accessible_controls())

    def verification_status(app, phase):
        prefix = f"Verification: {phase} · @alice:chatrix.test"
        until(f"{app.name}: {prefix}", lambda: any(
            text.startswith(prefix) for text in json.loads(app.accessible_controls("--status"))))

    refreshes = []
    resume = Event()
    def intercept(path, body):
        if path.endswith("/devices") and observe:
            refreshes.append(time.monotonic())
            if len(refreshes) == 1:
                return {"errcode":"M_UNKNOWN", "error":"Temporary device list failure"}
            resume.wait(40)
    observe = False
    laptop_server = matrix_proxy(server, cleanup, intercept)
    cleanup.callback(resume.set)

    def create(name, action):
        device = new_device(name)
        device.sign_in("alice", laptop_server if name == "laptop" else server)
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
    fresh, tablet = create("tablet", "No")
    def show_unverified():
        alice.button_bounds("Refresh sessions")
        tabs = json.loads(alice.accessible_controls("--tabs"))
        assert [name for name, selected, *_ in tabs if selected] == ["Sessions"], tabs
        alice.filter_sessions("Unverified")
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
    laptop.checkbox_bounds("Select all shown")
    assert not any(b.startswith(("Verify session ", "Pair by QR with ")) for b in json.loads(laptop.accessible_controls()))
    laptop.filter_sessions("Unverified")
    laptop.press_button("Verify session")
    laptop.button_bounds("Open Encryption")
    assert not json.loads(laptop.accessible_controls("--tabs"))
    laptop.press_button("Open Encryption")
    laptop.button_bounds("Copy fingerprint")
    laptop.press_button("Back to sessions")
    laptop.button_bounds("Show: Unverified")
    laptop.press_button("Verify session")
    trusted = alice.session()["session"]["device_id"]
    peers = json.loads(laptop.accessible_controls())
    assert [b for b in peers if b.startswith("Verify with ")] == ["Verify with " + trusted], peers
    assert "Pair by QR with " + fresh not in peers
    alice.open_settings()
    laptop.press_button("Verify with " + trusted)
    compare_sas(laptop, alice, until)
    laptop.press_button("Cancel verification")
    for app in (alice, laptop):
        verification_status(app, "cancelled")
    laptop.press_button("Back to sessions")
    laptop.button_bounds("Show: Unverified")
    laptop.button_bounds("Verify session")
    laptop.press_button("Back to settings")
    print("PASS: the new laptop opened recovery and returned to Unverified. Only the signed device could help verify it. Cancelling on the laptop ended both comparisons.", flush=True)
    alice.press_button("Sessions")
    alice.checkbox_bounds("Select all shown")
    assert "Verify session" not in buttons()
    alice.filter_sessions("Unverified")
    alice.press_button("Device details for Chatrix · " + old)
    alice.button_bounds("Hide details for Chatrix · " + old)
    assert "Verify this session if you recognise it. Otherwise, sign it out." in json.loads(alice.accessible_controls("--status"))
    alice.press_button("Hide details for Chatrix · " + old)
    for cancel in (True, False):
        alice.press_button("Verify session " + old)
        compare_sas(alice, laptop, until)
        if cancel:
            alice.press_button("Cancel verification")
        else:
            alice.press_button("They match")
            laptop.press_button("They match")
        for app in (alice, laptop):
            verification_status(app, "cancelled" if cancel else "done")
        alice.press_button("Back to sessions")
        alice.button_bounds("Show: Unverified")
        alice.button_bounds("Verify session " + fresh)
    until("signed laptop left Unverified", lambda: "Verify session " + old not in buttons())
    alice.filter_sessions("Verified", "Unverified")
    until("only the laptop in Verified", lambda: [s.rsplit(" · ", 1)[-1]
          for s in json.loads(alice.accessible_controls("--status")) if s.startswith("Session: ")] == [old])
    assert not any(b.startswith(("Verify session ", "Pair by QR with ")) for b in buttons())
    assert "Your current session is ready for secure messaging." in json.loads(alice.accessible_controls("--status"))
    help_label = "Learn more about verification: Chatrix · " + trusted
    reveal_settings_button(alice, help_label, until, margin=160)
    for width in (640, 1120):
        alice.xdo("windowsize", "--sync", alice.window, width, 740)
        def trust_visible():
            bounds = alice.accessible_controls("--group-bounds", "Verified session: Chatrix · " + trusted).strip()
            if not bounds:
                return
            x, y, w, h = json.loads(bounds)
            if w != {640:466, 1120:638}[width]:
                return
            bx, by, bw, bh = alice.button_bounds(help_label)
            assert 0 < x < bx < bx + bw < x + w < width and 0 < y < by < by + bh < y + h < 740
            return True
        until(f"verified session help inside the card at {width}", trust_visible)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/verified-card-{width}.png")
    alice.focus_button(help_label)
    alice.xdo("key", "Return")
    alice.button_bounds("Back to sessions")
    assert any("cryptographic identity" in s for s in json.loads(alice.accessible_controls("--status")))
    alice.press_button("Back to sessions")
    alice.press_button("Device details for Chatrix · " + trusted)
    alice.button_bounds("Hide details for Chatrix · " + trusted)
    details = json.loads(alice.accessible_controls("--status"))
    assert "Your current session is ready for secure messaging." in details, details
    assert "This session is ready for secure messaging." not in details, details
    alice.press_button("Device details for Chatrix · " + old)
    alice.button_bounds("Hide details for Chatrix · " + old)
    details = json.loads(alice.accessible_controls("--status"))
    assert "This session is ready for secure messaging." in details, details
    print("PASS: the verified current session offered help before expansion. Opening both devices kept their trust explanations separate.", flush=True)
    scroll_settings(alice, False)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/verified-sessions.png")
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    alice.see("Aster", left=440)
    scroll_settings(laptop, False)
    laptop.see("Verified")
    print("PASS: an unverified laptop could not verify other sessions. Both windows cancelled once, then confirmed matching numbers. Only the laptop moved to Verified and the room draft survived.", flush=True)

    def verified_peers(app):
        return {s.rsplit(" · ", 1)[-1] for s in json.loads(app.accessible_controls("--status"))
                if s.startswith("Session: ")}

    laptop.press_button("Sessions")
    laptop.button_bounds("Verify session " + fresh)
    laptop.filter_sessions("Verified")
    until("only the original session is trusted on the laptop", lambda: verified_peers(laptop) == {trusted})
    tablet.open_settings()
    tablet.press_button("Sessions")
    tablet.button_bounds("Verify session")
    tablet.filter_sessions("Verified")
    tablet.press_button("Verify session")
    tablet.press_button("Verify with " + trusted)
    alice.open_settings()
    compare_sas(tablet, alice, until)
    observe = True
    for app in (tablet, alice):
        app.press_button("They match")
    for app in (tablet, alice):
        app.see("done")
    tablet.press_button("Back to sessions")
    tablet.button_bounds("Show: Verified")
    tablet.checkbox_bounds("Select all shown")
    until("tablet trusts its own signature", lambda:
          "Current session · Verified" in json.loads(tablet.accessible_controls("--status")))
    assert "Verify session" not in json.loads(tablet.accessible_controls())
    alice.press_button("Sessions")
    alice.checkbox_bounds("Select all shown")
    alice.filter_sessions("Verified")
    until("tablet and laptop both signed", lambda: verified_peers(alice) == {old, fresh})
    until("laptop retried the failed read", lambda: len(refreshes) >= 2)
    assert not verified_peers(laptop)
    assert not any(b.startswith(("Device details", "Sign out", "Select session"))
                   for b in json.loads(laptop.accessible_controls("--text")))
    resume.set()
    until("tablet appeared in the laptop's open filter", lambda: verified_peers(laptop) == {trusted, fresh})
    laptop.button_bounds("Show: Verified")
    assert len(refreshes) == 2 and refreshes[1] - refreshes[0] >= 1.9, refreshes
    print("PASS: the tablet verified itself with the original session. The laptop retried one failed device read and added the tablet to its open Verified list without a manual refresh.", flush=True)
    token = tablet.session()["session"]["access_token"]
    with urlopen(Request(server + "/_matrix/client/v3/logout", b"{}", {"Authorization":"Bearer " + token})):
        pass
    until("signed-out tablet left the laptop's list", lambda: verified_peers(laptop) == {trusted}, timeout=80)
    laptop.button_bounds("Show: Verified")
    print("PASS: the same open Verified list removed the tablet after sign-out.", flush=True)

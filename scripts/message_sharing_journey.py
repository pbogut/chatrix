"""Share a link with the other participant and open the sent event."""
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


def run(alice, bob, until):
    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    room = alice.selected()
    alice.send("Larkspur")
    until("Larkspur in the timeline", lambda: int(alice.see("Larkspur", left=440)["top"]) < 665)
    alice.type_message("MapleDraft", left=440)
    alice.see("MapleDraft", left=440)
    selected = "Link to selected message"
    latest = "Link to most recent message"

    def checked(label, value):
        expected = "" if value is None else json.dumps(value)
        until(f"{label}: {expected or 'dismissed'}", lambda:
              alice.accessible_controls("--checked", label).strip() == expected)

    def share():
        event = alice.see("Larkspur", left=440)
        alice.xdo("mousemove", "--window", alice.window, int(event["left"]) + 4, int(event["top"]) + 4, "click", 3)
        alice.press_button("Share")
        checked(selected, True)

    def copy_link(width=1120):
        # Room info also offers Copy link behind the dialog.
        x, y, w, h = alice.button_bounds("Copy link", width//2 - 280, width//2 + 220)
        alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
        until("copy confirmed", lambda: "Link copied" in json.loads(alice.accessible_controls()))
        return alice.run("xclip", "-selection", "clipboard", "-o").stdout

    def scan():
        screenshot = alice.config.parent / "share-code.png"
        alice.run("import", "-window", alice.window, str(screenshot))
        return subprocess.run(["zbarimg", "-q", "--raw", str(screenshot)], capture_output=True, text=True).stdout.strip()

    opened = Path(alice.env["CHATRIX_OPENED_URL"])
    def open_service(name, prefix, key, expected):
        alice.press_button(name)
        url = until(name + " opened by the OS", lambda: opened.exists() and
                    opened.read_text().startswith(prefix) and opened.read_text().strip())
        assert parse_qs(urlsplit(url).query)[key] == [expected], url

    share()
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-share-message.png")
    bounds = alice.button_bounds("Copy link")
    print("Chatrix Share copy and close:", bounds, alice.button_bounds("Close"), flush=True)
    assert bounds[0] == 352 and bounds[1] in (492, 493) and bounds[2:] == [416, 48], bounds
    for i, name in enumerate(("Facebook", "Twitter", "LinkedIn", "Reddit", "Email")):
        assert alice.button_bounds(name) == [416 + i * 60, bounds[1] + 72, 48, 48], name
    alice.xdo("key", "Tab")
    until("Share focused the link choice", lambda:
          selected in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "shift+Tab")
    until("Share wrapped back to Close", lambda: "Close" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Tab")
    until("Share wrapped to the first option", lambda:
          selected in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "space")
    checked(selected, False)
    alice.xdo("key", "space")
    checked(selected, True)
    started = time.monotonic()
    event_link = copy_link()
    until("scannable message permalink", lambda: scan() == event_link)
    alice.button_bounds("Copy link")
    elapsed = time.monotonic() - started
    assert 1.9 <= elapsed <= 5, elapsed
    print(f"PASS: Space toggled the selected event and Copy link returned after {elapsed:.2f} seconds.", flush=True)
    assert not opened.exists()
    for service, base, key in [("Facebook", "https://www.facebook.com/sharer/sharer.php?", "u"),
                               ("Twitter", "https://twitter.com/home?", "status"),
                               ("LinkedIn", "https://www.linkedin.com/shareArticle?mini=true&", "url"),
                               ("Reddit", "https://www.reddit.com/submit?", "url")]:
        open_service(service, base, key, event_link)
    target = unquote(urlsplit(event_link).fragment.partition("?")[0])
    assert target.startswith("/" + room + "/$"), event_link
    def click_choice(label):
        x, y, w, h = json.loads(alice.accessible_controls("--checkbox-bounds", label))
        alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
    click_choice(selected)
    checked(selected, False)
    room_link = copy_link()
    until("scannable room permalink", lambda: scan() == room_link)
    open_service("Email", "mailto:?", "body", room_link)
    assert unquote(urlsplit(room_link).fragment.partition("?")[0]) == "/" + room, room_link
    alice.xdo("key", "Escape")
    checked(selected, None)
    alice.see("MapleDraft", left=440)
    alice.press_button("Room info")
    alice.click_room_action("Share room")
    checked(latest, False)
    assert copy_link() == room_link
    click_choice(latest)
    checked(latest, True)
    assert copy_link() == event_link
    alice.press_button("Close")
    alice.see("MapleDraft", left=440)
    checked(latest, None)
    alice.button_bounds("Share room")
    print("PASS: Room info shared the room by default. Selecting the most recent message copied Larkspur's event link; closing kept the panel and draft.", flush=True)
    alice.click_room_action("People")
    alice.open_member("bob")
    alice.xdo("mousemove", "--window", alice.window, 944, 540, "click", "--repeat", 12, 5)
    x, y, w, h = alice.button_bounds("Save contact")
    alice.xdo("mousemove", "--window", alice.window, x+w//2, y-26, "click", 1, "type", "Juniper")
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/profile-label.png")
    alice.press_button("Save contact")
    alice.button_bounds("Remove contact")
    alice.xdo("mousemove", "--window", alice.window, 944, 540, "click", "--repeat", 12, 4)
    for member in ("bob", "alice"):
        if member == "alice":
            alice.open_member(member)
            alice.xdo("windowsize", "--sync", alice.window, 640, 740)
            until("narrow profile", lambda: alice.button_bounds("Share profile")[0] < 640)
        width = 1120 if member == "bob" else 640
        user = f"@{member}:chatrix.test"
        x, y, w, h = alice.button_bounds("Copy Matrix ID")
        alice.xdo("mousemove", "--window", alice.window, x+w-10, y+h//2, "click", 1)
        alice.button_bounds("Matrix ID copied")
        assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == user
        alice.focus_button("Share profile")
        alice.xdo("key", "Return")
        bounds = alice.button_bounds("Copy link", 0, width)
        assert bounds[0] == (width - 416)//2 and bounds[1] in (469, 470) and bounds[2:] == [416, 48], bounds
        checked(selected, None)
        checked(latest, None)
        alice.xdo("key", "Tab")
        until("Copy link is first", lambda: "Copy link" in json.loads(alice.accessible_controls("--focused")))
        link = copy_link(width)
        assert unquote(link) == "https://matrix.to/#/" + user, link
        until("scannable profile link", lambda: scan() == link)
        if member == "bob":
            open_service("Reddit", "https://www.reddit.com/submit?", "url", link)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/share-{member}.png")
        alice.xdo("key", "Escape")
        until("returned to Share profile", lambda: "Share profile" in json.loads(alice.accessible_controls("--focused")))
        if member == "bob":
            alice.press_button("Back to People")
            alice.button_bounds("View member profile: Juniper")
            alice.button_bounds("Outside space", 68, 440)
            alice.press_button("Room Options")
            alice.press_button("Filter rooms")
            alice.button_bounds("Close room filter")
            alice.xdo("type", "jUniPer")
            until("DM by private label", lambda: "Workshop DM" in (labels := json.loads(alice.accessible_controls()))
                  and "Outside space" not in labels)
            alice.press_button("Close room filter")
            alice.press_button("Outside space")
            alice.button_bounds("Room info: Outside space")
            alice.xdo("key", "ctrl+k")
            alice.button_bounds("Close room switcher")
            alice.xdo("type", "jUniPer")
            until("only the DM in Ctrl+K", lambda: "Open Workshop DM" in (labels := json.loads(alice.accessible_controls()))
                  and "Open Encrypted workshop" not in labels)
            for width in (1120, 640):
                alice.xdo("windowsize", "--sync", alice.window, width, 740)
                card_width = width * 3 // 5
                until("picker centered", lambda: alice.button_bounds("Open Workshop DM")[0] == (width - card_width)//2 + 16)
                x, y, w, h = alice.button_bounds("Open Workshop DM")
                assert (w, h) == (card_width - 42, 36), (x, y, w, h)
                until("DM picture painted in the picker", lambda:
                      alice.color_area((42, 191, 206), f"24x{h}+{x+4}+{y}") > 390)
                alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/picker-contact-{width}.png")
            alice.xdo("key", "Return")
            alice.see("MapleDraft", left=82)
            alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
            alice.see("MapleDraft", left=440)
            event = alice.see("Larkspur", left=440)
            alice.xdo("mousemove", "--window", alice.window, int(event["left"]) + 4, int(event["top"]) + 4, "click", 3)
            alice.press_button("Forward")
            alice.button_bounds("Send: Encrypted workshop")
            alice.xdo("type", "juniper")
            until("Forward by label", lambda: "Send: Workshop DM" in (labels := json.loads(alice.accessible_controls()))
                  and "Send: Encrypted workshop" not in labels)
            alice.xdo("key", "Escape")
            alice.open_member("Juniper")
            alice.press_button("Remove contact")
            until("label removed", lambda: "Remove contact" not in json.loads(alice.accessible_controls()))
        alice.press_button("Back to People")
        until("profile closed", lambda: "Close profile" not in json.loads(alice.accessible_controls()))
        if member == "bob":
            alice.xdo("key", "ctrl+k")
            alice.button_bounds("Close room switcher")
            alice.xdo("type", "Juniper")
            alice.see("matching")
            assert "Open Workshop DM" not in json.loads(alice.accessible_controls())
            alice.xdo("key", "Escape")
            print("PASS: Filter rooms, Ctrl+K and Forward found Bob's DM by Juniper. Enter restored MapleDraft. Removing the label cleared the match.", flush=True)
    alice.xdo("windowsize", "--sync", alice.window, 1120, 740)
    alice.see("MapleDraft", left=440)
    print("PASS: Bob's private label stayed out of Copy Matrix ID and Share profile. Both profile QR codes matched their links and Escape restored focus.", flush=True)
    bob.open_directory()
    field = bob.see("Name", right=438)
    bob.xdo("mousemove", "--window", bob.window, int(field["left"]) + 4, int(field["top"]) + 4, "click", 1)
    bob.xdo("type", event_link)
    bob.xdo("key", "Return")
    bob.see("Larkspur", left=440)
    assert bob.selected() == room
    print("PASS: Share copied an event link and a room-only link. Bob opened the event from another room; Escape returned Alice to her room draft.", flush=True)
    for qr, social in [(False, True), (True, False)]:
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"setting_defaults": {
            "UIFeature.shareQrCode": qr, "UIFeature.shareSocial": social}}))
        alice.start()
        share()
        assert (scan() == event_link) if qr else not scan()
        controls = json.loads(alice.accessible_controls())
        assert all((name in controls) == social for name in ("Facebook", "Twitter", "LinkedIn", "Reddit", "Email")), controls
        assert copy_link() == event_link
        alice.xdo("mousemove", "--window", alice.window, 100, 34, "click", 1)
        checked(selected, None)
        assert alice.selected() == room
        alice.see("MapleDraft", left=440)
    print("PASS: both QR codes decoded to the copied links. Four social buttons opened the event URL; email opened a draft with the room URL. Disabling either set of controls left the other available after restart.", flush=True)

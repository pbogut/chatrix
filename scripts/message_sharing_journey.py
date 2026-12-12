"""Share a link with the other participant and open the sent event."""
import json
import subprocess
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

    def share():
        event = alice.see("Larkspur", left=440)
        alice.xdo("mousemove", "--window", alice.window, int(event["left"]) + 4, int(event["top"]) + 4, "click", 3)
        alice.press_button("Share")
        until("share dialog", lambda: "Link to this message: on" in json.loads(alice.accessible_controls()))

    def copy_link():
        # Room info also offers Copy link behind the dialog.
        x, y, w, h = alice.button_bounds("Copy link", 280, 780)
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
    alice.xdo("key", "Tab")
    until("Share focused the link choice", lambda:
          "Link to this message: on" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "shift+Tab")
    until("Share wrapped back to Close", lambda: "Close" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "Tab")
    until("Share wrapped to the first option", lambda:
          "Link to this message: on" in json.loads(alice.accessible_controls("--focused")))
    event_link = copy_link()
    until("scannable message permalink", lambda: scan() == event_link)
    assert not opened.exists()
    for service, base, key in [("Facebook", "https://www.facebook.com/sharer/sharer.php?", "u"),
                               ("Twitter", "https://twitter.com/home?", "status"),
                               ("LinkedIn", "https://www.linkedin.com/shareArticle?mini=true&", "url"),
                               ("Reddit", "https://www.reddit.com/submit?", "url")]:
        open_service(service, base, key, event_link)
    target = unquote(urlsplit(event_link).fragment.partition("?")[0])
    assert target.startswith("/" + room + "/$"), event_link
    alice.press_button("Link to this message: on")
    room_link = copy_link()
    until("scannable room permalink", lambda: scan() == room_link)
    open_service("Email", "mailto:?", "body", room_link)
    assert unquote(urlsplit(room_link).fragment.partition("?")[0]) == "/" + room, room_link
    alice.xdo("key", "Escape")
    until("Share dismissed", lambda: "Link to this message: off" not in json.loads(alice.accessible_controls()))
    alice.see("MapleDraft", left=440)
    alice.press_button("Room info")
    alice.press_button("Share room")
    alice.button_bounds("Link to most recent message: off")
    assert copy_link() == room_link
    alice.press_button("Link to most recent message: off")
    assert copy_link() == event_link
    alice.press_button("Close")
    alice.see("MapleDraft", left=440)
    until("room dialog closed", lambda: "Link to most recent message: on" not in json.loads(alice.accessible_controls()))
    alice.button_bounds("Share room")
    print("PASS: Room info shared the room by default. Selecting the most recent message copied Larkspur's event link; closing kept the panel and draft.", flush=True)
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
        until("outside click dismissed Share", lambda: "Link to this message: on" not in json.loads(alice.accessible_controls()))
        assert alice.selected() == room
        alice.see("MapleDraft", left=440)
    print("PASS: both QR codes decoded to the copied links. Four social buttons opened the event URL; email opened a draft with the room URL. Disabling either set of controls left the other available after restart.", flush=True)

"""Read two backdated Matrix messages on either side of Honolulu midnight."""
import json
from datetime import datetime, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, other_device, server, until):
    alice.sign_in()
    session = alice.session()["session"]

    def api(token, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        request = Request(server + "/_matrix/client/v3/" + path, data, headers, method=method)
        with urlopen(request) as response:
            return json.load(response)

    # Application services can supply an origin timestamp on ordinary sends.
    bot = "directory-fixture-token"
    room = api(bot, "POST", "createRoom", {"name":"Sundial", "preset":"public_chat"})["room_id"]
    path = "rooms/" + quote(room, safe="") + "/"
    api(session["access_token"], "POST", path + "join", {})
    instants = [datetime(2024, 1, 15, 9, 59, tzinfo=timezone.utc),
                datetime(2024, 1, 15, 10, 1, tzinfo=timezone.utc)]
    for when, text in zip(instants, ("Crocus", "Cyclamen")):
        ts = int(when.timestamp() * 1000)
        sent = api(bot, "PUT", path + f"send/m.room.message/{text}?ts={ts}",
                   {"msgtype":"m.text", "body":text})["event_id"]
        assert api(bot, "GET", path + "event/" + quote(sent, safe=""))["origin_server_ts"] == ts

    def open_room(device):
        if "Dismiss sections announcement" in json.loads(device.accessible_controls()):
            device.press_button("Dismiss sections announcement")
        device.press_button("All")
        room_button = until("Sundial in the room list", lambda: next((name for name in
            json.loads(device.accessible_controls()) if name.split(",")[0] == "Sundial"), None))
        device.press_button(room_button)
        device.see("Cyclamen", left=440)

    def set_zone(device, zone):
        device.open_settings()
        device.press_button("Preferences")
        device.press_button("Set timezone")
        if zone:
            device.click("timezones", dy=28)
            device.xdo("type", zone)
            device.press_button(zone)
        else:
            device.press_button("Use system timezone")
        device.press_button("Back to chat")

    def check(device, labels):
        def shown():
            words = [w["text"] for w in device.words(enlarged=True, region=(440, 1120))]
            return all(any(label.replace("-", "") in word.replace("-", "") for word in words) for label in labels)
        until(f"{device.name} displayed {labels}", shown)

    open_room(alice)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Always show timestamps: off")
    alice.press_button("Back to chat")
    x, y, _, h = json.loads(alice.accessible_controls("--bounds", "Send message"))
    alice.xdo("mousemove", "--window", alice.window, x - 40, y + h // 2, "click", 1, "type", "Calendula")
    set_zone(alice, "Pacific/Honolulu")
    hawaii = ["2024-01-14", "23:59", "2024-01-15", "00:01"]
    check(alice, hawaii)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    check(alice, hawaii)
    alice.see("Calendula", left=440)
    laptop = other_device()
    laptop.sign_in("alice")
    open_room(laptop)
    local = [t.astimezone().strftime("%H:%M") for t in instants]
    check(laptop, local)
    set_zone(laptop, "Asia/Tokyo")
    check(laptop, ["2024-01-15", "18:59", "19:01"])
    check(alice, hawaii)
    set_zone(alice, None)
    check(alice, local)
    print("PASS: Honolulu split the messages at midnight and showed 23:59 and 00:01 after restart. Tokyo showed the same events at 18:59 and 19:01 on one date. Reset restored the system clock without losing the draft.", flush=True)

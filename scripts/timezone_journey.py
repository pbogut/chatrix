"""Read two backdated Matrix messages on either side of Honolulu midnight."""
import json
import os
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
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

    def timezone_settings(device):
        device.open_settings()
        device.press_button("Preferences")
        device.press_button("Set timezone")

    def set_zone(device, zone):
        timezone_settings(device)
        if zone:
            device.click("timezones", dy=28)
            device.xdo("type", zone)
            device.press_button(zone)
        else:
            device.press_button("Use system timezone")
        device.press_button("Back to chat")

    def check(device, labels):
        def shown():
            clocks = {s.split()[-1] for s in json.loads(device.accessible_controls()) if s.startswith("Go to message: ")}
            dates = [label for label in labels if ":" not in label]
            text = " ".join(w["text"] for w in device.words(enlarged=True, region=(440, 1120))) if dates else ""
            return all(label in clocks if ":" in label else label in text for label in labels)
        until(f"{device.name} displayed {labels}", shown)

    open_room(alice)
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Always show timestamps: off")
    alice.press_button("Back to chat")
    x, y, _, h = json.loads(alice.accessible_controls("--bounds", "Send message"))
    alice.xdo("mousemove", "--window", alice.window, x - 40, y + h // 2, "click", 1, "type", "Calendula")
    set_zone(alice, "Pacific/Honolulu")
    hawaii = ["Sun, Jan 14, 2024", "23:59", "Mon, Jan 15, 2024", "00:01"]
    check(alice, hawaii)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    check(alice, hawaii)
    alice.see("Calendula", left=440)
    laptop = other_device("laptop")
    laptop.sign_in("alice")
    open_room(laptop)
    local = [t.astimezone().strftime("%H:%M") for t in instants]
    check(laptop, local)
    set_zone(laptop, "Asia/Tokyo")
    check(laptop, ["Mon, Jan 15, 2024", "18:59", "19:01"])
    check(alice, hawaii)
    set_zone(alice, None)
    check(alice, local)
    print("PASS: Honolulu split the messages at midnight and showed 23:59 and 00:01 after restart. Tokyo showed the same events at 18:59 and 19:01 on one date. Reset restored the system clock without losing the draft.", flush=True)

    keys = ("m.tz", "us.cloke.msc4175.tz")
    profile_path = "profile/" + quote(session["user_id"], safe="")
    original = api(bot, "GET", profile_path)
    assert not any(key in original for key in keys)
    alice.enable_device_tools()
    alice.edit_device_only("userTimezone", "Pacific/Honolulu", "Pacific/Honolulu",
                           invalid="Moon/Sea", error_word="unknown")
    check(alice, hawaii)
    check(laptop, ["18:59", "19:01"])
    alice.edit_device_only("userTimezone", None, "")
    check(alice, local)
    alice.see("Calendula", left=440)
    print("PASS: the explorer rejected an unknown zone, split Honolulu across midnight and restored system time. Tokyo and the draft stayed intact.", flush=True)
    if os.environ.get("SYNAPSE_IMAGE", "").endswith(":v1.99.0"):
        timezone_settings(laptop)
        laptop.see("publishing")
        assert not any(name.startswith("Publish timezone on public profile") for name in json.loads(laptop.accessible_controls()))
        alice.press_button("Quick settings")
        alice.press_button("Developer tools")
        alice.press_button("Settings explorer")
        alice.press_button("userTimezonePublish")
        alice.button_bounds("Back to settings list")
        alice.see("requires")
        assert "Edit Device" not in json.loads(alice.accessible_controls())
        print("PASS: Synapse 1.99 offered local timezone selection but no public timezone switch.", flush=True)
        return
    def published(zone):
        profile = api(bot, "GET", profile_path)
        assert {k:v for k, v in profile.items() if k not in keys} == original
        return all(profile.get(key) == zone for key in keys)
    timezone_settings(laptop)
    laptop.press_button("Publish timezone on public profile: off")
    until("both public profile fields set by laptop", lambda: published("Asia/Tokyo"))
    laptop.press_button("Back to chat")
    set_zone(laptop, "Europe/Paris")
    until("public timezone follows the opted-in device", lambda: published("Europe/Paris"))
    set_zone(alice, "Pacific/Honolulu")
    alice.edit_device_only("userTimezonePublish", False, "false")
    alice.edit_device_only("userTimezonePublish", None, "false")
    assert published("Europe/Paris")
    bob = other_device("bob")
    bob.sign_in()
    def open_alice():
        if "Dismiss sections announcement" in json.loads(bob.accessible_controls()):
            bob.press_button("Dismiss sections announcement")
        x, y, _, h = json.loads(bob.accessible_controls("--bounds", "Send message"))
        bob.xdo("mousemove", "--window", bob.window, x - 40, y + h // 2, "click", 1, "type", "/whois @alice:chatrix.test")
        bob.press_button("Send message")
        bob.see("Private")
    def has_clock(zone):
        words = " ".join(w["text"] for w in bob.words(enlarged=True))
        return zone in words and datetime.now(ZoneInfo(zone)).strftime("%H:%M") in words
    open_alice()
    until("Alice's Paris time on Bob's contact card", lambda: has_clock("Europe/Paris"))
    bob.press_button("Close profile")
    laptop.xdo("key", "alt+F4")
    assert laptop.app.wait(timeout=15) == 0
    laptop.start()
    timezone_settings(laptop)
    laptop.press_button("Publish timezone on public profile: on")
    until("both timezone properties removed", lambda: published(None))
    laptop.press_button("Back to chat")
    check(laptop, ["10:59", "11:01"])
    open_alice()
    assert "Europe/Paris" not in " ".join(w["text"] for w in bob.words(enlarged=True))
    bob.press_button("Close profile")
    # Older clients may have published only the MSC4175 property.
    legacy = keys[1]
    api(session["access_token"], "PUT", profile_path + "/" + legacy, {legacy:"Asia/Tokyo"})
    open_alice()
    until("legacy-only timezone on the contact card", lambda: has_clock("Asia/Tokyo"))
    bob.press_button("Close profile")
    api(session["access_token"], "DELETE", profile_path + "/" + legacy)
    print("PASS: Bob's contact card showed Alice's current Paris time, removed it after withdrawal, and read Tokyo from a legacy-only profile.", flush=True)
    print("PASS: a peer read both timezone properties only after opt-in. The laptop updated them from Tokyo to Paris; the other device's local timezone did not overwrite them. Turning publication off after restart removed both properties and kept the local Paris clock.", flush=True)
    alice.edit_device_only("userTimezonePublish", True, "true")
    until("explorer published Honolulu", lambda: published("Pacific/Honolulu"))
    laptop.xdo("key", "alt+F4")
    assert laptop.app.wait(timeout=15) == 0
    laptop.start()
    check(laptop, ["10:59", "11:01"])
    assert published("Pacific/Honolulu")
    alice.edit_device_only("userTimezone", "Asia/Tokyo", "Asia/Tokyo")
    until("explorer updated both timezone fields", lambda: published("Asia/Tokyo"))
    alice.edit_device_only("userTimezonePublish", None, "false")
    until("publication reset withdrew both fields", lambda: published(None))
    check(alice, ["18:59", "19:01"])
    alice.see("Calendula", left=440)
    saved = json.loads((alice.data / alice.session()["store"] / "appearance.json").read_text())
    assert "userTimezonePublish" not in saved and "timezoneRemovalPending" not in saved
    print("PASS: a nonpublishing device left the other device's profile intact, including after restart. Resetting the publishing device removed both properties and kept Tokyo time.", flush=True)

    now = datetime.now(ZoneInfo("Asia/Tokyo"))
    recent = [now - timedelta(days=days) for days in (3, 1, 0)]
    for when, text in zip(recent, ("Borage", "Hyssop", "Mint")):
        api(bot, "PUT", path + f"send/m.room.message/{text}?ts={int(when.timestamp() * 1000)}",
            {"msgtype":"m.text", "body":text})
    check(alice, [recent[0].strftime("%A"), "Yesterday", "Today", "Mint"])
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    config = alice.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment.setdefault("setting_defaults", {})["UIFeature.timelineEnableRelativeDates"] = False
    config.write_text(json.dumps(deployment))
    alice.start()
    check(alice, [when.strftime("%a, %b %-d, %Y") for when in recent] + ["Mint"])
    alice.see("Calendula", left=440)
    print("PASS: Tokyo showed a weekday, Yesterday and Today. Disabling relative dates restored all three full dates after restart and kept the draft.", flush=True)

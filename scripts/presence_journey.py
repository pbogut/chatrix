"""Observe Bob's presence without his desktop syncing him back online."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, server, until):
    def api(method, path, body, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(server + "/_matrix/client/v3/" + path, json.dumps(body).encode(), headers, method=method)
        with urlopen(request, timeout=15) as result:
            return json.load(result)

    bob = api("POST", "login", {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":"bob"},
                                "password":"chatrix-test-password"})

    def set_presence(state):
        api("PUT", "presence/" + quote(bob["user_id"], safe="") + "/status",
            {"presence":state}, bob["access_token"])

    def indicator(label, header):
        region = ("440", "1120") if header else ("68", "440")
        return alice.accessible_controls("--image-bounds", label, *region).strip()

    def check(label, color, header=False):
        rect = until(f"{label} in " + ("header" if header else "room list"), lambda: indicator(label, header))
        x, y, w, h = json.loads(rect)
        assert (w, h) == (8, 8), rect
        if header:
            assert (x, y) == (490, 42), rect
        else:
            assert x == 116 and y > 150, rect
        area = f"8x8+{x}+{y}"
        until(f"visible {label} dot", lambda: alice.text_ink(color, area))
        # Ignore the antialiased edge. The offline ring has an empty centre,
        # Busy has a horizontal cutout and the other two dots are solid.
        center = alice.color_area(color, f"4x4+{x+2}+{y+2}")
        assert center == {"Offline":0, "Busy":8}.get(label, 16), (label, center)

    def people(label, color):
        x, y, w, h = alice.button_bounds("View member profile: bob", 800, 1120)
        def badge():
            return alice.accessible_controls("--image-bounds", "bob: " + label, "800", "1120").strip()
        rect = json.loads(until("Bob's " + label + " presence in People", badge))
        # A 32 px avatar sits in the row's 55 px content area above a 1 px border.
        assert rect == [x + 42, y + (h - 1 - 32) // 2 + 22, 8, 8], (rect, x, y, w, h)
        until("visible member dot", lambda: alice.text_ink(color, f"8x8+{rect[0]}+{rect[1]}"))

    alice.login()
    # Bob isn't syncing. Set his short-lived online state after Alice's login and theme changes.
    set_presence("online")
    check("Online", (18, 154, 120))
    assert not indicator("Online", True)
    people("Online", (18, 154, 120))
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/people-online.png")
    alice.open_member("bob")
    def profile_status(label):
        bounds = json.loads(until("profile status: " + label, lambda:
            alice.accessible_controls("--status-bounds", label, "800", "1120").strip()))
        assert bounds[1] == 280 and bounds[3] == 20, bounds
    profile_status("Online")
    set_presence("unavailable")
    profile_status("Away")
    alice.press_button("Back to People")
    people("Away", (74, 79, 85))
    set_presence("online")
    people("Online", (18, 154, 120))
    alice.click("DM", left=70, right=438)
    alice.button_bounds("Room info: Workshop DM")
    if "View member profile: bob" not in json.loads(alice.accessible_controls()):
        alice.open_room_people()
    alice.type_message("Juniper")
    check("Online", (18, 154, 120), True)
    for state, label, color in (("unavailable", "Away", (74, 79, 85)),
                                ("org.matrix.msc3026.busy", "Busy", (101, 108, 118)),
                                ("offline", "Offline", (101, 108, 118))):
        set_presence(state)
        check(label, color)
        check(label, color, True)
        people(label, color)
    print("PASS: Bob's 8 px dot in People changed live in the group and followed all four states in the DM.", flush=True)
    alice.see("Juniper", left=440)
    print("PASS: the list and DM header followed Bob through online, away, busy and offline. Both dots measured 8 px. The group header had no dot and the draft survived.", flush=True)

    def restart(url):
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        (alice.config / "config.json").write_text(json.dumps({"enable_presence_by_hs_url":{url:False}}))
        alice.start()
        alice.button_bounds("Room info: Workshop DM")
        alice.see("Juniper", left=440)

    set_presence("online")
    check("Online", (18, 154, 120))
    restart(server)
    alice.button_bounds("View member profile: bob", 800, 1120)
    assert not any(alice.accessible_controls("--image-bounds", "bob: " + label).strip()
                   for label in ("Offline", "Online", "Away", "Busy"))
    assert not any(indicator(label, header) for label in ("Offline", "Online", "Away", "Busy") for header in (True, False))
    alice.open_member("bob")
    assert not {"Offline", "Online", "Away", "Busy"} & set(json.loads(alice.accessible_controls("--status")))
    alice.press_button("Close profile")
    until("Close dismissed the profile and People", lambda: not {"Close profile", "View member profile: bob"}
          & set(json.loads(alice.accessible_controls())))
    alice.open_room_people()
    print("PASS: Bob's profile changed from Online to Away, hid presence for a disabled homeserver and distinguished Back from Close.", flush=True)
    restart("https://elsewhere.test")
    set_presence("online")
    people("Online", (18, 154, 120))
    check("Online", (18, 154, 120), True)
    check("Online", (18, 154, 120))
    print("PASS: disabling presence for Alice's homeserver hid both indicators after restart. Disabling it for a different server restored both.", flush=True)

    def badge(label, color):
        # Bob has no live sync to renew his presence while we exercise the menus.
        set_presence("online")
        x, y, w, h = json.loads(until(label, lambda: indicator(label, False)))
        assert x == 112 and y > 150 and w == h == 16, (label, x, y, w, h)
        until("visible " + label, lambda: alice.text_ink(color, f"16x16+{x}+{y}"))
        assert not indicator("Online", False)
        check("Online", (18, 154, 120), True)

    def priority(action):
        x, y, w, h = alice.button_bounds("Workshop DM", 68, 440)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 3)
        alice.press_button(action + " for Workshop DM")

    def join_rule(rule):
        api("PUT", "rooms/" + quote(alice.selected(), safe="") + "/state/m.room.join_rules/",
            {"join_rule":rule}, alice.session()["session"]["access_token"])

    join_rule("public")
    badge("This room is public", (122, 172, 244))
    priority("Set low priority")
    badge("This is a low priority room", (101, 108, 118))
    assert not indicator("This room is public", False)
    priority("Restore priority")
    badge("This room is public", (122, 172, 244))
    join_rule("invite")
    set_presence("online")
    check("Online", (18, 154, 120))
    alice.see("Juniper", left=440)
    print("PASS: the public globe replaced the list presence dot. Low priority replaced the globe. Restoring priority and closing the room restored the dot. The header kept Bob's presence and the draft survived.", flush=True)

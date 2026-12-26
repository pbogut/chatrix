"""Send Element's effect commands and sample the particles in the real timeline."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data
from timeline_visibility_journey import open_dm, room_overrides


def run(app, server, until, new_desktop):
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    app.click("DM", left=70, right=438)
    app.see("Workshop", left=440)
    session = app.session()["session"]

    def request(path, content=None, method=None, token=None):
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             data=json.dumps(content).encode() if content is not None else None,
                             headers={"Authorization":"Bearer " + (token or session["access_token"]),
                                      "Content-Type":"application/json"}, method=method), timeout=10) as response:
            return json.load(response)

    peer = request("login", {"type":"m.login.password", "identifier":{"type":"m.id.user", "user":"bob"},
                             "password":"chatrix-test-password"})["access_token"]
    api = "rooms/" + quote(app.selected(), safe="") + "/"
    def send(command):
        x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
        app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1)
        app.xdo("type", command)
        app.press_button("Send message")
    def post(body, relation=None, kind="m.text"):
        content = {"msgtype":kind, "body":body + " 🎉" if kind == "m.text" else body}
        if relation:
            content["m.relates_to"] = {"rel_type":"m.thread", "event_id":relation,
                                       "m.in_reply_to":{"event_id":relation}, "is_falling_back":True}
        return request(api + "send/m.room.message/" + str(time.monotonic_ns()), content, "PUT", peer)["event_id"]
    def lookup(kind, body):
        for event in request(api + "messages?dir=b&limit=18", token=peer)["chunk"]:
            content = event["content"]
            if content.get("msgtype") == kind and content.get("body") == body:
                assert content.get("m.mentions") == {}, content
                return event["event_id"]
    def confetti(device=app):
        return device.color_area((252,83,125), "660x555+442+85") > 30
    def preferences():
        app.open_settings()
        app.press_button("Preferences")
    def motion(value):
        app.run("gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop", "--object-path",
                "/org/freedesktop/portal/desktop", "--method", "test.chatrix.Appearance.SetReducedMotion", str(value))

    root = post("Dahlia")
    until("pink confetti from Bob's emoji", confetti, timeout=6)
    until("particles cleared", lambda: not confetti())
    app.see("Dahlia", left=440)
    for command, kind in [
        ("confetti","nic.custom.confetti"), ("fireworks","nic.custom.fireworks"),
        ("rainfall","io.element.effect.rainfall"), ("snowfall","io.element.effect.snowfall"),
        ("spaceinvaders","io.element.effects.space_invaders"), ("hearts","io.element.effect.hearts"),
    ]:
        body = "Orchard " + command
        send("/" + command + " " + body)
        until("Bob received " + kind, lambda: lookup(kind, body))
    send("/snowfall")
    until("Bob received the fallback emote", lambda: lookup("m.emote", "sends snowfall ❄"))
    print("PASS: Bob received all six effect message types with their text, and /snowfall without text sent the fallback emote. Bob's ordinary party emoji animated in the room and then cleared.", flush=True)

    key = "im.vector.web.settings"
    settings = account_data(server, session, key)
    account_data(server, session, key, {**settings, "gardeningFixture": "mint"})
    preferences()
    app.press_button("Show chat effects: on")
    app.press_button("Back to chat")
    until("account preference synced", lambda: account_data(server, session, key).get("showChatEffects") is False)
    post("Azalea", kind="nic.custom.confetti")
    app.see("Azalea", left=440)
    assert not confetti()
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Azalea", left=440)
    assert not confetti()
    preferences()
    app.press_button("Restore default chat effects")
    app.press_button("Back to chat")
    post("Gardenia")
    until("inherited animation", confetti, timeout=6)
    motion(1)
    until("reduced motion stopped the active effect", lambda: not confetti(), timeout=3)
    post("Iris")
    app.see("Iris", left=440)
    assert not confetti()
    send("/devtools")
    app.press_button("Settings explorer")
    app.press_button("showChatEffects")
    def effective(value):
        until("chat effects " + value, lambda: {"Value: " + value, "Value in this room: " + value}
              <= set(json.loads(app.accessible_controls("--status"))))
    effective("false")
    assert not any(name.startswith("Edit ") for name in json.loads(app.accessible_controls()))
    motion(0)
    effective("true")
    app.press_button("Edit Device")
    app.xdo("key", "ctrl+a", "type", "false")
    motion(1)
    until("effect editor locked", lambda: app.accessible_controls("--can-press", "Save setting value").strip() == "false")
    app.press_button("Cancel setting edit")
    effective("false")
    motion(0)
    effective("true")
    app.press_button("Close")
    print("PASS: reduced motion forced both explorer values off and locked an open editor. Restoring motion kept the original settings.", flush=True)
    post("Aster")
    until("system animation restored", confetti, timeout=6)
    until("previous animation expired", lambda: not confetti())
    reply = post("Crocus", root)
    until("thread reply reached the homeserver", lambda: request(api + "event/" + quote(reply, safe=""))["content"].get("m.relates_to"))
    time.sleep(0.6)
    assert not confetti()
    settings = account_data(server, session, key)
    assert settings["gardeningFixture"] == "mint" and "showChatEffects" not in settings
    print("PASS: disabling effects kept the incoming text; reset restored animation and preserved unrelated account data. Linux reduced motion stopped a running effect and suppressed the next one. A thread emoji did not animate the room.", flush=True)

    laptop = new_desktop()
    open_dm(laptop)
    flowers = iter("Jasmine Magnolia Tulip Violet Poppy Lily Cosmos Peony Zinnia Heather Orchid".split())
    def check(shown, synced, body=None):
        body = body or next(flowers)
        devices = (app, laptop)
        until("both timelines clear", lambda: not any(confetti(d) for d in devices))
        post(body, kind="nic.custom.confetti")
        # OCR can take longer than the four-second effect. Sample both screens
        # throughout playback while checking delivery independently.
        animated = set()
        with ThreadPoolExecutor(max_workers=2) as pool:
            delivered = [pool.submit(d.see, body, left=440) for d in devices]
            end = time.monotonic() + 4
            while time.monotonic() < end or not all(f.done() for f in delivered):
                animated.update(d.name for d in devices if confetti(d))
                time.sleep(0.1)
            for delivery in delivered:
                delivery.result()
        assert (app.name in animated, laptop.name in animated) == (shown, synced), (body, animated)

    room_overrides(app, server, until, "Chat effects", "showChatEffects", check)
    room = app.selected()
    personal = account_data(server, session, key, room=room)
    shared = request(api + "state/" + key + "/")
    app.press_button("Open room settings")
    app.press_button("Timeline visibility")
    app.press_button("Show: Chat effects")
    until("personal effects enabled", lambda: account_data(server, session, key, room=room)
          == {**personal, "showChatEffects":True})
    motion(1)
    for scope in (None, "Edit shared room defaults", "Edit overrides for this room on this device", "Edit my room overrides"):
        if scope:
            app.press_button(scope)
        until("only effects locked by reduced motion", lambda:
              app.accessible_controls("--can-press", "Hide: Removed messages").strip() == "true"
              and all(app.accessible_controls("--can-press", choice + ": Chat effects").strip() == "false"
                      for choice in ("Show", "Hide", "Inherit")))
    app.press_button("Back to chat")
    check(False, True, "Primrose")
    motion(0)
    app.press_button("Open room settings")
    app.press_button("Timeline visibility")
    until("effects editable again", lambda: app.accessible_controls("--can-press", "Inherit: Chat effects").strip() == "true")
    assert app.accessible_controls("--can-press", "Show: Chat effects").strip() == "false"
    assert account_data(server, session, key, room=room) == {**personal, "showChatEffects":True}
    assert request(api + "state/" + key + "/") == shared
    app.press_button("Back to chat")
    check(True, True, "Lavender")
    print("PASS: reduced motion locked all three room editors. Only the laptop animated Primrose. Both devices animated Lavender when motion returned with the same personal Show choice.", flush=True)

"""Send Element's effect commands and sample the particles in the real timeline."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data
from timeline_visibility_journey import open_dm, room_overrides


def element(page):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    composer = page.locator(".mx_RoomView_body .mx_MessageComposer [contenteditable=true]").first
    composer.click()
    page.keyboard.type("/confetti ElmBloom @bo")
    expect(page.locator(".mx_Autocomplete_Completion_title").filter(has_text="bob")).to_be_visible()
    page.keyboard.press("Tab")
    page.keyboard.type("@ro")
    expect(page.get_by_text("Notify the whole room", exact=True)).to_be_visible()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(composer).to_have_text("")
    expect(page.locator(".mx_EventTile").filter(has_text="ElmBloom")).to_be_visible()


def run(app, server, until, new_desktop, open_element):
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
    def confetti(device=app):
        return device.color_area((252,83,125), "660x555+442+85") > 30
    def preferences():
        app.open_settings()
        app.press_button("Preferences")
    def motion(value):
        app.run("gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop", "--object-path",
                "/org/freedesktop/portal/desktop", "--method", "test.chatrix.Appearance.SetReducedMotion", str(value))

    # Turn off generic messages so Bob's feed tests the actual mention rules.
    for rule in ("room_one_to_one", "message", "encrypted_room_one_to_one", "encrypted"):
        request("pushrules/global/underride/.m.rule." + rule + "/actions", {"actions":[]}, "PUT", peer)

    def feed():
        return {n["event"]["event_id"] for n in request("notifications?limit=80", token=peer)["notifications"]
                if "notify" in n["actions"]}

    silent = set()
    def received(kind, body, mentions):
        prefix = body.split(" @")[0]
        event = until(body, lambda: next((e for e in request(api + "messages?dir=b&limit=30", token=peer)["chunk"]
                      if e["content"].get("body", "").startswith(prefix)), None))
        content = event["content"]
        assert content["msgtype"] == kind and content["body"] == body, content
        assert content.get("m.mentions") == mentions, content
        if mentions:
            until("Bob alerted for " + body, lambda: event["event_id"] in feed())
        else:
            silent.add(event["event_id"])
        print("Bob received:", content, flush=True)

    user = "@bob:chatrix.test"
    member = {"user_ids":[user]}
    both = {**member, "room":True}
    def choose(text, key="Tab", device=app):
        device.xdo("type", text)
        label = "@room: Notify the whole room"
        if text.startswith("@bo"):
            label = "Mention bob " + user
        elif text == "@al":
            label = "Mention alice @alice:chatrix.test"
        device.button_bounds(label)
        device.xdo("key", key)
        until("completion closed", lambda: label not in json.loads(device.accessible_controls()))

    assert open_element("--effects", CHATRIX_TEST_ROOM=app.selected()).wait(timeout=90) == 0
    received("nic.custom.confetti", f"ElmBloom {user} @room", both)
    app.type_message("/hearts Literal ")
    choose(user, "Escape")
    app.xdo("type", " ")
    choose("@room", "Escape")
    app.xdo("key", "Return")
    received("io.element.effect.hearts", f"Literal {user} @room", {})
    escaped = r"Escaped \[@bob:chatrix.test](<https://matrix.to/#/@bob:chatrix.test>)"
    send("/rainfall " + escaped)
    received("io.element.effect.rainfall", escaped, {})
    app.type_message("/fireworks Everyone ")
    choose("@ro")
    app.xdo("type", "today")
    app.xdo("key", "Return")
    received("nic.custom.fireworks", "Everyone @room today", {"room":True})
    app.type_message("/confetti Rosebud ")
    choose("@bo")
    choose("@bo")
    choose("@ro")
    app.xdo("type", "today")
    app.xdo("key", "Return")
    received("nic.custom.confetti", f"Rosebud {user} {user} @room today", both)

    bob = new_desktop("bob")
    bob.sign_in()
    if "Dismiss sections announcement" in json.loads(bob.accessible_controls()):
        bob.press_button("Dismiss sections announcement")
    bob.click("DM", left=70, right=438)
    bob.button_bounds("Room info: Workshop DM")
    power = api + "state/m.room.power_levels"
    levels = request(power)
    def set_level(level):
        request(power, {**levels, "users":{**levels.get("users", {}), user:level}}, "PUT")

    set_level(50)
    bob.type_message("/hearts Laurel ")
    choose("@al", device=bob)
    choose("@ro", device=bob)
    bob.xdo("type", "today")
    set_level(49)
    bob.xdo("key", "Return")
    laurel = until("Alice received Laurel", lambda: next((e["content"] for e in
                   request(api + "messages?dir=b&limit=10")["chunk"]
                   if e["content"].get("body", "").startswith("Laurel")), None))
    assert laurel["body"] == "Laurel @alice:chatrix.test @room today", laurel
    assert laurel["m.mentions"] == {"user_ids":["@alice:chatrix.test"]}, laurel
    request(power, levels, "PUT")
    print("PASS: demotion from 50 to 49 after selection removed only the room flag:", laurel, flush=True)

    bob.enable_device_tools()
    workshop = os.environ["CHATRIX_TEST_ROOM"]
    app.all_rooms()
    app.click("Encrypted", left=70, right=438)
    until("encrypted workshop selected", lambda: app.selected() == workshop)
    def history():
        bob.run("dunstctl", "close-all")
        return bob.run("dunstctl", "history").stdout

    encrypted = [
        ("Birch", f"{user} @room", {}),
        ("Juniper", user, member),
        ("Clover", f"{user} @room", both),
    ]
    for word, suffix, mentions in encrypted:
        app.type_message(f"/confetti {word} ")
        if mentions:
            choose("@bo")
            if mentions.get("room"):
                choose("@ro")
            app.xdo("key", "BackSpace")
        else:
            app.xdo("type", suffix)
            app.button_bounds("@room: Notify the whole room")
            app.xdo("key", "Escape")
        app.xdo("key", "Return")
        if mentions:
            until("Bob's desktop alerted for " + word, lambda: word in history(), 15)
    assert "Birch" not in history()
    bob.all_rooms()
    bob.click("Encrypted", left=70, right=438)
    until("Bob opened the workshop", lambda: bob.selected() == workshop)
    for word, suffix, mentions in encrypted:
        row = bob.see(word, left=440)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        bob.press_button("View source")
        bob.press_button("Copy decrypted event source")
        raw = until("copied " + word, lambda:
                    (text := bob.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
                    and word in text and text)
        clear = json.loads(raw)
        assert clear["type"] == "m.room.message" and clear["sender"] == session["user_id"]
        content = clear["content"]
        assert content["msgtype"] == "nic.custom.confetti" and content["body"] == word + " " + suffix, content
        assert content.get("m.mentions") == mentions, content
        event = clear["event_id"]
        wire = request("rooms/" + quote(workshop, safe="") + "/event/" + quote(event, safe=""), token=peer)
        assert wire["type"] == "m.room.encrypted" and "ciphertext" in wire["content"]
        assert not {"m.mentions", "body", "msgtype"} & wire["content"].keys()
        assert event not in feed()
        print("Bob decrypted:", event, content, flush=True)
        bob.press_button("Close")
    print("PASS: Bob's desktop alerted for Juniper and Clover only. All three decrypted IDs matched encrypted events outside his Synapse feed.", flush=True)
    app.click("DM", left=70, right=438)
    app.button_bounds("Room info: Workshop DM")

    until("previous animation expired", lambda: not confetti())
    root = post("Dahlia")
    until("pink confetti from Bob's emoji", confetti, timeout=6)
    until("particles cleared", lambda: not confetti())
    row = app.see("Dahlia", left=440)
    app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
    app.press_button("Reply in thread")
    app.type_message("/confetti Branch ", left=800)
    choose("@bo")
    app.xdo("key", "Return")
    app.see("command", left=800)
    app.see("Branch", left=800)
    reply = post("Freesia", root, "nic.custom.confetti")
    app.see("Freesia", left=800)
    assert not confetti()
    events = request(api + "messages?dir=b&limit=10", token=peer)["chunk"]
    assert all("Branch" not in e["content"].get("body", "") for e in events)
    relation = next(e["content"]["m.relates_to"] for e in events if e["event_id"] == reply)
    assert relation["rel_type"] == "m.thread" and relation["event_id"] == root
    app.press_button("Close")
    until("thread closed", lambda: "Thread options" not in json.loads(app.accessible_controls()))
    print("PASS: the thread kept the rejected /confetti draft. Bob's custom reply reached Dahlia without animating the room.", flush=True)
    for command, kind in [
        ("confetti","nic.custom.confetti"), ("fireworks","nic.custom.fireworks"),
        ("rainfall","io.element.effect.rainfall"), ("snowfall","io.element.effect.snowfall"),
        ("spaceinvaders","io.element.effects.space_invaders"), ("hearts","io.element.effect.hearts"),
    ]:
        body = "Orchard " + command
        send("/" + command + " " + body)
        received(kind, body, {})
        app.type_message("/" + command + " Bloom " + command + " ")
        choose("@bo")
        app.xdo("type", "today")
        app.xdo("key", "Return")
        received(kind, f"Bloom {command} {user} today", member)
    send("/snowfall")
    received("m.emote", "sends snowfall ❄", {})
    assert silent.isdisjoint(feed()), silent & feed()
    print("PASS: Bob received member alerts for all six effects. Element and Chatrix kept both selections. Duplicate IDs appeared once in user_ids. Escaped markup, dismissed choices and unselected effects stayed quiet.", flush=True)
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

    laptop = new_desktop("laptop")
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

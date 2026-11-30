"""Window journeys for the account's Matrix push rules."""

from urllib.parse import quote


def room_activity(alice, bob, api, until):
    room = api(alice, "createRoom", "POST", {"name":"Orchard", "invite":["@bob:chatrix.test"]})["room_id"]
    escaped = quote(room, safe="")
    api(bob, "join/" + escaped, "POST", {})
    api(bob, "pushrules/global/room/" + escaped, "PUT", {"actions":[]})
    bob.click("All", right=68)
    bob.click("Orchard", left=70, right=438)
    bob.see("Orchard", left=440)
    bob.click("Encrypted", left=70, right=438)
    bob.see("Encrypted", left=440)
    def send(text, mention=False):
        return api(alice, f"rooms/{escaped}/send/m.room.message/{text}", "PUT",
                   {"msgtype":"m.text", "body":text, "m.mentions":{"user_ids":["@bob:chatrix.test"]} if mention else {}})["event_id"]
    quiet = send("Nectarine")
    def visible():
        return any(w["text"] == "Orchard" and 70 <= int(w["left"]) < 438 for w in bob.words())
    bob.see("Orchard", left=70, right=438)
    bob.click("Unreads", left=70, right=438)
    until("quiet room hidden from Unreads by default", lambda: not visible())
    def preference(word):
        bob.xdo("key", "ctrl+comma")
        bob.see("pairing")
        bob.click("Notifications", buttons=True)
        bob.click(word, buttons=True)
        bob.click("chat")
        bob.see("Encrypted", left=440)
    preference("activity")
    until("quiet unread room included when showing activity", visible)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("Encrypted", left=440)
    bob.click("Unreads", left=70, right=438)
    until("show all activity survived restart", visible)
    preference("default")
    until("reset hid the quiet room", lambda: not visible())
    mention = send("Tangerine", True)
    until("mention visible with activity off", visible)
    events = {n["event"]["event_id"] for n in api(bob,"notifications?limit=30")["notifications"]}
    assert mention in events and quiet not in events
    print("PASS: changing room list activity revealed a quiet unread room, persisted across restart and reset without hiding a subsequent mention", flush=True)


def room_sound(alice, bob, api, until, root):
    import array
    import math
    import wave
    bob.click("DM", left=70, right=438)
    bob.see("DM", left=440)
    dm = bob.selected()
    room_data = "user/%40bob%3Achatrix.test/rooms/" + quote(dm, safe="") + "/account_data/im.vector.web.settings"
    api(bob, room_data, "PUT", {"keep":"untouched"})
    def open_sound():
        bob.click("Info", left=440)
        bob.click("settings", left=800)
        bob.see("General")
        bob.click("Notifications", buttons=True)
        bob.click("sound", buttons=True)
        bob.see("Current")
    sample = root / "Mandolin.wav"
    with wave.open(str(sample), "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(array.array("h", (int(4000 * math.sin(i * 2 * math.pi * 520 / 48000)) for i in range(19200))).tobytes())
    open_sound()
    bob.click("Browse", buttons=True)
    bob.pick_file(sample)
    bob.see("Selected")
    assert api(bob, room_data) == {"keep":"untouched"}
    bob.click("Save", buttons=True)
    sound = until("room sound stored", lambda: api(bob, room_data).get("notificationSound"))
    assert sound["name"] == sample.name and sound["size"] == sample.stat().st_size and sound["url"].startswith("mxc://")
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("DM", left=440)
    open_sound()
    bob.see("Mandolin.wav")
    def hear(txn, frequency):
        bob.audio_capture.unlink(missing_ok=True)
        api(alice, "rooms/" + quote(dm, safe="") + "/send/m.room.message/" + txn, "PUT",
            {"msgtype":"m.text","body":txn,"m.mentions":{"user_ids":["@bob:chatrix.test"]}})
        def recorded():
            try:
                with wave.open(str(bob.audio_capture)) as wav:
                    samples = array.array("h", wav.readframes(wav.getnframes()))
                    crossings = [i for i in range(1, len(samples)) if samples[i-1] < 0 <= samples[i]]
                    return sum(abs(b - a - wav.getframerate()/frequency) < 2 for a,b in zip(crossings,crossings[1:])) > 80
            except (FileNotFoundError, EOFError, wave.Error):
                return False
        until("recorded tone at " + str(frequency) + " Hz", recorded)
    hear("CustomRoomSound", 520)
    bob.click("Reset", buttons=True)
    until("reset removed only the customized sound", lambda: api(bob, room_data) == {"keep":"untouched"})
    bob.see("Default")
    hear("DefaultRoomSound", 740)
    print("PASS: chose a WAV in the native picker, saved it to this room, heard 520 Hz after restart and heard 740 Hz after reset", flush=True)


def keywords(alice, bob, api, until):
    room = api(alice, "createRoom", "POST", {"invite":["@bob:chatrix.test"]})["room_id"]
    escaped = quote(room, safe="")
    api(bob, "join/" + escaped, "POST", {})
    api(bob, "pushrules/global/room/" + escaped, "PUT", {"actions":[]})
    prefix = "pushrules/global/content/"
    external = {"pattern":"plum", "actions":["notify", {"set_tweak":"sound","value":"ring"}]}
    api(bob, prefix + "other-client", "PUT", external)
    def open_keywords():
        bob.xdo("key", "ctrl+comma")
        bob.see("pairing")
        bob.click("Notifications", buttons=True)
        bob.click("Keywords", buttons=True)
        bob.see("New")
    open_keywords()
    def add(word):
        bob.click("New", 28)
        bob.xdo("type", word)
        bob.click("Add", buttons=True)
        bob.see(word)
    def send(word, txn):
        return api(alice, f"rooms/{escaped}/send/m.room.message/{txn}", "PUT",
                   {"msgtype":"m.text","body":"Picked a " + word, "m.mentions":{}})["event_id"]
    def feed():
        return {n["event"]["event_id"]:n["actions"] for n in api(bob, "notifications?limit=30")["notifications"]}
    add("fig")
    first = send("fig","first")
    until("keyword without sound", lambda: feed().get(first) == ["notify"])
    bob.click("Off", buttons=True)
    until("keyword off", lambda: not api(bob, prefix + "fig")["enabled"])
    add("pear")
    assert not api(bob, prefix + "pear")["enabled"]
    quiet = send("pear","second")
    bob.click("Noisy", buttons=True)
    until("both keyword rules enabled", lambda: all(api(bob, prefix + w)["enabled"] for w in ["fig","pear"]))
    loud = send("pear","third")
    actual = until("highlighted keyword notification", lambda: feed().get(loud))
    assert {"set_tweak":"sound","value":"default"} in actual
    assert any(isinstance(a,dict) and a["set_tweak"] == "highlight" and a.get("value", True) for a in actual)
    assert quiet not in feed()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("Encrypted", left=440)
    open_keywords()
    bob.see("pear")
    bob.see("fig")
    bob.click("Remove", buttons=True)  # fig is the first word alphabetically
    until("removed only fig", lambda: not any(r["pattern"] == "fig" for r in api(bob, "pushrules/")["global"]["content"]))
    gone = send("fig","fourth")
    retained = send("pear","fifth")
    until("retained keyword notified", lambda: retained in feed())
    assert gone not in feed()
    rule = api(bob, prefix + "other-client")
    assert rule["pattern"] == external["pattern"] and rule["actions"] == external["actions"]
    print("PASS: keyword delivery, suppression, highlight and sound, adding while disabled, restart and selective removal", flush=True)


def event_rules(alice, bob, api, until):
    user = "@bob:chatrix.test"
    prefix = "pushrules/global/"
    room = api(alice, "createRoom", "POST", {"invite":[user]})["room_id"]
    path = "rooms/" + quote(room, safe="") + "/"
    api(bob, "join/" + quote(room, safe=""), "POST", {})
    target_version = api(alice, "capabilities")["capabilities"]["m.room_versions"]["default"]
    # Isolate mention rules from ordinary message notifications.
    dm_actions = prefix + "underride/.m.rule.room_one_to_one/actions"
    api(bob, dm_actions, "PUT", {"actions":[]})
    bob.xdo("key", "ctrl+comma")
    bob.see("pairing")
    bob.click("Notifications", buttons=True)
    bob.click("events", buttons=True)
    def send(kind, content, txn):
        return api(alice, path + "send/" + kind + "/" + txn, "PUT", content)["event_id"]

    def delivered():
        return {n["event"]["event_id"]:n["actions"] for n in api(bob, "notifications?limit=80")["notifications"]}

    def choose(label, mode):
        title = bob.see(label)
        def locate():
            words = bob.words(True, enlarged=True)
            return next((w for w in words if w["text"].lower() == mode.lower() and
                         8 < int(w["top"]) - int(title["top"]) < 54), None)
        button = until("level for " + label, locate)
        bob.xdo("mousemove", "--window", bob.window, int(button["left"]) + 3, int(button["top"]) + 3, "click", 1)

    def event(category, txn):
        message = {"msgtype":"m.text","body":txn,"m.mentions":{}}
        if category == "username":
            message["m.mentions"] = {"user_ids":[user]}
        elif category == "display":
            message.pop("m.mentions")
            message["body"] = "Hello bob " + txn
        elif category == "Room":
            message["m.mentions"] = {"room":True}
        elif category == "Bot":
            message["msgtype"] = "m.notice"
        elif category == "Incoming":
            return send("m.call.invite", {"call_id":txn,"lifetime":1,"version":"1","party_id":"fixture",
                                          "offer":{"type":"offer","sdp":""}}, txn)
        elif category == "Invitations":
            target = api(alice, "createRoom", "POST", {"invite":[user]})["room_id"]
            member = f"rooms/{quote(target,safe='')}/messages?dir=b&limit=20"
            return next(e["event_id"] for e in api(alice, member)["chunk"]
                        if e["type"] == "m.room.member" and e["state_key"] == user)
        elif category == "upgrades":
            old = api(alice, "createRoom", "POST", {"room_version":"10", "invite":[user]})["room_id"]
            escaped = quote(old, safe="")
            api(bob, "join/" + escaped, "POST", {})
            api(alice, f"rooms/{escaped}/upgrade", "POST", {"new_version":target_version})
            return next(e["event_id"] for e in api(alice, f"rooms/{escaped}/messages?dir=b&limit=10")["chunk"]
                        if e["type"] == "m.room.tombstone")
        return send("m.room.message", message, txn)

    rules = api(bob, "pushrules/")["global"]
    rule_paths = {r["rule_id"]:prefix + kind + "/" + r["rule_id"]
                  for kind, entries in rules.items() for r in entries}
    for label, ids, loud in [
        ("username", ["contains_user_name","is_user_mention"], ["highlight","default"]),
        ("display", ["contains_display_name"], ["highlight","default"]),
        ("Room", ["roomnotif","is_room_mention"], ["highlight"]),
        ("Invitations", ["invite_for_me"], ["default"]),
        ("Incoming", ["call"], ["ring"]),
        ("Bot", ["suppress_notices"], ["default"]),
        ("upgrades", ["tombstone"], ["highlight"]),
    ]:
        available = [rule_paths[".m.rule." + id] for id in ids if ".m.rule." + id in rule_paths]
        if not available:
            continue
        if label == "Bot":
            api(bob, dm_actions, "PUT", {"actions":["notify"]})
        suppressed = None
        for mode in ["Off","On","Noisy"]:
            choose(label, mode)
            enabled = (mode != "On") if label == "Bot" else (mode != "Off")
            def matches(rule):
                actions = rule["actions"]
                return (rule["enabled"] == enabled and (not enabled or (
                    ("notify" in actions) == (mode != "Off") and
                    sorted(a.get("value","highlight") for a in actions if isinstance(a,dict) and a.get("value") is not False)
                    == sorted(loud if mode == "Noisy" else []))))
            until("saved " + label + " " + mode, lambda: all(matches(api(bob, p)) for p in available))
            sent = event(label, label + mode)
            if mode == "Off":
                suppressed = sent
            else:
                actual = until(label + " notification", lambda: delivered().get(sent))
                assert suppressed not in delivered() and "notify" in actual
                assert sorted(a.get("value","highlight") for a in actual if isinstance(a,dict) and a.get("value") is not False) == sorted(loud if mode == "Noisy" else [])
        print("PASS: Off, On and Noisy tested against the homeserver feed for " + ", ".join(available), flush=True)

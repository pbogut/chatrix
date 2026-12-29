"""Window journeys for the account's Matrix push rules."""

from urllib.parse import quote


def desktop_prompt(alice, bob, new_device, api, until):
    import json
    import time
    enable = "Enable desktop notification prompt"
    dismiss = "Dismiss desktop notification prompt"

    def buttons(device):
        return json.loads(device.accessible_controls())

    def open_mentioned_dm():
        # A sync can replace the accessible name between reading and pressing it.
        def press():
            name = next((b for b in buttons(laptop) if b.startswith("Workshop DM,") and "mentions" in b), None)
            return name and laptop.accessible_controls("--press-if-present", name).strip() == "pressed"
        until("open DM with mentions", press)

    def close(device):
        device.xdo("key", "alt+F4")
        assert device.app.wait(timeout=15) == 0

    def type_draft(device, text):
        x, y, _, h = json.loads(device.accessible_controls("--bounds", "Send message"))
        device.xdo("mousemove", "--window", device.window, x - 40, y + h // 2, "click", 1, "type", text)

    assert enable not in buttons(alice)  # No notification service on Alice's bus.
    bob.press_button(dismiss)
    type_draft(bob, "Lilac")
    bob.see("Lilac", left=440)
    close(bob)
    bob.start()
    bob.see("Lilac", left=440)
    assert dismiss not in buttons(bob)

    laptop = new_device()
    laptop.sign_in("bob")
    until("prompt on Bob's second device", lambda: enable in buttons(laptop))
    store = laptop.data / laptop.session()["store"]
    target = "user/%40bob%3Achatrix.test/account_data/org.matrix.msc3890.local_notification_settings." + laptop.session()["session"]["device_id"]
    api(bob, target, "PUT", {"is_silenced": True, "other.client": 7})
    close(laptop)
    (store / "registered_at").write_text(str(int(time.time())))
    laptop.start()
    laptop.see("Encrypted", left=440)
    assert enable not in buttons(laptop)
    type_draft(laptop, "Primrose")
    laptop.press_button("Send message")
    laptop.press_button(enable)
    until("accept unsilenced only the selected session", lambda: api(bob, target) == {"is_silenced": False, "other.client": 7})
    until("local banner override", lambda: (store / "notifications.json").exists()
          and json.loads((store / "notifications.json").read_text())["notificationsEnabled"])
    assert enable not in buttons(bob) and enable not in buttons(laptop)

    alice.click("DM", left=70, right=438)
    path = quote(alice.selected(), safe="")
    def notify(word):
        return api(alice, f"rooms/{path}/send/m.room.message/{word}", "PUT", {
            "msgtype":"m.text", "body":word, "m.mentions":{"user_ids":["@bob:chatrix.test"]}})["event_id"]
    def history():
        laptop.run("dunstctl", "close-all")
        return laptop.run("dunstctl", "history").stdout
    notify("Snowbell")
    until("Snowbell in the native notification history", lambda: "Snowbell" in history())
    dm = until("DM row with Snowbell", lambda: next((b for b in buttons(laptop)
               if b.startswith("Workshop DM")), None))
    laptop.press_button(dm)
    laptop.see("Snowbell", left=440)
    type_draft(laptop, "PreviewBellDraft")
    preview = api(alice, "createRoom", "POST", {"name": "BellGallery", "preset": "public_chat",
        "initial_state": [{"type": "m.room.history_visibility", "state_key": "",
                           "content": {"history_visibility": "world_readable"}}]})["room_id"]
    api(alice, f"rooms/{quote(preview, safe='')}/send/m.room.message/preview", "PUT",
        {"msgtype": "m.text", "body": "BellPreview"})
    laptop.open_directory()
    laptop.click("Name", left=70, right=438)
    laptop.xdo("type", "https://matrix.to/#/" + preview)
    laptop.press_button("Open Matrix link")
    laptop.see("BellPreview", left=440)
    laptop.xdo("windowactivate", "--sync", laptop.window)
    notify("PreviewBell")
    until("hidden room's mention delivered during preview", lambda: "PreviewBell" in history())
    laptop.press_button("Close room preview")
    laptop.see("PreviewBellDraft", left=440)
    notify("PreviewBellRead")
    laptop.see("PreviewBellRead", left=440)
    assert "PreviewBellRead" not in history()
    assert preview not in api(laptop, "joined_rooms")["joined_rooms"]
    print("PASS: an active public-history preview delivered a native mention banner from the hidden previous room. Closing restored its draft and suppressed banners for visible messages again, without joining the preview.", flush=True)

    state = f"rooms/{path}/state/"
    api(alice, state + "im.vector.modular.widgets/fern", "PUT",
        {"type":"m.custom", "name":"Fern", "url":"https://widgets.example/fern"})
    api(alice, state + "io.element.widgets.layout/", "PUT", {"widgets":{"fern":{"container":"center"}}})
    laptop.button_bounds("Unmaximise")
    if "Show chat" not in buttons(laptop):
        laptop.press_button("Chat")
    laptop.button_bounds("Show chat")
    assert "Send message" not in buttons(laptop)
    history()
    notify("WidgetBell")
    until("mention banner while widget hides chat", lambda: int(laptop.run("dunstctl", "count", "displayed").stdout) > 0)
    laptop.run("dunstctl", "action")
    laptop.button_bounds("Choose room emoji")
    laptop.see("WidgetBell", left=780)
    laptop.see("PreviewBellDraft", left=780)
    assert "WidgetBell" in history()
    notify("VisibleBell")
    laptop.see("VisibleBell", left=780)
    assert "VisibleBell" not in history()
    laptop.press_button("Search this room")
    laptop.button_bounds("Search all rooms")
    notify("SearchBell")
    until("mention banner while searching", lambda: int(laptop.run("dunstctl", "count", "displayed").stdout) > 0)
    laptop.run("dunstctl", "action")
    laptop.button_bounds("Unmaximise")
    laptop.see("SearchBell", left=780)
    assert "SearchBell" in history() and "Search all rooms" not in buttons(laptop)
    api(alice, state + "io.element.widgets.layout/", "PUT", {})
    until("chat returned to centre", lambda: "Unmaximise" not in buttons(laptop))
    print("PASS: WidgetBell reopened Chat beside Fern with the draft intact. VisibleBell appeared there without a banner. SearchBell returned from search to the live chat.", flush=True)

    laptop.press_button(until("encrypted room row", lambda: next((b for b in buttons(laptop)
        if b.startswith("Encrypted workshop")), None)))
    laptop.see("Primrose", left=440)
    laptop.open_settings()
    laptop.press_button("Notifications")
    laptop.press_button("Desktop notifications: on")
    laptop.press_button("Back to chat")
    close(laptop)
    laptop.start()
    laptop.see("Primrose", left=440)
    event = notify("Nightshade")
    until("Nightshade reached the account notification feed", lambda: any(
        n["event"]["event_id"] == event for n in api(bob, "notifications?limit=20")["notifications"]))
    open_mentioned_dm()
    laptop.see("Nightshade", left=440)
    assert enable not in buttons(laptop) and "Nightshade" not in history()
    print("PASS: Dismiss survived restart without losing the draft. The second session showed the prompt after a send during the registration grace period. Enable preserved its extra target field and delivered Snowbell. After disabling banners and restarting, Nightshade reached the account feed without a desktop banner or another prompt.", flush=True)

    laptop.press_button(until("return to workshop", lambda: next((b for b in buttons(laptop)
        if b.startswith("Encrypted workshop")), None)))
    laptop.see("Primrose", left=440)
    laptop.enable_device_tools()
    laptop.edit_device_only("notificationsEnabled", True, "true")
    laptop.edit_device_only("notificationBodyEnabled", False, "false")
    laptop.edit_device_only("audioNotificationsEnabled", False, "false")
    close(laptop)
    laptop.start()
    laptop.see("Primrose", left=440)
    for device, banner, preview in [(bob, "off", "on"), (laptop, "on", "off")]:
        device.open_settings()
        device.press_button("Notifications")
        device.button_bounds("Desktop notifications: " + banner)
        device.button_bounds("Message preview: " + preview)
        device.button_bounds("Audible notifications: " + preview)
        device.press_button("Back to chat")
    laptop.audio_capture.unlink(missing_ok=True)
    notify("PrivateDahlia")
    until("silent private banner", lambda: "New room activity" in history())
    assert "PrivateDahlia" not in history() and not laptop.audio_capture.exists()
    laptop.edit_device_only("notificationBodyEnabled", None, "true")
    notify("VisibleTulip")
    until("visible text without sound", lambda: "VisibleTulip" in history())
    assert not laptop.audio_capture.exists()
    laptop.edit_device_only("audioNotificationsEnabled", None, "true")
    laptop.edit_device_only("notificationsEnabled", None, "false")
    notify("AudibleClover")
    until("chime without banner", lambda: recorded_tone(laptop.audio_capture, 740))
    assert "AudibleClover" not in history()
    saved = json.loads((store / "notifications.json").read_text())
    assert saved["notifications_hidden"]
    assert {"notificationsEnabled", "audioNotificationsEnabled", "notificationBodyEnabled"}.isdisjoint(saved)
    assert api(bob, target) == {"is_silenced": False, "other.client": 7}
    print("PASS: only the laptop showed a silent private banner after restart. Resetting message previews revealed Tulip without sound. Resetting sound and banners restored the 740 Hz chime and the deployment's no-banner policy.", flush=True)

    other_target = target.rsplit(".", 1)[0] + "." + bob.session()["session"]["device_id"]
    other_settings = api(bob, other_target)
    laptop.edit_device_only("notificationsEnabled", True, "true")
    laptop.edit_device_only("deviceNotificationsEnabled", False, "false")
    assert api(bob, target) == {"is_silenced": True, "other.client": 7}
    close(laptop)
    laptop.start()
    laptop.see("Primrose", left=440)
    laptop.open_settings()
    laptop.press_button("Notifications")
    laptop.button_bounds("Notifications for this device: off")
    laptop.press_button("Back to chat")
    laptop.audio_capture.unlink(missing_ok=True)
    muted = notify("MutedPeony")
    until("muted mention in the account feed", lambda: any(
        n["event"]["event_id"] == muted for n in api(bob, "notifications?limit=20")["notifications"]))
    open_mentioned_dm()
    laptop.see("MutedPeony", left=440)
    assert "MutedPeony" not in history() and not laptop.audio_capture.exists()
    laptop.press_button(until("back to workshop", lambda: next((b for b in buttons(laptop)
        if b.startswith("Encrypted workshop")), None)))
    laptop.see("Primrose", left=440)
    api(bob, target, "PUT", {"is_silenced": True, "other.client": {"keep": 8}})
    laptop.edit_device_only("deviceNotificationsEnabled", None, "true")
    assert api(bob, target) == {"other.client": {"keep": 8}}
    close(laptop)
    laptop.start()
    laptop.see("Primrose", left=440)
    laptop.open_settings()
    laptop.press_button("Notifications")
    laptop.button_bounds("Notifications for this device: on")
    laptop.button_bounds("Desktop notifications: on")
    laptop.press_button("Back to chat")
    notify("RestoredOrchid")
    until("session reset restored banners", lambda: "RestoredOrchid" in history())
    until("session reset restored sound", lambda: recorded_tone(laptop.audio_capture, 740))
    assert api(bob, target) == {"other.client": {"keep": 8}}
    assert api(bob, other_target) == other_settings
    print("PASS: muting this session stopped both sound and banners across restart. The account still received Peony. Null removed only is_silenced, kept the other session intact and restored Orchid's banner and chime after restart.", flush=True)


def recorded_tone(path, frequency):
    import array
    import wave
    try:
        with wave.open(str(path)) as wav:
            assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
            samples = array.array("h", wav.readframes(wav.getnframes()))
            crossings = [i for i in range(1, len(samples)) if samples[i-1] < 0 <= samples[i]]
            period = wav.getframerate() / frequency
            return sum(abs(b - a - period) < 2 for a,b in zip(crossings,crossings[1:])) > 80
    except (FileNotFoundError, EOFError, wave.Error):
        return False


def grouped_notifications(alice, bob, api, until, second_device):
    def open_notifications(app):
        app.xdo("key", "ctrl+comma")
        app.see("pairing")
        app.click("Notifications", buttons=True)
    open_notifications(alice)
    alice.see("rules", buttons=True)
    alice.click("chat")
    alice.all_rooms()
    def select(name):
        alice.click(name, left=70, right=438)
        alice.see(name, left=440)
        return quote(alice.selected(), safe="")
    dm, room = select("DM"), select("Meadow")
    push = "pushrules/global/"
    unrelated = "override/other.client"
    api(bob, push + unrelated, "PUT", {"conditions":[{"kind":"event_match","key":"type","pattern":"example.alert"}],"actions":["notify"]})
    # Inconsistent plaintext and encrypted DM rules require a decision before writing.
    rule = "underride/.m.rule.encrypted_room_one_to_one"
    api(bob, push + rule + "/actions", "PUT", {"actions":[]})
    def rules():
        return {r["rule_id"]:r for group in api(bob, "pushrules/")["global"].values() for r in group}
    def feed():
        return {n["event"]["event_id"]:n["actions"] for n in api(bob,"notifications?limit=60")["notifications"]}
    def send(target, text, mention=False):
        content = {"msgtype":"m.text","body":text,"m.mentions":{"user_ids":["@bob:chatrix.test"]} if mention else {}}
        return api(alice, f"rooms/{target}/send/m.room.message/{text}", "PUT", content)["event_id"]
    def notified(event):
        return until("message reached the server feed", lambda: feed().get(event))
    open_notifications(bob)
    bob.click("level", buttons=True)
    bob.see("Proceed", buttons=True)
    assert not api(bob, push + rule)["actions"]
    bob.click("Proceed", buttons=True)
    until("reconciled encrypted DM rule", lambda: "notify" in api(bob, push + rule)["actions"])
    def sound_row(label):
        heading = int(bob.see("Play")["top"])
        return until(label + " sound switch", lambda: next((w for w in bob.words(True, enlarged=True)
            if int(w["top"]) > heading + 10 and w["text"].strip(":").casefold() == label.casefold()), None))
    def sound_switch(label):
        word = sound_row(label)
        bob.xdo("mousemove", "--window", bob.window, int(word["left"]) + 3, int(word["top"]) + 4, "click", 1)
    def call(txn):
        content = {"call_id":txn,"lifetime":1,"version":"1","party_id":"fixture","offer":{"type":"offer","sdp":""}}
        return api(alice, f"rooms/{room}/send/m.call.invite/{txn}", "PUT", content)["event_id"]
    for label, key, dispatch in [
        ("People", "underride/.m.rule.room_one_to_one", lambda txn: send(dm, txn)),
        ("Mentions", "override/.m.rule.is_user_mention", lambda txn: send(room, txn, True)),
        ("Calls", "underride/.m.rule.call", call),
    ]:
        def has_sound():
            return any(isinstance(a, dict) and a["set_tweak"] == "sound" for a in api(bob, push + key)["actions"])
        for enabled in (False, True):
            if has_sound() != enabled:
                sound_switch(label)
                until(label + " sound saved", lambda: has_sound() == enabled)
            top = int(sound_row(label)["top"])
            until(label + " switch reflects the synced rule", lambda: any(w["text"].lower() == ("on" if enabled else "off")
                and abs(top - int(w["top"])) < 5 for w in bob.words(True, enlarged=True)))
            bob.run("dunstctl", "close-all")
            bob.audio_capture.unlink(missing_ok=True)
            event = dispatch(label + ("On" if enabled else "Off"))
            actions = notified(event)
            assert any(isinstance(a, dict) and a["set_tweak"] == "sound" for a in actions) == enabled
            until("desktop processed the notification", lambda: int(bob.run("dunstctl", "count", "displayed").stdout) > 0)
            if enabled:
                until(label + " recorded on the audio device", lambda: recorded_tone(bob.audio_capture, 740))
            else:
                assert not bob.audio_capture.exists()
    print("PASS: all three grouped sound switches changed actual audio output. DMs, mentions and call invites still reached the desktop with their sounds off.", flush=True)
    notified(send(room, "GroupAll"))
    bob.click("People", buttons=True)
    until("groups quiet", lambda: not rules()[".m.rule.message"]["actions"])
    group_quiet = send(room, "GroupQuiet")
    notified(send(dm, "PeopleOnly"))
    assert group_quiet not in feed()
    bob.click("only", buttons=True)
    until("DMs quiet", lambda: not rules()[".m.rule.room_one_to_one"]["actions"])
    quiet_dm = send(dm, "QuietDM")
    notified(send(dm, "DirectedMention", True))
    assert quiet_dm not in feed()
    bob.click("Back", buttons=True)
    bob.click("Activity", buttons=True)
    bob.click("New", 28)
    bob.xdo("type", "chestnut")
    bob.click("Add", buttons=True)
    notified(send(room, "chestnut"))
    bob.click("Notify", buttons=True)
    until("keyword disabled", lambda: not rules()["chestnut"]["enabled"])
    silent_word = send(room, "another-chestnut")
    bob.click("Invitations", buttons=True)
    until("invitations disabled", lambda: not rules()[".m.rule.invite_for_me"]["enabled"])
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Quick settings")
    open_notifications(bob)
    bob.click("Reset", buttons=True)
    bob.see("Confirm", buttons=True)
    assert "chestnut" in rules()
    bob.click("Confirm", buttons=True)
    until("keyword removed on reset", lambda: "chestnut" not in rules())
    restored = rules()
    for key in ["room_one_to_one","encrypted_room_one_to_one","message","encrypted"]:
        assert "notify" in restored[".m.rule." + key]["actions"]
    assert restored[".m.rule.invite_for_me"]["enabled"] and restored["other.client"]["actions"] == ["notify"]
    notified(send(room, "ResetGroups"))
    assert silent_word not in feed()
    print("PASS: grouped settings reconciled mismatched DM rules only after Proceed. All three levels changed actual delivery, and reset after restart restored room delivery and removed the keyword.", flush=True)
    bob.click("chat", buttons=True)
    def labs():
        bob.xdo("key", "ctrl+comma")
        bob.see("pairing")
        bob.click("Labs", buttons=True)
    labs()
    bob.click("New", buttons=True)
    bob.see("deployment", buttons=True)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Quick settings")
    open_notifications(bob)
    bob.see("rules", buttons=True)
    second = second_device()
    open_notifications(second)
    second.see("level", buttons=True)
    bob.click("chat")
    labs()
    bob.click("deployment", buttons=True)
    bob.click("chat")
    open_notifications(bob)
    bob.see("level", buttons=True)
    assert restored == rules()
    print("PASS: turning off the notifications beta on one device survived restart. A second device on the same account kept grouped settings. Reset restored the deployment choice without changing account rules.", flush=True)
    bob.click("Activity", buttons=True)
    grouped_invitations(alice, bob, api, until, rules, feed, notified)
    open_notifications(bob)
    bob.click("Activity", buttons=True)
    def toggle_row(label):
        def find():
            words = bob.words(True, enlarged=True)
            for word in words:
                y = int(word["top"])
                line = sorted((w for w in words if abs(int(w["top"]) - y) < 5), key=lambda w: int(w["left"]))
                if " ".join(w["text"] for w in line).casefold().startswith(label.casefold() + ":"):
                    return line[0]
        word = until(label + " switch", find)
        bob.xdo("mousemove", "--window", bob.window, int(word["left"]) + 4, int(word["top"]) + 4, "click", 1)

    def notice(text):
        return api(alice, f"rooms/{room}/send/m.room.message/{text}", "PUT",
                   {"msgtype":"m.notice", "body":text, "m.mentions":{}})["event_id"]
    def room_mention(text):
        return api(alice, f"rooms/{room}/send/m.room.message/{text}", "PUT",
                   {"msgtype":"m.text", "body":text, "m.mentions":{"room":True}})["event_id"]
    def room_upgrade(name):
        old = api(alice, "createRoom", "POST", {"name":name, "room_version":"10", "preset":"public_chat"})["room_id"]
        path = "rooms/" + quote(old, safe="")
        api(bob, "join/" + quote(old, safe=""), "POST", {})
        api(alice, path + "/upgrade", "POST", {"new_version":"11"})
        history = api(alice, path + "/messages?dir=b&limit=10")["chunk"]
        return next(e["event_id"] for e in history if e["type"] == "m.room.tombstone")
    for label, rule_id, dispatch in [
        ("Bot notices", ".m.rule.suppress_notices", notice),
        ("Room activity", ".m.rule.tombstone", room_upgrade),
        ("Mentions of me", ".m.rule.is_user_mention", lambda text: send(room, text, True)),
        ("Room mentions", ".m.rule.is_room_mention", room_mention),
    ]:
        def enabled():
            rule = rules()[rule_id]
            if label == "Bot notices":
                return not rule["enabled"]
            return rule["enabled"] and "notify" in rule["actions"]
        for on in (False, True):
            if enabled() != on:
                toggle_row(label)
                until(label + " rule updated", lambda: enabled() == on)
            event = dispatch(label.replace(" ", "") + ("On" if on else "Off"))
            if on:
                until(label + " reached the account feed", lambda: feed().get(event))
                assert quiet not in feed()
            else:
                quiet = event
    print("PASS: bot notices, upgrades, structured user mentions and room mentions each reached the feed only with their grouped switch on.", flush=True)


def grouped_invitations(alice, bob, api, until, rules, feed, notified):
    import json

    def invite(name):
        room = api(alice, "createRoom", "POST", {"name": name, "invite": ["@bob:chatrix.test"]})["room_id"]
        path = "rooms/" + quote(room, safe="") + "/messages?dir=b&limit=20"
        event = next(e["event_id"] for e in api(alice, path)["chunk"]
                     if e.get("state_key") == "@bob:chatrix.test" and e["type"] == "m.room.member")
        return room, event
    bob.run("dunstctl", "close-all")
    bob.click("Invitations", buttons=True)
    until("muted invitations", lambda: not rules()[".m.rule.invite_for_me"]["enabled"])
    quiet_room, quiet_event = invite("Alder")
    until("quiet invite received", lambda: quiet_room in api(bob, "sync?timeout=0")["rooms"].get("invite", {}))
    assert int(bob.run("dunstctl", "count", "displayed").stdout) == 0
    bob.click("Invitations", buttons=True)
    until("enabled invitations", lambda: rules()[".m.rule.invite_for_me"]["enabled"])
    bob.click("chat", buttons=True)
    bob.all_rooms()
    bob.button_bounds("Invitation to Alder")
    ignore = "user/%40bob%3Achatrix.test/account_data/m.ignored_user_list"
    api(bob, ignore, "PUT", {"ignored_users": {"@alice:chatrix.test": {}}})
    until("Bob applied Ignore", lambda: "Invitation to Alder" not in json.loads(bob.accessible_controls()))
    bob.run("dunstctl", "close-all")
    history = bob.run("dunstctl", "history").stdout
    bob.audio_capture.unlink(missing_ok=True)
    invite("Hickory")
    # Wait for the desktop to sync past the invitation before checking silence.
    api(bob, "createRoom", "POST", {"name": "Rowan"})
    bob.button_bounds("Rowan", 68, 440)
    assert "Invitation to Hickory" not in json.loads(bob.accessible_controls())
    assert int(bob.run("dunstctl", "count", "displayed").stdout) == 0
    assert bob.run("dunstctl", "history").stdout == history
    assert not bob.audio_capture.exists()
    api(bob, ignore, "PUT", {"ignored_users": {}})
    bob.button_bounds("Invitation to Alder")
    print("PASS: with invitations enabled, ignoring Alice hid Alder and kept Hickory out of the list, Dunst and audio output. Unignore restored Alder.", flush=True)
    loud_room, loud_event = invite("Hazel")
    notified(loud_event)
    until("native invitation banner", lambda: int(bob.run("dunstctl", "count", "displayed").stdout) == 1)
    bob.run("dunstctl", "action")
    bob.see("Hazel", left=70, right=438)
    bob.click("Accept", left=70, right=438)
    bob.see("Hazel", left=440)
    assert bob.selected() == loud_room and quiet_event not in feed()
    print("PASS: a muted invitation stayed out of the desktop and account feed. Activating the enabled invitation's banner opened that invitation; Accept joined its room.", flush=True)


def room_activity(alice, bob, api, until):
    import json
    def badge(state):
        label = "Home: " + state + ". Open first unread room" if state else None
        until("Home badge " + (state or "cleared"), lambda: next((name for name in
            json.loads(bob.accessible_controls()) if name.startswith("Home:")), None) == label)
        if state:
            x, y, w, h = bob.button_bounds(label)
            dot = state == "unread activity"
            color = (235,238,242) if dot else (213,25,40) if "mentions" in state else (101,109,119)
            assert w == h == (14 if dot else 20), (label, x, y, w, h)
            until("Home badge colour", lambda: bob.color_area(color, f"{w}x{h}+{x}+{y}") > (30 if dot else 120))
        return label
    def menu():
        label = next(name for name in json.loads(bob.accessible_controls())
                     if name == "Orchard" or name.startswith("Orchard,"))
        x, y, w, h = bob.button_bounds(label)
        bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 3)
    room = api(alice, "createRoom", "POST", {"name":"Orchard", "invite":["@bob:chatrix.test"]})["room_id"]
    escaped = quote(room, safe="")
    api(bob, "join/" + escaped, "POST", {})
    api(bob, "pushrules/global/room/" + escaped, "PUT", {"actions":[]})
    bob.all_rooms()
    # Sync can still show "Invitation to Orchard" just after the HTTP join.
    bob.press_button("Orchard")
    bob.see("Orchard", left=440)
    bob.click("Encrypted", left=70, right=438)
    bob.see("Encrypted", left=440)
    def send(text, mention=False):
        return api(alice, f"rooms/{escaped}/send/m.room.message/{text}", "PUT",
                   {"msgtype":"m.text", "body":text, "m.mentions":{"user_ids":["@bob:chatrix.test"]} if mention else {}})["event_id"]
    quiet = send("Nectarine")
    def activity(shown):
        badge("unread activity" if shown else None)
        bob.type_message("")  # Hover and keyboard focus replace the dot with actions.
        x, y, w, h = bob.button_bounds("Orchard", 68, 440)
        def dot():
            return bob.color_area((128,137,148), f"50x{h}+{x+w-50}+{y}")
        until("quiet activity dot" if shown else "quiet activity hidden", lambda: dot() > 30 if shown else dot() == 0)
    activity(True)
    bob.press_button("Filter by Unreads")
    until("quiet activity excluded from Unreads", lambda: "Orchard" not in json.loads(bob.accessible_controls()))
    badge("unread activity")
    bob.press_button("Filter by Unreads")
    bob.button_bounds("Orchard")
    def preference(control):
        bob.xdo("key", "ctrl+comma")
        bob.press_button("Notifications")
        bob.press_button(control)
        bob.press_button("Back to chat")
        bob.see("Encrypted", left=440)
    preference("Show all room list activity: on")
    activity(False)
    preference("Show all room list activity: off")
    activity(True)
    menu()
    bob.press_button("Set low priority for Orchard")
    badge(None)
    menu()
    bob.press_button("Restore priority for Orchard")
    badge("unread activity")
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    config = bob.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    settings = deployment.setdefault("setting_defaults", {})
    settings.update({"feature_hidebold":True, "Notifications.showbold":True})
    config.write_text(json.dumps(deployment))
    bob.start()
    bob.see("Encrypted", left=440)
    activity(True)
    preference("Use default room list activity")
    activity(False)
    bob.enable_device_tools()
    bob.edit_device_only("Notifications.showbold", True, "true")
    activity(True)
    path = bob.data / bob.session()["store"] / "appearance.json"
    assert json.loads(path.read_text())["feature_hidebold"] is False
    bob.edit_device_only("feature_hidebold", True, "true", invalid=1, error_word="true")
    activity(False)
    bob.edit_device_only("feature_hidebold", False, "false")
    activity(True)
    bob.edit_device_only("feature_hidebold", None, "true")
    activity(False)
    assert "feature_hidebold" not in json.loads(path.read_text())
    bob.edit_device_only("Notifications.showbold", True, "true")
    activity(True)
    bob.edit_device_only("Notifications.showbold", None, "false")
    activity(False)
    assert "feature_hidebold" not in json.loads(path.read_text())
    print("PASS: quiet Orchard showed a dot by default but stayed out of Unreads. Both explorer keys changed the same device value. Reset restored the deployment's hidden activity.", flush=True)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    del settings["feature_hidebold"]
    settings["Notifications.showbold"] = False
    config.write_text(json.dumps(deployment))
    bob.start()
    bob.button_bounds("Choose room emoji")
    activity(False)
    print("PASS: feature_hidebold won over a conflicting deployment value. An older deployment with only Notifications.showbold still hid both activity dots.", flush=True)
    bob.press_button("Filter by Unreads")
    mention = send("Tangerine", True)
    bob.see("Orchard", left=70, right=438)
    events = {n["event"]["event_id"] for n in api(bob,"notifications?limit=30")["notifications"]}
    assert mention in events and quiet not in events
    print("PASS: the activity override survived restart. After reset a mention brought Orchard into Unreads and reached the notification feed.", flush=True)
    label = badge("1 notifications, mentions or invitations")
    bob.type_message("HomeCounterDraft")
    bob.press_button("Expand spaces")
    badge("1 notifications, mentions or invitations")
    until("Home badge keyboard focus", lambda:
          bob.accessible_controls("--focus-if-present", label).strip() == "focused")
    until("Home badge owns focus before Enter", lambda: label in json.loads(bob.accessible_controls("--focused")))
    bob.xdo("key", "Return")
    bob.see("Tangerine", left=440)
    badge(None)
    bob.press_button("Collapse spaces")
    bob.press_button("Filter by Unreads")
    bob.all_rooms()
    bob.click("Encrypted", left=70, right=438)
    bob.see("HomeCounterDraft", left=440)
    menu()
    bob.press_button("Mark Orchard as unread")
    badge("marked unread")
    menu()
    bob.press_button("Notifications for Orchard")
    bob.press_button("Mute room")
    until("room menu closed", lambda: "Mute room" not in json.loads(bob.accessible_controls()))
    # Focus and hover both replace the passive bell with the row actions.
    bob.type_message("")
    badge(None)
    x, y, w, h = bob.button_bounds("Orchard, muted", 68, 440)
    until("muted bell beside Orchard", lambda: bob.color_area((128,137,148), f"20x{h}+{x+w-40}+{y}") > 40)
    assert bob.color_area((18,154,120), f"60x{h}+{x+w-70}+{y}") == 0
    bob.press_button("Filter by Unreads")
    bob.button_bounds("Orchard, muted", 68, 440)
    print("PASS: muting Orchard replaced the green counter with a bell and kept the manually marked room in Unreads.", flush=True)
    print("PASS: Home's activity dot respected low priority, restart and reset. The expanded badge opened a mention with Enter and cleared after reading. Mark unread showed a solid grey counter; muting cleared it. The original draft survived.", flush=True)


def thread_activity(alice, bob, other, api, until):
    import json
    title = "Thread activity centre"
    def rail_label(device):
        return next((label for label in json.loads(device.accessible_controls()) if label.startswith(title)), None)
    def rail(device, keyboard=False):
        label = until("thread activity button", lambda: rail_label(device))
        if keyboard:
            until("thread button focused", lambda: device.accessible_controls("--focus-if-present", label).strip() == "focused")
            device.xdo("key", "Return")
        else:
            device.press_button(label)
    def badge(level):
        label = title + (": " + level if level else "")
        until("thread activity " + (level or "read"), lambda: rail_label(bob) == label)
        x, y, w, h = bob.button_bounds(label)
        assert (w, h) == (32, 32)
        crop = f"8x8+{x + 22}+{y + 2}"
        if level:
            color = {"unread mention":(255,91,101), "unread messages":(18,154,120), "unread activity":(128,137,148)}[level]
            until("thread indicator colour: " + level, lambda: bob.color_area(color, crop) >= 25)
        else:
            assert bob.color_area((255,91,101), crop) == 0
        return x, y, w, h
    def room(name):
        room_id = api(alice, "createRoom", "POST", {"name":name, "invite":["@bob:chatrix.test"]})["room_id"]
        api(bob, "join/" + quote(room_id, safe=""), "POST", {})
        return room_id
    quiet, noisy = room("SilentGarden"), room("Lantern")
    api(bob, "pushrules/global/room/" + quote(quiet, safe=""), "PUT", {"actions":[]})
    def send(target, text, root=None, mention=False, sender=None):
        content = {"body":text, "msgtype":"m.text", "m.mentions":{"user_ids":["@bob:chatrix.test"]} if mention else {}}
        if root:
            content["m.relates_to"] = {"rel_type":"m.thread", "event_id":root, "is_falling_back":True,
                                       "m.in_reply_to":{"event_id":root}}
        return api(sender or alice, "rooms/" + quote(target, safe="") + "/send/m.room.message/" + text, "PUT", content)["event_id"]
    quiet_root, noisy_root = send(quiet, "Bamboo"), send(noisy, "Candle")
    silence = send(quiet, "Sparrow", quiet_root)
    badge(None)
    send(noisy, "Glow", noisy_root)
    badge("unread messages")
    mention = send(noisy, "Nightlight", noisy_root, True)
    x, y, w, h = badge("unread mention")
    bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
    bob.button_bounds("Threads in Lantern: unread mention")
    feed = {n["event"]["event_id"] for n in api(bob,"notifications?limit=30")["notifications"]}
    assert mention in feed and silence not in feed
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Quick settings")
    badge("unread mention")
    rail(bob, keyboard=True)
    bob.press_button("Threads in Lantern: unread mention")
    bob.see("Candle", left=800)
    assert bob.selected() == noisy
    label = "Threads: unread mention"
    until("thread mention announced in the room header", lambda: label in json.loads(bob.accessible_controls()))
    x, y, w, h = json.loads(bob.accessible_controls("--bounds", label))
    badge_area = f"{w}x{h}+{x}+{y}"
    until("red thread indicator", lambda: bob.color_area((255, 91, 101), badge_area) >= 25)
    def list_badge():
        return bob.accessible_controls("--image-bounds", "Unread mention", "800", "1120").strip()
    x, y, w, h = json.loads(until("Candle's mention beside its clock", list_badge))
    assert (w, h) == (8, 8) and bob.color_area((255, 91, 101), f"8x8+{x}+{y}") >= 25
    summary = "Open thread: 2 replies, alice: Nightlight"
    sx, sy, sw, sh = bob.button_bounds(summary, 440, 800)
    def summary_badge():
        return bob.color_area((255, 91, 101), f"24x24+{sx+13}+{sy+8}")
    until("mention on Candle's summary", lambda: summary_badge() >= 25)
    mute = "pushrules/global/override/" + quote(noisy, safe="")
    api(bob, mute, "PUT", {"conditions": [{"kind": "event_match", "key": "room_id", "pattern": noisy}],
                           "actions": []})
    badge(None)
    bob.button_bounds("Threads", 440, 1120)
    bob.button_bounds(summary, 440, 800)
    until("mute hid both thread dots", lambda: not list_badge() and summary_badge() == 0)
    api(bob, mute, "DELETE")
    badge("unread mention")
    bob.button_bounds(label, 440, 1120)
    until("reset restored both thread dots", lambda: list_badge() and summary_badge() >= 25)
    print("PASS: muting Lantern hid the thread mention in the rail, header, list and summary. "
          "Reset restored all four without a new reply.", flush=True)
    bob.focus_button(summary)
    bob.xdo("key", "Return")
    bob.see("Nightlight", left=800)
    until("reading the thread cleared the header indicator", lambda: "Threads" in json.loads(bob.accessible_controls())
          and bob.color_area((255, 91, 101), badge_area) == 0)
    bob.button_bounds(summary, 440, 800)
    until("reading Nightlight cleared the root indicator", lambda: summary_badge() == 0)
    print("PASS: Candle's summary showed a red mention after restart. Enter opened Nightlight and cleared its dot.", flush=True)
    badge(None)
    rail(bob)
    bob.see("notifications", right=400)
    print("PASS: the 32 px thread activity button changed from a green notification to a red mention. Pointer and Enter each opened it. After restart the accessible room action opened Lantern; reading the reply cleared both indicators while the quiet thread stayed hidden.", flush=True)
    def setting(word):
        bob.xdo("key", "ctrl+comma")
        bob.see("pairing")
        bob.click("Notifications", buttons=True)
        bob.see("preview", buttons=True)
        bob.xdo("mousemove", "--window", bob.window, 620, 610, "click", "--repeat", 6, 5)
        bob.click(word, buttons=True)
        bob.xdo("mousemove", "--window", bob.window, 620, 280, "click", "--repeat", 7, 4)
        bob.click("chat")
        bob.button_bounds("Quick settings")
    # The room introduction avatar moves as replies arrive. Use the header inset.
    def dismiss_centre():
        bob.xdo("mousemove", "--window", bob.window, 445, 18, "click", 1)
    dismiss_centre()
    setting("centre")
    badge("unread activity")
    bob.press_button("Expand spaces")
    bob.see("Threads", right=240)
    bob.press_button("Collapse spaces")
    rail(bob)
    bob.see("SilentGarden", right=400)
    rail(other)
    other.see("notifications", right=400)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Quick settings")
    rail(bob)
    bob.see("SilentGarden", right=400)
    dismiss_centre()
    setting("filter")
    rail(bob)
    bob.see("notifications", right=400)
    assert silence not in {n["event"]["event_id"] for n in api(bob, "notifications?limit=30")["notifications"]}
    print("PASS: disabling the thread filter showed quiet activity without creating a notification. The device choice survived restart; reset hid the unread quiet thread again.", flush=True)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    (bob.config / "config.json").write_text(json.dumps({"setting_defaults":{"Notifications.tac_only_notifications":False}}))
    bob.start()
    bob.button_bounds("Quick settings")
    def centre(word):
        rail(bob)
        bob.see(word, right=400)
        dismiss_centre()
    centre("SilentGarden")
    setting("centre")
    centre("notifications")
    setting("filter")
    centre("SilentGarden")
    print("PASS: a second device kept the quiet room hidden. With a deployment that includes quiet threads, an explicit device filter hid the room; reset showed it again.", flush=True)

    bob.press_button("All threads")
    bob.see("Candle", left=800)
    bob.type_room_draft("LanternDraft")
    bob.see("LanternDraft", left=440, right=800)
    second = send(noisy, "Wax")
    send(noisy, "Wick", noisy_root, True)
    send(noisy, "Spark", second, True)
    bob.see_thread_preview("Spark")
    def row_y(name):
        return bob.button_bounds("Open thread: " + name, 800, 1120)[1]
    assert row_y("Candle") < row_y("Wax")
    wick = send(noisy, "Kindling", noisy_root, True)
    bob.see_thread_preview("Kindling")
    assert row_y("Wax") < row_y("Candle")
    latest = send(noisy, "Flame", second, True)
    bob.see_thread_preview("Flame")
    until("Wax returned to the bottom", lambda: row_y("Candle") < row_y("Wax"))
    print("PASS: live replies moved Candle, then Wax, to the bottom of the thread list.", flush=True)
    until("two unread threads in Lantern", lambda: label in json.loads(bob.accessible_controls()))
    bob.press_button("Mark all as read")
    import os
    import subprocess
    def receipts():
        query = "select thread_id,event_id from receipts_linearized where room_id=? and user_id=? and receipt_type='m.read'"
        data = subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import json,sqlite3,sys; print(json.dumps(list(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]))))",
            query, noisy, "@bob:chatrix.test"])
        return dict(json.loads(data))
    expected = {noisy_root: wick, second: latest}
    try:
        until("both threads have receipts at their latest replies", lambda: expected.items() <= receipts().items())
    except AssertionError as error:
        raise AssertionError(f"{error}; expected {expected}, got {receipts()}") from error
    until("header cleared without opening either thread", lambda: "Threads" in json.loads(bob.accessible_controls())
          and bob.color_area((255, 91, 101), badge_area) == 0)
    until("bulk receipts cleared both thread-list dots", lambda: not list_badge())
    saved = api(bob, "user/%40bob%3Achatrix.test/rooms/" + quote(noisy, safe="") + "/account_data/m.fully_read")
    assert saved["event_id"] == latest
    bob.see("LanternDraft", left=440, right=800)
    centre("SilentGarden")
    print("PASS: marking all threads read in Lantern advanced its marker to Flame, cleared the mention indicator and kept the room draft. SilentGarden remained unread.", flush=True)
    bob.enable_device_tools()
    bob.edit_device_only("Notifications.tac_only_notifications", True, "true")
    badge(None)
    centre("notifications")
    bob.edit_device_only("Notifications.tac_only_notifications", None, "false")
    badge("unread activity")
    centre("SilentGarden")
    bob.see("LanternDraft", left=440, right=800)
    print("PASS: the explorer filter hid SilentGarden and cleared the activity dot. Null restored both from the deployment default without losing the Lantern draft.", flush=True)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("LanternDraft", left=440, right=800)
    bob.see_thread_preview("Flame")
    assert "Threads" in json.loads(bob.accessible_controls())
    trigger = "Show: All threads"
    bob.focus_button(trigger)
    bob.xdo("key", "Return")
    until("All threads checked", lambda: bob.accessible_controls("--pressed", "All threads").strip() == "true")
    bob.xdo("key", "Down")
    until("My threads focused", lambda: "My threads" in json.loads(bob.accessible_controls("--focused")))
    bob.xdo("key", "Escape")
    until("filter closed", lambda: "My threads" not in json.loads(bob.accessible_controls()))
    bob.button_bounds(trigger)
    bob.press_button(trigger)
    bob.press_button("My threads")
    bob.button_bounds("Show: My threads")
    until("empty participant list", lambda: any(label.startswith("Threads help keep")
          for label in json.loads(bob.accessible_controls("--status"))))
    bob.run("import", "-window", bob.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/empty-my-threads.png")
    print("PASS: the thread filter marked All threads, Down focused My threads and Escape kept the original list.", flush=True)
    send(noisy, "Candlestick", noisy_root, sender=other)
    bob.see_thread_preview("Candlestick")
    send(noisy, "Firelight", noisy_root)
    bob.see_thread_preview("Firelight")
    assert label not in json.loads(bob.accessible_controls())
    assert not any(w["text"] == "Wax" and int(w["left"]) > 800 for w in bob.words())
    bob.press_button("Show: My threads")
    until("My threads checked", lambda: bob.accessible_controls("--pressed", "My threads").strip() == "true")
    bob.press_button("All threads")
    bob.see("Wax", left=800)
    bob.see("LanternDraft", left=440, right=800)
    print("PASS: reading Candle did not count as participating. Replying from another device added it to My threads, where a newer reply by Alice replaced the preview. All threads restored Wax and kept the room draft.", flush=True)

    authored = send(noisy, "Wildflower", sender=other)
    send(noisy, "Cornflower", authored)
    for i in range(12):
        root = send(noisy, f"Petal{i}")
        send(noisy, f"Blossom{i}", root)
    bob.press_button("Show: All threads")
    bob.press_button("My threads")
    bob.press_button("More threads")
    bob.see("Wildflower", left=800)
    bob.see_thread_preview("Cornflower")
    bob.see("LanternDraft", left=440, right=800)
    print("PASS: My threads paged past other people's roots and found Wildflower, started on another device without a reply by the reader.", flush=True)


def room_sound(alice, bob, api, until, root, writes):
    import json
    import array
    import math
    import time
    import wave
    from room_sound_journey import reference, chatrix
    bob.click("DM", left=70, right=438)
    bob.see("DM", left=440)
    dm = bob.selected()
    room_data = "user/%40bob%3Achatrix.test/rooms/" + quote(dm, safe="") + "/account_data/im.vector.web.settings"
    api(bob, room_data, "PUT", {"keep":"untouched"})
    def open_sound():
        bob.button_bounds("Room info: Workshop DM")
        bob.press_button("Open room settings")
        bob.press_button("Notifications")
        bob.press_button("Notification sound")
        bob.button_bounds("Browse audio files")
        tabs = json.loads(bob.accessible_controls("--tabs"))
        assert [name for name, active, *_ in tabs if active] == ["Notifications"], tabs
    def current_sound(name):
        label = "Current sound: " + name
        until(label, lambda: label in json.loads(bob.accessible_controls("--status")))
    sample = root / "Mandolin.wav"
    with wave.open(str(sample), "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(array.array("h", (int(4000 * math.sin(i * 2 * math.pi * 520 / 48000)) for i in range(19200))).tobytes())
    open_sound()
    current_sound("Default")
    bob.press_button("Browse audio files")
    bob.pick_file(sample)
    until("selected WAV", lambda: "Selected: Mandolin.wav" in json.loads(bob.accessible_controls("--status")))
    assert api(bob, room_data) == {"keep":"untouched"}
    bob.press_button("Save sound")
    sound = until("room sound stored", lambda: api(bob, room_data).get("notificationSound"))
    assert sound["name"] == sample.name and sound["size"] == sample.stat().st_size and sound["url"].startswith("mxc://")
    ogg = reference(alice, bob, dm, sound)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("DM", left=440)
    open_sound()
    current_sound("Mandolin.wav")
    next_sound = 0
    def hear(txn, frequency):
        nonlocal next_sound
        # The window coalesces room alerts arriving within one second.
        time.sleep(max(0, next_sound - time.monotonic()))
        bob.audio_capture.unlink(missing_ok=True)
        api(alice, "rooms/" + quote(dm, safe="") + "/send/m.room.message/" + txn, "PUT",
            {"msgtype":"m.text","body":txn,"m.mentions":{"user_ids":["@bob:chatrix.test"]}})
        until("recorded tone at " + str(frequency) + " Hz", lambda: recorded_tone(bob.audio_capture, frequency))
        next_sound = time.monotonic() + 1
    hear("CustomRoomSound", 520)
    bob.press_button("Reset")
    until("reset removed only the customized sound", lambda: api(bob, room_data) == {"keep":"untouched"})
    current_sound("Default")
    hear("DefaultRoomSound", 740)
    print("PASS: chose a WAV in the native picker, saved it to this room, heard 520 Hz after restart and heard 740 Hz after reset", flush=True)
    account_data = "user/%40bob%3Achatrix.test/account_data/im.vector.web.settings"
    api(bob, account_data, "PUT", {"notificationSound":dict(sound, name="Lute"), "other":"retained"})
    bob.press_button("Back to notifications")
    bob.button_bounds("Back to General")
    bob.press_button("Notification sound")
    current_sound("Lute")
    hear("InheritedSound", 520)
    assert api(bob, room_data) == {"keep":"untouched"} and api(bob, account_data)["other"] == "retained"
    print("PASS: after a room reset, the account's custom sound appeared by name and played at 520 Hz without creating a room override.", flush=True)
    chatrix(alice, bob, dm, ogg, writes, until, open_sound, hear)
    bob.press_button("Back to chat")
    bob.enable_device_tools()
    bob.type_room_draft("Mimosa")
    personal = "Your account in this room"
    editors = ("Account", personal)
    def edit(scope, value, global_value, room_value, invalid=None, error_word="Matrix"):
        bob.edit_setting("notificationSound", scope, value, global_value, editors,
                         invalid=invalid, error_word=error_word, expected_room=room_value)

    lute = dict(sound, name="Lute")
    bob.press_button("Quick settings")
    bob.press_button("Developer tools")
    bob.press_button("Settings explorer")
    bob.press_button("notificationSound")
    def displayed(prefix, expected):
        return any(json.loads(line.removeprefix(prefix)) == expected for line in
                   json.loads(bob.accessible_controls("--status")) if line.startswith(prefix))
    until("inherited Lute in the explorer", lambda: displayed("Value in this room: ", lute))
    api(bob, room_data, "PUT", {"keep":"untouched", "notificationSound":False})
    until("remote standard room tone", lambda: displayed("Value in this room: ", False))
    bob.press_button("Edit " + personal)
    bob.button_bounds("Save setting value")
    bob.xdo("key", "ctrl+a", "type", "null")
    lyre = dict(sound, name="Lyre")
    api(bob, account_data, "PUT", {"notificationSound":lyre, "other":"retained"})
    until("account sound changed while editing", lambda: any(
        line.startswith("Account: ") and "Lyre" in line for line in json.loads(bob.accessible_controls("--status"))))
    bob.press_button("Save setting value")
    until("typed null inherited the new account sound", lambda: displayed("Value in this room: ", lyre))
    assert api(bob, room_data) == {"keep":"untouched"}
    api(bob, account_data, "PUT", {"notificationSound":lute, "other":"retained"})
    until("inherited sound restored without refresh", lambda: displayed("Value in this room: ", lute))
    bob.press_button("Close")
    print("PASS: the open explorer followed a remote standard tone and an account change during editing. Saving the typed null restored the new account sound without touching other room data.", flush=True)

    # Notifications are suppressed while the recipient is reading the DM.
    def check_sound(label, txn, frequency):
        open_sound()
        current_sound(label)
        hear(txn, frequency)
        bob.press_button("Back to chat")

    edit(personal, False, lute, "false", invalid=dict(sound, url="https://example.org/sound"))
    assert api(bob, room_data) == {"keep":"untouched", "notificationSound":False}
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.see("Mimosa", left=440)
    check_sound("Default", "StandardOverride", 740)
    edit(personal, None, lute, lute)
    check_sound("Lute", "ResumedAccount", 520)
    print("PASS: the sound editor rejected an HTTPS URL. A room override of false played the standard 740 Hz tone after restart. Reset restored the account's 520 Hz sound.", flush=True)

    harp = dict(sound, name="Harp", extra={"variant":"short"})
    edit("Account", harp, harp, harp, invalid=dict(sound, type="text/plain"), error_word="audio")
    edit(personal, sound, harp, sound)
    assert api(bob, account_data)["notificationSound"] == harp
    edit("Account", None, "false", sound)
    assert "notificationSound" not in api(bob, account_data) and api(bob, account_data)["other"] == "retained"
    check_sound("Mandolin.wav", "PersonalMandolin", 520)
    edit(personal, None, "false", "false")
    assert api(bob, room_data) == {"keep":"untouched"}
    check_sound("Default", "StandardRestored", 740)
    bob.see("Mimosa", left=440)
    print("PASS: account and personal-room sound objects reset independently. The editor rejected a text MIME type and preserved unknown fields, unrelated account data and the room draft.", flush=True)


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
            message["body"] = "Hello Clementine " + txn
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
        if label == "display":
            api(bob, path + "state/m.room.member/" + quote(user, safe=""), "PUT",
                {"membership":"join", "displayname":"Clementine"})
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

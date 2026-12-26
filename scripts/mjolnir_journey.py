"""Drive two clients with a shared policy room on the disposable homeserver."""
from urllib.parse import quote
from urllib.request import Request, urlopen
import json
import os


def policies(alice, bob, api, until, new_device):
    user = alice.session()["session"]["user_id"]
    settings = "user/" + quote(user, safe="") + "/account_data/im.vector.web.settings"
    listing = api(bob, "createRoom", "POST", {"name":"Orchard policies", "preset":"public_chat",
                                              "room_alias_name":"orchard"})["room_id"]
    private = api(bob, "createRoom", "POST", {"name": "Private list", "preset": "private_chat"})["room_id"]
    rule = "rooms/" + quote(listing, safe="") + "/state/m.policy.rule.user/orchard"
    content = {"recommendation":"m.ban","reason":"Orchard list","entity":"@b?b:*"}
    api(bob, rule, "PUT", content)
    api(alice, settings, "PUT", {"org.example.keep":7})
    alice.all_rooms()
    alice.press_button("Room Options")
    alice.press_button("Show message previews: off")
    def sidebar():
        return {r["text"] for r in alice.words(enlarged=True, region=(68, 438))}
    bob.send("Valerian")
    alice.see("Valerian", left=440)
    until("encrypted preview before applying the rule", lambda: "Valerian" in sidebar())
    valerian = bob.see("Valerian", left=440)
    bob.xdo("mousemove", "--window", bob.window, int(valerian["left"]) + 4, int(valerian["top"]) + 4, "click", 3)
    bob.press_button("React")
    bob.press_button("React with thumbs up")
    alice.button_bounds("React with 👍, 1")

    def labs():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Labs")

    def hidden(word):
        return not any(w["text"] == word and int(w["left"]) >= 440 for w in alice.words())

    labs()
    alice.press_button("New ways to ignore people: off")
    alice.press_button("Back to settings")
    alice.press_button("Ignored users")
    alice.click("address", 28)
    alice.xdo("type", private)
    alice.press_button("Subscribe")
    alice.see("invited")
    assert api(alice, settings).get("mjolnirRooms", []) == []
    alice.click("address", 28)
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "#orchard:" + user.split(":", 1)[1])
    alice.press_button("Subscribe")
    alice.see("Unsubscribe")
    assert api(alice, settings) == {"org.example.keep":7, "mjolnirRooms":[listing]}
    alice.press_button("View rules")
    alice.see("Server")
    alice.see("User")
    alice.press_button("Close")
    alice.press_button("Back to chat")
    alice.see("Reveal", left=440)
    until("matching body hidden", lambda: hidden("Valerian"))
    alice.click("Reveal", left=440)
    alice.see("Valerian", left=440)
    assert "React with 👍, 1" not in json.loads(alice.accessible_controls())
    assert {"Valerian", "Welcome", "bob:"}.isdisjoint(sidebar())
    bob.send("Horehound")
    bob.see("Horehound", left=440)
    alice.see("Reveal", left=440)
    assert hidden("Horehound")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Valerian", left=440)
    alice.see("Reveal", left=440)
    assert hidden("Horehound")
    assert "Horehound" not in sidebar()
    alice.enable_device_tools()
    laptop = new_device()
    laptop.login("alice")
    laptop.enable_device_tools()
    key = "mjolnirRooms"
    member = "rooms/" + quote(listing, safe="") + "/state/m.room.member/" + quote(user, safe="")
    original = {**api(alice, settings), "org.example.nested":{"other":[1, 2]}}
    api(alice, settings, "PUT", original)
    alice.edit_setting(key, "Account", [], [], ("Account",), [listing, listing], "distinct")
    alice.see("Horehound", left=440)
    assert api(alice, settings) == {**original, key:[]}
    assert api(bob, member)["membership"] == "join"
    laptop.edit_setting(key, "Account", None, [], ("Account",), ["#orchard:chatrix.test"], "array")
    assert api(alice, settings) == {k:v for k,v in original.items() if k != key}
    laptop.edit_setting(key, "Account", [listing], [listing], ("Account",))
    alice.see("Reveal", left=440)
    until("another device restored the rule", lambda: hidden("Horehound"))
    assert api(alice, settings) == original
    print("PASS: clearing and resetting moderation lists kept the room membership and nested settings. Restoring Orchard on another device hid Horehound again.", flush=True)
    api(bob, rule, "PUT", {})
    alice.see("Horehound", left=440)
    alice.button_bounds("React with 👍, 1")
    print("PASS: revealing Valerian kept Bob's reaction hidden until the publisher removed the rule.", flush=True)
    until("preview restored on remote rule removal", lambda: "Horehound" in sidebar())
    print("PASS: the room list kept the moderated message hidden after a timeline reveal and restart. Removing the rule restored the latest preview.", flush=True)
    server_rule = rule.replace("m.policy.rule.user", "org.matrix.mjolnir.rule.server")
    api(bob, server_rule, "PUT", {**content, "entity":"*.test","recommendation":"org.matrix.mjolnir.ban"})
    alice.see("Reveal", left=440)
    assert hidden("Horehound")
    labs()
    alice.press_button("Reset moderation feature")
    alice.press_button("Back to chat")
    alice.see("Horehound", left=440)
    assert api(alice, settings)["mjolnirRooms"] == [listing]
    print("PASS: user and server globs hid matching messages. Revealing one survived restart; the publisher's rule removal and the device Labs reset restored the other message.", flush=True)
    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    alice.send("/devtools")
    alice.press_button("Show hidden events in timeline: off")
    alice.press_button("Close")
    dm = quote(alice.selected(), safe="")
    send = "rooms/" + dm + "/send/m.room.message/"
    root = api(alice, send + "root", "PUT", {"msgtype":"m.text", "body":"Rosemary"})["event_id"]
    api(bob, send + "reply", "PUT", {
        "msgtype":"m.text", "body":"Lavender Secret", "format":"org.matrix.custom.html",
        "formatted_body":'Lavender <span data-mx-spoiler>Secret</span>',
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True,
                        "m.in_reply_to":{"event_id":root}},
    })
    preview = "Open thread: 1 reply, bob: Lavender [Spoiler]"
    alice.button_bounds(preview)
    alice.press_button("Room info")
    alice.click("Threads", left=800)
    def list_preview():
        return " ".join(w["text"] for w in alice.words(enlarged=True, region=(800, 1120)))
    def visible_reply():
        until("Lavender with the spoiler concealed", lambda: "Lavender [Spoiler]" in list_preview())
        assert hidden("Secret")
        assert alice.color_area((42, 191, 206), "24x24+911+694") > 300
    visible_reply()
    api(bob, "rooms/" + dm + "/send/org.chatrix.Jasmine/diagnostic", "PUT", {"count":3})
    def diagnostic():
        return any("jasmine" in w["text"].lower() for w in alice.words(enlarged=True, region=(440,1120)))
    until("diagnostic visible before applying the moderation list", diagnostic)
    labs()
    alice.press_button("New ways to ignore people: off")
    alice.press_button("Back to chat")
    alice.see("Reveal", left=440)
    until("moderation concealed the diagnostic event type", lambda: not diagnostic())
    alice.button_bounds("Open thread: Message hidden by a moderation rule", 800, 1120)
    assert hidden("Lavender") and hidden("Rosemary")
    api(bob, rule, "PUT", content)
    api(bob, server_rule, "PUT", {})
    alice.button_bounds("Open thread: Rosemary", 800, 1120)
    alice.button_bounds("Open thread: 1 reply", 440, 800)
    assert hidden("Lavender") and preview not in json.loads(alice.accessible_controls())
    assert "Lavender" not in list_preview()
    assert alice.color_area((42, 191, 206), "24x24+911+694") == 0
    hawthorn = api(bob, send + "hawthorn", "PUT", {"msgtype":"m.text", "body":"Hawthorn"})["event_id"]
    pins = "rooms/" + dm + "/state/m.room.pinned_events"
    api(alice, pins, "PUT", {"pinned":[hawthorn]})
    alice.press_button("Back to room info")
    alice.press_button("Pinned messages")
    alice.button_bounds("Reveal message", 800, 1120)
    assert hidden("Hawthorn") and "Hawthorn" not in alice.accessible_controls("--text")
    alice.press_button("Open menu")
    alice.button_bounds("Unpin", 800, 1120)
    assert {"Forward", "Delete"}.isdisjoint(json.loads(alice.accessible_controls()))
    alice.xdo("key", "Escape")
    x, y, w, h = alice.button_bounds("Reveal message", 800, 1120)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.see("Hawthorn", left=800)
    alice.see("Hawthorn", left=440, right=800)
    assert "Hawthorn" not in json.loads(alice.accessible_controls("--status"))
    assert "Hawthorn" not in sidebar()
    alice.press_button("Open menu")
    alice.button_bounds("Forward", 800, 1120)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/revealed-pin.png")
    alice.xdo("key", "Escape")
    alice.press_button("Back to room info")
    alice.press_button("Threads")
    alice.button_bounds("Open thread: Rosemary", 800, 1120)
    print("PASS: the hidden pin allowed Unpin but withheld Forward and Delete. Reveal showed Hawthorn in the tile and timeline while the banner and sidebar still concealed it.", flush=True)
    alice.xdo("key", "ctrl+comma")
    alice.press_button("Ignored users")
    alice.press_button("Unsubscribe")
    until("subscription removed", lambda: api(alice, settings)["mjolnirRooms"] == [])
    assert api(bob, member)["membership"] == "leave"
    alice.press_button("Back to chat")
    until("unsubscribing revealed the same custom event", diagnostic)
    until("pin banner restored after unsubscribe", lambda: "Hawthorn" in json.loads(alice.accessible_controls("--status")))
    api(alice, pins, "PUT", {"pinned":[]})
    alice.button_bounds(preview)
    visible_reply()
    print("PASS: Rosemary returned when the server rule cleared. Both thread previews hid Bob's reply until unsubscribe, then showed Lavender with its spoiler concealed.", flush=True)
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.see("Horehound", left=440)
    print("PASS: the custom Jasmine event appeared with hidden events enabled, disappeared under the server rule, and reappeared after unsubscribing.", flush=True)
    print("PASS: subscribing by alias joined the list; an inaccessible room was not recorded. Unsubscribing left the room and restored the hidden message.", flush=True)


def open_personal(alice):
    alice.xdo("key", "ctrl+comma")
    alice.press_button("Ignored users")
    alice.press_button("Personal ban list")


def create_personal(alice, server, until):
    from recent_emoji_journey import peer_login
    from session_record_journey import account_data

    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    alice.send("Marigold")
    alice.see("Marigold", left=440)
    alice.xdo("key", "ctrl+comma")
    alice.press_button("Labs")
    alice.press_button("New ways to ignore people: off")
    alice.press_button("Back to settings")
    alice.press_button("Ignored users")
    alice.press_button("Personal ban list")
    alice.click("Server", 28)
    alice.xdo("type", "@bob:*")
    alice.press_button("Ignore")
    alice.see("Remove", buttons=True)
    alice.press_button("Back to chat")
    alice.see("Marigold", left=440)
    alice.click("Reveal", left=440)
    alice.see("Welcome", left=440)
    session = alice.session()["session"]
    def get(path):
        with urlopen(Request(server + "/_matrix/client/v3/" + path, headers={
                "Authorization": "Bearer " + session["access_token"]})) as response:
            return json.load(response)
    settings = get("user/" + quote(session["user_id"], safe="") + "/account_data/im.vector.web.settings")
    personal = settings["mjolnirPersonalRoom"]
    assert settings["mjolnirRooms"] == [personal]
    state = "rooms/" + quote(personal, safe="") + "/state/"
    assert get(state + "m.room.name")["name"] == "My Ban List"
    assert get(state + "m.room.join_rules")["join_rule"] == "invite"
    rule = state + "m.policy.rule.user/" + quote("rule:@bob:*", safe="")
    assert get(rule)["entity"] == "@bob:*"
    alice.enable_device_tools()
    path = "user/" + quote(session["user_id"], safe="") + "/account_data/im.vector.web.settings"
    key = "mjolnirPersonalRoom"
    alice.edit_setting(key, "Account", None, "null", ("Account",), "My Ban List", "Matrix")
    assert get(path) == {k:v for k,v in settings.items() if k != key}
    alice.xdo("key", "ctrl+comma")
    alice.press_button("Ignored users")
    alice.button_bounds("View rules")
    alice.press_button("Back to chat")
    alice.edit_setting(key, "Account", personal, personal, ("Account",), "", "Matrix")
    assert get(path) == settings
    alice.edit_setting("mjolnirRooms", "Account", None, [], ("Account",))
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("Marigold", left=440)
    open_personal(alice)
    alice.button_bounds("Remove")
    alice.press_button("Back to chat")
    assert get(path) == {k:v for k,v in settings.items() if k != "mjolnirRooms"}
    peer_login(server)("rooms/" + quote(alice.selected(), safe="") + "/send/m.room.message/aster",
                       {"msgtype":"m.text", "body":"Aster"})
    alice.see("Aster", left=440)
    account_data(server, session, "im.vector.web.settings", {**settings, "mjolnirRooms":None})
    open_personal(alice)
    alice.press_button("Remove")
    until("personal rule cleared while unsubscribed", lambda: get(rule) == {})
    alice.see("rules")
    alice.click("Server", 28)
    alice.xdo("type", "@bob:*")
    alice.press_button("Ignore")
    alice.button_bounds("Remove")
    alice.press_button("Back to chat")
    assert get(rule)["entity"] == "@bob:*"
    assert get(path)["mjolnirRooms"] is None
    alice.see("Aster", left=440)
    alice.edit_setting("mjolnirRooms", "Account", [personal], [personal], ("Account",))
    alice.see("Reveal", left=440)
    assert "Aster" not in alice.accessible_controls("--text")
    assert get(path) == settings
    print("PASS: resetting the personal list kept its subscription. Resetting subscriptions kept the personal rule editable after restart. Restoring both IDs kept the original room.", flush=True)


def remove_personal(alice, until):
    until("Element's server rule hid the user's own Marigold message", lambda:
          any(w["text"] == "Reveal" for w in alice.words()) and
          not any(w["text"] == "Marigold" and int(w["left"]) >= 440 for w in alice.words()), timeout=120)
    alice.see("Welcome", left=440)
    open_personal(alice)
    alice.click("Remove", buttons=True)
    alice.see("rules")
    alice.press_button("Back to chat")
    alice.see("Marigold", left=440)
    alice.send("Restored")
    print("PASS: Element's server rule hid a previously visible message in Chatrix. Removing the rule restored the message.", flush=True)

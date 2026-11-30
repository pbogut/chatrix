"""Drive two clients with a shared policy room on the disposable homeserver."""
from urllib.parse import quote


def policies(alice, bob, api, until):
    user = alice.session()["session"]["user_id"]
    settings = "user/" + quote(user, safe="") + "/account_data/im.vector.web.settings"
    listing = api(bob, "createRoom", "POST", {"name":"Orchard policies", "preset":"public_chat",
                                              "room_alias_name":"orchard"})["room_id"]
    private = api(bob, "createRoom", "POST", {"name": "Private list", "preset": "private_chat"})["room_id"]
    rule = "rooms/" + quote(listing, safe="") + "/state/m.policy.rule.user/orchard"
    content = {"recommendation":"m.ban","reason":"Orchard list","entity":"@b?b:*"}
    api(bob, rule, "PUT", content)
    api(alice, settings, "PUT", {"org.example.keep":7})
    bob.send("Valerian")
    alice.see("Valerian", left=440)

    def labs():
        alice.xdo("key", "ctrl+comma")
        alice.click("Labs", buttons=True)

    def hidden(word):
        return not any(w["text"] == word and int(w["left"]) >= 440 for w in alice.words())

    labs()
    alice.click("ignore")
    alice.click("Back", buttons=True)
    alice.click("Ignored", buttons=True)
    alice.click("address", 28)
    alice.xdo("type", private)
    alice.click("Subscribe")
    alice.see("invited")
    assert api(alice, settings).get("mjolnirRooms", []) == []
    alice.click("address", 28)
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "#orchard:" + user.split(":", 1)[1])
    alice.click("Subscribe")
    alice.see("Unsubscribe")
    assert api(alice, settings) == {"org.example.keep":7, "mjolnirRooms":[listing]}
    alice.click("View", buttons=True)
    alice.see("Server")
    alice.see("User")
    alice.click("Close")
    alice.click("chat")
    alice.see("Reveal", left=440)
    until("matching body hidden", lambda: hidden("Valerian"))
    alice.click("Reveal", left=440)
    alice.see("Valerian", left=440)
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
    api(bob, rule, "PUT", {})
    alice.see("Horehound", left=440)
    server_rule = rule.replace("m.policy.rule.user", "org.matrix.mjolnir.rule.server")
    api(bob, server_rule, "PUT", {**content, "entity":"*.test","recommendation":"org.matrix.mjolnir.ban"})
    alice.see("Reveal", left=440)
    assert hidden("Horehound")
    labs()
    alice.click("Reset", buttons=True)
    alice.click("chat")
    alice.see("Horehound", left=440)
    assert api(alice, settings)["mjolnirRooms"] == [listing]
    print("PASS: user and server globs hid matching messages. Revealing one survived restart; the publisher's rule removal and the device Labs reset restored the other message.", flush=True)
    labs()
    alice.click("ignore")
    alice.click("Back", buttons=True)
    alice.click("Ignored", buttons=True)
    alice.click("Unsubscribe")
    until("subscription removed", lambda: api(alice, settings)["mjolnirRooms"] == [])
    member = "rooms/" + quote(listing, safe="") + "/state/m.room.member/" + quote(user, safe="")
    assert api(bob, member)["membership"] == "leave"
    alice.click("chat")
    alice.see("Horehound", left=440)
    print("PASS: subscribing by alias joined the list; an inaccessible room was not recorded. Unsubscribing left the room and restored the hidden message.", flush=True)

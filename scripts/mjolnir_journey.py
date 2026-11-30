"""Drive two clients with a shared policy room on the disposable homeserver."""
from urllib.parse import quote


def policies(alice, bob, api, until):
    user = alice.session()["session"]["user_id"]
    settings = "user/" + quote(user, safe="") + "/account_data/im.vector.web.settings"
    listing = api(bob, "createRoom", "POST", {"name":"Orchard policies", "preset":"public_chat",
                                              "room_alias_name":"orchard"})["room_id"]
    api(alice, "join/" + quote(listing, safe=""), "POST", {})
    rule = "rooms/" + quote(listing, safe="") + "/state/m.policy.rule.user/orchard"
    content = {"recommendation":"m.ban","reason":"Orchard list","entity":"@b?b:*"}
    api(bob, rule, "PUT", content)
    api(alice, settings, "PUT", {"mjolnirRooms":[listing], "org.example.keep":7})
    bob.send("Valerian")
    alice.see("Valerian", left=440)

    def labs():
        alice.xdo("key", "ctrl+comma")
        alice.click("Labs", buttons=True)

    def hidden(word):
        return not any(w["text"] == word and int(w["left"]) >= 440 for w in alice.words())

    labs()
    alice.click("ignore")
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

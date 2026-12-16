"""Check bridge metadata as an ordinary member and its device-local Labs switch."""
import json
from urllib.parse import quote


def bridges(alice, bob, api, room):
    def general(app):
        app.click_room_action("Room settings")
        app.see("General")

    def labs():
        bob.xdo("key", "ctrl+comma")
        bob.click("Labs", buttons=True)

    def absent(app):
        assert all(w["text"].casefold() != "bridges" for w in app.words(True, enlarged=True))

    for app in (alice, bob):
        app.press_button("Room info")
        general(app)
        absent(app)
        app.click("chat")
    labs()
    bob.click("Bridge", buttons=True)
    bob.click("chat")
    bob.xdo("key", "ctrl+comma")
    bob.click("Appearance")
    bob.xdo("mousemove", "--window", bob.window, 550, 540, "click", "--repeat", 18, 5)
    bob.click("Reset", buttons=True)
    bob.xdo("mousemove", "--window", bob.window, 550, 320, "click", "--repeat", 18, 4)
    bob.click("Dark")
    bob.click("chat")
    general(bob)
    bob.click("Bridges", buttons=True)
    bob.see("advertise")
    state = "rooms/" + quote(room, safe="") + "/state/"
    picture = api(alice, state+"m.room.avatar/")["url"]
    card = {"protocol":{"id":"irc","displayname":"IRC","avatar_url":picture},
            "channel":{"id":"#atrium","displayname":"Atrium"},
            "network":{"id":"grove", "displayname":"Grove"},
            "creator":"@bob:chatrix.test"}
    api(alice, state+"uk.half-shot.bridge/irc", "PUT", card)
    for word in ("IRC", "Atrium", "Grove", "Manager", "Creator"):
        bob.see(word)
    assert bob.swatch((237, 74, 163))
    card["channel"]["displayname"] = "Maple"
    api(alice, state+"m.bridge/irc", "PUT", card)
    bob.see("Maple")
    assert not any(w["text"] == "Atrium" for w in bob.words())
    bob.click("Manager", buttons=True)
    bob.button_bounds("Copy Matrix ID")
    bob.see("@alice:chatrix.test")
    bob.press_button("Close profile")
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.press_button("Room info")
    general(bob)
    bob.click("Bridges", buttons=True)
    bob.see("Maple")
    for kind in ("uk.half-shot.bridge", "m.bridge"):
        api(alice, state+kind+"/irc", "PUT", {})
    bob.see("advertise")
    bob.click("chat")
    labs()
    bob.click("Reset", buttons=True)
    bob.click("chat")
    general(bob)
    absent(bob)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    (bob.config / "config.json").write_text(json.dumps({"features":{"feature_bridge_state":"enable"}}))
    bob.start()
    bob.see("Send", left=440)
    labs()
    bob.see("deployment)")
    bob.click("chat")
    bob.press_button("Room info")
    general(bob)
    bob.click("Bridges", buttons=True)
    bob.see("advertise")
    general(alice)
    absent(alice)
    print("PASS: the member saw live bridge details, the protocol image and the manager's profile. Stable metadata replaced a legacy card. Reset, restart and a deployment override changed only the intended device.", flush=True)

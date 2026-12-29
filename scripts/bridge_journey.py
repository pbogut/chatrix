"""Check bridge metadata as an ordinary member and its device-local Labs switch."""
import json
from pathlib import Path
from urllib.parse import quote


def bridges(alice, bob, api, room, until):
    def labs():
        bob.open_settings()
        bob.press_button("Labs")

    def check_bridges_hidden(app):
        app.press_button("Open room settings")
        app.button_bounds("Polls")
        assert "Bridges" not in json.loads(app.accessible_controls())
        app.press_button("Back to chat")

    def open_bridges():
        bob.press_button("Open room settings")
        bob.press_button("Bridges")
        until("Bridges selected", lambda: [name for name, active, *_ in
              json.loads(bob.accessible_controls("--tabs")) if active] == ["Bridges"])

    opened = Path(bob.env["CHATRIX_OPENED_URL"])

    def follow(button, url):
        opened.unlink(missing_ok=True)
        bob.press_button(button)
        until(f"{button} opened {url}", lambda: opened.exists() and opened.read_text().strip() == url)

    def profile(role, user):
        bob.press_button(f"{role}: {user}")
        bob.press_button("Copy Matrix ID")
        bob.button_bounds("Matrix ID copied")
        assert bob.run("xclip", "-selection", "clipboard", "-o").stdout == user
        bob.press_button("Close profile")

    for app in (alice, bob):
        check_bridges_hidden(app)
    labs()
    bob.press_button("Bridge information: off")
    bob.button_bounds("Bridge information: on")
    bob.press_button("Back to chat")
    bob.open_settings()
    bob.press_button("Appearance")
    bob.press_button("Reset device appearance")
    bob.press_button("Match system theme: on")
    bob.press_button("Dark")
    bob.button_bounds("✓ Dark")
    bob.press_button("Back to chat")
    open_bridges()
    bob.see("advertise")
    follow("About Matrix bridges", "https://matrix.org/bridges/")
    state = "rooms/" + quote(room, safe="") + "/state/"
    picture = api(alice, state+"m.room.avatar/")["url"]
    card = {
        "protocol": {"id": "irc", "displayname": "IRC", "avatar_url": picture},
        "channel": {"id": "#atrium", "displayname": "Atrium", "external_url": "https://irc.example.org/join?room=%23atrium"},
        "network": {"id": "grove", "displayname": "Grove", "external_url": "http://grove.example.org/about#network"},
        "creator": "@bob:chatrix.test",
    }
    api(alice, state+"uk.half-shot.bridge/irc", "PUT", card)
    for word in ("IRC", "Atrium", "Grove", "Manager", "Creator"):
        bob.see(word)
    assert bob.swatch((237, 74, 163))
    follow("About Matrix bridges", "https://matrix.org/bridges/")
    follow("Channel: Atrium", card["channel"]["external_url"])
    follow("Network: Grove", card["network"]["external_url"])
    opened.unlink()
    card["channel"]["displayname"] = "Maple"
    card["channel"]["external_url"] = "file:///tmp/maple"
    card["network"]["external_url"] = "javascript:void(0)"
    bob.focus_button("Channel: Atrium")
    api(alice, state+"m.bridge/irc", "PUT", card)
    until("removed link returned focus to Back", lambda: "Back to General" in
          json.loads(bob.accessible_controls("--focused")))
    bob.click("Maple")
    bob.click("Grove")
    assert not any(w["text"] == "Atrium" for w in bob.words())
    assert {"Channel: Maple", "Channel: Atrium", "Network: Grove"}.isdisjoint(json.loads(bob.accessible_controls()))
    assert not opened.exists()
    print("PASS: bridge help opened with and without a card. Channel and network opened distinct URLs. Rejected URLs left plain labels.", flush=True)
    profile("Manager", "@alice:chatrix.test")
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    open_bridges()
    bob.see("Maple")
    profile("Creator", card["creator"])
    open_bridges()
    card.update(bridgebot="@bob:chatrix.test", creator="@alice:chatrix.test")
    api(alice, state+"m.bridge/irc", "PUT", card)
    profile("Manager", card["bridgebot"])
    open_bridges()
    profile("Creator", card["creator"])
    open_bridges()
    bob.see("Maple")
    print("PASS: Manager opened the sender Alice and Creator opened Bob. After the update, Manager opened Bob and Creator opened Alice.", flush=True)
    for kind in ("uk.half-shot.bridge", "m.bridge"):
        api(alice, state+kind+"/irc", "PUT", {})
    bob.see("advertise")
    bob.press_button("Back to chat")
    labs()
    bob.press_button("Reset bridge information")
    bob.button_bounds("Bridge information: off")
    bob.press_button("Back to chat")
    check_bridges_hidden(bob)
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    (bob.config / "config.json").write_text(json.dumps({
        "show_labs_settings": True, "features":{"feature_bridge_state":"enable"}}))
    bob.start()
    bob.see("Send", left=440)
    labs()
    bob.see("deployment)")
    assert {"Bridge information: on", "Bridge information: off", "Reset bridge information"}.isdisjoint(
        json.loads(bob.accessible_controls()))
    bob.press_button("Back to chat")
    open_bridges()
    bob.see("advertise")
    check_bridges_hidden(alice)
    print("PASS: the member saw the protocol image and live replacement of the legacy card. The Labs choice survived appearance reset and restart. Reset and deployment override affected only Bob's device.", flush=True)

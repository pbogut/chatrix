"""Navigate to a contact, joined room and distant event through Matrix links."""
from urllib.parse import quote
from pathlib import Path
import os
import shutil
import subprocess


def links(alice, bob, api, until):
    source = alice.selected()
    alice.type_message("MapleDraft")
    alice.click("Close", left=800)

    def visit(link):
        alice.click("Manage", right=438)
        field = alice.see("Name", right=438)
        alice.xdo("mousemove", "--window", alice.window, int(field["left"])+4, int(field["top"])+4, "click", 1)
        alice.xdo("type", link)
        alice.xdo("key", "Return")

    visit("matrix:u/bob:chatrix.test")
    alice.see("Private")
    alice.see("bob")
    alice.click("Close", buttons=True)
    assert alice.selected() == source
    alice.see("MapleDraft", left=440)
    room = api(bob, "createRoom", "POST", {
        "name":"Juniper", "room_alias_name":"juniper", "preset":"public_chat",
        "initial_state":[{"type":"m.room.history_visibility","state_key":"","content":{"history_visibility":"world_readable"}}],
    })["room_id"]
    path = "rooms/" + quote(room, safe="") + "/send/m.room.message/"
    event = api(bob, path+"marker", "PUT", {"msgtype":"m.text","body":"Obelisk"})["event_id"]
    reply = api(bob, path+"reply", "PUT", {"msgtype":"m.text","body":"Lodestone", "m.relates_to":{
        "rel_type":"m.thread", "event_id":event, "m.in_reply_to":{"event_id":event}, "is_falling_back":True,
    }})["event_id"]
    for i in range(65):
        api(bob, path+str(i), "PUT", {"msgtype":"m.text","body":"Landmark " + str(i)})
    link = "https://matrix.to/#/" + quote("#juniper:chatrix.test", safe="") + "/" + quote(event, safe="") + "?via=chatrix.test"
    visit(link)
    alice.click("Cancel", right=438)
    assert room not in api(alice, "joined_rooms")["joined_rooms"] and alice.selected() == source
    visit(link)
    alice.click("Continue", right=438)
    alice.see("Obelisk", left=440)
    alice.see("Landmark", left=440)
    assert alice.selected() == room
    visit("matrix:roomid/" + quote(source[1:], safe=":") + "?via=chatrix.test")
    alice.see("MapleDraft", left=440)
    assert alice.selected() == source
    print("PASS: user and room links preserved the encrypted draft. Cancelling an event link kept membership unchanged; joining opened the original marker in context.", flush=True)
    app_dir = alice.config.parent / "applications-data"
    applications = app_dir / "applications"
    applications.mkdir(parents=True)
    desktop = "org.chatrix.Chatrix.desktop"
    shutil.copy(Path("defaults") / desktop, applications / desktop)
    (alice.config / "mimeapps.list").write_text("[Default Applications]\nx-scheme-handler/matrix=" + desktop + ";\n")
    env = dict(alice.env, XDG_CONFIG_HOME=str(alice.config), XDG_DATA_HOME=str(app_dir),
               PATH=str(Path("target/debug").resolve()) + os.pathsep + alice.env["PATH"])
    subprocess.run(["update-desktop-database", str(applications)], check=True, env=env)
    alice.xdo("key", "ctrl+comma")
    alice.see("pairing")
    subprocess.run(["gio", "open", "matrix:u/bob:chatrix.test"], check=True, env=env)
    alice.see("Private")
    alice.see("MapleDraft", left=440)
    device = alice.session()["session"]["device_id"]
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start(link)
    alice.see("Obelisk", left=440)
    assert alice.selected() == room and alice.session()["session"]["device_id"] == device
    print("PASS: the registered matrix: handler opened a profile in the running session, and launching the stopped app with an event link restored its device and opened the event.", flush=True)
    subprocess.run(["gio", "open", "matrix:roomid/" + quote(source[1:], safe=":")], check=True, env=env)
    alice.see("MapleDraft", left=440)
    subprocess.run(["gio", "open", "matrix:roomid/" + quote(room[1:], safe=":") + "/e/" + quote(reply[1:], safe="")], check=True, env=env)
    alice.see("Lodestone", left=440)
    alice.see("live", left=440)
    alice.send("Compass")
    alice.see("Compass", left=440)
    history = "rooms/" + quote(room, safe="") + "/messages?dir=b&limit=4"
    def sent():
        return next((e["content"] for e in api(bob, history)["chunk"] if e["content"].get("body") == "Compass"), None)
    assert "m.relates_to" not in until("the room composer sent outside the old thread", sent)
    alice.see("Landmark", left=440)
    print("PASS: sending from the room composer at a historical thread reply returned to live messages and sent to the room.", flush=True)

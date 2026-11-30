"""Navigate to a contact, joined room and distant event through Matrix links."""
from urllib.parse import quote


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

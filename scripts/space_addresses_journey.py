"""Manage Lab's addresses from two windows, reading Synapse as Bob."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, server, get, until):
    def buttons(app):
        return json.loads(app.accessible_controls())

    def status(app, text):
        until(f"{app.name}: {text}", lambda: text in json.loads(app.accessible_controls("--status")))

    def selection(app):
        session = app.session()
        saved = json.loads((app.data / session["store"] / "selection.json").read_text())
        return session["session"]["user_id"], session["session"]["device_id"], saved["room"], saved["space"]

    def visibility(app):
        app.space_menu("Space settings")
        app.press_button("Security & Privacy")

    drafts = {alice: "CloverDraft", bob: "BirchDraft"}
    chats = {app: selection(app)[:3] for app in drafts}
    for app, draft in drafts.items():
        app.type_room_draft(draft)
        app.see(draft, left=440)

    alice.click("Lab", right=70)
    alice.space_menu("Space settings")
    space = selection(alice)[3]
    path = quote(space, safe="")
    room = "rooms/" + path
    # Topic permission opens the space menu's Settings entry without granting
    # Bob permission to change m.room.canonical_alias.
    alice.press_button("Roles & Permissions")
    alice.press_button("Permission levels")
    alice.button_bounds("Member roles")
    assert "Change topic · Moderator 50 (inherited)" in buttons(alice), buttons(alice)
    alice.press_button("Change topic · Moderator 50 (inherited)")
    alice.press_button("Member")
    alice.press_button("Confirm change")
    alice.button_bounds("Change topic · Member 0")
    alice.press_button("Back to General")
    alice.press_button("Security & Privacy")
    alice.button_bounds("Anyone can join")
    assert {"Room addresses", "Room directory"}.isdisjoint(buttons(alice))
    alice.press_button("Anyone can join")
    alice.press_button("Room addresses")
    alice.button_bounds("Create local address")

    join = Request(server + "/_matrix/client/v3/join/" + path, b"{}", headers={
        "Authorization": "Bearer " + bob.session()["session"]["access_token"], "Content-Type": "application/json"})
    with urlopen(join, timeout=10) as response:
        assert json.load(response)["room_id"] == space
    assert get(room + "/state/m.room.create")["type"] == "m.space"
    levels = get(room + "/state/m.room.power_levels")["events"]
    assert levels["m.room.topic"] == 0 and levels["m.room.canonical_alias"] == 50
    bob.click("Lab", right=70)
    visibility(bob)
    bob.press_button("Room addresses")
    bob.press_button("Show local addresses")
    status(bob, "Main address: None")

    willow, linden = "#willow:chatrix.test", "#linden:chatrix.test"

    def check(main, alternatives, local, listing="private"):
        state = get(room + "/state/m.room.canonical_alias")
        assert (state.get("alias"), state.get("alt_aliases", [])) == (main, alternatives), state
        assert set(get(room + "/aliases")["aliases"]) == set(local)
        for alias in (willow, linden):
            target = get("directory/room/" + quote(alias, safe="")).get("room_id")
            assert target == (space if alias in local else None), (alias, target)
        assert get("directory/list/room/" + path)["visibility"] == listing
        assert get(room + "/state/m.room.join_rules")["join_rule"] == "public"
        for app in drafts:
            assert selection(app) == (*chats[app], space)

    bob.click("Enter", 27)
    bob.xdo("type", "willow")
    bob.xdo("key", "Return")
    bob.button_bounds("Delete local address: " + willow)
    check(None, [], [willow])
    assert "Set as main: " + willow not in buttons(alice)
    alice.press_button("Refresh addresses")
    alice.button_bounds("Set as main: " + willow)
    alice.click("Enter", 27)
    alice.xdo("type", "linden")
    alice.press_button("Create local address")
    status(alice, "Main address: " + linden)
    both = [willow, linden]
    check(linden, [], both)
    print("PASS: Lab offered addresses only after becoming public. Bob created Willow without publishing. Alice refreshed and created Linden as main. Lab stayed unlisted.", flush=True)

    def publish_willow():
        alice.click("Alternative", 27)
        alice.xdo("type", willow)
        alice.xdo("key", "Return")
        status(alice, willow + " · alternative")

    alice.press_button("Hide local addresses")
    publish_willow()
    check(linden, [willow], both)
    bob.press_button("Refresh addresses")
    status(bob, "Main address: " + linden)
    status(bob, willow + " · alternative")
    assert not any(b.startswith(("Add alternative", "Clear main address", "Set as main", "Unlist alternative"))
                   for b in buttons(bob))
    bob.press_button("Delete local address: " + linden)
    bob.press_button("Confirm deletion: " + linden)
    bob.see("permission")
    check(linden, [willow], both)

    for action, main in [("Set as main: " + willow, willow), ("Set as main: " + linden, linden),
                         ("Clear main address: " + linden, None), ("Set as main: " + linden, linden)]:
        alice.press_button(action)
        status(alice, "Main address: " + (main or "None"))
        check(main, [willow], both)
    print("PASS: Bob refreshed both published addresses, lacked publishing controls and could not delete Linden. Switching, clearing and restoring the main address kept Willow published and both aliases resolvable.", flush=True)

    for app in drafts:
        app.press_button("Back to Security & Privacy")
        app.press_button("Room directory")
        status(app, "Not listed in the public directory")
    assert "Publish" not in buttons(bob)
    alice.press_button("Publish")
    status(alice, "Listed in the public directory")
    check(linden, [willow], both, "public")
    status(bob, "Not listed in the public directory")
    bob.press_button("Refresh listing")
    status(bob, "Listed in the public directory")
    assert "Unpublish" not in buttons(bob)
    alice.press_button("Back to chat")
    alice.see(drafts[alice], left=440)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see(drafts[alice], left=440)
    visibility(alice)
    alice.press_button("Room addresses")
    status(alice, "Main address: " + linden)
    status(alice, willow + " · alternative")
    alice.button_bounds("Show local addresses")
    check(linden, [willow], both, "public")
    print("PASS: Bob refreshed Lab's read-only listing after Alice published it. Alice reopened both addresses after restart with her workshop draft.", flush=True)

    alice.press_button("Unlist alternative: " + willow)
    alice.button_bounds("Confirm unlisting: " + willow)
    alice.press_button("Cancel")
    alice.button_bounds("Unlist alternative: " + willow)
    check(linden, [willow], both, "public")
    alice.press_button("Unlist alternative: " + willow)
    alice.press_button("Confirm unlisting: " + willow)
    until("Willow unlisted", lambda: willow + " · alternative" not in json.loads(alice.accessible_controls("--status")))
    check(linden, [], both, "public")

    # Delete a still-published alternative, then the main address.
    publish_willow()
    alice.press_button("Show local addresses")
    alice.press_button("Delete local address: " + willow)
    alice.button_bounds("Confirm deletion: " + willow)
    alice.press_button("Cancel")
    alice.button_bounds("Delete local address: " + willow)
    check(linden, [willow], both, "public")
    for alias, main, local in [(willow, linden, [linden]), (linden, None, [])]:
        alice.press_button("Delete local address: " + alias)
        alice.press_button("Confirm deletion: " + alias)
        until("deleted " + alias, lambda: "Confirm deletion: " + alias not in buttons(alice))
        check(main, [], local, "public")
    alice.press_button("Back to Security & Privacy")
    alice.press_button("Room addresses")
    status(alice, "Main address: None")
    alice.button_bounds("Create local address")
    assert not any(b.startswith(("Delete local address", "Set as main", "Unlist alternative")) for b in buttons(alice))
    alice.press_button("Back to Security & Privacy")
    alice.press_button("Room directory")
    alice.press_button("Unpublish")
    alice.press_button("Confirm unlisting")
    status(alice, "Not listed in the public directory")
    bob.press_button("Refresh listing")
    status(bob, "Not listed in the public directory")
    check(None, [], [])
    for app, draft in drafts.items():
        app.press_button("Back to chat")
        app.type_message("", left=440)
        app.check_focused_text(draft)
        assert selection(app) == (*chats[app], space)
    print("PASS: Cancel kept Willow twice. Unlisting kept its mapping. Deleting the republished alternative and then the main address left Lab listed until Unpublish. Both clients kept their accounts, rooms and drafts.", flush=True)

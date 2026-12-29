"""Navigate to a contact, joined room and distant event through Matrix links."""
from urllib.parse import parse_qs, quote, unquote, urlsplit
from pathlib import Path
import os
import json
import shutil
import subprocess


def links(alice, bob, api, until):
    source = alice.selected()
    alice.type_message("MapleDraft")
    alice.click("Close", left=800)

    def visit(link):
        alice.open_directory()
        field = alice.see("Name", right=438)
        alice.xdo("mousemove", "--window", alice.window, int(field["left"])+4, int(field["top"])+4, "click", 1)
        alice.xdo("type", link)
        alice.xdo("key", "Return")

    visit("matrix:u/bob:chatrix.test")
    alice.button_bounds("Copy Matrix ID")
    alice.see("bob")
    alice.press_button("Close profile")
    assert alice.selected() == source
    alice.see("MapleDraft", left=440)
    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    dm_path = "rooms/" + quote(alice.selected(), safe="") + "/send/m.room.message/"
    body = "Basil  (@charlie:chatrix.test),  Mint"
    api(bob, dm_path + "plain-contact", "PUT", {"msgtype":"m.text", "body":body})
    first = alice.see("Basil", left=440)
    y = int(first["top"]) + int(first["height"]) // 2
    alice.xdo("mousemove", "--window", alice.window, int(first["left"]) + 92, y, "click", 1)
    alice.button_bounds("Close profile")
    alice.see("charlie")
    alice.press_button("Close profile")
    print("PASS: clicking a plain Matrix ID in parentheses in Bob's message opened Charlie's profile.", flush=True)
    root = api(bob, dm_path + "mention-link", "PUT", {
        "msgtype":"m.text", "body":"Bluebell", "format":"org.matrix.custom.html",
        "formatted_body":'<a href="https://matrix.to/#/@bob:chatrix.test">Bluebell</a>',
    })["event_id"]
    mention = until("Bluebell mention", lambda: next((row for row in alice.words()
        if int(row["left"]) >= 440 and row["text"].endswith("Bluebell")), None))
    # OCR can combine the mention avatar with its label. Click the text end.
    alice.xdo("mousemove", "--window", alice.window,
              int(mention["left"]) + int(mention["width"]) - 10,
              int(mention["top"]) + int(mention["height"]) // 2, "click", 1)
    alice.button_bounds("Copy Matrix ID")
    alice.press_button("Close profile")
    room = api(bob, "createRoom", "POST", {
        "name":"Juniper", "room_alias_name":"juniper", "preset":"public_chat",
        "initial_state":[{"type":"m.room.history_visibility","state_key":"","content":{"history_visibility":"world_readable"}}],
    })["room_id"]
    path = "rooms/" + quote(room, safe="") + "/send/m.room.message/"
    api(bob, path+"preview", "PUT", {"msgtype":"m.text", "body":"Brook @bob:chatrix.test"})
    api(bob, dm_path + "thread-alias", "PUT", {
        "msgtype":"m.text", "body":"Grove #juniper:chatrix.test",
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}},
    })
    api(bob, dm_path + "thread-link", "PUT", {
        "msgtype":"m.text", "body":"Lavender", "format":"org.matrix.custom.html",
        "formatted_body":'<a href="matrix:roomid/' + quote(source[1:], safe=":") + '">Lavender</a>',
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}},
    })
    alice.open_room_threads()
    alice.click("Bluebell", left=800)
    # The second reply moves Grove up as the thread settles at its end.
    alice.see("Lavender", left=800)
    grove = alice.see("Grove", left=800)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/thread-alias.png")
    alice.xdo("mousemove", "--window", alice.window, int(grove["left"]) + 85, int(grove["top"]) + 5, "click", 1)
    alice.button_bounds("Close room preview")
    brook = alice.see("Brook", left=440)
    assert alice.text_ink((122, 172, 244), f"126x20+{int(brook['left'])+50}+{int(brook['top'])-2}")
    alice.press_button("Close room preview")
    alice.see("Grove", left=800)
    assert room not in api(alice, "joined_rooms")["joined_rooms"]
    print("PASS: the plain room alias in a thread opened Juniper's public history with a linked user ID. Closing returned to the thread without joining.", flush=True)
    alice.click("Lavender", left=800)
    alice.see("MapleDraft", left=440)
    assert alice.selected() == source
    print("PASS: clicking a matrix.to mention inside a message opened Bob's contact. A matrix: room link in a thread reply returned to the encrypted draft.", flush=True)
    def copied(desktop):
        result = desktop.run("xclip", "-selection", "clipboard", "-o", check=False)
        return result.stdout if result.returncode == 0 and result.stdout.startswith("https://matrix.to/#/") else None

    alice.xdo("mousemove", "--window", alice.window, 555, 30, "click", 1)
    alice.click_room_action("Copy link")
    source_link = until("room info copied the encrypted room link", lambda: copied(alice))
    room_path, _, routing = urlsplit(source_link).fragment.partition("?")
    assert unquote(room_path) == "/" + source and "chatrix.test" in parse_qs(routing)["via"], source_link
    alice.click("Close", left=800)
    alice.see("MapleDraft", left=440)
    event = api(bob, path+"marker", "PUT", {"msgtype":"m.text","body":"Obelisk"})["event_id"]
    reply = api(bob, path+"reply", "PUT", {"msgtype":"m.text","body":"Lodestone", "m.relates_to":{
        "rel_type":"m.thread", "event_id":event, "m.in_reply_to":{"event_id":event}, "is_falling_back":True,
    }})["event_id"]
    for i in range(65):
        api(bob, path+str(i), "PUT", {"msgtype":"m.text","body":"Landmark " + str(i)})
    def room_menu(desktop, name):
        x, y, w, h = until("room row " + name, lambda: json.loads(desktop.accessible_controls("--bounds", name).strip() or "null"))
        desktop.xdo("mousemove", "--window", desktop.window, x + w // 2, y + h // 2, "click", 3)
    room_menu(bob, "Juniper")
    bob.click("Copy", right=438)
    alias_link = until("the room menu copied Juniper's alias", lambda: copied(bob))
    assert unquote(urlsplit(alias_link).fragment) == "/#juniper:chatrix.test", alias_link
    assert bob.selected() == source
    alice.open_settings()
    alice.press_button("Preferences")
    alice.press_button("Use Ctrl+F to search the timeline: off")
    alice.button_bounds("Use Ctrl+F to search the timeline: on")
    alice.press_button("Back to chat")
    visit(alias_link)
    alice.see("Continue", right=438)
    def picker():
        alice.xdo("key", "ctrl+k")
        alice.button_bounds("Close room switcher")
    picker()
    assert "Messages" not in json.loads(alice.accessible_controls())
    alice.xdo("key", "Escape")
    until("focus preview controls", lambda: alice.accessible_controls(
        "--focus-if-present", "Close room preview").strip() == "focused")
    alice.xdo("key", "ctrl+f", "Return")
    alice.see("MapleDraft", left=440)
    assert "Search all rooms" not in json.loads(alice.accessible_controls())
    alice.xdo("key", "ctrl+f")
    alice.button_bounds("Search all rooms")
    picker()
    alice.xdo("type", "Workshop DM")
    alice.button_bounds("Open Workshop DM")
    alice.xdo("key", "Down", "Down", "Down", "Down", "Return")
    until("picked Messages below the DM", lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
    alice.button_bounds("Search all rooms")
    assert alice.selected() == source
    alice.see("Workshop", left=440)
    picker()
    alice.xdo("key", "Up", "Return")
    until("empty picker dismissed", lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
    alice.see("Find", left=440)
    alice.xdo("key", "Escape")
    alice.see("MapleDraft", left=440)
    print("PASS: Ctrl+K hid Messages in the public preview. Down chose Messages below a matching DM. Up from an empty picker cleared the query and kept the workshop draft.", flush=True)
    print("PASS: Ctrl+F ignored the hidden timeline. Enter closed the preview and Ctrl+F immediately opened room search.", flush=True)
    print("PASS: copied a routed room ID from room info and an alias from the room list. The recipient opened the alias and cancelled joining.", flush=True)
    link = alias_link + "/" + quote(event, safe="") + "?via=chatrix.test"
    visit(link)
    alice.button_bounds("Continue and join", 68, 440)
    alice.press_button("Cancel")
    alice.button_bounds("Choose room emoji")
    assert room not in api(alice, "joined_rooms")["joined_rooms"] and alice.selected() == source
    visit(link)
    alice.press_button("Continue and join")
    alice.see("Obelisk", left=440)
    alice.see("Landmark", left=440)
    assert alice.selected() == room
    visit("matrix:roomid/" + quote(source[1:], safe=":") + "?via=chatrix.test")
    alice.see("MapleDraft", left=440)
    assert alice.selected() == source
    alice.xdo("key", "alt+Left")
    alice.see("Obelisk", left=440)
    assert alice.selected() == room
    alice.xdo("key", "alt+Right")
    alice.see("MapleDraft", left=440)
    assert alice.selected() == source
    print("PASS: going back reopened Obelisk after 65 later messages. Going forward returned to the encrypted room draft.", flush=True)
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
    alice.button_bounds("Copy Matrix ID")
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
    edit = api(bob, path+"magnet", "PUT", {
        "msgtype":"m.text", "body":"* Magnet",
        "m.new_content":{"msgtype":"m.text", "body":"Magnet"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":reply},
    })["event_id"]
    alice.see("Magnet", left=440)
    x, y, w, h = alice.edit_marker(440, 1120)
    alice.xdo("mousemove", "--window", alice.window, x + w//2, y + h//2, "click", 1)
    alice.button_bounds("Close message edits")
    alice.see("Original", left=740, right=930)
    assert not any(name.startswith("Remove edit at ") for name in json.loads(alice.accessible_controls("--text")))
    base = "rooms/" + quote(room, safe="")
    api(bob, base + "/redact/" + quote(edit, safe="") + "/remove-magnet", "PUT", {})
    assert api(alice, base + "/event/" + quote(edit, safe=""))["content"] == {}
    restored = api(alice, base + "/event/" + quote(reply, safe=""))["content"]
    assert restored["body"] == "Lodestone" and restored["m.relates_to"]["event_id"] == event
    until("thread edit history closed", lambda: "Close message edits" not in json.loads(alice.accessible_controls()))
    alice.see("Lodestone", left=440)
    alice.button_bounds("Return to live")
    assert not any("Magnet" in s or s.startswith("Edited at ") or s == "Click to view edits"
                   for s in json.loads(alice.accessible_controls("--text")))
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/restored-thread-link.png")
    print("PASS: Alice could inspect Magnet without Remove. Bob's redaction restored Lodestone at the linked thread reply.", flush=True)
    alice.send("Compass")
    alice.see("Compass", left=440)
    history = "rooms/" + quote(room, safe="") + "/messages?dir=b&limit=4"
    def sent():
        return next((e["content"] for e in api(bob, history)["chunk"] if e["content"].get("body") == "Compass"), None)
    assert "m.relates_to" not in until("the room composer sent outside the old thread", sent)
    alice.see("Landmark", left=440)
    print("PASS: sending from the room composer at a historical thread reply returned to live messages and sent to the room.", flush=True)
    garden = api(bob, "createRoom", "POST", {"name": "Foxglove", "preset": "private_chat"})["room_id"]
    person = "@alice:chatrix.test"
    garden_path = "rooms/" + quote(garden, safe="")
    bob.type_message("Iris")
    room_menu(bob, "Foxglove")
    bob.click("Invite", left=70, right=438)
    bob.click("Name", left=70, right=438)
    bob.xdo("type", "alice")
    bob.xdo("key", "Return")
    bob.click(person, left=70, right=438)
    bob.click("Send", left=70, right=438)
    bob.see("sent", left=70, right=438)
    state = garden_path + "/state/m.room.member/" + quote(person, safe="")
    assert api(bob, state)["membership"] == "invite" and bob.selected() == source
    bob.click("Close", left=70, right=438)
    bob.see("Iris", left=440)
    api(alice, garden_path + "/leave", "POST", {})
    bob.click("Foxglove", left=70, right=438)
    bob.press_button("Room info")
    bob.click("Invite", left=800)
    bob.click("Name", left=800)
    bob.xdo("type", person)
    bob.click("Send", left=800)
    bob.see("sent", left=800)
    assert api(bob, state)["membership"] == "invite"
    print("PASS: invited a directory result to another room without disturbing the draft and resent the declined invitation by Matrix ID from Room info.", flush=True)
    before = set(api(alice, "joined_rooms")["joined_rooms"])
    def message_charlie():
        subprocess.run(["gio", "open", "matrix:u/charlie:chatrix.test"], check=True, env=env)
        alice.click_room_action("Send message to charlie")
    message_charlie()
    dm = until("new DM opened", lambda: (r := alice.selected()) and r not in before and r)
    dm_state = "rooms/" + quote(dm, safe="") + "/state/m.room.member/" + quote("@charlie:chatrix.test", safe="")
    invite = api(alice, dm_state)
    assert invite["membership"] == "invite" and invite["is_direct"], invite
    subprocess.run(["gio", "open", "matrix:roomid/" + quote(source[1:], safe=":")], check=True, env=env)
    alice.see("MapleDraft", left=440)
    message_charlie()
    until("same DM reopened", lambda: alice.selected() == dm)
    assert set(api(alice, "joined_rooms")["joined_rooms"]) == before | {dm}
    print("PASS: opening a new contact created one DM and invited Charlie directly. Opening Charlie again selected the same room and kept the workshop draft.", flush=True)

    alice.send("/query @bob:chatrix.test ")
    alice.see("Welcome", left=440)
    bob_dm = alice.selected()
    assert bob_dm in before and bob_dm != source
    alice.type_message("PearDraft")
    visit("matrix:roomid/" + quote(dm[1:], safe=":"))
    until("back in Charlie's chat", lambda: alice.selected() == dm)
    alice.send("/msg @bob:chatrix.test **Mango**")
    alice.see("PearDraft", left=440)
    messages = "rooms/" + quote(bob_dm, safe="") + "/messages?dir=b&limit=5"
    def mango():
        return next((e["content"] for e in api(bob, messages)["chunk"] if e["content"].get("body") == "**Mango**"), None)
    assert "formatted_body" not in until("plain text delivered to Bob's DM", mango)
    assert set(api(alice, "joined_rooms")["joined_rooms"]) == before | {dm}
    visit("matrix:roomid/" + quote(dm[1:], safe=":"))
    until("originating composer restored", lambda: alice.selected() == dm)
    until("Charlie's composer no longer contains /msg", lambda: all("Mango" not in row["text"]
          for row in alice.words(region=(440, 800)) if int(row["top"]) > 600))
    print("PASS: /query opened the existing DM. /msg sent literal text to that DM and retained its separate unsent draft. Neither command created another room.", flush=True)

    clover = api(bob, "createRoom", "POST", {
        "name":"Clover", "room_alias_name":"clover", "preset":"public_chat",
    })["room_id"]
    alice.send("/view #clover")
    # The directory summary moves Cancel down once the homeserver replies.
    alice.button_bounds("Continue and join", 68, 440)
    alice.press_button("Cancel")
    alice.button_bounds("Choose room emoji")
    assert alice.selected() == dm and clover not in api(alice, "joined_rooms")["joined_rooms"]
    alice.send("/j " + clover + " chatrix.test")
    until("joined Clover by routed ID", lambda: alice.selected() == clover)
    assert clover in api(alice, "joined_rooms")["joined_rooms"]
    alice.send("/goto " + link)
    alice.see("Obelisk", left=440)
    assert alice.selected() == room
    alice.send("/join #clover")
    until("returned to Clover by short alias", lambda: alice.selected() == clover)
    alice.send("/goto " + source)
    alice.see("MapleDraft", left=440)
    assert alice.selected() == source
    print("PASS: /view previewed a short alias without joining. /j joined by routed ID. /goto opened the historical event and restored the encrypted room's own draft.", flush=True)

    visit("matrix:roomid/" + quote(clover[1:], safe=":"))
    until("ready to leave Clover", lambda: alice.selected() == clover)
    alice.send("/part")
    alice.see("Clover?")
    alice.click("Cancel")
    assert alice.selected() == clover and clover in api(alice, "joined_rooms")["joined_rooms"]
    visit("matrix:roomid/" + quote(dm[1:], safe=":"))
    until("back in Charlie's chat", lambda: alice.selected() == dm)
    alice.send("/part #missing")
    alice.see("advertises", left=440)
    assert clover in api(alice, "joined_rooms")["joined_rooms"]
    alice.type_message("")
    alice.xdo("key", "ctrl+a", "BackSpace")
    alice.send("/part #clover")
    alice.see("Clover?")
    alice.click("Confirm")
    until("left only Clover", lambda: clover not in api(alice, "joined_rooms")["joined_rooms"])
    assert alice.selected() == dm and dm in api(alice, "joined_rooms")["joined_rooms"]
    visit("matrix:roomid/" + quote(source[1:], safe=":"))
    alice.see("MapleDraft", left=440)
    print("PASS: cancelled leaving the current room, rejected an unknown alias, then confirmed /part #clover from a DM. Only Clover was left.", flush=True)
    alice.all_rooms()
    for action in ("Cancel", "Confirm leave"):
        room_menu(alice, "Juniper")
        alice.press_button("Leave Juniper")
        alice.see("Juniper?")
        assert room in api(alice, "joined_rooms")["joined_rooms"]
        alice.press_button(action)
        alice.see("MapleDraft", left=440)
        assert alice.selected() == source
    until("Juniper no longer joined", lambda: room not in api(alice, "joined_rooms")["joined_rooms"])
    print("PASS: Juniper's room menu opened the leave confirmation from the encrypted workshop. Cancel kept membership; Confirm left Juniper and kept the workshop draft.", flush=True)
    alice.xdo("key", "ctrl+alt+h")
    alice.see("Welcome", left=440)
    picker()
    assert "Messages" not in json.loads(alice.accessible_controls())
    print("PASS: Home offered room switching without a Messages action.", flush=True)
    alias = "#juniper:chatrix.test"
    alice.xdo("type", alias)
    alice.button_bounds("Join " + alias)
    for malformed in (" trailing", "#notes @alice:chatrix.test"):
        alice.xdo("type", malformed)
        until("malformed alias removed Join", lambda: not any(
            label.startswith("Join #") for label in json.loads(alice.accessible_controls())))
        alice.xdo("key", "ctrl+a")
    alice.xdo("type", alias)
    alice.button_bounds("Join " + alias)
    alice.press_button("People")
    alice.button_bounds("Join " + alias)
    alice.press_button("Public rooms")
    alice.button_bounds("Join " + alias)
    alice.xdo("key", "Escape")
    alice.button_bounds("Join " + alias)
    assert room not in api(alice, "joined_rooms")["joined_rooms"]
    alice.xdo("key", "Return")
    until("joined Juniper from Home", lambda: alice.selected() == room and "Close room switcher" not in json.loads(alice.accessible_controls()))
    assert room in api(alice, "joined_rooms")["joined_rooms"]
    alice.button_bounds("Choose room emoji")
    alice.xdo("type", "AliasDraft")
    alice.see("AliasDraft", left=440)
    decoy = alias + ".uk"
    api(alice, "createRoom", "POST", {"name":decoy, "preset":"private_chat"})
    picker()
    alice.xdo("type", alias)
    alice.button_bounds("Open " + decoy)
    alice.button_bounds("Open Juniper")
    assert "Join " + alias not in json.loads(alice.accessible_controls())
    alice.xdo("key", "Return")
    until("opened exact alias", lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
    assert alice.selected() == room
    alice.see("AliasDraft", left=440)
    print("PASS: Ctrl+K offered Join only for the complete unjoined alias. Changing filters kept membership unchanged. Enter joined Juniper and focused the composer. Searching again opened the existing room and kept AliasDraft.", flush=True)

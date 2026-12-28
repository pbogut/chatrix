"""Compare intentional room mentions and the recipient's actual push events."""
import json
import os
import shutil
import time
from urllib.parse import quote

from devtools_journey import matrix
from session_record_journey import account_data


def element(page, shot):
    from playwright.sync_api import expect

    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.evaluate("button => button.click()"))
    room = page.locator(".mx_RoomView_body")
    composer = room.locator(".mx_MessageComposer [contenteditable=true]").first
    suggestion = page.get_by_text("Notify the whole room", exact=True)
    page.get_by_role("button", name="Open room settings").click()
    page.get_by_role("tab", name="Roles & Permissions").click()
    level = page.get_by_role("combobox", name="Notify everyone", exact=True)
    expect(level).to_have_value("50")
    level.scroll_into_view_if_needed()
    shot("notify-everyone")
    page.get_by_role("button", name="Close dialog", exact=True).click()

    def type_text(text):
        composer.click()
        page.keyboard.type(text)

    def send():
        page.keyboard.press("Enter")
        expect(composer).to_have_text("")

    type_text("TypedElm @room")
    expect(suggestion).to_be_visible()
    page.keyboard.press("Escape")
    send()
    for text in ("ElmCode `@room`", "> ElmQuote @room ", "ElmId @room:chatrix.test"):
        type_text(text)
        send()
    type_text("/confetti ElmParty @ro")
    expect(suggestion).to_be_visible()
    page.keyboard.press("Tab")
    expect(composer).to_contain_text("@room")
    send()
    for width, prefix in [(1120, "@ro"), (640, "@every")]:
        page.set_viewport_size({"width":width, "height":740})
        type_text(f"MainElm{width} {prefix}")
        expect(suggestion).to_be_visible()
        shot(f"room-mention-{width}")
        if width == 1120:
            page.keyboard.press("Enter")
        else:
            suggestion.click()
        expect(composer).to_contain_text("@room")
        expect(suggestion).to_be_hidden()
        send()
    page.set_viewport_size({"width":1120, "height":740})
    for prefix in ("@ch", "@h"):
        type_text(prefix)
        expect(suggestion).to_be_visible()
        page.keyboard.press("Escape")
        page.keyboard.press("Control+a")
        page.keyboard.press("Backspace")
    for word, suffix in (("MainElm640", "revised"), ("TypedElm", "PlainEdit")):
        original = room.locator(".mx_EventTile").filter(has_text=word)
        original.hover()
        original.get_by_role("button", name="Edit", exact=True).click()
        edit = page.get_by_role("textbox", name="Edit message")
        edit.press("End")
        page.keyboard.type(" " + suffix)
        edit.press("Enter")
        original.locator("[data-textual-body-edited-marker]").wait_for()
    tile = room.locator(".mx_EventTile").filter(has_text="TypedElm")
    tile.locator(".mx_EventTile_line").hover()
    tile.get_by_role("button", name="Reply in thread", exact=True).click()
    composer = page.locator(".mx_ThreadView .mx_MessageComposer [contenteditable=true]").first
    for width, prefix in [(1120, "@channel"), (640, "@here")]:
        page.set_viewport_size({"width":width, "height":740})
        type_text(f"ThreadElm{width} {prefix}")
        expect(suggestion).to_be_visible()
        shot(f"thread-mention-{width}")
        if width == 1120:
            page.keyboard.press("Tab")
        else:
            suggestion.click()
        expect(composer).to_contain_text("@room")
        send()
        expect(page.locator(".mx_ThreadView .mx_EventTile").filter(has_text=f"ThreadElm{width}")).to_be_visible()


def run(alice, bob, server, until, open_element):
    try:
        exercise(alice, bob, server, until, open_element)
    except Exception:
        for app in (alice, bob):
            if app.app.poll() is None:
                print(app.name, app.accessible_controls("--text"), flush=True)
                capture(app, app.name + "-failure")
        raise


def capture(app, name):
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-{name}.png")


def exercise(alice, bob, server, until, open_element):
    owner = alice.session()["session"]
    workshop = alice.selected()
    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    dm = alice.selected()
    prefix = "rooms/" + quote(dm, safe="") + "/"
    peer = open_element("--room-mentions", CHATRIX_TEST_ROOM=dm)
    bob.login()
    bob.click("DM", left=70, right=438)
    bob.see("Welcome", left=440)
    assert peer.wait(timeout=100) == 0

    def history():
        return matrix(server, owner, prefix + "messages?dir=b&limit=60")["chunk"]

    def event(word, mentions, edit=False):
        found = until(word, lambda: next((e for e in history() if word in e["content"].get("body", "")
                     and ("m.new_content" in e["content"]) == edit), None))
        assert found["content"].get("m.mentions") == mentions, (word, found["content"])
        return found

    everyone = {"room":True}
    for word in ("TypedElm", "ElmCode", "ElmQuote", "ElmId"):
        event(word, {})
    party = event("ElmParty", everyone)["content"]
    assert party["msgtype"] == "nic.custom.confetti" and party["body"].strip() == "ElmParty @room", party
    for width in (1120, 640):
        main = event(f"MainElm{width}", everyone)
        assert "m.relates_to" not in main["content"]
        relation = event(f"ThreadElm{width}", everyone)["content"]["m.relates_to"]
        assert relation["rel_type"] == "m.thread" and relation["event_id"] == event("TypedElm", {})["event_id"]
    assert event("revised", {}, True)["content"]["m.new_content"]["m.mentions"] == everyone
    assert event("PlainEdit", everyone, True)["content"]["m.new_content"]["m.mentions"] == everyone
    print("PASS: Element sent empty mentions for Escape, code, quote and a Matrix ID. Enter, Tab and click selected @room in the room and thread. Editing retained it only in m.new_content.", flush=True)

    def buttons(app):
        return json.loads(app.accessible_controls())

    power = prefix + "state/m.room.power_levels"
    initial = matrix(server, owner, power)
    initial["notifications"] = {"room":50, "com.example.other":27}
    initial["com.example.keep"] = {"test":True}
    matrix(server, owner, power, initial)

    def roles():
        if "Open room settings" not in buttons(alice):
            alice.press_button("Room info")
        alice.press_button("Open room settings")
        alice.press_button("Roles & Permissions")
        alice.press_button("Permission levels")
        alice.button_bounds("Member roles")
        alice.click("Find", 26)
        alice.xdo("type", "Notify")

    def change_permission(label, role, level):
        alice.press_button("Notify everyone · " + label)
        alice.press_button(role)
        alice.press_button("Confirm change")
        expected = {**initial, "notifications":{**initial["notifications"], "room":level}}
        until("only notifications.room changed", lambda: matrix(server, owner, power) == expected)

    def restart(app):
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.button_bounds("Send message")

    def set_sender(level, path=power):
        state = matrix(server, owner, path)
        state.setdefault("users", {})["@bob:chatrix.test"] = level
        matrix(server, owner, path, state)

    label = "@room: Notify the whole room"
    roles()
    alice.button_bounds("Notify everyone · Moderator 50")
    capture(alice, "notify-everyone")
    bob.type_message("@roo")
    time.sleep(.5)
    assert label not in buttons(bob)
    change_permission("Moderator 50", "Member", 0)
    bob.button_bounds(label)
    restart(alice)
    roles()
    change_permission("Member 0", "Moderator", 50)
    until("lost permission while picker open", lambda: label not in buttons(bob))
    bob.xdo("key", "ctrl+a", "BackSpace")
    restart(alice)
    roles()
    alice.button_bounds("Notify everyone · Moderator 50")
    alice.press_button("Back to chat")
    print("PASS: Notify everyone alone changed 50 to 0 and back across restarts. Bob's open picker followed both changes.", flush=True)

    # Disable generic message rules so a successful check needs a mention.
    push = "pushrules/global/"
    for rule in ("room_one_to_one", "message", "encrypted_room_one_to_one", "encrypted"):
        matrix(server, owner, push + "underride/.m.rule." + rule + "/actions", {"actions":[]})

    def feed():
        return {n["event"]["event_id"]:n["actions"] for n in matrix(server, owner, "notifications?limit=80")["notifications"]}

    quiet = set()

    def received(sent):
        actions = until("room alert in account feed", lambda: feed().get(sent["event_id"]), 10)
        assert "notify" in actions and quiet.isdisjoint(feed()), (quiet, feed())

    def choose(key="Return"):
        x, y, w, h = bob.button_bounds(label)
        if key == "click":
            bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 1)
        else:
            bob.xdo("key", key)
        until("room mention selected", lambda: label not in buttons(bob), 5)

    set_sender(49)
    bob.send("Below @room")
    quiet.add(event("Below", {})["event_id"])
    # Isolate the homeserver's own power check, even for a noncompliant sender.
    forced = matrix(server, bob.session()["session"], prefix + "send/m.room.message/forced",
                    {"msgtype":"m.text", "body":"Forced @room", "m.mentions":everyone})
    quiet.add(forced["event_id"])
    set_sender(50)
    bob.type_message("Literal @room")
    bob.button_bounds(label)
    bob.xdo("key", "Escape", "Return")
    quiet.add(event("Literal", {})["event_id"])
    for word, text in [("CodeSample", "CodeSample `@room`"), ("Quotation", "> Quotation @room"), ("LocalId", "LocalId @room:chatrix.test")]:
        bob.type_message(text)
        time.sleep(.4)
        assert label not in buttons(bob)
        bob.press_button("Send message")
        quiet.add(event(word, {})["event_id"])
    for width, level, term, key in [(1120, 50, "@ro", "Return"), (640, 51, "@every", "click")]:
        set_sender(level)
        bob.xdo("windowsize", "--sync", bob.window, width, 740)
        word = f"Threshold{level}"
        bob.type_message(f"{word} {term}")
        bob.button_bounds(label)
        capture(bob, f"room-mention-{width}")
        choose(key)
        bob.xdo("type", "Bloom")
        bob.xdo("key", "Return")
        sent = event(word, everyone)
        assert sent["content"]["body"] == f"{word} @room Bloom", sent
        received(sent)
    bob.xdo("windowsize", "--sync", bob.window, 1120, 740)
    print("PASS: Synapse and the recipient feed excluded 49, including a forced room flag, typed text, code, quote and Matrix ID. At 50 and 51 the keyboard and pointer selections both delivered.", flush=True)

    set_sender(50)
    bob.type_message("PowerLoss @here")
    choose("Tab")
    bob.xdo("type", "@chan")
    bob.button_bounds(label)
    set_sender(49)
    until("sender demotion hid completion", lambda: label not in buttons(bob))
    bob.press_button("Send message")
    assert event("PowerLoss", {})["content"]["body"] == "PowerLoss @room @chan"
    quiet.add(event("PowerLoss", {})["event_id"])
    set_sender(50)
    bob.type_message("Mixed @ali")
    member = "Mention alice @alice:chatrix.test"
    bob.button_bounds(member)
    bob.xdo("key", "Return")
    until("Alice mention inserted", lambda: member not in buttons(bob))
    bob.xdo("type", "@chan")
    choose()
    bob.press_button("Send message")
    received(event("Mixed", {"room":True, "user_ids":[owner["user_id"]]}))
    print("PASS: demotion after selecting @here kept the text without a room flag. A subsequent @channel completion and Alice's user link reached the same event.", flush=True)

    # Check the receiver's account rule independently of the sender's power.
    rule = push + "override/.m.rule.is_room_mention/enabled"
    for enabled in (False, True):
        matrix(server, owner, rule, {"enabled":enabled})
        word = "EnabledBell" if enabled else "DisabledBell"
        bob.type_message(word + " @room")
        choose()
        bob.xdo("key", "Return")
        sent = event(word, everyone)
        if enabled:
            received(sent)
        else:
            quiet.add(sent["event_id"])
    print("PASS: the same sender and room flag reached the account feed only when Alice enabled room mentions.", flush=True)

    for word, select, demote, expected in [
        ("LiteralParty", False, False, {}),
        ("DemotedParty", True, True, {}),
        ("Congratulations", True, False, everyone),
    ]:
        bob.type_message("/confetti " + word + " @room")
        if select:
            choose("Tab")
            bob.xdo("key", "BackSpace")  # drop the completion's trailing space
        else:
            bob.button_bounds(label)
            bob.xdo("key", "Escape")
        if demote:
            set_sender(49)
        bob.press_button("Send message")
        party = event(word, expected)
        assert party["content"]["msgtype"] == "nic.custom.confetti", party
        assert party["content"]["body"] == word + " @room", party
        if expected:
            received(party)
        else:
            quiet.add(party["event_id"])
        if demote:
            set_sender(50)
    print("PASS: Element and Chatrix attached room mentions to selected /confetti arguments. Only Congratulations reached Alice, excluding the literal and the demoted sender.", flush=True)

    def edit_last(text, first=False, thread=False):
        bob.type_message("", left=800 if thread else 440)
        bob.xdo("key", "ctrl+Home", "Up")
        bob.button_bounds("Confirm Edit")
        bob.xdo("key", "ctrl+End", "type", " " + text)
        if first:
            bob.xdo("type", " @room")
            choose()
        bob.press_button("Confirm Edit")
        until("edit closed", lambda: "Confirm Edit" not in buttons(bob))

    bob.type_message("LiteralSeed @room")
    bob.button_bounds(label)
    bob.xdo("key", "Escape", "Return")
    quiet.add(event("LiteralSeed", {})["event_id"])
    bob.see("LiteralSeed", left=440)
    edit_last("LiteralEdit")
    plain_edit = event("LiteralEdit", {}, True)
    assert plain_edit["content"]["m.new_content"]["m.mentions"] == {}
    quiet.add(plain_edit["event_id"])
    print("PASS: Element converted the literal to a mention on edit. Chatrix kept the literal unselected and silent.", flush=True)

    bob.send("EditSeed")
    root = event("EditSeed", {})["event_id"]
    bob.see("EditSeed", left=440)
    edit_last("NewAlert", True)
    added = event("NewAlert", everyone, True)
    assert added["content"]["m.new_content"]["m.mentions"] == everyone
    received(added)
    bob.see("NewAlert", left=440)
    edit_last("StillThere")
    retained = event("StillThere", {}, True)
    assert retained["content"]["m.new_content"]["m.mentions"] == everyone
    assert retained["content"]["m.relates_to"]["event_id"] == root
    quiet.add(retained["event_id"])
    print("PASS: adding @room to an edit populated both mention objects. A later edit retained it only inside m.new_content.", flush=True)

    bob.type_message("DoubleBell @room and @channel")
    choose()
    bob.xdo("key", "Return")
    received(event("DoubleBell", everyone))
    bob.see("DoubleBell", left=440)
    edit_last("Ambiguous")
    ambiguous = event("Ambiguous", {}, True)
    replacement = ambiguous["content"]["m.new_content"]
    assert replacement["body"].count("@room") == 2 and replacement["m.mentions"] == {}
    quiet.add(ambiguous["event_id"])

    bob.type_message("PlainDraft @room")
    bob.button_bounds(label)
    bob.xdo("key", "Escape")
    restart(bob)
    bob.see("PlainDraft", left=440)
    bob.press_button("Send message")
    plain_draft = event("PlainDraft", {})
    assert plain_draft["content"]["body"] == "PlainDraft @room"
    quiet.add(plain_draft["event_id"])
    print("PASS: the ambiguous edit kept both words plain. A dismissed suggestion stayed literal through restart.", flush=True)

    def open_thread(word):
        row = bob.see(word, left=440)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        bob.press_button("Reply in thread")
        bob.button_bounds("Send", 800, 1120)

    bob.send("CedarRoot")
    root = event("CedarRoot", {})["event_id"]
    bob.type_message("RoomDraft @ch")
    bob.button_bounds(label)
    bob.button_bounds(member)
    bob.xdo("key", "Up")
    choose("Tab")
    open_thread("CedarRoot")
    bob.type_message("ThreadDraft @channel", left=800)
    bob.button_bounds(label)
    capture(bob, "thread-mention-1120")
    bob.xdo("windowsize", "--sync", bob.window, 640, 740)
    bob.button_bounds(label, 0, 640)
    capture(bob, "thread-mention-640")
    choose("click")
    bob.xdo("windowsize", "--sync", bob.window, 1120, 740)
    bob.button_bounds("Send", 800, 1120)
    bob.press_button("Close")
    until("thread panel closed", lambda: "Thread options" not in buttons(bob))
    bob.xdo("key", "ctrl+period")
    bob.button_bounds("Send", 800, 1120)
    bob.see("ThreadDraft", left=800)
    restart(bob)
    bob.see("ThreadDraft", left=800)
    bob.see("RoomDraft", left=440, right=800)
    # Resume sync before submitting the restored draft. The SDK pauses the
    # send queue while the desktop catches up with changes made offline.
    bob.type_message("", left=800)
    bob.xdo("key", "ctrl+End", "type", "@roo")
    bob.button_bounds(label)
    set_sender(49)
    until("thread picker hidden after restart", lambda: label not in buttons(bob))
    set_sender(50)
    bob.button_bounds(label)
    bob.xdo("key", "Escape", "BackSpace", "BackSpace", "BackSpace", "BackSpace")
    bob.press_button("Send")
    reply = event("ThreadDraft", everyone)
    assert reply["content"]["body"].strip() == "ThreadDraft @room", reply["content"]
    relation = reply["content"]["m.relates_to"]
    assert relation["rel_type"] == "m.thread" and relation["event_id"] == root, relation
    received(reply)
    bob.see("ThreadDraft", left=800)
    edit_last("ThreadEdit", thread=True)
    assert event("ThreadEdit", {}, True)["content"]["m.new_content"]["m.mentions"] == everyone
    bob.press_button("Send message")
    restored = event("RoomDraft", everyone)
    assert restored["content"]["body"].strip() == "RoomDraft @room"
    received(restored)
    print("PASS: both selected tokens survived reopening and restart. ThreadDraft delivered under CedarRoot and ThreadEdit kept the canonical room flag.", flush=True)

    # A separate mod updates the running composers through the public draft API.
    # Read the positions back in the labels before touching either editor.
    header = bob.config / "mods/draft-controls"
    header.mkdir()
    (header / "main.js").write_text("""
        import { View } from "gpui-kit";
        import { Button, h_flex } from "gpui-base";
        import { composerDraft, draftRoomMentions, selectedRoom, setComposerDraft, threadConversation } from "chatrix";
        import { messageEditDraft, setMessageEditDraft, presentation } from "chatrix";
        export default class Controls extends View {
          render(cx) {
            const thread = threadConversation();
            const row = h_flex();
            function controls(name, text, root) {
              const edit = messageEditDraft(root);
              if (edit) text = edit.text;
              const label = (edit ? "Edit " : "") + name + " " + JSON.stringify(edit?.roomMentions ?? draftRoomMentions(root))
                + (edit && text.endsWith("!") ? "!" : "");
              const set = positions => edit ? setMessageEditDraft(selectedRoom(), edit.eventId, text, root, positions)
                                            : setComposerDraft(selectedRoom(), text, root, positions);
              row.child(Button.new(name).accessibility_label(label).on_click(() => set([])).child(label));
              // Move without taking keyboard focus from the edit or its picker.
              if (edit && (text.endsWith(" tail") || text.endsWith(" @here")) && edit.roomMentions[0] === text.indexOf("@room")) {
                cx.timer.after(0, () => {
                  const live = messageEditDraft(root);
                  if (live?.eventId === edit.eventId && live.text === text && live.roomMentions[0] === edit.roomMentions[0])
                    set([text.lastIndexOf("@room")]);
                });
              } else if (!edit && text.indexOf("@room") !== text.lastIndexOf("@room")) {
                row.child(Button.new(name + "-move").accessibility_label("Move " + name)
                  .on_click(() => set([text.lastIndexOf("@room")])).child("Move"));
              }
            }
            controls("Room", composerDraft() ?? "", null);
            if (thread) controls("Thread", thread.draft, thread.root);
            if (presentation().ctrlEnterToSend) row.child(Button.new("ctrl").accessibility_label("Ctrl send").child("Ctrl"));
            return row;
          }
        }
    """)
    layout = bob.config / "layout.json"
    shipped = layout.read_text()
    controls = shipped.replace('"mod":"header"', '"mod":"draft-controls"')
    layout.write_text(controls)
    bob.button_bounds("Thread []")
    for word, left in [("SilentRoom", 440), ("SilentThread", 800)]:
        bob.type_message(word + " @here", left=left)
        choose("Tab")
    bob.press_button("Room [11]")
    bob.button_bounds("Room []")
    bob.press_button("Thread [13]")
    bob.button_bounds("Thread []")
    bob.press_button("Send")
    bob.press_button("Send message")
    for word in ("SilentRoom", "SilentThread"):
        sent = event(word, {})
        assert sent["content"]["body"] == word + " @room "
        assert sent["content"].get("m.relates_to", {}).get("event_id") == (root if word == "SilentThread" else None)
        quiet.add(sent["event_id"])
    print("PASS: replacing the two live drafts with identical text and [] sent two literals, each in its own conversation.", flush=True)

    for name, left in [("Room", 440), ("Thread", 800)]:
        bob.type_message("Move" + name + " @here", left=left)
        choose("Tab")
        bob.xdo("type", "@room tail")
        bob.press_button("Move " + name)
        # A subsequent keystroke must write back the new pill, not the old one.
        bob.type_message("", left=left)
        bob.xdo("key", "ctrl+End", "type", "!")
        bob.button_bounds(f"{name} [{len(name) + 11}]")
    bob.press_button("Room [15]")
    bob.button_bounds("Room []")
    for mod, field, target in [("composer", "input", "null"), ("members", "reply", "this.replyRoot")]:
        personal = bob.config / "mods" / ("live-" + mod)
        shutil.copytree(bob.config / "shipped/mods" / mod, personal)
        # A label from each new instance reports the native pills independently
        # of the header's saved positions. Old timeline text cannot match it.
        shared = personal / "share.js"
        shared.write_text('import { roomTokens } from "./mentions.js";\n' + shared.read_text().replace(
            'const sendButton =', 'composerMenu.pills = JSON.stringify(roomTokens(input));\n  const sendButton ='
        ).replace('t(thread ? "More thread reply options" : "More message options")',
                  '(thread ? "Live thread " : "Live room ") + this.pills'))
        # Clear an existing pill in the very same Enter handler, before the
        # composer gets a render or a deferred callback can run.
        main = personal / "main.js"
        submit = f'this.{field}.on("submit", (event, cx) => {{'
        original = main.read_text()
        assert original.count(submit) == 1
        main.write_text('import { setComposerDraft as replaceDraft } from "chatrix";\n' + original.replace(submit, submit + f"""
          const current = this.{field}.value();
          if (current.startsWith("LateRestore")) {{
            // Hold the first callback until after an identical-text clear.
            // Run it even if cancelled, as if it were already dispatched.
            let resume;
            const timer = {{after: (_, fn) => {{ resume = fn; return {{cancel() {{}}}}; }}}};
            this.mentions.restore(current, [current.indexOf("@room")], {{timer}}, 0);
            replaceDraft(selectedRoom(), current, {target}, []);
            this.mentions.restore(current, []);
            resume();
            const caret = this.{field}.selected_range();
            if (caret.start !== current.length || caret.end !== current.length) {{
              throw new Error("Old restore displaced the new draft caret");
            }}
          }} else if (current.startsWith("BeforeSend") || current.endsWith(" @here")) {{
            replaceDraft(selectedRoom(), current, {target}, []);
          }}
        """))
        controls = controls.replace(f'"mod":"{mod}"', f'"mod":"live-{mod}"')
    # Inspect the actual edit tokens on Confirm independently of the header.
    # Race a draft replacement against the change and Enter callbacks too.
    for mod, name, field, target, label_arg in [
        ("timeline", "Room", "editInput", "null", "title"),
        ("members", "Thread", "editReply", "this.replyRoot", "text"),
    ]:
        personal = bob.config / "mods" / ("live-" + mod)
        if mod == "timeline":
            shutil.copytree(bob.config / "shipped/mods" / mod, personal)
            controls = controls.replace('"mod":"timeline"', '"mod":"live-timeline"')
        main = personal / "main.js"
        source = main.read_text()
        marker = f'.accessibility_label({label_arg}).cursor_pointer()'
        assert marker in source
        source = source.replace(marker, f'''.accessibility_label({label_arg} === "Confirm Edit"
            ? "Confirm {name} " + JSON.stringify(roomTokens(this.{field})) : {label_arg}).cursor_pointer()''', 1)
        for action, condition in [
            ("change", 'value.startsWith("Change") && value.endsWith("!")'),
            ("submit", '(event.secondary && value.startsWith("Submit")) || value.endsWith(" @here") || value.endsWith(" @ali") || (!event.secondary && value.endsWith(" @room"))'),
        ]:
            marker = f'this.{field}.on("{action}", '
            assert source.count(marker) == 1
            start = source.index("=> {", source.index(marker)) + 4
            source = source[:start] + f"""
              const value = this.{field}.value();
              if ({condition}) {{
                const saved = messageEditDraft({target});
                const move = value.endsWith(" @ali") || value.endsWith(" @room");
                const positions = move ? [saved.text.lastIndexOf("@room")] : [];
                setMessageEditDraft(selectedRoom(), saved.eventId, saved.text, {target}, positions);
              }}
            """ + source[start:]
        main.write_text(source)
    layout.write_text(controls)
    bob.button_bounds("Live thread [17]")
    bob.button_bounds("Live room []")
    bob.press_button("Thread [17]")
    bob.button_bounds("Live thread []")
    bob.type_message("", left=440)
    bob.xdo("key", "ctrl+End", "type", " @here")
    choose("Tab")
    bob.press_button("Send")
    moved = event("MoveThread", {})
    assert moved["content"]["body"] == "MoveThread @room @room tail!", moved
    quiet.add(moved["event_id"])
    bob.press_button("Send message")
    moved = event("MoveRoom", everyone)
    assert moved["content"]["body"] == "MoveRoom @room @room tail! @room ", moved
    received(moved)
    print("PASS: both pills moved to the second word without changing text. After composer reloads, a new selection notified Alice and the cleared thread stayed quiet.", flush=True)

    for name, left in [("Room", 440), ("Thread", 800)]:
        for scenario in ("BeforeSend", "LateRestore"):
            word = scenario + name
            bob.type_message(word + " @ro", left=left)
            choose("Tab")
            bob.button_bounds(f"Live {name.lower()} [{len(word) + 1}]")
            bob.xdo("key", "Return")
            quiet.add(event(word, {})["event_id"])
        word = "BeforePick" + name
        bob.type_message(word + " @ro", left=left)
        choose("Tab")
        bob.xdo("type", "@here")
        choose()
        bob.button_bounds(f"{name} [{len(word) + 7}]")
        bob.xdo("key", "Return")
        received(event(word, everyone))
    print("PASS: both composers stayed quiet after a clear inside Enter and after a delayed restore callback. Clearing before completion kept just the new selection.", flush=True)

    seeds = {}
    for name, left, seed in [("Room", 440, "Birch"), ("Thread", 800, "Maple")]:
        bob.type_message(seed, left=left)
        bob.xdo("key", "Return")
        original = event(seed, {})
        assert original["content"].get("m.relates_to", {}).get("event_id") == (root if left == 800 else None)
        seeds[name] = original["event_id"]
        quiet.add(original["event_id"])
        bob.see(seed, left=left)
        bob.type_message("Keep" + name, left=left)

    def open_edit(name, word):
        bob.type_message("", left=800 if name == "Thread" else 440)
        bob.xdo("key", "ctrl+Home", "Up")
        bob.button_bounds(f"Confirm {name} []")
        bob.xdo("key", "ctrl+a", "type", word + " @ro")
        choose("Tab")
        bob.button_bounds(f"Edit {name} [{len(word) + 1}]")
        bob.button_bounds(f"Confirm {name} [{len(word) + 1}]")

    def replacement(name, body, mentions, canonical=None):
        sent = event(body.split()[0], mentions, True)
        content = sent["content"]
        assert content["m.relates_to"] == {"rel_type":"m.replace", "event_id":seeds[name]}, content
        assert content["m.new_content"]["body"] == body, content
        assert content["m.new_content"]["m.mentions"] == (mentions if canonical is None else canonical), content
        if mentions:
            received(sent)
        else:
            quiet.add(sent["event_id"])
        until(name + " edit closed", lambda: not any(b.startswith("Confirm " + name + " [") for b in buttons(bob)))

    for name in seeds:
        word = "Clear" + name
        open_edit(name, word)
        bob.xdo("type", "@room tail")
        bob.button_bounds(f"Edit {name} [{len(word) + 7}]")
        bob.button_bounds(f"Confirm {name} [{len(word) + 7}]")
        bob.xdo("type", "!")
        bob.press_button(f"Edit {name} [{len(word) + 7}]!")
        bob.button_bounds(f"Confirm {name} []")
    for name in seeds:
        bob.press_button(f"Confirm {name} []")
        replacement(name, "Clear" + name + " @room @room tail!", {})
    assert quiet.isdisjoint(feed())
    print("PASS: both open edits moved the pill, kept the caret for typing and cleared it before Confirm. Neither replacement notified Alice.", flush=True)

    session = bob.session()["session"]
    settings = account_data(server, session, "im.vector.web.settings")
    account_data(server, session, "im.vector.web.settings", {**settings, "MessageComposerInput.ctrlEnterToSend":True})
    bob.button_bounds("Ctrl send")
    for name in seeds:
        word = "Change" + name
        open_edit(name, word)
        bob.xdo("type", "!")
        bob.button_bounds(f"Edit {name} []!")
        bob.press_button(f"Confirm {name} []")
        replacement(name, word + " @room !", {})

        word = "Submit" + name
        open_edit(name, word)
        bob.xdo("key", "Return", "type", "tail")
        bob.button_bounds(f"Confirm {name} [{len(word) + 1}]")
        bob.xdo("key", "ctrl+Return")
        replacement(name, word + " @room \ntail", {})

        word = "Demoted" + name
        open_edit(name, word)
        bob.xdo("type", "@chan")
        bob.button_bounds(label)
        set_sender(49)
        until("demotion hid room choice in edit", lambda: label not in buttons(bob))
        bob.press_button(f"Confirm {name} [{len(word) + 1}]")
        replacement(name, word + " @room @chan", {})
        set_sender(50)

        word = "Reselect" + name
        open_edit(name, word)
        bob.xdo("type", "@room @here")
        bob.button_bounds(label)
        bob.button_bounds(f"Edit {name} [{len(word) + 7}]")
        bob.button_bounds(f"Confirm {name} [{len(word) + 7}]")
        choose()
        bob.button_bounds(f"Edit {name} [{len(word) + 13}]")
        bob.button_bounds(f"Confirm {name} [{len(word) + 13}]")
        bob.xdo("key", "ctrl+Return")
        replacement(name, word + " @room @room @room ", everyone)

        word = "Linked" + name
        open_edit(name, word)
        bob.xdo("type", "@room @ali")
        bob.button_bounds(member)
        bob.xdo("key", "Return")
        bob.button_bounds(f"Edit {name} [{len(word) + 7}]")
        bob.button_bounds(f"Confirm {name} [{len(word) + 7}]")
        bob.xdo("key", "ctrl+Return")
        user = {"user_ids":[owner["user_id"]]}
        replacement(name, word + " @room @room " + owner["user_id"] + " ", user, {**user, **everyone})

        # A mod turns the query itself into a pill just as Enter is pressed.
        # The old completion must neither append a space nor submit the edit.
        word = "Adopt" + name
        open_edit(name, word)
        bob.xdo("type", "@room")
        choose()
        bob.button_bounds(f"Confirm {name} [{len(word) + 7}]")
        bob.xdo("key", "ctrl+Return")
        replacement(name, word + " @room @room", {}, everyone)
    print("PASS: same-turn clears on change and Ctrl+Enter and demotion to 49 kept both edits quiet. Selecting again at 50 alerted Alice on the original room and thread events.", flush=True)
    account_data(server, session, "im.vector.web.settings", settings)
    until("restored Enter to send", lambda: "Ctrl send" not in buttons(bob))

    for name in seeds:
        bob.type_message("", left=800 if name == "Thread" else 440)
        bob.check_focused_text("Keep" + name)
        bob.xdo("key", "BackSpace")

    layout.write_text(shipped)
    bob.button_bounds("Room info")

    for word, left, parent in [("Brook", 800, root), ("Canyon", 440, None)]:
        bob.type_message(word, left=left)
        bob.xdo("key", "shift+Return", "type", "@here")
        choose("Tab")
        bob.xdo("type", "Meadow")
        bob.xdo("key", "Return")
        original = event(word, everyone)
        assert original["content"]["body"] == word + "\n@room Meadow", original
        assert original["content"].get("m.relates_to", {}).get("event_id") == parent
        received(original)
        bob.see(word, left=left)
        bob.type_message("", left=left)
        bob.xdo("key", "ctrl+Home", "Up")
        bob.button_bounds("Confirm Edit")
        suffix = "!" if word == "Canyon" else ""
        if suffix:
            # Check first typing before Ctrl+A or End can move the caret.
            bob.xdo("type", suffix)
        body = original["content"]["body"] + suffix
        bob.check_focused_text(body)
        bob.xdo("key", "ctrl+End", "shift+Return", "type", word + "Edit")
        bob.xdo("key", "Return")
        until("multiline edit closed", lambda: "Confirm Edit" not in buttons(bob))
        edited = event(word + "Edit", {}, True)
        content = edited["content"]
        assert content["m.relates_to"] == {"rel_type":"m.replace", "event_id":original["event_id"]}
        assert content["m.new_content"]["body"] == body + "\n" + word + "Edit", content
        assert content["m.new_content"]["m.mentions"] == everyone, content
        quiet.add(edited["event_id"])
    assert quiet.isdisjoint(feed())
    print("PASS: room and thread replacements kept the line break and the selected second-line mention only in m.new_content. Neither edit alerted Alice.", flush=True)

    bob.press_button("Close")
    encrypted = "rooms/" + quote(workshop, safe="") + "/"
    set_sender(50, encrypted + "state/m.room.power_levels")
    bob.click("Encrypted", left=70, right=438)
    until("encrypted workshop selected", lambda: bob.selected() == workshop)
    if "Back to room info" in buttons(bob):
        bob.press_button("Close")

    def native():
        alice.run("dunstctl", "close-all")
        return alice.run("dunstctl", "history").stdout

    def encrypted_events():
        return [e for e in matrix(server, owner, encrypted + "messages?dir=b&limit=20")["chunk"]
                if e["type"] == "m.room.encrypted" and e["sender"] == "@bob:chatrix.test"]

    def encrypted_send(word, thread=False, notify=True, command=""):
        before = {e["event_id"] for e in encrypted_events()}
        bob.type_message(command + word + " @room", left=800 if thread else 440)
        if notify:
            choose("click" if thread else "Tab")
        else:
            bob.button_bounds(label)
            bob.xdo("key", "Escape")
        bob.xdo("key", "Return")
        sent = until(word, lambda: next((e for e in encrypted_events() if e["event_id"] not in before), None))
        assert "m.mentions" not in sent["content"] and word not in json.dumps(sent["content"]), sent
        if notify:
            until("decrypted " + word + " in Dunst", lambda: word in native(), 15)
        return sent

    native()
    hidden = encrypted_send("HiddenPlain", notify=False)
    literal_party = encrypted_send("HiddenParty", notify=False, command="/confetti ")
    selected_party = encrypted_send("SecretParty", command="/confetti ")
    root = encrypted_send("SecretBell")
    open_thread("SecretBell")
    reply = encrypted_send("SecretThread", thread=True)
    assert reply["content"]["m.relates_to"]["event_id"] == root["event_id"]
    alerts = native()
    assert "HiddenPlain" not in alerts and "HiddenParty" not in alerts
    assert {e["event_id"] for e in (hidden, literal_party, selected_party, root, reply)}.isdisjoint(feed())
    print("PASS: Synapse stored ciphertext with a thread relation and no visible mention. The account feed stayed quiet with encrypted defaults off. Alice's Dunst history contained SecretParty, SecretBell and SecretThread after decryption, excluding both literals.", flush=True)

"""Exercise both redaction thresholds on the same Synapse DM in both desktops."""
import json
import os
import subprocess
from pathlib import Path
from threading import Event
from urllib.parse import quote, unquote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy
from session_record_journey import account_data
from unban_permissions_journey import post


POWER = "state/m.room.power_levels"
SEND = "m.room.redaction"
OTHER = "redact"


class Room:
    def __init__(self, server, alice, bob):
        self.server, self.alice, self.bob = server, alice, bob
        self.id, = account_data(server, alice, "m.direct")[bob["user_id"]]
        self.path = "rooms/" + quote(self.id, safe="") + "/"

    def api(self, path, body=None, *, bob=False):
        return matrix(self.server, self.bob if bob else self.alice, self.path + path, body)

    def levels(self, role, send, other):
        levels = self.api(POWER)
        levels.setdefault("users", {})[self.bob["user_id"]] = role
        levels["events"][SEND] = send
        levels[OTHER] = other
        return self.api(POWER, levels)["event_id"]

    def send(self, word, *, own=False, root=None, edit=None):
        content = {"msgtype": "m.text", "body": word}
        if root:
            content["m.relates_to"] = {"rel_type": "m.thread", "event_id": root, "is_falling_back": True,
                                       "m.in_reply_to": {"event_id": root}}
        if edit:
            content = {"msgtype": "m.text", "body": "* " + word, "m.new_content": content,
                       "m.relates_to": {"rel_type": "m.replace", "event_id": edit}}
        session = self.bob if own else self.alice
        txn = session["device_id"] + "-" + word
        return self.api("send/m.room.message/" + txn, content, bob=own)["event_id"]

    def event(self, event, bob=False):
        return self.api("event/" + quote(event, safe=""), bob=bob)

    def intact(self, event, word):
        for bob in (False, True):
            assert self.event(event, bob)["content"]["body"] == word

    def removed(self, target, expected=None):
        cause = self.event(target).get("unsigned", {}).get("redacted_because")
        if not cause:
            return False
        redaction = cause["event_id"]
        if expected:
            assert redaction == expected
        for bob in (False, True):
            original = self.event(target, bob)
            assert original["content"] == {} and original["unsigned"]["redacted_because"]["event_id"] == redaction
            event = self.event(redaction, bob)
            assert event["type"] == SEND and event["sender"] == self.bob["user_id"]
            assert event.get("redacts", event["content"].get("redacts")) == target
        print(f"PASS: both accounts see {redaction} redacting {target}.", flush=True)
        return True


def element_room(page, name="Workshop DM"):
    from playwright.sync_api import expect

    page.keyboard.press("Control+k")
    spotlight = page.locator(".mx_SpotlightDialog")
    expect(spotlight.get_by_role("textbox")).to_be_focused()
    page.keyboard.type(name)
    spotlight.locator(".mx_SpotlightDialog_option").filter(has_text=name).first.wait_for()
    page.keyboard.press("Enter")
    expect(page.locator(".mx_RoomHeader")).to_contain_text(name)


def element_menu(page, word, allowed, thread=False):
    from playwright.sync_api import expect

    panel = page.locator(".mx_ThreadPanel" if thread else ".mx_RoomView_body")
    tile = panel.locator(".mx_EventTile").filter(has_text=word).last
    tile.locator(".mx_EventTile_line").first.hover()
    options = tile.get_by_role("button", name="Options", exact=True).first
    options.click()
    menu = page.locator(".mx_MessageContextMenu")
    # A synced power notice can scroll the toolbar out from under the pointer.
    if not menu.is_visible():
        from playwright.sync_api import TimeoutError
        try:
            menu.wait_for(timeout=1000)
        except TimeoutError:
            tile.locator(".mx_EventTile_line").first.hover()
            options.press("Enter")
    expect(menu.get_by_text("Forward", exact=True)).to_be_visible()
    remove = menu.get_by_role("menuitem", name="Remove", exact=True)
    expect(remove).to_have_count(int(allowed))
    return remove


def element(page, server, bob, shot):
    from playwright.sync_api import expect

    alice = post(server, "login", {"type": "m.login.password", "user": "alice", "password": "chatrix-test-password"})
    room = Room(server, alice, bob)

    def synced(event):
        page.wait_for_function("""([room, id]) => window.mxMatrixClientPeg.get().getRoom(room)
            .currentState.getStateEvents('m.room.power_levels', '').getId() === id""", arg=[room.id, event])

    def levels(role, send, other):
        synced(room.levels(role, send, other))

    def close_menu():
        page.keyboard.press("Escape")
        expect(page.locator(".mx_MessageContextMenu")).to_be_hidden()

    def confirm(event, refused=False, retry=False):
        if retry:
            button = page.get_by_text("Retry all", exact=True)
        else:
            expect(page.get_by_text("Confirm Removal", exact=True)).to_be_visible()
            button = page.locator(".mx_Dialog_confirmredact").get_by_role("button", name="Remove", exact=True)
        with page.expect_response(lambda r: r.request.method == "PUT" and "/redact/" in r.url) as put:
            button.click()
        response = put.value
        assert "/redact/" + event + "/" in unquote(response.url)
        if refused:
            assert response.status == 403 and response.json()["errcode"] == "M_FORBIDDEN"
            expect(page.get_by_text("You cannot delete this message. (M_FORBIDDEN)")).to_be_visible()
            shot("redaction-refused")
            page.get_by_role("button", name="OK", exact=True).click()
        else:
            assert response.ok and room.removed(event, response.json()["event_id"])

    levels(100, 0, 50)
    element_room(page)
    page.get_by_role("button", name="Open room settings").click()
    page.get_by_role("tab", name="Roles & Permissions").click()
    for who, value in (("me", 50), ("others", 0), ("me", 0), ("others", 50)):
        field = page.get_by_role("combobox", name="Remove messages sent by " + who, exact=True)
        before = room.api(POWER)
        with page.expect_response(lambda r: r.request.method == "PUT" and POWER in r.url) as put:
            field.press("Home" if value == 0 else "ArrowDown")
        assert put.value.ok
        synced(put.value.json()["event_id"])
        expect(field).to_have_value(str(value))
        after = room.api(POWER)
        assert after["events"][SEND] == (value if who == "me" else before["events"][SEND])
        assert after[OTHER] == (value if who == "others" else before[OTHER])
        if who == "me" and value == 50:
            shot("redaction-send")
        if who == "others" and not value:
            shot("redaction-levels")
    page.get_by_role("button", name="Close dialog", exact=True).click()
    print("PASS: Element changed each permission without changing the other.", flush=True)

    levels(0, 0, 50)
    own = room.send("Basil", own=True)
    peer = room.send("Mint")
    element_menu(page, "Mint", False)
    shot("redaction-member-peer")
    close_menu()
    remove = element_menu(page, "Basil", True)
    shot("redaction-member-own")
    levels(0, 50, 50)
    expect(remove).to_be_visible()
    shot("redaction-live")
    close_menu()
    for role, send, other, mine, theirs in (
        (0, 50, 0, False, False), (0, -1, -1, True, True),
        (50, 100, 50, False, False), (50, 50, 100, True, False), (50, 0, 0, True, True),
        (50, 50, 50, True, True), (0, 0, 0, True, True),
    ):
        levels(role, send, other)
        for word, allowed in (("Basil", mine), ("Mint", theirs)):
            element_menu(page, word, allowed)
            close_menu()
        print(f"PASS: Element role={role} send={send} redact={other}: own={mine} peer={theirs}", flush=True)
    element_menu(page, "Mint", True).press("Enter")
    expect(page.get_by_text("Confirm Removal", exact=True)).to_be_visible()
    held = []
    page.route("**/sync?*", lambda route: held.append(route), times=1)
    with page.expect_request("**/sync?*"):
        room.send("Aster")
    try:
        revoked = room.levels(0, 0, 50)
        confirm(peer, refused=True)
        room.intact(peer, "Mint")
        expect(page.locator(".mx_RedactedBody").first).to_be_visible()
        expect(page.get_by_text("Retry all", exact=True)).to_be_visible()
        shot("redaction-stale")
    finally:
        held.pop().continue_()
    synced(revoked)
    levels(0, 0, 0)
    confirm(peer, retry=True)
    expect(page.get_by_text("Retry all", exact=True)).to_be_hidden()
    levels(0, 0, 50)
    element_menu(page, "Basil", True).click()
    confirm(own)

    for role, value, mine, theirs in ((0, -1, "Peony", "Poppy"), (50, 0, "Rose", "Thyme")):
        levels(role, value, value)
        for word, own in ((mine, True), (theirs, False)):
            event = room.send(word, own=own)
            element_menu(page, word, True).click()
            confirm(event)
    levels(0, 0, 50)
    root = room.send("Orchard")
    leaf = room.send("Cedar", root=root)
    twig = room.send("Laurel", own=True, root=root)
    page.locator(".mx_ThreadSummary", has_text="Laurel").first.click()
    element_menu(page, "Cedar", False, True)
    close_menu()
    element_menu(page, "Laurel", True, True)
    close_menu()
    levels(50, 50, 50)
    element_menu(page, "Cedar", True, True)
    shot("redaction-thread")
    close_menu()
    panel = page.locator(".mx_ThreadPanel")
    history = page.locator(".mx_MessageEditHistoryDialog")
    for own, original, word, updated in (
        (True, twig, "Laurel", "Linden"), (False, leaf, "Cedar", "Juniper"),
    ):
        edit = room.send(updated, own=own, edit=original)
        marker = panel.locator(".mx_EventTile").filter(has_text=updated).locator("[data-textual-body-edited-marker]")
        marker.click()
        insertion = history.locator(".mx_EditHistoryMessage_insertion").first
        insertion.hover()
        remove = history.get_by_role("button", name="Remove", exact=True)
        expect(remove).to_be_visible()
        if not own:
            shot("redaction-edit")
        # Element takes the permission when it constructs the history row.
        levels(50, 100 if own else 50, 50 if own else 100)
        expect(remove).to_be_visible()
        history.locator(".mx_Dialog_cancelButton").click()
        marker.click()
        insertion.hover()
        expect(remove).to_have_count(0)
        history.locator(".mx_Dialog_cancelButton").click()
        levels(50, 50, 50)
        marker.click()
        insertion.hover()
        remove.click()
        confirm(edit)
        room.intact(original, word)
        history.locator(".mx_Dialog_cancelButton").click()
        expect(marker).to_be_hidden()
        # Element can leave the reply body blank until the room is reloaded.
        shot("redaction-restored-" + word)
    print("PASS: Element kept Remove in open history, hid it on reopen and removed only the two edits.", flush=True)
    for own, word in ((True, "Ash"), (False, "Elm")):
        reply = room.send(word, own=own, root=root)
        element_menu(page, word, True, True).click()
        confirm(reply)
    levels(50, 50, 100)
    room.send("Maple", own=True)
    room.send("Birch")
    element_room(page, "Encrypted workshop")
    element_room(page)
    element_menu(page, "Maple", True)
    close_menu()
    element_menu(page, "Birch", False)
    close_menu()
    post(server, "logout", {}, alice)


def element_restart(page):
    element_room(page)
    element_menu(page, "Maple", True)
    page.keyboard.press("Escape")
    element_menu(page, "Birch", False)
    page.keyboard.press("Escape")
    page.locator(".mx_EventTile").filter(has_text="Orchard").locator(".mx_ThreadSummary").first.click()
    panel = page.locator(".mx_ThreadPanel")
    for word in ("Laurel", "Cedar"):
        panel.get_by_text(word, exact=True).first.wait_for()
    print("PASS: Element restart retained the moderator's own-only permission.", flush=True)


def click(app, bounds):
    x, y, w, h = bounds
    assert 0 <= x < x + w <= 1120 and 0 <= y < y + h <= 740, bounds
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)


def chatrix(alice, bob, server, until):
    sync, release, unavailable = Event(), Event(), Event()
    reply, held = Event(), Event()
    sync.set()
    release.set()
    reply.set()
    reads, requests = [], []

    def intercept(path, body):
        if not body and path.rstrip("/").endswith("/" + POWER):
            reads.append(path)
            if unavailable.is_set():
                return 404, {"errcode": "M_NOT_FOUND", "error": "Test lookup unavailable"}
        if "/redact/" in path:
            requests.append(unquote(path.split("/redact/")[1].split("/")[0]))
            assert release.wait(45)

    def delay_sync(_):
        assert sync.wait(45)

    def delay_reply(path, status):
        if "/redact/" in path and status == 200 and not reply.is_set():
            held.set()
            assert reply.wait(45)

    alice.login()
    bob.login(server=matrix_proxy(server, bob.cleanup, intercept, edit_sync=delay_sync, before_reply=delay_reply))
    bob.cleanup.callback(sync.set)
    bob.cleanup.callback(release.set)
    bob.cleanup.callback(reply.set)
    room = Room(server, alice.session()["session"], bob.session()["session"])
    room.levels(0, 0, 50)

    def dm(app):
        app.click("DM", left=70, right=438)
        until("open Workshop DM", lambda: app.selected() == room.id)

    for app in (alice, bob):
        dm(app)

    def shot(name, app=bob):
        output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
        filename = f"redaction-{name}.png"
        image = output / ("chatrix-" + filename)
        app.run("import", "-window", app.window, image)
        subprocess.run(["convert", output / ("element-" + filename), image, "+append",
                        output / ("pair-" + filename)], check=True)

    def buttons():
        return json.loads(bob.accessible_controls())

    def visible(text):
        until(text, lambda: text in bob.accessible_controls("--status"), 10)

    def choice(allowed, name="Remove"):
        until(f"{name} available={allowed}", lambda: (name in buttons()) == allowed, 10)

    def menu(word, allowed, thread=False, right_click=False):
        left, right = (800, 1120) if thread else (440, 800)
        # A power event or redaction arriving during OCR can move the row.
        def hover():
            bob.xdo("mousemove", "--window", bob.window, 1, 1)
            row = bob.see(word, left=left, right=right)
            bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4)
            bounds = bob.accessible_controls("--bounds", "Options", str(left), "1120").strip()
            return bounds and json.loads(bounds)
        options = until("Options on " + word, hover, 15)
        if right_click:
            bob.xdo("click", 3)
        else:
            click(bob, options)
        bob.button_bounds("Forward")
        choice(allowed)

    def close_menu():
        bob.xdo("key", "Escape")
        choice(False, "Forward")
        # Escape restores keyboard focus to the previous row's Options.
        # Move it away before hovering a different message.
        bob.type_message("")

    def review():
        bob.xdo("key", "End")
        until("Remove focused", lambda: "Remove" in json.loads(bob.accessible_controls("--focused")), 5)
        bob.xdo("key", "Return")
        bob.button_bounds("Confirm Remove")

    def remove(event, label="Confirm Remove"):
        before, lookups = len(requests), len(reads)
        click(bob, bob.button_bounds(label))
        until("redaction on Synapse", lambda: room.removed(event), 10)
        assert requests[before:] == [event] and len(reads) > lookups
        choice(False, label)

    def permissions():
        alice.press_button("Open room settings")
        alice.press_button("Roles & Permissions")
        alice.press_button("Permission levels")
        alice.button_bounds("Member roles")
        alice.click("Find", 26)
        alice.xdo("type", "redact")

    def change(key, value):
        names = {OTHER: "Remove other people's messages", SEND: "Remove own messages"}
        titles = {0: "Member", 50: "Moderator", 100: "Administrator"}

        def title(level):
            return f"{names[key]} · {titles[level]} {level}"

        before = room.api(POWER)
        old = before[OTHER] if key == OTHER else before["events"][SEND]
        click(alice, alice.button_bounds(title(old)))
        click(alice, alice.button_bounds(titles[value]))
        click(alice, alice.button_bounds("Confirm change"))
        alice.button_bounds(title(value))
        if key == OTHER:
            before[OTHER] = value
        else:
            before["events"][SEND] = value
        assert room.api(POWER, bob=True) == before

    def stale(key, level, target, body, *, edit=False):
        lookups, writes = len(reads), len(requests)
        sync.clear()
        try:
            change(key, level)
            if edit:
                bob.xdo("key", "Tab", "Return")
                visible("your role cannot remove this edit")
            else:
                click(bob, bob.button_bounds("Confirm Remove"))
                visible("your role cannot remove this message")
                if key == OTHER:
                    shot("stale")
            assert len(reads) > lookups and len(requests) == writes
            room.intact(target, body)
        finally:
            sync.set()

    permissions()
    own = room.send("Basil", own=True)
    peer = room.send("Mint")
    menu("Mint", False)
    shot("member-peer")
    close_menu()
    menu("Basil", True)
    shot("member-own")
    change(SEND, 50)
    choice(False)
    bob.button_bounds("Forward")
    shot("send", alice)
    shot("live")
    change(OTHER, 0)
    shot("levels", alice)
    close_menu()
    menu("Basil", False)
    close_menu()
    menu("Mint", False, right_click=True)
    change(SEND, 0)
    choice(True)
    change(OTHER, 50)
    choice(False)
    bob.button_bounds("Forward")
    click(bob, bob.button_bounds("Close", 440, 1120))
    assert not requests
    print("PASS: both thresholds changed independently. Open Options and right-click menus followed.", flush=True)

    menu("Basil", True)
    review()
    unavailable.set()
    try:
        click(bob, bob.button_bounds("Confirm Remove"))
        visible("power levels unavailable")
        assert not requests
    finally:
        unavailable.clear()
    stale(SEND, 50, own, "Basil")
    choice(False, "Confirm Remove")
    change(SEND, 0)
    remove(own)
    print("PASS: a failed lookup and a stale member confirmation each sent zero PUTs. Retry succeeded.", flush=True)

    change(OTHER, 0)
    menu("Mint", True)
    review()
    stale(OTHER, 50, peer, "Mint")
    choice(False, "Confirm Remove")
    change(OTHER, 0)
    bob.button_bounds("Confirm Remove")
    sync.clear()
    release.clear()
    try:
        click(bob, bob.button_bounds("Confirm Remove"))
        until("peer removal in flight", lambda: requests == [own, peer], 10)
        change(OTHER, 50)
        release.set()
        visible("M_FORBIDDEN")
        shot("refused")
        room.intact(peer, "Mint")
    finally:
        sync.set()
        release.set()
    choice(False, "Confirm Remove")
    change(OTHER, 0)
    remove(peer)
    assert requests == [own, peer, peer]
    print("PASS: Synapse refused the member's in-flight peer removal. Retry removed Mint once at 0/0.", flush=True)

    def remove_pair(role, threshold, mine, theirs):
        room.levels(role, threshold, threshold)
        for word, own in ((mine, True), (theirs, False)):
            event = room.send(word, own=own)
            menu(word, True)
            review()
            remove(event)
        print(f"PASS: role {role} removed own and peer events at {threshold}/{threshold}.", flush=True)

    remove_pair(0, -1, "Peony", "Poppy")
    remove_pair(50, 0, "Rose", "Thyme")
    room.levels(50, 50, 50)
    # Keep other threads in the same live cache even when Orchard has
    # dropped out of the initial sync window.
    for name in ("Park", "Meadow", "Forest"):
        room.send(name + "Path", root=room.send(name))
    root = room.send("Garden")
    leaf = room.send("Cedar", root=root)
    twig = room.send("Laurel", own=True, root=root)
    bob.open_room_threads()
    click(bob, bob.button_bounds("Open thread: Garden"))
    bob.see("Laurel", left=800)
    menu("Cedar", True, thread=True)
    shot("thread")
    change(OTHER, 100)
    choice(False)
    close_menu()
    menu("Laurel", True, thread=True)
    change(SEND, 100)
    choice(False)
    change(OTHER, 50)
    close_menu()
    menu("Laurel", False, thread=True)
    close_menu()
    menu("Cedar", False, thread=True)
    change(SEND, 50)
    choice(True)
    close_menu()
    print("PASS: moderator at 50 lost only peer removal at 50/100, then both at 100/50.", flush=True)

    def edit_action():
        return next((name for name in buttons() if name.startswith("Remove edit at ")), None)

    # Check the replacement's ID, then remove the restored message separately.
    for own, original, word, updated, key in (
        (True, twig, "Laurel", "Linden", SEND), (False, leaf, "Cedar", "Juniper", OTHER),
    ):
        edit = room.send(updated, own=own, edit=original)
        bob.see(updated, left=800)
        click(bob, bob.edit_marker(800, 1120))
        bob.button_bounds("Close message edits")
        until("edit removal", edit_action)
        change(key, 100)
        until("live history lost Remove", lambda: not edit_action())
        bob.see(word, left=230, right=780)
        change(key, 50)
        label = until("live history restored Remove", edit_action)
        bob.focus_button(label)
        if not own:
            shot("edit")
        bob.xdo("key", "Return")
        bob.button_bounds("Remove")
        stale(key, 100, edit, "* " + updated, edit=True)
        bob.button_bounds("Close message edits")
        change(key, 50)
        click(bob, bob.button_bounds(until("edit retry", edit_action)))
        # Force both orders. For Linden, let the PUT finish before sync.
        # For Juniper the thread must recover while the PUT reply is held.
        gate = sync if own else reply
        gate.clear()
        try:
            remove(edit, "Remove")
            if own:
                sync.set()
            else:
                assert held.wait(5)
            choice(False, "Close message edits")
            room.intact(original, word)
            bob.see(word, left=800)
            assert not any(name.startswith("Edited at ") or name == "Click to view edits" for name in buttons())
            bob.button_bounds("Open thread: " + ("2 replies, bob: Laurel" if own else "1 reply, alice: Cedar"))
        finally:
            gate.set()
        print(f"PASS: restored {word} with {'PUT reply' if own else 'sync'} first.", flush=True)
        shot("restored-" + word)
        menu(word, True, thread=True)
        review()
        remove(original)
    print("PASS: no stale edit PUTs. Each retry removed one replacement before its restored thread reply.", flush=True)

    bob.click("Close", left=800)
    change(OTHER, 100)
    alice.press_button("Back to chat")
    mine = room.send("Sorrel", own=True)
    theirs = room.send("Parsley")
    alice.see("Sorrel", left=440)
    bob.click("Encrypted", left=70, right=438)
    until("left DM", lambda: bob.selected() != room.id)
    dm(bob)
    menu("Parsley", False)
    close_menu()
    menu("Sorrel", True)
    close_menu()
    bob.xdo("key", "alt+F4")
    assert bob.app.wait(timeout=15) == 0
    bob.start()
    bob.button_bounds("Room info: Workshop DM")
    assert bob.session()["session"]["device_id"] == room.bob["device_id"]
    menu("Parsley", False)
    close_menu()
    menu("Sorrel", True)
    review()
    remove(mine)
    room.intact(theirs, "Parsley")
    alice.see("Parsley", left=440)
    until("peer saw Sorrel disappear", lambda: all(w["text"] != "Sorrel" for w in alice.words() if int(w["left"]) > 440))
    print("PASS: re-entry and restart kept 50/100. Alice lost Sorrel and kept Parsley.", flush=True)

    room.levels(50, 100, 100)
    room.send("Dahlia", own=True)
    menu("Dahlia", False)
    close_menu()
    before = len(reads), len(requests)
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        # Keep the first send in flight. The second can still be cancelled locally.
        bob.send("Magnolia")
        bob.see("Magnolia", left=440)
        bob.send("Tulip")
        row = bob.see("Tulip", left=440)
        bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 4)
        click(bob, bob.button_bounds("Delete", 440, 1120))
        until("cancelled pending Tulip", lambda: all(w["text"] != "Tulip" for w in bob.words()))
        assert before == (len(reads), len(requests))
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    alice.see("Magnolia", left=440)
    bob.send("Willow")
    alice.see("Willow", left=440)
    recent = [e["content"].get("body") for e in room.api("messages?dir=b&limit=10")["chunk"]]
    assert recent.count("Magnolia") == 1 and "Tulip" not in recent and before == (len(reads), len(requests))
    print("PASS: with Synapse paused and both redactions denied, Delete cancelled Tulip locally. Magnolia arrived once.", flush=True)

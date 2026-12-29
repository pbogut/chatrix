"""Compare thread receipt scopes on two desktops signed in as Bob."""
import json
import os
import runpy
import subprocess
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect

from devtools_journey import matrix
from session_record_journey import account_data


def positions(room, user, names):
    # /sync can represent only one scope for the same event, user and receipt type.
    query = "select receipt_type,thread_id,event_id from receipts_linearized where room_id=? and user_id=?"
    data = subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
        "import json,sqlite3,sys; print(json.dumps(list(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]))))",
        query, room, user])
    return {(kind, names.get(scope, scope)): names.get(event, event) for kind, scope, event in json.loads(data)}


def chatrix_threads(bob, until, *unread):
    suffix = ": unread mention" if unread else ""
    bob.button_bounds("Thread activity centre" + suffix)
    bob.button_bounds("Threads" + suffix, 440, 800)
    for name in ("Alder", "Birch"):
        def red():
            x, y, w, _ = bob.button_bounds("Open thread: " + name, 800, 1120)
            return bob.color_area((255, 91, 101), f"{w}x32+{x}+{y}") >= 25
        until(f"{name} dot, unread={unread}", lambda: red() == (name in unread))


def element_threads(page, *unread):
    centre = page.locator(".mx_ThreadsActivityCentreButton")
    if unread:
        expect(centre).to_have_attribute("data-indicator", "critical")
    else:
        expect(page.locator(".mx_ThreadsActivityCentreButton:not([data-indicator])")).to_be_visible()
    for name in ("Alder", "Birch"):
        tile = page.locator('.mx_EventTile[data-shape="ThreadsList"]').filter(has_text=name)
        expect(tile).to_be_visible()
        if unread:
            expect(tile.locator('[data-notification-level="highlight"]')).to_have_count(int(name in unread))
        else:
            expect(tile.get_by_test_id("notification-badge")).to_be_hidden()


def run(bob, server, alice, root, until):
    bob.login()
    session = bob.session()["session"]
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    print("Desktop artifacts:", output, flush=True)
    reference = root / "reference"
    reference.mkdir()
    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    names = {None: "all", "main": "main"}
    expected = {}

    def stop():
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0

    def restart(room_name="Workshop DM"):
        bob.start()
        bob.button_bounds("Room info: " + room_name)
        assert bob.session()["session"]["device_id"] == session["device_id"]

    def compare(page, private=False):
        version = page.evaluate("mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        assert page.evaluate("mxMatrixClientPeg.get().getUserId()") == session["user_id"]
        assert page.evaluate("mxMatrixClientPeg.get().getDeviceId()") != session["device_id"]
        page.wait_for_function("value => mxSettingsStore.getValue('sendReadReceipts') === value", arg=not private)
        kind = "m.read.private" if private else "m.read"
        print("Element Desktop", version, kind, flush=True)
        room = page.evaluate("mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Workshop DM').roomId")
        path = "rooms/" + quote(room, safe="") + "/"
        row = page.locator(".mx_RoomListItemView").filter(has_text="Workshop DM")
        centre = page.locator(".mx_ThreadsActivityCentreButton")
        panel = page.locator(".mx_ThreadPanel")

        poll, text_key = "org.matrix.msc3381.poll.", "org.matrix.msc1767.text"

        def post(name, event_type, body, thread=None):
            if thread:
                body["m.relates_to"] = {"rel_type": "m.thread", "event_id": thread, "is_falling_back": True,
                                       "m.in_reply_to": {"event_id": thread}}
            event = matrix(server, alice, path + "send/" + event_type + "/" + name, body)["event_id"]
            names[event] = name
            return event

        def send(text, thread=None, mention=True):
            mentions = {"user_ids": [session["user_id"]]} if mention else {}
            return post(text, "m.room.message", {"body": text, "msgtype": "m.text", "m.mentions": mentions}, thread)

        def question(name, thread=None):
            return post(name, poll + "start", {
                text_key: name, poll + "start": {
                    "question": {text_key: name}, "kind": poll + "undisclosed", "max_selections": 1,
                    "answers": [{"id": option, text_key: option} for option in ("Red", "Green")],
                },
            }, thread)

        def check(stage, **updates):
            expected.update({(kind, scope): text for scope, text in updates.items()})
            def current():
                return positions(room, session["user_id"], names)
            try:
                until(stage, lambda: current() == expected, 10)
            finally:
                print(stage, current(), flush=True)

        def both(*unread):
            chatrix_threads(bob, until, *unread)
            element_threads(page, *unread)
            bob.button_bounds("Workshop DM", 68, 440)
            expect(row).to_have_accessible_name("Open room Workshop DM")
            print("PASS: room badges clear, unread threads:", unread, flush=True)

        def open_element():
            page.evaluate("id => location.hash = '/room/' + id", room)
            expect(page.locator(".mx_RoomHeader")).to_contain_text("Workshop DM")
            # Returning from Home can restore the panel after the header.
            try:
                panel.wait_for(timeout=1500)
            except PlaywrightTimeout:
                page.locator(".mx_RoomHeader").get_by_role("button", name="Threads", exact=True).click()
            expect(panel).to_contain_text("Alder")

        if private:
            alder, birch = roots
            open_element()
            both()
            check("Restart")
            send("Ash", alder)
            send("Meadow")
            send("Brook", birch)
            both("Alder", "Birch")
            panel.locator('[data-shape="ThreadsList"]').filter(has_text="Birch").click()
            check("Element single", main="Meadow", Birch="Brook")
            page.locator(".mx_RoomHeader").get_by_role("button", name="Threads", exact=True).click()
            both("Alder")
            send("Briar", birch)
            send("Hill")
            both("Alder", "Birch")
            check("Private room", main="Hill")
            panel.get_by_role("button", name="Mark all as read").click()
            check("Element private bulk", all="Hill")
            both()
            send("Blossom", birch)
            both("Birch")
            send("Acorn", alder)
            both("Alder", "Birch")
            mute = "pushrules/global/override/" + quote(room, safe="")
            matrix(server, session, mute, {"conditions": [
                {"kind": "event_match", "key": "room_id", "pattern": room}], "actions": []})
            bob.button_bounds("Workshop DM, muted", 68, 440)
            chatrix_threads(bob, until)
            expect(page.locator(".mx_ThreadsActivityCentreButton:not([data-indicator])")).to_be_visible()
            check("Mute")
            bob.press_button("Mark all as read")
            check("Chatrix private bulk", all="Acorn", Alder="Acorn", Birch="Blossom")
            page.evaluate("id => mxMatrixClientPeg.get().deletePushRule('global', 'override', id)", room)
            both()
            check("Reset")

            # Alder must be older than the last 128-event room cache chunk at restart.
            send("Amber", alder)
            for i in range(130):
                send(f"Leaf{i}", mention=False)
            send("Grove")
            send("Bark", birch)
            both("Alder", "Birch")
            check("Before restart", main="Grove")
            bob.press_button("Encrypted workshop")
            bob.button_bounds("Room info: Encrypted workshop")
            stop()
            panel.get_by_role("button", name="Mark all as read").click()
            check("Element while Chatrix closed", all="Bark")
            element_threads(page)
            send("After", birch)
            element_threads(page, "Birch")
            restart("Encrypted workshop")
            bob.press_button("Workshop DM")
            both("Birch")
            check("Catch-up")

            # The poll history link uses a live timeline that also loads thread polls.
            page.evaluate("location.hash = '/home'")
            page.locator(".mx_HomePage").wait_for()
            fern = question("Fern")
            bob.press_button("Open room settings")
            bob.press_button("Polls")
            bob.press_button("Fern")
            bob.press_button("View poll in timeline")
            bob.button_bounds("Room info: Workshop DM")
            send("Oak")
            check("Chatrix after poll link", main="Oak")
            matrix(server, alice, path + "redact/" + quote(fern, safe="") + "/remove", {})
            send("Willow")
            check("Chatrix after poll removal", main="Willow")
            bob.button_bounds("Thread activity centre: unread mention")
            expect(centre).to_have_attribute("data-indicator", "critical")

            open_element()
            send("Maple", alder)
            both("Alder", "Birch")
            bob.press_button("Encrypted workshop")
            bob.button_bounds("Room info: Encrypted workshop")
            stop()
            send("Elm", birch)
            expect(panel).to_contain_text("Elm")
            panel.get_by_role("button", name="Mark all as read").click()
            check("Offline target", all="Elm")
            element_threads(page)
            for i in range(22):
                send(f"Seed{i}", mention=False)
            send("Leaf", alder, mention=False)
            send("Bud", birch)
            element_threads(page, "Birch")
            restart("Encrypted workshop")
            bob.press_button("Workshop DM")
            check("Beyond sync limit", main="Seed21")
            bob.press_button("Load earlier messages")
            both("Birch")
            x, y, w, _ = bob.button_bounds("Open thread: Alder", 800, 1120)
            until("Alder has a new notification without the old mention",
                  lambda: bob.color_area((18, 154, 120), f"{w}x32+{x}+{y}") >= 25)
            check("Limited catch-up")

            # Read the question first. Its end must bring the thread back.
            start = question("Moss", alder)
            send("Pine", birch)
            expect(panel).to_contain_text("Pine")
            panel.get_by_role("button", name="Mark all as read").click()
            check("Read threaded poll", all="Pine")
            both()
            post("Closed", poll + "end", {
                text_key: "Closed", poll + "end": {}, "m.relates_to": {"rel_type": "m.reference", "event_id": start},
                "m.mentions": {"user_ids": [session["user_id"]]},
            })
            send("Twig")
            send("Sprout", birch)
            expect(panel).to_contain_text("Sprout")
            bob.button_bounds("Thread activity centre: unread mention")
            panel.get_by_role("button", name="Mark all as read").click()
            check("After threaded poll end", main="Twig", all="Sprout")
            both()
            send("Plain", alder, mention=False)
            bob.button_bounds("Threads: unread notification", 440, 800)
            expect(panel).to_contain_text("Plain")
            expect(centre).not_to_have_attribute("data-indicator", "critical")
            expect(panel.locator('[data-notification-level="highlight"]')).to_have_count(0)
            sync = matrix(server, alice, "sync?timeout=0")
            events = sync["rooms"]["join"][room]["ephemeral"]["events"]
            visible = {names.get(event, event) for item in events if item["type"] == "m.receipt"
                       for event, receipts in item["content"].items()
                       for users in receipts.values() if session["user_id"] in users}
            assert visible == {"Last", "Another", "Blue"}, visible
            print("PASS: Alice still sees only the three public targets.", flush=True)
            return

        alder = send("Alder")
        birch = send("Birch")
        roots.extend((alder, birch))
        send("Apple", alder)
        send("Centre")
        send("Berry", birch)
        bob.button_bounds("Workshop DM, 3 mentions")
        expect(centre).to_have_attribute("data-indicator", "critical")
        expect(row.get_by_test_id("notification-decoration")).to_have_text("3")
        open_element()
        check("Element room", main="Centre")
        bob.press_button("Workshop DM")
        bob.press_button("Threads: unread mention")
        both("Alder", "Birch")
        bob.press_button("Open thread: Alder")
        check("Chatrix single", Alder="Apple")
        bob.press_button("All threads")
        both("Birch")
        send("Apricot", alder)
        both("Alder", "Birch")
        panel.get_by_role("button", name="Mark all as read").click()
        check("Element bulk", all="Apricot")
        both()
        send("Another", alder)
        both("Alder")
        page.evaluate("location.hash = '/home'")
        page.locator(".mx_HomePage").wait_for()
        bob.press_button("Encrypted workshop")
        bob.button_bounds("Room info: Encrypted workshop")
        send("Middle")
        send("Blue", birch)
        last = send("Last")
        bob.press_button("Workshop DM, 2 mentions")
        check("Chatrix room", main="Last")
        expect(row).to_have_accessible_name("Open room Workshop DM")
        expect(centre).to_have_attribute("data-indicator", "critical")
        open_element()
        both("Alder", "Birch")
        bob.press_button("Mark all as read")
        check("Chatrix bulk", all="Last", Alder="Another", Birch="Blue")
        both()
        assert account_data(server, session, "m.fully_read", room=room)["event_id"] == last
        settings = "im.vector.web.settings"
        saved = account_data(server, session, settings)
        account_data(server, session, settings, {**saved, "sendReadReceipts": False})
        page.wait_for_function("() => !mxSettingsStore.getValue('sendReadReceipts')")

    roots = []
    device = capture(reference, output, "--thread-read-all", on_room=compare)
    stop()
    restart()
    capture(reference, output, "--thread-read-all", resume_device=device, on_room=lambda page: compare(page, True))

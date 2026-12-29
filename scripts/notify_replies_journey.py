"""Compare two receiving desktops with the same push rules and event IDs."""
import json
import os
import runpy
import subprocess
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import expect, sync_playwright

from devtools_journey import matrix
from notification_tabs_journey import MODES


def history(env):
    subprocess.run(["dunstctl", "close-all"], env=env, check=True)
    result = subprocess.check_output(["dunstctl", "history"], env=env, text=True)
    return [entry["body"]["data"] for group in json.loads(result)["data"] for entry in group]


def check_rules(rules, original, room, mode):
    def others(group):
        return {kind: [r for r in items if kind not in ("room", "override") or r["rule_id"] != room]
                for kind, items in group.items()}

    assert others(rules) == others(original)
    silent = [r for r in rules["room"] if r["rule_id"] == room]
    mute = [r for r in rules["override"] if r["rule_id"] == room]
    assert len(silent) == int(mode == "Mentions & keywords"), silent
    assert len(mute) == int(mode == "Mute"), mute
    for rule in silent + mute:
        assert rule["enabled"] and rule["actions"] in ([], ["dont_notify"]), rule
    if mute:
        assert mute[0]["conditions"] == [{"kind": "event_match", "key": "room_id", "pattern": room}]


def run(bob, server, encrypted, root, until):
    bob.login()
    session = bob.session()["session"]

    def api(path, body=None):
        return matrix(server, session, path, body)

    api("pushrules/global/content/crocus", {"pattern": "crocus", "actions": [
        "notify", {"set_tweak": "highlight"}, {"set_tweak": "sound", "value": "default"}]})
    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    print("Desktop artifacts:", output, flush=True)
    for folder in (root / "reference", root / "sender", output / "sender"):
        folder.mkdir(exist_ok=True)

    def selection(label):
        until(label, lambda: "Current setting: " + label in json.loads(bob.accessible_controls("--status")))
        switches = json.loads(bob.accessible_controls("--switches"))
        assert [name for name in MODES if switches[name]["pressed"]] == [label]

    def settings(page, room, name, mode):
        page.evaluate("id => location.hash = '/room/' + id", room)
        expect(page.locator(".mx_RoomHeader")).to_contain_text(name)
        page.get_by_role("button", name="Open room settings").click()
        page.get_by_role("tab", name="Notifications", exact=True).click()
        if bob.selected() != room:
            label = until(name, lambda: next((s for s in json.loads(bob.accessible_controls())
                                              if s == name or s.startswith(name + ",")), None))
            bob.press_button(label)
        bob.button_bounds("Room info: " + name)
        bob.press_button("Open room settings")
        bob.press_button("Notifications")
        selection(mode)
        radio = {"Default": "all_messages", "Mentions & keywords": "mentions_only", "Mute": "mute"}[mode]
        expect(page.locator("#roomNotificationSetting-" + radio)).to_be_checked()

    def background(page, name, prefix):
        page.get_by_role("button", name="Close dialog", exact=True).click()
        page.evaluate("location.hash = '/home'")
        page.locator(".mx_HomePage").wait_for()
        bob.press_button("Back to chat")
        bob.see(prefix + "Draft", left=440)
        other = "Encrypted workshop" if name == "Workshop DM" else "Workshop DM"
        bob.click(other.split()[0], left=70, right=438)
        bob.button_bounds("Room info: " + other)
        bob.xdo("mousemove", "--window", bob.window, 600, 400)
        page.mouse.move(600, 400)

    def send(sender, room, text, relation=None, mention=False):
        content = {"msgtype": "m.text", "body": text}
        if mention is not None:
            content["m.mentions"] = {"user_ids": ["@bob:chatrix.test"]} if mention else {}
        if relation:
            content["m.relates_to"] = relation
        event = sender.evaluate("([id, body]) => mxMatrixClientPeg.get().sendMessage(id, body)"
                                ".then(r => r.event_id)", [room, content])
        wire = api(f"rooms/{quote(room, safe='')}/event/{quote(event, safe='')}")
        if room == encrypted:
            assert wire["type"] == "m.room.encrypted"
            assert "m.mentions" not in wire["content"] and text not in json.dumps(wire["content"])
        else:
            assert wire["type"] == "m.room.message" and wire["content"] == content, wire
        return event

    def delivery(events):
        feed = {n["event"]["event_id"] for n in api("notifications?limit=50")["notifications"]}
        for text, (event, expected_feed, _) in events.items():
            assert (event in feed) == expected_feed, (text, feed)
        for client, env in [("Chatrix", bob.env), ("Element", os.environ)]:
            bodies = history(env)
            for text, (_, _, expected) in events.items():
                assert sum(text in body for body in bodies) == int(expected), (client, text, bodies)

    def banner(text):
        for env in (bob.env, os.environ):
            until("banner for " + text, lambda: any(text in body for body in history(env)), 12)

    def badge(page, name, count):
        label = f"{name}, {count} mentions" if count else name
        bob.button_bounds(label, 68, 440)
        row = page.locator(".mx_RoomListItemView").filter(has_text=name)
        if count:
            expect(row.get_by_test_id("notification-decoration")).to_have_text(str(count), timeout=10000)
            expect(row).to_have_accessible_name(f"Open room {name} with {count} unread mentions.")
        else:
            expect(row).to_have_accessible_name("Open room " + name)

    def thread(root):
        return {"rel_type": "m.thread", "event_id": root, "is_falling_back": True,
                "m.in_reply_to": {"event_id": root}}

    rooms = {}

    def compare(page, sender):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        dm = page.evaluate("mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Workshop DM').roomId")
        api("pushrules/global/override/special", {"conditions": [
            {"kind": "event_match", "key": "room_id", "pattern": dm},
            {"kind": "event_match", "key": "type", "pattern": "test.special"}], "actions": []})
        for room, name, prefix in [(dm, "Workshop DM", "Clear"), (encrypted, "Encrypted workshop", "Secret")]:
            before = api("pushrules/")["global"]
            bob.press_button(name)
            bob.button_bounds("Room info: " + name)
            root_id = page.evaluate("id => mxMatrixClientPeg.get().sendTextMessage(id, 'Alder')"
                                    ".then(r => r.event_id)", room)
            bob.see("Alder", left=440)
            bob.type_message(prefix + "Draft")
            settings(page, room, name, "Default")
            radio = page.locator("#roomNotificationSetting-mentions_only")
            if room == dm:
                page.locator("label").filter(has=radio).click()
            else:
                bob.press_button("Mentions & keywords")
                page.wait_for_function("id => mxMatrixClientPeg.get().getRoomPushRule('global',id)?.enabled", arg=room)
                page.get_by_role("tab", name="General", exact=True).click()
                page.get_by_role("tab", name="Notifications", exact=True).click()
            selection("Mentions & keywords")
            expect(radio).to_be_checked()
            check_rules(api("pushrules/")["global"], before, room, "Mentions & keywords")
            print("PASS:", version, name, api("pushrules/global/room/" + quote(room, safe="")), flush=True)
            background(page, name, prefix)
            reply = {"m.in_reply_to": {"event_id": root_id}}
            branch = thread(root_id)
            events = {}
            for case, relation, mention in [
                ("Normal", None, False), ("Quiet", reply, False), ("Legacy", reply, None),
                ("Direct", reply, True), ("Mention", None, True), ("Keyword crocus", None, False),
                ("Branch", branch, False),
                ("Leaf", branch, True), ("Flower crocus", branch, False),
            ]:
                text = prefix + case
                event = send(sender, room, text, relation, mention)
                alert = bool(mention) or "crocus" in case
                events[text] = (event, alert and room == dm, alert)
                if alert:
                    banner(text)
                if case == "Legacy":
                    badge(page, name, 0)
                # Element updates the row on the next timeline event after
                # decryption. Branch is quiet and precedes both thread alerts.
                if case in ("Branch", "Flower crocus"):
                    badge(page, name, 3)
            delivery(events)
            rooms[room] = (name, prefix, reply, events[prefix + "Mention"][0])
            bob.press_button("Thread activity centre: unread mention")
            bob.button_bounds("Threads in " + name + ": unread mention")
            centre = page.locator(".mx_ThreadsActivityCentreButton")
            if room == dm:
                expect(centre).to_have_attribute("data-indicator", "critical")
            print(name, "Element thread level:", page.evaluate("""id =>
                mxMatrixClientPeg.get().getRoom(id).threadsAggregateNotificationType""", room),
                  "indicator:", centre.get_attribute("data-indicator"), flush=True)
            bob.xdo("mousemove", "--window", bob.window, 445, 18, "click", 1)
            print(f"PASS: {name}, 9 events, {5 if room == dm else 0} feed IDs, "
                  "5 banners per client, room badge 3 before and after thread alerts.", flush=True)
            x, y, w, h = bob.button_bounds(name + ", 3 mentions", 68, 440)
            bob.xdo("mousemove", "--window", bob.window, x + w // 2, y + h // 2, "click", 3)
            bob.press_button("Mark " + name + " as read")
            bob.xdo("mousemove", "--window", bob.window, 600, 400)
            bob.button_bounds("Thread activity centre")
            bob.press_button(name)
            bob.button_bounds("Room info: " + name)
            bob.see(prefix + "Quiet", left=440)
            bob.see(prefix + "Direct", left=440)
            bob.press_button(f"Open thread: 3 replies, alice: {prefix}Flower crocus")
            bob.see(prefix + "Leaf", left=800)
            bob.type_message(prefix + "Thread", left=800)
            bob.see(prefix + "Thread", left=800)
            bob.see(prefix + "Draft", left=440, right=800)
            print(f"PASS: Mark as read cleared {name} and the thread. "
                  "Both room replies and the thread mention appeared in their own timelines.", flush=True)

    def restored(page, sender):
        centre = page.locator(".mx_ThreadsActivityCentreButton")
        for room, (name, prefix, reply, root_id) in rooms.items():
            before = api("pushrules/")["global"]
            if room != encrypted:
                page.wait_for_function("""id => mxMatrixClientPeg.get().getRoom(id)?.getLiveTimeline()
                    .getEvents().some(e => e.getContent().body === 'Late20')""", arg=room)
                bob.press_button("Thread activity centre: unread mention")
                bob.button_bounds("Threads in " + name + ": unread mention")
                bob.xdo("mousemove", "--window", bob.window, 445, 18, "click", 1)
                print("PASS: Chatrix showed the offline thread mention after 21 quiet messages. "
                      "Element indicator at restart:", centre.get_attribute("data-indicator"), flush=True)
                send(sender, room, "LiveReply", thread(root_id), True)
                banner("LiveReply")
                bob.button_bounds("Thread activity centre: unread mention")
                expect(centre).to_have_attribute("data-indicator", "critical")
            settings(page, room, name, "Mentions & keywords")
            bob.press_button("Mute")
            selection("Mute")
            page.wait_for_function("id => mxMatrixClientPeg.get().pushRules.global.override"
                                   ".some(r => r.rule_id === id && r.enabled)", arg=room)
            page.get_by_role("tab", name="General", exact=True).click()
            page.get_by_role("tab", name="Notifications", exact=True).click()
            expect(page.locator("#roomNotificationSetting-mute")).to_be_checked()
            check_rules(api("pushrules/")["global"], before, room, "Mute")
            background(page, name, prefix)
            if room != encrypted:
                bob.button_bounds("Thread activity centre")
                expect(centre).not_to_have_attribute("data-indicator", "critical")
                print("PASS: Mute hid the existing thread mention in both activity centres.", flush=True)
            events = {}
            for case, relation, mention in [("Muted", reply, True), ("Silent crocus", None, False)]:
                text = prefix + case
                events[text] = (send(sender, room, text, relation, mention), False, False)
            bob.button_bounds(name + ", muted", 68, 440)
            page.wait_for_function("""([id, event, text]) =>
                mxMatrixClientPeg.get().getRoom(id).findEventById(event)?.getContent().body === text
            """, arg=[room, events[text][0], text])
            delivery(events)
            settings(page, room, name, "Mute")
            page.locator("label").filter(has=page.locator("#roomNotificationSetting-all_messages")).click()
            selection("Default")
            check_rules(api("pushrules/")["global"], before, room, "Default")
            background(page, name, prefix)
            text = prefix + "Restored"
            events[text] = (send(sender, room, text), True, True)
            banner(text)
            delivery(events)
            bob.button_bounds(name + ", 1 unread notifications", 68, 440)
            row = page.locator(".mx_RoomListItemView").filter(has_text=name)
            expect(row.get_by_test_id("notification-decoration")).to_have_text("1")
            bob.press_button(name + ", 1 unread notifications")
            bob.see(prefix + "Restored", left=440, right=800)
            bob.see(prefix + "Draft", left=440, right=800)
            bob.see(prefix + "Thread", left=800)
            print(f"PASS: {name} restored the rule and {prefix}Draft. Mute suppressed both events. "
                  "Default restored an ordinary feed ID, both banners and badge 1.", flush=True)

    with sync_playwright() as driver:
        def receive(sender):
            device = capture(root / "reference", output, "--notify-replies", driver=driver,
                             on_room=lambda page: compare(page, sender))
            saved = api("pushrules/")["global"]
            bob.xdo("key", "alt+F4")
            assert bob.app.wait(timeout=15) == 0
            dm = next(iter(rooms))
            root_id = rooms[dm][3]
            offline = send(sender, dm, "OfflineReply", thread(root_id), True)
            for i in range(21):
                send(sender, dm, f"Late{i}")
            assert offline in {n["event"]["event_id"] for n in api("notifications?limit=50")["notifications"]}
            bob.start()
            bob.button_bounds("Room info: Encrypted workshop")
            assert bob.session()["session"]["device_id"] == session["device_id"]
            assert api("pushrules/")["global"] == saved
            capture(root / "reference", output, "--notify-replies", resume_device=device, driver=driver,
                    on_room=lambda page: restored(page, sender))
        capture(root / "sender", output / "sender", "--reply-sender", driver=driver, on_room=receive)

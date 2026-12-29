"""Change Bob's membership while his desktop still shows the reviewed action."""
import json
from threading import Event
from urllib.parse import quote, unquote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy
from unban_permissions_journey import post


def path(room):
    return "rooms/" + quote(room, safe="") + "/"


def run(app, alice, server, workshop, until, cleanup, owner):
    pause, held, release = Event(), Event(), Event()
    reinvite = Event()
    pause_member, profile_sync, processed = Event(), Event(), Event()
    leaves, forgets, reads = [], [], []
    synced = {"alice": set(), "bob": set()}

    def delivered(name, reply):
        joined = reply.get("rooms", {}).get("join", {})
        timeline = joined.get(workshop, {}).get("timeline", {})
        synced[name].update(e["event_id"] for e in timeline.get("events", []))

    def intercept(path, body):
        if path.endswith("/sync") and profile_sync.is_set():
            processed.set()
        if path.endswith("/leave"):
            leaves.append(unquote(path.split("/")[-2]))
        if path.endswith("/forget"):
            forgets.append(unquote(path.split("/")[-2]))
        if path.endswith("/sync") or "/state/m.room.member/" in path:
            reads.append(path)

    def hold_next_sync(path, status):
        if pause_member.is_set() and "/state/m.room.member/" in path and status == 200:
            pause_member.clear()
            held.set()
            assert release.wait(12)
        # Leave the separate membership read free to reach Synapse.
        if path.endswith("/sync") and status == 200 and pause.is_set():
            pause.clear()
            held.set()
            assert release.wait(25)
        elif path.endswith("/sync") and status == 200 and reinvite.is_set():
            # The first verification response already shows the withdrawal.
            # Replace the invitation before either queued call can finish.
            reinvite.clear()
            invite(garden, "Approved")

    def observe_sync(reply):
        delivered("bob", reply)
        if "BirchBob" in json.dumps(reply.get("rooms", {}).get("join", {})):
            profile_sync.set()

    proxy = matrix_proxy(server, cleanup, intercept, before_reply=hold_next_sync, edit_sync=observe_sync)
    cleanup.callback(release.set)
    alice.login(server=matrix_proxy(server, cleanup, lambda *_: None, edit_sync=lambda r: delivered("alice", r)))
    app.login(server=proxy)
    peer = post(server, "login", {"type": "m.login.password", "user": "bob", "password": "chatrix-test-password"})
    user = peer["user_id"]
    assert app.session()["session"]["device_id"] != peer["device_id"]

    def member(room):
        return matrix(server, owner, path(room) + "state/m.room.member/" + quote(user, safe="") + "?format=event")

    def invite(room, reason):
        post(server, path(room) + "invite", {"user_id": user, "reason": reason}, owner)

    def select(name, room):
        # A rejoined room can have a changing unread count in its row label.
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", name)
        app.press_button("Open " + name)
        until(name + " selected", lambda: app.selected() == room)
        app.button_bounds("Room info: " + name)

    def directory(name, room):
        app.press_button("Back to rooms")
        select(name, room)
        if "Leave room" in json.loads(app.accessible_controls()):
            app.press_button("Close")
            until("Room info closed", lambda: "Leave room" not in json.loads(app.accessible_controls()))
        app.open_directory()

    def stale(room, button, change, expected):
        app.button_bounds(button)
        before = (list(leaves), list(forgets))
        held.clear()
        release.clear()
        pause.set()
        try:
            change()
            assert held.wait(10)
            replacement = member(room)
            assert replacement["content"]["membership"] == expected
            reads.clear()
            app.press_button(button)

            def rejected():
                text = app.accessible_controls("--status")
                if button == "Confirm leave room":
                    # In the private workshop /state returns 403 after Bob leaves.
                    return any("/state/m.room.member/" in r for r in reads) and "Could not verify membership" in text
                return any(r.endswith("/sync") for r in reads) and "Membership changed" in text

            until("stale " + button, rejected, 12)
            assert (leaves, forgets) == before and member(room)["event_id"] == replacement["event_id"]
            print(f"PASS: delayed sync, {button} sent no leave and kept Synapse's {expected} event.", flush=True)
        finally:
            release.set()

    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    dm = app.selected()
    app.type_message("OrchidDraft")
    app.check_focused_text("OrchidDraft")
    select("Encrypted workshop", workshop)
    app.press_button("Back to room info")
    app.press_button("Report room")
    app.click("Reason", left=800)
    app.xdo("type", "Review")
    app.press_button("Leave room: off")
    app.press_button("Send report")

    def replace(reason):
        post(server, path(workshop) + "leave", {}, peer)
        invite(workshop, reason)

    stale(workshop, "Confirm leave room", lambda: replace("First"), "invite")
    app.press_button("Invitation to Encrypted workshop")
    app.press_button("Decline")
    first = member(workshop)
    stale(workshop, "Confirm decline", lambda: replace("Second"), "invite")
    replacement = member(workshop)
    assert replacement["event_id"] != first["event_id"] and replacement["content"]["reason"] == "Second"
    app.press_button("Back to rooms")
    # Wait for the desktop to sync past the replacement before reviewing
    # another invitation with exactly the same title.
    birch = post(server, "createRoom", {"name": "Birch", "preset": "public_chat"}, owner)["room_id"]
    post(server, "join/" + quote(birch, safe=""), {}, peer)
    app.button_bounds("Birch")
    app.press_button("Invitation to Encrypted workshop")
    app.press_button("Decline")
    stale(workshop, "Confirm decline", lambda: post(server, "join/" + quote(workshop, safe=""), {}, peer), "join")
    directory("Encrypted workshop", workshop)
    app.press_button("Leave room")
    app.button_bounds("Confirm leave room")
    replace("Third")
    app.button_bounds("Decline")
    assert "Confirm decline" not in json.loads(app.accessible_controls()) and not leaves
    app.press_button("Decline")
    assert member(workshop)["content"]["membership"] == "invite"
    app.press_button("Confirm decline")
    until("fresh decline", lambda: member(workshop)["content"]["membership"] == "leave")
    assert leaves == [workshop]
    print("PASS: the directory reset Leave after reinvitation. A fresh Decline and confirmation rejected only that invite.", flush=True)

    garden = post(server, "createRoom", {"name": "Garden", "initial_state": [
        {"type": "m.room.join_rules", "state_key": "", "content": {"join_rule": "knock"}}]}, owner)["room_id"]
    knock = "knock/" + quote(garden, safe="")
    post(server, knock, {}, peer)
    app.press_button("Withdraw request")
    stale(garden, "Confirm withdraw request", lambda: invite(garden, "Approved"), "invite")
    app.button_bounds("Decline")

    first = member(garden)
    personal = app.config / "mods/decline-check"
    personal.mkdir()
    (personal / "main.js").write_text("""
import { View, div } from "gpui-kit";
import { Button, v_flex } from "gpui-base";
import { leaveRoom, otherRooms, rooms, setFavourite } from "chatrix";
export default class Probe extends View {
  render() {
    const room = otherRooms().find(r => r.name === "Garden" && r.membership === "invited" && r.leaveVersion);
    return v_flex().size_full()
      .when(!!room, el => el.child(Button.new("both").h(36).accessibility_label("Decline twice")
        .child("Decline twice").on_click((_, cx) => cx.spawn(async cx => {
          const results = await Promise.allSettled([leaveRoom(room.id), leaveRoom(room.id, room.leaveVersion)]);
          const rejected = results.every(r => r.status === "rejected" && String(r.reason).includes("Membership changed"));
          await setFavourite(rooms().find(r => r.name === "Birch").id, true);
          this.rejected = rejected && otherRooms().some(r => r.id === room.id && r.leaveVersion === null);
          cx.notify();
        }))))
      .when(!!this.rejected, el => el.child(div().role("status").accessibility_label("Both declines rejected")));
  }
}
""")
    layout = app.config / "layout.json"
    original = layout.read_text()
    layout.write_text(original.replace('"mod":"rooms"', '"mod":"decline-check"'))
    app.button_bounds("Decline twice")
    held.clear()
    release.clear()
    pause.set()
    try:
        post(server, path(garden) + "leave", {}, peer)
        assert held.wait(10)
        assert member(garden)["content"]["membership"] == "leave"
        reads.clear()
        reinvite.set()
        app.press_button("Decline twice")
        until("both queued declines rejected", lambda: "Both declines rejected" in app.accessible_controls("--status"), 12)
        replacement = member(garden)
        assert replacement["event_id"] != first["event_id"] and replacement["content"] == first["content"]
        assert replacement["sender"] == first["sender"]
        assert sum(r.endswith("/sync") for r in reads) == 1 and garden not in leaves
        print("PASS: one verification saw a withdrawal. Both queued declines preserved the identical Garden reinvitation. Favouriting Birch kept decline disabled until sync.", flush=True)
    finally:
        release.set()
        layout.write_text(original)

    app.press_button("Decline")
    app.press_button("Confirm decline")
    until("declined approval", lambda: member(garden)["content"]["membership"] == "leave")
    until("approval removed", lambda: "Decline" not in json.loads(app.accessible_controls()))
    post(server, knock, {}, peer)
    app.press_button("Withdraw request")
    assert member(garden)["content"]["membership"] == "knock"
    app.press_button("Confirm withdraw request")
    until("fresh withdrawal", lambda: member(garden)["content"]["membership"] == "leave")
    assert leaves == [workshop, garden, garden]
    print("PASS: fresh Decline and Withdraw each changed only the reviewed Garden membership to leave.", flush=True)

    directory("Birch", birch)
    app.press_button("Leave room")
    # Reverse the race: the joined preflight has an old 200 response while
    # the desktop receives a new membership through ordinary sync.
    original = member(birch)
    held.clear()
    release.clear()
    pause_member.set()
    try:
        app.press_button("Confirm leave room")
        assert held.wait(5)
        matrix(server, peer, path(birch) + "state/m.room.member/" + quote(user, safe=""),
               {**original["content"], "displayname": "BirchBob"})
        replacement = member(birch)
        assert replacement["event_id"] != original["event_id"]
        assert processed.wait(5)
    finally:
        release.set()
    until("stale joined read", lambda: "Membership changed" in app.accessible_controls("--status"))
    assert birch not in leaves and member(birch)["event_id"] == replacement["event_id"]
    print("PASS: delayed joined verification preserved the member event received through sync in Birch.", flush=True)
    app.press_button("Leave room")
    assert member(birch)["content"]["membership"] == "join"
    app.press_button("Confirm leave room")
    until("left Birch", lambda: member(birch)["content"]["membership"] == "leave")
    assert leaves == [workshop, garden, garden, birch]
    print("PASS: the directory left Birch once after explicit confirmation.", flush=True)

    app.press_button("Back to rooms")
    invite(workshop, "Return")
    app.button_bounds("Invitation to Encrypted workshop")
    post(server, "join/" + quote(workshop, safe=""), {}, peer)
    joined = member(workshop)
    assert joined["content"]["membership"] == "join"
    until("desktop processed the join", lambda: "Invitation to Encrypted workshop" not in json.loads(app.accessible_controls()))
    select("Encrypted workshop", workshop)
    check_delivery(alice, app, server, workshop, until, synced)
    select("Workshop DM", dm)
    app.type_message("")
    app.check_focused_text("OrchidDraft")
    assert member(workshop)["event_id"] == joined["event_id"]
    assert all(member(room)["content"]["membership"] == "leave" for room in (garden, birch))
    assert leaves == [workshop, garden, garden, birch] and forgets == [workshop, garden]
    print("PASS: only four confirmed leaves and two automatic forgets. Bob rejoined the workshop, "
          "Garden and Birch stayed left and Workshop DM kept OrchidDraft.", flush=True)


def check_delivery(alice, bob, server, room, until, synced):
    """Keep both timelines open. Match remote events, not just local echoes or room previews."""
    for desktop in (alice, bob):
        assert desktop.selected() == room
        probe = desktop.config / "mods/delivery"
        probe.mkdir()
        (probe / "main.js").write_text("""
import { View, div } from "gpui-kit";
import { rooms, selectedRoom, timelineLength, timelineItem, threadConversation } from "chatrix";
export default class Delivery extends View {
  render() {
    const room = [], thread = threadConversation();
    for (let i = 0; i < timelineLength(); i++) room.push(timelineItem(i));
    const events = rows => rows.filter(r => r?.eventId).map(r => [r.eventId, r.body, r.edited]);
    return div().role("status").accessibility_label("Delivery " + JSON.stringify({
      room: events(room), thread: events(thread?.rows ?? []), root: thread?.root,
      preview: rooms().find(r => r.id === selectedRoom())?.preview
    }));
  }
}
""")
        layout = desktop.config / "layout.json"
        layout.write_text(layout.read_text().replace('"mod":"spaces"', '"mod":"delivery"'))

    def snapshot(desktop):
        statuses = json.loads(desktop.accessible_controls("--status"))
        return next((json.loads(s[9:]) for s in statuses if s.startswith("Delivery ")), {})

    def both(panel, body, event=None, edited=False):
        for desktop in (alice, bob):
            def matches():
                rows = snapshot(desktop).get(panel, [])
                found = [i for i, text, changed in rows if text == body and changed == edited
                         and (event is None or i == event)]
                return len(found) == 1 and found[0]
            event = until(f"{desktop.name} {panel}: {body}", matches)
        return event

    alice.send("Willow")
    root = both("room", "Willow")
    for desktop in (alice, bob):
        until(desktop.name + " preview updated to Willow", lambda: snapshot(desktop).get("preview") == "Willow")
        row = desktop.see("Willow", left=440)
        desktop.xdo("mousemove", "--window", desktop.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
        desktop.press_button("Reply in thread")
        until(desktop.name + " opened Willow", lambda: snapshot(desktop).get("root") == root)

    def send(desktop, panel, text):
        desktop.type_message(text, left=800 if panel == "thread" else 440)
        desktop.xdo("key", "Return")
        return both(panel, text)

    expected = {root}
    for sender, panel, original, edited, follow in (
        (bob, "room", "Cedar", "Maple", "Birchwood"),
        (alice, "thread", "Laurel", "Hazel", "Juniper"),
    ):
        event = send(sender, panel, original)
        sender.type_message("", left=800 if panel == "thread" else 440)
        sender.xdo("key", "Up")
        sender.button_bounds("Confirm Edit")
        sender.check_focused_text(original)
        sender.xdo("type", edited)
        sender.press_button("Confirm Edit")
        both(panel, edited, event, edited=True)
        session = sender.session()["session"]
        delete = matrix(server, session, path(room) + "redact/" + quote(event, safe="") + "/" + panel, {})
        if panel == "room":
            both(panel, "Message removed", event)
        else:
            # Redacted replies drop out of the thread. Require the original
            # root to remain visible rather than accepting an empty panel.
            for desktop in (alice, bob):
                until(desktop.name + " kept only Willow", lambda:
                      snapshot(desktop).get("thread") == [[root, "Willow", False]])
        receiver = alice if sender == bob else bob
        later = send(receiver, panel, follow)
        if panel == "thread":
            for desktop in (alice, bob):
                current = snapshot(desktop)
                assert current["root"] == root
                assert current["thread"] == [[root, "Willow", False], [later, follow, False]]
        expected.update((event, delete["event_id"], later))
        print(f"PASS: both desktops saw {panel} {event}: {original}, {edited}, removal and {follow}.", flush=True)

    events = matrix(server, alice.session()["session"], path(room) + "messages?dir=b&limit=50")["chunk"]
    encrypted = {e["event_id"] for e in events if e["type"] == "m.room.encrypted"}
    assert len(encrypted) == 7, encrypted  # root, two originals, two edits and two later sends
    expected.update(encrypted)
    assert len(expected) == 9
    for desktop in (alice, bob):
        until(desktop.name + " synced all nine events", lambda: expected <= synced[desktop.name])
    print("PASS: both /sync streams delivered all seven encrypted events and both redactions.", flush=True)

"""Change Bob's membership while his desktop still shows the reviewed action."""
import json
from threading import Event
from urllib.parse import quote, unquote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy
from unban_permissions_journey import post


def run(app, server, workshop, until, cleanup, owner):
    pause, held, release = Event(), Event(), Event()
    reinvite = Event()
    pause_member, profile_sync, processed = Event(), Event(), Event()
    leaves, reads = [], []

    def intercept(path, body):
        if path.endswith("/sync") and profile_sync.is_set():
            processed.set()
        if path.endswith("/leave"):
            leaves.append(unquote(path.split("/")[-2]))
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
        if "BirchBob" in json.dumps(reply.get("rooms", {}).get("join", {})):
            profile_sync.set()

    proxy = matrix_proxy(server, cleanup, intercept, before_reply=hold_next_sync, edit_sync=observe_sync)
    cleanup.callback(release.set)
    app.login(server=proxy)
    peer = post(server, "login", {"type": "m.login.password", "user": "bob", "password": "chatrix-test-password"})
    user = peer["user_id"]
    assert app.session()["session"]["device_id"] != peer["device_id"]

    def path(room):
        return "rooms/" + quote(room, safe="") + "/"

    def member(room):
        return matrix(server, owner, path(room) + "state/m.room.member/" + quote(user, safe="") + "?format=event")

    def invite(room, reason):
        post(server, path(room) + "invite", {"user_id": user, "reason": reason}, owner)

    def directory(name, room):
        # A rejoined room can have a changing unread count in its row label.
        app.press_button("Back to rooms")
        app.xdo("key", "ctrl+k")
        app.button_bounds("Close room switcher")
        app.xdo("type", name)
        app.press_button("Open " + name)
        until(name + " selected", lambda: app.selected() == room)
        app.button_bounds("Room info: " + name)
        if "Leave room" in json.loads(app.accessible_controls()):
            app.press_button("Close")
            until("Room info closed", lambda: "Leave room" not in json.loads(app.accessible_controls()))
        app.open_directory()

    def stale(room, button, change, expected):
        app.button_bounds(button)
        before = list(leaves)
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
            assert leaves == before and member(room)["event_id"] == replacement["event_id"]
            print(f"PASS: delayed sync, {button} sent no leave and kept Synapse's {expected} event.", flush=True)
        finally:
            release.set()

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

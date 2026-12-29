"""Compare Invite users in Garden and Lab on Bob's two devices."""
import json
import runpy
from urllib.parse import quote

from playwright.sync_api import expect

from devtools_journey import matrix
from invite_level_actions import InviteProxy, check_drafts, invitations, start_drafts
from permission_defaults_journey import (
    BOB, OUTPUT, buttons, open_element_roles, open_roles, pair, review, row,
)
from role_order_journey import state
from unban_permissions_journey import POWER, post


LABEL = "Invite people"


def field(page, value):
    role = "combobox" if value == 0 else "spinbutton"
    control = page.get_by_role(role, name="Invite users", exact=True)
    expect(control).to_have_value(str(value))
    return control


def check(page, bob, value):
    bob.button_bounds(row(LABEL, value))
    expect(field(page, value)).to_be_enabled()
    expect(page.get_by_role("spinbutton", name="Remove users", exact=True)).to_have_value("75")
    assert row("Remove users", 75) in json.loads(bob.accessible_controls("--status"))


def open_both(page, bob, target, space, value):
    open_element_roles(page, target, space)
    open_roles(bob, space)
    bob.press_button("Permission levels")
    check(page, bob, value)


def close_both(page, bob):
    page.get_by_role("button", name="Close dialog", exact=True).click()
    bob.press_button("Back to chat")


def run(alice, bob, server, root, until):
    alice.login()
    proxy = InviteProxy(server, bob.cleanup)
    writes = proxy.writes
    bob.login(server=proxy.url)
    assert bob.run("fc-match", "-f", "%{family}", "Noto Sans").stdout == "Noto Sans"
    owner, member = (app.session()["session"] for app in (alice, bob))
    lab, = [r for r in matrix(server, owner, "joined_rooms")["joined_rooms"]
            if matrix(server, owner, state(r) + "m.room.create").get("type") == "m.space"]
    room = post(server, "createRoom", {"name": "Garden", "room_version": "11"}, owner)["room_id"]
    targets = [(room, False), (lab, True)]
    for target, space in targets:
        rid = quote(target, safe="")
        post(server, "rooms/" + rid + "/invite", {"user_id": BOB}, owner)
        post(server, "join/" + rid, {}, member)
        path = state(target) + POWER
        levels = matrix(server, owner, path)
        levels.pop("invite", None)
        levels["users"][BOB] = 50
        levels["events"].update({POWER: 50, "org.example.flower": 42})
        levels.update({"kick": 75, "org.example.keep": {"tags": ["lime"]}})
        matrix(server, owner, path, levels)
    bob.xdo("key", "ctrl+k")
    bob.button_bounds("Close room switcher")
    bob.xdo("type", "Garden")
    bob.press_button("Open Garden")
    bob.button_bounds("Room info: Garden")
    start_drafts(bob, server, owner, room)

    final = {}

    def compare(page):
        version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
        assert version.lstrip("v") == "1.12.25", version
        print(f"Element Desktop {version}, Chatrix and Synapse: Invite users", flush=True)
        for target, space in targets:
            final[target] = exercise(page, bob, target, space, server, owner, proxy, until)

    def restored(page):
        for target, space in targets:
            name = "Lab" if space else "Garden"
            path = state(target) + POWER
            open_both(page, bob, target, space, 41)
            assert matrix(server, owner, path + "?format=event")["event_id"] == final[target]["event_id"]
            assert not writes
            field(page, 41).scroll_into_view_if_needed()
            pair(page, bob, f"invite-{name}-restart")
            response = element_edit(page, 41, 0)
            reset = {**final[target]["content"], "invite": 0}
            assert response.ok and matrix(server, owner, path) == reset
            check(page, bob, 0)
            review(bob, LABEL, 0, 29)
            bob.press_button("Confirm change")
            check(page, bob, 29)
            assert writes == [{**reset, "invite": 29}]
            writes.clear()
            close_both(page, bob)
            try:
                invitations(page, bob, target, space, server, owner, proxy, until)
            except Exception:
                page.screenshot(path=str(OUTPUT / "element-invitation-failure.png"))
                raise
            open_both(page, bob, target, space, 29)
            del reset["invite"]
            matrix(server, owner, path, reset)
            check(page, bob, 0)
            assert matrix(server, owner, path) == reset
            close_both(page, bob)
            print(f"PASS: {name}: both devices restored 41. Element saved explicit 0. "
                  "Owner removal after Chatrix saved 29 restored 0 with kick still 75.", flush=True)

    capture = runpy.run_path("scripts/capture-element.py")["capture"]
    profile = root / "reference"
    profile.mkdir()
    try:
        device = capture(profile, OUTPUT, "--invite-level", on_room=compare)
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        bob.start()
        bob.button_bounds("Room info: Garden")
        assert bob.session()["session"]["device_id"] == member["device_id"]
        capture(profile, OUTPUT, "--invite-level", resume_device=device, on_room=restored)
        check_drafts(bob, room)
    except Exception:
        print(bob.accessible_controls("--text"), flush=True)
        bob.run("import", "-window", bob.window, str(OUTPUT / "bob-failure.png"))
        raise


def element_edit(page, old, new):
    control = field(page, old)
    with page.expect_response(lambda r: r.request.method == "PUT" and "/state/" + POWER in r.url) as put:
        control.fill(str(new))
        control.press("Enter")
    return put.value


def exercise(page, bob, target, space, server, owner, proxy, until):
    sync, release, writes = proxy.sync, proxy.release, proxy.writes
    name = "Lab" if space else "Garden"
    path = state(target) + POWER

    def saved():
        return matrix(server, owner, path + "?format=event")

    def put(levels):
        return matrix(server, owner, path, levels)["event_id"]

    first = saved()
    open_both(page, bob, target, space, 0)
    field(page, 0).scroll_into_view_if_needed()
    pair(page, bob, f"invite-{name}-default")
    review(bob, LABEL, 0, 39)
    bob.press_button("Cancel")
    bob.press_button("Back to permissions")
    assert not writes and saved()["event_id"] == first["event_id"] and "invite" not in first["content"]
    review(bob, LABEL, 0, 39)
    bob.press_button("Confirm change")
    check(page, bob, 39)
    current = {**first["content"], "invite": 39}
    assert writes == [current] and saved()["content"] == current
    writes.clear()
    close_both(page, bob)
    open_both(page, bob, target, space, 39)
    print(f"PASS: {name}: absent invite showed 0. Cancel kept the event. "
          "Chatrix changed only invite. Both reopened at 39.", flush=True)

    def demote():
        return put({**current, "users": {**current["users"], BOB: 49}})

    def intercept(route):
        nonlocal revoked
        assert route.request.method == "PUT"
        revoked = demote()
        route.continue_()

    revoked = None
    page.route(lambda url: "/state/" + POWER in url, intercept, times=1)
    failed = element_edit(page, 39, 37)
    assert failed.status == 403 and failed.json()["errcode"] == "M_FORBIDDEN"
    page.get_by_role("button", name="OK", exact=True).click()
    expect(field(page, 39)).to_be_disabled()
    assert saved()["event_id"] == revoked
    put(current)
    check(page, bob, 39)
    response = element_edit(page, 39, 37)
    assert response.ok, response.json()
    result = saved()
    assert result["event_id"] == response.json()["event_id"] and result["sender"] == BOB
    # Element 1.12.25 also writes missing event selectors at their previous defaults.
    expected = {**current, "invite": 37, "events": current["events"].copy()}
    for key in ("m.room.topic", "m.room.pinned_events", "m.space.child", "im.vector.modular.widgets",
                "org.matrix.msc3401.call", "org.matrix.msc3401.call.member", "m.reaction", "m.room.redaction"):
        expected["events"].setdefault(key, 0 if key in ("m.reaction", "m.room.redaction") else 50)
    assert result["content"] == response.request.post_data_json == expected, result["content"]
    check(page, bob, 37)
    print(f"PASS: {name}: Element rolled back to 39 on 403. Retry saved 37. Added defaults:",
          sorted(expected["events"].keys() - current["events"].keys()), flush=True)
    current = expected

    for stage in ("live", "stale", "in flight"):
        review(bob, LABEL, 37, 41)
        if stage != "live":
            sync.clear()
        try:
            if stage == "in flight":
                release.clear()
                bob.press_button("Confirm change")
                until("held Chatrix PUT", lambda: writes)
            revoked = demote()
            expect(field(page, 37)).to_be_disabled()
            if stage == "stale":
                bob.press_button("Confirm change")
                until("stale review", lambda: "review the permission again" in bob.accessible_controls("--status"))
            if stage == "in flight":
                release.set()
                until("rejected save", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"))
            if stage != "live":
                bob.press_button("Refresh")
            until("read-only 37", lambda: row(LABEL, 37) in json.loads(bob.accessible_controls("--status")))
            assert "Confirm change" not in buttons(bob) and saved()["event_id"] == revoked
            assert writes == ([{**current, "invite": 41}] if stage == "in flight" else [])
            writes.clear()
        finally:
            release.set()
            sync.set()
        put(current)
        check(page, bob, 37)
    review(bob, LABEL, 37, 41)
    current["org.example.keep"]["tags"].append("mint")
    put(current)
    bob.press_button("Confirm change")
    check(page, bob, 41)
    result = saved()
    assert writes == [{**current, "invite": 41}] and result["content"] == writes[0] and result["sender"] == BOB
    writes.clear()
    close_both(page, bob)
    print(f"PASS: {name}: live and delayed revocation sent no PUT. In-flight 403 kept 37. "
          f"Fresh review saved 41 once with newer tags, event {result['event_id']}.", flush=True)
    return result

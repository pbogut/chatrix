"""Change existing listings as Bob and check Synapse independently as Alice."""
import json
import os
import subprocess
from threading import Event
from urllib.parse import quote, unquote

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def element(page, server, session, workshop, shot):
    from playwright.sync_api import expect

    page.evaluate("window.mxSettingsStore.setValue('feature_ask_to_join', null, 'device', true)")
    listing = "directory/list/room/" + quote(workshop, safe="")
    matrix(server, session, listing, {"visibility": "public"})
    page.get_by_role("button", name="Open room settings").click()
    publish = page.get_by_role("switch", name="Publish this room")
    expect(publish).to_be_checked()
    expect(publish).to_be_enabled()
    publish.click()
    expect(publish).not_to_be_checked()
    expect(publish).to_be_disabled()
    assert matrix(server, session, listing)["visibility"] == "private"
    shot("invite-unlisted")
    for kind in ("room", "space"):
        if kind == "space":
            page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
            page.get_by_role("menuitem", name="Settings", exact=True).click()
        page.get_by_role("tab", name="Security & Privacy").click()
        visible = page.get_by_role("checkbox", name=f"Make this {kind} visible in the public room directory.")
        expect(visible).to_be_disabled()
        with page.expect_response(lambda r: r.request.method == "GET" and "/directory/list/room/" in r.url):
            page.get_by_text("Ask to join", exact=True).click()
        expect(visible).to_be_enabled()
        visible.click()
        expect(visible).to_be_checked()
        shot(f"listed-knock-{kind}")
        visible.click()
        expect(visible).not_to_be_checked()
        if kind == "space":
            page.get_by_text("Anyone", exact=True).click()
            expect(visible).to_be_disabled()
            publish.click()
            expect(publish).to_be_checked()
            shot("public-space-directory")
            publish.click()
            expect(publish).not_to_be_checked()
        with page.expect_response(lambda r: r.request.method == "PUT" and "/state/m.room.join_rules" in r.url):
            page.get_by_text("Invite only", exact=True).click()
        page.keyboard.press("Escape")
    print("PASS: Element unlisted an invite-only room and disabled Publish. Ask to join enabled both checkboxes. Anyone enabled the space's Publish switch.", flush=True)


def run(desktop, server, workshop, until, cleanup, owner):
    writes = []
    checking_power = Event()
    hold_power = False
    release = Event()
    release.set()
    resume_sync = Event()
    resume_sync.set()

    def delay_sync(_):
        assert resume_sync.wait(45)

    def intercept(path, body):
        if path == "/_matrix/client/versions":
            return 200, {"versions": ["v1.3"], "unstable_features": {"org.matrix.msc3827.stable": True}}
        if hold_power and path.rstrip("/").endswith("/state/m.room.power_levels"):
            checking_power.set()
            assert release.wait(45)
        if "/directory/list/room/" in path and body:
            writes.append((unquote(path.split("/")[-1]), json.loads(body)["visibility"]))
            assert release.wait(45)

    app = desktop("bob")
    app.login(server=matrix_proxy(server, cleanup, intercept, edit_sync=delay_sync))
    cleanup.callback(release.set)
    cleanup.callback(resume_sync.set)
    app.type_message("DahliaDraft")
    app.press_button("Lab")
    app.button_bounds("Open space menu")
    session = app.session()
    selection = app.data / session["store"] / "selection.json"
    lab = until("Lab selected", lambda: (s := json.loads(selection.read_text())["space"]).startswith("!") and s)

    def api(path, value=None):
        return matrix(server, owner, path, value)

    def buttons():
        return set(json.loads(app.accessible_controls()))

    def status(text):
        until(text, lambda: text in json.loads(app.accessible_controls("--status")))

    def powers(canonical, join):
        levels = api(room + "/state/m.room.power_levels")
        levels["events"].update({"m.room.topic": 0, "m.room.canonical_alias": canonical, "m.room.join_rules": join})
        api(room + "/state/m.room.power_levels/", levels)

    def event_ids(room_id):
        return {e["type"]: e["event_id"] for e in api("rooms/" + quote(room_id, safe="") + "/state")
                if e["type"] in ("m.room.join_rules", "m.room.canonical_alias")}

    def stored(room_id, alias, events, visibility):
        path = quote(room_id, safe="")
        assert api("directory/list/room/" + path)["visibility"] == visibility
        assert event_ids(room_id) == events
        assert api("rooms/" + path + "/aliases")["aliases"] == [alias]
        assert api("directory/room/" + quote(alias, safe=""))["room_id"] == room_id

    def listing(visibility):
        status("Listed in the public directory" if visibility == "public" else "Not listed in the public directory")
        stored(target, alias, events, visibility)

    def read_only():
        status("You need permission to change the main address to edit this listing.")
        assert {"Confirm unlisting", "Unpublish", "Publish"}.isdisjoint(buttons())

    def denied(action, requested, saved):
        # Revoke after Chatrix checks power, before Synapse receives the PUT.
        release.clear()
        before = len(writes)
        app.press_button(action)
        until("directory PUT", lambda: len(writes) > before)
        assert writes[before:] == [(target, requested)]
        assert app.accessible_controls("--can-press", "Refresh listing").strip() == "false"
        powers(canonical=50, join=0)
        release.set()
        until("server rejection", lambda: "moderator" in app.accessible_controls("--status"))
        read_only()
        listing(saved)
        powers(canonical=0, join=50)

    def access(target):
        if target == lab:
            app.space_menu("Space settings")
            app.press_button("Visibility")
        else:
            app.press_button("Open room settings")
            app.press_button("Security & Privacy")

    def chat():
        app.press_button("Back to chat")
        app.type_message("")
        app.check_focused_text("DahliaDraft")
        assert app.selected() == workshop and json.loads(selection.read_text())["space"] == lab

    lab_alias = "#lab:chatrix.test"
    for target, alias in [(workshop, "#dahlia:chatrix.test"), (lab, lab_alias)]:
        path = quote(target, safe="")
        room = "rooms/" + path
        api("directory/room/" + quote(alias, safe=""), {"room_id": target})
        api(room + "/state/m.room.canonical_alias/", {"alias": alias})
        if target == workshop:
            powers(canonical=0, join=50)
            api("directory/list/room/" + path, {"visibility": "public"})
            assert api(room + "/state/m.room.join_rules")["join_rule"] == "invite"
            events = event_ids(target)
            app.press_button("Open room settings")
            app.press_button("Room directory")
            listing("public")
            app.press_button("Unpublish")
            app.press_button("Cancel")
            listing("public")
            app.press_button("Unpublish")
            app.button_bounds("Confirm unlisting")
            powers(canonical=50, join=0)
            read_only()
            listing("public")
            powers(canonical=0, join=50)
            app.press_button("Unpublish")

            # Revoke while Rust fetches the latest power levels, before the PUT.
            hold_power = True
            release.clear()
            app.press_button("Confirm unlisting")
            assert checking_power.wait(10)
            powers(canonical=50, join=0)
            hold_power = False
            release.set()
            until("Rust rejection", lambda: "prevents directory changes" in app.accessible_controls("--status"))
            read_only()
            listing("public")
            assert not writes
            powers(canonical=0, join=50)
            app.press_button("Unpublish")
            denied("Confirm unlisting", "private", "public")
            app.press_button("Unpublish")
            app.press_button("Confirm unlisting")
            listing("private")
            status("Invite-only rooms cannot be published.")
            assert {"Publish", "Unpublish"}.isdisjoint(buttons())
            assert writes == [(workshop, "private")] * 2
            chat()
            print("PASS: Cancel and revocation dismissed unlisting. Rust blocked a stale confirmation before PUT. Synapse denied the next. Retry unlisted the invite-only workshop.", flush=True)

        powers(canonical=50, join=0)
        api(room + "/state/m.room.join_rules/", {"join_rule": "knock"})
        events = event_ids(target)
        access(target)
        status("Who can join · knock")
        app.button_bounds("Anyone can join")
        app.press_button("Room directory")
        listing("private")
        read_only()
        powers(canonical=0, join=50)
        app.button_bounds("Publish")

        # Switch to invite-only before Bob's sync delivers the new rule.
        resume_sync.clear()
        api(room + "/state/m.room.join_rules/", {"join_rule": "invite"})
        events = event_ids(target)
        before = len(writes)
        app.press_button("Publish")
        until("stale Publish result", lambda: "Unpublish" in buttons()
              or "invite-only" in app.accessible_controls("--status").lower())
        assert len(writes) == before, (writes[before:], api("directory/list/room/" + path))
        listing("private")
        resume_sync.set()
        status("This access rule no longer offers directory settings.")
        assert "Publish" not in buttons()
        api(room + "/state/m.room.join_rules/", {"join_rule": "knock"})
        events = event_ids(target)
        denied("Publish", "public", "private")
        app.press_button("Publish")
        listing("public")
        app.press_button("Back to Visibility" if target == lab else "Back to Security & Privacy")
        status("Who can join · knock")
        assert {"Anyone can join", "Invitation only"}.isdisjoint(buttons())
        chat()
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.see("DahliaDraft", left=440)
        assert app.session()["session"]["device_id"] == session["session"]["device_id"]
        if target == lab:
            access(target)
        else:
            app.press_button("Open room settings")
        app.press_button("Room directory")
        listing("public")
        app.press_button("Unpublish")
        app.press_button("Confirm unlisting")
        listing("private")
        chat()
        print(f"PASS: {alias} stayed knock through rejected publication, retry, restart and unlisting. Alice verified both event IDs, alias resolution and stored visibility. Bob kept DahliaDraft.", flush=True)

    requests = []

    def legacy(path, body):
        if path == "/_matrix/client/versions":
            return 200, {"versions": ["v1.3"]}
        if "/directory/list/room/" in path:
            requests.append(unquote(path.split("/")[-1]))

    app = desktop("alice")
    proxy = matrix_proxy(server, cleanup, legacy)
    app.login(server=proxy)
    app.press_button("Lab")
    access(lab)
    status("Who can join · knock")
    status("Your server does not support listing spaces.")
    assert "Room directory" not in buttons(), buttons()
    api("rooms/" + quote(lab, safe="") + "/state/m.room.join_rules/", {"join_rule": "public"})
    events = event_ids(lab)
    status("Who can join · public")
    status("Your server does not support listing spaces.")
    app.button_bounds("Room addresses")
    assert "Room directory" not in buttons()
    app.press_button("Back to chat")
    app.press_button("Open room settings")
    app.press_button("Room directory")
    app.button_bounds("Publish")
    # A direct command must also stop before the directory endpoint, even for the owner.
    subprocess.run(["cargo", "test", "--locked", "-p", "chatrix", "unsupported_space_listing", "--", "--ignored"],
                   env={**os.environ, "CHATRIX_TEST_SERVER": proxy, "CHATRIX_TEST_SPACE": lab}, check=True)
    assert requests == [workshop]
    stored(lab, lab_alias, events, "private")
    print("PASS: Without space support the public space kept Room addresses. Only the workshop requested a listing.", flush=True)

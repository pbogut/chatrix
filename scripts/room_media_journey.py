"""Compare personal room media controls in Element Desktop and Chatrix."""
import json
import os
import subprocess
import time
from pathlib import Path
from threading import Event
from urllib.parse import quote

from room_loading_journey import matrix_proxy
from session_record_journey import account_data


EVENT = "io.element.msc4278.media_preview_config"
TITLE = "Show media in timeline"
HIDE, SHOW, RESET = "Always hide", "Always show", "Use account setting"
VIOLET, SIENNA = (120, 63, 171), (181, 83, 46)


def login(app, server, cleanup):
    writes, release, sync = [], Event(), Event()
    sync.set()
    os.environ["CHATRIX_MEDIA_READY"] = str(app.data.parent)

    def intercept(path, body):
        if body and "/rooms/" in path and path.endswith("/account_data/" + EVENT):
            writes.append(json.loads(body))
            if len(writes) == 1:
                assert release.wait(25)
                return 403, {"errcode":"M_FORBIDDEN", "error":"Refused media setting"}

    def delay_sync(_):
        assert sync.wait(25)

    app.login(server=matrix_proxy(server, cleanup, intercept, edit_sync=delay_sync))
    cleanup.callback(release.set)
    cleanup.callback(sync.set)
    return writes, release, sync


def element(page, shot):
    from playwright.sync_api import expect

    page.keyboard.press("Escape")
    panel = page.locator(".mx_RightPanel")
    dialog = page.locator(".mx_RoomSettingsDialog")
    group = dialog.get_by_role("radiogroup", name=TITLE)
    hide, show = (group.get_by_role("radio", name=name, exact=True) for name in (HIDE, SHOW))

    def settings():
        if not panel.is_visible():
            page.get_by_role("button", name="Room info", exact=True).first.click()
        panel.get_by_role("menuitem", name="Settings").click()
        expect(group.get_by_role("radio")).to_have_count(2)
        expect(dialog.get_by_text("Hide avatars of room and inviter", exact=True)).to_have_count(0)
        expect(dialog.get_by_role("button", name=RESET, exact=True)).to_have_count(0)
        group.scroll_into_view_if_needed()
        page.mouse.move(1, 1)

    def ready(name):
        shot("room-media-" + name)
        (Path(os.environ["CHATRIX_MEDIA_READY"]) / name).touch()

    def selection(value):
        for radio, option in [(hide, "off"), (show, "on")]:
            expect(radio).to_be_checked(checked=value == option, timeout=90000)

    def choose(value, activate):
        def room_write(response):
            return (response.request.method == "PUT" and "/rooms/" in response.url
                    and response.url.endswith("/account_data/" + EVENT))
        with page.expect_response(room_write) as saved:
            activate()
        assert saved.value.ok and saved.value.request.post_data_json["media_previews"] == value
        selection(value)

    def timeline(visible):
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(page.locator(".mx_EventTile").get_by_role("button", name="Show image")).to_have_count(int(not visible))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            pixels = subprocess.run(["convert", "png:-", "-depth", "8", "rgb:-"],
                                    input=page.screenshot(), capture_output=True, check=True).stdout
            if pixels.count(bytes(SIENNA)) >= 250 and (pixels.count(bytes(VIOLET)) >= 250) == visible:
                shot("room-media-timeline-" + ("on" if visible else "off"))
                return
        raise AssertionError(f"Element did not show Sienna with Violet visible={visible}")

    settings()
    selection("private")
    ready("private")
    for value in ("off", "on"):
        selection(value)
        ready("inherited-" + value)
    first, second = hide.bounding_box(), show.bounding_box()
    print("Element room media:", first, second, flush=True)
    assert first["height"] == second["height"] == first["width"] == second["width"] == 20
    assert second["y"] - first["y"] == 34.5
    selection("off")
    timeline(False)
    settings()
    ready("hidden")
    selection("private")
    ready("reset")
    selection("on")
    timeline(True)
    settings()
    ready("shown")
    selection("private")
    choose("off", group.get_by_text(HIDE, exact=True).click)
    selection("private")
    choose("on", lambda: show.press("Space"))
    print("PASS: Element followed Chatrix's room choices and resets, then set Always hide by label and Always show with Space.", flush=True)


def run(app, bob, api, room_data, global_data, proxy, until):
    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    writes, release, sync = proxy
    server, dm = os.environ["CHATRIX_TEST_SERVER"], app.selected()
    workshop = os.environ["CHATRIX_TEST_ROOM"]
    assert workshop != dm

    def element_saw(name):
        until("Element room media " + name, (app.data.parent / name).exists)

    def settings():
        app.press_button("Open room settings")
        app.button_bounds("Room addresses")

    def selection(value, inherited=False):
        expected = [[TITLE, HIDE, value == "off"], [TITLE, SHOW, value == "on"]]
        def matches():
            rows = json.loads(app.accessible_controls("--radios"))
            if [r[:3] for r in rows] == expected:
                return [r[3:] for r in rows]
        try:
            bounds = until(f"radio selection {value}", matches, 10)
        except AssertionError:
            print("Chatrix room media:", app.accessible_controls("--radios"), app.accessible_controls("--text"), flush=True)
            raise
        buttons = json.loads(app.accessible_controls())
        assert (RESET in buttons) == (not inherited)
        assert not any("invitation avatars" in name or "In private rooms" in name for name in buttons)
        return bounds

    def focused(name):
        until("focus on " + name, lambda: name in json.loads(app.accessible_controls("--focused")), 5)

    def timeline(visible, restart=False):
        app.press_button("Back to chat")
        def matches():
            return app.swatch(SIENNA) and app.swatch(VIOLET) == visible
        until(f"Chatrix sender image with peer visible={visible}", matches)
        if restart:
            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            app.start()
            until(f"restored images with peer visible={visible}", matches)
            name = "on" if visible else "off"
            app.run("import", "-window", app.window, str(output / f"chatrix-room-media-timeline-{name}.png"))
        if not visible:
            app.see("hidden", left=440)

    def click(bounds, offset):
        x, y, _, h = bounds
        app.xdo("mousemove", "--window", app.window, x + offset, y + h // 2, "click", 1)

    account = api(global_data)
    assert account["media_previews"] == "private"
    keep = {"invite_avatars":"off", "org.example.keep":{"nested":7}}
    other = {"media_previews":"on", "org.example.keep":"workshop"}
    account_data(server, app.session()["session"], EVENT, other, room=workshop)
    api(room_data, keep)
    bob.login()
    bob.click("DM", left=70, right=438)
    until("Bob sees both senders", lambda: bob.swatch(SIENNA) and bob.swatch(VIOLET))
    session = bob.session()["session"]
    row = bob.see("DM", left=70, right=438)
    bob.xdo("mousemove", "--window", bob.window, int(row["left"]) + 4, int(row["top"]) + 3, "click", 3)
    bob.press_button("Settings for Workshop DM")
    until("member's hide action", lambda: bob.accessible_controls("--press-radio", HIDE).strip() == "pressed")
    bob.button_bounds(RESET)
    bob.press_button("Back to chat")
    until("Bob sees only his Violet", lambda: bob.swatch(VIOLET) and not bob.swatch(SIENNA))
    assert account_data(server, session, EVENT, room=dm) == {"media_previews":"off"}
    assert app.swatch(VIOLET) and app.swatch(SIENNA) and api(room_data) == keep
    settings()
    bounds = selection("private", True)
    print("Chatrix room media:", bounds, flush=True)
    assert bounds[0][0] == bounds[1][0] == 342
    assert bounds[0][2] == bounds[1][2] == 638 and 34 <= bounds[1][1] - bounds[0][1] <= 35
    app.run("import", "-window", app.window, str(output / "chatrix-room-media-private.png"))
    element_saw("private")
    app.focus_button("Room addresses")
    app.xdo("key", "Tab")
    focused(HIDE)
    app.xdo("key", "shift+Tab")
    focused("Room addresses")
    for value in ("off", "on"):
        api(global_data, {**account, "media_previews":value})
        bounds = selection(value, True)
        for option, (x, y, _, height) in zip(("off", "on"), bounds):
            green = app.color_area((18, 154, 120), f"20x{height}+{x}+{y}")
            assert (green > 200) == (option == value), (option, green)
        element_saw("inherited-" + value)
    app.xdo("key", "Tab")
    focused(SHOW)
    app.xdo("key", "space", "Up")
    focused(HIDE)
    until("pending room write", lambda: writes and "Saving media setting" in app.accessible_controls("--status"))
    tabs = json.loads(app.accessible_controls("--tabs"))
    assert [name for name, active, *_ in tabs if active] == ["General"]
    assert "Security & Privacy" in [row[0] for row in tabs]
    for action in ("Back to settings", "Back to chat", *(row[0] for row in tabs)):
        assert app.accessible_controls("--can-press", action).strip() == "false"
    app.xdo("key", "Escape", "space")
    selection("on", True)
    release.set()
    until("save refusal", lambda: "Could not save this room" in app.accessible_controls("--status"))
    selection("on", True)
    app.run("import", "-window", app.window, str(output / "chatrix-room-media-refused.png"))
    assert writes == [{**keep, "media_previews":"off"}] and api(room_data) == keep
    app.xdo("key", "space")
    selection("off")
    assert api(room_data) == {**keep, "media_previews":"off"} and api(global_data) == {**account, "media_previews":"on"}
    assert "Could not save this room" not in app.accessible_controls("--status")
    app.xdo("key", "Tab")
    focused(RESET)
    element_saw("hidden")
    api(global_data, account)
    timeline(False, restart=True)
    settings()
    selection("off")
    app.focus_button(RESET)
    app.xdo("key", "Return")
    selection("private", True)
    focused(HIDE)
    assert api(room_data) == keep
    element_saw("reset")
    timeline(True)
    print("PASS: both clients matched inherited private/off/on. A rejected room save kept On. Space retried Hide, restart kept Sienna alone, and reset restored Violet.", flush=True)

    api("rooms/" + quote(dm, safe="") + "/state/m.room.join_rules", {"join_rule":"public"})
    until("public room hides only Violet", lambda: not app.swatch(VIOLET) and app.swatch(SIENNA))
    settings()
    _, show = selection("private", True)
    click(show, 65)
    selection("on")
    app.run("import", "-window", app.window, str(output / "chatrix-room-media-shown.png"))
    assert api(room_data) == {**keep, "media_previews":"on"}
    element_saw("shown")
    timeline(True, restart=True)
    settings()
    selection("on")
    # Element chooses a new value each time it gets the reset.
    for value in ("off", "on"):
        app.press_button(RESET)
        until(f"Element saved {value} on Synapse",
              lambda: api(room_data) == {"invite_avatars":"off", "media_previews":value})
        start = time.monotonic()
        selection(value)
        print(f"Chatrix received Element {value} after {time.monotonic() - start:.2f}s", flush=True)
    timeline(True)
    settings()
    hide, _ = selection("on")
    # Keep the SDK on Show while the server accepts Hide, Show and reset.
    sync.clear()
    click(hide, 10)
    selection("off")
    assert api(room_data) == {"invite_avatars":"off", "media_previews":"off"}
    focused(HIDE)
    app.xdo("key", "Right")
    selection("on")
    assert api(room_data) == {"invite_avatars":"off", "media_previews":"on"}
    focused(SHOW)
    app.press_button(RESET)
    selection("private", True)
    assert api(room_data) == {"invite_avatars":"off"}
    timeline(False)
    sync.set()
    print("PASS: before sync resumed, Hide, Right to Show and reset matched the room data. The timeline followed reset.", flush=True)
    assert api(global_data) == account
    assert account_data(server, app.session()["session"], EVENT, room=workshop) == other
    assert account_data(server, session, EVENT, room=dm) == {"media_previews":"off"}
    assert bob.swatch(VIOLET) and not bob.swatch(SIENNA)
    print("PASS: room radios synced both ways. Both Chatrix choices kept the nested key and invite avatars. Alice's account, workshop and Bob's separate override stayed intact.", flush=True)

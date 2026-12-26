"""Interrupt real room and space General saves on a disposable Synapse."""
import json
import os
import subprocess
from pathlib import Path
from threading import Event
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

from devtools_journey import matrix
from room_loading_journey import matrix_proxy
from room_tabs_journey import SIZES


def picture(path, color):
    subprocess.run(["convert", "-size", "80x80", "xc:" + color, str(path)], check=True)
    return path


def field(path):
    path = unquote(path).rstrip("/")
    if "/media/" in path and path.endswith("/upload"):
        return "upload"
    if "/state/m.room." in path:
        key = path.split(".")[-1].rstrip(":")
        if key in ("name", "avatar", "topic"):
            return key


def element(page, server, session, shot):
    from playwright.sync_api import expect

    sample = picture(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "crocus.png", "#db6b29")
    writes = []

    def observe(request):
        if request.method in ("POST", "PUT") and (key := field(urlsplit(request.url).path)):
            writes.append(key)

    page.on("request", observe)
    for kind, failed in [("room", "avatar"), ("space", "topic")]:
        if kind == "room":
            target = os.environ["CHATRIX_TEST_ROOM"]
            page.get_by_role("button", name="Open room settings").click()
            form = page.locator(".mx_RoomProfileSettings")
            save = form.get_by_role("button", name="Save", exact=True)
            cancel = form.get_by_role("button", name="Cancel", exact=True)
        else:
            target = page.evaluate("window.mxMatrixClientPeg.get().getRooms().find(r => r.name === 'Lab').roomId")
            page.get_by_role("treeitem", name="Lab", exact=True).get_by_role("button", name="Lab").click(button="right")
            page.get_by_role("menuitem", name="Settings", exact=True).click()
            form = page.locator(".mx_SpaceBasicSettings")
            save = page.get_by_role("button", name="Save Changes", exact=True)
            cancel = page.get_by_role("button", name="Cancel", exact=True)
        state = "rooms/" + quote(target, safe="") + "/state/m.room."
        original = {key: matrix(server, session, state + key) for key in ("name", "avatar")}
        expect(form.get_by_role("textbox")).to_have_count(2)
        name, topic = form.get_by_role("textbox").all()
        name.fill("  Fern  ")
        topic.fill("Garden")
        form.locator('input[type="file"]').set_input_files(sample)
        expect(form.locator('img[src^="data:"]')).to_be_visible()
        page.route(lambda url: field(urlsplit(url).path) == failed, lambda route: route.fulfill(
            status=403, json={"errcode": "M_FORBIDDEN", "error": "Profile write refused"}), times=1)
        writes.clear()
        with page.expect_response(lambda r: r.status == 403 and failed in r.url):
            save.click()
        if kind == "room":
            expect(save).to_be_disabled()
            expect(cancel).to_be_disabled()
            assert writes == ["name", "upload", "avatar"], writes
            assert matrix(server, session, state + "avatar") == original["avatar"]
        else:
            error = page.locator(".mx_SpaceRoomView_errorText")
            expect(error).to_be_visible()
            expect(error).to_have_text("Failed to save space settings.")
            expect(save).to_be_enabled()
            expect(cancel).to_be_enabled()
            assert sorted(writes) == ["avatar", "name", "topic", "upload"], writes
            assert matrix(server, session, state + "avatar") != original["avatar"]
        saved = "Fern" if kind == "room" else "  Fern  "
        assert matrix(server, session, state + "name")["name"] == saved
        assert not any(e["type"] == "m.room.topic" and e["content"].get("topic") == "Garden"
                       for e in matrix(server, session, "rooms/" + quote(target, safe="") + "/state"))
        expect(topic).to_have_value("Garden")
        print(f"Element {kind} after failure: Save {save.bounding_box()}, Cancel {cancel.bounding_box()}", flush=True)
        shot(kind + "-partial")
        page.wait_for_function("([id, name]) => window.mxMatrixClientPeg.get().getRoom(id).name === name",
                               arg=[target, saved])
        first = writes[:]
        writes.clear()
        topic.fill("Garden corrected")
        with page.expect_response(lambda r: "/state/m.room.topic" in r.url and r.request.method == "PUT" and r.ok):
            save.click()
        if kind == "space":
            expect(save).to_be_enabled()
        print(f"Element {kind} requests: first {first}, retry {writes}", flush=True)
        assert sorted(writes) == (["avatar", "name", "topic", "upload"] if kind == "room"
                                  else ["avatar", "topic", "upload"]), writes
        assert matrix(server, session, state + "topic")["topic"] == "Garden corrected"
        page.keyboard.press("Escape")
        # Give Chatrix the same starting profile on this server.
        for key, content in {**original, "topic": {"topic": ""}}.items():
            matrix(server, session, state + key, content)


def run(app, server, workshop, root, until, owner):
    writes, urls, encrypted = [], [], []
    reject = None
    uploading, resume_upload, sync = Event(), Event(), Event()
    resume_upload.set()
    sync.set()

    def intercept(path, body):
        if body and (key := field(path)):
            writes.append(key)
            if "/state/m.room.encrypted/" in path:
                encrypted.append((key, bool(json.loads(body).get("ciphertext"))))
            elif key == "avatar":
                urls.append(json.loads(body).get("url"))
            if key == "upload":
                uploading.set()
                assert resume_upload.wait(45)
            if key == reject:
                return 403, {"errcode": "M_FORBIDDEN", "error": key + " refused"}

    def wait_sync(_):
        assert sync.wait(45)

    url = matrix_proxy(server, app.cleanup, intercept, edit_sync=wait_sync)
    app.cleanup.callback(resume_upload.set)
    app.cleanup.callback(sync.set)
    app.login(server=url)
    user = app.session()["session"]["user_id"]
    login = {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": "bob"},
             "initial_device_display_name": "Bob laptop", "password": "chatrix-test-password"}
    with urlopen(Request(server + "/_matrix/client/v3/login", json.dumps(login).encode(),
                         {"Content-Type": "application/json"})) as response:
        laptop = json.load(response)
    assert laptop["user_id"] == user and laptop["device_id"] != app.session()["session"]["device_id"]
    profile = "profile/" + quote(user, safe="")
    account = matrix(server, owner, profile)
    sample = picture(root / "crocus.png", "#db6b29")
    orange = (219, 107, 41)
    replacement = picture(root / "iris.png", "#7442c8")
    purple = (116, 66, 200)
    app.type_message("PetalDraft")
    app.press_button("Lab")
    app.button_bounds("Open space menu")
    selection = app.data / app.session()["store"] / "selection.json"
    lab = until("Lab selected", lambda: (s := json.loads(selection.read_text())["space"]).startswith("!") and s)

    def buttons():
        return json.loads(app.accessible_controls())

    def scroll_down():
        app.xdo("mousemove", "--window", app.window, 560, 580, "click", "--repeat", 12, 5)

    def general(space=False):
        if space:
            app.space_menu("Space settings")
        else:
            app.press_button("Open room settings")
        app.button_bounds("Choose picture")
        scroll_down()

    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()

    def focus(label):
        # Match the capitalized field label, not a field named in the error.
        def locate():
            for contrast in (False, True):
                for word in reversed(app.words(contrast, enlarged=True)):
                    if word["text"] == label:
                        return word
        word = until(label + " field", locate, timeout=8)
        app.xdo("mousemove", "--window", app.window, int(word["left"]) + int(word["width"]) // 2,
                int(word["top"]) + int(word["height"]) // 2 + 28, "click", 1)

    def edit(label, value):
        focus(label)
        app.xdo("key", "ctrl+a", "type", value)
        app.check_focused_text(value)

    def check(label, value):
        focus(label)
        app.check_focused_text(value)

    def pick(path, color):
        app.press_button("Choose picture")
        app.pick_file(path)
        try:
            until("picture preview", lambda: app.swatch(color))
        except AssertionError:
            print(f"{kind} preview for {path.name}:", app.accessible_controls("--status"), flush=True)
            app.run("import", "-window", app.window, Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "preview-failure.png")
            raise

    def visible(box):
        # The form shares the tab list's top and ends above the 32 px bottom inset.
        top, left, usable = next(size[2:] for size in SIZES if size[0] == width)
        x, y, w, h = box
        return w > 0 and h > 0 and left <= x <= left + usable - w and top <= y <= 740 - 32 - h

    def panel():
        # AT-SPI includes scrolled children in the pane's vertical bounds.
        # The adjacent tab list shares its viewport and doesn't overflow here.
        layout = json.loads(app.accessible_controls("--tab-layout"))
        pane, tabs = layout["General"], layout["tabs"]
        return [pane[0], tabs[1], pane[2], tabs[3]]

    def resize(to):
        nonlocal width
        width = to
        app.xdo("windowsize", "--sync", app.window, width, 740)
        left = next(size[3] for size in SIZES if size[0] == width)
        until("General resized", lambda: panel()[0] == left, 5)

    def click_action(label, *, initial=False):
        box = app.button_bounds(label)
        if initial and not visible(box):
            scroll_down()
            box = app.button_bounds(label)
        assert visible(box), (kind, width, label, box)
        x, y, w, h = box
        app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)

    def check_feedback(reason):
        frame = panel()
        top, left, usable = next(size[2:] for size in SIZES if size[0] == width)
        assert frame == [left, top, usable + 14, 740 - 32 - top], frame
        save_box, cancel_box = app.button_bounds("Save changes"), app.button_bounds("Cancel")
        statuses = json.loads(app.accessible_controls("--status"))
        messages = [s for s in statuses if "Not saved:" in s or "no longer have permission" in s]
        assert messages, statuses
        bounds = [json.loads(app.accessible_controls("--status-bounds", s)) for s in messages]
        print(f"Chatrix {kind} {width} after {reason}: Save {save_box}, Cancel {cancel_box}, "
              f"feedback {bounds}, panel {frame}, requests {writes}", flush=True)
        artifact = Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / f"{kind}-{width}-{reason}-{'-'.join(writes)}.png"
        app.run("import", "-window", app.window, str(artifact))
        assert all(visible(box) for box in [save_box, cancel_box, *bounds]), (save_box, cancel_box, bounds)
        y = max(b[1] + b[3] for b in bounds) + 8
        assert save_box == [left, y, 117, 30] and cancel_box == [left + 123, y, 64, 30]
        assert all(box[0::2] == [left, usable] for box in bounds)
        return messages

    def check_keys(*, read_only=False):
        steps = [("Tab", "Cancel"), ("shift+Tab", "Save changes")]
        if read_only:
            app.focus_button("Save changes")
        else:
            steps.insert(0, ("Tab", "Save changes"))
        for key, label in steps:
            app.xdo("key", key)
            until("focus on " + label, lambda: label in json.loads(app.accessible_controls("--focused")), 5)
            assert visible(app.button_bounds(label)), (kind, width, label)

    def save(failure=None, *, initial=False, keyboard=False):
        nonlocal reject
        reject = failure
        writes.clear()
        if keyboard:
            app.xdo("key", "Return")
        else:
            click_action("Save changes", initial=initial)
        if failure:
            until(failure + " error", lambda: failure in writes and failure + " refused" in app.accessible_controls("--status"))
            return check_feedback(failure)
        until("saved", lambda: "Save changes" not in buttons())

    def check_reflow():
        powers = read("power_levels")
        restricted = {**powers, "events": {**powers["events"], "m.room.topic": 50}}
        long_text = "Greenhouse doors open at sunrise. " * 26 + "End"
        for text, to in [("Garden", 640), (long_text, 1120), (long_text, 640)]:
            if read("topic")["topic"] != text:
                matrix(server, laptop, state + "topic", {"topic": text})
            check(topic, text)
            pick(sample, orange)
            error = save("avatar", initial=True)
            assert writes == ["upload", "avatar"], writes
            assert len(error) == 1 and error[0].startswith("Not saved: picture.")
            # Measure before any wheel, focus or retry can move the form.
            if to == 640:
                resize(640)
                assert check_feedback("resize-long" if text == long_text else "resize") == error
            if text == long_text:
                matrix(server, owner, state + "power_levels", restricted)
                label = ("Room Topic" if kind == "room" else "Description") + ": " + text
                box = json.loads(until("read-only topic", lambda: app.accessible_controls("--status-bounds", label).strip()))
                print(f"Chatrix {kind} {width} read-only {topic}: {box}", flush=True)
                assert box[2:] == ([638, 352] if width == 1120 else [258, 924]), box
                assert check_feedback("read-only") == error
            for keyboard in (False, True):
                if keyboard:
                    if text != long_text:
                        check(topic, text)
                    check_keys(read_only=text == long_text)
                retry = save("avatar", keyboard=keyboard)
                assert retry == error and writes == ["avatar"] and urls[-1] == urls[-2], writes
            writes.clear()
            click_action("Cancel")
            until("discarded picture", lambda: "Save changes" not in buttons())
            assert not writes and read("avatar") == avatar and read("topic")["topic"] == text
            if text == long_text:
                matrix(server, owner, state + "power_levels", powers)
                until("topic permission restored", lambda: text not in app.accessible_controls("--status"))
            if width != 1120:
                resize(1120)
            scroll_down()
        print(f"PASS: {kind} kept the same refusal and both actions through resize and read-only {topic}. Click and Enter reused the upload. Cancel sent nothing.", flush=True)

        # A deliberate scroll back to the fields must survive typing and reflow.
        app.press_button("Remove picture")
        save("avatar", initial=True)
        matrix(server, owner, state + "power_levels", restricted)
        until("read-only text", lambda: long_text in app.accessible_controls("--status"))
        check_feedback("before-scroll")
        app.xdo("mousemove", "--window", app.window, 560, 580, "click", "--repeat", 18, 4)
        until("top of General", lambda: app.button_bounds("Back to settings")[1] == 140)
        edit("Name", "Sequoia")
        assert app.button_bounds("Back to settings")[1] == 140
        resize(640)
        app.xdo("key", "End", "type", "Grove")
        app.check_focused_text("SequoiaGrove")
        assert app.button_bounds("Back to settings")[1] == 135 and not visible(app.button_bounds("Save changes"))
        assert "avatar refused" in app.accessible_controls("--status")
        matrix(server, owner, state + "power_levels", powers)
        until("editable text", lambda: long_text not in app.accessible_controls("--status"))
        app.xdo("key", "End", "type", "s")
        app.check_focused_text("SequoiaGroves")
        scroll_down()
        click_action("Cancel")
        until("discarded name and picture", lambda: "Save changes" not in buttons())
        matrix(server, laptop, state + "topic", {"topic": ""})
        resize(1120)
        scroll_down()
        print(f"PASS: {kind} kept the manual scroll position and focused name through typing and resize.", flush=True)

    width = 1120
    for kind, target, topic in [("room", workshop, "Topic"), ("space", lab, "Description")]:
        state = "rooms/" + quote(target, safe="") + "/state/m.room."

        def read(key):
            return matrix(server, laptop, state + key)

        member = "member/" + quote(user, safe="")
        membership = read(member)
        avatar = read("avatar")
        initial = read("name")["name"]
        general(target == lab)
        check_reflow()
        before = app.button_bounds("Choose picture")
        edit("Name", "  Fern  ")
        edit(topic, "Garden")
        assert app.button_bounds("Choose picture") == before
        pick(sample, orange)
        saved = "Fern" if kind == "room" else "  Fern  "
        save("avatar", initial=True)
        assert "Saved: name. Not saved: picture, " + topic.lower() in app.accessible_controls("--status")
        assert writes == ["name", "upload", "avatar"], writes
        assert read("name")["name"] == saved and read("avatar") == avatar and not read("topic")["topic"]
        check("Name", saved)
        check(topic, "Garden")
        assert app.swatch(orange)
        check_keys()
        save("topic")
        assert "Saved: picture. Not saved: " + topic.lower() in app.accessible_controls("--status")
        assert writes == ["avatar", "topic"], writes
        assert read("avatar") == {"url": urls[-1]} and urls[-2] == urls[-1] and not read("topic")["topic"]
        check("Name", saved)
        check(topic, "Garden")
        assert app.swatch(orange)
        # A second device corrects both successful fields while the failed
        # topic is still pending. Neither is part of the next Save.
        if kind == "room":
            edit("Name", "  Fern  ")
        matrix(server, laptop, state + "name", {"name": "Sorrel"})
        matrix(server, laptop, state + "avatar", avatar)
        original_color = (237, 74, 163) if kind == "room" else (157, 70, 113)
        until("remote picture", lambda: app.swatch(original_color) and not app.swatch(orange))
        check("Name", "Sorrel")
        check(topic, "Garden")
        edit(topic, "Garden **notes**")
        save()
        assert writes == ["topic"], writes
        assert read("name")["name"] == "Sorrel" and read("avatar") == avatar
        assert read("topic")["topic"] == "Garden **notes**"
        assert any("<strong>notes</strong>" in t["body"] for t in read("topic")["m.topic"]["m.text"])
        assert read(member) == membership and matrix(server, owner, profile) == account
        print(f"PASS: {kind} sent name, upload, rejected avatar. Retry reused that upload. Correcting a rejected topic sent only the formatted topic.", flush=True)

        edit("Name", "Iris")
        edit(topic, "Discard")
        pick(replacement, purple)
        sync.clear()
        save("topic", initial=True)
        assert writes == ["name", "upload", "avatar", "topic"], writes
        saved_picture = read("avatar")
        assert urls[-1] != urls[-2] and saved_picture == {"url": urls[-1]}
        check("Name", "Iris")
        assert app.swatch(purple)
        # A real correction can be identical to the last value from sync.
        edit("Name", "Sorrel")
        save("topic")
        assert writes == ["name", "topic"], writes
        writes.clear()
        click_action("Cancel")
        until("discarded text", lambda: "Save changes" not in buttons())
        check("Name", "Sorrel")
        check(topic, "Garden **notes**")
        assert app.swatch(purple) and not writes
        sync.set()
        assert read("name")["name"] == "Sorrel" and read("topic")["topic"] == "Garden **notes**"
        print(f"PASS: {kind} corrected Iris back to Sorrel before sync. Cancel kept the correction and picture and discarded only the failed text.", flush=True)

        resize(640)
        scroll_down()
        before = app.button_bounds("Choose picture")
        edit("Name", "Willow")
        edit(topic, "Pending")
        assert app.button_bounds("Choose picture") == before
        pick(sample, orange)
        save("avatar", initial=True)
        assert writes == ["name", "upload", "avatar"], writes
        check(topic, "Pending")
        check_keys()
        save("avatar")
        assert writes == ["avatar"] and urls[-1] == urls[-2], writes
        powers = read("power_levels")
        matrix(server, owner, state + "power_levels", {**powers, "events": {**powers["events"], "m.room.topic": 50}})
        until("text permission withdrawn", lambda: "no longer have permission to save this text" in app.accessible_controls("--status"))
        check_feedback("text-permission")
        assert app.accessible_controls("--can-press", "Save changes").strip() == "false"
        assert "Pending" in app.accessible_controls("--status") and app.swatch(orange)
        matrix(server, laptop, state + "name", {"name": "Laurel"})
        check("Name", "Laurel")
        artifact = Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / f"{kind}-{width}-permission.png"
        app.run("import", "-window", app.window, str(artifact))
        writes.clear()
        click_action("Cancel")
        until("discarded picture", lambda: not app.swatch(orange) and app.swatch(purple))
        assert "Save changes" not in buttons() and not writes
        matrix(server, owner, state + "power_levels", powers)
        until("text permission restored", lambda: "Garden **notes**" not in app.accessible_controls("--status"))
        check("Name", "Laurel")
        check(topic, "Garden **notes**")
        assert read("avatar") == saved_picture and read("name")["name"] == "Laurel"
        print(f"PASS: {kind} Cancel discarded the rejected picture and pending text, and kept the laptop rename.", flush=True)

        # Another device can finish a rejected edit before we retry it.
        edit("Name", "  Sage  ")
        edit(topic, "Meadow")
        app.press_button("Remove picture")
        save("name", initial=True)
        assert writes == ["name"], writes
        matrix(server, laptop, state + "name", {"name": "Sage"})
        if kind == "room":
            until("rename received", lambda: "name refused" not in app.accessible_controls("--status"))
        check("Name", "Sage" if kind == "room" else "  Sage  ")
        save("avatar")
        assert writes == (["avatar"] if kind == "room" else ["name", "avatar"]), writes
        matrix(server, laptop, state + "avatar", {})
        until("removal received", lambda: "avatar refused" not in app.accessible_controls("--status"))
        save()
        assert writes == ["topic"] and read("avatar") == {} and read("topic")["topic"] == "Meadow"
        assert read("name")["name"] == ("Sage" if kind == "room" else "  Sage  ")
        pick(replacement, purple)
        save("avatar", initial=True)
        assert writes == ["upload", "avatar"], writes
        # Simulate sync confirming the exact upload despite a failed reply.
        saved_picture = {"url": urls[-1]}
        if kind == "room":
            sync.clear()
        matrix(server, laptop, state + "avatar", saved_picture)
        if kind == "room":
            save()
            assert not writes, writes
            sync.set()
        else:
            until("upload confirmed by sync", lambda: "Save changes" not in buttons())
            assert writes == ["upload", "avatar"]
        until("upload confirmed", lambda: "Save changes" not in buttons() and app.swatch(purple))
        assert "avatar refused" not in app.accessible_controls("--status")
        if kind == "space":
            focus("Name")
            app.xdo("key", "ctrl+a", "BackSpace")
            save("name", initial=True)
            matrix(server, laptop, state + "name", {"name": ""})
            until("space name cleared", lambda: "Save changes" not in buttons())
            assert writes == ["name"] and read("name")["name"] == ""
        print(f"PASS: {kind} skipped the laptop's matching edits on retry and preserved name spacing rules.", flush=True)

        resize(1120)
        edit("Name", initial)
        edit(topic, "Orchard")
        pick(sample, orange)
        uploading.clear()
        resume_upload.clear()
        sync.clear()
        writes.clear()
        reject = None
        click_action("Save changes", initial=True)
        until("upload held", uploading.is_set)
        assert app.accessible_controls("--can-press", "Save changes").strip() == "false"
        matrix(server, owner, state + "power_levels", {**powers, "events": {**powers["events"], "m.room.avatar": 50}})
        resume_upload.set()
        until("refused before avatar PUT", lambda: "your role cannot change" in app.accessible_controls("--status"))
        check_feedback("revoked")
        assert writes == ["name", "upload"], writes
        assert read("name")["name"] == initial and read("avatar") == saved_picture
        sync.set()
        until("permission withdrawn", lambda: "no longer have permission to change this picture" in app.accessible_controls("--status"))
        assert "Choose picture" not in buttons()
        check_feedback("picture-permission")
        assert app.swatch(orange) and "Cancel" in buttons()
        assert app.accessible_controls("--can-press", "Save changes").strip() == "false"
        matrix(server, owner, state + "power_levels", powers)
        until("permission restored", lambda: app.accessible_controls("--can-press", "Save changes").strip() == "true")
        save()
        assert writes == ["avatar", "topic"], writes
        assert urls[-1] != urls[-2] and read("avatar") == {"url": urls[-1]} and read("topic")["topic"] == "Orchard"
        app.press_button("Back to chat")
        app.see("PetalDraft", left=440)
        restart()
        app.see("PetalDraft", left=440)
        assert app.selected() == workshop and json.loads(selection.read_text())["space"] == lab
        general(target == lab)
        check("Name", initial)
        check(topic, "Orchard")
        until("saved picture", lambda: app.swatch(orange))
        assert "Save changes" not in buttons() and writes == ["avatar", "topic"]
        assert read(member) == membership and matrix(server, owner, profile) == account
        app.press_button("Back to chat")
        print(f"PASS: {kind} checked power with sync held and sent no avatar after revocation. Retry and restart kept the corrected name, picture, topic and chat draft.", flush=True)

    # The workshop encrypts messages. This room also encrypts state events.
    kind = "encrypted"
    create = {"name": "Fernery", "initial_state": [{"type": "m.room.encryption", "state_key": "",
              "content": {"algorithm": "m.megolm.v1.aes-sha2", "io.element.msc4362.encrypt_state_events": True}}]}
    with urlopen(Request(server + "/_matrix/client/v3/createRoom", json.dumps(create).encode(),
                         {"Content-Type": "application/json", "Authorization": "Bearer " + laptop["access_token"]})) as response:
        room = json.load(response)["room_id"]
    app.all_rooms()
    app.press_button("Fernery")
    app.button_bounds("Room info: Fernery")
    general()
    edit("Name", "Arbour")
    edit("Topic", "Maidenhair")
    pick(replacement, purple)
    save("topic", initial=True)
    assert writes == ["name", "upload", "avatar", "topic"], writes
    save()
    assert writes == ["topic"] and encrypted == [(k, True) for k in ("name", "avatar", "topic", "topic")]
    events = matrix(server, laptop, "rooms/" + quote(room, safe="") + "/state")
    assert "Maidenhair" not in str(events) and "Arbour" not in str(events)
    assert any(e["type"] == "m.room.encrypted" and e["state_key"] == "m.room.topic:" for e in events)
    app.press_button("Back to chat")
    app.button_bounds("Room info: Arbour")
    restart()
    general()
    check("Name", "Arbour")
    check("Topic", "Maidenhair")
    until("encrypted avatar", lambda: app.swatch(purple))
    print("PASS: retry sent only the encrypted topic. The laptop read ciphertext. General reopened with Arbour and Maidenhair.", flush=True)

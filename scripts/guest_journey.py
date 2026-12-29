import json
import os
import shutil
import subprocess
import wave
from pathlib import Path
from urllib.parse import unquote
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from gif_journey import check_playback, colors_in
from voice_position_journey import changed_bars, drag_seek_bar, voice_position, waveform_heights, waveform_pixels


def denied(app, server):
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    app.see("disabled")
    assert not (app.data / "session.json").exists()
    assert not list(app.data.glob("device-*"))
    app.click("Matrix", 30)
    app.xdo("type", "alice")
    app.click("Password", 30)
    app.xdo("type", "chatrix-test-password")
    app.press_button("Sign in")
    app.see("Encrypted")
    assert app.session()["guest"] is False
    print("PASS: a homeserver denying guests left no session or device store; ordinary sign-in still worked.", flush=True)


def run(app, server, until, stop):
    artifacts = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    def api(path, data, token=None, method="POST"):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(Request(server + "/_matrix/client/v3/" + path,
                             data=None if data is None else json.dumps(data).encode(), headers=headers, method=method)) as response:
            return json.load(response)

    def listener_requests():
        user = app.session()["session"]["user_id"]
        log = subprocess.check_output(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                                      text=True, stderr=subprocess.STDOUT)
        return [unquote(line.split('"', 1)[1].split(' HTTP/', 1)[0]) for line in log.splitlines()
                if "{" + user + "} Processed request:" in line and '"' in line]

    def downloads(requests, uri):
        return sum("/download/" + uri.removeprefix("mxc://") in path for path in requests)

    owner = api("login", {"type": "m.login.password", "identifier": {
        "type": "m.id.user", "user": "alice"}, "password": "chatrix-test-password"})["access_token"]
    room = api("createRoom", {"name": "GuestGarden", "room_alias_name": "guestgarden", "topic": "GardenTopic", "preset": "public_chat", "visibility": "public",
        "initial_state": [
            {"type": "m.room.guest_access", "state_key": "", "content": {"guest_access": "can_join"}},
            {"type": "m.room.history_visibility", "state_key": "", "content": {"history_visibility": "world_readable"}},
        ]}, owner)["room_id"]
    for index in range(31):
        seed = api(f"rooms/{room}/send/m.room.message/preview-seed-{index}",
            {"msgtype": "m.text", "body": f"PreviewSeed{index:02}"}, owner, "PUT")["event_id"]
        if index == 0:
            oldest = seed
        elif index == 1:
            older_edit_target = seed
        elif index == 2:
            older_redact_target = seed
    root = api(f"rooms/{room}/send/m.room.message/guest-history",
        {"msgtype": "m.text", "body": "GuestMarigold"}, owner, "PUT")["event_id"]
    api(f"rooms/{room}/send/m.room.message/guest-reply",
        {"msgtype": "m.text", "body": "GuestClover", "m.relates_to": {
            "rel_type": "m.thread", "event_id": root, "is_falling_back": True,
            "m.in_reply_to": {"event_id": root}}}, owner, "PUT")
    poll = api(f"rooms/{room}/send/org.matrix.msc3381.poll.start/guest-poll", {
        "org.matrix.msc3381.poll.start": {
            "question": {"org.matrix.msc1767.text": "GuestPrimrose"},
            "kind": "org.matrix.msc3381.poll.disclosed", "max_selections": 1,
            "answers": [{"id": "yes", "org.matrix.msc1767.text": "Yes"},
                        {"id": "no", "org.matrix.msc1767.text": "No"}]},
        "org.matrix.msc1767.text": "GuestPrimrose"}, owner, "PUT")["event_id"]
    knock_room = api("createRoom", {"name": "GuestKnockGarden", "preset": "private_chat",
        "visibility": "public", "initial_state": [
            {"type": "m.room.join_rules", "state_key": "", "content": {"join_rule": "knock"}},
        ]}, owner)["room_id"]
    gallery = api("createRoom", {"name": "GuestGallery", "preset": "public_chat",
        "visibility": "public", "initial_state": [
            {"type": "m.room.history_visibility", "state_key": "", "content": {"history_visibility": "world_readable"}},
        ]}, owner)["room_id"]
    api(f"rooms/{gallery}/send/m.room.message/gallery-history",
        {"msgtype": "m.text", "body": "GalleryLavender"}, owner, "PUT")
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    session_file = app.data / "session.json"
    until("saved guest session", session_file.exists)
    original = json.loads(session_file.read_text())
    assert original["guest"] is True
    app.press_button("Account menu")
    app.press_button("Welcome home")
    app.button_bounds("Send a Direct Message")
    assert "Add a photo so people know it's you." not in json.loads(app.accessible_controls())
    for action in ("Send a Direct Message", "Create a Group Chat", "Create space", "Start chat", "New room"):
        if action in ("Start chat", "New room"):
            app.press_button("New conversation")
            until("compose menu focused", lambda: "Start chat" in json.loads(app.accessible_controls("--focused")))
            assert "New section" not in json.loads(app.accessible_controls())
            app.xdo("key", "Home" if action == "Start chat" else "End", "Return")
        else:
            app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    until("guest empty list", lambda: "No chats yet" in json.loads(app.accessible_controls("--status")))
    for action in ("Start chat", "New room"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    print("PASS: guest chat and space creation, including both empty-list actions, opened registration; cancellation retained the same guest.", flush=True)
    app.xdo("key", "ctrl+k")
    app.button_bounds("Close room switcher")
    app.xdo("type", "#guestgarden:chatrix.test")
    app.press_button("Join #guestgarden:chatrix.test")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.button_bounds("Join #guestgarden:chatrix.test")
    app.xdo("key", "ctrl+a")
    app.xdo("type", "Guest")
    until("guest edited the restored query", lambda: "Join #guestgarden:chatrix.test" not in json.loads(app.accessible_controls()))
    app.press_button("Public rooms")
    app.button_bounds("Directory: chatrix.test")
    app.xdo("key", "Return")
    app.button_bounds("Ask to join: GuestKnockGarden")
    app.press_button("Create new room")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.button_bounds("View: GuestGarden")
    assert "Cancel room creation" not in json.loads(app.accessible_controls())
    app.press_button("Ask to join: GuestKnockGarden")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.button_bounds("Ask to join: GuestKnockGarden")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    assert not any(e["state_key"] == original["session"]["user_id"]
                   for e in api(f"rooms/{knock_room}/members", None, owner, "GET")["chunk"])
    app.press_button("View: GuestGarden")
    app.button_bounds("Close room preview")
    app.see("GuestMarigold", left=440)
    app.press_button("Close room preview")
    assert not any(e["state_key"] == original["session"]["user_id"]
                   for e in api(f"rooms/{room}/members", None, owner, "GET")["chunk"])
    print("PASS: guest Ctrl+K restored results after cancelling registration for GuestKnockGarden and read GuestGarden without membership.", flush=True)
    app.press_button("Explore Public Rooms")
    app.press_button("Network: Matrix")
    app.button_bounds("Search Matrix")
    assert "Add directory server" not in json.loads(app.accessible_controls())
    app.press_button("Network: Matrix")
    app.press_button("Create with this name")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + room + "?via=chatrix.test")
    app.press_button("Open Matrix link")
    app.see("GuestGarden", left=70, right=438)
    app.see("GardenTopic", left=70, right=438)
    app.see("without", left=70, right=438)
    app.see("GuestMarigold", left=440)
    assert not any(name in json.loads(app.accessible_controls()) for name in
                   ("Send message", "Attach a file", "Room info", "Search this room"))
    app.press_button("Load earlier preview messages")
    older_anchor = int(app.see("PreviewSeed00", left=440)["top"])
    edited = api(f"rooms/{room}/send/m.room.message/older-preview-edit", {
        "msgtype": "m.text", "body": "* PreviewSeedEdited",
        "m.new_content": {"msgtype": "m.text", "body": "PreviewSeedEdited"},
        "m.relates_to": {"rel_type": "m.replace", "event_id": older_edit_target},
    }, owner, "PUT")["event_id"]
    app.see("PreviewSeedEdited", left=440)
    assert abs(int(app.see("PreviewSeed00", left=440)["top"]) - older_anchor) <= 2
    api(f"rooms/{room}/redact/{edited}/older-edit-redaction", {}, owner, "PUT")
    app.see("PreviewSeed01", left=440)
    api(f"rooms/{room}/redact/{older_redact_target}/older-message-redaction", {}, owner, "PUT")
    app.see("Removed", left=440)
    assert abs(int(app.see("PreviewSeed00", left=440)["top"]) - older_anchor) <= 2
    app.run("import", "-window", app.window, str(artifacts / "older-preview-updates.png"))
    print("PASS: an older preview page received an edit, restoration after redacting that edit, and a message redaction outside the newest page, without Refresh or leaving the older messages.", flush=True)
    api(f"rooms/{room}/send/m.room.message/preview-refresh",
        {"msgtype": "m.text", "body": "PreviewLarkspur"}, owner, "PUT")
    app.button_bounds("Show new preview messages")
    app.see("PreviewSeed00", left=440)
    app.press_button("Show new preview messages")
    app.see("PreviewLarkspur", left=440)
    app.press_button("Refresh preview history")
    app.see("PreviewLarkspur", left=440)
    app.run("import", "-window", app.window, str(artifacts / "unjoined-history.png"))
    selection_file = app.data / app.session()["store"] / "selection.json"
    saved_preview = json.loads(selection_file.read_text())["preview"]
    assert saved_preview["room"] == room and saved_preview["via"] == ["chatrix.test"]
    stop(app.app)
    app.start()
    app.see("PreviewLarkspur", left=440)
    app.button_bounds("Refresh preview history")
    assert json.loads(selection_file.read_text())["preview"] == saved_preview
    assert app.session()["session"] == original["session"]
    print("PASS: restarting restored the guest's unjoined history preview and routing server on the same device.", flush=True)
    app.press_button("Continue and join")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    app.button_bounds("Continue and join")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    members = api(f"rooms/{room}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    app.press_button("Cancel")
    until("closed preview removed from device storage", lambda: "preview" not in json.loads(selection_file.read_text()))
    stop(app.app)
    app.start()
    app.press_button("Explore Public Rooms")
    assert "Close room preview" not in json.loads(app.accessible_controls())
    print("PASS: the unjoined room preview showed public messages, loaded an older page and refreshed a new message without joining. Previous room actions and sending controls were absent; cancelling registration kept the preview.", flush=True)
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + room + "/" + oldest)
    app.press_button("Open Matrix link")
    app.see("PreviewSeed00", left=440)
    app.see("PreviewSeed01", left=440)
    app.press_button("Refresh preview history")
    app.see("PreviewLarkspur", left=440)
    app.press_button("Show linked message")
    app.see("PreviewSeed00", left=440)
    stop(app.app)
    app.start()
    app.see("PreviewSeed00", left=440)
    app.button_bounds("Show linked message")
    api(f"rooms/{room}/send/m.room.message/linked-preview-edit", {
        "msgtype": "m.text", "body": "* LinkedSeedEdited",
        "m.new_content": {"msgtype": "m.text", "body": "LinkedSeedEdited"},
        "m.relates_to": {"rel_type": "m.replace", "event_id": oldest},
    }, owner, "PUT")
    linked_target_y = int(app.see("LinkedSeedEdited", left=440)["top"])
    api(f"rooms/{room}/redact/{oldest}/linked-message-redaction", {}, owner, "PUT")
    until("linked target replaced with removed text", lambda: any(
        word["text"] == "Removed" and int(word["left"]) >= 440
        and abs(int(word["top"]) - linked_target_y) <= 2 for word in app.words()))
    app.see("PreviewSeed01", left=440)
    print("PASS: the restored linked-message preview received an edit and redaction to its older target without changing its surrounding history.", flush=True)
    app.run("import", "-window", app.window, str(artifacts / "linked-event-preview.png"))
    members = api(f"rooms/{room}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    app.press_button("Close room preview")
    app.press_button("Explore Public Rooms")
    print("PASS: an unjoined event link opened its older message and nearby history. Latest messages and Linked message switched views; restart restored the target without membership.", flush=True)
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/!missing:chatrix.test")
    app.press_button("Open Matrix link")
    app.press_button("Retry room preview")
    app.press_button("Cancel")
    app.press_button("Explore Public Rooms")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    print("PASS: an unavailable room preview offered retry. Cancelling during retry returned to the directory with the guest session intact.", flush=True)
    app.press_button("Search public rooms")
    for action in ("Request to join", "GuestKnockGarden"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        app.button_bounds("Search public rooms")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    members = api(f"rooms/{knock_room}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    print("PASS: both guest request-to-join controls opened registration. Cancellation preserved the directory and guest session without publishing membership.", flush=True)
    app.press_button("GuestGarden")
    app.see("PreviewLarkspur", left=440)
    app.button_bounds("Refresh preview history")
    members = api(f"rooms/{room}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    app.press_button("Cancel")
    app.press_button("Explore Public Rooms")
    app.press_button("GuestGallery")
    app.see("GalleryLavender", left=440)
    live = api(f"rooms/{gallery}/send/m.room.message/gallery-live",
        {"msgtype": "m.text", "body": "GalleryLive"}, owner, "PUT")["event_id"]
    app.see("GalleryLive", left=440)
    api(f"rooms/{gallery}/send/m.room.message/gallery-edit", {
        "msgtype": "m.text", "body": "* GalleryEdited",
        "m.new_content": {"msgtype": "m.text", "body": "GalleryEdited"},
        "m.relates_to": {"rel_type": "m.replace", "event_id": live},
    }, owner, "PUT")
    app.see("GalleryEdited", left=440)
    api(f"rooms/{gallery}/redact/{live}/gallery-redaction", {}, owner, "PUT")
    app.see("Removed", left=440)
    personal = app.config / "mods" / "live-preview-timeline"
    shutil.copytree(app.config / "shipped" / "mods" / "timeline", personal)
    helper = personal / "room-preview.js"
    helper.write_text(helper.read_text().replace("Text history preview", "Personal history preview"))
    layout_file = app.config / "layout.json"
    original_layout = layout_file.read_text()
    assert '"mod":"timeline"' in original_layout
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    api(f"rooms/{gallery}/send/m.room.message/gallery-reloaded",
        {"msgtype": "m.text", "body": "GalleryReloaded"}, owner, "PUT")
    app.see("GalleryReloaded", left=440)
    rich = api(f"rooms/{gallery}/send/m.room.message/gallery-formatted", {
        "msgtype": "m.text", "body": "PlainFallback SecretPetal",
        "format": "org.matrix.custom.html",
        "formatted_body": '<mx-reply><blockquote>ReplyFallback</blockquote></mx-reply>'
                          '<b>PreviewBold</b> <em>GardenSlant</em> <code>PreviewCode</code> '
                          '<span data-mx-spoiler><a href="https://secret.test">SecretPetal</a></span>',
    }, owner, "PUT")["event_id"]
    start = app.see("PreviewBold", left=440)
    app.see("GardenSlant", left=440)
    app.see("PreviewCode", left=440)
    end = app.see("[Spoiler]", left=440)
    assert not any(word["text"] in ("SecretPetal", "PlainFallback", "ReplyFallback") for word in app.words())
    app.xdo("mousemove", "--window", app.window, int(start["left"]), int(start["top"]) + int(start["height"]) // 2,
            "mousedown", 1, "mousemove", "--window", app.window,
            int(end["left"]) + int(end["width"]) + 3, int(end["top"]) + int(end["height"]) // 2,
            "mouseup", 1, "key", "ctrl+c")
    copied = until("copied formatted preview", lambda: (
        text if "PreviewBold" in text and "[Spoiler]" in text else None
    ) if (text := app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout) else None)
    assert "SecretPetal" not in copied and "secret.test" not in copied and "ReplyFallback" not in copied, copied
    app.press_button("Reveal preview spoiler")
    secret = app.see("SecretPetal", left=440)
    app.xdo("mousemove", "--window", app.window, int(secret["left"]), int(secret["top"]) + int(secret["height"]) // 2,
            "mousedown", 1, "mousemove", "--window", app.window,
            int(secret["left"]) + int(secret["width"]) + 2, int(secret["top"]) + int(secret["height"]) // 2,
            "mouseup", 1, "key", "ctrl+c")
    until("copied revealed preview spoiler", lambda: "SecretPetal" in app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
    app.press_button("Hide preview spoiler")
    app.see("[Spoiler]", left=440)
    assert not any(word["text"] == "SecretPetal" for word in app.words())
    start = app.see("PreviewBold", left=440)
    end = app.see("[Spoiler]", left=440)
    app.xdo("mousemove", "--window", app.window, int(start["left"]), int(start["top"]) + int(start["height"]) // 2,
            "mousedown", 1, "mousemove", "--window", app.window,
            int(end["left"]) + int(end["width"]) + 3, int(end["top"]) + int(end["height"]) // 2,
            "mouseup", 1, "key", "ctrl+c")
    until("copied reconcealed preview spoiler", lambda: (
        "[Spoiler]" in (text := app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
        and "SecretPetal" not in text))
    app.press_button("Reveal preview spoiler")
    app.see("SecretPetal", left=440)
    app.run("import", "-window", app.window, str(artifacts / "formatted-preview.png"))
    layout_file.write_text(original_layout)
    app.see("PreviewBold", left=440)
    app.button_bounds("Reveal preview spoiler")
    assert not any(word["text"] == "SecretPetal" for word in app.words())
    app.press_button("Reveal preview spoiler")
    app.see("SecretPetal", left=440)
    api(f"rooms/{gallery}/send/m.room.message/gallery-formatted-edit", {
        "msgtype": "m.text", "body": "* EditedFallback SecretEdited",
        "m.new_content": {
            "msgtype": "m.text", "body": "EditedFallback SecretEdited",
            "format": "org.matrix.custom.html",
            "formatted_body": '<strong>PreviewEditedBold</strong> <span data-mx-spoiler>SecretEdited</span>',
        },
        "m.relates_to": {"rel_type": "m.replace", "event_id": rich},
    }, owner, "PUT")
    app.see("PreviewEditedBold", left=440)
    app.button_bounds("Reveal preview spoiler")
    assert not any(word["text"] in ("SecretEdited", "EditedFallback") for word in app.words())
    app.press_button("Reveal preview spoiler")
    app.see("SecretEdited", left=440)
    api(f"rooms/{gallery}/send/m.room.message/gallery-hidden-edit", {
        "msgtype": "m.text", "body": "* EditedFallback SecretRevised",
        "m.new_content": {
            "msgtype": "m.text", "body": "EditedFallback SecretRevised",
            "format": "org.matrix.custom.html",
            "formatted_body": '<strong>PreviewEditedBold</strong> <span data-mx-spoiler>SecretRevised</span>',
        },
        "m.relates_to": {"rel_type": "m.replace", "event_id": rich},
    }, owner, "PUT")
    app.button_bounds("Reveal preview spoiler")
    assert not any(word["text"] in ("SecretEdited", "SecretRevised") for word in app.words())
    app.press_button("Reveal preview spoiler")
    app.see("SecretRevised", left=440)
    app.press_button("Hide preview spoiler")
    print("PASS: preview spoilers revealed and reconcealed, copying followed visibility, mod replacement concealed them, and formatted and hidden-only edits required fresh reveal.", flush=True)
    print("PASS: shipped and personal preview timelines rendered bold, italic and code text, copied concealed spoilers without hidden text, removed reply fallbacks and received a formatted edit.", flush=True)
    print("PASS: public previews received new messages, edits and redactions without Refresh, kept an older page in place until New messages was pressed, and continued updating with a replacement timeline mod.", flush=True)
    uploaded_images = {}
    def upload_preview_image(color, size="96x64"):
        png = subprocess.check_output(["convert", "-size", size, "xc:" + color, "png:-"])
        with urlopen(Request(server + "/_matrix/media/v3/upload", png, {
            "Authorization": "Bearer " + owner, "Content-Type": "image/png",
        })) as response:
            uri = json.load(response)["content_uri"]
            uploaded_images[uri] = png
            return uri
    green_image = upload_preview_image("#36a26b")
    purple_image = upload_preview_image("#b34fc2")
    image_content = {"msgtype": "m.image", "body": "PreviewPicture", "url": green_image,
                     "info": {"w": 96, "h": 64, "mimetype": "image/png"}}
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    picture = api(f"rooms/{gallery}/send/m.room.message/preview-image", image_content, owner, "PUT")["event_id"]
    app.see("PreviewPicture", left=440)
    until("personal preview image rendered", lambda: app.color_area((54, 162, 107), "680x740+440+0") > 5000)
    layout_file.write_text(original_layout)
    app.see("PreviewPicture", left=440)
    until("shipped preview image rendered", lambda: app.color_area((54, 162, 107), "680x740+440+0") > 5000)
    changed_image = {**image_content, "body": "PreviewPictureChanged", "url": purple_image}
    api(f"rooms/{gallery}/send/m.room.message/preview-image-edit", {
        **changed_image, "m.new_content": changed_image,
        "m.relates_to": {"rel_type": "m.replace", "event_id": picture},
    }, owner, "PUT")
    app.see("PreviewPictureChanged", left=440)
    until("edited preview image rendered", lambda: app.color_area((179, 79, 194), "680x740+440+0") > 5000)
    assert app.color_area((54, 162, 107), "680x740+440+0") == 0
    app.run("import", "-window", app.window, str(artifacts / "image-preview.png"))
    api(f"rooms/{gallery}/redact/{picture}/preview-image-redaction", {}, owner, "PUT")
    until("redacted preview image removed", lambda: app.color_area((179, 79, 194), "680x740+440+0") == 0)
    assert not any(word["text"] == "PreviewPictureChanged" for word in app.words())
    print("PASS: personal and shipped unjoined previews rendered an incoming image, replaced its pixels after a live edit and removed it after redaction without Refresh.", flush=True)
    full_image = upload_preview_image("#367ec4", "720x400")
    viewer_picture = api(f"rooms/{gallery}/send/m.room.message/preview-viewer", {
        "msgtype": "m.image", "body": "PreviewFullsize", "url": full_image,
        "info": {"w": 720, "h": 400, "mimetype": "image/png"},
    }, owner, "PUT")["event_id"]
    app.press_button("Open preview image: PreviewFullsize")
    app.button_bounds("Close image")
    until("original-size unjoined image", lambda: app.color_area((54, 126, 196)) > 280000)
    controls = json.loads(app.accessible_controls())
    assert "Download image" in controls
    assert not any(name in controls for name in ("Image options", "View image in room")), controls
    assert not any(name.startswith("View sender profile:") for name in controls), controls
    app.press_button("Zoom in")
    until("preview viewer zoom", lambda: app.color_area((54, 126, 196)) > 320000)
    app.press_button("Rotate right")
    def rotated_preview():
        frame = subprocess.check_output(["import", "-window", app.window, "png:-"], env=app.env)
        geometry = subprocess.check_output(["convert", "png:-", "-alpha", "off", "-fill", "black",
                                            "+opaque", "#367ec4", "-format", "%@", "info:"], input=frame)
        width, height = map(int, geometry.decode().split("+")[0].split("x"))
        return height > width > 300
    until("rotated preview image rendered", rotated_preview)
    app.run("import", "-window", app.window, str(artifacts / "fullsize-preview.png"))
    viewer_saved = artifacts / "viewer-original.png"
    app.press_button("Download image")
    app.pick_file(None, save=True)
    app.button_bounds("Close image")
    assert not viewer_saved.exists()
    app.xdo("key", "ctrl+s")
    app.pick_file(viewer_saved, save=True)
    until("preview viewer saved original bytes", lambda: viewer_saved.exists()
          and viewer_saved.read_bytes() == uploaded_images[full_image])
    app.press_button("Close image")
    app.button_bounds("Close room preview")
    timeline_saved = artifacts / "timeline-original.png"
    app.press_button("Download preview image: PreviewFullsize")
    app.pick_file(None, save=True)
    app.button_bounds("Close room preview")
    assert not timeline_saved.exists()
    app.press_button("Download preview image: PreviewFullsize")
    app.pick_file(timeline_saved, save=True)
    until("preview timeline saved original bytes", lambda: timeline_saved.exists()
          and timeline_saved.read_bytes() == uploaded_images[full_image])
    app.press_button("Open preview image: PreviewFullsize")
    app.button_bounds("Close image")
    app.xdo("key", "Escape")
    app.button_bounds("Close room preview")
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    personal_saved = artifacts / "personal-original.png"
    app.press_button("Download preview image: PreviewFullsize")
    app.pick_file(personal_saved, save=True)
    until("personal preview saved original bytes", lambda: personal_saved.exists()
          and personal_saved.read_bytes() == uploaded_images[full_image])
    print("PASS: preview timeline and viewer downloads cancelled without saving, then saved original bytes despite viewer rotation. A personal timeline downloaded through the same API.", flush=True)
    app.press_button("Open preview image: PreviewFullsize")
    until("personal preview opened full-size image", lambda: app.color_area((54, 126, 196)) > 280000)
    api(f"rooms/{gallery}/redact/{viewer_picture}/preview-viewer-redaction", {}, owner, "PUT")
    app.button_bounds("Close room preview")
    assert "Close image" not in json.loads(app.accessible_controls())
    assert app.color_area((54, 126, 196)) == 0
    layout_file.write_text(original_layout)
    app.button_bounds("Close room preview")
    print("PASS: shipped and personal previews opened the full-size app viewer, zoomed and rotated, closed by button and Escape, and returned to the unjoined preview after live image redaction.", flush=True)
    original_file = b"Preview file bytes.\nKeep this trailing newline.\n"
    with urlopen(Request(server + "/_matrix/media/v3/upload", original_file, {
        "Authorization": "Bearer " + owner, "Content-Type": "text/plain",
    })) as response:
        file_uri = json.load(response)["content_uri"]
    file_event = api(f"rooms/{gallery}/send/m.room.message/preview-file", {
        "msgtype": "m.file", "body": "PreviewFileCaption", "filename": "PreviewNotes.txt", "url": file_uri,
        "info": {"mimetype": "text/plain", "size": len(original_file)},
    }, owner, "PUT")["event_id"]
    app.see("PreviewFileCaption", left=440)
    app.see(str(len(original_file)), left=440)
    file_saved = artifacts / "preview-notes.txt"
    app.press_button("Download preview file: PreviewNotes.txt")
    app.pick_file(None, save=True)
    app.button_bounds("Close room preview")
    assert not file_saved.exists()
    app.press_button("Download preview file: PreviewNotes.txt")
    app.pick_file(file_saved, save=True)
    until("preview file saved original bytes", lambda: file_saved.exists() and file_saved.read_bytes() == original_file)
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    personal_file = artifacts / "personal-notes.txt"
    app.press_button("Download preview file: PreviewNotes.txt")
    app.pick_file(personal_file, save=True)
    until("personal preview saved file bytes", lambda: personal_file.exists() and personal_file.read_bytes() == original_file)
    app.run("import", "-window", app.window, str(artifacts / "file-preview.png"))
    print("PASS: file previews displayed a filename, byte size and caption, cancelled without saving, and saved original bytes through shipped and personal timelines.", flush=True)
    refused_file = artifacts / "redacted-notes.txt"
    app.press_button("Download preview file: PreviewNotes.txt")
    until("preview file Save dialog open", lambda: app.xdo("getactivewindow").stdout.strip() not in ("", app.window))
    api(f"rooms/{gallery}/redact/{file_event}/preview-file-redaction", {}, owner, "PUT")
    app.pick_file(refused_file, save=True)
    app.see("attachment", left=440)
    assert not refused_file.exists()
    until("redacted preview file control removed", lambda: "Download preview file: PreviewNotes.txt" not in json.loads(app.accessible_controls()))
    layout_file.write_text(original_layout)
    app.button_bounds("Close room preview")
    print("PASS: redacting a preview file while Save was open prevented the write and removed its download action.", flush=True)
    from notification_journeys import recorded_tone
    audio_sample = artifacts / "preview-chime.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        "sine=frequency=725:duration=60", "-ac", "1", "-ar", "48000", "-y", str(audio_sample)], check=True)
    audio_bytes = audio_sample.read_bytes()
    with urlopen(Request(server + "/_matrix/media/v3/upload", audio_bytes, {
        "Authorization": "Bearer " + owner, "Content-Type": "audio/wav",
    })) as response:
        audio_uri = json.load(response)["content_uri"]
    audio_event = api(f"rooms/{gallery}/send/m.room.message/preview-audio", {
        "msgtype": "m.audio", "body": "PreviewChime.wav", "url": audio_uri,
        "info": {"mimetype": "audio/wav", "size": len(audio_bytes), "duration": 60000},
    }, owner, "PUT")["event_id"]
    app.button_bounds("Play preview audio: PreviewChime.wav")
    assert not recorded_tone(app.audio_capture, 725)
    app.press_button("Download preview audio: PreviewChime.wav")
    app.pick_file(None, save=True)
    app.button_bounds("Play preview audio: PreviewChime.wav")
    assert not recorded_tone(app.audio_capture, 725)
    until("focus idle preview audio", lambda: app.accessible_controls("--focus-if-present", "Play preview audio: PreviewChime.wav").strip() == "focused")
    app.xdo("key", "Right")
    until("preview sought forward before Play", lambda: "0:05 / 1:00" in json.loads(app.accessible_controls("--timers"))
          and "Resume preview audio: PreviewChime.wav" in json.loads(app.accessible_controls()))
    app.xdo("key", "Left")
    until("preview sought back to zero", lambda: "0:00 / 1:00" in json.loads(app.accessible_controls("--timers")))
    assert not recorded_tone(app.audio_capture, 725)
    app.press_button("Resume preview audio: PreviewChime.wav")
    app.button_bounds("Pause preview audio: PreviewChime.wav")
    until("decoded preview duration", lambda: any(clock.endswith(" / 1:00") for clock in json.loads(app.accessible_controls("--timers"))))
    until("preview played uploaded tone", lambda: recorded_tone(app.audio_capture, 725))
    app.press_button("Pause preview audio: PreviewChime.wav")
    app.button_bounds("Resume preview audio: PreviewChime.wav")
    x, y, width, height = json.loads(app.accessible_controls("--slider-bounds", "Seek preview audio: PreviewChime.wav"))
    app.xdo("mousemove", "--window", app.window, x + 1, y + height // 2, "mousedown", 1,
            "mousemove", "--window", app.window, x + width // 3, y + height // 2,
            "mousemove", "--window", app.window, x + width // 2, y + height // 2, "mouseup", 1)
    try:
        until("preview slider sought while paused", lambda: any(
            clock in ("0:29 / 1:00", "0:30 / 1:00", "0:31 / 1:00") for clock in json.loads(app.accessible_controls("--timers"))))
    except AssertionError:
        print("Preview slider:", (x, y, width, height), "clocks:", app.accessible_controls("--timers"),
              "controls:", app.accessible_controls(), flush=True)
        app.run("import", "-window", app.window, str(artifacts / "audio-seek-failure.png"))
        raise
    app.button_bounds("Resume preview audio: PreviewChime.wav")
    paused_clock = json.loads(app.accessible_controls("--timers"))
    before_saves = len(listener_requests())
    audio_saved = artifacts / "preview-original.wav"
    app.press_button("Download preview audio: PreviewChime.wav")
    app.pick_file(audio_saved, save=True)
    until("preview audio saved original bytes", lambda: audio_saved.exists() and audio_saved.read_bytes() == audio_bytes)
    app.button_bounds("Resume preview audio: PreviewChime.wav")
    assert json.loads(app.accessible_controls("--timers")) == paused_clock
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    app.button_bounds("Resume preview audio: PreviewChime.wav")
    assert json.loads(app.accessible_controls("--timers")) == paused_clock
    personal_audio = artifacts / "personal-original.wav"
    app.press_button("Download preview audio: PreviewChime.wav")
    app.pick_file(personal_audio, save=True)
    until("personal preview saved original audio bytes", lambda: personal_audio.exists() and personal_audio.read_bytes() == audio_bytes)
    assert downloads(listener_requests()[before_saves:], audio_uri) == 2, "second Save reused cached preview audio"
    app.button_bounds("Resume preview audio: PreviewChime.wav")
    assert json.loads(app.accessible_controls("--timers")) == paused_clock
    print("PASS: preview audio downloads cancelled without starting playback, saved original bytes through shipped and personal timelines, and preserved the paused position.", flush=True)
    print("PASS: preview audio arrow keys sought before Play, the slider sought while paused, and the same paused position survived personal-mod replacement.", flush=True)
    app.press_button("Resume preview audio: PreviewChime.wav")
    app.button_bounds("Pause preview audio: PreviewChime.wav")
    app.run("import", "-window", app.window, str(artifacts / "audio-preview.png"))
    def capture_complete():
        try:
            with wave.open(str(app.audio_capture)) as recording:
                return 0 < recording.getnframes() < 55 * recording.getframerate()
        except (FileNotFoundError, EOFError, wave.Error):
            return False
    app.press_button("Close room preview")
    until("closing preview stopped audio output", capture_complete)
    app.press_button("Explore Public Rooms")
    app.press_button("GuestGallery")
    app.button_bounds("Play preview audio: PreviewChime.wav")
    layout_file.write_text(original_layout)
    app.press_button("Play preview audio: PreviewChime.wav")
    app.button_bounds("Pause preview audio: PreviewChime.wav")
    until("second preview playback started", lambda: not capture_complete() and recorded_tone(app.audio_capture, 725))
    refused_audio = artifacts / "redacted-audio.wav"
    app.press_button("Download preview audio: PreviewChime.wav")
    until("preview audio Save dialog open", lambda: app.xdo("getactivewindow").stdout.strip() not in ("", app.window))
    api(f"rooms/{gallery}/redact/{audio_event}/preview-audio-redaction", {}, owner, "PUT")
    app.pick_file(refused_audio, save=True)
    app.see("attachment", left=440)
    assert not refused_audio.exists()
    until("redaction removed preview audio download", lambda: "Download preview audio: PreviewChime.wav" not in json.loads(app.accessible_controls()))
    until("redaction removed preview audio controls", lambda: "Pause preview audio: PreviewChime.wav" not in json.loads(app.accessible_controls()))
    until("redaction stopped preview audio output", capture_complete)
    print("PASS: an unjoined audio preview stayed silent until Play, played the uploaded tone, paused and resumed across a personal-mod replacement, stopped on preview closure, and stopped again on live redaction.", flush=True)
    print("PASS: redacting preview audio while Save was open prevented the write and removed its download action.", flush=True)
    def check_voice_reads(start, room_id, event_id):
        requests = listener_requests()[start:]
        assert any(f"/rooms/{room_id}/messages?" in path and "limit=1" in path for path in requests), requests
        assert any(f"/rooms/{room_id}/context/{event_id}" in path for path in requests), requests
        # A seek and a subsequent resume each need current media permission.
        assert downloads(requests, voice_uri) >= 2, requests
        writes = [path for path in requests if not path.startswith("GET ")]
        assert not writes, writes

    voice_sample = artifacts / "preview-voice.ogg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=455:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=870:duration=5", "-filter_complex",
        "[0:a][1:a]concat=n=2:v=0:a=1", "-c:a", "libopus", "-y", str(voice_sample)], check=True)
    voice_bytes = voice_sample.read_bytes()
    with urlopen(Request(server + "/_matrix/media/v3/upload", voice_bytes, {
        "Authorization": "Bearer " + owner, "Content-Type": "audio/ogg",
    })) as response:
        voice_uri = json.load(response)["content_uri"]
    voice_content = {
        "msgtype": "m.audio", "body": "PreviewVoice.ogg", "url": voice_uri,
        "info": {"mimetype": "audio/ogg", "duration": 9000},
        "org.matrix.msc1767.audio": {"duration": 9000, "waveform": [128, 512, 1024] * 13},
        "org.matrix.msc3245.voice": {},
    }
    voice_event = api(f"rooms/{gallery}/send/m.room.message/preview-voice", voice_content, owner, "PUT")["event_id"]
    app.button_bounds("Play preview voice message: PreviewVoice.ogg")
    def preview_waveform():
        return waveform_pixels(app, until, voice_content["body"])
    def paused_at(seconds):
        until(f"voice preview paused at {seconds} seconds", lambda:
              f"0:0{seconds} / 0:09" in json.loads(app.accessible_controls("--timers"))
              and "Resume preview voice message: PreviewVoice.ogg" in json.loads(app.accessible_controls()))
    idle_waveform = preview_waveform()
    heights = waveform_heights(idle_waveform)
    assert all(abs(height - (4, 15, 30)[index % 3]) <= 2 for index, height in enumerate(heights)), heights
    app.audio_capture.unlink(missing_ok=True)
    start = len(listener_requests())
    app.focus_button("Play preview voice message: PreviewVoice.ogg")
    for key, seconds in [("Right", 5), ("Right", 9), ("Left", 4), ("Left", 0)]:
        app.xdo("key", key)
        paused_at(seconds)
        saved = voice_position(app, gallery, voice_event) or 0
        assert abs(saved - seconds * 1000) <= 7, (key, seconds, saved)
        assert abs(changed_bars(idle_waveform, preview_waveform()) - seconds * 39 / 9) <= 1
    assert not any(recorded_tone(app.audio_capture, hz) for hz in (455, 870))
    app.xdo("key", "space")
    app.button_bounds("Pause preview voice message: PreviewVoice.ogg")
    until("voice preview advanced in the first tone", lambda: 4 < changed_bars(idle_waveform, preview_waveform()) < 16)
    app.xdo("key", "Right")
    until("Right kept the voice preview playing", lambda:
          changed_bars(idle_waveform, preview_waveform()) >= 31
          and "Pause preview voice message: PreviewVoice.ogg" in json.loads(app.accessible_controls()))
    app.xdo("key", "space")
    app.button_bounds("Resume preview voice message: PreviewVoice.ogg")
    until("playing seek emitted the second tone", lambda: recorded_tone(app.audio_capture, 870))
    assert not recorded_tone(app.audio_capture, 455)
    app.xdo("key", "Left")
    until("paused seek moved back into the first tone", lambda: 0 < changed_bars(idle_waveform, preview_waveform()) < 18)
    drag_seek_bar(app, until, "Seek preview audio: PreviewVoice.ogg", .72)
    paused_at(6)
    saved_position = voice_position(app, gallery, voice_event)
    assert 6000 <= saved_position < 7000, saved_position
    paused_waveform = preview_waveform()
    assert 26 <= changed_bars(idle_waveform, paused_waveform) <= 31
    check_voice_reads(start, gallery, voice_event)
    print("PASS: guest arrows stopped at both ends before Play. Right while playing emitted only the second tone. Dragging while paused moved the waveform to six seconds with no Matrix writes.", flush=True)
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    app.button_bounds("Resume preview voice message: PreviewVoice.ogg")
    assert preview_waveform() == paused_waveform
    app.run("import", "-window", app.window, str(artifacts / "voice-waveform-paused.png"))
    app.press_button("Close room preview")
    until("closed voice output finished", capture_complete)
    closed_position = voice_position(app, gallery, voice_event)
    # Rodio applies Pause on its next 5 ms audio update; closure saves that final position.
    assert saved_position <= closed_position <= saved_position + 10, (saved_position, closed_position)
    app.press_button("Explore Public Rooms")
    app.press_button("GuestGallery")
    app.button_bounds("Resume preview voice message: PreviewVoice.ogg")
    paused_voice_clock = json.loads(app.accessible_controls("--timers"))
    stop(app.app)
    app.start()
    app.button_bounds("Resume preview voice message: PreviewVoice.ogg")
    assert json.loads(app.accessible_controls("--timers")) == paused_voice_clock
    assert voice_position(app, gallery, voice_event) == closed_position
    assert changed_bars(paused_waveform, preview_waveform()) <= 1
    app.run("import", "-window", app.window, str(artifacts / "voice-preview-resume.png"))
    app.audio_capture.unlink(missing_ok=True)
    app.press_button("Resume preview voice message: PreviewVoice.ogg")
    app.button_bounds("Pause preview voice message: PreviewVoice.ogg")
    app.button_bounds("Play preview voice message: PreviewVoice.ogg")
    until("resumed voice emitted the second tone", lambda: recorded_tone(app.audio_capture, 870))
    assert not recorded_tone(app.audio_capture, 455)
    assert voice_position(app, gallery, voice_event) is None
    voice_saved = artifacts / "voice-original.ogg"
    app.press_button("Download preview audio: PreviewVoice.ogg")
    app.pick_file(voice_saved, save=True)
    until("voice preview saved original Ogg bytes", lambda: voice_saved.exists() and voice_saved.read_bytes() == voice_bytes)
    app.button_bounds("Play preview voice message: PreviewVoice.ogg")
    assert preview_waveform() == idle_waveform
    print("PASS: preview voice messages saved their paused position on this device, restored Resume after closure and restart, played only the remaining tone, cleared the position after completion, and downloaded original Ogg bytes.", flush=True)
    without_waveform = {**voice_content, "org.matrix.msc1767.audio": {"duration": 9000}}
    api(f"rooms/{gallery}/send/m.room.message/preview-voice-waveform-edit", {
        **without_waveform, "m.new_content": without_waveform,
        "m.relates_to": {"rel_type": "m.replace", "event_id": voice_event},
    }, owner, "PUT")
    until("missing waveform rendered a neutral baseline", lambda: max(waveform_heights(preview_waveform())) <= 2)
    app.focus_button("Play preview voice message: PreviewVoice.ogg")
    app.xdo("key", "Right")
    paused_at(5)
    assert voice_position(app, gallery, voice_event) == 5000
    replacement = {**without_waveform, "body": "EditedVoice.wav", "url": audio_uri,
                   "info": {"mimetype": "audio/wav", "duration": 3000}}
    api(f"rooms/{gallery}/send/m.room.message/preview-voice-replacement", {
        **replacement, "m.new_content": replacement,
        "m.relates_to": {"rel_type": "m.replace", "event_id": voice_event},
    }, owner, "PUT")
    app.focus_button("Play preview voice message: EditedVoice.wav")
    assert voice_position(app, gallery, voice_event) is None
    app.audio_capture.unlink(missing_ok=True)
    app.xdo("key", "Right")
    until("replacement used its decoded duration", lambda: "0:05 / 1:00" in json.loads(app.accessible_controls("--timers"))
          and "Resume preview voice message: EditedVoice.wav" in json.loads(app.accessible_controls()))
    app.xdo("key", "space")
    until("replacement played the new voice source", lambda: recorded_tone(app.audio_capture, 725))
    api(f"rooms/{gallery}/redact/{voice_event}/preview-voice-waveform-redaction", {}, owner, "PUT")
    until("redaction removed voice waveform", lambda: not app.accessible_controls("--image-bounds", "Voice waveform: EditedVoice.wav").strip())
    until("redaction stopped voice output", capture_complete)
    assert voice_position(app, gallery, voice_event) is None
    assert not app.accessible_controls("--slider-bounds", "Seek preview audio: EditedVoice.wav").strip()
    layout_file.write_text(original_layout)
    print("PASS: removing waveform data flattened all 39 bars. Replacing the recording cleared Resume, seeking used the new minute of audio, and redaction stopped output and cleared the position.", flush=True)
    video_sample = artifacts / "preview-video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=12:d=6",
        "-f", "lavfi", "-i", "color=c=yellow:s=320x180:r=12:d=24",
        "-f", "lavfi", "-i", "sine=frequency=725:duration=30", "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1:a=0[clip]", "-map", "[clip]", "-map", "2:a",
        "-c:v", "libx264", "-c:a", "aac", "-g", "12", "-y", str(video_sample)], check=True)
    with urlopen(Request(server + "/_matrix/media/v3/upload", video_sample.read_bytes(), {
        "Authorization": "Bearer " + owner, "Content-Type": "video/mp4",
    })) as response:
        video_uri = json.load(response)["content_uri"]
    video_content = {
        "msgtype": "m.video", "body": "PreviewClip.mp4", "url": video_uri,
        "info": {"mimetype": "video/mp4", "duration": 30000, "w": 320, "h": 180,
                 "thumbnail_url": green_image, "thumbnail_info": {"mimetype": "image/png", "w": 96, "h": 64}},
    }
    video_event = api(f"rooms/{gallery}/send/m.room.message/preview-video", video_content, owner, "PUT")["event_id"]
    def video_player():
        return app.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix video$", check=False).stdout.strip()
    app.button_bounds("Play preview video: PreviewClip.mp4")
    until("preview video rendered its still thumbnail", lambda: app.color_area((54, 162, 107), "680x740+440+0") > 5000)
    assert not video_player()
    app.press_button("Download preview video: PreviewClip.mp4")
    app.pick_file(None, save=True)
    app.button_bounds("Play preview video: PreviewClip.mp4")
    assert not video_player()
    app.see("320", left=440)
    app.press_button("Play preview video thumbnail: PreviewClip.mp4")
    player = until("public preview opened the native video player", video_player)
    def video_frame():
        return tuple(subprocess.check_output(["import", "-window", player, "-resize", "1x1!", "-depth", "8", "rgb:-"], env=app.env)[:3])
    until("preview video showed the blue opening frame", lambda: video_frame()[2] > 200)
    app.xdo("windowactivate", "--sync", player, "key", "space", "Right", "Right")
    until("preview video sought to yellow while paused", lambda: min(video_frame()[:2]) > 200)
    app.run("import", "-window", player, str(artifacts / "video-preview-frame.png"))
    app.xdo("windowactivate", "--sync", app.window)
    video_saved = artifacts / "video-original.mp4"
    app.press_button("Download preview video: PreviewClip.mp4")
    app.pick_file(video_saved, save=True)
    until("preview video saved original bytes", lambda: video_saved.exists() and video_saved.read_bytes() == video_sample.read_bytes())
    assert video_player() == player
    app.xdo("windowactivate", "--sync", player)
    until("saved video kept its yellow frame", lambda: min(video_frame()[:2]) > 200)
    app.xdo("windowactivate", "--sync", app.window)
    edited_video_content = {**video_content, "info": {**video_content["info"], "thumbnail_url": purple_image}}
    api(f"rooms/{gallery}/send/m.room.message/preview-video-thumbnail-edit", {
        **edited_video_content, "m.new_content": edited_video_content,
        "m.relates_to": {"rel_type": "m.replace", "event_id": video_event},
    }, owner, "PUT")
    until("edited video thumbnail replaced its pixels", lambda: app.color_area((179, 79, 194), "680x740+440+0") > 5000
          and app.color_area((54, 162, 107), "680x740+440+0") == 0)
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    until("personal timeline rendered the edited video thumbnail", lambda: app.color_area((179, 79, 194), "680x740+440+0") > 5000)
    assert video_player() == player
    personal_video = artifacts / "personal-original.mp4"
    app.press_button("Download preview video: PreviewClip.mp4")
    app.pick_file(personal_video, save=True)
    until("personal preview saved original video bytes", lambda: personal_video.exists() and personal_video.read_bytes() == video_sample.read_bytes())
    assert video_player() == player
    app.xdo("windowactivate", "--sync", player)
    until("personal download kept its yellow frame", lambda: min(video_frame()[:2]) > 200)
    print("PASS: preview video downloads cancelled without starting playback, saved original MP4 bytes through shipped and personal timelines, and kept the native player on its paused frame.", flush=True)
    app.xdo("windowactivate", "--sync", app.window)
    app.press_button("Close room preview")
    until("closing preview stopped its native video player", lambda: not video_player())
    print("PASS: preview video waited for Play, showed the original blue frame, sought to yellow while paused, survived personal-mod replacement, and closed with the preview.", flush=True)
    app.press_button("Explore Public Rooms")
    app.press_button("Search public rooms")
    app.press_button("GuestGallery")
    app.press_button("Play preview video: PreviewClip.mp4")
    player = until("personal preview opened native video", video_player)
    until("personal preview video showed its first frame", lambda: video_frame()[2] > 200)
    app.xdo("windowactivate", "--sync", app.window)
    refused_video = artifacts / "redacted-video.mp4"
    app.press_button("Download preview video: PreviewClip.mp4")
    until("preview video Save dialog open", lambda: app.xdo("getactivewindow").stdout.strip() not in ("", app.window, player))
    api(f"rooms/{gallery}/redact/{video_event}/preview-video-redaction", {}, owner, "PUT")
    app.pick_file(refused_video, save=True)
    app.see("attachment", left=440)
    assert not refused_video.exists()
    until("redaction closed the preview video player", lambda: not video_player())
    until("redaction removed preview video control", lambda: "Play preview video: PreviewClip.mp4" not in json.loads(app.accessible_controls()))
    assert "Download preview video: PreviewClip.mp4" not in json.loads(app.accessible_controls())
    until("redaction removed video thumbnail pixels", lambda: app.color_area((179, 79, 194), "680x740+440+0") == 0)
    layout_file.write_text(original_layout)
    app.button_bounds("Close room preview")
    print("PASS: a personal timeline played video through the shared preview API; live redaction closed its player and removed the action.", flush=True)
    print("PASS: redacting preview video while Save was open prevented the write and removed its download action.", flush=True)
    print("PASS: video thumbnails rendered through opaque media IDs, opened the player, updated after an edit across shipped and personal timelines, and disappeared after redaction.", flush=True)
    members = api(f"rooms/{gallery}/members", None, owner, "GET")["chunk"]
    assert not any(event["state_key"] == original["session"]["user_id"] for event in members)
    app.run("import", "-window", app.window, str(artifacts / "directory-history.png"))
    app.press_button("Cancel")
    app.press_button("Explore Public Rooms")
    app.press_button("Search public rooms")
    app.button_bounds("GuestGarden")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    print("PASS: guest directory entries previewed public history without joining, including a room forbidding guest membership. Cancellation retained the directory results and guest identity.", flush=True)
    app.click("Name", left=70, right=438)
    app.xdo("type", room)
    app.press_button("Join by ID or alias")
    app.see("GuestMarigold")
    until("guest selected public room", lambda: app.selected() == room)
    app.button_bounds("Sign in to send messages")
    controls = json.loads(app.accessible_controls())
    assert "Send message" not in controls and "Attach a file" not in controls, controls
    app.open_room_people()
    app.button_bounds("View member profile: alice", 800, 1120)
    assert not app.accessible_controls("--bounds", "Invite", "800", "1120").strip()
    app.press_button("Search room members")
    app.xdo("type", "alice")
    until("guest filtered People", lambda: "Results: 1" in json.loads(app.accessible_controls("--status")))
    assert not app.accessible_controls("--bounds", "Invite", "800", "1120").strip()
    app.press_button("Close")
    print("PASS: the guest could filter People by name. Neither the full list nor the search results offered Invite.", flush=True)
    app.press_button("Room info")
    app.press_button("Files")
    for action, continuation in (("Sign in to view files", "Continue to sign in"),
                                 ("Create account to view files", "Continue to create an account")):
        app.press_button(action)
        app.button_bounds(continuation)
        app.press_button("Cancel")
        app.button_bounds("Sign in to view files")
    assert "Load earlier files" not in json.loads(app.accessible_controls())
    app.press_button("Back to room info")
    app.button_bounds("Files")
    print("PASS: both guest authentication prompts returned to Files on cancellation. Back reopened Room info.", flush=True)
    api(f"rooms/{room}/state/im.vector.modular.widgets/fern",
        {"type":"m.custom", "name":"Fern", "url":"https://widgets.example/fern"}, owner, "PUT")
    api(f"rooms/{room}/state/io.element.widgets.layout/",
        {"widgets":{"fern":{"container":"center"}}}, owner, "PUT")
    until("guest saw shared layout notice", lambda:
          "alice has updated the room layout" in json.loads(app.accessible_controls("--status")))
    app.press_button("Extensions")
    app.button_bounds("Sign in to use extensions")
    assert {"Add extensions", "Open Fern fern", "Unmaximise", "Load widget", "Set layout for everyone"}.isdisjoint(
        json.loads(app.accessible_controls()))
    for action, continuation in (("Sign in to use extensions", "Continue to sign in"),
                                 ("Create account to use extensions", "Continue to create an account")):
        app.press_button(action)
        app.button_bounds(continuation)
        app.press_button("Cancel")
        app.button_bounds("Sign in to use extensions")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Back to room info")
    app.button_bounds("Extensions")
    app.press_button("Close")
    print("PASS: the shared widget did not replace guest chat. Both authentication cancellations kept Extensions and the guest session.", flush=True)
    x, y, w, h = app.button_bounds("GuestGarden", 68, 440)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
    app.button_bounds("More Options: GuestGarden")
    assert "Notification options: GuestGarden" not in json.loads(app.accessible_controls())
    app.press_button("More Options: GuestGarden")
    app.button_bounds("Leave GuestGarden")
    assert {"Notifications for GuestGarden", "Favourite GuestGarden", "Set low priority for GuestGarden",
            "Move GuestGarden to section", "Mark GuestGarden as unread", "Mark GuestGarden as read"}.isdisjoint(
                json.loads(app.accessible_controls()))
    app.xdo("key", "Escape")
    until("guest menu closed", lambda: "Leave GuestGarden" not in json.loads(app.accessible_controls()))
    print("PASS: the guest room row and its menu omitted notification settings.", flush=True)
    for action, continuation in (("Sign in to send messages", "Continue to sign in"),
                                 ("Create account to chat", "Continue to create an account")):
        app.press_button(action)
        app.button_bounds(continuation)
        app.press_button("Cancel")
        app.see("GuestMarigold")
    print("PASS: the guest composer offered sign-in and registration instead of unavailable sending controls; both cancellations restored the timeline.", flush=True)
    assert "Guest access not allowed" not in " ".join(row["text"] for row in app.words())
    app.run("import", "-window", app.window, str(artifacts / "guest-history.png"))
    message = app.see("GuestMarigold", left=330)
    app.xdo("mousemove", "--window", app.window, int(message["left"]) + 20,
            int(message["top"]) + int(message["height"]) // 2, "click", 3)
    for action in ("Reply", "Reply in thread", "React", "Forward", "Report"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        app.button_bounds("Copy link")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Copy link")
    until("guest message permalink copied", lambda: root in app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout)
    until("guest message menu closed", lambda: "Copy link" not in json.loads(app.accessible_controls()))
    app.click("GuestPrimrose", left=330)
    try:
        app.button_bounds("Continue to create an account")
    except AssertionError:
        app.run("import", "-window", app.window, str(artifacts / "guest-poll-failure.png"))
        print("Guest poll controls:", app.accessible_controls(), flush=True)
        raise
    app.press_button("Cancel")
    app.see("GuestPrimrose")
    print("PASS: guest message actions opened registration without sending; cancellation kept the message menu and copying its permalink still worked.", flush=True)
    app.focus_button("Option 1, Yes")
    app.xdo("key", "Return")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    api(f"rooms/{room}/state/m.room.pinned_events", {"pinned":[poll]}, owner, "PUT")
    app.press_button("Room info")
    app.press_button("Pinned messages")
    app.see("GuestPrimrose", left=800)
    app.see("Yes", left=800)
    assert not app.accessible_controls("--bounds", "Option 1, Yes", "800", "1120").strip()
    app.press_button("Open menu")
    app.button_bounds("View in timeline", 800, 1120)
    assert {"Unpin", "Unpin all messages", "Delete", "Forward"}.isdisjoint(json.loads(app.accessible_controls()))
    app.run("import", "-window", app.window, str(artifacts / "guest-pinned-poll.png"))
    app.xdo("key", "Escape")
    app.press_button("Close")
    history = api(f"rooms/{room}/messages?dir=b&limit=10", None, owner, "GET")
    assert not any(e["type"] == "org.matrix.msc3381.poll.response" for e in history["chunk"])
    assert json.loads(session_file.read_text())["session"] == original["session"]
    api(f"rooms/{room}/state/m.room.pinned_events", {"pinned":[]}, owner, "PUT")
    print("PASS: Enter on a poll answer offered registration. The guest could read the pinned poll and open its menu without voting or changing pins.", flush=True)
    assert "Dismiss sections announcement" not in json.loads(app.accessible_controls())
    app.open_room_people()
    app.click("alice", left=app.member_text_x())
    for action in ("Send message to alice", "Verify User", "Ignore user", "Room moderation"):
        app.press_button(action)
        app.button_bounds("Continue to create an account")
        app.press_button("Cancel")
        app.button_bounds("Close profile")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Back to People")
    app.press_button("Close")
    print("PASS: guest directory creation and account-only profile actions opened registration; cancellation kept the profile, room and session.", flush=True)
    threads = until("room threads button", lambda: next((name for name in json.loads(app.accessible_controls())
        if name == "Threads" or name.startswith("Threads: ")), None))
    app.press_button(threads)
    app.button_bounds("Sign in to view threads")
    assert "Attach a file to thread" not in json.loads(app.accessible_controls())
    for action, continuation in (("Sign in to view threads", "Continue to sign in"),
                                 ("Create account to view threads", "Continue to create an account")):
        app.press_button(action)
        app.button_bounds(continuation)
        app.press_button("Cancel")
        app.button_bounds("Sign in to view threads")
        assert json.loads(session_file.read_text())["session"] == original["session"]
    app.run("import", "-window", app.window, str(artifacts / "guest-thread.png"))
    app.press_button("Close")
    assert "Guest access not allowed" not in " ".join(row["text"] for row in app.words())
    print("PASS: the guest Threads panel offered authentication without a forbidden thread-list request. Both cancellations retained the room and guest session.", flush=True)
    print("PASS: a guest found a public room through the directory and read its history.", flush=True)
    app.button_bounds("Quick settings")
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    app.button_bounds("End guest session")
    app.run("import", "-window", app.window, str(artifacts / "guest-session.png"))
    stop(app.app)
    app.start()
    app.button_bounds("Quick settings")
    app.see("GuestMarigold")
    assert app.selected() == room
    assert "Guest access not allowed" not in " ".join(row["text"] for row in app.words())
    app.xdo("key", "ctrl+comma")
    app.see("Guest")
    restored = json.loads(session_file.read_text())
    assert restored["session"] == original["session"]
    app.press_button("Back to chat")
    app.press_button("Account menu")
    app.button_bounds("Create account")
    controls = json.loads(app.accessible_controls())
    assert "Sign in" in controls and "Create account" in controls, controls
    assert not any(name in controls for name in ("Link new device", "Security & Privacy", "My profile")), controls
    app.run("import", "-window", app.window, str(artifacts / "guest-menu.png"))
    app.press_button("Sign in")
    app.button_bounds("Continue to sign in")
    app.press_button("Cancel")
    app.see("GuestMarigold")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    stop(app.app)
    config = app.config / "config.json"
    config.write_text(json.dumps({"setting_defaults":{"UIFeature.registration":False}}))
    app.start()
    app.see("GuestMarigold")
    app.button_bounds("Sign in to send messages")
    assert "Create account to chat" not in json.loads(app.accessible_controls())
    app.press_button(threads)
    app.button_bounds("Sign in to view threads")
    assert "Create account to view threads" not in json.loads(app.accessible_controls())
    app.press_button("Close")
    app.press_button("Room info")
    app.press_button("Extensions")
    app.button_bounds("Sign in to use extensions")
    assert "Create account to use extensions" not in json.loads(app.accessible_controls())
    app.press_button("Close")
    app.press_button("Create space")
    app.button_bounds("Continue to sign in")
    app.press_button("Cancel")
    app.see("GuestMarigold")
    assert json.loads(session_file.read_text())["session"] == original["session"]
    app.press_button("Account menu")
    app.button_bounds("Sign in")
    assert "Create account" not in json.loads(app.accessible_controls())
    app.press_button("Sign in")
    app.press_button("Continue to sign in")
    app.button_bounds("Sign in")
    assert "Create account" not in json.loads(app.accessible_controls())
    assert not session_file.exists()
    print("PASS: the guest account menu offered authentication instead of device and security actions. Cancel retained the guest and room; Continue ended the guest session.", flush=True)
    print("PASS: disabling registration hid guest registration in chat, Threads, the account menu and after sign-out. Create space offered sign-in and Cancel retained the room.", flush=True)
    stop(app.app)
    config.unlink()
    app.start()
    app.click("Homeserver", 30)
    app.xdo("type", server)
    app.press_button("Continue as guest")
    app.press_button("Account menu")
    app.press_button("Create account")
    app.button_bounds("Continue to create an account")
    app.press_button("Cancel")
    assert json.loads(session_file.read_text())["guest"] is True
    app.press_button("Account menu")
    app.press_button("Create account")
    app.press_button("Continue to create an account")
    app.button_bounds("Back to sign in")
    assert not session_file.exists()
    app.press_button("Back to sign in")
    app.button_bounds("Sign in")
    print("PASS: Create account retained the guest on cancellation and opened registration after confirmation.", flush=True)
    log = subprocess.run(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True).stdout
    assert "/sync?" in log
    assert "/account_data/m.secret_storage.default_key" not in log and "/room_keys/version" not in log
    print("PASS: Synapse received guest sync requests across registration and restart without any secret-storage or backup probes.", flush=True)
    stop(app.app)
    (app.config / "config.json").write_text(json.dumps({"disable_guests": True}))
    app.start()
    app.button_bounds("Sign in")
    assert "Continue as guest" not in json.loads(app.accessible_controls())
    print("PASS: deployment disable_guests removes guest entry after restart.", flush=True)
    app.sign_in("alice")
    assert app.session()["guest"] is False
    assert app.session()["session"]["user_id"] == "@alice:chatrix.test"
    app.button_bounds("Send message")
    app.button_bounds("More message options")
    print("PASS: ordinary sign-in after the guest flow stored Alice's authenticated session.", flush=True)
    bob = api("login", {"type": "m.login.password", "identifier": {
        "type": "m.id.user", "user": "bob"}, "password": "chatrix-test-password"})["access_token"]
    unjoined = api("createRoom", {"name": "UnjoinedGallery", "preset": "public_chat",
        "visibility": "public", "initial_state": [
            {"type": "m.room.history_visibility", "state_key": "", "content": {"history_visibility": "world_readable"}},
        ]}, bob)["room_id"]
    authenticated_target = api(f"rooms/{unjoined}/send/m.room.message/preview-authenticated",
        {"msgtype": "m.text", "body": "PreviewSorrel"}, bob, "PUT")["event_id"]
    previous_room = app.selected()
    x, y, _, height = app.button_bounds("Send message")
    app.xdo("mousemove", "--window", app.window, x - 45, y + height // 2, "click", 1,
            "type", "PreviewReturnDraft")
    app.press_button("Room info")
    app.button_bounds("Open room settings")
    app.open_directory()
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + unjoined)
    app.press_button("Open Matrix link")
    app.see("PreviewSorrel", left=440)
    signed_voice = api(f"rooms/{unjoined}/send/m.room.message/authenticated-voice", voice_content, bob, "PUT")["event_id"]
    app.button_bounds("Play preview voice message: PreviewVoice.ogg")
    app.audio_capture.unlink(missing_ok=True)
    start = len(listener_requests())
    drag_seek_bar(app, until, "Seek preview audio: PreviewVoice.ogg", .72)
    paused_at(6)
    assert 6000 <= voice_position(app, unjoined, signed_voice) < 7000
    app.press_button("Resume preview voice message: PreviewVoice.ogg")
    app.button_bounds("Pause preview voice message: PreviewVoice.ogg")
    app.button_bounds("Play preview voice message: PreviewVoice.ogg")
    until("signed-in voice played the sought tone", lambda: recorded_tone(app.audio_capture, 870))
    assert not recorded_tone(app.audio_capture, 455)
    app.focus_button("Play preview voice message: PreviewVoice.ogg")
    app.xdo("key", "Right")
    paused_at(5)
    check_voice_reads(start, unjoined, signed_voice)
    print("PASS: signed-in preview slider and arrow seeks played only the remaining tone and sent no Matrix writes.", flush=True)
    api(f"rooms/{unjoined}/send/m.room.message/authenticated-image",
        {**image_content, "body": "AuthenticatedPicture"}, bob, "PUT")
    app.see("AuthenticatedPicture", left=440)
    until("authenticated preview image", lambda: app.color_area((54, 162, 107), "680x740+440+0") > 5000)
    authenticated_video = api(f"rooms/{unjoined}/send/m.room.message/authenticated-video",
        {**edited_video_content, "body": "AuthenticatedClip.mp4"}, bob, "PUT")["event_id"]
    app.button_bounds("Play preview video thumbnail: AuthenticatedClip.mp4")
    until("authenticated preview video thumbnail", lambda: app.color_area((179, 79, 194), "680x740+440+0") > 5000)
    policy_path = "user/@alice:chatrix.test/account_data/io.element.msc4278.media_preview_config"
    try:
        original_policy = api(policy_path, None, owner, "GET")
    except HTTPError as error:
        if error.code != 404:
            raise
        original_policy = {}
    for policy in ("off", "private", "on"):
        api(policy_path, {**original_policy, "media_previews": policy}, owner, "PUT")
        if policy == "on":
            app.button_bounds("Play preview voice message: PreviewVoice.ogg")
            assert voice_position(app, unjoined, signed_voice) is None
            until("account enabled public preview image", lambda: app.color_area((54, 162, 107), "680x740+440+0") > 5000)
            until("account enabled public video thumbnail", lambda: app.color_area((179, 79, 194), "680x740+440+0") > 5000)
        else:
            app.see("hidden", left=440)
            until("account hid public preview image", lambda: app.color_area((54, 162, 107), "680x740+440+0") == 0)
            until("account hid public video thumbnail", lambda: app.color_area((179, 79, 194), "680x740+440+0") == 0)
            assert "Play preview video thumbnail: AuthenticatedClip.mp4" not in json.loads(app.accessible_controls())
            assert not app.accessible_controls("--slider-bounds", "Seek preview audio: PreviewVoice.ogg").strip()
            assert voice_position(app, unjoined, signed_voice) is None
    api(policy_path, original_policy, owner, "PUT")
    api(f"rooms/{unjoined}/redact/{signed_voice}/signed-voice-redaction", {}, bob, "PUT")
    until("signed-in voice removed", lambda: "Play preview voice message: PreviewVoice.ogg" not in json.loads(app.accessible_controls()))
    print("PASS: authenticated public previews respected account Off, Private-only and On media choices while keeping the open preview.", flush=True)
    def inline_decoders():
        return app.run("pgrep", "-x", "-P", str(app.app.pid), "ffmpeg", check=False).stdout.strip().splitlines()
    def inline_color(color):
        pixels = subprocess.check_output(["import", "-window", app.window, "-crop", "680x740+440+0",
            "-resize", "10%", "-depth", "8", "rgb:-"], env=app.env)
        return sum(g > 230 and b < 20 and (r > 230 if color == "yellow" else r < 20)
                   for r, g, b in zip(pixels[::3], pixels[1::3], pixels[2::3])) > 150
    assert not inline_decoders()
    settings_path = "user/@alice:chatrix.test/account_data/im.vector.web.settings"
    try:
        original_settings = api(settings_path, None, owner, "GET")
    except HTTPError as error:
        if error.code != 404:
            raise
        original_settings = {}
    app.audio_capture.unlink(missing_ok=True)
    api(settings_path, {**original_settings, "autoplayVideo": True}, owner, "PUT")
    until("public inline video advanced to yellow", lambda: inline_color("yellow"))
    assert inline_decoders() and not video_player() and not app.audio_capture.exists()
    app.run("import", "-window", app.window, str(artifacts / "inline-video-preview.png"))
    app.xdo("windowminimize", app.window)
    until("minimising released preview decoder", lambda: not inline_decoders())
    app.xdo("windowactivate", "--sync", app.window)
    until("restoring restarted preview decoder", inline_decoders)
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    until("personal preview played inline video", lambda: inline_color("yellow"))
    assert not video_player() and not app.audio_capture.exists()
    api(policy_path, {**original_policy, "media_previews": "off"}, owner, "PUT")
    until("media Off released preview decoder", lambda: not inline_decoders())
    app.see("hidden", left=440)
    api(policy_path, {**original_policy, "media_previews": "on"}, owner, "PUT")
    until("media On restarted preview decoder", inline_decoders)
    replacement_video = artifacts / "replacement-video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=lime:s=320x180:r=12:d=30",
        "-c:v", "libx264", "-g", "12", "-y", str(replacement_video)], check=True)
    with urlopen(Request(server + "/_matrix/media/v3/upload", replacement_video.read_bytes(), {
        "Authorization": "Bearer " + bob, "Content-Type": "video/mp4",
    })) as response:
        replacement_uri = json.load(response)["content_uri"]
    replacement_content = {**edited_video_content, "body": "AuthenticatedClip.mp4", "url": replacement_uri}
    api(f"rooms/{unjoined}/send/m.room.message/inline-video-replacement", {
        **replacement_content, "m.new_content": replacement_content,
        "m.relates_to": {"rel_type": "m.replace", "event_id": authenticated_video},
    }, bob, "PUT")
    until("replacement video showed green frames", lambda: inline_color("green"))
    until("replacement released the previous decoder", lambda: len(inline_decoders()) == 1)
    assert not video_player() and not app.audio_capture.exists()
    api(f"rooms/{unjoined}/redact/{authenticated_video}/inline-video-redaction", {}, bob, "PUT")
    until("redaction released preview decoder", lambda: not inline_decoders())
    until("redaction removed inline video frames", lambda: not inline_color("green"))
    print("PASS: public inline video stayed off by default, played muted when enabled, survived a personal timeline replacement, and released its decoder on minimise, media Off, source replacement and redaction.", flush=True)
    api(f"rooms/{unjoined}/send/m.room.message/inline-video-return",
        {**edited_video_content, "body": "AutoplayReturnClip.mp4"}, bob, "PUT")
    until("new preview clip started decoding", inline_decoders)
    app.press_button("Close room preview")
    until("closing preview released inline decoder", lambda: not inline_decoders())
    app.open_directory()
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + unjoined)
    app.press_button("Open Matrix link")
    until("reopening preview restarted inline decoder", inline_decoders)
    api(settings_path, original_settings, owner, "PUT")
    until("disabling autoplay released preview decoder", lambda: not inline_decoders())
    until("disabling autoplay restored still thumbnail", lambda: app.color_area((179, 79, 194), "680x740+440+0") > 5000)
    api(policy_path, original_policy, owner, "PUT")
    layout_file.write_text(original_layout)
    assert not video_player() and not app.audio_capture.exists()
    print("PASS: closing the preview stopped inline video; reopening restarted it, and disabling autoplay restored the still thumbnail without opening audio or a player window.", flush=True)
    colors = ["#324dea", "#f14279"]
    crop = "680x740+440+0"
    gif = subprocess.check_output(["magick", "-delay", "45", "-size", "96x64",
        "xc:" + colors[0], "xc:" + colors[1], "-loop", "0", "gif:-"])
    with urlopen(Request(server + "/_matrix/media/v3/upload", gif, {
        "Authorization": "Bearer " + bob, "Content-Type": "image/gif",
    })) as response:
        gif_uri = json.load(response)["content_uri"]
    gif_event = api(f"rooms/{unjoined}/send/m.room.message/preview-gif", {
        "msgtype": "m.image", "body": "PreviewIris", "url": gif_uri,
        "info": {"mimetype": "image/gif", "w": 96, "h": 64, "size": len(gif)},
    }, bob, "PUT")["event_id"]
    control = "Open preview image: PreviewIris"
    app.xdo("mousemove", "--window", app.window, 25, 30)
    x, y, w, h = app.button_bounds(control)
    still = check_playback(app, until, False, colors, crop)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2)
    check_playback(app, until, True, colors, crop)
    app.xdo("mousemove", "--window", app.window, 25, 30)
    until("pointer exit restored GIF thumbnail", lambda: colors_in(app, colors, crop) == still)
    check_playback(app, until, False, colors, crop)
    until("focus preview GIF", lambda: app.accessible_controls("--focus-if-present", control).strip() == "focused")
    check_playback(app, until, True, colors, crop)
    app.xdo("key", "Tab")
    until("Tab left preview GIF", lambda: control not in json.loads(app.accessible_controls("--focused")))
    until("focus exit restored GIF thumbnail", lambda: colors_in(app, colors, crop) == still)
    check_playback(app, until, False, colors, crop)
    print("PASS: public preview GIFs stayed still by default, played on hover and keyboard focus, and stopped on pointer exit and Tab.", flush=True)
    api(settings_path, {**original_settings, "autoplayGifs": True}, owner, "PUT")
    check_playback(app, until, True, colors, crop)
    app.press_button(control)
    app.press_button("Rotate right")
    check_playback(app, until, True, colors, "350x350+385+220")
    app.xdo("key", "Escape")
    layout_file.write_text(original_layout.replace('"mod":"timeline"', '"mod":"live-preview-timeline"'))
    app.see("Personal", left=440)
    check_playback(app, until, True, colors, crop)
    api(policy_path, {**original_policy, "media_previews": "private"}, owner, "PUT")
    app.see("hidden", left=440)
    until("private-only hid GIF", lambda: not colors_in(app, colors, crop))
    assert control not in json.loads(app.accessible_controls())
    api(policy_path, original_policy, owner, "PUT")
    check_playback(app, until, True, colors, crop)
    api(f"rooms/{unjoined}/redact/{gif_event}/gif-redaction", {}, bob, "PUT")
    until("redaction removed animated GIF", lambda: not colors_in(app, colors, crop))
    assert control not in json.loads(app.accessible_controls())
    api(settings_path, {**original_settings, "ctrlFForSearch": True}, owner, "PUT")
    layout_file.write_text(original_layout)
    print("PASS: GIF autoplay followed the account in shipped and personal public previews and the rotated viewer. Private-only hid the animation and redaction removed it.", flush=True)
    stop(app.app)
    app.start()
    app.button_bounds("Play preview video: AutoplayReturnClip.mp4")
    assert app.selected() == previous_room
    app.xdo("key", "ctrl+f")
    print("PASS: restarting an authenticated preview retained the previous selected room behind its read-only history.", flush=True)
    controls = json.loads(app.accessible_controls())
    assert not any(name in controls for name in
                   ("Send message", "Attach a file", "Room info", "Open room settings", "Search this room")), controls
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    app.button_bounds("Play preview video: AutoplayReturnClip.mp4")
    grip = json.loads(app.accessible_controls("--splitter-bounds", "Resize rooms"))
    assert grip == [68, 0, 14, 740], grip
    for label in ("Refresh preview history", "Close room preview", "Load earlier preview messages"):
        x, _, width, _ = app.button_bounds(label)
        assert grip[0] + grip[2] <= x and x + width <= 640, (label, x, width)
    app.press_button("Refresh preview history")
    app.button_bounds("Play preview video: AutoplayReturnClip.mp4")
    app.run("import", "-window", app.window, str(artifacts / "narrow-preview.png"))
    app.press_button("Close room preview")
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    print("PASS: the 640 px preview kept history, refresh and close controls visible with the room list collapsed. Closing from the timeline returned to the previous room.", flush=True)
    app.see("PreviewReturnDraft", left=440)
    app.button_bounds("Send message")
    app.button_bounds("Open room settings")
    assert "Search all rooms" not in json.loads(app.accessible_controls())
    app.xdo("key", "ctrl+f")
    app.button_bounds("Search all rooms")
    app.xdo("key", "Escape")
    app.see("PreviewReturnDraft", left=440)
    api(settings_path, original_settings, owner, "PUT")
    print("PASS: Ctrl+F left the room behind public history alone and opened search once the preview closed.", flush=True)
    assert app.selected() == previous_room
    members = api(f"rooms/{unjoined}/members", None, bob, "GET")["chunk"]
    assert not any(event["state_key"] == "@alice:chatrix.test" for event in members)
    print("PASS: authenticated preview hid the previous room's composer, header actions and details. Cancelling restored the same room, draft and details without joining the previewed room.", flush=True)
    api(f"rooms/{previous_room}/state/im.vector.modular.widgets/fern",
        {"type": "m.custom", "name": "PreviewFern", "url": "https://widgets.example/fern"}, owner, "PUT")
    layout = {"widgets": {"fern": {"container": "center"}}}
    api(f"rooms/{previous_room}/state/io.element.widgets.layout/", layout, owner, "PUT")
    app.button_bounds("Unmaximise")
    app.button_bounds("Open room settings")
    app.open_directory()
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + unjoined)
    app.press_button("Open Matrix link")
    app.button_bounds("Play preview video: AutoplayReturnClip.mp4")
    controls = json.loads(app.accessible_controls())
    assert not any(name in controls for name in
                   ("Unmaximise", "Minimise", "Load widget", "Show chat", "Open room settings")), controls
    app.run("import", "-window", app.window, str(artifacts / "preview-over-widget.png"))
    app.press_button("Cancel")
    app.button_bounds("Unmaximise")
    app.button_bounds("Open room settings")
    app.press_button("Show chat")
    app.see("PreviewReturnDraft", left=440)
    assert api(f"rooms/{previous_room}/state/io.element.widgets.layout/", None, owner, "GET") == layout
    assert app.selected() == previous_room
    print("PASS: public history replaced the previous room's maximised widget. Closing the preview restored the widget and details; Show chat restored the draft without changing the saved widget layout.", flush=True)
    for index in range(40):
        api(f"rooms/{unjoined}/send/m.room.message/authenticated-later-{index}",
            {"msgtype": "m.text", "body": f"AuthenticatedLater{index:02}"}, bob, "PUT")
    app.open_directory()
    app.click("Name", left=70, right=438)
    app.xdo("type", "https://matrix.to/#/" + unjoined + "/" + authenticated_target)
    app.press_button("Open Matrix link")
    app.see("PreviewSorrel", left=440)
    api(f"rooms/{unjoined}/send/m.room.message/authenticated-older-edit", {
        "msgtype": "m.text", "body": "* AuthenticatedEdited",
        "m.new_content": {"msgtype": "m.text", "body": "AuthenticatedEdited"},
        "m.relates_to": {"rel_type": "m.replace", "event_id": authenticated_target},
    }, bob, "PUT")
    app.see("AuthenticatedEdited", left=440)
    api(f"rooms/{unjoined}/redact/{authenticated_target}/authenticated-older-redaction", {}, bob, "PUT")
    app.see("Removed", left=440)
    members = api(f"rooms/{unjoined}/members", None, bob, "GET")["chunk"]
    assert not any(event["state_key"] == "@alice:chatrix.test" for event in members)
    app.press_button("Close room preview")
    app.see("PreviewReturnDraft", left=440)
    print("PASS: an authenticated unjoined preview received older-message edits and redactions through the event stream and restored the previous draft without membership.", flush=True)

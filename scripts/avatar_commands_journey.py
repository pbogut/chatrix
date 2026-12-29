"""Change three different pictures from the room composer."""
import json
import os
import subprocess
from threading import Event
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

from room_loading_journey import matrix_proxy


def run(alice, bob, server, root, until, cleanup):
    reject, pause, uploading, resume = Event(), Event(), Event(), Event()
    deny_picture = Event()
    def permissions(result):
        if deny_picture.is_set():
            result["capabilities"]["m.profile_fields"] = {"enabled": True, "disallowed": ["avatar_url"]}
    membership_requests = []
    cleanup.callback(resume.set)
    def intercept(path, body):
        if resume.is_set() and unquote(path).endswith("/" + unquote(member)):
            membership_requests.append("write" if body else "read")
        if not path.endswith("/upload"):
            return
        if reject.is_set():
            return {"errcode":"M_TOO_LARGE", "error":"Picture exceeds the test limit"}
        if pause.is_set():
            uploading.set()
            if not resume.wait(40):
                return {"errcode":"M_UNKNOWN", "error":"Upload was not released"}
    alice.login(server=matrix_proxy(server, cleanup, intercept, edit_capabilities=permissions))
    def api(app, path, value=None):
        req = Request(server + "/_matrix/client/v3/" + path,
                      headers={"Authorization":"Bearer " + app.session()["session"]["access_token"], "Content-Type":"application/json"},
                      data=None if value is None else json.dumps(value).encode(), method="GET" if value is None else "PUT")
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    def original_image(uri):
        media = server + "/_matrix/client/v1/media/download/" + uri.removeprefix("mxc://")
        with urlopen(Request(media, headers={"Authorization":"Bearer " + bob.session()["session"]["access_token"]})) as result:
            return result.read()
    room = alice.selected()
    state = "rooms/" + quote(room, safe="") + "/state/"
    alice_id = quote(alice.session()["session"]["user_id"], safe="")
    bob_id = quote(bob.session()["session"]["user_id"], safe="")
    profile = "profile/" + alice_id + "/avatar_url"
    member = state + "m.room.member/" + alice_id
    bob_picture = api(bob, "profile/" + bob_id + "/avatar_url")["avatar_url"]
    alice.click("DM", left=70, right=438)
    alice.type_message("Amaranth")
    alice.xdo("key", "ctrl+alt+h")
    add_photo = "Add a photo so people know it's you."
    alice.press_button(add_photo)
    alice.pick_file(None)
    alice.button_bounds(add_photo)
    assert not api(bob, "profile/" + alice_id).get("avatar_url")
    sample = root / "tangerine.png"
    subprocess.run(["convert", "-size", "80x80", "xc:#db6b29", str(sample)], check=True)
    alice.press_button(add_photo)
    alice.pick_file(sample)
    alice.button_bounds("Save picture")
    alice.see("preview")
    assert not api(bob, "profile/" + alice_id).get("avatar_url")
    alice.press_button("Save picture")
    until("Bob sees the new account picture", lambda: api(bob, "profile/" + alice_id).get("avatar_url"))
    alice.button_bounds("Remove picture")
    alice.press_button("Back to Home")
    def saved_picture():
        x, y, w, h = alice.button_bounds("My profile")
        return alice.color_area((219, 107, 41), f"{w}x{h}+{x}+{y}") > 1500
    until("saved picture on Home", saved_picture)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    until("saved picture on Home after restart", saved_picture)
    alice.press_button("My profile")
    picture = "View profile picture: alice"
    alice.focus_button(picture)
    alice.xdo("key", "Return")
    alice.button_bounds("Download image")
    controls = json.loads(alice.accessible_controls())
    assert not {"Image options", "View image in room"} & set(controls)
    assert not any(name.startswith("View sender profile:") for name in controls)
    until("Alice's original picture", lambda: alice.color_area((219, 107, 41), "100x100+510+360") >= 6300)
    alice.press_button("Rotate right")
    alice.press_button("Download image")
    saved = root / "saved-profile.png"
    alice.pick_file(saved, save=True)
    uploaded = original_image(api(bob, profile)["avatar_url"])
    until("original profile picture saved", lambda: saved.exists() and saved.read_bytes() == uploaded)
    alice.xdo("key", "Escape")
    alice.button_bounds(picture)
    until("picture regained focus", lambda: picture in json.loads(alice.accessible_controls("--focused")))
    alice.press_button("Close profile")
    print("PASS: Enter opened the original profile picture. Download saved the original PNG after rotation and Escape restored focus to the picture.", flush=True)
    print("PASS: cancelling the Home camera and previewing a file left Alice's profile unchanged. Save published the picture to Bob. The picture reopened Alice's profile after restart.", flush=True)
    previous = api(bob, profile)["avatar_url"]
    replacement = root / "iris.png"
    subprocess.run(["convert", "-size", "80x80", "xc:#7442c8", str(replacement)], check=True)
    def rejected_picture(page, path, original):
        alice.open_settings()
        alice.press_button(page)
        alice.press_button("Choose picture")
        alice.pick_file(replacement)
        alice.button_bounds("Cancel picture change")
        assert "Remove picture" not in json.loads(alice.accessible_controls())
        reject.set()
        alice.press_button("Save picture")
        until("upload error in " + page, lambda: "test limit" in alice.accessible_controls("--status"))
        reject.clear()
        alice.see("limit")
        assert api(bob, path)["avatar_url"] == original
        assert alice.swatch((116, 66, 200)) and alice.swatch((219, 107, 41))
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/" + page + ".png")
        alice.press_button("Cancel picture change")
        alice.button_bounds("Remove picture")
        until("only the saved photo remains", lambda: alice.swatch((219, 107, 41)) and not alice.swatch((116, 66, 200)))
        assert "Save picture" not in json.loads(alice.accessible_controls())
        assert api(bob, path)["avatar_url"] == original
    rejected_picture("My profile", profile, previous)
    alice.press_button("Remove picture")
    until("no account photo on Bob", lambda: not api(bob, "profile/" + alice_id).get("avatar_url"))
    until("remove hidden after removal", lambda: "Remove picture" not in json.loads(alice.accessible_controls()))
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    alice.button_bounds(add_photo)
    print("PASS: a rejected picture stayed in preview while Bob saw the saved photo. Cancel restored the old picture. Remove cleared it on Bob and restored the Home camera.", flush=True)
    alice.press_button(add_photo)
    alice.pick_file(replacement)
    alice.button_bounds("Save picture")
    pause.set()
    alice.press_button("Save picture")
    try:
        until("account picture uploading", uploading.is_set)
        deny_picture.set()
    finally:
        pause.clear()
        resume.set()
    until("picture revoked during upload", lambda: "does not allow changing the profile picture" in alice.accessible_controls("--status"))
    resume.clear()
    uploading.clear()
    assert not {"Choose picture", "Save picture", "Remove picture"} & set(json.loads(alice.accessible_controls()))
    assert alice.swatch((116, 66, 200))
    alice.press_button("Cancel picture change")
    until("revoked picture preview discarded", lambda: not alice.swatch((116, 66, 200)))
    alice.press_button("Back to Home")
    alice.button_bounds("My profile", 440, 1120)
    assert add_photo not in json.loads(alice.accessible_controls())
    assert not api(bob, "profile/" + alice_id).get("avatar_url")
    deny_picture.clear()
    print("PASS: denying avatar_url during upload kept the picture off Bob's profile view. Alice could discard the preview and Home withdrew the camera.", flush=True)
    alice.all_rooms()
    alice.click("Encrypted", left=70, right=438)
    alice.send("/myavatar " + bob_picture)
    until("Alice's global picture changed", lambda: api(bob, profile).get("avatar_url") == bob_picture)
    until("Alice's new picture on the rail", lambda: alice.color_area((42, 191, 206), "67x54+0+0") > 500)
    original = api(alice, state + "m.room.avatar")
    alice.send("/roomavatar")
    alice.pick_file(None)
    alice.see("Send", left=440)
    assert api(bob, state + "m.room.avatar") == original
    alice.send("/roomavatar")
    alice.pick_file(sample)
    alice.see("preview")
    assert api(bob, state + "m.room.avatar") == original
    alice.press_button("Save changes")
    until("room picture saved", lambda: api(bob, state + "m.room.avatar") != original)
    room_picture = api(bob, state + "m.room.avatar")["url"]
    until("new room picture reached Bob's header", lambda: bob.color_area((219, 107, 41), "60x60+440+0") > 700)
    alice.press_button("Back to chat")
    current = api(alice, member)
    api(alice, member, {**current, "displayname":"Clementine", "org.example.garden":{"bed":3}})
    bob.see("Clementine", left=800)
    bob.open_member("Clementine")
    picture = "View profile picture: Clementine"
    x, y, w, h = bob.button_bounds(picture)
    bob.xdo("mousemove", "--window", bob.window, x+w//2, y+h//2, "click", 1)
    bob.button_bounds("Close image")
    until("Bob sees the original blue picture", lambda: bob.color_area((42, 191, 206), "100x100+510+360") >= 4000)
    alice.send("/myroomavatar " + room_picture)
    until("room profile updated", lambda: api(bob, member).get("avatar_url") == room_picture)
    until("replacement closed the old picture", lambda: "Close image" not in json.loads(bob.accessible_controls()))
    bob.button_bounds(picture)
    until("replacement reached the open profile", lambda: bob.color_area((219, 107, 41), f"{w}x{h}+{x}+{y}") > 2500)
    bob.press_button("Back to People")
    print("PASS: changing Clementine's room picture closed Bob's viewer and updated her open profile.", flush=True)
    saved = api(bob, member)
    assert saved["displayname"] == "Clementine" and saved["org.example.garden"] == {"bed":3}
    rejected_picture("My room profile", member, room_picture)
    assert api(bob, member) == saved
    print("PASS: rejecting and cancelling a room profile upload kept Clementine's photo, name and custom membership data.", flush=True)
    alice.press_button("Choose picture")
    alice.pick_file(replacement)
    alice.button_bounds("Save picture")
    pause.set()
    alice.press_button("Save picture")
    try:
        until("room profile upload started", uploading.is_set)
        alice.see("Uploading")
        changed = {**saved, "displayname":"Iris", "org.example.garden":{"bed":4, "plot":{"row":2}}}
        api(alice, member, changed)
        assert api(bob, member) == changed
    finally:
        pause.clear()
        resume.set()
    alice.button_bounds("Remove picture")
    assert membership_requests == ["read", "write"], membership_requests
    new_member = api(bob, member)
    member_picture = new_member["avatar_url"]
    assert member_picture != room_picture and new_member == {**changed, "avatar_url":member_picture}, new_member
    bob.see("Iris", left=800)
    until("purple profile picture on Bob", lambda: bob.color_area((116, 66, 200), "320x740+800+0") > 250)
    alice.press_button("Back to settings")
    alice.press_button("My room profile")
    alice.see("Iris")
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    print("PASS: Bob saw the purple room profile picture. The name Iris and nested data written during upload survived saving and reopening.", flush=True)
    assert api(bob, profile)["avatar_url"] == bob_picture
    bob.send("/roomavatar " + bob_picture)
    bob.see("role", left=440)
    assert api(alice, state + "m.room.avatar")["url"] == room_picture
    alice.send("/roomavatar " + bob_picture)
    until("existing room media selected", lambda: api(bob, state + "m.room.avatar").get("url") == bob_picture)
    camera = "Add a photo, so people can easily spot your room."
    assert camera not in json.loads(alice.accessible_controls())
    api(alice, state + "m.room.avatar/", {})
    def show_intro(app):
        # Ctrl+Home moves the draft caret while the composer has focus.
        app.xdo("mousemove", "--window", app.window, 598, 375, "click", "--repeat", 18, 4)
        app.button_bounds("Expand")
    for app in (alice, bob):
        show_intro(app)
    alice.button_bounds(camera)
    until("Bob sees the room fallback", lambda: bob.color_area((42, 191, 206), "60x60+440+0") == 0)
    assert camera not in json.loads(bob.accessible_controls())
    alice.press_button(camera)
    alice.pick_file(None)
    alice.button_bounds(camera)
    assert not api(bob, state + "m.room.avatar").get("url")
    alice.press_button(camera)
    alice.pick_file(sample)
    alice.button_bounds("Save changes")
    assert not api(bob, state + "m.room.avatar").get("url")
    alice.press_button("Save changes")
    until("room photo in Bob's header", lambda: bob.color_area((219, 107, 41), "60x60+440+0") > 700)
    alice.press_button("Back to chat")
    until("room camera removed", lambda: camera not in json.loads(alice.accessible_controls()))
    assert api(bob, state + "m.room.avatar")["url"].startswith("mxc://")
    assert api(bob, profile)["avatar_url"] == bob_picture and api(bob, member) == new_member
    print("PASS: only the owner saw the room camera after removal. Cancellation and preview left the room empty of photos. Saving put the new photo in Bob's header and preserved both profile pictures.", flush=True)
    view = "View room picture: Encrypted workshop"
    show_intro(alice)
    alice.press_button(view)
    alice.press_button("Download image")
    saved_photo = root / "room-photo.png"
    alice.pick_file(saved_photo, save=True)
    uri = api(bob, state + "m.room.avatar")["url"]
    original_bytes = original_image(uri)
    until("original room photo on disk", lambda: saved_photo.exists() and saved_photo.read_bytes() == original_bytes)
    api(alice, state + "m.room.avatar/", original)
    alice.button_bounds("Send message")
    assert "Close image" not in json.loads(alice.accessible_controls())
    until("restored workshop photo", lambda: alice.color_area((237, 74, 163), "60x60+440+0") > 700)
    print("PASS: the viewer downloaded the original room picture byte for byte and closed when the picture changed.", flush=True)
    alice.send("/myavatar https://example.org/picture.png")
    alice.see("media", left=440)
    assert api(bob, profile)["avatar_url"] == bob_picture
    alice.click("DM", left=70, right=438)
    alice.see("Amaranth", left=440)
    print("PASS: /myavatar changed the account picture on the rail. Cancelling /roomavatar kept the old picture; previewing and saving a file changed Bob's header. /myroomavatar preserved the room display name, custom membership field and account avatar. Only the owner could change the room picture by MXC. An HTTPS URL was rejected and the DM draft survived.", flush=True)

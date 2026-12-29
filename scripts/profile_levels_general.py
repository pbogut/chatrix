"""Verify the effects of name and picture levels with both General forms open."""
import json
import subprocess
from contextlib import contextmanager
from threading import Event
from urllib.parse import quote
from urllib.request import Request, urlopen

from playwright.sync_api import expect

from devtools_journey import matrix
from permission_defaults_journey import BOB, OUTPUT, buttons, pair
from profile_retry_journey import field, picture
from room_loading_journey import matrix_proxy
from unban_permissions_journey import POWER


class ProfileWrites:
    """Pause one Chatrix state PUT after its permission check, before Synapse."""

    def __init__(self, bob, server):
        self.sent = []
        self.pause = None
        self.resume = Event()
        self.waiting = Event()
        bob.login(server=matrix_proxy(server, bob.cleanup, self.intercept))
        bob.cleanup.callback(self.resume.set)

    def intercept(self, path, body):
        key = POWER if path.rstrip("/").endswith("/state/" + POWER) else field(path)
        if body and key:
            self.sent.append((key, None if key == "upload" else json.loads(body)))
            if key == self.pause:
                self.waiting.set()
                assert self.resume.wait(45)

    @contextmanager
    def hold(self, bob, key, button):
        self.pause = key
        self.resume.clear()
        self.waiting.clear()
        try:
            bob.press_button(button)
            assert self.waiting.wait(12), self.sent
            yield
        finally:
            self.pause = None
            self.resume.set()


def general(page, kind, target, other, bob, server, event, set_level, writes, until):
    space = kind == "space"
    member = bob.session()["session"]
    profile = "profile/" + quote(BOB, safe="")
    membership = "m.room.member/" + quote(BOB, safe="")

    def snapshot(room):
        result = {}
        for key in ("name", "avatar"):
            saved = event(room, "m.room." + key)
            result[key] = (saved["event_id"], saved["content"])
        return result

    def synced(snapshot):
        for key, (event_id, _) in snapshot.items():
            page.wait_for_function("""([room, type, id]) => window.mxMatrixClientPeg.get().getRoom(room)
                .currentState.getStateEvents(type, "").getId() === id""",
                                   arg=[target, "m.room." + key, event_id])

    def independent():
        return (matrix(server, member, profile), snapshot(other),
                [event(r, membership)["event_id"] for r in (target, other)])

    original = independent()
    before = snapshot(target)
    if space:
        bob.press_button("Lab")
        bob.space_menu("Space settings")
    else:
        bob.type_message("PetalDraft")
        if "Open room settings" not in buttons(bob):
            bob.press_button("Room info")
        bob.press_button("Open room settings")
    bob.button_bounds("Choose picture")
    page.get_by_role("tab", name="General", exact=True).click()
    form = page.locator(".mx_SpaceBasicSettings" if space else ".mx_RoomProfileSettings")
    name = form.get_by_role("textbox").first
    save = (page if space else form).get_by_role("button", name="Save Changes" if space else "Save", exact=True)
    expect(name).to_have_value(before["name"][1]["name"])
    name.fill("Cedar")
    set_level("name", 51)
    until("read-only name", lambda: "Name: " + before["name"][1]["name"] in bob.accessible_controls("--status"))
    bob.button_bounds("Choose picture")
    expect(name).to_have_value("Cedar")

    def put(key):
        return page.expect_response(lambda r: r.request.method == "PUT" and "/state/m.room." + key in r.url)

    def retry(key):
        with put(key) as denied:
            save.click()
        assert denied.value.status == 403 and denied.value.json()["errcode"] == "M_FORBIDDEN"
        expect(name).to_have_value("Cedar")
        if space:
            expect(page.locator(".mx_SpaceRoomView_errorText")).to_be_visible()
        else:
            expect(save).to_be_disabled()
        assert snapshot(target) == before and independent() == original
        set_level(key, 50)
        # Element clears the room's touched flags before sending. Touch Name
        # again without changing the intended value or reselecting the file.
        if not space:
            name.fill("Ceda")
            name.fill("Cedar")
        with put(key) as accepted:
            save.click()
        assert accepted.value.ok
        before[key] = (accepted.value.json()["event_id"], accepted.value.request.post_data_json)
        assert snapshot(target) == before
        synced(before)

    retry("name")
    assert before["name"][1] == {"name": "Cedar"}
    form.locator('input[type="file"]').set_input_files(picture(OUTPUT / f"{kind}-mint.png", "#47a37c"))
    expect(form.locator('img[src^="data:"]')).to_be_visible()
    set_level("avatar", 51)
    until("picture permission withdrawn", lambda: "Choose picture" not in buttons(bob))
    retry("avatar")
    assert before["avatar"][1]["url"].startswith("mxc://")
    until("Element picture in Chatrix", lambda: bob.swatch((71, 163, 124)))
    assert independent() == original
    print(f"PASS: Element {kind} rename and picture at 51 each got 403. Both retries at 50 reached Chatrix.", flush=True)

    draft = "Orchid" if space else "Rowan"
    color = (116, 66, 200) if space else (219, 107, 41)
    bob.xdo("mousemove", "--window", bob.window, 560, 580, "click", "--repeat", 12, 5)
    bob.click("Name", 28)
    bob.check_focused_text("Cedar")
    bob.xdo("type", draft)
    bob.check_focused_text(draft)
    bob.press_button("Choose picture")
    bob.pick_file(picture(OUTPUT / f"{draft}.png", "#%02x%02x%02x" % color))
    until("local preview", lambda: bob.swatch(color))
    writes.sent.clear()

    def can_save():
        return bob.accessible_controls("--can-press", "Save changes").strip() == "true"

    def blocked(key):
        warning = "change this picture" if key == "avatar" else "save this text"
        until(warning, lambda: "no longer have permission to " + warning in bob.accessible_controls("--status"))
        assert not can_save() and bob.swatch(color)
        if key == "name":
            assert "Name: " + draft in bob.accessible_controls("--status")
            bob.button_bounds("Choose picture")
        else:
            assert {"Choose picture", "Remove picture", "Change space picture"}.isdisjoint(buttons(bob))
        assert snapshot(target) == before and independent() == original

    for key in ("avatar", "name"):
        set_level(key, 51)
        blocked(key)
        set_level(key, 50)
        until("Save restored", can_save)
    assert not writes.sent
    print(f"PASS: Live {kind} revocations disabled Save separately, kept both drafts and sent nothing.", flush=True)

    for key in ("name", "avatar"):
        with writes.hold(bob, key, "Save changes"):
            if key == "avatar":
                # The rename succeeded before this upload. Retry must skip it.
                new = snapshot(target)["name"]
                assert new[0] != before["name"][0] and new[1] == {"name": draft}
                before["name"] = new
            set_level(key, 51)
        until("Synapse refusal", lambda: "403 / M_FORBIDDEN" in bob.accessible_controls("--status"))
        blocked(key)
        if key == "avatar":
            pair(page, bob, f"profile-denied-{kind}")
        set_level(key, 50)
        until("retry enabled", can_save)

    bob.press_button("Save changes")
    until("retry saved", lambda: "Save changes" not in buttons(bob))
    current = snapshot(target)
    synced(current)
    assert current["name"] == before["name"] and current["avatar"][0] != before["avatar"][0]
    avatar = current["avatar"][1]
    assert avatar["url"].startswith("mxc://") and avatar != before["avatar"][1]
    assert writes.sent == [("name", {"name": draft})] * 2 + [("upload", None)] + [("avatar", avatar)] * 2
    media = server + "/_matrix/client/v1/media/download/" + avatar["url"].removeprefix("mxc://")
    with urlopen(Request(media, headers={"Authorization": "Bearer " + member["access_token"]}), timeout=10) as result:
        pixel = subprocess.run(["convert", "png:-", "-resize", "1x1!", "-depth", "8", "rgb:-"],
                               input=result.read(), capture_output=True, check=True).stdout
    assert pixel == bytes(color), pixel
    assert independent() == original
    bob.press_button("Back to chat")
    bob.see("PetalDraft", left=440)
    assert bob.selected() == (other if space else target)
    print(f"PASS: Synapse refused both in-flight {kind} writes. Retry saved {draft}, reused the upload "
          "and kept the other profile, membership events, account and composer draft.", flush=True)

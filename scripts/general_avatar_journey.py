"""Use the native picture chooser in room and space General."""
import json
import os
import struct
import subprocess
from pathlib import Path
from threading import Event
from urllib.parse import quote
from urllib.request import Request, urlopen

from devtools_journey import matrix
from room_loading_journey import matrix_proxy


def run(app, server, room, root, until, cleanup, owner):
    uploads = []
    reject = Event()

    def intercept(path, body):
        if reject.is_set() and path.rstrip("/").endswith("/state/m.room.avatar") and body:
            return 403, {"errcode": "M_FORBIDDEN", "error": "Picture removal refused"}
        if path.endswith("/upload"):
            if reject.is_set():
                return {"errcode": "M_TOO_LARGE", "error": "Picture exceeds the test limit"}
            uploads.append(body)

    app.login(server=matrix_proxy(server, cleanup, intercept))
    user = app.session()["session"]["user_id"]
    profile = "profile/" + quote(user, safe="")
    account = matrix(server, owner, profile)
    app.type_message("PetalDraft")
    app.press_button("Lab")
    app.button_bounds("Open space menu")
    selection = app.data / app.session()["store"] / "selection.json"
    space = until("Lab selected", lambda: (s := json.loads(selection.read_text())["space"]).startswith("!") and s)
    invalid = root / "notes.txt"
    invalid.write_text("Garden notes")
    corrupt = root / "broken.png"
    corrupt.write_bytes(invalid.read_bytes())
    image = root / "petal.gif"
    subprocess.run(["convert", "-size", "800x800", "xc:#db6b29", str(image)], check=True)
    renamed = root / "petal.txt"
    renamed.write_bytes(image.read_bytes())
    orange = (219, 107, 41)
    artifacts = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])

    def buttons():
        return set(json.loads(app.accessible_controls()))

    def pick(path, *, click_picture=False):
        if click_picture:
            x, y, w, h = app.button_bounds("Change space picture")
            app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
        else:
            app.press_button("Choose picture")
        app.pick_file(path)
        until("picker finished", lambda: app.accessible_controls("--can-press", "Choose picture").strip() == "true")
        status = app.accessible_controls("--status")
        assert "account.chooseAvatar" not in status, status
        if path in (invalid, renamed, corrupt):
            message = "Choose an image file." if target == room and path != corrupt else "image format"
            assert message in status, status
        elif path == image:
            try:
                until("replacement preview", lambda: app.swatch(orange), timeout=5)
            except AssertionError:
                app.run("import", "-window", app.window, str(artifacts / "missing-preview.png"))
                raise AssertionError(f"Missing preview after selection: {status}")
        else:
            assert "Error" not in status, status

    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.see("PetalDraft", left=440)
        assert app.selected() == room and json.loads(selection.read_text())["space"] == space

    for target, kind, color in [(room, "Room", (237, 74, 163)), (space, "Space", (157, 70, 113))]:
        state = "rooms/" + quote(target, safe="") + "/state"
        avatar = ("m.room.avatar", "")
        x, y, w, h = app.button_bounds("Open room settings" if target == room else "Lab")
        area = f"{w}x{h}+{x}+{y}"

        def contents():
            return {(e["type"], e["state_key"]): e["content"] for e in matrix(server, owner, state)}

        def general():
            if target == room:
                app.press_button("Open room settings")
            else:
                app.space_menu("Space settings")
            app.button_bounds("Choose picture")
            app.xdo("mousemove", "--window", app.window, 560, 580, "click", "--repeat", 12, 5)

        def chat():
            app.press_button("Back to chat")
            app.see("PetalDraft", left=440)
            assert app.selected() == room and json.loads(selection.read_text())["space"] == space

        def placeholder():
            initial = "E" if target == room else "L"
            label = f"{kind} picture placeholder: {initial}"
            bounds = until(label, lambda: app.accessible_controls("--image-bounds", label).strip())
            x, y, w, h = json.loads(bounds)
            assert (w, h) == (72, 72) and 0 <= y <= 740 - h, bounds
            assert app.color_area(fallback, f"{w}x{h}+{x}+{y}") > 3000
            assert not app.swatch(orange) and "Remove picture" not in buttons()

        palette = ["002600", "001b4e", "37004e", "22006a", "450018", "470000"]
        fallback = bytes.fromhex(palette[sum(map(ord, target)) % len(palette)])
        uploads.clear()
        before = contents()
        assert len({account["avatar_url"], before["m.room.member", user]["avatar_url"], before[avatar]["url"]}) == 3
        general()
        until("original " + kind + " picture", lambda: app.swatch(color))
        pick(None)
        assert "Save changes" not in buttons() and app.swatch(color)
        pick(invalid)
        app.run("import", "-window", app.window, str(artifacts / f"{kind}-invalid.png"))
        if target == room:
            pick(renamed)
        assert "Save changes" not in buttons() and app.swatch(color)
        field = "Topic" if target == room else "Description"
        app.click(field, 28)
        app.xdo("type", "Pending")
        pick(image, click_picture=target == space)
        assert not app.swatch(color)
        pick(None)
        powers = before["m.room.power_levels", ""]
        matrix(server, owner, state + "/m.room.power_levels/",
               {**powers, "events": {**powers["events"], "m.room.avatar": 50}})
        until("picture permission withdrawn", lambda: "no longer have permission" in app.accessible_controls("--status"))
        assert not {"Choose picture", "Change space picture", "Remove picture"} & buttons() and "Cancel" in buttons()
        assert app.accessible_controls("--can-press", "Save changes").strip() == "false"
        assert app.swatch(orange)
        matrix(server, owner, state + "/m.room.power_levels/", powers)
        until("permission restored", lambda: app.accessible_controls("--can-press", "Save changes").strip() == "true")
        app.click(field, 28)
        app.check_focused_text("Pending")
        assert app.swatch(orange) and not uploads and contents() == before
        app.press_button("Cancel")
        until("discarded preview", lambda: app.swatch(color) and not app.swatch(orange))
        assert "Save changes" not in buttons() and contents() == before
        print(f"PASS: {kind} General rejected text. Picker cancellation and loss of picture permission kept the preview and pending text. Cancel discarded both.", flush=True)

        pick(image)
        pick(corrupt)
        assert app.swatch(orange) and not uploads and contents() == before
        reject.set()
        app.press_button("Save changes")
        until("upload error", lambda: "test limit" in app.accessible_controls("--status"))
        reject.clear()
        assert app.swatch(orange) and contents() == before
        app.press_button("Save changes")
        until("replacement saved", lambda: "Save changes" not in buttons())
        saved = contents()
        uri = saved[avatar]["url"]
        assert uri.startswith("mxc://") and uri != before[avatar]["url"]
        assert saved == {**before, avatar: {"url": uri}}, saved[avatar]
        media = server + "/_matrix/client/v1/media/download/" + uri.removeprefix("mxc://")
        with urlopen(Request(media, headers={"Authorization": "Bearer " + owner["access_token"]}), timeout=10) as result:
            assert result.headers.get_content_type() == "image/png"
            png = result.read()
        assert uploads == [png] and png.startswith(b"\x89PNG\r\n\x1a\n")
        assert struct.unpack_from(">II", png, 16) == (512, 512)
        assert matrix(server, owner, profile) == account
        chat()
        until(kind + " picture in chat", lambda: app.color_area(orange, area) > 500)
        restart()
        general()
        until(kind + " picture reopened", lambda: app.swatch(orange))
        assert "Save changes" not in buttons()
        print(f"PASS: {kind} kept the preview after a rejected upload. Retry saved a 512 px PNG. Chat and General showed the replacement across restart.", flush=True)

        app.press_button("Remove picture")
        placeholder()
        assert contents() == saved
        app.press_button("Cancel")
        until("saved picture restored", lambda: app.swatch(orange))
        app.press_button("Remove picture")
        reject.set()
        app.press_button("Save changes")
        until("failed removal", lambda: "Picture removal refused" in app.accessible_controls("--status"))
        reject.clear()
        placeholder()
        assert contents() == saved
        app.press_button("Save changes")
        until("removal saved", lambda: "Save changes" not in buttons())
        removed = contents()
        assert removed == {**saved, avatar: {}}, removed[avatar]
        assert matrix(server, owner, profile) == account and len(uploads) == 1
        chat()
        until(kind + " placeholder in chat", lambda: app.color_area(fallback, area) > 450 and not app.color_area(orange, area))
        restart()
        general()
        placeholder()
        if target == space:
            pick(None, click_picture=True)
            placeholder()
        app.run("import", "-window", app.window, str(artifacts / f"{kind}-removed.png"))
        assert "Save changes" not in buttons()
        chat()
        print(f"PASS: {kind} removal saved empty state. General reopened with the placeholder. The account and member pictures and chat draft survived.", flush=True)

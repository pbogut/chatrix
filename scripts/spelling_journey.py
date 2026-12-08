"""Local dictionaries, visible underlines and independent room/thread corrections."""
import json
import os
import subprocess
from pathlib import Path


def underline_pixels(app, region):
    pixels = subprocess.check_output(["import", "-window", app.window, "-crop", region,
        "-depth", "8", "rgb:-"], env=app.env)
    # Allow near-opaque wave pixels. Subpixel text also has red fringes, but
    # those are much darker; do not mistake them for an underline.
    return sum(r >= 230 and abs(g - 68) <= 5 and abs(b - 68) <= 5
               for r, g, b in zip(pixels[::3], pixels[1::3], pixels[2::3]))


def run(app, other, until):
    app.login()
    until("ready composer", lambda: app.accessible_controls("--can-press", "Attach a file").strip() == "true")
    def draft(expected):
        app.type_message("")
        def copy():
            app.xdo("key", "ctrl+a", "ctrl+c")
            return app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == expected
        try:
            until("draft " + expected, copy)
        except AssertionError:
            print("Focus:", app.accessible_controls("--focused"), "Clipboard:",
                  repr(app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout), flush=True)
            app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "spelling-focus.png"))
            raise
        app.xdo("key", "ctrl+End")
    app.type_message("hello wrld")
    draft("hello wrld")

    def ink():
        return underline_pixels(app, "680x120+440+620")

    until("red spelling underline", lambda: ink() > 0)
    app.xdo("key", "shift+F10")
    app.press_button("Replace wrld with world")
    draft("hello world")
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "spelling-corrected.png"))
    until("correction removed underline", lambda: ink() == 0)
    app.xdo("key", "ctrl+z")
    draft("hello wrld")
    until("undo restored spelling underline", lambda: ink() > 0)
    app.xdo("key", "ctrl+y")
    draft("hello world")

    def preferences(device):
        device.open_settings()
        device.press_button("Preferences")

    preferences(app)
    app.press_button("Enable spell check: on")
    app.press_button("Back to chat")
    app.type_message("")
    app.xdo("key", "ctrl+a")
    app.xdo("type", "wrld")
    draft("wrld")
    until("disabled checker removed underline", lambda: ink() == 0)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    draft("wrld")
    preferences(app)
    app.press_button("Enable spell check: off")
    language_button = next(n for n in json.loads(app.accessible_controls()) if n.startswith("Spell check languages:"))
    app.press_button(language_button)
    app.press_button("pl_PL: not selected")
    app.press_button("en_US: selected")
    app.press_button("Back to chat")
    app.type_message("")
    app.xdo("key", "ctrl+a")
    subprocess.run(["xclip", "-selection", "clipboard"], input="żółw", text=True, env=app.env, check=True)
    app.xdo("key", "ctrl+v")
    draft("żółw")
    until("Polish dictionary accepted żółw", lambda: ink() == 0)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    draft("żółw")
    until("restored Polish draft has no underline", lambda: ink() == 0)
    preferences(app)
    app.press_button("Spell check languages: pl_PL")
    app.press_button("Back to chat")
    peer = other()
    peer.login("alice")
    preferences(peer)
    assert "Enable spell check: on" in json.loads(peer.accessible_controls())
    assert "Spell check languages: en_US" in json.loads(peer.accessible_controls())
    peer.press_button("Back to chat")
    preferences(app)
    app.press_button("Restore default spell check")
    app.press_button("Back to chat")
    draft("żółw")
    until("default English dictionary underlined Polish draft", lambda: ink() > 0)
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "spelling-restored.png"))
    print("PASS: Local spellcheck underlined wrld, corrected it to world and preserved Undo/Redo. Disabling survived restart; Polish accepted żółw across restart. Another device kept English. Reset restored English and preserved the draft.", flush=True)


def thread(app, server, until):
    import shutil
    from urllib.parse import quote
    from urllib.request import Request, urlopen

    app.login()
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    room = app.selected()
    token = app.session()["session"]["access_token"]
    def post(key, text, root=None):
        body = {"msgtype":"m.text", "body":text}
        if root:
            body["m.relates_to"] = {"rel_type":"m.thread", "event_id":root,
                "m.in_reply_to":{"event_id":root}, "is_falling_back":True}
        req = Request(server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/send/m.room.message/" + key,
            json.dumps(body).encode(), {"Content-Type":"application/json", "Authorization":"Bearer " + token}, method="PUT")
        with urlopen(req, timeout=10) as response:
            return json.load(response)["event_id"]
    root = post("root", "Botany")
    post("reply", "Leaves", root)
    until("ready DM composer", lambda: app.accessible_controls("--can-press", "Attach a file").strip() == "true")
    app.type_message("hello")
    app.press_button("Threads")
    app.click("Botany", left=800)
    app.see("Leaves", left=800)
    app.type_message("wrld", left=800)
    until("thread spelling underline", lambda: underline_pixels(app, "320x120+800+620") > 0)
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "spelling-thread-before.png"))
    # Right-click at the start of the reply, where the misspelled word is.
    send = app.see("Send", left=800)
    app.xdo("mousemove", "--window", app.window, 824, int(send["top"]) + int(send["height"]) // 2, "click", 3)
    x, y, w, h = app.button_bounds("Replace wrld with world")
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "spelling-menu.png"))
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    app.see("world", left=800)
    app.see("hello", left=440, right=800)
    until("thread correction cleared underline", lambda: underline_pixels(app, "320x120+800+620") == 0)
    app.xdo("key", "shift+F10")
    app.press_button("Undo")
    until("thread menu undid its own correction", lambda: underline_pixels(app, "320x120+800+620") > 0)
    app.xdo("key", "shift+F10")
    app.press_button("Redo")
    app.see("world", left=800)
    app.see("hello", left=440, right=800)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("world", left=800)
    app.see("hello", left=440, right=800)
    personal = app.config / "mods/personal-composer"
    shutil.copytree(app.config / "shipped/mods/composer", personal)
    source = personal / "main.js"
    original = source.read_text()
    replacement = original.replace('this.busy ? "Sending…" : "Send"', 'this.busy ? "Sending…" : "Post"')
    assert replacement != original
    source.write_text(replacement)
    layout = app.config / "layout.json"
    layout.write_text(layout.read_text().replace('"mod":"composer"', '"mod":"personal-composer"'))
    app.see("Post", left=440, right=800)
    app.click("hello", left=440, right=800)
    app.xdo("key", "ctrl+End")
    app.xdo("type", " wrld")
    until("personal composer spelling underline", lambda: underline_pixels(app, "360x120+440+620") > 0)
    app.xdo("key", "shift+F10")
    app.press_button("Replace wrld with world")
    app.see("world", left=440, right=800)
    app.see("world", left=800)
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "spelling-thread.png"))
    print("PASS: Right-click corrected only the thread draft. Both drafts survived restart. A hot-reloaded personal composer kept its draft and corrected it through the same local spelling API.", flush=True)


def dictionary(app, other, until):
    app.login()
    until("ready composer", lambda: app.accessible_controls("--can-press", "Attach a file").strip() == "true")
    app.type_message("hello wrld")
    ink = lambda device: underline_pixels(device, "680x120+440+620")
    until("misspelled wrld", lambda: ink(app) > 0)
    app.xdo("key", "shift+F10")
    app.press_button("Add wrld to dictionary")
    until("learned word has no underline", lambda: ink(app) == 0)
    app.xdo("key", "ctrl+a", "ctrl+c")
    until("learning kept the draft", lambda: app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == "hello wrld")
    app.xdo("key", "ctrl+End")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("hello", left=440)
    until("learned word restored", lambda: ink(app) == 0)
    peer = other()
    peer.login("alice")
    peer.type_message("hello wrld")
    until("second device has its own dictionary", lambda: ink(peer) > 0)
    app.open_settings()
    app.press_button("Preferences")
    app.press_button("Personal dictionary: 1 words")
    app.press_button("Enable spell check: on")
    app.press_button("Enable spell check: off")
    app.press_button("Restore default spell check")
    until("reset retained personal dictionary", lambda: "Remove wrld from dictionary" in json.loads(app.accessible_controls()))
    app.press_button("Remove wrld from dictionary")
    until("word removed in settings", lambda: "Personal dictionary: 0 words" in json.loads(app.accessible_controls()))
    app.press_button("Back to chat")
    app.see("hello", left=440)
    until("forgotten word underlined again", lambda: ink(app) > 0)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("hello", left=440)
    until("word removal persisted", lambda: ink(app) > 0)
    print("PASS: Add to dictionary accepted wrld without editing the draft and survived restart. Another device still underlined it. Reset kept learned words; removing wrld in settings restored its underline across restart.", flush=True)

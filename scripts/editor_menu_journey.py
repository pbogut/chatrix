"""Use the draft's context menu, including selection and native undo history."""
import json
import os
import subprocess
from pathlib import Path


def run(app, until):
    app.login()
    until("ready composer", lambda: app.accessible_controls("--can-press", "Attach a file").strip() == "true")
    app.type_message("alpha beta")

    def clipboard():
        return app.run("xclip", "-selection", "clipboard", "-o", check=False).stdout

    def draft(text):
        def copy():
            app.xdo("key", "ctrl+a", "ctrl+c")
            return clipboard() == text
        try:
            until("draft " + repr(text), copy)
        except AssertionError:
            print("Focus:", app.accessible_controls("--focused"), "Clipboard:", repr(clipboard()), flush=True)
            app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "editor-menu-failure.png"))
            raise
        app.xdo("key", "ctrl+End")

    def menu(action):
        app.xdo("key", "shift+F10")
        app.press_button(action)
        until("editor menu closed", lambda: "Dismiss editor menu" not in json.loads(app.accessible_controls()))

    draft("alpha beta")
    app.xdo("key", "ctrl+shift+Left")
    menu("Cut")
    until("Cut copied beta", lambda: clipboard() == "beta")
    menu("Paste")
    draft("alpha beta")
    menu("Undo")
    draft("alpha ")
    menu("Redo")
    draft("alpha beta")
    app.xdo("key", "ctrl+shift+Left")
    menu("Copy")
    until("Copy copied only the selection", lambda: clipboard() == "beta")
    menu("Select all")
    menu("Copy")
    until("Select all selected the whole draft", lambda: clipboard() == "alpha beta")
    subprocess.run(["xclip", "-selection", "clipboard"], input="garden", text=True, env=app.env, check=True)
    menu("Paste and Match Style")
    draft("garden")
    menu("Undo")
    draft("alpha beta")
    app.xdo("key", "shift+F10")
    try:
        until("editor menu open", lambda: "Dismiss editor menu" in json.loads(app.accessible_controls()))
    except AssertionError:
        print("Focus:", app.accessible_controls("--focused"), "Controls:", app.accessible_controls(), flush=True)
        app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "editor-menu-failure.png"))
        raise
    assert app.accessible_controls("--can-press", "Cut").strip() == "false"
    assert app.accessible_controls("--can-press", "Copy").strip() == "false"
    app.run("import", "-window", app.window, str(Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / "editor-menu.png"))
    app.xdo("key", "Escape")
    app.xdo("type", "!")
    draft("alpha beta!")
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("alpha", left=440)
    app.type_message("")
    draft("alpha beta!")
    print("PASS: The editor menu cut and pasted the selection, copied one word and the whole draft, pasted plain text, and used native Undo/Redo. Cut/Copy were disabled without a selection. Escape restored typing and restart retained the draft.", flush=True)

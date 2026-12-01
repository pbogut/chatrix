"""Use the desktop Edit menu with a selection, styled text and an image."""
import json
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, root, server, until, menu, pick):
    source = app.selected()
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    room = app.selected()
    app.type_message("Elm")
    menu("Edit")
    pick("Select All")
    menu("Edit")
    pick("Copy")
    clipboard = ["xclip", "-selection", "clipboard"]
    until("copied the selected draft", lambda: app.run(*clipboard, "-o").stdout == "Elm")
    menu("Edit")
    pick("Delete")
    until("deleted the selection", lambda: not any(row["text"] == "Elm" for row in app.words(region=(440, 800))))
    assert app.run(*clipboard, "-o").stdout == "Elm"
    # One clipboard owner offers both representations of the same words.
    owner = subprocess.Popen(["/usr/bin/python3", "-c", """
import tkinter as tk
window = tk.Tk()
window.withdraw()
window.clipboard_clear()
window.clipboard_append("Mulberry", type="UTF8_STRING")
window.clipboard_append("<b>Mulberry</b>", type="text/html")
window.mainloop()
"""], env=app.env)
    try:
        until("styled clipboard ready", lambda: app.run(*clipboard, "-o", "-t", "text/html", check=False).stdout == "<b>Mulberry</b>")
        menu("Edit")
        pick("Paste and Match Style")
        app.see("Mulberry", left=440)
    finally:
        owner.terminate()
        owner.wait(timeout=10)
    sample = root / "clipboard.png"
    subprocess.run(["convert", "-size", "8x8", "xc:#884422", str(sample)], check=True)
    subprocess.run([*clipboard, "-t", "image/png", "-i", str(sample)], env=app.env, check=True)
    menu("Edit")
    pick("Select All")
    app.xdo("key", "ctrl+shift+v")
    menu("Edit")
    pick("Copy")
    assert app.run(*clipboard, "-o").stdout == "Mulberry"
    assert "Remove attachment" not in json.loads(app.accessible_controls())
    app.press_button("Send message")
    session = app.session()["session"]
    req = Request(server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/messages?dir=b&limit=5",
                  headers={"Authorization":"Bearer " + session["access_token"]})
    def received():
        with urlopen(req, timeout=10) as response:
            return next((e["content"] for e in json.load(response)["chunk"] if e["content"].get("body") == "Mulberry"), None)
    message = until("plain text delivered", received)
    assert message["msgtype"] == "m.text" and "formatted_body" not in message
    app.click("All", right=68)
    app.press_button("Encrypted workshop")
    app.see("Leaves", left=440)
    assert app.selected() == source
    print("PASS: Select All, Copy and Delete acted on the DM draft. Paste and Match Style sent plain Mulberry from a styled clipboard; the text-only shortcut left an image unpasted and kept the selection. The workshop kept its own draft.", flush=True)

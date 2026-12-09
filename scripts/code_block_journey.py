"""Read a formatted code block in the room and in a thread."""
import json
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data

LABEL = "Show line numbers in code blocks"
KEY = "showCodeLineNumbers"


def element(page):
    from playwright.sync_api import expect
    gutter = page.locator(".mx_EventTile_lineNumbers").first
    expect(gutter.locator("span")).to_have_text(["1", "2", "3", "4"])
    dialog = page.locator(".mx_UserSettingsDialog")
    def preferences():
        page.get_by_role("button", name="User menu").first.click()
        page.get_by_role("menuitem", name="All settings", exact=True).click()
        dialog.get_by_text("Preferences", exact=True).first.click()
    preferences()
    toggle = dialog.get_by_role("switch", name=LABEL)
    expect(toggle).to_be_checked()
    dialog.get_by_text(LABEL, exact=True).click()
    expect(toggle).not_to_be_checked()
    expect(toggle).to_be_checked(timeout=180000)
    page.keyboard.press("Escape")
    expect(gutter.locator("span")).to_have_text(["1", "2", "3", "4"])
    print("PASS: Element's code gutter showed lines 1 to 4 after the account reset from Chatrix.", flush=True)
    expect(page.get_by_text("Expansion ready", exact=True)).to_be_visible(timeout=120000)
    preferences()
    expansion = dialog.get_by_role("switch", name="Expand code blocks by default")
    expect(expansion).not_to_be_checked()
    dialog.get_by_text("Expand code blocks by default", exact=True).click()
    expect(expansion).to_be_checked()
    expect(expansion).not_to_be_checked(timeout=180000)
    print("PASS: Element restored collapsed code blocks after the Chatrix account reset.", flush=True)
    page.keyboard.press("Escape")
    expect(page.get_by_text("Highlight ready", exact=True)).to_be_visible(timeout=120000)
    preferences()
    label = "Enable automatic language detection for syntax highlighting"
    language = dialog.get_by_role("switch", name=label)
    expect(language).not_to_be_checked()
    dialog.get_by_text(label, exact=True).click()
    expect(language).to_be_checked()
    expect(language).not_to_be_checked(timeout=180000)
    print("PASS: Element saw the language detection override removed from the account.", flush=True)


def run(app, server, until, open_element):
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    app.button_bounds("Send message")
    room = app.selected()
    session = app.session()["session"]
    app.type_message("/devtools", left=440)
    app.press_button("Send message")
    app.press_button("Developer mode: off")
    app.button_bounds("Developer mode: on")
    app.press_button("Close")

    def send(transaction, content):
        url = server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/send/m.room.message/" + transaction
        with urlopen(Request(url, json.dumps(content).encode(), {
            "Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"
        }, method="PUT")) as response:
            return json.load(response)["event_id"]

    root = send("example", {"msgtype":"m.text", "body":"Sample",
        "format":"org.matrix.custom.html", "formatted_body":
        "<p>Example</p><pre><code class=\"language-python\">Marigold\n    Primrose\n\nIris</code></pre><p>Afterword</p>"})
    send("answer", {"msgtype":"m.text", "body":"Reply sample", "format":"org.matrix.custom.html",
        "formatted_body":"<pre>Fennel\n  <span>Chervil</span>\nParsley\n&lt;fern&gt; &amp; 🌿\n</pre>",
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})

    def position(word, left, right=None):
        row = app.see(word, left=left, right=right)
        return int(row["left"]), int(row["top"])

    _, before = position("Example", 440)
    app.see("python", left=440)
    x, y = position("Marigold", 440)
    indented, second = position("Primrose", 440)
    start, fourth = position("Iris", 440)
    _, after = position("Afterword", 440)
    assert before < y < second < fourth < after
    assert indented - x > 20 and abs(start - x) <= 3 and fourth - second >= 1.7 * (second - y)
    app.press_button("Copy python code")
    def clipboard():
        return app.run("xclip", "-selection", "clipboard", "-o").stdout
    assert clipboard() == "Marigold\n    Primrose\n\nIris"
    app.press_button("Room info")
    app.press_button("Threads")
    app.click("Sample", left=800)
    x, y = position("Fennel", 800)
    indented, second = position("Chervil", 800)
    start, third = position("Parsley", 800)
    assert y < second < third and indented - x > 8 and abs(start - x) <= 3
    app.press_button("Copy code")
    assert clipboard() == "Fennel\n  Chervil\nParsley\n<fern> & 🌿\n"
    print("PASS: the room rendered the Python block between its two paragraphs, with four spaces and a blank line. The thread preserved two spaces before the nested span in its unlabelled block.", flush=True)
    print("PASS: Copy on each block put its original text on the clipboard, including indentation, literal angle brackets, the emoji and the trailing newline.", flush=True)

    def gutter(word, left, lines):
        x, y = position(word, left)
        _, second = position("Primrose" if word == "Marigold" else "Chervil", left)
        # Inspect the column just left of the first letter. Count painted
        # rows, including the blank source line but excluding a final newline.
        height = (second - y) * lines
        raw = subprocess.check_output(["import", "-window", app.window, "-crop",
            f"11x{height}+{x-19}+{y-2}", "-depth", "8", "gray:-"], env=app.env)
        ink = [max(raw[i:i + 11]) > 75 for i in range(0, len(raw), 11)]
        return [any(ink[i:i + second-y]) for i in range(0, height, second-y)]

    def change(name):
        app.xdo("key", "ctrl+comma")
        app.press_button("Preferences")
        app.press_button(name)
        app.press_button("Back to chat")

    def explorer(key, scope, value, expected):
        app.press_button("Quick settings")
        app.press_button("Developer tools")
        app.press_button("Settings explorer")
        app.press_button(key)
        assert not any(name in json.loads(app.accessible_controls()) for name in
                       ("Edit Shared room", "Edit Your account in this room", "Edit Room on this device"))
        app.press_button("Edit " + scope)
        app.click("JSON", dy=34)
        app.xdo("key", "ctrl+a", "type", json.dumps(value))
        app.press_button("Save setting value")
        until("code explorer value", lambda: {
            "Value: " + str(expected).lower(), "Value in this room: " + str(expected).lower()
        }.issubset(set(json.loads(app.accessible_controls("--status")))))
        app.press_button("Close")

    assert gutter("Marigold", 440, 4) == [True] * 4
    assert gutter("Fennel", 800, 5) == [True] * 4 + [False]
    settings = "im.vector.web.settings"
    peer = open_element("--code-blocks", CHATRIX_TEST_ROOM=room)
    until("Element disabled line numbers", lambda: account_data(server, session, settings).get(KEY) is False, timeout=90)
    # Seed after Element's first sync and its own read/modify/write. The
    # assertion below checks that Chatrix preserves other clients' fields.
    account_data(server, session, settings, {**account_data(server, session, settings), "org.example.keep":{"fern":True}})
    until("unnumbered room block", lambda: gutter("Marigold", 440, 4) == [False] * 4)
    assert gutter("Fennel", 800, 5) == [False] * 5
    explorer(KEY, "Device", True, True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    assert gutter("Fennel", 800, 5) == [True] * 4 + [False]
    assert account_data(server, session, settings)[KEY] is False
    change("Use account code line numbers")
    assert gutter("Fennel", 800, 5) == [False] * 5
    explorer(KEY, "Account", None, True)
    assert gutter("Marigold", 440, 4) == [True] * 4
    saved = account_data(server, session, settings)
    assert KEY not in saved and saved["org.example.keep"] == {"fern":True}
    print("PASS: both Chatrix gutters followed Element's account setting. The device override restored the thread gutter after restart. Reset removed only the line-number override.", flush=True)

    app.press_button("Close")
    code = "\n".join(["Lavender", *[f"Leaf {i}" for i in range(14)], "Foxglove"])
    send("expansion", {"msgtype":"m.text", "body":code, "format":"org.matrix.custom.html",
        "formatted_body":"<p>Trellis</p><pre><code>" + code + "</code></pre><p>Garden</p>"})

    def height():
        return position("Garden", 440)[1] - position("Trellis", 440)[1]
    collapsed = height()
    app.press_button("Expand code block")
    expanded = until("expanded code below the toolbar", lambda: (h := height()) > collapsed + 60 and h)
    position("Foxglove", 440)
    app.press_button("Collapse code block")
    until("original collapsed height", lambda: abs(height() - collapsed) <= 2)
    send("ready", {"msgtype":"m.text", "body":"Expansion ready"})
    until("Element enabled expanded blocks", lambda: account_data(server, session, settings).get("expandCodeByDefault") is True, timeout=90)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    assert abs(height() - expanded) <= 2
    explorer("expandCodeByDefault", "Device", False, False)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    assert abs(height() - collapsed) <= 2
    assert account_data(server, session, settings)["expandCodeByDefault"] is True
    change("Use account code expansion")
    assert abs(height() - expanded) <= 2
    explorer("expandCodeByDefault", "Account", None, False)
    assert abs(height() - collapsed) <= 2
    assert "expandCodeByDefault" not in account_data(server, session, settings)
    print(f"PASS: expanding the room code increased its height by {expanded-collapsed} px and exposed Foxglove. Restart picked up Element's expanded default. A device override collapsed the block; resetting restored the account and deployment defaults.", flush=True)

    root = send("labelled", {"msgtype":"m.text", "body":"Botany", "format":"org.matrix.custom.html",
        "formatted_body":'<pre><code class="language-python">def garden():\n    return "Iris"</code></pre>'})
    send("inferred", {"msgtype":"m.text", "body":"Python sample", "format":"org.matrix.custom.html",
        "formatted_body":'<pre><code>import random\n\ndef plant(seeds):\n    return random.choice(seeds)</code></pre>',
        "m.relates_to":{"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    app.press_button("Room info")
    app.press_button("Threads")
    app.click("Botany", left=800)
    purple = (198, 120, 221)
    def highlighted_import():
        # Locate the uncoloured module name; the subpixel-rendered keyword
        # can read as "inport" in OCR once it turns purple.
        x, y = position("random", 800, 1120)
        return app.color_area(purple, f"56x19+{x-56}+{y-3}") >= 5
    assert app.word_ink("return", purple, 440, 800)
    assert not highlighted_import()
    send("highlight-ready", {"msgtype":"m.text", "body":"Highlight ready"})
    until("detected language in the open thread", highlighted_import, timeout=100)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    assert highlighted_import()
    explorer("enableSyntaxHighlightLanguageDetection", "Device", False, False)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    assert not highlighted_import()
    assert app.word_ink("return", purple, 440, 800)
    assert account_data(server, session, settings)["enableSyntaxHighlightLanguageDetection"] is True
    change("Use account language detection")
    assert highlighted_import()
    explorer("enableSyntaxHighlightLanguageDetection", "Account", None, False)
    assert not highlighted_import()
    assert peer.wait(timeout=30) == 0
    saved = account_data(server, session, settings)
    assert "enableSyntaxHighlightLanguageDetection" not in saved and saved["org.example.keep"] == {"fern":True}
    print("PASS: the labelled Python keyword stayed highlighted with detection off. Enabling detection in Element coloured the unlabelled thread reply across restart. The device opt-out and account reset restored plain text only in the unlabelled block.", flush=True)
    app.press_button("Close")
    for word, units in [("assert", 4096), ("raise", 4097)]:
        body = word + ' ValueError("rose")\n' + "# 🌿\n" * 800 + "#"
        body += "." * (units - len(body.encode("utf-16-le")) // 2)
        send(word, {"msgtype":"m.text", "body":word, "format":"org.matrix.custom.html",
            "formatted_body":'<pre><code class="language-python">' + body + "</code></pre>"})
        assert app.word_ink(word, purple, 440, 1120) == (units == 4096)
    print("PASS: Python highlighted at exactly 4096 UTF-16 units. At 4097 the keyword remained plain, with the same emoji in both blocks.", flush=True)

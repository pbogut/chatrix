"""Read a formatted code block in the room and in a thread."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server):
    app.click("DM", left=70, right=438)
    room = app.selected()
    session = app.session()["session"]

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

import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data


def run(app, server, until):
    def room_menu(word):
        bounds = app.see(word, left=70, right=438)
        app.xdo("mousemove", "--window", app.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
    def compose(text):
        x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
        app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1)
        app.xdo("type", text)
    def copy(control):
        app.press_button(control)
        return app.run("xclip", "-selection", "clipboard", "-o").stdout
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    workshop = app.selected()
    room_menu("DM")
    assert "Developer tools for Workshop DM" not in json.loads(app.accessible_controls())
    app.press_button("Close menu for Workshop DM")
    compose("/devtools")
    app.press_button("Send message")
    assert copy("Copy room ID") == workshop
    assert "Copy thread root ID" not in json.loads(app.accessible_controls())
    app.press_button("Developer mode: off")
    session = app.session()["session"]
    until("developer mode on the account", lambda: account_data(server, session, "im.vector.web.settings").get("developerMode") is True)
    app.press_button("Close")
    compose("Roomdraft")
    room_menu("DM")
    app.press_button("Developer tools for Workshop DM")
    dm = copy("Copy room ID")
    assert dm != workshop and workshop == app.selected()
    app.press_button("View servers in room")
    app.see("joined")
    words = [w["text"] for w in app.words()]
    assert "2" in words and any("chatrix.test" in word for word in words), words
    app.press_button("Back to developer tools")
    app.press_button("Use default developer mode")
    until("removed account override", lambda: "developerMode" not in account_data(server, session, "im.vector.web.settings"))
    app.press_button("Close")
    app.see("Roomdraft", left=440)
    print("PASS: /devtools copied the selected room ID. Enabling developer mode added the DM's room menu entry. It showed two joined users on chatrix.test without leaving the workshop draft. Reset removed the account override.", flush=True)

    app.click("DM", left=70, right=438)
    until("DM selected", lambda: app.selected() == dm)
    endpoint = server + "/_matrix/client/v3/rooms/" + quote(dm, safe="") + "/send/m.room.message/"
    def post(key, content):
        with urlopen(Request(endpoint + key, json.dumps(content).encode(), {"Content-Type":"application/json",
                             "Authorization":"Bearer " + session["access_token"]}, method="PUT")) as response:
            return json.load(response)["event_id"]
    root = post("marigold", {"msgtype":"m.text", "body":"Marigold"})
    post("shoots", {"msgtype":"m.text", "body":"Shoots", "m.relates_to":{"rel_type":"m.thread",
                    "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}})
    compose("Peppermint")
    app.press_button("Room info: Workshop DM")
    app.press_button("Threads")
    app.click("Marigold", left=800)
    app.see("Shoots", left=800)
    app.type_message("/devtools", left=800)
    app.xdo("key", "Return")
    assert copy("Copy thread root ID") == root and copy("Copy room ID") == dm
    app.press_button("Close")
    app.see("Shoots", left=800)
    app.see("Peppermint", left=440, right=800)
    print("PASS: /devtools in a thread copied the exact root event ID and DM room ID. Closing it restored the thread next to the unsent room draft.", flush=True)

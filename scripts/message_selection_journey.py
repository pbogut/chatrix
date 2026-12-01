"""Use the message menu on a real mouse selection."""
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(alice, bob, until, server):
    def edge(word, end=False, thread=False):
        bounds = alice.see(word, left=800 if thread else 440, right=None if thread else 800)
        x = int(bounds["left"]) + (int(bounds["width"]) + 1 if end else -1)
        return x, int(bounds["top"]) + int(bounds["height"]) // 2

    def drag(first, last):
        alice.xdo("mousemove", "--window", alice.window, *first, "mousedown", 1,
                  "mousemove", "--window", alice.window, *last, "mouseup", 1)

    def select(start, end, thread=False):
        drag(edge(start, thread=thread), edge(end, True, thread))
        alice.xdo("click", 3)

    def clipboard():
        return alice.run("xclip", "-selection", "clipboard", "-o").stdout

    def close_menu_with(action):
        alice.press_button(action)
        until("message menu closed", lambda: "Copy link" not in json.loads(alice.accessible_controls()))

    alice.click("DM", left=70, right=438)
    alice.see("Welcome", left=440)
    path = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="")
    def api(route, content=None):
        headers = {"Authorization":"Bearer " + bob.session()["session"]["access_token"], "Content-Type":"application/json"}
        request = Request(path + route, headers=headers, method="PUT" if content is not None else "GET",
                          data=json.dumps(content).encode() if content is not None else None)
        with urlopen(request) as response:
            return json.load(response)
    first = api("/send/m.room.message/one", {"msgtype":"m.text", "body":"Oak Willow Ash"})["event_id"]
    api("/send/m.room.message/two", {"msgtype":"m.text", "body":"Lime Birch Elm"})
    alice.see("Birch", left=440, right=800)
    alice.xdo("mousemove", "--window", alice.window, *edge("Willow"), "click", 3)
    until("message menu", lambda: "Copy link" in json.loads(alice.accessible_controls()))
    assert {"Copy","Quote"}.isdisjoint(json.loads(alice.accessible_controls()))
    close_menu_with("Close")
    select("Willow", "Willow")
    close_menu_with("Copy")
    copied = clipboard()
    assert copied == "Willow", repr(copied)
    select("Willow", "Birch")
    until("multi-message copy", lambda: "Copy" in json.loads(alice.accessible_controls()))
    assert "Quote" not in json.loads(alice.accessible_controls())
    close_menu_with("Copy")
    assert clipboard().strip() == "Willow Ash\nLime Birch", repr(clipboard())
    print("PASS: copying a word preserved its boundaries; copying across two messages preserved their order and line break.", flush=True)
    alice.type_message("StartEnd")
    alice.xdo("key", "Left", "Left", "Left")
    select("Willow", "Willow")
    close_menu_with("Quote")
    alice.xdo("type", "New")
    alice.xdo("key", "Return")
    def sent(substring):
        result = api("/messages?dir=b&limit=12")
        return next((e["content"] for e in result["chunk"] if e["sender"] == "@alice:chatrix.test"
                     and substring in e["content"].get("body", "")), None)
    content = until("quote in the room", lambda: sent("NewEnd"))
    assert content["body"] == "Start\n> Willow\n\n NewEnd", content
    print("PASS: Quote inserted the selected word at the saved room caret; new typing followed it and the peer received the original draft around it.", flush=True)
    alice.type_message("RoomDraft")
    reply = {"msgtype":"m.text", "body":"Green fern", "format":"org.matrix.custom.html",
             "formatted_body":"Green <strong>fern</strong>", "m.relates_to":{"rel_type":"m.thread",
             "event_id":first, "is_falling_back":True, "m.in_reply_to":{"event_id":first}}}
    reply_id = api("/send/m.room.message/three", reply)["event_id"]
    alice.click("Info", left=440)
    alice.click("Threads", left=800)
    alice.click("Willow", left=800)
    alice.see("fern", left=800)
    def thread_menu(action):
        alice.xdo("mousemove", "--window", alice.window, *edge("fern", thread=True), "click", 3)
        alice.press_button(action)
    thread_menu("View source")
    alice.press_button("Copy event ID")
    assert clipboard() == reply_id
    alice.press_button("Copy thread root ID")
    assert clipboard() == first
    alice.press_button("Copy original event source")
    assert json.loads(clipboard())["content"]["body"] == "Green fern"
    alice.press_button("Close")
    alice.see("fern", left=800)
    thread_menu("Copy link")
    from urllib.parse import unquote
    link = until("thread reply permalink", lambda: reply_id in unquote(clipboard()) and clipboard())
    thread_menu("Share")
    alice.press_button("Copy link")
    until("copied thread share link", lambda: "Link copied" in json.loads(alice.accessible_controls()))
    assert clipboard() == link
    alice.press_button("Close")
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: View source in the thread showed the reply's event ID, thread root and body. Share and Copy link targeted the same reply.", flush=True)
    drag(edge("fern", thread=True), edge("fern", True, True))
    alice.xdo("mousemove", "--window", alice.window, *edge("Birch"), "click", 3)
    until("room actions", lambda: "Copy link" in json.loads(alice.accessible_controls()))
    assert {"Copy","Quote"}.isdisjoint(json.loads(alice.accessible_controls()))
    close_menu_with("Close")
    select("fern", "fern", thread=True)
    alice.press_button("Copy thread selection")
    assert clipboard() == "fern", repr(clipboard())
    alice.type_message("ThreadDraft", left=800)
    select("fern", "fern", thread=True)
    alice.press_button("Quote thread selection")
    alice.xdo("type", "Frond")
    alice.xdo("key", "Return")
    threaded = until("quote in its thread", lambda: sent("Frond"))
    assert threaded["body"] == "ThreadDraft\n> fern\n\n Frond", threaded
    assert threaded["m.relates_to"]["event_id"] == first and threaded["m.relates_to"]["rel_type"] == "m.thread"
    alice.see("RoomDraft", left=440, right=800)
    print("PASS: Copy and Quote used rendered text from a formatted thread reply. Sending the quote left the room draft intact.", flush=True)
    api("/send/m.room.message/spaces", {"msgtype":"m.text", "body":"Rook        Wren"})
    drag(edge("Rook", True), edge("Wren"))
    alice.xdo("click", 3)
    until("copy spaces", lambda: "Copy" in json.loads(alice.accessible_controls()))
    assert "Quote" not in json.loads(alice.accessible_controls())
    close_menu_with("Copy")
    copied = clipboard()
    assert copied and not copied.strip(), repr(copied)
    print("PASS: selections stayed in their own panel. A whitespace selection could be copied but not quoted.", flush=True)

"""Use the room and thread emoji pickers and compare their account history in Element."""
import json
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data

EVENT = "m.recent_emoji"
LEGACY = "io.element.recent_emoji"


def element(page, server, session):
    from playwright.sync_api import expect

    page.get_by_role("button", name="Emoji", exact=True).click()
    recent = page.locator("#mx_EmojiPicker_category_recent")
    expect(recent.locator(".mx_EmojiPicker_item")).to_have_text(["🌻", "🚀"])
    recent.get_by_role("button", name="🚀").click()
    for _ in range(100):
        if account_data(server, session, EVENT)["recent_emoji"][0] == {"emoji":"🚀", "total":4}:
            break
        time.sleep(.2)
    else:
        raise AssertionError("Element did not publish the rocket selection")
    print("PASS: Element opened Chatrix's frequent emoji in order and incremented the rocket count.", flush=True)


def chatrix(alice, server, until, open_element):
    session = alice.session()["session"]
    legacy = {"recent_emoji":[["🌻", 3], ["🚀", 2]]}
    account_data(server, session, LEGACY, legacy)
    account_data(server, session, EVENT, {"other":"keep", "recent_emoji":[{"emoji":"🌻","total":1}]})
    alice.click("Close", left=800)
    alice.click("DM", left=70, right=438)
    alice.type_message("RoomGarden", left=440)
    alice.xdo("key", "Home", "Right", "Right", "Right", "Right")
    alice.press_button("Choose room emoji")
    until("legacy sunflower in picker", lambda: "Insert frequently used sunflower" in json.loads(alice.accessible_controls()))
    alice.xdo("type", "sunflower")
    try:
        until("sunflower search result", lambda: "Insert sunflower" in json.loads(alice.accessible_controls()))
    except AssertionError as error:
        raise AssertionError("Emoji picker: " + " ".join(w["text"] for w in alice.words())
                             + "; controls: " + alice.accessible_controls()) from error
    alice.xdo("key", "Return")
    alice.xdo("key", "ctrl+a", "ctrl+c", "End")
    until("emoji inserted at room cursor", lambda: alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == "Room🌻Garden")

    alice.click("Info", left=440)
    alice.click("Threads", left=800)
    alice.click("Garden", left=800)
    alice.press_button("Choose thread emoji")
    alice.press_button("Insert rocket")
    alice.xdo("type", "Launch")
    alice.xdo("key", "Return")
    history = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/messages?dir=b&limit=20"
    def sent():
        with urlopen(Request(history, headers={"Authorization":"Bearer " + session["access_token"]})) as response:
            events = [e["content"] for e in json.load(response)["chunk"]]
        assert not any(e.get("body") == "Room🌻Garden" for e in events)
        return any(e.get("body") == "🚀Launch" and e.get("m.relates_to", {}).get("rel_type") == "m.thread" for e in events)
    until("rocket reply sent only to thread", sent)
    data = account_data(server, session, EVENT)
    assert data == {"other":"keep", "recent_emoji":[{"emoji":"🚀","total":3}, {"emoji":"🌻","total":4}]}, data
    assert account_data(server, session, LEGACY) == legacy
    assert open_element("--recent-emoji", CHATRIX_TEST_ROOM=alice.selected()).wait(timeout=120) == 0
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.press_button("Choose room emoji")
    def displayed():
        def left(name):
            bounds = alice.accessible_controls("--bounds", "Insert frequently used " + name).strip()
            return json.loads(bounds)[0] if bounds else None
        rocket, sunflower = left("rocket"), left("sunflower")
        return rocket is not None and sunflower is not None and rocket < sunflower
    until("newest choice wins the tie after restart", displayed)
    alice.press_button("Insert frequently used rocket")
    until("picked favourite stays unique", lambda: account_data(server, session, EVENT).get("recent_emoji") ==
          [{"emoji":"🚀","total":5}, {"emoji":"🌻","total":4}])
    print("PASS: Chatrix merged the legacy counts, inserted a sunflower at the room cursor and sent a rocket in a thread. Element's choice broke the tie after restart.", flush=True)

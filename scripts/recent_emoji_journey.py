"""Use the room and thread emoji pickers and compare their account history in Element."""
import json
import os
import re
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from session_record_journey import account_data

EVENT = "m.recent_emoji"
LEGACY = "io.element.recent_emoji"


def element(page, server, session, shot):
    from playwright.sync_api import expect

    page.get_by_role("button", name="Room Options", exact=True).press("Enter")
    page.get_by_role("menuitemcheckbox", name="Show message previews").press("Enter")
    page.keyboard.press("Escape")
    item = page.locator(".mx_RoomListItemView").filter(has_text="Workshop DM")
    expect(item).to_contain_text("bob: Aster")
    summary = page.get_by_role("button", name="Open thread", exact=True).filter(has_text="Launch")
    expect(summary).to_contain_text("2 replies")
    rect = summary.bounding_box()
    assert (rect["x"], rect["width"], rect["height"]) == (522, 267, 40), rect
    print("Element thread summary:", rect, summary.inner_text(), flush=True)
    shot("thread-summary")
    button = page.get_by_role("button", name="Emoji", exact=True)
    bounds = button.bounding_box()
    assert (bounds["width"], bounds["height"]) == (26, 26), bounds
    button.click()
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
    page.keyboard.press("Escape")
    expect(recent).to_be_hidden()
    room = quote(os.environ["CHATRIX_TEST_ROOM"], safe="")
    relation = {"rel_type":"m.annotation", "event_id":os.environ["CHATRIX_REACTION_TARGET"], "key":"🌻"}
    request = Request(server + f"/_matrix/client/v3/rooms/{room}/send/m.reaction/sunflower",
                      headers={"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"},
                      method="PUT", data=json.dumps({"m.relates_to":relation}).encode())
    with urlopen(request, timeout=10) as response:
        assert json.load(response)["event_id"]
    expect(item).to_contain_text("reacted")
    shot("reaction-preview")
    print("Element reaction preview:", item.inner_text(), flush=True)
    expect(item).to_contain_text("You reacted 🌻 to Aster")
    sunflower = page.locator(".mx_EventTile").filter(has_text="Aster").get_by_role("button").filter(has_text="🌻")
    expect(sunflower).to_have_css("background-color", "rgb(0, 37, 19)")
    expect(sunflower).to_have_css("border-color", "rgb(0, 122, 98)")
    assert sunflower.bounding_box()["height"] == 24
    bob = peer_login(server)
    tile = page.locator(".mx_EventTile").filter(has_text="Aster")
    tile.locator(".mx_EventTile_line").hover()
    tools = tile.locator(".mx_MessageActionBar")
    expect(tools).to_be_visible()
    print("Element message tools:", tools.bounding_box(), tools.aria_snapshot(), flush=True)
    assert (tools.bounding_box()["width"], tools.bounding_box()["height"]) == (180, 36)
    assert re.findall('button "([^"]+)"', tools.aria_snapshot()) == [
        "React", "Reply", "Reply in thread", "Pin", "Options"]
    shot("message-tools")
    def reaction(key):
        return tile.get_by_role("button").filter(has_text=re.compile(rf"^{key}\s*1$"))
    extra = []
    for key in "ABCDEFGHI":
        extra.append(bob(f"rooms/{room}/send/m.reaction/extra-{key}", {"m.relates_to":{**relation, "key":key}})["event_id"])
        if key == "H":
            expect(tile.get_by_role("button", name="Show all", exact=True)).to_have_count(0)
            expect(reaction("H")).to_be_visible()
    show = tile.get_by_role("button", name="Show all", exact=True)
    expect(show).to_be_visible()
    expect(reaction("H")).to_have_count(0)
    show.click()
    expect(reaction("I")).to_be_visible()
    shot("expanded-reactions")
    sunflower.hover()
    add = tile.get_by_role("button", name="Add reaction", exact=True)
    expect(add).to_be_visible()
    rect = add.bounding_box()
    assert (rect["width"], rect["height"]) == (24, 24), rect
    add.click(button="right")
    expect(page.locator(".mx_EmojiPicker")).to_be_visible()
    shot("add-reaction")
    page.keyboard.press("Escape")
    expect(page.locator(".mx_EmojiPicker")).to_be_hidden()
    for i, event in enumerate(extra):
        bob(f"rooms/{room}/redact/{quote(event, safe='')}/clear-{i}", {})
    expect(item).to_contain_text("You reacted 🌻 to Aster")
    print("PASS: Element showed nine reactions, then eight and Show all at ten. Show all revealed the last two.", flush=True)
    page.locator(".mx_RoomHeader").get_by_role("button", name="Threads", exact=True).click()
    panel = page.locator(".mx_ThreadPanel")
    expect(panel).to_contain_text("Garden")
    tile = panel.locator('.mx_EventTile[data-shape="ThreadsList"]').filter(has_text="Garden")
    rect = tile.bounding_box()
    print("Element Garden row:", rect, flush=True)
    assert tuple(round(rect[k]) for k in ("x", "y", "width", "height")) == (809, 637, 299, 89), rect
    shot("thread-list")
    trigger = panel.get_by_role("button", name="Show: All threads")
    trigger.click()
    page.evaluate("document.fonts.ready")
    rect = trigger.bounding_box()
    print("Element thread filter:", rect, flush=True)
    assert (rect["x"], rect["y"], rect["height"]) == (866, 80.5, 26) and 136 <= rect["width"] <= 140, rect
    expect(page.get_by_text("Shows all threads from current room", exact=True)).to_be_visible()
    expect(page.get_by_text("Shows all threads you've participated in", exact=True)).to_be_visible()
    shot("thread-filters")
    page.keyboard.press("Escape")
    page.locator(".mx_RoomListItemView").filter(has_text="Outside space").click()
    expect(page.locator(".mx_RoomHeader")).to_contain_text("Outside space")
    if not panel.is_visible():
        page.locator(".mx_RoomHeader").get_by_role("button", name="Threads", exact=True).click()
    expect(panel).to_contain_text("Threads help keep your conversations on-topic and easy to track.")
    expect(trigger).to_have_count(0)
    shot("empty-threads")


def chatrix(alice, server, until, open_element):
    session = alice.session()["session"]
    legacy = {"recent_emoji":[["🌻", 3], ["🚀", 2]]}
    account_data(server, session, LEGACY, legacy)
    account_data(server, session, EVENT, {"other":"keep", "recent_emoji":[{"emoji":"🌻","total":1}]})
    alice.click("Close", left=800)
    alice.open_room_threads()
    until("empty thread list", lambda: any(label.startswith("Threads help keep")
          for label in json.loads(alice.accessible_controls("--status"))))
    assert "Show: All threads" not in json.loads(alice.accessible_controls())
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-empty-threads.png")
    alice.press_button("Close")
    alice.click("DM", left=70, right=438)
    alice.type_message("RoomGarden", left=440)
    alice.xdo("key", "Home", "Right", "Right", "Right", "Right")
    def open_from_toolbar(label):
        x, y, w, h = json.loads(alice.accessible_controls("--bounds", label))
        assert (w, h) == (26, 26), (label, w, h)
        alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    open_from_toolbar("Choose room emoji")
    until("legacy sunflower in picker", lambda: "Insert frequently used sunflower" in json.loads(alice.accessible_controls()))
    def choice(name):
        return "Insert " + name in json.loads(alice.accessible_controls())
    alice.press_button("Emoji category: Smileys & People")
    until("start of Smileys & People", lambda: choice("grinning face"))
    alice.xdo("key", "End")
    until("End opened Flags", lambda: choice("chequered flag"))
    alice.xdo("key", "Left")
    until("Left opened Symbols", lambda: choice("ATM sign"))
    alice.xdo("key", "Right", "Home")
    until("Home returned to Frequently used", lambda: choice("frequently used sunflower"))
    alice.xdo("key", "Escape")
    until("Escape closed the emoji picker", lambda: "Emoji category: Flags" not in json.loads(alice.accessible_controls()))
    alice.press_button("Choose room emoji")
    until("emoji picker reopened before typing", lambda: choice("frequently used sunflower"))
    alice.xdo("type", ":-)")
    until("emoticon found a smiling face", lambda: choice("slightly smiling face"))
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "sunflower")
    try:
        until("sunflower search result", lambda: "Insert sunflower" in json.loads(alice.accessible_controls()))
    except AssertionError as error:
        raise AssertionError("Emoji picker: " + " ".join(w["text"] for w in alice.words())
                             + "; controls: " + alice.accessible_controls()) from error
    alice.xdo("key", "Return")
    alice.xdo("key", "ctrl+a", "ctrl+c", "End")
    until("emoji inserted at room cursor", lambda: alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == "Room🌻Garden")

    alice.press_button("Room info")
    alice.click("Threads", left=800)
    alice.click("Garden", left=800)
    until("thread toolbar", lambda: "Choose thread emoji" in json.loads(alice.accessible_controls()))
    open_from_toolbar("Choose thread emoji")
    until("thread picker offers both frequently used choices", lambda: choice("frequently used rocket"))
    alice.xdo("key", "Right", "Right", "Return")
    alice.xdo("type", "Launch")
    alice.xdo("key", "Return")
    history = server + "/_matrix/client/v3/rooms/" + quote(alice.selected(), safe="") + "/messages?dir=b&limit=20"
    def sent():
        with urlopen(Request(history, headers={"Authorization":"Bearer " + session["access_token"]})) as response:
            events = [e["content"] for e in json.load(response)["chunk"]]
        assert not any(e.get("body") == "Room🌻Garden" for e in events)
        return any(e.get("body") == "🚀Launch" and e.get("m.relates_to", {}).get("rel_type") == "m.thread" for e in events)
    until("rocket reply sent only to thread", sent)
    alice.xdo("key", "ctrl+period")
    summary = "Open thread: 2 replies, alice: 🚀Launch"
    def full_width_summary():
        bounds = alice.button_bounds(summary)
        x, y, w, h = bounds
        # Remeasure after closing the panel. Bob's next emoji starts a new group.
        if x == 522 and alice.color_area((42, 191, 206), f"30x30+466+{y+h+17}") > 500:
            return bounds
    x, y, w, h = until("new sender group below Garden", full_width_summary)
    assert (x, w, h) == (522, 267, 40), (x, y, w, h)
    print("Chatrix thread summary:", (x, y, w, h), flush=True)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-thread-summary.png")
    alice.open_room_threads()
    root = "Open thread: Garden 🌻"
    before = alice.button_bounds(root)
    print("Chatrix Garden row:", before, flush=True)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-thread-list.png")
    assert before == [809, 637, 299, 89], before
    assert alice.color_area((42, 191, 206), "32x32+817+645") > 700
    mark = alice.button_bounds("Mark all as read")
    x, y, w, h = alice.button_bounds("Show: All threads")
    print("Chatrix thread filter:", (x, y, w, h), "Mark all as read:", mark, flush=True)
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.button_bounds("My threads")
    assert alice.button_bounds(root) == before
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-thread-filters.png")
    assert mark[0] == 817 and 79 <= mark[1] <= 80 and mark[2:] == [28, 28], mark
    assert x == 866 and 80 <= y <= 81 and abs(w - 139) <= 1 and h == 26, (x, y, w, h)
    alice.xdo("mousemove", "--window", alice.window, 449, 25, "click", 1)
    until("filter dismissed outside", lambda: "My threads" not in json.loads(alice.accessible_controls()))
    alice.press_button("Back to room info")
    alice.see("Pinned", left=800)
    alice.click("Threads", left=800)
    alice.press_button(root)
    alice.button_bounds("Choose thread emoji")
    data = account_data(server, session, EVENT)
    assert data == {"other":"keep", "recent_emoji":[{"emoji":"🚀","total":3}, {"emoji":"🌻","total":4}]}, data
    assert account_data(server, session, LEGACY) == legacy
    bob = peer_login(server)
    path = "rooms/" + quote(alice.selected(), safe="")
    target = bob(path + "/send/m.room.message/aster", {"msgtype":"m.text", "body":"Aster"})["event_id"]
    row = alice.see("Aster", left=440, right=800)
    alice.xdo("mousemove", "--window", alice.window, int(row["left"]) + 5, int(row["top"]) + 4)
    buttons = [alice.button_bounds(label, 440, 800) for label in ("React", "Reply", "Reply in thread", "Pin", "Options")]
    print("Chatrix message tools:", buttons, flush=True)
    assert all(rect[2:] == [28, 28] for rect in buttons)
    assert [rect[0] for rect in buttons] == [616, 652, 688, 724, 760]
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-message-tools.png")
    x, y, w, h = buttons[0]
    alice.xdo("mousemove", "--window", alice.window, x - 36, y + h // 2)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-message-approach.png")
    assert alice.button_bounds("React", 440, 800) == buttons[0]
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    alice.button_bounds("React with thumbs up")
    alice.xdo("key", "Escape")
    until("dismissed the first reaction picker", lambda: "React with thumbs up" not in json.loads(alice.accessible_controls()))
    alice.press_button("Room Options")
    alice.press_button("Show message previews: off")
    def sidebar():
        return {r["text"] for r in alice.words(enlarged=True, region=(68, 438))}
    until("Aster before reacting", lambda: {"bob:", "Aster"} <= sidebar())
    assert open_element("--recent-emoji", CHATRIX_TEST_ROOM=alice.selected(), CHATRIX_REACTION_TARGET=target).wait(timeout=120) == 0
    until("reaction from Element", lambda: {"You", "reacted", "Aster"} <= sidebar())
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-reaction-preview.png")
    x, y, w, h = alice.button_bounds("Remove 🌻 reaction, 1", 440, 800)
    assert h == 24 and 35 <= w <= 45, (x, y, w, h)
    assert alice.color_area((0, 37, 19), f"{w}x{h}+{x}+{y}") > 300
    assert alice.color_area((0, 122, 98), f"{w}x{h}+{x}+{y}") > 25
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2)
    alice.see("sunflower", left=440)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/sunflower-tooltip.png")
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    until("own reaction after restart", lambda: {"You", "reacted", "Aster"} <= sidebar())
    print("PASS: both lists showed You reacted to Aster. The reaction survived restart.", flush=True)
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
    event = bob(path + "/send/m.room.message/coneflower", {"msgtype":"m.text", "body":"Coneflower"})["event_id"]
    def react():
        target = alice.see("Coneflower", left=440)
        alice.xdo("mousemove", "--window", alice.window, int(target["left"]) + 4, int(target["top"]) + 4, "click", 3)
        alice.click("React", left=440)
    def hearts():
        events = bob(path + "/relations/" + quote(event, safe="") + "/m.annotation/m.reaction", version="v1")["chunk"]
        return [r for r in events if r["sender"] == session["user_id"] and r["content"]["m.relates_to"]["key"] == "❤️"]
    react()
    alice.press_button("React with red heart")
    until("Bob received one heart on Coneflower", lambda: len(hearts()) == 1)
    until("Alice closed the reaction picker", lambda: "Emoji category: Flags" not in json.loads(alice.accessible_controls()))
    until("reaction on Coneflower", lambda: {"You", "reacted", "Coneflower"} <= sidebar())
    react()
    alice.press_button("Remove red heart")
    until("Bob saw the heart removed", lambda: not hearts())
    until("message preview restored", lambda: {"bob:", "Coneflower"} <= sidebar() and "reacted" not in sidebar())
    bob(path + "/send/m.reaction/older", {"m.relates_to":{"rel_type":"m.annotation", "event_id":target, "key":"🌷"}})
    until("Bob reacted to an older message", lambda: {"bob", "reacted", "Aster"} <= sidebar())
    bob(path + "/redact/" + quote(target, safe="") + "/remove", {})
    until("redacting the target restored Coneflower", lambda: {"bob:", "Coneflower"} <= sidebar() and "reacted" not in sidebar())
    print("PASS: removing the heart and redacting the target of Bob's later reaction each restored Coneflower.", flush=True)
    counts = account_data(server, session, EVENT)["recent_emoji"]
    assert counts == [{"emoji":"❤️","total":1}, {"emoji":"🚀","total":5}, {"emoji":"🌻","total":4}], counts
    print("PASS: selecting the heart added a reaction on Bob's message. The picker marked it for removal; removing it cleared Bob's reaction count and kept a single use in account history.", flush=True)
    bob(path + "/send/m.reaction/custom", {"m.relates_to":{"rel_type":"m.annotation", "event_id":event, "key":"Pollen"}})
    x, y, w, h = alice.button_bounds("React with Pollen, 1", 440, 800)
    assert alice.color_area((24, 26, 31), f"{w}x{h}+{x}+{y}") > 300
    alice.xdo("mousemove", "--window", alice.window, x + w // 2, y + h // 2, "click", 1)
    def pollen():
        events = bob(path + "/relations/" + quote(event, safe="") + "/m.annotation/m.reaction", version="v1")["chunk"]
        return {r["sender"] for r in events if r["content"]["m.relates_to"]["key"] == "Pollen"}
    until("both senders on the original message", lambda: pollen() == {session["user_id"], "@bob:chatrix.test"})
    x, y, w, h = alice.button_bounds("Remove Pollen reaction, 2")
    alice.xdo("mousemove", "--window", alice.window, x + w // 2 + 2, y + h // 2)
    def both_names():
        words = [r["text"].lower() for r in alice.words(enlarged=True, region=(440, 800))
                 if int(r["top"]) >= y]
        return "bob and alice" in " ".join(words) or "alice and bob" in " ".join(words)
    try:
        until("Pollen tooltip names both senders", both_names)
    finally:
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/reaction-tooltip.png")
    alice.xdo("mousemove", "--window", alice.window, 12, 12)
    alice.focus_button("Remove Pollen reaction, 2")
    alice.xdo("key", "Return")
    until("only Bob's reaction remains", lambda: pollen() == {"@bob:chatrix.test"})
    alice.button_bounds("React with Pollen, 1")
    print("PASS: both sunflower buttons were 24 px high with the selected colors. Clicking Pollen added a second reaction. Return removed only Alice's.", flush=True)
    for key in "ABCDEFGHI":
        bob(path + "/send/m.reaction/pollen-" + key, {"m.relates_to":{"rel_type":"m.annotation", "event_id":event, "key":key}})
        if key == "H":
            alice.button_bounds("React with H, 1")
            assert "Show all reactions" not in json.loads(alice.accessible_controls())
    alice.button_bounds("Show all reactions")
    choices = json.loads(alice.accessible_controls())
    assert "React with Pollen, 1" in choices and "React with G, 1" in choices
    assert "React with H, 1" not in choices and "React with I, 1" not in choices
    alice.focus_button("Show all reactions")
    alice.xdo("key", "Return")
    alice.button_bounds("React with I, 1")
    assert "Show all reactions" not in json.loads(alice.accessible_controls())
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-expanded-reactions.png")
    print("PASS: Chatrix kept all nine groups and folded the tenth. Enter revealed H and I in arrival order.", flush=True)
    x, y, w, h = alice.button_bounds("Add reaction", 440, 800)
    assert (w, h) == (24, 24), (x, y, w, h)
    crop = f"{w}x{h}+{x}+{y}"
    assert alice.color_area((16, 19, 23), crop) == w * h
    px, py, pw, ph = alice.button_bounds("React with Pollen, 1")
    alice.xdo("mousemove", "--window", alice.window, px + pw // 2, py + ph // 2)
    try:
        until("hover shows Add reaction", lambda: alice.text_ink((128, 137, 148), crop), timeout=5)
        alice.xdo("mousemove", "--window", alice.window, x + 12, y + 12, "click", 3)
        alice.button_bounds("React with red heart")
        assert "Reply" not in json.loads(alice.accessible_controls())
    finally:
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-add-reaction.png")
    alice.xdo("key", "Escape")
    until("Escape closed reaction popup", lambda: "React with red heart" not in json.loads(alice.accessible_controls()))
    assert not hearts()
    alice.xdo("mousemove", "--window", alice.window, x + 12, y + 12, "click", 1)
    alice.button_bounds("React with red heart")
    alice.xdo("mousemove", "--window", alice.window, 400, 440, "click", 1)
    until("outside click closed reaction popup", lambda: "React with red heart" not in json.loads(alice.accessible_controls()))
    alice.xdo("mousemove", "--window", alice.window, x + 12, y + 12, "click", 1)
    alice.press_button("React with red heart")
    until("picker sent a heart to Coneflower", lambda: len(hearts()) == 1)
    alice.button_bounds("Remove ❤️ reaction, 1", 440, 800)
    alice.xdo("key", "ctrl+a", "ctrl+c", "End")
    until("room composer regained focus", lambda:
          alice.run("xclip", "-selection", "clipboard", "-o", check=False).stdout == "Room🌻Garden🚀")
    print("PASS: both apps opened the 24 px Add reaction button on right-click. Escape and outside click cancelled. Clicking sent one heart on Coneflower.", flush=True)

    alice.enable_device_tools()
    session = alice.session()["session"]
    keep = {"other":{"keep":True}}
    account_data(server, session, EVENT, {**keep, "recent_emoji":counts})
    account_data(server, session, LEGACY, legacy)
    inherited = [{"emoji":"🌻","total":3}, {"emoji":"🚀","total":2}]
    def edit(value, expected, invalid, error):
        alice.edit_setting("recent_emoji", "Account", value,
                           json.dumps(expected, ensure_ascii=False, separators=(",", ":")),
                           ("Account",), invalid=invalid, error_word=error)
    cherry = {"emoji":"🍒","total":8}
    entries = [cherry, {"emoji":"🌻","total":1}]
    edit(entries, [cherry, *inherited], [cherry, cherry], "distinct")
    assert account_data(server, session, EVENT) == {**keep, "recent_emoji":entries}
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.press_button("Choose room emoji")
    until("saved cherries beside legacy counts", lambda: choice("frequently used cherries") and choice("frequently used sunflower"))
    assert not choice("frequently used red heart")
    alice.xdo("key", "Escape")
    edit(None, inherited, [{"emoji":"🍒","total":-1}], "integer")
    session = alice.session()["session"]
    assert account_data(server, session, EVENT) == keep
    assert account_data(server, session, LEGACY) == legacy
    alice.press_button("Choose room emoji")
    until("legacy emoji after reset", lambda: choice("frequently used rocket") and choice("frequently used sunflower"))
    assert not choice("frequently used cherries")
    print("PASS: the explorer rejected duplicate emoji and a negative total. Cherries survived restart. Reset restored the legacy counts and kept unrelated data.", flush=True)


def peer_login(server):
    headers = {"Content-Type":"application/json"}
    def peer(path, body=None, version="v3", method=None):
        req = Request(server + "/_matrix/client/" + version + "/" + path, headers=headers,
                      data=None if body is None else json.dumps(body).encode(),
                      method=method or ("PUT" if body is not None else "GET"))
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    login = peer("login", {"type":"m.login.password", "identifier":{"type":"m.id.user","user":"bob"},
                           "password":"chatrix-test-password"}, method="POST")
    headers["Authorization"] = "Bearer " + login["access_token"]
    return peer

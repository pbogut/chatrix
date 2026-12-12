"""Check pin notices against real room state and follow their links."""
import json
import os
import subprocess
from threading import Event
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen
from room_loading_journey import matrix_proxy
from session_record_journey import account_data


def run(app, server, until, cleanup):
    pending, release = Event(), Event()
    held = None
    def intercept(path, body):
        if held and unquote(path).endswith("/event/" + held):
            pending.set()
            assert release.wait(45)
    app.login(server=matrix_proxy(server, cleanup, intercept))
    cleanup.callback(release.set)
    app.click("DM", left=70, right=438)
    app.see("Welcome", left=440)
    app.type_message("PinDraft")
    base = server + "/_matrix/client/v3/rooms/" + quote(app.selected(), safe="")
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"], "Content-Type": "application/json"}

    def put(path, content):
        with urlopen(Request(base + path, headers=headers, method="PUT", data=json.dumps(content).encode())) as response:
            return json.load(response)["event_id"]

    def pins(*events):
        put("/state/m.room.pinned_events", {"pinned": events})

    def seen(content=None):
        return account_data(server, app.session()["session"], "im.vector.room.read_pins", content, room=app.selected())

    def snapshot(name):
        app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/" + name + ".png")

    def highlighted(word):
        text = next((w for w in app.words(region=(440, 800), enlarged=True)
                     if w["text"] == word and int(w["top"]) > 128), None)
        return text and app.color_area((38, 40, 45), f"80x10+645+{text['top']}") > 700

    newest = "View the pinned message in the timeline and the newest pinned message here"
    older = "View the pinned message in the timeline and the next oldest pinned message here"

    def banner(word):
        return any(word in text for text in json.loads(app.accessible_controls("--status")))

    first, second = [put("/send/m.room.message/" + name, {"msgtype": "m.text", "body": name})
                     for name in ("Juniper", "Foxglove")]
    keep = {"org.example.keep":{"nested":True}}
    seen({"event_ids":[first], **keep})
    pins(second, first)
    app.button_bounds("See all pinned messages")
    assert "Go to pinned message" not in json.loads(app.accessible_controls())
    x, y, w, h = app.button_bounds(newest)
    assert (y, h) == (64, 63), (x, y, w, h)
    snapshot("banner")
    until("newest message in banner", lambda: banner("Foxglove"))
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    until("banner highlighted Foxglove and advanced to Juniper", lambda: banner("Juniper") and highlighted("Foxglove"))
    app.focus_button(older)
    app.xdo("key", "Return")
    until("banner wrapped to Foxglove", lambda: banner("Foxglove") and highlighted("Juniper"))
    print("PASS: the 64 px banner started with the newest event despite reverse pin order. Click and Enter cycled through both highlights.", flush=True)
    assert seen() == {"event_ids":[first], **keep}
    app.press_button("View all")
    app.see("Foxglove", left=800)
    until("viewed pins in room account data", lambda: seen() == {"event_ids":[second, first], **keep})
    app.press_button("Close list")
    app.button_bounds("View all")
    app.focus_button("See all pinned messages")
    app.xdo("key", "Return")
    for word in ("Juniper", "Foxglove"):
        app.see(word, left=800)
    snapshot("bulk-pins")
    print("PASS: a two-message pin linked to the list. Enter opened both messages in the right panel.", flush=True)

    # There is a separate menu for each pin. The oldest message is first.
    x, _, w, h = app.button_bounds("Open menu", 800, 1120)
    assert (w, h) == (24, 24), (x, w, h)
    app.focus_button("Open menu")
    app.xdo("key", "Return")
    app.button_bounds("View in timeline", 800, 1120)
    app.xdo("key", "Escape")
    until("pin menu restored focus", lambda: "Open menu" in json.loads(app.accessible_controls("--focused")))
    app.xdo("mousemove", "--window", app.window, x + w // 2, 92, "click", 1)
    app.button_bounds("View in timeline", 800, 1120)
    snapshot("pin-menu")
    app.xdo("key", "Home", "Down", "Return")
    until("one pin hides the list toggle", lambda: "Close list" not in json.loads(app.accessible_controls()))
    x, y, w, h = app.button_bounds("Go to unpinned message")
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1,
            "mousemove", "--window", app.window, 1, 1)
    until("unpinned Juniper highlighted", lambda: highlighted("Juniper"))
    app.see("Foxglove", left=800)
    until("Juniper left the panel", lambda: not any(word["text"] == "Juniper" for word in app.words(region=(800, 1120))))
    snapshot("unpinned")
    assert seen() == {"event_ids":[second, first], **keep}
    print("PASS: Down and Enter in the first pin menu unpinned Juniper. Its notice highlighted Juniper and only Foxglove stayed in the list.", flush=True)

    third = put("/send/m.room.message/Linden", {"msgtype": "m.text", "body": "Linden"})
    pins(second, third)
    until("new pin resets the banner", lambda: banner("Linden"))
    app.focus_button("Go to pinned message")
    app.xdo("key", "Return")
    until("pinned Linden highlighted", lambda: highlighted("Linden"))
    app.see("Linden", left=800)
    until("new pin in the open list marked read", lambda: seen() == {"event_ids":[second, third], **keep})
    print("PASS: only opening the pin list marked Foxglove read. Unpinning kept the read IDs until Linden arrived. The nested account field survived.", flush=True)
    app.see("PinDraft", left=440, right=800)
    snapshot("pinned")
    print("PASS: Enter on the new pin notice highlighted Linden. The open list updated and PinDraft survived.", flush=True)
    app.press_button("Close list")
    secret = put("/send/m.room.message/Secret", {"msgtype":"m.text", "body":"Aster Violet",
                 "format":"org.matrix.custom.html", "formatted_body":'Aster <span data-mx-spoiler>Violet</span>'})
    pins(secret)
    until("spoiler preview visible", lambda: banner("Aster"))
    assert not banner("Violet")
    app.press_button("Reveal spoiler")
    app.see("Violet", left=440)
    assert banner("Aster") and not banner("Violet")
    assert seen() == {"event_ids":[second, third], **keep}
    app.press_button("Room info")
    app.press_button("Pinned messages")
    app.see("Aster", left=800)
    assert not any(w["text"] == "Violet" for w in app.words(region=(800, 1120), enlarged=True))
    snapshot("pin-spoiler")
    app.press_button("Open menu")
    app.press_button("Forward")
    app.button_bounds("Close Forward")
    preview = app.see("Aster", left=300, right=800)
    assert 115 < int(preview["top"]) < 280, preview
    assert not any("Violet" in w["text"] for w in app.words(region=(300, 800), enlarged=True))
    snapshot("forward-spoiler")
    app.xdo("mousemove", "--window", app.window, 100, 120, "click", 1)
    until("outside click dismissed Forward", lambda: "Close Forward" not in json.loads(app.accessible_controls()))
    app.button_bounds("Open menu")
    print("PASS: Forward concealed Violet after the timeline reveal. Clicking outside returned to pins.", flush=True)
    app.press_button("Close")
    orchid = put("/send/m.room.message/Edit", {"msgtype":"m.text", "body":"* Orchid",
        "m.new_content":{"msgtype":"m.text", "body":"Orchid"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":secret}})
    until("pin preview updated after edit", lambda: banner("Orchid") and not banner("Aster"))
    put("/redact/" + quote(orchid, safe="") + "/UndoEdit", {})
    until("pin preview restored after redacting the edit", lambda: banner("Aster") and not banner("Orchid"))
    assert not banner("Violet")
    print("PASS: redacting the last edit restored the original pin preview with its spoiler concealed.", flush=True)
    put("/redact/" + quote(secret, safe="") + "/Removed", {})
    until("pin preview updated after redaction", lambda: banner("Message removed") and not banner("Orchid"))
    print("PASS: the pinned preview followed an edit and redaction while the list was closed.", flush=True)
    pins()
    until("last unpin removed banner", lambda: newest not in json.loads(app.accessible_controls()))
    app.see("PinDraft", left=440)
    print("PASS: revealing Violet kept it concealed in the banner. Removing the last pin hid the banner and preserved PinDraft.", flush=True)

    def state():
        with urlopen(Request(base + "/state/m.room.pinned_events", headers=headers)) as response:
            return json.load(response)

    pins(second, first)
    app.press_button("View all")
    app.press_button("Unpin all messages")
    app.button_bounds("Continue")
    app.xdo("key", "Escape")
    app.button_bounds("Unpin all messages")
    assert state()["pinned"] == [second, first]
    app.press_button("Unpin all messages")
    app.button_bounds("Continue")
    snapshot("confirm-unpin")
    extra = {"org.example.keep": {"nested": True}}
    put("/state/m.room.pinned_events", {"pinned": [second, first, third], **extra})
    until("pin changed during confirmation", lambda: banner("Linden"))
    read_list = {"event_ids":[second, first, third], **keep}
    until("all three pins recorded before clearing the list", lambda: seen() == read_list)
    app.press_button("Continue")
    app.see("changed", left=800)
    assert state() == {"pinned": [second, first, third], **extra}
    print("PASS: Escape kept both pins. Adding Linden during confirmation prevented a stale Unpin all write.", flush=True)
    app.press_button("Unpin all messages")
    app.press_button("Continue")
    until("empty pin panel", lambda: "Pin important messages so that they can be easily discovered"
          in json.loads(app.accessible_controls("--status")))
    assert state() == {"pinned": [], **extra}
    assert "Unpin all messages" not in json.loads(app.accessible_controls())
    snapshot("empty-pins")
    app.press_button("Back to room info")
    app.button_bounds("Pinned messages")
    app.see("PinDraft", left=440, right=800)
    print("PASS: confirming the current list removed all three pins, preserved the nested extension and showed the empty panel.", flush=True)
    pins(third)
    app.press_button("Pinned messages")
    app.press_button("Open menu")
    app.button_bounds("Forward")
    snapshot("pin-actions")
    app.xdo("key", "End", "Up", "Return")
    app.focus_button("Send: Workshop DM")
    app.xdo("key", "Return")
    app.button_bounds("Queued: Workshop DM")
    assert app.accessible_controls("--can-press", "Queued: Workshop DM").strip() == "false"
    app.press_button("Close Forward")
    until("pin trigger regained focus", lambda: "Open menu" in json.loads(app.accessible_controls("--focused")))

    def linden_events():
        with urlopen(Request(base + "/messages?dir=b&limit=40", headers=headers)) as response:
            return {e["event_id"] for e in json.load(response)["chunk"] if e["content"].get("body") == "Linden"}

    until("two separate Linden messages", lambda: len(linden_events()) == 2)
    copy, = linden_events() - {third}
    app.press_button("Open menu")
    app.press_button("Forward")
    app.button_bounds("Close Forward")
    pins()
    until("unpinning dismissed Forward", lambda: "Close Forward" not in json.loads(app.accessible_controls()))
    assert linden_events() == {third, copy}
    pins(third)
    app.press_button("Open menu")
    app.press_button("Delete")
    app.button_bounds("Cancel")
    app.xdo("key", "Escape")
    app.button_bounds("Unpin all messages")
    assert linden_events() == {third, copy}
    app.press_button("Open menu")
    app.press_button("Delete")
    app.button_bounds("Cancel")
    app.press_button("Delete")
    until("only the unpinned copy survives", lambda: linden_events() == {copy})
    until("redaction visible in the banner", lambda: banner("Message removed"))
    assert state()["pinned"] == [third]
    app.see("PinDraft", left=440, right=800)
    print("PASS: Forward sent a distinct Linden event. Escape cancelled deletion, then Delete redacted only the pinned original.", flush=True)

    def reply(name):
        return put("/send/m.room.message/" + name, {"msgtype":"m.text", "body":name,
            "m.relates_to":{"rel_type":"m.thread", "event_id":first, "is_falling_back":True,
                            "m.in_reply_to":{"event_id":first}}})

    def thread_highlight(word):
        for contrast in (False, True):
            text = next((w for w in app.words(contrast, region=(800, 1120), enlarged=True) if w["text"] == word), None)
            if text:
                return app.color_area((38, 40, 45), f"70x10+980+{text['top']}") > 650
        return False

    app.press_button("Close")
    until("pin panel closed before restart", lambda: "Open menu" not in json.loads(app.accessible_controls()))
    assert seen() == read_list, seen()
    # Leave a gap in sync: the earliest reply must come from thread pagination.
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    early = reply("Dahlia")
    for i in range(40):
        reply(f"Sprig{i}")
    late = reply("Pear")
    pins(late, early)
    app.start()
    until("latest pinned reply", lambda: banner("Pear"))
    assert seen() == read_list, seen()
    app.press_button(newest)
    app.focus_button("Thread options")
    try:
        until("highlighted latest reply", lambda: thread_highlight("Pear"))
        app.type_message("ThreadDraft", left=800)
        app.press_button(older)
        app.focus_button("Thread options")
        until("highlighted earliest reply", lambda: thread_highlight("Dahlia"))
    finally:
        snapshot("thread-pin")
    app.see("ThreadDraft", left=800)
    app.see("PinDraft", left=440, right=800)
    assert "Return to live" not in json.loads(app.accessible_controls())
    print("PASS: the banner opened Pear in its thread, then highlighted Dahlia 41 replies earlier. Both drafts survived.", flush=True)
    app.press_button("View all")
    until("both thread pins marked read", lambda: seen() == {"event_ids":[late, early], **keep})
    app.press_button("Reply to a thread message")
    app.focus_button("Thread options")
    until("pin list linked to the reply", lambda: thread_highlight("Pear"))
    app.see("ThreadDraft", left=800)
    app.see("PinDraft", left=440, right=800)
    print("PASS: the pin list opened the individual thread reply and restored ThreadDraft.", flush=True)

    png = subprocess.check_output(["convert", "-size", "400x300", "xc:#36a26b", "png:-"])
    with urlopen(Request(server + "/_matrix/media/v3/upload", png, {**headers, "Content-Type":"image/png"})) as response:
        uri = json.load(response)["content_uri"]
    photo = put("/send/m.room.message/fern", {"msgtype":"m.image", "body":"Fern Marigold", "filename":"plant.png",
                "format":"org.matrix.custom.html", "formatted_body":'<b>Fern</b> <span data-mx-spoiler>Marigold</span>',
                "url":uri, "info":{"w":400, "h":300, "mimetype":"image/png"}})
    pins(first, photo)
    until("photo in banner", lambda: banner("Fern"))
    app.press_button("View all")
    image = "Open pinned image: plant.png"
    def concealed():
        assert "Marigold" not in app.accessible_controls("--text")
        assert not any("Marigold" in w["text"] for w in app.words(enlarged=True))
    x, y, w, h = app.button_bounds(image, 800, 1120)
    assert h == 150, (x, y, w, h)
    green = (54, 162, 107)
    until("200 by 150 photo in the pin tile", lambda: app.color_area(green, f"{w}x{h}+{x}+{y}") == 30000)
    snapshot("pinned-photo")
    app.see("Fern", left=800)
    app.button_bounds("Open image: plant.png", 440, 800)
    concealed()
    app.xdo("mousemove", "--window", app.window, x + 80, y + 50, "click", 1)
    app.button_bounds("Close image")
    until("full-size pinned photo", lambda: app.color_area(green) > 110000)
    app.see("Fern")
    concealed()
    snapshot("pinned-photo-title")
    app.press_button("Image options")
    app.button_bounds("Hide preview")
    concealed()
    x, y, w, h = app.button_bounds("Close", 440, 800)
    app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
    app.press_button("Back to room info")
    app.press_button("Files")
    app.button_bounds("Open image from Files: Fern [Spoiler]", 800, 1120)
    app.see("Fern", left=800)
    concealed()
    app.press_button("Back to room info")
    app.press_button("Pinned messages")
    app.button_bounds(image)
    print("PASS: the formatted Fern caption hid Marigold in both image labels, the viewer title, Image options and Files.", flush=True)
    app.see("PinDraft", left=440, right=800)
    def preview_action(label):
        caption = until("Fern in the timeline", lambda: next((word for word in app.words(region=(440,800), enlarged=True)
                        if word["text"] == "Fern" and int(word["top"]) > 128), None))
        app.xdo("mousemove", "--window", app.window, int(caption["left"]) + 4, int(caption["top"]) + 5, "click", 3)
        app.press_button(label)
    def forward_preview(visible):
        preview_action("Forward")
        app.button_bounds("Close Forward")
        if visible:
            until("picture in Forward", lambda: app.color_area(green, "520x180+300+148") > 19000)
            assert app.accessible_controls("--image-bounds", "plant.png").strip()
        else:
            assert not app.color_area(green)
            assert not app.accessible_controls("--image-bounds", "plant.png").strip()
        concealed()
        snapshot("forward-photo" if visible else "forward-hidden")
        app.xdo("key", "Escape")
        until("returned to pins", lambda: "Close Forward" not in json.loads(app.accessible_controls()))
    forward_preview(True)
    preview_action("Hide preview")
    until("hidden in both panels", lambda: image not in json.loads(app.accessible_controls()) and not app.color_area(green))
    app.see("Fern", left=800)
    forward_preview(False)
    preview_action("Use room setting")
    app.focus_button(image)
    app.xdo("key", "Return")
    app.button_bounds("Close image")
    put("/redact/" + quote(photo, safe="") + "/removed", {})
    until("redaction closed the viewer", lambda: "Close list" in json.loads(app.accessible_controls()))
    assert image not in json.loads(app.accessible_controls())
    app.see("PinDraft", left=440, right=800)
    print("PASS: the 200 by 150 pin opened the original photo. Hide preview and reset applied to both panels. Redaction closed the viewer and kept PinDraft.", flush=True)

    missing = "$inaccessible:chatrix.test"
    pins(missing)
    until("missing pin cleared the old list and banner", lambda:
          {newest, older, "Open menu", "Unpin all messages"}.isdisjoint(json.loads(app.accessible_controls())))
    app.see("Loading", left=800)
    assert state()["pinned"] == [missing]
    print("PASS: an inaccessible pin cleared the old banner and tiles without changing room state.", flush=True)
    def plant(name):
        return put("/send/m.room.message/" + name, {"msgtype":"m.text", "body":name})
    ids = [first, missing] + [plant("Bud" + str(i)) for i in range(97)] + [plant("Yarrow")]
    extra = plant("Zinnia")
    pins(*ids, extra)
    until("first 100 state IDs marked read", lambda: seen() == {"event_ids":ids, **keep})
    until("last included pin is newest in banner", lambda: banner("Yarrow"))
    app.see("100", left=800)
    app.see("Juniper", left=800)
    snapshot("pin-limit")
    # X11 can coalesce wheel events while the lazy list measures new rows.
    app.xdo("mousemove", "--window", app.window, 975, 390)
    for _ in range(10):
        app.xdo("click", "--repeat", 60, "--delay", 20, 5)
        if any(w["text"] == "Yarrow" for w in app.words(region=(800,1120), enlarged=True)):
            break
    app.see("Yarrow", left=800)
    assert not any(w["text"] == "Zinnia" for w in app.words(region=(800,1120)))
    snapshot("pin-limit-end")
    app.press_button("Unpin all messages")
    app.button_bounds("Continue")
    pins(*ids, late)
    assert state()["pinned"] == ids + [late]
    app.press_button("Continue")
    app.see("changed", left=800)
    assert state()["pinned"] == ids + [late]
    assert "Pinned messages changed" in app.accessible_controls("--status")
    app.button_bounds("Unpin all messages")
    pins(*ids[1:], extra)
    until("Zinnia entered the first 100", lambda: banner("Zinnia") and seen()["event_ids"] == ids[1:] + [extra])
    app.see("PinDraft", left=440, right=800)
    print("PASS: the panel counted the first 100 IDs including a missing pin. Changing ID 101 invalidated Unpin all. Removing Juniper brought Zinnia into the banner and read list.", flush=True)

    app.press_button("Close list")
    app.all_rooms()
    app.press_button("Outside space")
    app.see("Newest", left=440)
    app.type_message("LoadDraft")
    base = server + "/_matrix/client/v3/rooms/" + quote(app.selected(), safe="")
    with urlopen(Request(base + "/messages?dir=b&limit=100", headers=headers)) as response:
        archive = {e["content"].get("body"):e["event_id"] for e in json.load(response)["chunk"]}
    held = archive["Beginning"]
    pins(held)
    until("fetch of the uncached first pin", pending.is_set)
    app.press_button("Room info")
    app.press_button("Pinned messages")
    app.see("Loading", left=800)
    pins(archive["Newest"])
    until("replacement pin synced before the original fetch finished",
          lambda: seen().get("event_ids") == [archive["Newest"]])
    release.set()
    until("replacement banner without a further pin change", lambda: banner("Newest"))
    app.see("Newest", left=800)
    assert "Beginning" not in app.accessible_controls("--text")
    assert "Pinned messages changed" not in app.accessible_controls("--status")
    app.see("LoadDraft", left=440, right=800)
    snapshot("pin-replaced-during-load")
    print("PASS: while Beginning was still loading, Synapse replaced it with Newest. The open panel, banner and read IDs followed the new list and kept LoadDraft.", flush=True)

    put("/send/m.room.message/sunrise", {"msgtype":"m.text", "body":"* Sunrise",
        "m.new_content":{"msgtype":"m.text", "body":"Sunrise"},
        "m.relates_to":{"rel_type":"m.replace", "event_id":held}})
    pins(held)
    until("old pin updated to Sunrise", lambda: banner("Sunrise"))
    x, y, w, h = app.edit_marker(800, 1120)
    assert 910 < x < 955, (x, y, w, h)
    app.xdo("mousemove", "--window", app.window, x + w//2, y + h//2, "click", 1)
    app.button_bounds("Close message edits")
    app.see("Beginning", left=240, right=480)
    app.see("Sunrise", left=240, right=480)
    snapshot("pin-edit-history")
    app.xdo("key", "Escape")
    until("focus returned to the pinned marker", lambda: any("view edits" in label
          for label in json.loads(app.accessible_controls("--focused"))))
    app.xdo("key", "Return")
    app.button_bounds("Close message edits")
    pins(archive["Newest"])
    until("unpin closed edit history", lambda: "Close message edits" not in json.loads(app.accessible_controls()))
    app.see("Newest", left=800)
    app.see("LoadDraft", left=440, right=800)
    assert "Return to live" not in json.loads(app.accessible_controls())
    print("PASS: the pinned edit marker opened Sunrise and its original Beginning outside loaded history. Escape restored focus, Enter reopened it and unpinning dismissed the history.", flush=True)

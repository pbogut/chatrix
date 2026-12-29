"""Compare date and read boundaries on the same application service messages."""
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from room_rows_journey import APPEARANCES, element_window
from divider_pixels import compare, pair

OUTPUT = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
DATES = ["Mon, Jan 15, 2024", "Yesterday", "Today"]
READ = "Read up to here"
PROFILE = "View sender profile: @gardenbridge:chatrix.test"


def element(page, shot):
    from playwright.sync_api import expect
    version = page.evaluate("window.mxPlatformPeg.get().getAppVersion()")
    assert version.lstrip("v") == "1.12.25" and page.evaluate("devicePixelRatio") == 1
    expect(page.locator(".mx_EventTile_line").filter(has_text="Willow")).to_be_visible()
    page.mouse.move(1, 1)
    marker = page.locator(".mx_MessagePanel_myReadMarker")
    today = page.locator(".mx_TimelineSeparator").last
    room = os.environ["CHATRIX_TEST_ROOM"]
    print("Element Desktop", version, today.aria_snapshot(), flush=True)
    expect(marker).to_have_attribute("data-scroll-tokens", os.environ["BIRCH"])
    shot("midnight")
    def wait_marker(event):
        page.wait_for_function("""([room, event]) => mxMatrixClientPeg.get().getRoom(room)
            .getAccountData('m.fully_read')?.getContent().event_id === event""",
            arg=[room, event], timeout=90000)

    def reopen(event):
        page.evaluate("location.hash = '/home'")
        expect(page.locator(".mx_HomePage")).to_be_visible()
        wait_marker(event)
        page.evaluate("id => location.hash = '/room/' + id", room)

    reopen(os.environ["CEDAR"])
    expect(marker).to_have_attribute("data-scroll-tokens", os.environ["CEDAR"])
    expect(marker.locator("hr")).to_be_visible()
    today.locator("h2").click()
    assert today.evaluate("e=> e.tabIndex < 0 && !e.contains(document.activeElement)")
    page.mouse.move(1, 1)
    for appearance in APPEARANCES:
        theme, density = appearance.split("-")
        for key, value in (("useCompactLayout", density == "compact"), ("theme", theme)):
            page.evaluate("([k,v]) => mxSettingsStore.setValue(k, null, 'device', v)", [key, value])
        expect(page.locator("body")).to_have_class("cpd-theme-" + theme)
        for size in (16, 22):
            page.evaluate("v => mxSettingsStore.setValue('fontSizeDelta', null, 'device', v)", size - 16)
            expect(page.locator("html")).to_have_css("font-size", f"{size}px")
            for width in (1120, 640):
                element_window(page, width)
                labels = page.locator(".mx_TimelineSeparator").evaluate_all("els => els.map(e=>e.ariaLabel)")
                assert [s.lower() for s in labels[-3:]] == [s.lower() for s in DATES], labels
                expect(marker).to_have_attribute("data-scroll-tokens", os.environ["CEDAR"])
                shot(f"{appearance}-{size}-{width}")
    element_window(page, 1120)
    page.evaluate("mxSettingsStore.setValue('fontSizeDelta', null, 'device', 0)")
    reopen(os.environ["WILLOW"])
    dogwood = page.locator(".mx_EventTile").filter(has_text="Dogwood").last
    expect(dogwood).to_be_in_viewport(timeout=20000)
    newest = dogwood.get_attribute("data-event-id")
    assert newest
    jump = page.get_by_role("button", name="Jump to first unread message")
    expect(jump).to_be_visible()
    print("Element jump", jump.bounding_box(), flush=True)
    composer = page.locator(".mx_MessageComposer [contenteditable=true]").first
    composer.fill("MidnightDraft")
    shot("offscreen")
    page.keyboard.press("Shift+PageUp")
    expect(marker).to_have_attribute("data-scroll-tokens", os.environ["WILLOW"])
    expect(marker.locator("hr")).to_be_in_viewport()
    expect(jump).to_be_hidden()
    expect(page.locator(".mx_EventTile").filter(has_text="Spruce")).to_contain_text("@gardenbridge:chatrix.test")
    expect(page.get_by_text("Oak3", exact=True)).to_be_in_viewport()
    shot("jump")
    print("Element Willow", marker.locator("hr").bounding_box(), flush=True)
    # Alice shares account data. Let Chatrix prove its Escape write first.
    wait_marker(newest)
    page.keyboard.press("Escape")
    expect(dogwood).to_be_in_viewport()
    expect(composer).to_contain_text("MidnightDraft")
    expect(jump).to_be_hidden()
    shot("dismissed")
    page.evaluate("path => location.hash = '/room/' + path", room + "/" + os.environ["HISTORY"])
    expect(page.locator(".mx_EventTile_line").filter(has_text="Seed150")).to_be_in_viewport()
    expect(page.locator(".mx_TimelineSeparator")).to_have_count(0)
    expect(marker).to_have_count(0)
    shot("partial")


def chatrix(app, server, until, open_element):
    def api(token, path, body, method="POST"):
        headers = {"Authorization":"Bearer " + token, "Content-Type":"application/json"}
        data = json.dumps(body).encode() if body is not None else None
        request = Request(server + "/_matrix/client/v3/" + path, data, headers, method=method)
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    app.press_button("Close")
    bot = "directory-fixture-token"
    session = app.session()["session"]
    token = session["access_token"]
    room = api(bot, "createRoom", {"name":"Midnight", "preset":"public_chat"})["room_id"]
    path = "rooms/" + quote(room, safe="") + "/"
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    def send(word, when, body=None):
        ts = int(when.timestamp()*1000)
        return api(bot, path + f"send/m.room.message/{word}?ts={ts}",
                   {"msgtype":"m.text", "body":body or word}, "PUT")["event_id"]

    # Leave room for Element to prefetch 50 events on either side of /context
    # without reaching a date boundary. Chatrix initially loads ten each way.
    for i in range(300):
        word = {105:"Crocus", 140:"Acacia"}.get(i, f"Seed{i}")
        event = send(word, datetime(2024, 1, 14, 6) + timedelta(minutes=i))
        if i == 150:
            history = event
    api(token, path + "join", {})
    events = {}
    for word, when in (("Prelude", datetime(2024, 1, 14, 12)), ("Alder", datetime(2024, 1, 15, 12)),
                       ("Birch", midnight - timedelta(minutes=1)),
                       ("Cedar", midnight), ("Maple", midnight + timedelta(minutes=1)),
                       ("Willow", midnight + timedelta(minutes=2))):
        events[word] = send(word, when, word + ("\n·"*25 if word == "Prelude" else ""))
    api(token, path + "read_markers", {"m.fully_read":events["Birch"], "m.read":events["Birch"]})
    print("Midnight", events, flush=True)
    last_capture = f"{APPEARANCES[-1]}-22-640"
    for stage in ("midnight", last_capture, "jump"):
        (OUTPUT / f"element-{stage}.png").unlink(missing_ok=True)
    app.all_rooms()
    def select():
        name = next((s for s in json.loads(app.accessible_controls()) if s.split(",")[0] == "Midnight"), None)
        return name and app.accessible_controls("--press-if-present", name).strip() == "pressed"
    until("Midnight in the room list", select)
    app.button_bounds("Room info: Midnight")
    app.see("Willow", left=440)
    app.xdo("mousemove", "--window", app.window, 1, 1)
    def bounds(role, name):
        return json.loads(app.accessible_controls(role, name).strip() or "null")
    today = until("Today separator", lambda: bounds("--splitter-bounds", "Today"))
    print("Today and Birch marker", today, bounds("--status-bounds", READ), flush=True)
    app.run("import", "-window", app.window, OUTPUT / "chatrix-midnight.png")
    peer = open_element("--timeline-dividers", CHATRIX_TEST_ROOM=room, BIRCH=events["Birch"],
                        CEDAR=events["Cedar"], WILLOW=events["Willow"], HISTORY=history)
    def captured(stage):
        def ready():
            assert peer.poll() is None, f"Element exited before {stage}"
            return (OUTPUT / f"element-{stage}.png").exists()
        until(f"Element at {stage}", ready)

    captured("midnight")
    api(token, path + "read_markers", {"m.fully_read":events["Cedar"]})
    until("marker after Cedar", lambda: (line := bounds("--status-bounds", READ)) and line[1] > today[1]+50)
    app.xdo("mousemove", "--window", app.window, today[0]+today[2]//2, today[1]+today[3]//2, "click", 1)
    assert "Today" not in json.loads(app.accessible_controls("--focused"))
    assert app.selected() == room
    for appearance in APPEARANCES:
        for size in (16, 22):
            app.xdo("windowsize", "--sync", app.window, 1120, 740)
            if appearance != APPEARANCES[0] or size != 16:
                app.open_settings()
                app.press_button("Appearance")
                if size == 16:
                    if appearance == "light-compact":
                        app.click("Light")
                    else:
                        app.press_button("Compact layout: " + ("off" if appearance.endswith("compact") else "on"))
                app.press_button("Text size: " + ("16" if size == 22 else "22") + " px")
                app.press_button("22" if size == 22 else "16 (default)")
                app.press_button("Back to chat")
            for width in (1120, 640):
                app.xdo("windowsize", "--sync", app.window, width, 740, "mousemove", "--window", app.window, 1, 1)
                app.see("Willow", left=160)
                labels = json.loads(app.accessible_controls("--text"))
                assert [s for s in labels if s in DATES+[READ]] == DATES+[READ], labels
                # Prelude fills the top of the viewport. Only Alder, Birch and Cedar start new groups.
                assert labels[labels.index(DATES[0]):].count(PROFILE) == 3, labels
                app.run("import", "-window", app.window, OUTPUT / f"chatrix-{appearance}-{size}-{width}.png")
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.open_settings()
    for label in ("Appearance", "Text size: 22 px", "16 (default)", "Back to chat"):
        app.press_button(label)
    app.type_message("MidnightDraft")
    # A gap longer than five minutes must break the group across the line.
    captured(last_capture)
    send("Spruce", midnight + timedelta(minutes=10))
    for i in range(65):
        send(f"Oak{i}", midnight + timedelta(minutes=11, seconds=i))
    newest = send("Dogwood", midnight + timedelta(minutes=13))
    app.see("Dogwood", left=440)
    def receipts():
        query = "select thread_id,event_id from receipts_linearized where room_id=? and user_id=? and receipt_type='m.read'"
        data = subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import json,sqlite3,sys; print(json.dumps(sqlite3.connect('/data/homeserver.db').execute(sys.argv[1],sys.argv[2:]).fetchall()))",
            query, room, session["user_id"]])
        return dict(json.loads(data))
    expected = {"main":newest, None:events["Birch"]}
    until("main Dogwood and unthreaded Birch receipts", lambda: receipts() == expected)
    api(token, path + "read_markers", {"m.fully_read":events["Willow"]})
    jump = "Jump to first unread message"
    print("Chatrix jump", app.button_bounds(jump), flush=True)
    app.run("import", "-window", app.window, OUTPUT / "chatrix-offscreen.png")
    captured("jump")
    app.xdo("key", "shift+Prior")
    app.button_bounds("Return to live")
    app.see("Willow", left=440)
    def grouped_spruce():
        line = bounds("--status-bounds", READ)
        return line and any(r["text"] == "Spruce" and 45 <= int(r["top"])-line[1] <= 60
                            for r in app.words(region=(440, 800)))
    until("Spruce below its own sender heading", grouped_spruce)
    labels = json.loads(app.accessible_controls("--text"))
    assert jump not in labels and labels.count(READ) == 1, labels
    assert labels[labels.index(READ):].count(PROFILE) == 1
    print("Chatrix Willow", bounds("--status-bounds", READ), flush=True)
    app.run("import", "-window", app.window, OUTPUT / "chatrix-jump.png")
    account = "user/" + quote(session["user_id"], safe="") + "/" + path + "account_data/m.fully_read"
    def fully_read():
        return api(token, account, None, "GET")["event_id"]
    app.xdo("type", "Intact")
    assert fully_read() == events["Willow"] and receipts() == expected
    app.xdo("key", "Escape")
    app.see("Dogwood", left=440)
    app.check_focused_text("MidnightDraftIntact")
    try:
        until("fully read through Dogwood", lambda: fully_read() == newest)
        until("dismissed", lambda: jump not in json.loads(app.accessible_controls()))
    except AssertionError:
        print("After Escape", fully_read(), receipts(), flush=True)
        app.run("import", "-window", app.window, OUTPUT / "chatrix-dismiss-failure.png")
        raise
    assert not bounds("--status-bounds", READ)
    app.run("import", "-window", app.window, OUTPUT / "chatrix-dismissed.png")
    print("PASS: Shift+Page Up found Willow and Escape restored Dogwood with the draft.", flush=True)
    compare(OUTPUT, "midnight", 1120)
    for appearance in APPEARANCES:
        for size in (16, 22):
            for width in (1120, 640):
                compare(OUTPUT, f"{appearance}-{size}-{width}", width)
    print("PASS: 16 paired divider captures with one sender group across the Cedar marker.", flush=True)
    app.xdo("key", "ctrl+a", "BackSpace")
    app.send("/goto https://matrix.to/#/" + quote(room, safe="") + "/" + quote(history, safe=""))
    app.button_bounds("Return to live")
    app.focus_button("Load earlier messages")
    app.xdo("key", "ctrl+Home")
    app.see("Acacia", left=440)
    assert not bounds("--splitter-bounds", "Sun, Jan 14, 2024")
    assert not bounds("--status-bounds", READ)
    app.run("import", "-window", app.window, OUTPUT / "chatrix-partial.png")
    app.press_button("Load earlier messages")
    app.focus_button("Return to live")
    app.xdo("key", "ctrl+Home")
    app.see("Crocus", left=440)
    app.press_button("Return to live")
    app.see("Dogwood", left=440)
    assert peer.wait(timeout=120) == 0
    for stage in ("offscreen", "jump", "dismissed", "partial"):
        pair(OUTPUT, stage)
    print("PASS: a partial January 14 history page had no leading date or stale read line.", flush=True)

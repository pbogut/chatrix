"""Exercise saved room searches in the two desktop pickers."""
import json
import os
import subprocess


def dm_bounds(width):
    return [width // 5 + 16, 244, width * 3 // 5 - 42, 36]


def check_popup(kind, bounds):
    expected = [823, 281, 149, 38.5] if kind == "menu" else [842, 287, 202, 38.5]
    assert all(abs(a-b) <= 1 for a, b in zip(bounds, expected)), (kind, bounds)


def element(page, readback):
    from playwright.sync_api import expect

    dialog = page.locator(".mx_SpotlightDialog")
    if readback:
        # Element takes a snapshot of recent rooms when Spotlight mounts.
        ready = """() => {
            const ids = window.mxSettingsStore.getValue("SpotlightSearch.recentSearches", null);
            return ids.map(id => window.mxMatrixClientPeg.get().getRoom(id)?.name || null);
        }"""
        try:
            page.wait_for_function(f"""() => {{
                const names = ({ready})();
                return names.length === 2 && names.every(Boolean);
            }}""", polling=100)
        except Exception:
            print("Element's synced recent searches:", page.evaluate(ready), flush=True)
            raise
        page.keyboard.press("Control+k")
        recent = dialog.locator(".mx_SpotlightDialog_recentSearches")
        options = recent.locator(".mx_SpotlightDialog_option")
        expect(options).to_have_count(2)
        expect(options.nth(0)).to_contain_text("Workshop DM")
        expect(options.nth(1)).to_contain_text("Outside space")
        visits = dialog.locator(".mx_SpotlightDialog_recentlyViewed [id^='mx_SpotlightDialog_button_recentlyViewed_']")
        expect(visits).to_have_count(2)
        expect(visits.nth(0)).to_contain_text("Outside space")
        expect(visits.nth(1)).to_contain_text("Workshop DM")
        expect(visits.nth(0)).to_have_attribute("aria-selected", "true")
        expect(page.locator("#mx_SpotlightDialog_keyboardPrompt kbd")).to_have_count(4)
        for key, i in [("ArrowLeft", 0), ("ArrowRight", 1), ("ArrowRight", 1), ("ArrowLeft", 0), ("ArrowRight", 1)]:
            page.keyboard.press(key)
            expect(visits.nth(i)).to_have_attribute("aria-selected", "true")
        page.keyboard.press("ArrowDown")
        expect(options.nth(0)).to_have_attribute("aria-selected", "true")
        page.keyboard.press("ArrowUp")
        expect(visits.nth(0)).to_have_attribute("aria-selected", "true")
        page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + "/element-viewed.png")
        recent.get_by_role("button", name="Clear").click()
        expect(recent).to_have_count(0)
        print("PASS: Element showed the DM first after Chatrix reopened it, then cleared both recent searches.", flush=True)
    else:
        page.keyboard.press("Control+k")
        dialog.get_by_role("textbox").fill("Lab")
        expect(dialog.get_by_text("Spaces you're in", exact=True)).to_be_visible()
        lab = dialog.locator(".mx_SpotlightDialog_option").filter(has_text="Lab")
        expect(lab).to_have_count(1)
        assert lab.bounding_box()["y"] == 244 and lab.bounding_box()["height"] == 36
        page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + "/element-picker-lab.png")
        dialog.get_by_role("textbox").fill("bob")
        dialog.locator("#mx_SpotlightDialog_button_startChat").click()
        dm = dialog.locator(".mx_SpotlightDialog_option").filter(has_text="Workshop DM")
        expect(dm).to_have_count(1)
        expect(dialog.locator('[id="mx_SpotlightDialog_button_result_@bob:chatrix.test"]')).to_have_count(0)
        for width in (640, 1120):
            page.set_viewport_size({"width":width, "height":740})
            expect(dm).to_be_visible()
            prompt = page.locator("#mx_SpotlightDialog_keyboardPrompt")
            expect(prompt.locator("kbd")).to_have_count(2)
            assert prompt.bounding_box()["y"] == 88
            expect(dm.locator(".mx_SpotlightDialog_enterPrompt")).to_be_visible()
            for kind, offset in (("menu", 44), ("notifications", 24)):
                button = dm.locator(".mx_SpotlightDialog_option--" + kind).bounding_box()
                x, y, w, _ = dm_bounds(width)
                assert [button[k] for k in ("x", "y", "width", "height")] == [x+w-offset, y+8, 20, 20], button
            page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/element-picker-people-{width}.png")
            box = dm.bounding_box()
            assert [box[k] for k in ("x", "y", "width", "height")] == dm_bounds(width), box
            print(f"Element {width} picker: {dialog.bounding_box()}, DM: {box}", flush=True)
        for kind, labels in (("menu", ["Favourite", "Low Priority", "Settings", "Leave"]),
                             ("notifications", ["Match default setting", "All messages", "Mentions and keywords", "Mute room"])):
            dm.locator(".mx_SpotlightDialog_option--" + kind).click()
            items = page.locator(".mx_IconizedContextMenu_item")
            expect(items.last).to_be_visible()
            assert items.all_text_contents()[-4:] == labels, items.all_text_contents()
            box = items.first.bounding_box()
            check_popup(kind, [box[k] for k in ("x", "y", "width", "height")])
            print(f"Element picker {kind}: {box}", flush=True)
            page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/element-picker-{kind}.png")
            page.keyboard.press("Escape")
            expect(items).to_have_count(0)
        dialog.locator("#mx_SpotlightDialog_button_startGroupChat").click()
        group_input = page.locator(".mx_InviteDialog_addressBar input")
        expect(group_input).to_have_value("bob")
        page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + "/element-group-recipients.png")
        page.keyboard.press("Escape")
        expect(group_input).to_be_hidden()
        expect(dialog).to_be_hidden()
        page.keyboard.press("Control+k")
        dialog.get_by_role("textbox").fill("bob")
        dialog.locator("#mx_SpotlightDialog_button_startChat").click()
        dm.click()
        expect(page.locator(".mx_RoomHeader")).to_contain_text("Workshop DM")
        page.keyboard.press("Control+k")
        dialog.get_by_role("textbox").fill("Outside space")
        dialog.locator(".mx_SpotlightDialog_option").filter(has_text="Outside space").first.click()
        expect(page.locator(".mx_RoomHeader")).to_contain_text("Outside space")
        page.keyboard.press("Control+k")
        dialog.get_by_role("textbox").fill("Newest")
        messages = dialog.locator("#mx_SpotlightDialog_button_searchMessages")
        expect(messages).to_contain_text("Messages")
        messages.click()
        expect(page.locator(".mx_RoomSearchAuxPanel")).to_contain_text("Newest")
        expect(page.locator(".mx_RoomView_searchResultsPanel")).to_contain_text("Newest")
        page.screenshot(path=os.environ["CHATRIX_TEST_ARTIFACTS"] + "/element-picker-messages.png")
        print("PASS: Element's Messages option carried Newest from Spotlight into Outside space.", flush=True)


def chatrix(alice, until, open_element):
    from session_record_journey import account_data
    server, session = os.environ["CHATRIX_TEST_SERVER"], alice.session()["session"]
    event = "im.vector.setting.breadcrumbs"
    def history():
        return account_data(server, session, event)

    def open_picker():
        # A draft can already be visible behind the closing picker.
        until("previous picker dismissed", lambda: "Close room switcher" not in json.loads(alice.accessible_controls()))
        alice.xdo("key", "ctrl+k")
        until("open room picker", lambda: "Close room switcher" in json.loads(alice.accessible_controls()))

    def recent_y(name):
        bounds = alice.accessible_controls("--bounds", "Open recent result " + name).strip()
        return json.loads(bounds)[1] if bounds else None

    def outside_first():
        dm, outside = recent_y("Workshop DM"), recent_y("Outside space")
        return outside is not None and dm is not None and outside < dm

    alice.type_message("RecentDraft", left=440)
    workshop = alice.selected()
    open_picker()
    def viewed():
        return [s for s in json.loads(alice.accessible_controls()) if s.startswith("Recently viewed: ")]
    def prompt(width, keys):
        bounds = alice.accessible_controls("--status-bounds", f"Use {keys} to scroll").strip()
        if not bounds:
            return False
        x, y, w, h = json.loads(bounds)
        return abs(x + w/2 - width/2) <= 1 and (y, h) == (88, 35)
    until("recently viewed rooms from the legacy list, excluding open workshop", lambda: viewed() == ["Recently viewed: Workshop DM"])
    until("horizontal and vertical keys above the picker", lambda: prompt(1120, "↓ ↑ ← →"))
    alice.press_button("People")
    alice.button_bounds("Copy invite link")
    alice.xdo("key", "BackSpace")
    alice.button_bounds("Recently viewed: Workshop DM")
    alice.press_button("Public rooms")
    alice.press_button("Directory: chatrix.test")
    alice.button_bounds("Matrix (chatrix.test)")
    alice.xdo("key", "BackSpace")
    alice.button_bounds("Recently viewed: Workshop DM")
    alice.xdo("type", "bb")
    alice.xdo("key", "Left")
    alice.xdo("type", "o")
    alice.button_bounds("Open Workshop DM")
    alice.xdo("key", "ctrl+a")
    alice.xdo("type", "bob")
    alice.button_bounds("Open Workshop DM")
    alice.xdo("key", "Down", "Down", "Down", "Return")
    alice.button_bounds("Search user directory")
    assert "Open Workshop DM" in json.loads(alice.accessible_controls())
    assert "Message @bob:chatrix.test" not in json.loads(alice.accessible_controls())
    for width in (640, 1120):
        alice.xdo("windowsize", "--sync", alice.window, width, 740)
        until("picker at new size", lambda: alice.button_bounds("Open Workshop DM") == dm_bounds(width))
        until("only vertical keys while filtering", lambda: prompt(width, "↓ ↑"))
        x, y, w, h = dm_bounds(width)
        until("mention badge in the DM result", lambda: alice.color_area((213, 25, 40), f"{w}x{h}+{x}+{y}") > 110)
        until("Enter hint on the selected row", lambda: alice.color_area((38, 40, 45), f"18x19+{x+w-66}+{y+9}") > 250)
        for action, offset in (("More Options", 44), ("Notification options", 24)):
            assert alice.button_bounds(action + ": Workshop DM") == [x+w-offset, y+8, 20, 20]
        print(f"Chatrix {width} DM: {alice.button_bounds('Open Workshop DM')}", flush=True)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-picker-people-{width}.png")
    for kind, action, label in (("menu", "More Options", "Mark Workshop DM as read"),
                                ("notifications", "Notification options", "Match default setting")):
        x, y, w, h = alice.button_bounds(action + ": Workshop DM")
        alice.xdo("mousemove", "--window", alice.window, x+w//2, y+h//2, "click", 1)
        bounds = alice.button_bounds(label)
        check_popup(kind, bounds)
        print(f"Chatrix picker {kind}: {bounds}", flush=True)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/chatrix-picker-{kind}.png")
        alice.xdo("key", "Escape")
        until("returned to the People filter", lambda: label not in json.loads(alice.accessible_controls()))
    alice.press_button("Copy invite link")
    alice.button_bounds("Link copied")
    assert alice.run("xclip", "-selection", "clipboard", "-o").stdout == "https://matrix.to/#/" + session["user_id"]
    alice.xdo("key", "Escape")
    alice.button_bounds("Messages")
    assert "Open Workshop DM" in json.loads(alice.accessible_controls())
    alice.xdo("key", "Escape")
    assert open_element("--recent-searches").wait(timeout=100) == 0
    print("PASS: Ctrl+K > People found Bob's existing DM once in both pickers. Chatrix showed its mention badge and copied Alice's invite link. Escape returned to the same query.", flush=True)
    open_picker()
    until("recent searches in Element's order", outside_first)
    alice.xdo("key", "Escape", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("RecentDraft", left=440)
    open_picker()
    until("restored recent search order", outside_first)
    assert viewed() == ["Recently viewed: Outside space", "Recently viewed: Workshop DM"]
    def selected_visit(name):
        x, y, w, h = alice.button_bounds("Recently viewed: " + name)
        return alice.color_area((38, 40, 45), f"{w}x{h}+{x}+{y}") > 1200
    for key, name in [(None, "Outside space"), ("Left", "Outside space"), ("Right", "Workshop DM"),
                      ("Right", "Workshop DM"), ("Left", "Outside space"), ("Right", "Workshop DM")]:
        if key:
            alice.xdo("key", key)
        until("highlighted visit " + name, lambda: selected_visit(name))
    alice.xdo("key", "Down", "Up")
    until("Up returns to first visit", lambda: selected_visit("Outside space"))
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-viewed.png")
    first_y = recent_y("Outside space")
    alice.xdo("mousemove", "--window", alice.window, 560, 440, "click", "--repeat", 4, 5)
    until("recent result scrolled away", lambda: recent_y("Outside space") != first_y)
    alice.xdo("key", "Down")
    until("Down reveals the first result", lambda: recent_y("Outside space") == first_y)
    data = history()
    account_data(server, session, event, {**data, "other":{"keep":True}})
    alice.xdo("key", "Down", "Return")
    alice.see("DM", left=440)
    dm = alice.selected()
    until("viewed DM at front", lambda: history()["recent_rooms"][0] == dm)
    open_picker()
    alice.xdo("key", "Return")
    alice.see("Newest", left=440)
    outside = alice.selected()
    assert outside != dm
    until("outside visit moved ahead of DM", lambda: history()["recent_rooms"][:2] == [outside, dm])
    assert history()["other"] == {"keep":True}
    alice.type_room_draft("SearchDraft")
    open_picker()
    alice.xdo("type", "  Newest  ")
    alice.button_bounds("Messages")
    alice.xdo("key", "Return")
    def match(text):
        return any(s.startswith("Show message from ") and s.endswith(": " + text)
                   for s in json.loads(alice.accessible_controls()))
    until("picker query in room search", lambda: match("Newest"))
    assert "Send message" not in json.loads(alice.accessible_controls())
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-picker-messages.png")
    alice.press_button("Search all rooms")
    alice.button_bounds("On this device")
    open_picker()
    alice.xdo("type", "Archive entry 6")
    alice.press_button("Messages")
    until("picker returned to this room", lambda: match("Archive entry 63"))
    alice.xdo("key", "F6")
    until("F6 moved to the rail", lambda: "Home" in json.loads(alice.accessible_controls("--focused")))
    alice.xdo("key", "shift+F6")
    alice.xdo("type", "2")
    until("query field has focus", lambda: match("Archive entry 62") and not match("Archive entry 63"))
    alice.xdo("key", "Escape")
    alice.button_bounds("Choose room emoji")
    alice.xdo("type", "Kept")
    alice.see("SearchDraftKept", left=440)
    assert alice.selected() == outside and history()["recent_rooms"][:2] == [outside, dm]
    assert account_data(server, session, "im.vector.web.settings")["SpotlightSearch.recentSearches"] == [dm, outside]
    print("PASS: Enter and Messages moved picker text into room search, including over an all-room search. Escape restored typing to the draft and kept the visit order.", flush=True)
    assert open_element("--recent-search-readback").wait(timeout=100) == 0
    open_picker()
    until("Element cleared the history in Chatrix", lambda: "Clear recent searches" not in json.loads(alice.accessible_controls()))
    # Opening the workshop in Element can move it ahead of the DM.
    order = [room for room in history()["recent_rooms"] if room != outside]
    assert set(order) == {workshop, dm}, order
    # A visit during an outage still opens a cached room. Quit before reconnect
    # to check the next run publishes it without changing search history.
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    subprocess.run(["docker", "pause", container], check=True)
    try:
        alice.xdo("type", "charlie")
        alice.xdo("key", "Up", "Return")
        alice.button_bounds("Message @charlie:chatrix.test")
        assert alice.selected() == outside
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/cached-picker-people.png")
        alice.press_button("Search user directory")
        alice.see("Searching")
        alice.xdo("key", "Escape", "Escape")
        open_picker()
        for i, room in enumerate(order):
            name = "Encrypted workshop" if room == workshop else "Workshop DM"
            assert alice.button_bounds("Recently viewed: " + name)[0] == 240 + i * 74
        if order[0] != workshop:
            alice.xdo("key", "Right")
        until("workshop selected offline", lambda: selected_visit("Encrypted workshop"))
        alice.xdo("key", "Return")
        alice.see("RecentDraft", left=440)
        print("PASS: offline People found Charlie from another room. A pending directory request did not block returning to the workshop draft.", flush=True)
        assert alice.selected() == workshop
        open_picker()
        alice.press_button("Recently viewed: Workshop DM")
        alice.see("DM", left=440)
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
    finally:
        subprocess.run(["docker", "unpause", container], check=True)
    alice.start()
    until("queued visits replayed after restart", lambda: history()["recent_rooms"][:3] == [dm, workshop, outside])
    open_picker()
    alice.press_button("Recently viewed: Encrypted workshop")
    alice.see("RecentDraft", left=440)
    open_picker()
    assert "Clear recent searches" not in json.loads(alice.accessible_controls())
    alice.xdo("type", "Encrypted workshop")
    alice.xdo("key", "Return")
    alice.see("RecentDraft", left=440)
    open_picker()
    alice.press_button("Clear recent searches")
    until("Chatrix cleared only its search results", lambda: recent_y("Encrypted workshop") is None
          and "Clear recent searches" not in json.loads(alice.accessible_controls()) and viewed())
    alice.xdo("type", "Encrypted workshop")
    alice.button_bounds("Open Encrypted workshop")
    alice.xdo("key", "Escape")
    alice.see("RecentDraft", left=440)
    print("PASS: Chatrix restored Element's search order after restart. Clearing recent results kept the room and its draft.", flush=True)
    print("PASS: Element showed Chatrix's visits in a different order from searches. Offline visits survived restart.", flush=True)

    alice.enable_device_tools()
    key = "SpotlightSearch.recentSearches"
    settings = "im.vector.web.settings"
    session = alice.session()["session"]
    before = account_data(server, session, settings)
    assert before[key] == []
    account_data(server, session, settings, {**before, "other":{"keep":True}})
    rooms = [outside, dm]
    alice.edit_setting(key, "Account", rooms, json.dumps(rooms, separators=(",", ":")), ("Account",),
                       invalid=[dm, dm], error_word="distinct")
    open_picker()
    until("explorer reordered searches", outside_first)
    alice.xdo("key", "Escape", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("RecentDraft", left=440)
    open_picker()
    until("saved searches after restart", outside_first)
    alice.xdo("key", "Escape")
    alice.edit_setting(key, "Account", None, "[]", ("Account",), invalid=["Workshop DM"], error_word="array")
    after = account_data(server, alice.session()["session"], settings)
    assert key not in after and after["other"] == {"keep":True}
    open_picker()
    assert "Clear recent searches" not in json.loads(alice.accessible_controls())
    assert "Recently viewed: Workshop DM" in viewed()
    print("PASS: explorer edits rejected duplicates and names. The saved search order survived restart. Reset removed only the search key and kept visits and nested settings.", flush=True)
    alice.xdo("key", "Escape")
    session = alice.session()["session"]
    key = "breadcrumb_rooms"
    legacy = "im.vector.riot.breadcrumb_rooms"
    account_data(server, session, legacy, {"rooms":[dm, workshop]})
    alice.edit_setting(key, "Account", [outside], json.dumps([outside]), ("Account",),
                       invalid=[outside, outside], error_word="distinct")
    open_picker()
    until("only the chosen visit appears", lambda: viewed() == ["Recently viewed: Outside space"])
    alice.xdo("key", "Escape")
    alice.edit_setting(key, "Account", [], "[]", ("Account",))
    assert history()["recent_rooms"] == []
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("RecentDraft", left=440)
    session = alice.session()["session"]
    open_picker()
    assert "Recently viewed: Workshop DM" not in viewed()
    alice.xdo("key", "Escape")
    alice.edit_setting(key, "Account", None, json.dumps([dm, workshop], separators=(",", ":")), ("Account",))
    assert "recent_rooms" not in history() and history()["other"] == {"keep":True}
    open_picker()
    until("legacy history restored", lambda: viewed() == ["Recently viewed: Workshop DM"])
    assert "Clear recent searches" not in json.loads(alice.accessible_controls())
    print("PASS: the explorer replaced only visits, then cleared the list through restart. Reset restored the legacy DM and preserved unrelated account data without recreating searches.", flush=True)

    selection = alice.data / alice.session()["store"] / "selection.json"
    def selected_space():
        return json.loads(selection.read_text())["space"]
    before = history()
    alice.xdo("type", "Lab")
    _, y, _, h = alice.button_bounds("Open space Lab")
    assert (y, h) == (244, 36)
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-picker-lab.png")
    alice.xdo("key", "Return")
    alice.button_bounds("Open space menu")
    lab = selected_space()
    assert lab.startswith("!") and alice.selected() == workshop
    until("recent space in account data", lambda:
          account_data(server, session, settings).get("SpotlightSearch.recentSearches") == [lab])
    open_picker()
    alice.xdo("type", "Home")
    alice.button_bounds("Open space Home")
    assert "Space options: Home" not in json.loads(alice.accessible_controls())
    alice.press_button("Open space Home")
    until("Home room list", lambda: selected_space() == "home-space")
    alice.see("RecentDraft", left=440)
    alice.xdo("key", "alt+F4")
    assert alice.app.wait(timeout=15) == 0
    alice.start()
    alice.see("RecentDraft", left=440)
    alice.xdo("windowsize", "--sync", alice.window, 640, 740)
    open_picker()
    alice.button_bounds("Open recent result Lab")
    alice.xdo("key", "Down")
    alice.press_button("Space options: Lab")
    alice.button_bounds("Space settings")
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-recent-space-640.png")
    alice.xdo("key", "Escape")
    until("closed recent space menu", lambda: "Space settings" not in json.loads(alice.accessible_controls()))
    alice.press_button("Open recent result Lab")
    alice.button_bounds("Open space menu")
    assert selected_space() == lab and alice.selected() == workshop and history() == before
    alice.press_button("Encrypted workshop")
    alice.see("RecentDraft", left=82)
    print("PASS: Ctrl+K found Lab in both clients. Chatrix selected Lab, Home and the recent Lab after restart at 640 px while keeping the open chat, draft and visits.", flush=True)

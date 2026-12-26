"""Verify per-device client information follows the account's recording choice."""
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

RECORD = "Record the client name, version, and URL to recognise sessions more easily in session manager"
ANALYTICS = "Send analytics data"


def account_data(server, session, event, content=None, *, room=None):
    path = "/_matrix/client/v3/user/" + quote(session["user_id"], safe="")
    if room:
        path += "/rooms/" + quote(room, safe="")
    path += "/account_data/" + quote(event, safe="")
    request = Request(server + path, headers={"Authorization":"Bearer " + session["access_token"],
                      "Content-Type":"application/json"}, method="GET" if content is None else "PUT",
                      data=None if content is None else json.dumps(content).encode())
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        if content is None and error.code == 404:
            return {}
        raise


def element_recommendation(dialog):
    card = dialog.locator(".mx_DeviceSecurityCard").filter(has_text="View all (2)")
    return card.evaluate("""el => {
        const box = el.getBoundingClientRect();
        const button = el.querySelector(".mx_DeviceSecurityCard_actions").getBoundingClientRect();
        const icon = el.querySelector(".mx_DeviceSecurityCard_icon").getBoundingClientRect();
        const current = el.closest(".mx_SettingsSubsection").nextElementSibling.getBoundingClientRect();
        return [box.width, box.height, icon.width, icon.height, button.left - box.left,
                box.bottom - button.bottom, current.top - box.bottom];
    }""")


def check_link_device(alice, reference):
    description = "Use a QR code to sign in to another device and set up secure messaging."
    unsupported = "Not supported by your account provider"
    x, y, w, h = json.loads(alice.accessible_controls("--heading-bounds", "Link new device"))
    dx, dy, _, dh = json.loads(alice.accessible_controls("--status-bounds", description))
    bx, by, bw, bh = alice.button_bounds("Show QR code")
    nx, ny, _, nh = json.loads(alice.accessible_controls("--status-bounds", unsupported))
    actual = [w, h, dy - y - h, dh, by - dy - dh, bw, bh, ny - by - bh, nh]
    assert alice.accessible_controls("--can-press", "Show QR code").strip() == "false"
    assert x == dx == bx == nx and 0 < y < ny + nh < 740
    assert all(abs(a - b) <= 1 for a, b in zip(actual, reference)), (actual, reference)
    print("PASS: Element and Chatrix Link new device heading, explanation, disabled button and notice:", actual, flush=True)


def check_recommendation(alice, reference, current_top):
    x, y, w, h = json.loads(alice.accessible_controls("--group-bounds", "Unverified sessions"))
    bx, by, bw, bh = alice.button_bounds("View all unverified sessions (2)")
    # Measure the solid icon background through its centre in both directions.
    block = subprocess.check_output(["import", "-window", alice.window, "-crop",
            f"60x60+{x + 7}+{y + 7}", "-depth", "8", "rgb:-"], env=alice.env)
    def pixel(i, j):
        offset = (j * 60 + i) * 3
        return block[offset:offset + 3]
    background = pixel(0, 0)
    horizontal = [i for i in range(60) if pixel(i, 30) != background]
    vertical = [i for i in range(60) if pixel(30, i) != background]
    assert horizontal[0] == vertical[0] == 10
    iw, ih = horizontal[-1] - 9, vertical[-1] - 9
    actual = [w, h, iw, ih, bx - x, y + h - by - bh, current_top - y - h]
    assert bx + bw < x + w
    assert all(abs(a - b) <= 1 for a, b in zip(actual, reference)), (actual, reference)
    print("PASS: Element and Chatrix recommendation size, icon, action inset and spacing:", actual, flush=True)


def element(page, server, session):
    from playwright.sync_api import expect

    chatrix_id = os.environ["CHATRIX_RECORD_DEVICE"]
    record = "io.element.matrix_client_information." + chatrix_id
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    privacy = dialog.get_by_text("Security & Privacy", exact=True).first
    privacy.click()
    label = re.compile("Record the client name")
    toggle = dialog.get_by_role("switch", name=label)
    expect(toggle).not_to_be_checked()
    dialog.get_by_text(label).click()
    expect(toggle).to_be_checked()
    for _ in range(100):
        if account_data(server, session, record).get("name") == "Chatrix":
            break
        time.sleep(.2)
    sessions = dialog.get_by_text("Sessions", exact=True).first
    sessions.click()
    qr = dialog.locator(".mx_LoginWithQRSection")
    expect(qr.get_by_role("button", name="Show QR code")).to_be_disabled()
    expect(qr.locator("p").last).to_have_text("Not supported by your account provider")
    base = os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], "element-session-tile")
    qr.scroll_into_view_if_needed()
    page.screenshot(path=base + "-qr.png")
    link = qr.evaluate("""el => {
        const section = el.closest(".mx_SettingsSubsection");
        const heading = section.querySelector(".mx_SettingsSubsectionHeading").getBoundingClientRect();
        const description = el.querySelector("p").getBoundingClientRect();
        const button = el.querySelector(".mx_AccessibleButton").getBoundingClientRect();
        const note = el.lastElementChild.getBoundingClientRect();
        return [heading.width, heading.height, description.top - heading.bottom, description.height,
                button.top - description.bottom, button.width, button.height, note.top - button.bottom, note.height];
    }""")
    print("Element Link new device:", link, flush=True)
    device = dialog.locator(".mx_FilteredDeviceList_list > li").filter(has_text=chatrix_id)
    device.scroll_into_view_if_needed()
    geometry = device.evaluate("""row => {
        const box = selector => row.querySelector(selector).getBoundingClientRect();
        const tile = row.getBoundingClientRect(), name = box("h3");
        const toggle = box(".mx_DeviceExpandDetailsButton");
        const header = row.closest(".mx_FilteredDeviceList").querySelector(".mx_FilteredDeviceListHeader").getBoundingClientRect();
        const first = row.parentElement.firstElementChild.getBoundingClientRect();
        return {width:tile.width, height:tile.height, inset:name.left - tile.left,
                header:[header.width, header.height, first.x - header.x, first.top - header.bottom],
                title:name.height, toggle:[toggle.width, toggle.height]};
    }""")
    geometry["link"] = link
    geometry["recommendation"] = element_recommendation(dialog)
    page.screenshot(path=base + ".png")
    current = dialog.locator(".mx_DeviceSecurityCard").filter(has_text="Verify your current session")
    geometry["trust"] = current.evaluate("""el => {
        const card = el.getBoundingClientRect();
        const action = el.querySelector(".mx_DeviceSecurityCard_actions [role=button], .mx_DeviceSecurityCard_actions button").getBoundingClientRect();
        return [card.width, card.height, action.x-card.x, action.width, action.height, card.bottom-action.bottom];
    }""")
    trigger = dialog.locator(".mx_FilteredDeviceListHeader .mx_Dropdown_input")
    expect(trigger).to_contain_text("Show: All")
    trigger.click()
    dropdown = trigger.locator(".mx_Dropdown_menu")
    expect(dropdown).to_be_visible()
    geometry["filter"] = dropdown.evaluate("""menu => {
        const button = menu.closest(".mx_Dropdown_input").getBoundingClientRect();
        const first = menu.querySelector(".mx_FilterDropdown_option").getBoundingClientRect();
        return {height:button.height, offset:[button.right - first.right, first.top - button.bottom],
                rows:[...menu.querySelectorAll(".mx_FilterDropdown_option")].map(el => {
            const box = el.getBoundingClientRect();
            return [box.width, box.height];
        })};
    }""")
    assert len(geometry["filter"]["rows"]) == 4, geometry
    page.screenshot(path=base + "-filter.png")
    page.keyboard.press("Escape")
    expect(dropdown).not_to_be_visible()
    geometry["sections"] = {}
    geometry["actions"] = {}
    for section in ("Current session", "Other sessions"):
        row = dialog.locator(".mx_SettingsSubsectionHeading").filter(has_text=section)
        options = row.get_by_role("button", name="Options")
        options.scroll_into_view_if_needed()
        geometry["sections"][section] = row.evaluate("""row => {
            const box = row.getBoundingClientRect();
            const button = row.querySelector(".mx_KebabContextMenu_icon").getBoundingClientRect();
            const content = row.parentElement.querySelector(".mx_SettingsSubsection_content").getBoundingClientRect();
            return [box.width, box.height, button.width, button.height, box.right-button.right, content.top-box.bottom];
        }""")
        options.click()
        items = page.locator(".mx_IconizedContextMenu_item:visible")
        expect(items).to_have_text(["Remove this device", "Remove all other sessions (2)"] if section == "Current session"
                                   else ["Remove 2 sessions"])
        geometry["actions"][section] = items.evaluate_all("""items => items.map(item => {
            const box = item.getBoundingClientRect();
            return [item.innerText.trim(), box.width, box.height];
        })""")
        page.screenshot(path=base + "-" + section.split()[0].lower() + "-options.png")
        page.keyboard.press("Escape")
        expect(items).to_have_count(0)
    device.get_by_role("button", name=re.compile("details", re.I)).click()
    app = device.get_by_role("table").filter(has_text="Application")
    expect(app).to_contain_text("Chatrix")
    expect(app).to_contain_text(account_data(server, session, record)["version"])
    expect(app).not_to_contain_text("URL")
    device.get_by_role("button", name="Rename", exact=True).click()
    editor = device.get_by_role("textbox")
    expect(editor).to_be_focused()
    editor.fill("Linden")
    device.get_by_role("button", name="Save", exact=True).click()
    expect(device.locator(".mx_DeviceDetailHeading")).to_contain_text("Linden")
    notifications = device.get_by_role("switch")
    expect(notifications).to_be_checked()
    geometry["details"] = device.evaluate("""row => {
        const box = selector => row.querySelector(selector).getBoundingClientRect();
        const card = box(".mx_DeviceDetails"), metadata = box(".mx_DeviceDetails_metadataTable");
        const toggle = box(".mx_ToggleSwitch");
        return {inset:card.x - row.getBoundingClientRect().x, padding:metadata.x - card.x,
                width:metadata.width, toggle:[toggle.width, toggle.height]};
    }""")
    def thumb():
        return notifications.evaluate("""async el => {
            const ball = el.querySelector(".mx_ToggleSwitch_ball");
            await Promise.all(ball.getAnimations().map(a => a.finished));
            const rect = ball.getBoundingClientRect();
            return [rect.x - el.getBoundingClientRect().x, rect.width];
        }""")
    geometry["details"]["on"] = thumb()
    notifications.click()
    expect(notifications).not_to_be_checked()
    geometry["details"]["off"] = thumb()
    with open(base + ".json", "w") as out:
        json.dump(geometry, out)
    dialog.get_by_role("button", name=re.compile("show details", re.I)).first.click()
    own = dialog.locator(".mx_CurrentDeviceSection_deviceDetails").get_by_role("switch")
    expect(own).to_be_checked()
    notifications.scroll_into_view_if_needed()
    page.screenshot(path=os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], f"element-session-{chatrix_id}.png"))
    expect(notifications).to_be_checked(timeout=90000)
    expect(own).to_be_checked()
    privacy.click()
    sessions.click()
    expect(device).to_contain_text("Willow")
    print("PASS: Element saw the same session renamed Willow and its notifications restored by Chatrix.", flush=True)
    privacy.click()
    expect(toggle).not_to_be_checked(timeout=90000)
    print("PASS: Element read Chatrix's application name and version and received the opt-out.", flush=True)


def chatrix(alice, until, open_element, server):
    session = alice.session()["session"]
    record = "io.element.matrix_client_information." + session["device_id"]
    setting = "im.vector.web.settings"
    def privacy():
        alice.open_settings()
        alice.press_button("Security & Privacy")
    def restart():
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("RecordDraft", left=440)
    alice.type_message("RecordDraft", left=440)
    privacy()
    assert RECORD not in json.loads(alice.accessible_controls("--switches"))
    assert not account_data(server, session, record)
    alice.press_button("Back to chat")
    key = "deviceClientInformationOptIn"
    alice.enable_device_tools()
    alice.press_button("Quick settings")
    alice.press_button("Developer tools")
    alice.press_button("Settings explorer")
    alice.press_button(key)
    alice.button_bounds("Back to settings list")
    assert not any(b.startswith("Edit ") for b in json.loads(alice.accessible_controls()))
    alice.see("requires")
    alice.press_button("Close")
    account_data(server, session, record, {"other":"keep"})
    (alice.config / "config.json").write_text(json.dumps({"posthog":{"project_api_key":"fixture", "api_host":server}}))
    restart()
    privacy()
    peer = open_element("--session-records", CHATRIX_RECORD_DEVICE=session["device_id"])
    alice.switch_bounds(RECORD, False)
    alice.switch_bounds(RECORD, True, timeout=90)
    until("this session published limited application details", lambda:
          (r := account_data(server, session, record)).get("name") == "Chatrix" and set(r) == {"name","version","other"})
    alice.press_button("Back to chat")
    # Element must have opened the session card before its information disappears.
    screenshot = os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], f"element-session-{session['device_id']}.png")
    def inspected():
        assert peer.poll() is None, "Element exited before reading the session"
        return os.path.isfile(screenshot)
    until("Element inspected application details", inspected, timeout=90)
    restart()
    alice.open_settings()
    alice.press_button("Sessions")
    alice.button_bounds("Device details for Linden")
    with open(os.path.join(os.environ["CHATRIX_TEST_ARTIFACTS"], "element-session-tile.json")) as f:
        reference = json.load(f)
    labels = json.loads(alice.accessible_controls("--status"))
    title = next(s for s in labels if s.startswith("Session: Element reference · "))
    name, peer_id = title[len("Session: "):].rsplit(" · ", 1)
    summary = next(s for s in labels if s.startswith("Unverified · ") and s.endswith(" · " + peer_id))
    x, y, w, h = alice.checkbox_bounds("Select session " + name)
    dx, dy, dw, dh = alice.button_bounds("Device details for " + name)
    tx, ty, tw, th = json.loads(alice.accessible_controls("--status-bounds", title))
    sx, sy, sw, sh = json.loads(alice.accessible_controls("--status-bounds", summary))
    actual = dict(width=dx + dw - x, height=sy + sh - ty, inset=tx - x, title=th, toggle=[dw, dh])
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-session-tile.png")
    check_link_device(alice, reference["link"])
    # AT-SPI rounds edges to screen pixels. Element's metadata line is 19.5 px.
    assert abs(actual["height"] - reference["height"]) <= 1, (actual, reference)
    assert sx == tx and all(actual[k] == reference[k] for k in ("width", "inset", "title", "toggle")), (actual, reference)
    print("PASS: Element and Chatrix session tiles:", actual, flush=True)
    hx, hy, hw, hh = json.loads(alice.accessible_controls("--toolbar-bounds", "Other sessions"))
    ax, ay, aw, ah = alice.checkbox_bounds("Select all shown")
    assert ax == x and ay * 2 + ah == hy * 2 + hh, (ax, ay, ah, hx, hy, hh)
    assert [hw, hh, x - hx, ty - hy - hh] == reference["header"], (hx, hy, hw, hh, x, ty, reference)
    print("PASS: Element and Chatrix other-session toolbar width, height, inset and gap:", reference["header"], flush=True)
    cx, cy, cw, ch = json.loads(alice.accessible_controls("--group-bounds", "Unverified session: Linden"))
    vx, vy, vw, vh = alice.button_bounds("Verify session")
    trust = [cw, ch, vx - cx, vw, vh, cy + ch - vy - vh]
    assert cx == hx and all(abs(a - b) <= 1 for a, b in zip(trust, reference["trust"])), (trust, reference)
    print("PASS: Element and Chatrix current-session trust card size, action inset, size and bottom gap:", trust, flush=True)
    current_y = json.loads(alice.accessible_controls("--status-bounds", "Current session · Unverified"))[1]
    from identity_journey import scroll_settings
    for section, bottom in [("Current session", current_y), ("Other sessions", hy)]:
        rx, ry, rw, rh = json.loads(alice.accessible_controls("--heading-bounds", section))
        if section == "Current session":
            check_recommendation(alice, reference["recommendation"], ry)
        ox, oy, ow, oh = alice.button_bounds("Options: " + section)
        bounds = [hw, rh, ow, oh, hx + hw - ox - ow, bottom - ry - rh]
        assert rx == hx and rx + rw + 8 == ox and ry == oy, (section, rx, ry, rw, ox, oy)
        assert all(abs(a - b) <= 1 for a, b in zip(bounds, reference["sections"][section])), (section, bounds, reference)
        print("PASS: Element and Chatrix section heading, Options and content spacing:", section, bounds, flush=True)
        if oy + oh > 740:
            scroll_settings(alice, True)
            ox, oy, ow, oh = alice.button_bounds("Options: " + section)
        assert 0 < oy < oy + oh < 740, (section, oy, oh)
        alice.press_button("Options: " + section)
        for label, width, height in reference["actions"][section]:
            x1, y1, w1, h1 = alice.button_bounds(label)
            assert abs(w1 - width) <= 1 and abs(h1 - height) <= 1, (label, w1, h1, width, height)
            assert x1 + w1 == ox + ow - 1 and 0 <= y1 < y1 + h1 <= 740
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"]
                  + "/chatrix-" + section.split()[0].lower() + "-options.png")
        alice.xdo("key", "Escape")
        until("dismissed " + section + " menu", lambda: label not in json.loads(alice.accessible_controls()))
        print("PASS: Element and Chatrix Options menu actions:", reference["actions"][section], flush=True)
    scroll_settings(alice, True)
    hx, hy, hw, hh = json.loads(alice.accessible_controls("--toolbar-bounds", "Other sessions"))
    fx, fy, fw, fh = alice.button_bounds("Show: All")
    alice.xdo("mousemove", "--window", alice.window, fx + fw // 2, fy + fh // 2, "click", 1)
    choices = [alice.button_bounds(label) for label in ("All", "Verified", "Unverified", "Inactive")]
    alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/chatrix-session-tile-filter.png")
    first_x, first_y, first_w, _ = choices[0]
    measured = {"height":fh, "offset":[fx + fw - first_x - first_w, first_y - fy - fh],
                "rows":[bounds[2:] for bounds in choices]}
    assert measured == reference["filter"], (measured, reference)
    assert all(0 <= y and y + h <= 740 for _, y, _, h in choices)
    alice.xdo("mousemove", "--window", alice.window, hx + 80, hy + 15, "click", 1)
    until("dismissed filter", lambda: "Inactive" not in json.loads(alice.accessible_controls()))
    assert alice.button_bounds("Show: All") == [fx, fy, fw, fh]
    print("PASS: Element and Chatrix filter control height and option sizes:", reference["filter"], flush=True)
    alice.press_button("Device details for " + name)
    alice.button_bounds("Hide details for " + name)
    details = reference["details"]
    mx, my, mw, mh = json.loads(alice.accessible_controls("--status-bounds", "Session ID: " + peer_id))
    assert mx - x == details["inset"] + details["padding"] and mw == details["width"], (mx, x, mw, details)
    scroll_settings(alice, True)
    def check_switch(state):
        label = "Session notifications: " + state
        nx, ny, nw, nh = alice.button_bounds(label)
        assert [nw, nh] == details["toggle"] and nx + nw == mx + mw, (nx, nw, nh, mx, mw, details)
        assert 0 < ny < ny + nh <= 740 and json.loads(alice.accessible_controls("--pressed", label)) == (state == "on")
        # Sample the painted centre line. The thumb must fill the same span
        # as Element's, with track pixels on the opposite side.
        left, size = details[state]
        def painted():
            row = subprocess.check_output(["import", "-window", alice.window, "-crop",
                    f"{nw}x1+{nx}+{ny + nh//2}", "-depth", "8", "rgb:-"], env=alice.env)
            pixels = list(zip(row[::3], row[1::3], row[2::3]))
            track = pixels[nw//2]
            ball = [i for i in range(2, nw-2) if pixels[i] != track]
            return ball and abs(ball[0] - left) <= 1 and abs(ball[-1] + 1 - left - size) <= 1
        until("painted " + state + " thumb", painted)
        alice.run("import", "-window", alice.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + f"/session-{state}.png")
        return nx + nw // 2, ny + nh // 2
    for state in ("on", "off"):
        centre = check_switch(state)
        alice.xdo("mousemove", "--window", alice.window, *centre, "click", 1)
    alice.button_bounds("Session notifications: on")
    scroll_settings(alice, False)
    alice.press_button("Hide details for " + name)
    alice.press_button("Device details for Linden")
    alice.button_bounds("Session notifications: off")
    print("PASS: other-session metadata and notification switch matched Element:", details, flush=True)
    alice.press_button("Rename")
    alice.button_bounds("Save name")
    alice.xdo("key", "ctrl+a", "type", "Willow")
    alice.xdo("key", "Return")
    alice.button_bounds("Hide details for Willow")
    alice.focus_button("Session notifications: off")
    alice.xdo("key", "space")
    alice.button_bounds("Session notifications: on")
    assert json.loads(alice.accessible_controls("--pressed", "Session notifications: on"))
    alice.press_button("Back to settings")
    alice.press_button("Back to chat")
    restart()
    alice.open_settings()
    alice.press_button("Sessions")
    alice.press_button("Device details for Willow")
    alice.button_bounds("Session notifications: on")
    alice.press_button("Back to settings")
    alice.press_button("Security & Privacy")
    alice.switch_bounds(RECORD, True)
    print("PASS: Chatrix read Element's Linden rename and mute after restart. Willow and the restored switch survived another restart.", flush=True)
    before = account_data(server, session, setting)
    assert before["deviceClientInformationOptIn"] is True
    before["other"] = {"keep":True}
    account_data(server, session, setting, before)
    del before["deviceClientInformationOptIn"]
    alice.press_button("Use default session recording")
    until("session application details removed", lambda: account_data(server, session, record) == {"other":"keep"})
    after = account_data(server, session, setting)
    assert "deviceClientInformationOptIn" not in after and before.items() <= after.items(), after
    assert peer.wait(timeout=60) == 0
    alice.press_button("Back to chat")
    alice.see("RecordDraft", left=440)
    print("PASS: recording followed account consent across restart. Reset cleared only the client's own fields and kept the draft.", flush=True)
    def edit(value, expected):
        alice.edit_setting(key, "Account", value, expected, editors=("Account",))
    edit(True, "true")
    until("explorer enabled application details", lambda:
          account_data(server, session, record).get("name") == "Chatrix")
    restart()
    privacy()
    alice.switch_bounds(RECORD, True)
    alice.switch_bounds(ANALYTICS, False)
    alice.press_button("Back to chat")
    edit(False, "false")
    until("explicit opt-out removed the application name", lambda:
          account_data(server, session, record) == {"other":"keep"})
    assert account_data(server, session, setting)[key] is False
    edit(None, "false")
    settings = account_data(server, session, setting)
    assert key not in settings and settings["other"] == {"keep":True}
    privacy()
    alice.switch_bounds(RECORD, False)
    assert "Use default session recording" not in json.loads(alice.accessible_controls())
    alice.focus_button(RECORD)
    alice.xdo("key", "space")
    alice.switch_bounds(RECORD, True)
    assert account_data(server, session, setting)[key] is True
    until("switch published this session", lambda: account_data(server, session, record).get("name") == "Chatrix")
    alice.switch_bounds(ANALYTICS, False)
    alice.press_button("Use default session recording")
    alice.switch_bounds(RECORD, False)
    until("switch reset removed this session", lambda: account_data(server, session, record) == {"other":"keep"})
    assert account_data(server, session, setting) == settings
    alice.press_button("Back to chat")
    alice.see("RecordDraft", left=440)
    print("PASS: the explorer locked recording without a configured service. Account opt-in survived restart with analytics off. Explicit false cleared the session details and null removed only the override.", flush=True)

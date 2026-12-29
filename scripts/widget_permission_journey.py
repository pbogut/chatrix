"""Revoke a room widget's load permission on a second session."""
import json
import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen


GARDEN = """<!doctype html>
  <style>::-webkit-scrollbar { display:none }</style>
  <body style="margin:0;background:#3fa573;min-height:calc(100vh + 60px)">
  <div id="basket" style="position:absolute;left:10px;top:72px;width:144px;height:96px;
                          overflow:auto;overscroll-behavior:contain">
    <div style="height:116px">Basket</div>
    <button id="pick" style="display:block;width:120px;height:40px;border:0;background:#ef9020"
      onclick="this.textContent+='!'">Pick</button>
  </div>
  <input style="width:160px;height:40px" placeholder="Orchard"
    onclick="document.body.style.background='#2060b6'">"""


def element_wheel(page, frame):
    from playwright.sync_api import expect

    panel = page.locator(".mx_RoomView_messagePanel:visible")
    composer = page.locator(".mx_MessageComposer [contenteditable=true]:visible").first
    root = frame.content_frame.locator("html")
    basket = frame.content_frame.locator("#basket")
    pick = frame.content_frame.locator("#pick")
    def exercise(layout):
        expect(basket).to_be_in_viewport()
        expect(pick).not_to_be_in_viewport()
        panel.hover()
        page.mouse.wheel(0, -100)
        expect(page.locator(".mx_JumpToBottomButton_scrollDown")).to_be_visible()
        composer.click()
        chat = panel.evaluate("el => el.scrollTop")
        basket.hover()
        page.mouse.wheel(0, 60)
        expect(basket).to_have_js_property("scrollTop", 60)
        expect(pick).to_be_in_viewport(ratio=1)
        expect(composer).to_be_focused()
        expect(root).to_have_js_property("scrollTop", 0)
        assert panel.evaluate("el => el.scrollTop") == chat
        previous = pick.inner_text()
        pick.click()
        expect(pick).to_have_text(previous + "!")
        page.mouse.wheel(0, -60)
        expect(basket).to_have_js_property("scrollTop", 0)
        composer.click()
        box = frame.bounding_box()
        page.mouse.move(box["x"] + 200, box["y"] + 110)
        page.mouse.wheel(0, 60)
        expect(root).to_have_js_property("scrollTop", 60)
        expect(composer).to_be_focused()
        assert panel.evaluate("el => el.scrollTop") == chat
        panel.hover()
        page.mouse.wheel(0, 200)
        expect(page.locator(".mx_JumpToBottomButton_scrollDown")).to_have_count(0)
        after = panel.evaluate("el => el.scrollTop")
        assert after > chat and root.evaluate("el => el.scrollTop") == 60
        page.mouse.move(box["x"] + 200, box["y"] + 110)
        page.mouse.wheel(0, -60)
        expect(root).to_have_js_property("scrollTop", 0)
        assert panel.evaluate("el => el.scrollTop") == after
        print(f"PASS: Element {layout} basket 0 -> 60 -> 0, page 0 -> 60 -> 0, chat stayed at {chat} then moved to {after} outside.", flush=True)

    page.get_by_role("button", name="Maximise", exact=True).click()
    restore = page.get_by_role("button", name="Un-maximise", exact=True)
    expect(restore).to_be_visible()
    exercise("maximised")
    page.set_viewport_size({"width": 1000, "height": 740})
    exercise("maximised at 1000 px")
    page.set_viewport_size({"width": 1120, "height": 740})
    restore.click()
    expect(page.get_by_role("button", name="Maximise", exact=True)).to_be_visible()
    exercise("pinned")
    page.get_by_role("button", name="Minimise", exact=True).click()


def element(page):
    from playwright.sync_api import expect

    requests = []
    def serve(route):
        requests.append(route.request.url)
        route.fulfill(content_type="text/html", body=GARDEN + "<p>Widget garden</p>")
    page.context.route("https://widgets.example/**", serve)
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    listing = page.locator(".mx_ExtensionsCard")
    card = page.locator(".mx_WidgetCard")
    approve = card.get_by_role("button", name="Continue")
    def show_list():
        if card.is_visible():
            card.get_by_role("button", name="Back", exact=True).click()
        if not listing.is_visible():
            entry = page.get_by_text("Extensions", exact=True).first
            if not entry.is_visible():
                page.get_by_role("button", name="Room info", exact=True).first.click()
            entry.click()
    def frame(name):
        # Element mounts a persistent widget iframe outside the right-hand card.
        return page.locator(f'iframe[src^="https://widgets.example/{name}"]')

    for name in ("Mint", "Fern"):
        show_list()
        listing.get_by_text(name, exact=True).click()
        expect(approve).to_be_visible()
        assert not any(name in url for url in requests), requests
        approve.click()
        expect(frame(name).content_frame.get_by_text("Widget garden")).to_be_visible(timeout=30000)
        # Approving Fern lets the other device revoke it immediately.
        if name == "Mint":
            field = frame(name).content_frame.get_by_placeholder("Orchard")
            body = frame(name).content_frame.locator("body")
            expect(field).to_be_in_viewport()
            field.click()
            # Element can still be positioning the persistent iframe.
            if body.evaluate("el => getComputedStyle(el).backgroundColor") != "rgb(32, 96, 182)":
                field.click()
            expect(body).to_have_css("background-color", "rgb(32, 96, 182)")
            page.keyboard.type("pear")
            expect(field).to_have_value("pear")
            show_list()
            listing.locator(".mx_ExtensionsCard_Button", has_text="Mint").locator(".mx_ExtensionsCard_app_pinToggle").click()
            element_wheel(page, frame(name))
    # Leave Fern open while the other Bob device revokes its permission.
    Path(os.environ["CHATRIX_WIDGETS_READY"]).touch()
    expect(approve).to_be_visible(timeout=90000)
    expect(frame("Fern")).to_have_count(0)
    before = len([url for url in requests if "Fern" in url])
    show_list()
    listing.get_by_text("Mint", exact=True).click()
    expect(frame("Mint").content_frame.get_by_text("Widget garden")).to_be_visible(timeout=30000)
    show_list()
    listing.get_by_text("Fern", exact=True).click()
    expect(approve).to_be_visible()
    assert len([url for url in requests if "Fern" in url]) == before
    print("PASS: Element loaded both services after Continue. Revocation in Chatrix removed Fern's open iframe. Reopening Fern asked again with no new request, while Mint still loaded.", flush=True)
    page.locator(".mx_MessageComposer [contenteditable=true]").first.fill("/devtools")
    page.locator(".mx_MessageComposer_sendMessage").first.click()
    page.get_by_text("Settings explorer", exact=True).click()
    for key, default in (("RightPanel.phases", None), ("allowedWidgets", {})):
        cells = page.locator(".mx_DevTools_SettingsExplorer tbody tr").filter(
            has=page.get_by_text(key, exact=True)).locator("td code")
        expect(cells).to_have_count(3)
        global_value, room_value = map(json.loads, cells.all_text_contents()[1:])
        assert global_value == default, (key, global_value)
        if key == "RightPanel.phases":
            assert room_value["isOpen"] and room_value["history"], room_value
        else:
            assert sorted(flag for event, flag in room_value.items() if event.startswith("$")) == [False, True]
    print("PASS: Element showed global null for panel history and {} for widget approvals beside the open room card and both permission decisions.", flush=True)


def run(owner, member, server, until, open_element):
    room = quote(owner.selected(), safe="")
    def api(device, path, value=None):
        auth = {"Authorization":"Bearer " + device.session()["session"]["access_token"], "Content-Type":"application/json"}
        request = Request(server + "/_matrix/client/v3/" + path, headers=auth,
                          data=None if value is None else json.dumps(value).encode(), method="GET" if value is None else "PUT")
        try:
            with urlopen(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as error:
            if value is None and error.code == 404 and "/account_data/" in path:
                return {}
            raise
    # Give both timelines room to move in either direction.
    for i in range(36):
        api(owner, f"rooms/{room}/send/m.room.message/wheel{i}", {"msgtype":"m.text", "body":f"Garden row {i}"})
    ids = {name: api(owner, f"rooms/{room}/state/im.vector.modular.widgets/{name}",
                     {"type":"m.custom", "name":name, "url":"https://widgets.example/" + name})["event_id"] for name in ("Mint", "Fern")}
    member.sign_in()
    user = quote(member.session()["session"]["user_id"], safe="")
    allowed = f"user/{user}/rooms/{room}/account_data/im.vector.setting.allowed_widgets"
    api(member, allowed, {"other.widget":True})
    x, y, _, h = json.loads(member.accessible_controls("--bounds", "Send message"))
    member.xdo("mousemove", "--window", member.window, x - 40, y + h // 2, "click", 1, "type", "Dahlia")
    member.press_button("Room info: Encrypted workshop")
    member.press_button("Extensions")
    member.press_button("Open Fern Fern")
    options = "Widget options: Fern"
    member.button_bounds("Load widget: Fern")
    assert options not in json.loads(member.accessible_controls())
    ready = member.config / "element-widgets-ready"
    peer = open_element("--widget-permissions", CHATRIX_WIDGETS_READY=str(ready))
    def both_approved():
        assert peer.poll() is None, "Element stopped before approving both widgets"
        data = api(member, allowed)
        return ready.exists() and all(data.get(id) is True for id in ids.values())
    until("Element approved both widget events", both_approved, timeout=90)
    member.press_button(options)
    member.press_button("Revoke permissions")
    expected = {"other.widget": True, ids["Fern"]: False, ids["Mint"]: True}
    until("only Fern's approval withdrawn", lambda: api(member, allowed) == expected)
    until("revoked action disappeared", lambda: options not in json.loads(member.accessible_controls()))
    assert peer.wait(timeout=45) == 0
    member.xdo("key", "alt+F4")
    assert member.app.wait(timeout=15) == 0
    member.start()
    member.press_button("Back to Extensions")
    member.button_bounds("Open Mint Mint")
    assert not any(b.startswith("Extension options:") for b in json.loads(member.accessible_controls()))
    member.press_button("Open Mint Mint")
    member.press_button("Widget options: Mint")
    member.button_bounds("Revoke permissions")
    assert "Remove for everyone" not in json.loads(member.accessible_controls())
    member.press_button("Widget options: Mint")
    member.press_button("Back to Extensions")
    member.see("Dahlia", left=440)
    print("PASS: the member revoked only Fern's load approval. The Mint grant, unrelated account data and room draft survived restart.", flush=True)
    owner.press_button("Room info: Encrypted workshop")
    owner.press_button("Extensions")
    owner.press_button("Pin Mint Mint")
    owner.press_button("Widget options: Mint")
    owner.press_button("Revoke permissions")
    own_allowed = allowed.replace(user, quote(owner.session()["session"]["user_id"], safe=""))
    until("pinned widget revoked only by its creator", lambda: api(owner, own_allowed).get(ids["Mint"]) is False)
    owner.press_button("Open Fern Fern")
    owner.press_button("Maximise Fern")
    owner.button_bounds("Unmaximise")
    owner.press_button("Widget options: Fern")
    owner.press_button("Revoke permissions")
    until("both creator grants revoked", lambda: api(owner, own_allowed) == dict.fromkeys(ids.values(), False))
    assert api(member, allowed) == expected
    print("PASS: revoking as the creator from Mint's pinned menu and Fern's maximised card changed only the creator's permissions.", flush=True)
    test_chatrix_viewer(owner, member, room, allowed, api, until)
    test_popout(owner, member, room, api, until)
    from widget_capabilities_journey import run as capabilities
    capabilities(owner, member, room, api, until)


def test_popout(owner, member, room, api, until):
    opened = Path(member.env["CHATRIX_OPENED_URL"])
    negotiated = []
    visits, inputs, sizes, clicks = [], [], [], []
    positions, wheels = [], []
    green, blue = (63, 165, 115), (32, 96, 182)
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            visits.append(urlsplit(self.path).path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(GARDEN.encode() + b"""
              <button style="width:100px;height:40px" onclick="parent.postMessage({api:'fromWidget',
                widgetId:'orchard', action:'get_openid', requestId:'identity', data:{}}, '*')">Identify</button>
              <script>
              onclick = e => fetch("/click", {method:"POST",body:JSON.stringify(e.target.id || e.target.tagName)});
              const basket = document.querySelector("#basket");
              basket.onscroll = onscroll = () => fetch("/position", {method:"POST",
                  body:JSON.stringify([basket.scrollTop, scrollY])});
              onwheel = e => fetch("/wheel", {method:"POST",
                  body:JSON.stringify([e.clientX, e.clientY, e.deltaY, e.isTrusted])});
              document.querySelector("input").oninput = e => fetch("/input", {method:"POST",body:JSON.stringify(e.target.value)});
              onresize = () => fetch("/size", {method:"POST",body:JSON.stringify([innerWidth, innerHeight])});
              const capabilities = location.pathname === "/Plum" ? ["io.element.requires_client"] : [];
              addEventListener("message", ({data:m, source}) => {
                if (source !== parent || m.api !== "toWidget" || m.response) return;
                parent.postMessage({...m, response:m.action === "capabilities" ? {capabilities} : {}}, "*");
                if (m.action === "notify_capabilities") fetch("/", {method:"POST",
                  body:JSON.stringify([location.href, m.data.approved])});
              });
            </script>""")
        def do_POST(self):
            target = {"/input":inputs, "/size":sizes, "/click":clicks, "/":negotiated,
                      "/position":positions, "/wheel":wheels}[self.path]
            target.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()
        def log_message(self, *args):
            pass

    def buttons():
        return json.loads(member.accessible_controls())
    def viewer_pid():
        return member.run("pgrep", "-P", str(member.app.pid), "-f", "--", "--widget-viewer", check=False).stdout.strip()
    def watch_keys():
        personal = member.config / "mods" / "widget-keys"
        shutil.copytree(member.config / "shipped/mods/widget", personal)
        main = personal / "main.js"
        main.write_text(main.read_text().replace("init(_, cx) {", '''init(_, cx) {
          cx.bind_keys([{keystroke:"p", action:"watch-key", context:"ChatrixWidget"}]);''')
          .replace('.id("maximised-widget")', '''.id("maximised-widget")
          .role("status").accessibility_label(this.seen ? "Widget key escaped" : "Watching widget keys")
          .on_action("watch-key", (e, cx) => { this.seen = true; cx.notify(); })
          .on_scroll_wheel((e, cx) => { this.seen = true; cx.notify(); })
          .on_key_down((e, cx) => { this.seen = true; cx.notify(); })
          .on_key_up((e, cx) => { this.seen = true; cx.notify(); })'''))
        layout = member.config / "layout.json"
        layout.write_text(layout.read_text().replace('"mod":"widget"', '"mod":"widget-keys"'))
    def capture(name):
        path = Path(os.environ["CHATRIX_TEST_ARTIFACTS"]) / (name + ".png")
        member.run("import", "-window", member.window, str(path))
        print("Chatrix widget:", path, flush=True)
    def switch(name):
        member.xdo("key", "ctrl+k")
        member.button_bounds("Close room switcher")
        member.xdo("type", name)
        member.button_bounds("Open " + name)
        member.xdo("key", "Return")
        until("switched to " + name, lambda: "Room info: " + name in buttons() and "Close room switcher" not in buttons())
    def popout():
        x, y, w, h = member.button_bounds("Popout widget")
        member.xdo("mousemove", "--window", member.window, x + w // 2, y + h // 2, "click", 1)
        url = until("browser received standalone URL", lambda: opened.exists() and opened.read_text().strip())
        opened.unlink()
        assert url == base + "/Pear?id=orchard&fruit=green#tree", url

    up, down = 4, 5  # X11 wheel buttons
    def wheel(x, y, button, count=1):
        member.xdo("mousemove", "--window", member.window, x, y, "click", "--repeat", count, "--delay", 90, button)

    def exercise(layout, left, chat_x):
        def marker():
            bounds = member.accessible_controls("--status-bounds", "Poppy widget added by alice").strip()
            return json.loads(bounds)[1] if bounds else None
        def finish_draft():
            member.xdo("type", "Y")
            member.see("DahliaXY", left=left)
            member.xdo("key", "BackSpace", "BackSpace")
            member.see("Dahlia", left=left)
        def scroll(x, button, expected):
            positions.clear()
            wheels.clear()
            # y=222 is 109 px into the viewport. x=70 hits Basket, x=200 the page.
            wheel(left + x, 222, button, 3)
            until(f"{layout} widget at {expected}", lambda: positions and positions[-1] == expected, timeout=6)
            assert wheels and all(abs(wx - x) <= 1 and abs(wy - 109) <= 1 and trusted and
                                  (dy > 0 if button == down else dy < 0) for wx, wy, dy, trusted in wheels), wheels

        # First leave the bottom so a down event leaking to chat would move the marker.
        bottom = until("visible chat marker", marker)
        wheel(chat_x, 490, up)
        chat = until("timeline moved up", lambda: (y := marker()) and y > bottom and y)
        member.type_message("X")
        scroll(70, down, [60, 0])
        until("Pick appeared inside the tile", lambda: member.color_area((239, 144, 32)) > 3000)
        assert marker() == chat
        finish_draft()
        picked = clicks.count("pick")
        member.xdo("mousemove", "--window", member.window, left + 70, 259, "click", 1)
        until("revealed button clicked", lambda: clicks.count("pick") == picked + 1)
        scroll(70, up, [0, 0])
        member.type_message("X")
        scroll(200, down, [0, 60])
        assert marker() == chat
        count = len(wheels)
        wheel(chat_x, 490, down, 2)
        until("timeline back at bottom", lambda: marker() == bottom)
        assert len(wheels) == count and positions[-1] == [0, 60]
        scroll(200, up, [0, 0])
        assert marker() == bottom
        finish_draft()
        print(f"PASS: Chatrix {layout} basket 0 -> 60 -> 0, page 0 -> 60 -> 0. Chat marker held y={chat} then moved to {bottom} outside. Typed into Dahlia and clicked Pick.", flush=True)

    dismiss = "Dismiss sections announcement"
    if dismiss in buttons():
        member.press_button(dismiss)
        until("pinned title visible", lambda: dismiss not in buttons())
    if "Back to Extensions" in buttons():
        member.press_button("Back to Extensions")
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{service.server_port}"
            for name in ("Pear", "Plum"):
                template = base + "/" + name + "?id=$matrix_widget_id&parentUrl=outer&widgetId=embed&scalar_token=test&fruit=green#tree"
                api(owner, f"rooms/{room}/state/im.vector.modular.widgets/orchard",
                    {"type":"m.custom", "name":name, "url":template})
                if name == "Pear":
                    member.press_button("Pin Pear orchard")
                member.button_bounds("Pinned widget: " + name)
                assert "Popout widget" not in buttons()
                if name == "Pear":
                    watch_keys()
                    member.press_button("Maximise")
                    until("personal wrapper mounted", lambda: "Watching widget keys" in member.accessible_controls("--status"))
                    member.press_button("Load widget")
                    member.press_button("Cancel")
                    assert not visits
                    member.press_button("Load widget")
                else:
                    until("replacement stopped Pear", lambda: not viewer_pid())
                    assert member.color_area(blue) == 0 and "/Plum" not in visits
                    member.press_button("Widget options: " + name)
                    member.press_button("Load widget")
                member.press_button("Continue")
                until("widget completed negotiation", lambda: negotiated)
                assert negotiated.pop() == [template.replace("$matrix_widget_id", "orchard"),
                    [] if name == "Pear" else ["io.element.requires_client"]]
                member.xdo("windowactivate", "--sync", member.window)
                if name == "Pear":
                    member.button_bounds("Unmaximise")
                    pid = viewer_pid()
                    assert pid
                    until("green widget inside the main window", lambda: member.color_area(green) > 80000, timeout=10)
                    assert not member.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix widget", check=False).stdout
                    assert member.color_area(green, "1120x110+0+0") == 0
                    assert member.color_area(green, "340x740+780+0") == 0
                    member.xdo("mousemove", "--window", member.window, 510, 132, "click", 1)
                    until("widget repainted after click", lambda: member.color_area(blue) > 80000, timeout=8)
                    member.xdo("type", "pear")
                    until("text typed inside the iframe", lambda: "pear" in inputs, timeout=8)
                    assert "Watching widget keys" in member.accessible_controls("--status")
                    member.type_message("X")
                    member.see("DahliaX", left=780)
                    member.xdo("mousemove", "--window", member.window, 510, 132, "click", 3)
                    member.xdo("key", "End", "BackSpace")
                    member.see("Dahlia", left=780)
                    assert "pearX" not in inputs
                    capture("inline-maximised")
                    member.xdo("mousemove", "--window", member.window, 665, 132, "click", 1)
                    until("widget received Identify click", lambda: "BUTTON" in clicks, timeout=8)
                    member.button_bounds("Remember this: off")
                    assert member.color_area(blue) == 0
                    wheel(520, 222, down)
                    capture("inline-identity")
                    member.press_button("Cancel")
                    until("same widget after identity denial", lambda: member.color_area(blue) > 80000)
                    member.open_settings()
                    assert member.color_area(blue) == 0
                    wheel(520, 222, down)
                    member.press_button("Back to chat")
                    until("widget returned from settings", lambda: member.color_area(blue) > 80000)
                    assert not wheels and not positions
                    exercise("maximised", 456, 940)
                    member.press_button("Close")
                    until("widget filled the former Chat panel", lambda: member.color_area(blue, "300x500+790+180") > 140000)
                    member.press_button("Chat")
                    member.button_bounds("Send message")
                    until("widget left room for Chat", lambda: member.color_area(blue, "340x740+780+0") == 0)
                    member.xdo("windowsize", "--sync", member.window, 640, 740)
                    until("widget moved with narrow chat", lambda: member.color_area(blue, "280x580+70+140") > 75000)
                    until("WebKit resized with Chat", lambda: [251, 611] in sizes)
                    assert member.color_area(blue, "270x740+370+0") == 0
                    capture("inline-narrow")
                    exercise("narrow maximised", 98, 520)
                    assert "Watching widget keys" in member.accessible_controls("--status")
                    member.xdo("windowsize", "--sync", member.window, 1120, 740)
                    until("wide widget restored", lambda: member.color_area(blue, "300x580+460+140") > 100000)
                    popout()
                    member.press_button("Unmaximise")
                    member.button_bounds("Pinned widget: Pear")
                    until("same page in pinned tile", lambda: member.color_area(blue) > 10000)
                    until("WebKit resized to the pinned body", lambda: [652, 223] in sizes)
                    assert member.color_area(blue, "1120x200+0+540") == 0
                    assert visits.count("/Pear") == 1 and viewer_pid() == pid
                    capture("inline-pinned")
                    exercise("pinned", 456, 600)
                    member.xdo("windowsize", "--sync", member.window, 640, 740)
                    until("narrow pinned body", lambda: [530, 223] in sizes and member.color_area(blue, "230x150+100+170") > 30000)
                    exercise("narrow pinned", 98, 400)
                    member.xdo("windowsize", "--sync", member.window, 1120, 740)
                    until("wide pinned body", lambda: member.color_area(blue, "300x180+780+130") > 45000)
                    popout()
                    member.xdo("mousemove", "--window", member.window, 550, 132, "click", 1, "type", "s")
                    until("pinned page accepted more text", lambda: "pears" in inputs, timeout=8)
                    print("PASS: approved Pear painted below its title, accepted a click and text, yielded to identity review and settings and resized at 640 and 1120 px. Unmaximise kept the same interactive page above the draft.", flush=True)
                else:
                    until("green replacement inside pinned tile", lambda: member.color_area(green) > 10000)
                    assert "Popout widget" not in buttons() and not opened.exists()
                    switch("Workshop DM")
                    until("leaving the room killed its viewer", lambda: not viewer_pid())
                    switch("Encrypted workshop")
                    member.button_bounds("Load pinned widget: Plum")
                    assert visits.count("/Plum") == 1 and not viewer_pid()
                    member.press_button("Load pinned widget: Plum")
                    until("explicit reload used the saved approval", lambda: member.color_area(green) > 10000)
                    member.press_button("Widget options: Plum")
                    member.press_button("Load in separate window")
                    until("client-required widget reloaded in a separate window", lambda: member.run(
                        "xdotool", "search", "--onlyvisible", "--name", "^Chatrix widget · Plum", check=False).stdout)
                    member.xdo("windowactivate", "--sync", member.window)
                    member.button_bounds("Load pinned widget: Plum")
                    assert member.color_area(green) == 0
                    member.press_button("Load pinned widget: Plum")
                    until("Plum back inside the tile", lambda: member.color_area(green) > 10000)
                    member.press_button("Widget options: Plum")
                    member.press_button("Revoke permissions")
                    until("revoked page gone", lambda: not viewer_pid() and member.color_area(green) == 0)
                    member.press_button("Load pinned widget: Plum")
                    member.press_button("Continue")
                    until("fresh approval after revocation", lambda: member.color_area(green) > 10000)
                    member.press_button("Widget options: Plum")
                    member.press_button("Unpin")
            until("unpinned Orchard", lambda: "Pinned widget: Plum" not in buttons() and not viewer_pid())
            member.press_button("Room info: Encrypted workshop")
            member.press_button("Extensions")
            print("PASS: pinned and maximised Popout opened the expanded URL with its fragment and no embed parameters. Replacement hid Popout. Plum negotiated requires_client and had no browser action.", flush=True)
        except AssertionError:
            capture("inline-failure")
            print("Wheel events:", wheels, "positions:", positions, "status:", member.accessible_controls("--status"), flush=True)
            print("Widget visits:", visits, "inputs:", inputs, "sizes:", sizes, "clicks:", clicks, "controls:", buttons(), flush=True)
            raise
        finally:
            service.shutdown()
            thread.join()


def test_chatrix_viewer(owner, member, room, allowed, api, until):
    requests = []
    class Garden(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(urlsplit(self.path))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b'<body style="background:#3fa573"><h1>Garden widget</h1></body>')
        def log_message(self, *args):
            pass

    def viewer():
        return member.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix widget", check=False).stdout.strip()

    def painted():
        window = viewer()
        if not window:
            return False
        pixels = subprocess.check_output(["import", "-window", window, "-depth", "8", "rgb:-"], env=member.env)
        return pixels.count(bytes.fromhex("3fa573")) > 10000

    with ThreadingHTTPServer(("127.0.0.1", 0), Garden) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{service.server_port}"
            def replace(name):
                return api(owner, f"rooms/{room}/state/im.vector.modular.widgets/plant", {
                    "type":"m.custom", "name":name,
                    "url":base + "/" + name + "?room=$matrix_room_id&user=$matrix_user_id&id=$matrix_widget_id"
                })["event_id"]
            original = replace("Poppy")
            member.press_button("Open Poppy plant")
            member.press_button("Load widget: Poppy")
            member.press_button("Cancel")
            assert not requests and not viewer() and original not in api(member, allowed)
            member.press_button("Load widget: Poppy")
            member.press_button("Continue")
            until("widget painted its green page in Chatrix", painted)
            first = next(req for req in requests if req.path == "/Poppy")
            assert parse_qs(first.query) == {"room":[owner.selected()], "user":[member.session()["session"]["user_id"]], "id":["plant"]}
            assert api(member, allowed)[original] is True
            member.press_button("Widget options: Poppy")
            member.press_button("Revoke permissions")
            until("revoked Chatrix viewer closed", lambda: not viewer())
            assert api(member, allowed)[original] is False
            member.press_button("Load widget: Poppy")
            replacement = replace("Aster")
            member.press_button("Continue")
            member.press_button("Open Aster plant")
            assert replacement not in api(member, allowed) and not any(r.path == "/Aster" for r in requests)
            member.press_button("Load widget: Aster")
            member.press_button("Continue")
            until("reviewed replacement painted", painted)
            assert any(r.path == "/Aster" for r in requests)
            replace("Lily")
            until("replacing an open definition closed its window", lambda: not viewer())
            member.press_button("Open Lily plant")
            member.press_button("Load widget: Lily")
            member.press_button("Cancel")
            assert not any(r.path == "/Lily" for r in requests)
            member.see("Dahlia", left=440)
            print("PASS: Chatrix made no widget request on cancellation. Continue displayed the green widget page with the reviewed room, user and widget IDs. Revocation closed it. Replacing the widget during consent or while open required a new review. The room draft survived.", flush=True)
        finally:
            service.shutdown()
            thread.join()

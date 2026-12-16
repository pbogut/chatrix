"""Revoke a room widget's load permission on a second session."""
import json
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen


def element(page):
    from playwright.sync_api import expect

    requests = []
    def serve(route):
        requests.append(route.request.url)
        route.fulfill(content_type="text/html", body="<p>Widget garden</p>")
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
    # Leave Fern open while the other Bob device revokes its permission.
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
    peer = open_element("--widget-permissions")
    def both_approved():
        assert peer.poll() is None, "Element stopped before approving both widgets"
        data = api(member, allowed)
        return all(data.get(id) is True for id in ids.values())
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
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"""<body>Orchard<script>
              const capabilities = location.pathname === "/Plum" ? ["io.element.requires_client"] : [];
              addEventListener("message", ({data:m, source}) => {
                if (source !== parent || m.api !== "toWidget" || m.response) return;
                parent.postMessage({...m, response:m.action === "capabilities" ? {capabilities} : {}}, "*");
                if (m.action === "notify_capabilities") fetch("/", {method:"POST",
                  body:JSON.stringify([location.href, m.data.approved])});
              });
            </script>""")
        def do_POST(self):
            negotiated.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()
        def log_message(self, *args):
            pass

    def buttons():
        return json.loads(member.accessible_controls())
    def popout():
        x, y, w, h = member.button_bounds("Popout widget", 440, 800)
        member.xdo("mousemove", "--window", member.window, x + w // 2, y + h // 2, "click", 1)
        url = until("browser received standalone URL", lambda: opened.exists() and opened.read_text().strip())
        opened.unlink()
        assert url == base + "/Pear?id=orchard&fruit=green#tree", url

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
                    member.press_button("Load pinned widget: Pear")
                else:
                    member.press_button("Widget options: " + name)
                    member.press_button("Load widget")
                member.press_button("Continue")
                until("widget completed negotiation", lambda: negotiated)
                assert negotiated.pop() == [template.replace("$matrix_widget_id", "orchard"),
                    [] if name == "Pear" else ["io.element.requires_client"]]
                member.xdo("windowactivate", "--sync", member.window)
                if name == "Pear":
                    popout()
                    member.press_button("Maximise")
                    member.button_bounds("Unmaximise")
                    popout()
                    member.press_button("Unmaximise")
                    member.button_bounds("Pinned widget: Pear")
                else:
                    assert "Popout widget" not in buttons() and not opened.exists()
                    member.press_button("Widget options: Plum")
                    member.press_button("Revoke permissions")
                    member.press_button("Widget options: Plum")
                    member.press_button("Unpin")
            until("unpinned Orchard", lambda: "Pinned widget: Plum" not in buttons())
            member.press_button("Room info: Encrypted workshop")
            member.press_button("Extensions")
            print("PASS: pinned and maximised Popout opened the expanded URL with its fragment and no embed parameters. Replacement hid Popout. Plum negotiated requires_client and had no browser action.", flush=True)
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

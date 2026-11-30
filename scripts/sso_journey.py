"""Disposable CAS provider for Synapse and its Chatrix browser sign-in journey."""
import html
import json
import shutil
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen


def serve(port, homeserver):
    tickets = {}
    callback = homeserver + "/_matrix/client/r0/login/cas/ticket?"

    class Provider(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            args = parse_qs(url.query)
            service = args.get("service", [""])[0]
            if not service.startswith(callback):
                self.send_error(400)
                return
            if url.path == "/login":
                body = f'<form method="post"><input type="hidden" name="service" value="{html.escape(service)}"><button>Continue as Alice</button></form>'
            elif url.path == "/proxyValidate" and tickets.pop(args.get("ticket", [""])[0], None) == service:
                body = "<serviceResponse><authenticationSuccess><user>alice</user></authenticationSuccess></serviceResponse>"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if url.path == "/login" else "application/xml")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_POST(self):
            body = self.rfile.read(int(self.headers["content-length"])).decode()
            service = parse_qs(body)["service"][0]
            if not service.startswith(callback):
                self.send_error(400)
                return
            ticket = secrets.token_hex(16)
            tickets[ticket] = service
            self.send_response(303)
            self.send_header("Location", service + "&ticket=" + ticket)
            self.end_headers()

    HTTPServer(("", port), Provider).serve_forever()


def sign_in(desktop, root, until, server):
    from playwright.sync_api import sync_playwright

    desktop.xdo("key", "alt+F4")
    assert desktop.app.wait(timeout=15) == 0
    opened = root / "browser-url"
    opener = root / "xdg-open"
    opener.write_text('#!/bin/sh\necho "$1" > "$CHATRIX_BROWSER_URL"\n')
    opener.chmod(0o700)
    desktop.env.update(PATH=str(root) + ":" + desktop.env["PATH"], CHATRIX_BROWSER_URL=str(opened))
    desktop.start()
    desktop.click("Homeserver", 28)
    desktop.xdo("type", server)
    desktop.click("browser", buttons=True)
    desktop.click("Cancel", buttons=True)
    assert not (desktop.data / "session.json").exists()
    opened.unlink(missing_ok=True)
    desktop.click("browser", buttons=True)
    url = until("system browser sign-in URL", lambda: opened.exists() and opened.read_text().strip())
    assert url.startswith(server + "/_matrix/")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        page.goto(url)
        page.get_by_role("button", name="Continue as Alice").click()
        page.get_by_role("link", name="Continue", exact=True).click()
        page.get_by_text("The authorization step is complete.", exact=False).wait_for()
        browser.close()
    desktop.see("Encrypted")
    saved = desktop.session()["session"]
    desktop.xdo("key", "alt+F4")
    assert desktop.app.wait(timeout=15) == 0
    desktop.start()
    desktop.see("Encrypted")
    request = Request(server + "/_matrix/client/v3/account/whoami",
                      headers={"Authorization": "Bearer " + desktop.session()["session"]["access_token"]})
    with urlopen(request) as response:
        identity = json.load(response)
    assert identity["user_id"] == "@alice:chatrix.test" and identity["device_id"] == saved["device_id"]
    print("PASS: cancelled browser sign-in, signed in with the Synapse CAS provider and restored the same device after restart.", flush=True)


if __name__ == "__main__":
    serve(int(sys.argv[1]), sys.argv[2])

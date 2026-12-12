"""Hold the first Matrix sync, then reconnect with and without cached rooms."""
import json
import os
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlsplit


def run(app, server, until, cleanup):
    release, offline = Event(), Event()

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            if urlsplit(self.path).path.endswith("/sync"):
                if not release.wait(45) or offline.is_set():
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"errcode":"M_UNKNOWN","error":"Sync unavailable"}')
                    return
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            upstream = HTTPConnection(urlsplit(server).netloc, timeout=40)
            try:
                upstream.request(self.command, self.path, body, dict(self.headers))
                response = upstream.getresponse()
                self.send_response(response.status)
                for key in ("Content-Type", "Content-Encoding"):
                    if value := response.getheader(key):
                        self.send_header(key, value)
                self.end_headers()
                self.wfile.write(response.read())
            except (BrokenPipeError, ConnectionResetError):
                pass  # The app can close with a long poll outstanding.
            finally:
                upstream.close()

        do_GET = do_POST = do_PUT = do_DELETE = forward

    proxy = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Proxy))
    Thread(target=proxy.serve_forever, daemon=True).start()
    cleanup.callback(proxy.shutdown)
    cleanup.callback(release.set)
    url = f"http://127.0.0.1:{proxy.server_port}"
    app.click("Homeserver", 30)
    app.xdo("type", url)
    app.click("Matrix", 30)
    app.xdo("type", "alice")
    app.click("Password", 30)
    app.xdo("type", "chatrix-test-password")
    app.xdo("key", "Return")

    def statuses():
        return json.loads(app.accessible_controls("--status"))

    output = Path(os.environ["CHATRIX_TEST_ARTIFACTS"])
    until("loading status", lambda: "Loading rooms…" in statuses())
    assert "No chats yet" not in statuses()
    assert app.button_bounds("Filter by Unreads")[1] == 124
    ink = (29, 31, 36) if app.corner() == "101317" else (240, 242, 245)
    app.run("import", "-window", app.window, str(output / "loading.png"))
    for row in (0, 1, 2, 10):
        top = 174 + row * 48
        assert 730 < app.color_area(ink, f"32x32+80+{top+8}") < 820, row
        assert app.color_area(ink, f"12x5+300+{top+24}") == (0 if row % 2 else 60), row
    print("PASS: delayed first sync showed alternating 48 px rows below the filters, without empty chat actions.", flush=True)
    offline.set()
    release.set()
    until("first sync failed", lambda: "Offline" in statuses())
    assert not {"Loading rooms…", "No chats yet"}.intersection(statuses())
    offline.clear()
    app.button_bounds("Room info: Encrypted workshop")
    app.press_button("Dismiss sections announcement")
    app.all_rooms()
    app.button_bounds("Encrypted workshop")
    app.type_message("Freesia")
    app.see("Freesia", left=440)
    print("PASS: first-sync failure replaced loading with Offline. Reconnecting opened the workshop.", flush=True)

    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    release.clear()
    app.start()
    app.button_bounds("Encrypted workshop")
    assert "Loading rooms…" not in statuses()
    app.see("Freesia", left=440)
    offline.set()
    release.set()
    until("offline with cached rooms", lambda: "Offline" in statuses())
    app.run("import", "-window", app.window, str(output / "offline.png"))
    app.press_button("Filter by People")
    app.button_bounds("Workshop DM, 1 mentions")
    assert "Encrypted workshop" not in json.loads(app.accessible_controls())
    app.press_button("Filter by People")
    app.button_bounds("Encrypted workshop")
    offline.clear()
    until("online again", lambda: "Offline" not in statuses())
    app.see("Freesia", left=440)
    print("PASS: restart showed cached rooms before sync. People filtered them offline and the workshop draft survived reconnection.", flush=True)

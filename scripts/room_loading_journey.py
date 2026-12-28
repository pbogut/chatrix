"""Hold the first Matrix sync, then reconnect with and without cached rooms."""
import json
import os
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlsplit


def matrix_proxy(server, cleanup, intercept, *, edit_sync=None, edit_capabilities=None, before_reply=None):
    """Intercept requests and optionally edit sync or capability replies."""
    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            path = urlsplit(self.path).path
            reply = intercept(path, body)
            if reply:
                if isinstance(reply, tuple):
                    status, reply = reply
                else:
                    status = 401 if reply.get("errcode") == "M_UNKNOWN_TOKEN" else 400
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(reply).encode())
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Closing a panel can cancel a delayed request.
                return
            upstream = HTTPConnection(urlsplit(server).netloc, timeout=40)
            try:
                rewrite = edit_sync if path.endswith("/sync") else edit_capabilities if path.endswith("/capabilities") else None
                if rewrite:
                    del self.headers["Accept-Encoding"]
                    self.headers["Accept-Encoding"] = "identity"
                upstream.request(self.command, self.path, body, dict(self.headers))
                response = upstream.getresponse()
                data = response.read()
                if before_reply:
                    before_reply(path, response.status)
                if rewrite and response.status == 200:
                    result = json.loads(data)
                    rewrite(result)
                    data = json.dumps(result).encode()
                self.send_response(response.status)
                for key in ("Content-Type", "Content-Encoding"):
                    if value := response.getheader(key):
                        self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass  # The app can close with a long poll outstanding.
            finally:
                upstream.close()

        do_GET = do_POST = do_PUT = do_DELETE = forward

    proxy = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Proxy))
    Thread(target=proxy.serve_forever, daemon=True).start()
    cleanup.callback(proxy.shutdown)
    return f"http://127.0.0.1:{proxy.server_port}"


def run(app, server, until, cleanup):
    release, offline, limited = Event(), Event(), Event()
    sends = []

    def intercept(path, body):
        if path.endswith("/sync"):
            if not release.wait(45) or offline.is_set() or limited.is_set():
                if limited.is_set():
                    return {"errcode":"M_RESOURCE_LIMIT_EXCEEDED", "error":"Test limit",
                            "admin_contact":"mailto:admin@chatrix.test"}
                return {"errcode":"M_UNKNOWN", "error":"Sync unavailable"}
        if "/send/m.room.message/" in path:
            sends.append(json.loads(body)["body"])

    url = matrix_proxy(server, cleanup, intercept)
    cleanup.callback(release.set)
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
    lost = "Connectivity to the server has been lost. Sent messages will be stored until your connection has returned."
    assert lost in statuses()
    assert app.button_bounds("Filter by Unreads")[1] == 124
    title = app.see("Connectivity", left=440)
    assert abs(int(title["left"]) - 493) <= 2, title
    red = (255, 91, 101) if app.corner() == "101317" else (189, 7, 19)
    assert 40 < app.color_area(red, f"24x24+457+{int(title['top'])-5}") < 155
    app.run("import", "-window", app.window, str(output / "offline.png"))
    app.press_button("Filter by People")
    app.button_bounds("Workshop DM, 1 mentions")
    assert "Encrypted workshop" not in json.loads(app.accessible_controls())
    app.press_button("Filter by People")
    app.press_button("Outside space")
    app.button_bounds("Room info: Outside space")
    app.send("Nightshade")
    until("queued local echo", lambda: [int(w["top"]) < 660 for w in app.words()
          if w["text"] == "Nightshade" and int(w["left"]) >= 440] == [True])
    assert not sends
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    until("restored offline banner", lambda: lost in statuses())
    app.see("Nightshade", left=440)
    app.xdo("windowsize", "--sync", app.window, 640, 740)
    app.see("Connectivity", left=82)
    app.run("import", "-window", app.window, str(output / "offline-narrow.png"))
    assert not sends
    limited.set()
    offline.clear()
    app.see("resource")
    assert lost not in statuses() and not sends
    limited.clear()
    until("sent only after reconnect", lambda: sends == ["Nightshade"])
    app.xdo("windowsize", "--sync", app.window, 1120, 740)
    app.press_button("Encrypted workshop")
    until("online again", lambda: "Offline" not in statuses())
    app.see("Freesia", left=440)
    assert sends == ["Nightshade"]
    print("PASS: restart showed cached rooms before sync. People filtered them offline and the workshop draft survived reconnection.", flush=True)
    print("PASS: the offline banner survived a narrow restart. A server limit replaced it. Nightshade stayed queued until reconnect and was sent once.", flush=True)

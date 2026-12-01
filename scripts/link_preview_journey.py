import json
import os
import subprocess
import sys
from pathlib import Path


ORIGIN = "http://127.0.0.2:8769"
TITLES = ["Peony", "Primrose", "Pansy", "Hyacinth"]


def configure():
    with open("/data/homeserver.yaml", "a") as out:
        out.write("\nurl_preview_enabled: true\nurl_preview_ip_range_blacklist: ['0.0.0.0/0', '::/0']\n"
                  "url_preview_ip_range_whitelist: ['127.0.0.2/32']\n")


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class Pages(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                title = TITLES[int(self.path[1:])]
            except (ValueError, IndexError):
                self.send_error(404)
                return
            with open("/tmp/preview-requests", "a") as out:
                print(self.path, file=out)
            body = ('<html><head><meta property="og:title" content="' + title
                    + '"><meta property="og:description" content="Botanical notes"></head></html>').encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    Path("/tmp/preview-requests").touch()
    HTTPServer(("127.0.0.2", 8769), Pages).serve_forever()


def run(app, other_device, until):
    def fetched():
        return subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"],
                                        "cat", "/tmp/preview-requests"], text=True).splitlines()
    def preferences(device):
        device.open_settings()
        device.press_button("Preferences")
    def closed(device, label):
        until(label + " hidden", lambda: label not in [w["text"] for w in device.words(region=(440,1120))])
    def restart():
        app.xdo("key", "alt+F4")
        assert app.app.wait(timeout=15) == 0
        app.start()
        app.see("Encrypted")
    def send(text):
        x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
        app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1)
        app.xdo("type", text)
        app.press_button("Send message")
    def menu(device, word, left=440):
        bounds = device.see(word, left=left)
        device.xdo("mousemove", "--window", device.window, int(bounds["left"]) + 4, int(bounds["top"]) + 4, "click", 3)
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    peer = other_device()
    peer.sign_in("alice")
    if "Close" in json.loads(app.accessible_controls()):
        app.press_button("Close")
    send("Plant catalog " + " ".join(f"{ORIGIN}/{n}" for n in range(3)))
    app.see("catalog", left=440)
    preferences(app)
    assert fetched() == []
    app.press_button("Enable previews in encrypted rooms: off")
    app.press_button("Back to chat")
    app.see("Peony", left=440)
    app.see("Primrose", left=440)
    assert sorted(fetched()) == ["/0", "/1"]
    app.press_button("Show 1 more link previews")
    app.see("Pansy", left=440)
    app.press_button("Show fewer link previews")
    closed(app, "Pansy")
    restart()
    app.see("Primrose", left=440)
    closed(app, "Pansy")
    peer.see("catalog", left=440)
    closed(peer, "Primrose")
    app.press_button("Hide link previews for this message")
    closed(app, "Primrose")
    restart()
    closed(app, "Primrose")
    send("Another catalog entry " + ORIGIN + "/0")
    app.see("Peony", left=440)
    closed(app, "Primrose")
    preferences(peer)
    peer.press_button("Enable previews in encrypted rooms: off")
    peer.press_button("Back to chat")
    peer.see("Primrose", left=440)
    preferences(peer)
    peer.press_button("Use default encrypted previews")
    peer.press_button("Back to chat")
    menu(app, "Plant")
    app.press_button("Unhide preview")
    app.see("Primrose", left=440)
    print("PASS: hiding one message's cards survived restart. Another event with the same link kept its card; another device could see both cards on the hidden event. Unhide preview restored the group.", flush=True)
    preferences(app)
    app.press_button("Enable previews: on")
    app.press_button("Back to chat")
    closed(app, "Primrose")
    send("Fourth variety " + ORIGIN + "/3")
    app.see("Fourth", left=440)
    preferences(app)
    assert "/3" not in fetched()
    app.press_button("Use account preview setting")
    app.press_button("Back to chat")
    app.see("Hyacinth", left=440)
    print("PASS: an encrypted message made no preview request until enabled. The first two cards loaded, expanding fetched the third, and restart collapsed the group. A second device hid the cards. Disabling the parent stopped a new request until reset.", flush=True)
    from session_record_journey import account_data
    server, session = os.environ["CHATRIX_TEST_SERVER"], app.session()["session"]
    event = "org.matrix.preview_urls"
    account_data(server, session, event, {"disable":True, "garden":"Orchard"})
    closed(app, "Hyacinth")
    preferences(app)
    app.press_button("Enable previews: off")
    app.press_button("Back to chat")
    app.see("Hyacinth", left=440)
    preferences(app)
    app.press_button("Use default encrypted previews")
    app.press_button("Back to chat")
    closed(app, "Hyacinth")
    assert account_data(server, session, event) == {"disable":True, "garden":"Orchard"}
    print("PASS: the Matrix account opt-out hid the open card. A device override restored it. Resetting encrypted previews hid it again and preserved the account event.", flush=True)


if __name__ == "__main__":
    {"serve":serve, "configure":configure}[sys.argv[1]]()

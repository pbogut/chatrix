import json
import os
import subprocess
import sys
from pathlib import Path


ORIGIN = "http://127.0.0.2:8769"
TITLES = ["Peony", "Primrose", "Pansy", "Hyacinth", "Clematis", "Orchid", "Salvia", "Lupine"]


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


def explorer(app, key="urlPreviewsEnabled"):
    app.type_room_draft("/devtools")
    app.press_button("Send message")
    app.press_button("Settings explorer")
    app.press_button(key)
    app.button_bounds("Back to settings list")


def edit(app, scope, value):
    app.press_button("Edit " + scope)
    app.click("JSON", dy=34)
    app.xdo("key", "ctrl+a", "type", value)
    app.press_button("Save setting value")
    app.button_bounds("Edit " + scope)


def check_locked(app, until):
    explorer(app)
    for key in ("urlPreviewsEnabled", "urlPreviewsEnabled_e2ee"):
        if key.endswith("_e2ee"):
            app.press_button("Back to settings list")
            app.press_button(key)
        until("previews forced off", lambda: "Value: false" in json.loads(app.accessible_controls("--status")))
        assert not any(name.startswith("Edit ") for name in json.loads(app.accessible_controls()))
    app.press_button("Close")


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
    def compose(text):
        x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
        app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1)
        app.xdo("type", text)
    def send(text):
        compose(text)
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
    compose("Unsent " + ORIGIN + "/5")
    app.see("Unsent", left=440)
    closed(app, "Orchid")
    assert not fetched()
    app.xdo("key", "ctrl+a", "BackSpace")
    send("Plant catalog " + " ".join(f"{ORIGIN}/{n}" for n in range(3)))
    app.see("catalog", left=440)
    preferences(app)
    assert fetched() == []
    app.press_button("Enable previews in encrypted rooms: off")
    app.press_button("Back to chat")
    app.see("Peony", left=440)
    app.see("Primrose", left=440)
    assert sorted(fetched()) == ["/0", "/1"]
    compose("`" + ORIGIN + "/6` " + ORIGIN + "/5 " + ORIGIN + "/7")
    app.see("Orchid", left=440)
    assert "/6" not in fetched() and "/7" not in fetched()
    app.xdo("key", "ctrl+a", "BackSpace")
    closed(app, "Orchid")
    print("PASS: the encrypted composer made no request before opt-in. After opt-in it skipped a code span and showed Orchid before send without requesting the following URL. Clearing the draft removed the card.", flush=True)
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
    app.press_button("Enable previews on this device: on")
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
    extra = {"garden":{"name":"Orchard"}}
    account_data(server, session, event, extra)
    preferences(peer)
    peer.press_button("Enable previews for this account: on")
    peer.button_bounds("Restore default preview setting")
    peer.press_button("Back to chat")
    assert account_data(server, session, event) == {**extra, "disable":True}
    closed(app, "Hyacinth")
    explorer(app, "urlPreviewsEnabled_e2ee")
    assert "Edit Device" not in json.loads(app.accessible_controls())
    app.press_button("Close")
    preferences(app)
    app.press_button("Enable previews on this device: off")
    app.press_button("Back to chat")
    app.see("Hyacinth", left=440)
    preferences(app)
    app.button_bounds("Enable previews for this account: off")
    app.button_bounds("Enable previews on this device: on")
    app.press_button("Restore default preview setting")
    app.button_bounds("Enable previews for this account: on")
    assert account_data(server, session, event) == extra
    app.press_button("Enable previews for this account: on")
    app.button_bounds("Enable previews for this account: off")
    app.button_bounds("Enable previews on this device: on")
    print("PASS: an account opt-out on the second device hid the first device's card. Account reset preserved nested data and the first device's local override.", flush=True)
    app.press_button("Use default encrypted previews")
    app.press_button("Back to chat")
    closed(app, "Hyacinth")
    assert account_data(server, session, event) == {**extra, "disable":True}
    print("PASS: the Matrix account opt-out hid the open card. A device override restored it. Resetting encrypted previews hid it again and preserved the account event.", flush=True)
    for value in ("true", "null"):
        explorer(app, "urlPreviewsEnabled_e2ee")
        controls = json.loads(app.accessible_controls())
        assert {name for name in controls if name.startswith("Edit ")} == {"Edit Device"}
        edit(app, "Device", value)
        app.press_button("Close")
        if value == "true":
            app.see("Hyacinth", left=440)
        else:
            closed(app, "Hyacinth")
    print("PASS: the explorer locked encrypted previews while the parent was off. Only a device editor could enable the encrypted card and null hid it again.", flush=True)
    room_and_thread(app, peer, server, session, until)


def room_and_thread(app, peer, server, session, until):
    from urllib.parse import quote
    from urllib.request import Request, urlopen

    def room_setting(device, control):
        device.press_button("Open room settings")
        device.press_button(control)
        device.press_button("Back to chat")
    for device in (app, peer):
        device.click("DM", left=70, right=438)
    room = app.selected()
    assert room == peer.selected()
    endpoint = server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/send/m.room.message/"
    def post(key, body, root=None):
        content = {"msgtype":"m.text", "body":body}
        if root:
            content["m.relates_to"] = {"rel_type":"m.thread", "event_id":root, "m.in_reply_to":{"event_id":root}, "is_falling_back":True}
        with urlopen(Request(endpoint + key, json.dumps(content).encode(), {"Content-Type":"application/json",
                             "Authorization":"Bearer " + session["access_token"]}, method="PUT")) as response:
            return json.load(response)["event_id"]
    root = post("bulbs", "Bulbs " + ORIGIN + "/3")
    post("shoots", "Shoots " + ORIGIN + "/0", root)
    app.see("Hyacinth", left=440)
    room_setting(app, "Link previews in this room on this device: on")
    until("room override hid card", lambda: "Hyacinth" not in [w["text"] for w in app.words(region=(440,1120))])
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Bulbs", left=440)
    assert "Hyacinth" not in [w["text"] for w in app.words(region=(440,1120))]
    room_setting(peer, "Link previews in this room on this device: off")
    peer.see("Hyacinth", left=440)
    explorer(peer)
    assert {name for name in json.loads(peer.accessible_controls()) if name.startswith("Edit ")} == {
        "Edit Device", "Edit Room on this device", "Edit Account"}
    assert {"Value: false", "Value in this room: true"} <= set(json.loads(peer.accessible_controls("--status")))
    edit(peer, "Room on this device", "null")
    peer.press_button("Close")
    until("reset room previews", lambda: "Hyacinth" not in [w["text"] for w in peer.words(region=(440,1120))])
    explorer(peer)
    edit(peer, "Device", "true")
    edit(peer, "Room on this device", "false")
    assert {"Value: true", "Value in this room: false"} <= set(json.loads(peer.accessible_controls("--status")))
    edit(peer, "Room on this device", "null")
    peer.press_button("Close")
    peer.see("Hyacinth", left=440)
    print("PASS: the explorer showed separate global and room preview values. Room-device overrides won in both directions. Null restored the next level and updated the open card.", flush=True)
    room_setting(app, "Use my link preview preference")
    app.see("Hyacinth", left=440)
    x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
    app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1, "type", ORIGIN + "/5")
    app.see("Orchid", left=440)
    app.open_room_threads()
    app.click("Bulbs", left=800)
    app.see("Peony", left=800)
    app.type_message(ORIGIN + "/7", left=800)
    app.see("Lupine", left=800)
    app.see("Orchid", left=440, right=800)
    app.xdo("key", "ctrl+a", "BackSpace")
    until("thread draft preview cleared", lambda: "Lupine" not in [w["text"] for w in app.words(region=(800,1120))])
    app.see("Orchid", left=440, right=800)
    print("PASS: the DM draft showed Orchid beside the thread draft's Lupine. Clearing the thread kept the DM card.", flush=True)
    # The thread root also has a card. Target the reply's control by position.
    p = app.see("Peony", left=800)
    hides = [w for w in app.words(region=(800,1120)) if w["text"].lower() == "hide" and int(w["top"]) > int(p["top"])]
    badge = min(hides, key=lambda w: int(w["top"]))
    app.xdo("mousemove", "--window", app.window, int(badge["left"])+3, int(badge["top"])+4, "click", 1)
    until("only the thread reply's preview hidden", lambda: "Peony" not in [w["text"] for w in app.words(region=(800,1120))])
    app.see("Hyacinth", left=800)
    p = app.see("Shoots", left=800)
    app.xdo("mousemove", "--window", app.window, int(p["left"])+4, int(p["top"])+4, "click", 3)
    app.press_button("Unhide preview")
    app.see("Peony", left=800)
    print("PASS: the DM override survived restart. On another device a room override enabled previews despite the account opt-out. Reset restored the first device's preference. Hiding and unhiding a thread reply left the root's card visible.", flush=True)
    for device in (peer, app):
        device.xdo("key", "alt+F4")
        assert device.app.wait(timeout=15) == 0
    (app.config / "config.json").write_text(json.dumps({"setting_defaults":{"UIFeature.urlPreviews":False}}))
    app.start()
    app.see("Bulbs", left=440)
    post("vines", "Vines " + ORIGIN + "/4")
    app.see("Vines", left=440)
    app.open_settings()
    app.press_button("Preferences")
    assert not any(name.startswith("Enable previews") for name in json.loads(app.accessible_controls()))
    app.press_button("Back to chat")
    app.press_button("Open room settings")
    assert not any("Link previews in this room" in name for name in json.loads(app.accessible_controls()))
    app.press_button("Back to chat")
    app.type_room_draft("x")
    app.xdo("key", "ctrl+a", "BackSpace")
    check_locked(app, until)
    requests = subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"],
                                        "cat", "/tmp/preview-requests"], text=True).splitlines()
    assert "/4" not in requests
    print("PASS: disabling UIFeature.urlPreviews removed the device and room controls despite saved preferences. The new message remained visible without a request for its URL.", flush=True)


def server_disabled(app, server, until):
    from urllib.request import Request, urlopen
    app.sign_in()
    if "Dismiss sections announcement" in json.loads(app.accessible_controls()):
        app.press_button("Dismiss sections announcement")
    app.click("DM", left=70, right=438)
    session = app.session()["session"]
    headers = {"Authorization":"Bearer " + session["access_token"]}
    with urlopen(Request(server + "/_matrix/client/v3/capabilities", headers=headers)) as response:
        capabilities = json.load(response)["capabilities"]
    assert capabilities["m.preview_url"] == {"enabled":False} and "io.element.msc4452.preview_url" not in capabilities
    app.open_settings()
    app.press_button("Preferences")
    until("preview controls disabled by homeserver", lambda: not any(
        name.startswith("Enable previews") for name in json.loads(app.accessible_controls())))
    app.press_button("Back to chat")
    x, y, _, h = json.loads(app.accessible_controls("--bounds", "Send message"))
    app.xdo("mousemove", "--window", app.window, x - 40, y + h // 2, "click", 1)
    app.xdo("type", "Anemone https://anemone.invalid/flowers")
    app.press_button("Send message")
    app.see("Anemone", left=440)
    app.press_button("Open room settings")
    assert not any("Link previews in this room" in name for name in json.loads(app.accessible_controls()))
    app.press_button("Back to chat")
    check_locked(app, until)
    logs = subprocess.run(["docker", "logs", os.environ["CHATRIX_TEST_CONTAINER"]], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
    assert "GET /_matrix/client/v3/capabilities" in logs and "/media/preview_url" not in logs and "/v3/preview_url" not in logs
    print("PASS: Synapse advertised only the stable m.preview_url opt-out. The room still showed the message. No settings offered previews and Synapse recorded no preview request.", flush=True)


if __name__ == "__main__":
    {"serve":serve, "configure":configure}[sys.argv[1]]()

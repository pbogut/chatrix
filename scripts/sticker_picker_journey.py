"""Install a picker from a composer, cancel it, and send room and thread stickers."""
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen

from session_record_journey import account_data


MANAGER = """<body><button style="width:220px;height:80px" onclick="install()">Add garden stickers</button>
<script>
function install() {
  parent.postMessage({action:"set_widget", request_id:1, room_id:null, userWidget:true,
    widget_id:"garden-picker", type:"m.stickerpicker", name:"Garden stickers", url:location.origin + "/picker"}, "*");
}
addEventListener("message", e => {
  if (e.source === parent && e.data?.request_id === 1 && e.data.response?.success)
    parent.postMessage({action:"close_scalar"}, "*");
});
</script>"""

PICKER = """<body><button disabled style="width:220px;height:80px" onclick="send()">Choose FLOWER</button>
<script>
const widgetId = new URLSearchParams(location.search).get("widgetId");
addEventListener("message", e => {
  const m = e.data;
  if (e.source !== parent || m.widgetId !== widgetId || m.api !== "toWidget" || m.response) return;
  parent.postMessage({...m, response:m.action === "capabilities" ? {capabilities:["m.sticker"]} : {}}, "*");
  if (m.action === "notify_capabilities" && m.data.approved.includes("m.sticker")) {
    document.querySelector("button").disabled = false;
    document.body.style.background = "#619a51";
  }
});
function send() {
  parent.postMessage({api:"fromWidget", widgetId, action:"m.sticker", requestId:"choose", data:{
    description:"FLOWER", content:{url:MEDIA, info:{w:64,h:64,mimetype:"image/png"}}
  }}, "*");
}
</script>"""


def run(app, peer, server, until):
    peer.sign_in()
    app.click("DM", left=70, right=438)
    app.type_message("Sorrel")
    session = app.session()["session"]
    room = app.selected()
    def api(device, path, body=None):
        req = Request(server + "/_matrix/client/v3/" + path,
                      None if body is None else json.dumps(body).encode(),
                      {"Authorization":"Bearer " + device.session()["session"]["access_token"],
                       "Content-Type":"application/json"}, method="GET" if body is None else "PUT")
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    prefix = "rooms/" + quote(room, safe="") + "/"
    root = api(peer, prefix + "send/m.room.message/root", {"msgtype":"m.text", "body":"Beech"})["event_id"]
    relation = {"rel_type":"m.thread", "event_id":root, "is_falling_back":True, "m.in_reply_to":{"event_id":root}}
    api(peer, prefix + "send/m.room.message/reply", {"msgtype":"m.text", "body":"Branch", "m.relates_to":relation})
    color = (189, 71, 139)
    sample = subprocess.check_output(["convert", "-size", "64x64", "xc:#bd478b", "png:-"])
    with urlopen(Request(server + "/_matrix/media/v3/upload", sample, {
        "Authorization":"Bearer " + session["access_token"], "Content-Type":"image/png"})) as response:
        media = json.load(response)["content_uri"]
    def stickers():
        return [e["content"] for e in api(peer, prefix + "messages?dir=b&limit=25")["chunk"] if e["type"] == "m.sticker"]
    def viewer():
        return app.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix widget", check=False).stdout.strip()
    flower = "Hibiscus"
    screens, loads = [], []
    class Garden(BaseHTTPRequestHandler):
        def reply(self, body, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.end_headers()
            self.wfile.write(body.encode())
        def do_POST(self):
            assert urlsplit(self.path).path == "/api/register"
            self.rfile.read(int(self.headers["Content-Length"]))
            self.reply('{"scalar_token":"garden"}', "application/json")
        def do_GET(self):
            route = urlsplit(self.path)
            if route.path == "/api/account":
                self.reply(json.dumps({"user_id":session["user_id"]}), "application/json")
            elif route.path == "/ui":
                screens.append(parse_qs(route.query))
                self.reply(MANAGER, "text/html")
            elif route.path == "/picker":
                loads.append(parse_qs(route.query))
                self.reply(PICKER.replace("FLOWER", flower).replace("MEDIA", json.dumps(media)), "text/html")
            else:
                self.send_error(404)
        def log_message(self, *args):
            pass
    with ThreadingHTTPServer(("127.0.0.1", 0), Garden) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{service.server_port}"
            manager = {"id":"garden", "content":{"type":"m.integration_manager","url":base+"/ui","data":{"api_url":base+"/api"}}}
            account_data(server, session, "m.widgets", {"garden":manager})
            api(peer, prefix + "send/m.room.message/ready", {"msgtype":"m.text", "body":"Rosemary"})
            app.see("Rosemary", left=440)
            app.press_button("Room info")
            app.press_button("Threads")
            app.click("Beech", left=800)
            app.type_message("Thyme", left=800)
            app.xdo("key", "ctrl+semicolon")
            app.press_button("Add some now")
            app.press_button("Connect to manager")
            window = until("sticker installation screen", lambda: screens and viewer())
            assert screens[0]["screen"] == ["type_m.stickerpicker"] and screens[0]["room_id"] == [room]
            app.xdo("mousemove", "--window", window, 95, 44, "click", 1)
            until("picker installed and manager closed", lambda: "garden-picker" in account_data(server, session, "m.widgets") and not viewer())
            assert not loads and not stickers()
            app.composer_menu(thread=True)
            app.press_button("Thread stickers")
            app.press_button("Cancel")
            assert not loads
            for entry, name in (("Thread stickers", "Hibiscus"), ("Stickers", "Marigold")):
                flower = name
                app.composer_menu(thread=entry == "Thread stickers")
                app.press_button(entry)
                app.press_button("Choose a sticker")
                window = until("picker displayed", viewer)
                def ready():
                    pixels = subprocess.check_output(["import", "-window", window, "-depth", "8", "rgb:-"], env=app.env)
                    return pixels.count(bytes.fromhex("619a51")) > 10000
                until("picker received its sticker permission", ready)
                app.xdo("mousemove", "--window", window, 95, 44, "click", 1)
                until("picker closed after sending", lambda: not viewer())
                received = until("recipient received " + name, lambda: next((s for s in stickers() if s["body"] == name), None))
                assert received["url"] == media and received.get("m.relates_to") == (relation if entry == "Thread stickers" else None)
            thread_area = "320x600+800+70"
            room_area = "360x600+440+70"
            def sticker_visible(area):
                return 3950 <= app.color_area(color, area) <= 64 * 64
            until("one 64 px sticker in each conversation", lambda: sticker_visible(thread_area) and sticker_visible(room_area))
            app.press_button("Room Options")
            app.press_button("Show message previews: off")
            until("room sticker description in the sidebar", lambda:
                  any(w["text"] == "Marigold" for w in app.words(enlarged=True, region=(68, 438))))
            print("PASS: the room list showed Marigold while the timeline displayed the sticker image.", flush=True)
            pixels = subprocess.check_output(["import", "-window", app.window, "-crop", thread_area, "-depth", "8", "rgb:-"], env=app.env)
            y, x = divmod(pixels.index(bytes(color) * 4) // 3, 320)
            app.media_tool(800 + x + 3, 70 + y + 3, "Download", thread=True)
            saved = app.data.parent / "Hibiscus.png"
            app.pick_file(saved, save=True)
            until("saved original thread sticker", lambda: saved.exists() and saved.read_bytes() == sample)
            print("PASS: the thread sticker toolbar saved the original PNG byte for byte.", flush=True)
            # The download toolbar can cover the top edge of the sticker.
            app.xdo("mousemove", "--window", app.window, 1, 1)
            until("download toolbar closed", lambda: "Options" not in json.loads(app.accessible_controls()))
            pixels = subprocess.check_output(["import", "-window", app.window, "-crop", thread_area, "-depth", "8", "rgb:-"], env=app.env)
            y, x = divmod(pixels.index(bytes(color) * 4) // 3, 320)
            app.xdo("mousemove", "--window", app.window, 800 + x + 24, 70 + y + 40, "click", 3)
            app.press_button("Hide preview")
            app.see("Hibiscus", left=800)
            assert app.color_area(color, thread_area) == 0 and sticker_visible(room_area)
            label = app.see("Hibiscus", left=800)
            app.xdo("mousemove", "--window", app.window, int(label["left"]) + 4, int(label["top"]) + 4, "click", 3)
            app.press_button("Use room setting")
            until("restored thread sticker", lambda: sticker_visible(thread_area))
            assert len(stickers()) == 2 and all(q["widgetId"] == ["garden-picker"] for q in loads)
            app.see("Thyme", left=800)
            app.see("Sorrel", left=440, right=800)
            print("PASS: Ctrl+semicolon opened the empty thread picker. The manager installed the picker without loading it. Cancel made no request. The recipient received Hibiscus in the thread and Marigold in the room as m.sticker; both composer drafts survived.", flush=True)
            print("PASS: the room and thread each displayed one 64 px sticker. Hiding the thread preview showed Hibiscus and kept the room image visible. Resetting that event restored the thread image.", flush=True)
            picker = account_data(server, app.session()["session"], "m.widgets")["garden-picker"]
            account_data(server, peer.session()["session"], "m.widgets", {"garden-picker":picker})
            peer.click("DM", left=70, right=438)
            until("Bob opened the DM", lambda: peer.selected() == room)
            peer.type_message("Parsley")
            peer.see("Parsley", left=440)
            powers = prefix + "state/m.room.power_levels"
            original = api(app, powers)
            restricted = {**original, "events":{**original["events"], "m.room.message":50}}
            def peer_viewer():
                return peer.run("xdotool", "search", "--onlyvisible", "--name", "^Chatrix widget", check=False).stdout.strip()
            for load in (False, True):
                peer.composer_menu()
                peer.press_button("Stickers")
                peer.button_bounds("Choose a sticker")
                if load:
                    peer.press_button("Choose a sticker")
                    until("Bob opened the live picker", peer_viewer)
                api(app, powers, restricted)
                until("posting restriction closed the picker", lambda: not peer_viewer()
                      and "You do not have permission to post to this room" in json.loads(peer.accessible_controls("--status")))
                assert "Choose a sticker" not in json.loads(peer.accessible_controls())
                api(app, powers, original)
                peer.see("Parsley", left=440)
                assert len(stickers()) == 2
            print("PASS: revoking posting permission closed both the sticker review and the live picker. Bob kept Parsley and sent no sticker.", flush=True)
            # The DM still accepts text but not stickers. This exercises the
            # event-type check after choosing an otherwise writable chat.
            api(app, powers, {**original, "events":{**original["events"], "m.sticker":50}})
            api(app, prefix + "send/m.room.message/restricted", {"msgtype":"m.text", "body":"Foxglove"})
            peer.see("Foxglove", left=440)
            announcement = "Dismiss sections announcement"
            peer.button_bounds(announcement)
            area = "680x590+440+64"
            pixels = subprocess.check_output(["import", "-window", peer.window, "-crop", area,
                                              "-depth", "8", "rgb:-"], env=peer.env)
            y, x = divmod(pixels.index(bytes(color) * 4) // 3, 680)
            peer.xdo("mousemove", "--window", peer.window, 440 + x + 24, 64 + y + 32, "click", 3)
            peer.press_button("Forward")
            peer.button_bounds("Close Forward")
            peer.xdo("mousemove", "--window", peer.window, 20, 350)
            until("64 px sticker in Forward", lambda: peer.color_area(color, "520x180+300+148") >= 4000)
            assert announcement not in json.loads(peer.accessible_controls())
            peer.run("import", "-window", peer.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/forward-sticker.png")
            peer.press_button("Send: Workshop DM")
            peer.button_bounds("Retry: Workshop DM")
            assert "your role cannot send to this room" in peer.accessible_controls("--status")
            peer.button_bounds("Send: Encrypted workshop")
            assert len(stickers()) == 2
            api(app, powers, original)
            api(app, prefix + "state/m.room.name", {"name":"Heather"})
            peer.press_button("Retry: Heather")
            peer.button_bounds("Queued: Heather")
            until("one forwarded sticker", lambda: len(stickers()) == 3)
            assert stickers()[0]["body"] == "Marigold" and stickers()[0]["url"] == media
            peer.xdo("key", "Escape")
            until("closed Forward", lambda: "Close Forward" not in json.loads(peer.accessible_controls()))
            peer.button_bounds(announcement)
            peer.see("Parsley", left=440)
            print("PASS: restricting stickers left text enabled. Only the DM showed Retry. After restoration Bob forwarded Marigold once and kept Parsley.", flush=True)
        finally:
            service.shutdown()
            thread.join()

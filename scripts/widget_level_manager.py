"""A local integration manager for testing room widget edits in both clients."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

from integration_provisioning_journey import verify_proof
from session_record_journey import account_data


PAGE = """<button style="width:160px;height:80px" onclick="update()">Update</button>
<button style="width:160px;height:80px" onclick="parent.postMessage({action:'close_scalar'}, '*')">Close</button>
<output></output>
<script>
const room_id = new URLSearchParams(location.search).get("room_id");
if (location.protocol === "http:") fetch("/ready");
let next = 0;
function ask(action, fields) {
    const request_id = ++next;
    return new Promise(resolve => {
        function reply(event) {
            if (event.source !== parent || event.data?.request_id !== request_id || !("response" in event.data)) return;
            removeEventListener("message", reply);
            resolve(event.data.response);
        }
        addEventListener("message", reply);
        parent.postMessage({action, request_id, room_id, ...fields}, "*");
    });
}
async function update() {
    const allowed = await ask("can_send_event", {event_type:"im.vector.modular.widgets", is_state:true});
    const saved = await ask("set_widget", {widget_id:"garden", ...CONTENT});
    const result = allowed === true && saved?.success ? "Saved" :
        allowed === true && saved?.error?.message?.includes("widget changed") ? "Stale" :
        allowed?.error?.message && saved?.error?.message ? "Denied" : "Inconsistent";
    document.querySelector("output").textContent = result;
    if (location.protocol === "http:") await fetch("/result", {method:"POST", body:result});
}
</script>"""


def element_manager(page, card, room, content):
    def manager(route):
        url = urlsplit(route.request.url)
        if url.path == "/register":
            route.fulfill(json={"scalar_token": "garden"})
        elif url.path == "/account":
            route.fulfill(json={"user_id": "@bob:chatrix.test"})
        else:
            assert parse_qs(url.query)["room_id"] == [room]
            route.fulfill(content_type="text/html", body=PAGE.replace("CONTENT", json.dumps(content)))

    page.context.route("https://manager.example/**", manager)
    card.get_by_role("button", name="Add extensions", exact=True).click()
    frame = page.frame_locator("iframe[title='Integration manager']")
    expect(frame.get_by_text("Update", exact=True)).to_be_visible()
    return frame


def chatrix_manager(bob, server, member, room, until):
    results = []
    ready = Event()

    class Manager(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, kind="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.end_headers()
            self.wfile.write(body.encode())

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/result":
                results.append(body.decode())
                self.reply("{}")
            else:
                assert verify_proof(server, json.loads(body))["sub"] == member["user_id"]
                self.reply(json.dumps({"scalar_token": "garden"}))

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/account":
                self.reply(json.dumps({"user_id": member["user_id"]}))
            elif url.path == "/ready":
                ready.set()
                self.reply("{}")
            else:
                query = parse_qs(url.query)
                assert query["room_id"] == [room] and query["integ_id"] == ["garden"]
                self.reply(PAGE.replace("CONTENT", json.dumps(updated)), "text/html")

    service = bob.cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Manager))
    Thread(target=service.serve_forever, daemon=True).start()
    bob.cleanup.callback(service.shutdown)
    base = f"http://127.0.0.1:{service.server_port}"
    manager = {"type": "m.integration_manager", "url": base + "/ui", "data": {"api_url": base}}
    account_data(server, member, "m.widgets", {"garden-manager": {"id": "garden-manager", "content": manager}})
    updated = {"type": "m.custom", "url": base + "/mint", "name": "Mint", "data": {"revision": 3}}

    def viewer():
        return bob.run("xdotool", "search", "--onlyvisible", "--name", "Chatrix widget.*Integration manager",
                       check=False).stdout.strip()

    def click(x):
        window = until("manager window", viewer)
        bob.xdo("windowactivate", "--sync", window, "mousemove", "--window", window, x, 45, "click", 1)

    def update(expected):
        click(75)
        until("manager update reply", lambda: results)
        actual = results.pop(0)
        assert actual == expected, actual

    def close():
        click(230)
        until("manager closed", lambda: not viewer())

    return updated, ready, update, close

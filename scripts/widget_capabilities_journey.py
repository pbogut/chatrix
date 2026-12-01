"""Negotiate room event permissions and OpenID with the actual widget window."""
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen


PAGE = """<body><h1>Garden permissions</h1><script>
const params = new URLSearchParams(location.search);
const widgetId = params.get("id"), room = params.get("room");
const caps = ["m.text", "m.notice"].map(type => "org.matrix.msc2762.send.event:m.room.message#" + type);
const name = WORD;
let next = 0;
const pending = new Map();
function ask(action, data) {
  const requestId = String(++next);
  return new Promise(resolve => {
    pending.set(requestId, resolve);
    parent.postMessage({api:"fromWidget", widgetId, action, requestId, data}, "*");
  });
}
function report(data) { return fetch("/results", {method:"POST", body:JSON.stringify(data)}); }
async function exercise(approved) {
  const send = (target, type, body) => ask("send_event", {room_id:target, type:"m.room.message", content:{msgtype:type, body}});
  const text = await send(room, "m.text", name);
  const notice = await send(room, "m.notice", "Denied " + name);
  const elsewhere = await send("!elsewhere:chatrix.test", "m.text", "Other " + name);
  await report({approved, text, notice, elsewhere});
  await ask("get_openid", {});
}
addEventListener("message", e => {
  if (e.source !== parent || e.data?.widgetId !== widgetId) return;
  const msg = e.data;
  if (msg.api === "fromWidget" && msg.response) {
    pending.get(msg.requestId)?.(msg.response);
    pending.delete(msg.requestId);
  } else if (msg.api === "toWidget" && !msg.response) {
    parent.postMessage({...msg, response: msg.action === "capabilities" ? {capabilities:caps} : {}}, "*");
    if (msg.action === "notify_capabilities") exercise(msg.data.approved);
    if (msg.action === "openid_credentials") report({identity:msg.data});
  }
});
</script>"""


def run(owner, member, room, api, until):
    results = []
    user = member.session()["session"]["user_id"]
    def token_count():
        return int(subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import sqlite3,sys; print(sqlite3.connect('/data/homeserver.db').execute("
            "'SELECT COUNT(*) FROM open_id_tokens WHERE user_id = ?', (sys.argv[1],)).fetchone()[0])", user]))
    before = token_count()
    word = "Hellebore"
    class Garden(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE.replace("WORD", json.dumps(word)).encode())
        def do_POST(self):
            assert self.path == "/results"
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if token := body.get("identity", {}).pop("access_token", None):
                endpoint = os.environ["CHATRIX_TEST_SERVER"] + "/_matrix/federation/v1/openid/userinfo?"
                with urlopen(endpoint + urlencode({"access_token":token}), timeout=8) as response:
                    body["sub"] = json.load(response)["sub"]
            results.append(body)
            self.send_response(200)
            self.end_headers()
        def log_message(self, *args):
            pass

    text = "Send events: m.room.message#m.text · selected"
    notice = "Send events: m.room.message#m.notice · selected"
    def buttons():
        return json.loads(member.accessible_controls())
    def restart():
        member.xdo("windowactivate", "--sync", member.window, "key", "alt+F4")
        assert member.app.wait(timeout=15) == 0
        member.start()
    def choice(text_allowed):
        until("widget received both send results", lambda: results)
        expected = ["org.matrix.msc2762.send.event:m.room.message#m.text"] if text_allowed else []
        assert results[0]["approved"] == expected, results
        assert results[0]["notice"]["error"]["message"] and results[0]["elsewhere"]["error"]["message"]
        if text_allowed:
            assert results[0]["text"]["event_id"] and results[0]["text"]["room_id"] == owner.selected()
            owner.see(word)
        else:
            assert results[0]["text"]["error"]["message"]
    def identity(state):
        until("widget received its OpenID decision", lambda: len(results) >= 2)
        assert results[1]["identity"]["state"] == state
        assert results[1].get("sub") == (user if state == "allowed" else None)

    if "Minimise" in json.loads(owner.accessible_controls()):
        owner.press_button("Minimise")
    with ThreadingHTTPServer(("127.0.0.1", 0), Garden) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            for attempt, (id, name) in enumerate([("seed", "Seed"), ("seed", "Seed"), ("bulb", "Bulb"), ("bulb", "Bulb")]):
                results.clear()
                word = ["Hellebore", "Hibiscus", "Wisteria", "Primrose"][attempt]
                if attempt in (0, 2):
                    api(owner, f"rooms/{room}/state/im.vector.modular.widgets/{id}", {
                        "type":"m.custom", "name":name,
                        "url":f"http://127.0.0.1:{service.server_port}/{id}?room=$matrix_room_id&id=$matrix_widget_id"})
                    if "Back to Extensions" in buttons():
                        member.press_button("Back to Extensions")
                    member.press_button("Open " + name + " " + id)
                else:
                    restart()
                member.press_button("Load widget: " + name)
                if attempt in (0, 2):
                    member.press_button("Continue")
                until("widget capability checklist", lambda: notice in buttons())
                assert (text in buttons()) == (attempt != 1)
                if attempt in (0, 2):
                    member.press_button(notice)
                    if attempt == 2:
                        member.press_button("Remember my selection for this widget: on")
                    member.press_button("Approve")
                else:
                    member.press_button("Decline all")
                choice(attempt != 3)
                if attempt == 0:
                    member.press_button("Remember this: off")
                    member.press_button("Cancel")
                elif attempt in (2, 3):
                    until("OpenID has a separate prompt", lambda: "Remember this: off" in buttons())
                    member.press_button("Continue" if attempt == 2 else "Cancel")
                identity("allowed" if attempt == 2 else "blocked")
                assert token_count() == before + (1 if attempt >= 2 else 0)
            member.press_button("Revoke permissions: Bulb bulb")
            member.see("Dahlia", left=440)
            print("PASS: the peer decrypted each approved text. The widget received errors for a deselected notice and another room. Restart restored the approved type and the separate OpenID denial. A different template prompted again; its one approved token verified at Synapse. Declining all in a fresh instance sent no message and issued no token.", flush=True)
        finally:
            service.shutdown()
            thread.join()

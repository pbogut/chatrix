"""Negotiate room event permissions and OpenID with the actual widget window."""
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import urlopen


PAGE = """<body><h1>Garden permissions</h1><script>
const params = new URLSearchParams(location.search);
const widgetId = params.get("id"), room = params.get("room");
const caps = widgetId === "iris" ? ["m.capability.screenshot"] :
  ["m.text", "m.notice"].map(type => "org.matrix.msc2762.send.event:m.room.message#" + type);
let screenshots = 0;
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
    if (msg.action === "screenshot") {
      const canvas = document.createElement("canvas");
      canvas.width = 180; canvas.height = 85;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#349b73"; ctx.fillRect(0,0,180,85);
      canvas.toBlob(async blob => {
        const request = ++screenshots;
        if (request === 2) await fetch("/hold-screenshot");
        parent.postMessage({...msg, response:{screenshot:request === 1 ? "invalid" : blob}}, "*");
      });
      return;
    }
    parent.postMessage({...msg, response: msg.action === "capabilities" ? {capabilities:caps} : {}}, "*");
    if (msg.action === "notify_capabilities") {
      if (widgetId === "iris") report({approved:msg.data.approved});
      else exercise(msg.data.approved);
    }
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
    requested, release = Event(), Event()
    class Garden(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/hold-screenshot":
                requested.set()
                release.wait(timeout=14)
                self.send_response(204)
                self.end_headers()
                return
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
            member.press_button("Widget options: Bulb")
            member.press_button("Revoke permissions")
            member.see("Dahlia", left=440)
            print("PASS: the peer decrypted each approved text. The widget received errors for a deselected notice and another room. Restart restored the approved type and the separate OpenID denial. A different template prompted again; its one approved token verified at Synapse. Declining all in a fresh instance sent no message and issued no token.", flush=True)
            member.xdo("windowactivate", "--sync", member.window)
            member.enable_device_tools()
            key = "enableWidgetScreenshots"
            title = "Enable widget screenshots on supported widgets"
            member.press_button("Quick settings")
            member.press_button("Developer tools")
            member.press_button(title + ": off")
            member.button_bounds(title + ": on")
            member.press_button("Close")
            assert not any(b.startswith("Take screenshot") for b in buttons())
            member.edit_setting(key, "Device", False, "false")
            restart()
            member.press_button("Back to Extensions")
            api(owner, f"rooms/{room}/state/im.vector.modular.widgets/iris", {
                "type":"m.custom", "name":"Iris",
                "url":f"http://127.0.0.1:{service.server_port}/iris?id=$matrix_widget_id"})
            member.press_button("Open Iris iris")
            results.clear()
            member.press_button("Load widget: Iris")
            member.press_button("Continue")
            until("widget received screenshot approval", lambda: results)
            assert results == [{"approved":["m.capability.screenshot"]}], results
            iris_options = "Widget options: Iris"
            take = "Take screenshot"
            def open_options(label=iris_options):
                member.press_button(label)
                member.button_bounds("Revoke permissions")
            def check_hidden():
                open_options()
                assert take not in buttons()
                member.press_button(iris_options)
            check_hidden()
            member.xdo("windowactivate", "--sync", member.window)
            member.edit_setting(key, "Device", None, "true")
            open_options()
            member.press_button(take)
            member.see("image", left=800)
            assert "Remove attachment" not in buttons()
            powers = f"rooms/{room}/state/m.room.power_levels"
            original = api(owner, powers)
            open_options()
            member.press_button(take)
            assert requested.wait(timeout=10)
            try:
                open_options()
                member.button_bounds(take)
                api(owner, powers, {**original, "events":{**original["events"], "m.room.encrypted":50}})
                until("read-only composer hid screenshot action", lambda: take not in buttons()
                      and "You do not have permission to post to this room" in json.loads(member.accessible_controls("--status")))
                member.press_button(iris_options)
            finally:
                release.set()
            member.see("changed", left=800)
            api(owner, powers, original)
            open_options()
            member.button_bounds(take)
            member.see("Dahlia", left=440)
            assert "Remove attachment" not in buttons()
            print("PASS: posting permission changed while Iris held the screenshot. The action disappeared, the late image was rejected and Dahlia returned without an attachment.", flush=True)
            member.press_button(take)
            member.button_bounds("Remove attachment")
            green = (52, 155, 115)
            until("green 180:85 thumbnail in the 26px composer slot",
                  lambda: member.color_area(green, "360x165+440+575") > 220)
            member.see("Dahlia", left=440)
            open_options()
            member.press_button(take)
            member.see("existing", left=800)
            member.press_button("Remove attachment")
            member.edit_setting(key, "Account", None, "false")
            check_hidden()
            member.edit_setting(key, "Device", True, "true")
            open_options()
            member.press_button(take)
            member.button_bounds("Remove attachment")
            assert owner.color_area(green) == 0
            open_options()
            member.press_button("Revoke permissions")
            until("revocation removed screenshot action", lambda: iris_options not in buttons())
            member.see("Dahlia", left=440)
            print("PASS: Iris negotiated screenshots. Device opt-out survived restart. Reset exposed the action. An invalid reply staged nothing, the green PNG appeared for review and another request kept the existing attachment. Account reset and revocation hid the action and kept Dahlia.", flush=True)
            member.press_button("Send message")
            until("peer decrypted the reviewed screenshot", lambda: owner.color_area(green) > 4000)
            owner.see("Dahlia", left=440)
            print("PASS: only Send delivered the widget image and Dahlia caption to the encrypted peer.", flush=True)
            permissions = member.data / member.session()["store"] / "widget-permissions.json"
            previous = json.loads(permissions.read_text())
            template = f"http://127.0.0.1:{service.server_port}/seed?room=$matrix_room_id&id=$matrix_widget_id"
            packed = quote(owner.selected() + "::" + template, safe="!~*'()")
            allow = {"allow":[packed], "deny":[]}
            deny = {"allow":[], "deny":[packed]}
            key = "widgetOpenIDPermissions"
            member.press_button("Quick settings")
            member.press_button("Developer tools")
            member.press_button("Settings explorer")
            member.press_button(key)
            member.button_bounds("Edit Device")
            assert "Value: " + json.dumps(deny, separators=(",", ":")) in json.loads(member.accessible_controls("--status"))
            member.press_button("Close")
            member.edit_device_only(key, allow, allow, {"allow":[packed], "deny":[packed]}, "duplicate")
            restart()
            member.press_button("Back to Extensions")
            member.press_button("Open Seed seed")
            for attempt, action in enumerate(("allowed", "blocked", "ask")):
                if attempt:
                    member.xdo("windowactivate", "--sync", member.window)
                    member.edit_device_only(key, deny if attempt == 1 else None,
                                            deny if attempt == 1 else {"allow":[], "deny":[]})
                word = ["Amaranth", "Hyacinth", "Chicory"][attempt]
                results.clear()
                member.press_button("Load widget: Seed")
                member.button_bounds(notice)
                assert text not in buttons()
                member.press_button("Decline all")
                choice(True)
                if action == "ask":
                    member.press_button("Cancel")
                identity("allowed" if action == "allowed" else "blocked")
                assert token_count() == before + 2
            after = json.loads(permissions.read_text())
            assert "open_id" not in after and after["capabilities"] == previous["capabilities"]
            print("PASS: the explorer showed Seed's remembered denial, rejected a duplicate key and allowed exactly one verified token after restart. Deny blocked it. Reset asked again and kept the separate message grant.", flush=True)
            member.xdo("windowactivate", "--sync", member.window)
            member.press_button("Back to Extensions")
            iris = api(owner, f"rooms/{room}/state/im.vector.modular.widgets/iris", {
                "type":"m.custom", "name":"Holly",
                "url":f"http://127.0.0.1:{service.server_port}/holly?id=$matrix_widget_id"})["event_id"]
            member.press_button("Open Holly iris")
            options = "Widget options: Holly"
            allowed = f"user/{quote(user, safe='')}/rooms/{room}/account_data/im.vector.setting.allowed_widgets"
            stored = api(member, allowed)
            original = {event:v for event, v in stored.items() if event.startswith("$")}
            assert original and stored["other.widget"] is True
            scopes = ("Your account in this room", "Room on this device")
            def approve(scope, value, effective, invalid=None):
                member.edit_setting("allowedWidgets", scopes[scope], value, {}, scopes, invalid, "expected",
                                    expected_room=effective)
            approve(1, {iris:True}, original, {"bad":True})
            assert api(member, allowed) == stored and options not in buttons()
            approve(0, None, {iris:True})
            assert api(member, allowed) == {"other.widget":True}
            member.button_bounds(options)
            restart()
            open_options(options)
            member.press_button(options)
            results.clear()
            member.press_button("Load widget: Holly")
            until("device approval loaded the reviewed widget", lambda: results)
            member.xdo("windowactivate", "--sync", member.window)
            assert api(member, allowed) == {"other.widget":True}
            approve(0, {iris:False}, {iris:False})
            until("account denial closed the loaded viewer", lambda: not member.run(
                "xdotool", "search", "--onlyvisible", "--name", "^Chatrix widget", check=False).stdout.strip())
            assert options not in buttons()
            approve(1, None, {iris:False})
            approve(0, None, {})
            member.press_button("Load widget: Holly")
            member.press_button("Cancel")
            assert api(member, allowed) == {"other.widget":True}
            print("PASS: room account approvals masked the local map. Reset kept unrelated data. A local grant loaded Holly after restart without syncing. Account denial closed the viewer. Clearing both maps restored the prompt.", flush=True)
        finally:
            service.shutdown()
            thread.join()

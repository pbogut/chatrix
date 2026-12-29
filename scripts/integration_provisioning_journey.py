"""Change Element's account provisioning preference from both clients."""
import json
import os
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from session_record_journey import account_data

MANAGER = "Enable the integration manager"


def interactive_manager(server, session, room):
    endpoint = server + "/_matrix/client/v3/rooms/" + quote(room, safe="") + "/joined_members"
    with urlopen(Request(endpoint, headers={"Authorization":"Bearer " + session["access_token"]})) as result:
        count = len(json.load(result)["joined"])
    return """<body style="background:#427cbb"><button style="width:160px;height:80px"
      onclick="parent.postMessage({action:'close_scalar'}, '*')">Close manager</button>
      <button style="width:160px;height:80px" onclick="change(false)">Install widgets</button>
       <button style="width:160px;height:80px" onclick="change(true)">Remove widgets</button>
       <div><button style="width:160px;height:70px" onclick="member('invite')">Invite Ivy</button>
       <button style="width:160px;height:70px" onclick="member('kick')">Remove Ivy</button>
       <button style="width:160px;height:70px" onclick="identity()">Verify identity</button></div>
       <div><button style="width:160px;height:70px" onclick="power(false)">Set bot role</button>
       <button style="width:160px;height:70px" onclick="power(true)">Change own role</button></div>
      <p>Garden integrations</p><output></output><script>
      const room = new URLSearchParams(location.search).get("room_id");
      let next = 0;
      function ask(action, fields = {}) {
        return new Promise(resolve => {
          const request_id = ++next;
          function reply(event) {
            if (event.source !== parent || event.data?.request_id !== request_id || !("response" in event.data)) return;
            removeEventListener("message", reply);
            resolve(event.data.response);
          }
          addEventListener("message", reply);
          parent.postMessage({action, request_id, room_id: room, ...fields}, "*");
        });
      }
      async function run() {
        const [count, encrypted, send, elsewhere] = await Promise.all([
          ask("get_membership_count"), ask("get_room_enc_state"),
          ask("can_send_event", {event_type:"m.room.message", is_state:false}),
          ask("get_membership_count", {room_id:"!unselected:chatrix.test"}),
        ]);
         if (count !== EXPECTED || encrypted !== true || send !== true || !elsewhere?.error?.message)
           throw Error(JSON.stringify({count, encrypted, send, elsewhere}));
        const [join, member, options, one, absent, none, forbidden, timeline] = await Promise.all([
          ask("join_rules_state"), ask("membership_state", {user_id:MATRIX_USER}), ask("bot_options", {user_id:MATRIX_USER}),
          ask("read_events", {type:"m.room.member", state_key:true, limit:1}),
          ask("read_events", {type:"m.room.member", state_key:"@nobody:chatrix.test"}),
          ask("read_events", {type:"m.room.member", state_key:true, limit:0}),
          ask("read_events", {type:"m.room.history_visibility", state_key:""}),
          ask("read_events", {type:"m.room.member"}),
        ]);
        if (!join?.join_rule || member.membership !== "join" || options !== null ||
            one.events.length !== 1 || one.events[0].type !== "m.room.member" || !one.events[0].event_id ||
            absent.events.length || none.events.length || !forbidden?.error?.message || !timeline?.error?.message)
          throw Error(JSON.stringify({join, member, options, one, absent, none, forbidden, timeline}));
        document.querySelector("output").textContent = "Room checks passed";
        document.body.style.background = "#37914a";
      }
       async function change(remove) {
        try {
          const personal = {userWidget:true, room_id:null, widget_id:"garden-picker", type:"m.stickerpicker",
            name:"Garden stickers", url:remove ? null : "https://widgets.example/stickers"};
          const shared = {widget_id:"garden-room", type:"m.custom", name:"Garden " + MATRIX_USER,
            url:remove ? null : "https://widgets.example/room", data:{garden:"shared"}};
          const saved = await ask("set_widget", personal);
          if (!saved?.success) throw Error(JSON.stringify(saved));
           const changed = await ask("set_widget", shared);
           const content = remove ? {} : {garden:MATRIX_USER};
           const installed = await ask("send_event", {type:"io.element.integrations.installations", state_key:"garden", content});
           const bot = await ask("set_bot_options", {user_id:"@ivy:chatrix.test", content});
           const plumbing = await ask("set_plumbing_state", {status:remove ? "disabled" : MATRIX_USER});
           const blocked = await ask("send_event", {type:"m.room.name", state_key:"", content:{name:"unexpected"}});
           const message = await ask("send_event", {type:"m.widgets", content:{}});
           if (!blocked?.error?.message || !message?.error?.message) throw Error("unexpected send permission");
           if (changed?.success) {
             if (installed.room_id !== room || !installed.event_id || !bot.success || !plumbing.success)
               throw Error(JSON.stringify({installed, bot, plumbing}));
           } else if (![installed, bot, plumbing].every(r => r?.error?.message)) throw Error("expected permission errors");
          const mine = await ask("get_widgets", {room_id:null});
          const all = await ask("get_widgets");
          const picker = mine.find(w => w.id === personal.widget_id);
          const widget = all.find(w => w.state_key === shared.widget_id);
          if (remove === Boolean(picker) || (!remove && picker.content.creatorUserId !== MATRIX_USER) ||
              mine.some(w => w.state_key === shared.widget_id)) throw Error("wrong personal widget list");
          if (changed?.success) {
            if (remove === Boolean(widget) || (!remove && widget.content.name !== shared.name)) throw Error("wrong room widget");
          } else if (!changed?.error?.message || !widget || widget.content.name === shared.name) throw Error("wrong denied update");
          document.querySelector("output").textContent = remove ? "Widgets removed" : "Widgets installed";
          document.body.style.background = remove ? "#c94c87" : changed.success ? "#ab74b2" : "#d9aa67";
        } catch (e) { document.querySelector("output").textContent = String(e); }
       }
       async function member(action) {
         const reply = await ask(action, {user_id:"@ivy:chatrix.test", reason:"The garden integration was removed"});
         document.querySelector("output").textContent = reply.success ? "Member updated" : reply.error.message;
         document.body.style.background = reply.success ? (action === "invite" ? "#619a51" : "#91569a") : "#b85c26";
       }
       async function identity() {
         const proof = await ask("get_open_id_token", {room_id:null});
         if (proof.error) {
           document.body.style.background = "#c2803e";
         } else if (proof.token_type === "Bearer" && proof.expires_in > 0) {
           const response = await fetch("/verify-identity", {method:"POST", body:JSON.stringify(proof)});
           if (response.ok && (await response.json()).sub === MATRIX_USER) {
             document.body.style.background = "#7291cc";
             document.querySelector("output").textContent = "Identity verified";
           }
         }
       }
       async function power(self) {
         const user_id = self ? MATRIX_USER : "@ivy:chatrix.test";
         const level = self ? 49 : MATRIX_USER.startsWith("@alice:") ? 5 : 7;
         const changed = await ask("set_bot_power", {user_id, level});
         if (!changed.success) {
           document.body.style.background = "#826737";
           return;
         }
         if (!self) {
           const kept = await ask("set_bot_power", {user_id, level:2, ignoreIfGreater:true});
           const invalid = await ask("set_bot_power", {user_id, level:-1});
           if (!kept.success || !invalid?.error?.message) throw Error("wrong bot power response");
         }
         document.body.style.background = self ? "#879399" : "#6e8c8a";
         document.querySelector("output").textContent = "Role saved";
       }
      run().catch(e => document.querySelector("output").textContent = String(e));
      </script>""".replace("EXPECTED", str(count)).replace("MATRIX_USER", json.dumps(session["user_id"]))


def discovered_login(member, server):
    class Discovery(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/.well-known/matrix/client":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"m.homeserver":{"base_url":server}, "m.integrations":{"managers":[
                {"ui_url":"https://unused.example"}, {"api_url":"https://fern.example/manager"},
                {"api_url":"https://later.example"},
            ]}}).encode())
    with ThreadingHTTPServer(("127.0.0.1", 0), Discovery) as discovery:
        thread = Thread(target=discovery.serve_forever, daemon=True)
        thread.start()
        try:
            member.login(server=f"http://127.0.0.1:{discovery.server_port}")
        finally:
            discovery.shutdown()
            thread.join()


def element(page, session):
    from playwright.sync_api import expect

    requests = []
    def manager(route):
        path = urlsplit(route.request.url).path
        requests.append(path)
        if path == "/register":
            route.fulfill(json={"scalar_token":"garden"})
        elif path == "/account":
            route.fulfill(json={"user_id":session["user_id"]})
        elif path == "/verify-identity":
            route.fulfill(json=verify_proof(os.environ["CHATRIX_TEST_SERVER"], route.request.post_data_json))
        else:
            query = parse_qs(urlsplit(route.request.url).query)
            assert query["room_id"] == [os.environ["CHATRIX_TEST_ROOM"]]
            route.fulfill(content_type="text/html", body=interactive_manager(
                os.environ["CHATRIX_TEST_SERVER"], session, query["room_id"][0]))
    page.context.route("https://manager.example/**", manager)
    later = page.get_by_role("button", name="Later", exact=True)
    page.add_locator_handler(later, lambda: later.click())
    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Security & Privacy", exact=True).first.click()
    expect(dialog.get_by_text("(manager.example)", exact=True).first).to_be_visible()
    toggle = dialog.get_by_role("switch", name="Enable the integration manager", exact=True)
    expect(toggle).to_be_checked()
    dialog.get_by_text("Enable the integration manager", exact=True).click()
    expect(toggle).not_to_be_checked()
    page.keyboard.press("Escape")
    info = page.get_by_text("Extensions", exact=True).first
    if not info.is_visible():
        page.get_by_role("button", name="Room info", exact=True).first.click()
    info.click()
    add = page.locator(".mx_ExtensionsCard").get_by_role("button", name="Add extensions", exact=True)
    add.click()
    disabled = page.locator(".mx_IntegrationsDisabledDialog")
    expect(disabled).to_be_visible()
    disabled.get_by_role("button", name="OK", exact=True).click()
    assert not requests, requests
    Path(os.environ["CHATRIX_DISABLED_CHECK"]).touch()
    for _ in range(300):
        if account_data(os.environ["CHATRIX_TEST_SERVER"], session, EVENT).get("enabled") is True:
            break
        time.sleep(.2)
    else:
        raise AssertionError("Chatrix did not enable the manager")
    add.click()
    expect(page.frame_locator("iframe[title='Integration manager']").get_by_text("Garden integrations")).to_be_visible(timeout=30000)
    assert "/register" in requests and "/account" in requests and "/ui" in requests
    frame = page.frame_locator("iframe[title='Integration manager']")
    expect(frame.get_by_text("Room checks passed")).to_be_visible()
    frame.get_by_role("button", name="Install widgets").click()
    expect(frame.get_by_text("Widgets installed")).to_be_visible(timeout=20000)
    frame.get_by_role("button", name="Invite Ivy").click()
    expect(frame.get_by_text("Member updated")).to_be_visible(timeout=20000)
    frame.get_by_role("button", name="Verify identity").click()
    expect(frame.get_by_text("Identity verified")).to_be_visible(timeout=20000)
    frame.get_by_role("button", name="Set bot role").click()
    expect(frame.get_by_text("Role saved")).to_be_visible(timeout=20000)
    frame.get_by_role("button", name="Close manager").click()
    expect(page.locator("iframe[title='Integration manager']")).to_have_count(0)
    print("PASS: Element's disabled dialog made no manager request. After Chatrix enabled provisioning, Element registered, checked the account and displayed the room's integration manager.", flush=True)


EVENT = "im.vector.setting.integration_provisioning"


def verify_proof(server, proof):
    with urlopen(server + "/_matrix/federation/v1/openid/userinfo?" + urlencode({"access_token":proof["access_token"]})) as result:
        return json.load(result)


def run(member, server, until, open_element, other_device):
    session = member.session()["session"]
    x, y, _, h = json.loads(member.accessible_controls("--bounds", "Send message"))
    member.xdo("mousemove", "--window", member.window, x - 40, y + h // 2, "click", 1, "type", "Dahlia")
    def privacy():
        member.xdo("key", "ctrl+comma")
        member.press_button("Security & Privacy")
    def restart():
        member.xdo("key", "alt+F4")
        assert member.app.wait(timeout=15) == 0
        member.start()
        member.see("Dahlia", left=440)
    def sees_host(device, host):
        # Tesseract sometimes drops thin full stops in the settings font.
        until(f"{device.name}: {host}", lambda: any(
            word["text"].strip("()").lower().replace(".", "") == host.replace(".", "")
            for word in device.words(enlarged=True)))
    privacy()
    member.switch_bounds(MANAGER, True)
    sees_host(member, "fern.example")
    def manager(key, ui, api):
        return {"id":key, "content":{"type":"m.integration_manager", "url":ui, "data":{"api_url":api}}}
    account_widgets = {
        "first":manager("Zebra", "https://willow.example", "https://willow.example"),
        "second":manager("apple", "https://manager.example/ui", "https://manager.example"),
        "empty":{"content":{"type":"m.integration_manager"}},
    }
    account_data(server, session, "m.widgets", account_widgets)
    sees_host(member, "manager.example")
    checked = member.data / "disabled-check"
    peer = open_element("--integration-provisioning", CHATRIX_DISABLED_CHECK=str(checked))
    def disabled():
        assert peer.poll() is None, "Element stopped before checking the disabled manager"
        return checked.exists()
    until("Element disabled the manager", disabled, timeout=90)
    member.switch_bounds(MANAGER, False)
    account_data(server, session, EVENT, {"enabled":False, "garden":{"preserve":True}})
    restart()
    privacy()
    sees_host(member, "manager.example")
    x, y, _, h = member.switch_bounds(MANAGER, False)
    member.xdo("mousemove", "--window", member.window, x + 18, y + h // 2, "click", 1)
    member.switch_bounds(MANAGER, True)
    until("Chatrix enabled provisioning", lambda: account_data(server, session, EVENT) == {"enabled":True, "garden":{"preserve":True}})
    assert peer.wait(timeout=55) == 0
    installed = account_data(server, session, "m.widgets")["garden-picker"]
    account_data(server, session, "m.widgets", {"garden-picker":installed})
    sees_host(member, "fern.example")
    member.press_button("Back to chat")
    member.see("Dahlia", left=440)
    member.enable_device_tools()
    def edit_manager(value, expected):
        member.edit_setting("integrationProvisioning", "Account", value, expected, editors=("Account",))
    edit_manager(False, "false")
    assert account_data(server, session, EVENT) == {"enabled":False, "garden":{"preserve":True}}
    restart()
    def add_extensions():
        member.press_button("Room info: Encrypted workshop")
        member.press_button("Extensions")
        member.press_button("Add extensions")
    add_extensions()
    member.see("disabled")
    member.press_button("OK")
    member.click("Close", left=800)
    account_data(server, session, EVENT, {"enabled":False, "garden":{"preserve":17}})
    edit_manager(None, "true")
    assert account_data(server, session, EVENT) == {"garden":{"preserve":17}}
    add_extensions()
    member.button_bounds("Connect to manager")
    member.press_button("Cancel")
    member.see("Dahlia", left=440)
    print("PASS: explorer opt-out blocked Add extensions across restart. Reset preserved the updated garden field and restored the connection prompt.", flush=True)
    config = member.config / "config.json"
    deployment = json.loads(config.read_text()) if config.exists() else {}
    deployment.setdefault("setting_defaults", {})["UIFeature.widgets"] = False
    config.write_text(json.dumps(deployment))
    restart()
    privacy()
    assert MANAGER not in json.loads(member.accessible_controls("--switches"))
    member.press_button("Back to chat")
    member.press_button("Quick settings")
    member.press_button("Developer tools")
    member.press_button("Settings explorer")
    member.press_button("integrationProvisioning")
    member.button_bounds("Back to settings list")
    assert "Edit Account" not in json.loads(member.accessible_controls())
    assert "Value: false" in json.loads(member.accessible_controls("--status"))
    member.press_button("Close")
    print("PASS: Chatrix restored Element's opt-out across restart, enabled the manager without replacing another account field and hid the control when widgets were disabled.", flush=True)
    other = other_device()
    other.sign_in()
    def inspect():
        other.xdo("key", "ctrl+comma")
        other.press_button("Security & Privacy")
    inspect()
    sees_host(other, "scalar.vector.im")
    for api_url, ui_url, expected in [
        ("https://api.example/api", "https://orchard.example/ui", "orchard.example"),
        (None, None, "configured"),
    ]:
        (other.config / "config.json").write_text(json.dumps({"integrations_rest_url":api_url, "integrations_ui_url":ui_url}))
        other.xdo("key", "alt+F4")
        assert other.app.wait(timeout=15) == 0
        other.start()
        other.see("Encrypted")
        inspect()
        sees_host(other, expected)
        if api_url:
            sees_host(other, "api.example")
    print("PASS: account widget IDs selected the same manager in Element and Chatrix. Removing the account entries restored homeserver discovery after its endpoint went offline. A different device displayed the deployment default, configured UI and API hosts, and explicit no-manager state.", flush=True)
    test_manager_window(other, server, until, session)


def test_manager_window(app, server, until, owner):
    session = app.session()["session"]
    app.press_button("Back to chat")
    app.press_button("Room info: Encrypted workshop")
    app.press_button("Extensions")
    app.press_button("Add extensions")
    app.see("allowed")
    app.press_button("OK")
    requests = []
    account_owner = "@someone:chatrix.test"
    screens = []
    room_id = app.selected()
    version = None
    agreements = []
    interactive = False
    translated = "https://terms.example/de/privacy"
    def policy_url():
        return "https://terms.example/use/" + version

    class Manager(BaseHTTPRequestHandler):
        def reply(self, body, content_type="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.end_headers()
            self.wfile.write(body.encode())
        def do_POST(self):
            path = urlsplit(self.path)
            if path.path == "/verify-identity":
                proof = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.reply(json.dumps(verify_proof(server, proof)))
                return
            if path.path == "/_matrix/integrations/v1/terms":
                assert self.headers["Authorization"] == "Bearer garden-ticket"
                accepted = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["user_accepts"]
                assert set(accepted) == {policy_url(), translated}
                agreements.append(accepted)
                self.reply("")
                return
            assert path.path == "/api/register" and parse_qs(path.query)["v"] == ["1.1"]
            token = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert verify_proof(server, token)["sub"] == session["user_id"]
            requests.append("register")
            self.reply(json.dumps({"scalar_token":"garden-ticket"}))
        def do_GET(self):
            path = urlsplit(self.path)
            query = parse_qs(path.query)
            if path.path == "/api/account":
                assert query == {"scalar_token":["garden-ticket"], "v":["1.1"]}
                requests.append("account")
                if version and not any(policy_url() in a for a in agreements):
                    self.reply(json.dumps({"errcode":"M_TERMS_NOT_SIGNED"}), status=403)
                else:
                    self.reply(json.dumps({"user_id":account_owner}))
            elif path.path == "/_matrix/integrations/v1/terms":
                self.reply(json.dumps({"policies":{
                    "privacy":{"version":"1", "de":{"name":"Datenschutz", "url":translated},
                               "en":{"name":"Privacy", "url":"https://terms.example/en/privacy"}},
                    "use":{"version":version, "en":{"name":"Garden rules", "url":policy_url()}},
                }}))
            else:
                assert path.path == "/ui" and query["scalar_token"] == ["garden-ticket"]
                assert query["room_id"] == [room_id] and query["room_name"] == ["Encrypted workshop"]
                requests.append("ui")
                screens.append(query)
                body = interactive_manager(server, session, room_id) if interactive else '<body style="background:#427cbb">Garden manager</body>'
                self.reply(body, "text/html")
        def log_message(self, *args):
            pass

    def viewer():
        return app.run("xdotool", "search", "--onlyvisible", "--name", "Chatrix widget.*Integration manager", check=False).stdout.strip()

    with ThreadingHTTPServer(("127.0.0.1", 0), Manager) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{service.server_port}"
            widget = {"id":"garden", "content":{"type":"m.integration_manager", "url":base+"/ui", "data":{"api_url":base+"/api"}}}
            account_data(server, session, "m.widgets", {"garden":widget})
            account_data(server, session, EVENT, {"enabled":False})
            app.type_room_draft("ManagerDraft")
            app.press_button("Add extensions")
            app.see("disabled")
            app.press_button("OK")
            app.see("ManagerDraft", left=440, right=800)
            assert account_data(server, session, EVENT)["enabled"] is False and not requests
            app.press_button("Add extensions")
            app.press_button("Settings")
            app.switch_bounds(MANAGER, False)
            assert account_data(server, session, EVENT)["enabled"] is False and not requests
            app.press_button(MANAGER)
            app.switch_bounds(MANAGER, True)
            app.press_button("Back to chat")
            app.press_button("Add extensions")
            app.press_button("Cancel")
            assert not requests and not viewer()
            app.press_button("Add extensions")
            until("launch review open", lambda: "Connect to manager" in json.loads(app.accessible_controls()))
            account_data(server, session, "m.widgets", {})
            app.press_button("Connect to manager")
            app.see("changed;")
            app.press_button("Cancel")
            assert not requests and not viewer()
            account_data(server, session, "m.widgets", {"garden":widget})
            # The review pins the destination at the instant it opens. Wait
            # for the restored account manager to reach this client's sync.
            app.open_settings()
            app.press_button("Security & Privacy")
            until("settings show restored manager", lambda:
                  any(str(service.server_port) in word["text"] for word in app.words(enlarged=True)))
            app.press_button("Back to chat")
            app.press_button("Add extensions")
            app.press_button("Connect to manager")
            app.see("different")
            assert requests == ["register", "account"] and not viewer()
            account_owner = session["user_id"]
            app.press_button("Connect to manager")
            window = until("manager opened its room-specific page", viewer)
            def painted(color="427cbb"):
                pixels = subprocess.check_output(["import", "-window", window, "-depth", "8", "rgb:-"], env=app.env)
                return pixels.count(bytes.fromhex(color)) > 10000
            until("manager painted its blue page", painted)
            assert requests == ["register", "account", "register", "account", "ui"]
            account_data(server, session, EVENT, {"enabled":False})
            until("disabling provisioning closed the manager", lambda: not viewer())
            print("PASS: Chatrix returned to Extensions with no manager. Disabled, cancelled and replaced managers received no requests. The reviewed manager verified OpenID with Synapse; a mismatched account did not open. The correct account received the room in its blue window. Disabling provisioning closed it.", flush=True)
            version = "1"
            original = {"accepted":["https://elsewhere.example/terms", translated], "orchard":{"preserve":True}}
            account_data(server, session, "m.accepted_terms", original)
            account_data(server, session, EVENT, {"enabled":True})
            def open_manager():
                app.press_button("Add extensions")
                app.press_button("Connect to manager")
            open_manager()
            app.see("policies")
            assert app.accessible_controls("--can-press", "Next").strip() == "false"
            app.press_button("Cancel")
            assert account_data(server, session, "m.accepted_terms") == original and not agreements
            open_manager()
            app.press_button("Accept: Garden rules")
            version = "2"
            app.press_button("Next")
            until("new policy version needs a new choice", lambda: "Garden rules · 2" in json.loads(app.accessible_controls()))
            assert not agreements and not viewer()
            assert app.accessible_controls("--can-press", "Next").strip() == "false"
            app.press_button("Accept: Garden rules")
            app.press_button("Next")
            until("agreement opened the manager", viewer)
            expected = {**original, "accepted":original["accepted"] + [policy_url()]}
            assert len(agreements) == 1 and account_data(server, session, "m.accepted_terms") == expected
            account_data(server, session, EVENT, {"enabled":False})
            until("manager closed", lambda: not viewer())
            agreements.clear()
            account_data(server, session, EVENT, {"enabled":True})
            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            app.start()
            interactive = True
            open_manager()
            window = until("remembered terms reopened manager after restart", viewer)
            assert len(agreements) == 1 and account_data(server, session, "m.accepted_terms") == expected
            print("PASS: cancelling terms sent no agreement. A policy version change cleared the selection. Only the manager's two policy URLs reached its terms endpoint. The accepted translation and other account fields survived restart, and previously accepted policies needed no second selection.", flush=True)
            until("manager verified the SDK replies on its page", lambda: painted("37914a"))
            def manager_button(x, y=45):
                # App-owned confirmations raise the chat window above the manager.
                app.xdo("windowactivate", "--sync", window, "mousemove", "--window", window, x, y, "click", 1)
            def state(path, value=None):
                url = server + "/_matrix/client/v3/rooms/" + quote(room_id, safe="") + "/state/" + path
                headers = {"Authorization":"Bearer " + owner["access_token"], "Content-Type":"application/json"}
                with urlopen(Request(url, None if value is None else json.dumps(value).encode(), headers,
                                     method="GET" if value is None else "PUT")) as response:
                    return json.load(response)
            shared = "im.vector.modular.widgets/garden-room"
            installation = "io.element.integrations.installations/garden"
            bot = "m.room.bot.options/_%40ivy%3Achatrix.test"
            ivy = "m.room.member/%40ivy%3Achatrix.test"
            assert state(ivy)["membership"] == "invite"
            def token_count():
                return int(subprocess.check_output(["docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
                    "import sqlite3,sys; print(sqlite3.connect('/data/homeserver.db').execute("
                    "'SELECT COUNT(*) FROM open_id_tokens WHERE user_id = ?', (sys.argv[1],)).fetchone()[0])", session["user_id"]]))
            before_proof = token_count()
            manager_button(390, 125)
            app.press_button("Cancel")
            until("manager received the identity denial", lambda: painted("c2803e"))
            assert token_count() == before_proof
            manager_button(390, 125)
            app.press_button("Share identity")
            until("manager verified the fresh proof at Synapse", lambda: painted("7291cc"))
            assert token_count() == before_proof + 1
            print("PASS: the page in Element verified an OpenID identity token. Cancelling the manager's separate identity request in Chatrix issued no token. Approval issued one token, which the page verified with Synapse.", flush=True)
            ivy_user = "@ivy:chatrix.test"
            manager_button(75, 193)
            until("role change denied", lambda: painted("826737"))
            assert state("m.room.power_levels/")["users"][ivy_user] == 5
            manager_button(230, 125)
            until("ordinary member could not remove Ivy", lambda: painted("b85c26"))
            assert state(ivy)["membership"] == "invite"
            manager_button(230)
            until("room update denied; personal picker saved", lambda: painted("d9aa67"))
            assert state(shared)["name"] == "Garden " + owner["user_id"]
            for path in (installation, bot):
                assert state(path) == {"garden":owner["user_id"]}
            assert state("m.room.plumbing/") == {"status":owner["user_id"]}
            assert account_data(server, session, "m.widgets")["garden-picker"]["content"]["creatorUserId"] == session["user_id"]
            levels = state("m.room.power_levels/")
            levels.setdefault("users", {})[session["user_id"]] = 50
            levels.setdefault("events", {})["m.room.power_levels"] = 50
            levels["org.example.garden"] = {"keep":True}
            state("m.room.power_levels/", levels)
            manager_button(75, 193)
            until("role change succeeded", lambda: painted("6e8c8a"))
            levels = state("m.room.power_levels/")
            assert levels["users"][ivy_user] == 7 and levels["org.example.garden"] == {"keep":True}
            manager_button(230, 193)
            app.press_button("Cancel")
            until("self-demotion cancelled", lambda: painted("826737"))
            assert state("m.room.power_levels/") == levels
            manager_button(230, 193)
            app.press_button("Change my power level")
            until("self-demotion applied", lambda: painted("879399"))
            assert state("m.room.power_levels/")["users"][session["user_id"]] == 49
            state("m.room.power_levels/", levels)
            print("PASS: Element set Ivy's role to 5. The ordinary Chatrix member could not change it; after promotion they set 7 and a lower ignoreIfGreater request kept 7. A cancelled self-demotion kept the full power-level event content; confirming set 49 and preserved the unrelated field.", flush=True)
            manager_button(230, 125)
            until("moderator withdrew the invitation", lambda: painted("91569a"))
            assert state(ivy)["membership"] == "leave" and state(ivy)["reason"] == "The garden integration was removed"
            manager_button(75, 125)
            until("moderator invited Ivy", lambda: painted("619a51"))
            assert state(ivy)["membership"] == "invite"
            manager_button(230)
            until("permitted update reached the manager's list", lambda: painted("ab74b2"))
            assert state(shared)["name"] == "Garden " + session["user_id"]
            for path in (installation, bot):
                assert state(path) == {"garden":session["user_id"]}
            assert state("m.room.plumbing/") == {"status":session["user_id"]}
            manager_button(390)
            until("manager removed both widgets", lambda: painted("c94c87"))
            assert state(shared) == {} and account_data(server, session, "m.widgets") == {"garden":widget}
            assert state(installation) == {} and state(bot) == {} and state("m.room.plumbing/") == {"status":"disabled"}
            assert "garden-picker" in account_data(server, owner, "m.widgets")
            manager_button(70)
            until("the manager closed itself", lambda: not viewer())
            print("PASS: the same manager page in Element and Chatrix read the current member count, encryption state and message permission, received an error for another room and closed from its own button.", flush=True)
            print("PASS: both managers read the join rule and their user's membership, got null for missing bot options and limited member state to one or zero events. A missing member returned no events; a disallowed type and a timeline read returned errors.", flush=True)
            print("PASS: Element installed a room widget and personal picker. The Chatrix member could list both scopes and install their own picker but could not replace the room widget until promoted. Removing both from Chatrix kept the manager and the owner's picker.", flush=True)
            print("PASS: Element set the installation, bot options and plumbing status. Synapse kept the owner's values after a Chatrix member tried to change them. Promotion let the member set and clear all three. Both clients rejected a room-name write and a timeline send.", flush=True)
            print("PASS: Element's manager invited Ivy. The Chatrix member could not withdraw the invitation until promoted. Synapse recorded the moderator's removal reason and their new invitation.", flush=True)
            path = "im.vector.modular.widgets/fern-card"
            fern = {"type":"m.custom", "name":"Fern", "url":base+"/api/fern"}
            state(path, fern)
            state("im.vector.modular.widgets/poppy", {**fern, "name":"Poppy", "url":base+"/elsewhere"})
            app.press_button("Extension options: Poppy poppy")
            app.button_bounds("Remove for everyone")
            assert "Edit" not in json.loads(app.accessible_controls())
            app.xdo("key", "Escape")
            def edit_widget(name):
                app.press_button(f"Extension options: {name} fern-card")
                app.press_button("Edit")
            before = len(requests)
            edit_widget("Fern")
            app.press_button("Cancel")
            edit_widget("Fern")
            app.button_bounds("Connect to manager")
            state(path, {**fern, "name":"Mint"})
            until("replacement cancelled Edit", lambda: "Connect to manager" not in json.loads(app.accessible_controls()))
            app.press_button("Cancel")
            edit_widget("Mint")
            app.button_bounds("Connect to manager")
            levels["users"][session["user_id"]] = 0
            state("m.room.power_levels/", levels)
            until("demotion cancelled Edit", lambda: "Connect to manager" not in json.loads(app.accessible_controls()))
            app.press_button("Cancel")
            assert len(requests) == before and not viewer()
            until("demotion hid management actions", lambda: "Extension options: Mint fern-card" not in json.loads(app.accessible_controls()))
            levels["users"][session["user_id"]] = 50
            state("m.room.power_levels/", levels)
            app.press_button("Open Mint fern-card")
            app.press_button("Widget options: Mint")
            app.press_button("Edit")
            app.press_button("Connect to manager")
            window = until("manager opened the current widget", lambda: len(screens) > 0 and
                           screens[-1].get("integ_id") == ["fern-card"] and viewer())
            assert screens[-1]["screen"] == ["type_m.custom"]
            until("widget-specific manager checked the room", lambda: painted("37914a"))
            manager_button(70)
            until("widget editor closed", lambda: not viewer())
            print("PASS: only the managed widget offered Edit. Cancelling, replacing its event or losing the editing role before confirmation made no manager request. After promotion, Edit opened the manager with the correct widget type, ID and room.", flush=True)
        finally:
            service.shutdown()
            thread.join()

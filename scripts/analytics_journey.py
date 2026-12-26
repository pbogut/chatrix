"""Verify analytics consent in both clients against a local collector."""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from session_record_journey import ANALYTICS, account_data


def element(page):
    from playwright.sync_api import expect

    page.get_by_role("button", name="User menu").first.click()
    page.get_by_role("menuitem", name="All settings", exact=True).click()
    dialog = page.locator(".mx_UserSettingsDialog")
    dialog.get_by_text("Security & Privacy", exact=True).first.click()
    name = re.compile("Send analytics data", re.I)
    switch = dialog.get_by_role("switch", name=name)
    expect(switch).to_be_checked()
    dialog.get_by_text(name).first.click()
    expect(switch).not_to_be_checked()
    print("PASS: Element read Chatrix's opt-in and disabled analytics in the same account.", flush=True)


def run(alice, server, until, open_element, new_member):
    session = alice.session()["session"]
    event_type = "im.vector.analytics"
    original = {"other": {"keep": True}}
    account_data(server, session, event_type, original)
    read = lambda: account_data(server, session, event_type)
    controls = lambda: json.loads(alice.accessible_controls())
    visits = []

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            visits.append((self.path, payload))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":1}')

    def restart():
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        alice.start()
        alice.see("CedarDraft", left=440)

    def visit(word):
        alice.click(word, left=70, right=438)
        alice.see(word, left=440)

    alice.type_message("CedarDraft", left=440)
    alice.open_settings()
    alice.press_button("Security & Privacy")
    assert "Learn more about analytics" not in controls()
    assert ANALYTICS not in json.loads(alice.accessible_controls("--switches"))
    alice.press_button("Back to chat")
    alice.enable_device_tools()
    legacy = "analyticsOptIn"
    consent = "pseudonymousAnalyticsOptIn"
    alice.press_button("Quick settings")
    alice.press_button("Developer tools")
    alice.press_button("Settings explorer")
    for key in (legacy, consent):
        alice.press_button(key)
        alice.button_bounds("Back to settings list")
        assert not any(name.startswith("Edit ") for name in controls())
        alice.press_button("Back to settings list")
    alice.press_button("Close")
    with ThreadingHTTPServer(("127.0.0.1", 0), Collector) as collector:
        Thread(target=collector.serve_forever, daemon=True).start()
        host = f"http://127.0.0.1:{collector.server_port}"
        config = {"posthog": {"project_api_key": "test-key", "api_host": host + "/usage"},
                  "analytics_owner": "Botany"}
        (alice.config / "config.json").write_text(json.dumps(config))
        restart()
        alice.press_button("Learn more about analytics")
        alice.see("Botany")
        alice.press_button("Close")
        assert read() == original
        alice.all_rooms()
        visit("DM")
        visit("Encrypted")
        assert not visits
        alice.press_button("Decline analytics")
        until("account opt-out", lambda: read().get("pseudonymousAnalyticsOptIn") is False)
        assert "id" not in read()
        restart()
        alice.open_settings()
        alice.press_button("Security & Privacy")
        alice.press_button("Learn more about analytics")
        alice.press_button("Back to Security & Privacy")
        alice.switch_bounds(ANALYTICS, False)
        alice.focus_button(ANALYTICS)
        alice.xdo("key", "space")
        alice.switch_bounds(ANALYTICS, True)
        until("account opt-in", lambda: read().get("pseudonymousAnalyticsOptIn") is True)
        analytics_id = read()["id"]
        assert re.fullmatch("[0-9a-f]{32}", analytics_id) and read()["other"] == original["other"]
        alice.press_button("Back to chat")
        visit("DM")
        until("DM visit reached collector", lambda: visits)
        path, event = visits[-1]
        assert path == "/usage/capture/" and event["event"] == "ViewRoom" and event["api_key"] == "test-key"
        props = event["properties"]
        assert props["isDM"] is True and props["distinct_id"] == analytics_id
        assert set(props) == {"appVersion", "appPlatform", "distinct_id", "isDM", "isSpace", "$ip"}
        visit("Encrypted")
        until("group visit reached collector", lambda: not visits[-1][1]["properties"]["isDM"])
        print("PASS: Learn more left consent unset. Declining created no ID. After opt-in the collector received DM and group visits under the same random ID.", flush=True)

        alice.open_settings()
        alice.press_button("Security & Privacy")
        peer = open_element("--analytics")
        alice.switch_bounds(ANALYTICS, False, timeout=100)
        assert peer.wait(timeout=30) == 0
        assert read() == {**original, "id": analytics_id, "pseudonymousAnalyticsOptIn": False}
        count = len(visits)
        alice.press_button("Back to chat")
        restart()
        visit("DM")
        visit("Encrypted")
        alice.see("CedarDraft", left=440)
        assert "Enable analytics" not in controls() and len(visits) == count
        print("PASS: Element's opt-out stopped room visits after restart. Chatrix kept the draft and unrelated account data.", flush=True)

        # Older deployments had a separate device/config opt-in. It must not
        # authorize pseudonymous reports without a new account decision.
        account_data(server, session, event_type, original)
        config["setting_defaults"] = {"analyticsOptIn": False}
        (alice.config / "config.json").write_text(json.dumps(config))
        restart()
        visit("DM")
        visit("Encrypted")
        assert not {"Continue analytics", "Enable analytics"} & set(controls())
        assert read() == original and len(visits) == count
        config["setting_defaults"]["analyticsOptIn"] = True
        (alice.config / "config.json").write_text(json.dumps(config))
        restart()
        alice.press_button("Learn more about analytics")
        alice.press_button("Close")
        assert read() == original
        alice.press_button("Learn more about analytics")
        alice.press_button("Stop sending analytics")
        until("migration refusal", lambda: read().get("pseudonymousAnalyticsOptIn") is False)
        assert read() == {**original, "pseudonymousAnalyticsOptIn": False} and len(visits) == count

        bob = new_member()
        bob.xdo("key", "alt+F4")
        assert bob.app.wait(timeout=15) == 0
        (bob.config / "config.json").write_text(json.dumps(config))
        bob.start()
        bob.sign_in()
        bob.press_button("Continue analytics")
        bob_session = bob.session()["session"]
        until("second account's migration opt-in", lambda:
              account_data(server, bob_session, event_type).get("pseudonymousAnalyticsOptIn") is True)
        assert read()["pseudonymousAnalyticsOptIn"] is False
        print("PASS: a legacy opt-out suppressed the prompt. Two accounts with old opt-ins stopped and continued separately; opening the explanation changed neither choice.", flush=True)

        session = alice.session()["session"]
        alice.edit_device_only(legacy, False, "false")
        alice.edit_setting(consent, "Account", None, "null", ("Account",))
        assert read() == original
        restart()
        session = alice.session()["session"]
        assert not {"Continue analytics", "Enable analytics"} & set(controls())
        alice.edit_device_only(legacy, None, "true")
        alice.button_bounds("Continue analytics")
        visit("DM")
        visit("Encrypted")
        assert read() == original and len(visits) == count
        print("PASS: both explorer settings were locked without a collector. A legacy device refusal suppressed the migration prompt across restart. Reset restored the prompt without sending analytics.", flush=True)
        alice.edit_setting(consent, "Account", True, "true", ("Account",), invalid=1, error_word="true")
        opted_in = read()
        assert opted_in[consent] and opted_in["other"] == original["other"]
        restart()
        session = alice.session()["session"]
        # The draft is available offline, before the first sync restores consent.
        alice.open_settings()
        alice.press_button("Security & Privacy")
        alice.switch_bounds(ANALYTICS, True)
        alice.press_button("Back to chat")
        visit("DM")
        until("collector saw the explorer opt-in", lambda: len(visits) > count and visits[-1][1]["properties"]["distinct_id"] == opted_in["id"])
        visit("Encrypted")
        until("collector saw the workshop", lambda: not visits[-1][1]["properties"]["isDM"])
        alice.edit_setting(consent, "Account", None, "null", ("Account",))
        alice.button_bounds("Continue analytics")
        assert read() == {**original, "id":opted_in["id"]}
        count = len(visits)
        visit("DM")
        visit("Encrypted")
        alice.edit_setting(consent, "Account", False, "false", ("Account",))
        assert "Continue analytics" not in controls()
        assert read()[consent] is False and len(visits) == count
        alice.see("CedarDraft", left=440)
        print("PASS: the collector received visits after explicit account opt-in and restart. Null stopped reports, retained the ID and unrelated fields, and restored the prompt. False dismissed it.", flush=True)
        collector.shutdown()
